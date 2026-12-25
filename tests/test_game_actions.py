"""Schema v17 GameAction storage, launch-action CRUD, and process-tracking helpers."""

from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.database import MIGRATIONS, Database, apply_migrations
from media_library.games import (
    DEFAULT_TRACKING_MODE,
    TRACKING_MODES,
    GameError,
    LaunchTarget,
    ProcessInfo,
    count_processes_by_name,
    count_processes_in_directory,
    is_game_launch_candidate,
    list_processes,
    split_windows_arguments,
)


def _write(path: Path, data: bytes = b"MZ") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _prepare_game(
    tmp_path: Path, files: tuple[str, ...] = ("StarQuest.exe",)
) -> tuple[object, object]:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / "游戏" / "Star Quest"
    for relative in files:
        _write(folder / relative)
    (folder / "data").mkdir(parents=True, exist_ok=True)
    context.library.scan(categories=["games"])
    item = next(item for item in context.library.list_items("games") if item.name == "Star Quest")
    return context, item


# --------------------------------------------------------------- schema migration v17


def _seed_v16_game_rows(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO library_roots (
            id, category, volume_serial, volume_label, relative_path,
            last_known_path, is_default, created_at
        ) VALUES (1, 'games', 'serial', 'label', '游戏', 'C:/library/游戏', 1, 'now')
        """
    )
    connection.execute(
        """
        INSERT INTO library_items (
            id, root_id, relative_path, name, title, category, kind, indexed_at
        ) VALUES
            (1, 1, 'Star Quest', 'Star Quest', 'Star Quest', 'games', 'folder', 'now'),
            (2, 1, 'No Target', 'No Target', 'No Target', 'games', 'folder', 'now')
        """
    )


def test_v17_migration_moves_game_targets_into_default_actions(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "library.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:16])
        assert Database.schema_version(connection) == 16
        _seed_v16_game_rows(connection)
        connection.execute(
            """
            INSERT INTO game_targets (item_id, executable_relative_path, updated_at)
            VALUES (1, 'bin/Play.exe', '2026-12-01T08:00:00+00:00')
            """
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)

        assert Database.schema_version(connection) == 25
        assert (
            connection.execute("SELECT name FROM schema_migrations WHERE version = 17").fetchone()[
                0
            ]
            == "game_actions"
        )
        columns = [row["name"] for row in connection.execute("PRAGMA table_info(game_actions)")]
        assert columns == [
            "id",
            "item_id",
            "name",
            "executable_relative_path",
            "arguments",
            "working_directory",
            "tracking_mode",
            "is_default",
            "sort_order",
            "created_at",
            "updated_at",
        ]
        rows = connection.execute("SELECT * FROM game_actions").fetchall()
        assert len(rows) == 1
        action = rows[0]
        assert action["item_id"] == 1
        assert action["name"].strip() != ""
        assert action["executable_relative_path"] == "bin/Play.exe"
        assert action["arguments"] == ""
        assert action["working_directory"] == ""
        assert action["tracking_mode"] == "process_tree"
        assert action["is_default"] == 1
        assert action["sort_order"] == 0
        assert action["created_at"] == "2026-12-01T08:00:00+00:00"
        assert action["updated_at"] == "2026-12-01T08:00:00+00:00"
        # The legacy table stays as the migration source / compatibility mirror.
        legacy = connection.execute(
            "SELECT item_id, executable_relative_path, updated_at FROM game_targets"
        ).fetchall()
        assert [tuple(row) for row in legacy] == [(1, "bin/Play.exe", "2026-12-01T08:00:00+00:00")]
        # Items without a legacy target gain no action.
        assert (
            connection.execute("SELECT COUNT(*) FROM game_actions WHERE item_id = 2").fetchone()[0]
            == 0
        )
        indexes = {
            row["name"]: row["tbl_name"]
            for row in connection.execute(
                "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
            if row["name"] in {"idx_game_actions_item", "idx_game_actions_one_default"}
        }
        assert indexes == {
            "idx_game_actions_item": "game_actions",
            "idx_game_actions_one_default": "game_actions",
        }
        indexed_columns = [
            row["name"]
            for row in connection.execute("PRAGMA index_info(idx_game_actions_item)").fetchall()
        ]
        assert indexed_columns == ["item_id", "sort_order", "id"]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        # Re-applying migrations is a no-op and never duplicates the migrated action.
        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 25
        assert connection.execute("SELECT COUNT(*) FROM game_actions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 25
    finally:
        connection.close()


def test_v17_game_actions_enforce_constraints_and_cascade(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 25
    with closing(database.connect()) as connection:
        _seed_v16_game_rows(connection)
        connection.execute(
            """
            INSERT INTO game_actions (
                item_id, name, executable_relative_path, is_default,
                created_at, updated_at
            ) VALUES (1, 'Play', 'StarQuest.exe', 1, 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO game_actions (
                item_id, name, executable_relative_path, tracking_mode, is_default,
                sort_order, created_at, updated_at
            ) VALUES (1, 'Config', 'bin/Config.exe', 'process_name', 0, 1, 'now', 'now')
            """
        )
        connection.commit()
        row = connection.execute(
            "SELECT arguments, working_directory, tracking_mode FROM game_actions "
            "WHERE item_id = 1 AND is_default = 0"
        ).fetchone()
        assert (row["arguments"], row["working_directory"], row["tracking_mode"]) == (
            "",
            "",
            "process_name",
        )

        # Only one default action per item (partial unique index).
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO game_actions (
                    item_id, name, executable_relative_path, is_default,
                    created_at, updated_at
                ) VALUES (1, 'Second default', 'StarQuest.exe', 1, 'now', 'now')
                """
            )
        connection.rollback()
        # Another item may have its own default.
        connection.execute(
            """
            INSERT INTO game_actions (
                item_id, name, executable_relative_path, is_default, created_at, updated_at
            ) VALUES (2, 'Play', 'Other.exe', 1, 'now', 'now')
            """
        )
        connection.commit()
        assert (
            connection.execute("SELECT COUNT(*) FROM game_actions WHERE is_default = 1").fetchone()[
                0
            ]
            == 2
        )

        for sql, parameters in (
            (
                """
                INSERT INTO game_actions (
                    item_id, name, executable_relative_path, tracking_mode,
                    created_at, updated_at
                ) VALUES (1, 'Bad mode', 'StarQuest.exe', 'magic', 'now', 'now')
                """,
                (),
            ),
            (
                """
                INSERT INTO game_actions (
                    item_id, name, executable_relative_path, is_default,
                    created_at, updated_at
                ) VALUES (1, 'Bad flag', 'StarQuest.exe', 2, 'now', 'now')
                """,
                (),
            ),
            (
                """
                INSERT INTO game_actions (
                    item_id, name, executable_relative_path, created_at, updated_at
                ) VALUES (999, 'Ghost', 'StarQuest.exe', 'now', 'now')
                """,
                (),
            ),
            (
                """
                INSERT INTO game_actions (
                    item_id, name, executable_relative_path, created_at, updated_at
                ) VALUES (1, NULL, 'StarQuest.exe', 'now', 'now')
                """,
                (),
            ),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(sql, parameters)
            connection.rollback()

        connection.execute("DELETE FROM library_items WHERE id = 1")
        connection.commit()
        assert (
            connection.execute("SELECT COUNT(*) FROM game_actions WHERE item_id = 1").fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM game_actions WHERE item_id = 2").fetchone()[0]
            == 1
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_v17_migrated_game_target_resolves_as_a_default_launch(tmp_path: Path) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    folder = context.paths.home / "游戏" / "Old Game"
    _write(folder / "bin" / "Play.exe")
    context.library.scan(categories=["games"])
    item = next(i for i in context.library.list_items("games") if i.name == "Old Game")
    with closing(context.database.connect()) as connection:
        # Emulate a v16 database: the legacy target exists but game_actions does not.
        connection.execute("DROP TABLE game_actions")
        connection.execute("DELETE FROM schema_migrations WHERE version = 17")
        connection.execute(
            "INSERT INTO game_targets (item_id, executable_relative_path, updated_at) "
            "VALUES (?, 'bin/Play.exe', 'old')",
            (item.id,),
        )
        connection.commit()
    # A fresh connection applies v17 once and migrates the legacy row into an action.
    assert context.database.initialize() == 25
    actions = context.games.list_actions(item.id)
    assert len(actions) == 1 and actions[0].is_default
    assert actions[0].executable_relative_path == "bin/Play.exe"
    target = context.games.target_for_item(item)
    assert target is not None
    assert target.relative_path == "bin/Play.exe"
    assert target.action_id == actions[0].id
    assert target.tracking_mode == "process_tree"


# --------------------------------------------------------------- GameService action CRUD


def test_create_update_delete_actions_and_default_switching(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe", "bin/Config.exe"))
    games = context.games
    root = Path(item.full_path).resolve()
    assert TRACKING_MODES == ("process_tree", "original_process", "directory", "process_name")
    assert DEFAULT_TRACKING_MODE == "process_tree"
    assert games.list_actions(item.id) == []
    assert games.target_for_item(item) is None

    first = games.create_action(
        item,
        name="  Windowed  ",
        executable_path=root / "StarQuest.exe",
        arguments='--windowed "My Saves"',
        working_directory="data",
        tracking_mode="original_process",
    )
    assert first.name == "Windowed"
    assert first.item_id == item.id
    assert first.executable_relative_path == "StarQuest.exe"
    assert first.arguments == '--windowed "My Saves"'
    assert first.working_directory == "data"
    assert first.tracking_mode == "original_process"
    assert first.is_default is True
    assert first.sort_order == 0
    assert first.created_at and first.updated_at
    assert games.list_actions(item.id) == [first]

    second = games.create_action(
        item,
        name="Config tool",
        executable_path=root / "bin" / "Config.exe",
        tracking_mode="process_name",
    )
    assert second.is_default is False
    assert second.sort_order == 1
    assert second.arguments == ""
    assert second.working_directory == ""
    assert games.list_actions(item.id) == [first, second]
    assert games.target_for_item(item).action_id == first.id

    target = games.target_for_item(item)
    assert target is not None
    assert target.path == (root / "StarQuest.exe").resolve()
    assert target.relative_path == "StarQuest.exe"
    assert target.action_id == first.id
    assert target.action_name == "Windowed"
    assert target.arguments == ("--windowed", "My Saves")
    assert target.raw_arguments == '--windowed "My Saves"'
    assert target.working_directory == (root / "data").resolve()
    assert target.working_directory_relative == "data"
    assert target.tracking_mode == "original_process"

    second_target = games.action_target(item, second.id)
    assert second_target is not None
    assert second_target.action_id == second.id
    assert second_target.action_name == "Config tool"
    assert second_target.path == (root / "bin" / "Config.exe").resolve()
    assert second_target.arguments == ()
    # Empty working directory means the executable's own folder.
    assert second_target.working_directory == (root / "bin").resolve()
    assert second_target.working_directory_relative == ""
    assert second_target.tracking_mode == "process_name"
    assert games.action_target(item, 987654) is None

    # Switching the default clears the previous flag and follows the new action.
    defaulted = games.set_default_action(item.id, second.id)
    assert defaulted.is_default is True
    flags = {action.id: action.is_default for action in games.list_actions(item.id)}
    assert flags == {first.id: False, second.id: True}
    assert games.target_for_item(item).action_id == second.id
    assert games.target_for_item(item).relative_path == "bin/Config.exe"

    # Default mirror in legacy game_targets follows the selected default.
    with closing(context.database.connect()) as connection:
        legacy = connection.execute(
            "SELECT executable_relative_path FROM game_targets WHERE item_id = ?", (item.id,)
        ).fetchone()
    assert legacy["executable_relative_path"] == "bin/Config.exe"

    # Editing only the given fields leaves everything else untouched.
    renamed = games.update_action(item, second.id, name="Configurator")
    assert renamed.name == "Configurator"
    assert renamed.arguments == ""
    assert renamed.working_directory == ""
    assert renamed.tracking_mode == "process_name"
    assert renamed.executable_relative_path == "bin/Config.exe"
    assert renamed.is_default is True
    assert renamed.sort_order == 1

    updated = games.update_action(
        item,
        second.id,
        name="Configurator 2",
        executable_path=root / "bin" / "Config.exe",
        arguments="--safe-mode",
        working_directory="data",
        tracking_mode="directory",
        sort_order=5,
    )
    assert (updated.name, updated.arguments, updated.working_directory) == (
        "Configurator 2",
        "--safe-mode",
        "data",
    )
    assert updated.tracking_mode == "directory"
    assert updated.sort_order == 5
    assert updated.is_default is True
    assert updated.executable_relative_path == "bin/Config.exe"
    # Sort order changed, so the non-default action is listed first again.
    assert [action.id for action in games.list_actions(item.id)] == [first.id, second.id]
    target = games.target_for_item(item)
    assert target is not None
    assert target.arguments == ("--safe-mode",)
    assert target.working_directory == (root / "data").resolve()
    assert target.tracking_mode == "directory"

    # Updating to the default's executable keeps working-directory semantics.
    updated = games.update_action(item, second.id, executable_path=root / "StarQuest.exe")
    assert updated.executable_relative_path == "StarQuest.exe"
    assert games.target_for_item(item).working_directory == (root / "data").resolve()

    # Validation failures leave stored rows untouched.
    before = games.list_actions(item.id)
    with pytest.raises(GameError):
        games.update_action(item, second.id, name="   ")
    with pytest.raises(GameError):
        games.update_action(item, second.id, tracking_mode="magic")
    with pytest.raises(GameError):
        games.update_action(item, second.id, working_directory="missing-folder")
    with pytest.raises(GameError):
        games.update_action(item, second.id, working_directory=str(tmp_path.resolve()))
    with pytest.raises(GameError):
        games.update_action(item, second.id, working_directory="..\\outside")
    with pytest.raises(GameError):
        games.update_action(item, second.id, executable_path=tmp_path / "outside.exe")
    with pytest.raises(GameError):
        games.update_action(item, second.id, executable_path=root / "readme.txt")
    with pytest.raises(GameError):
        games.update_action(item, 987654, name="Ghost")
    assert games.list_actions(item.id) == before

    # Deleting a non-default action leaves the default alone.
    games.delete_action(item.id, first.id)
    remaining = games.list_actions(item.id)
    assert [action.id for action in remaining] == [second.id]
    assert remaining[0].is_default is True

    # Deleting the default leaves no default when no action remains.
    games.delete_action(item.id, second.id)
    assert games.list_actions(item.id) == []
    assert games.target_for_item(item) is None
    with closing(context.database.connect()) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM game_targets WHERE item_id = ?", (item.id,)
            ).fetchone()[0]
            == 0
        )
    with pytest.raises(GameError):
        games.delete_action(item.id, second.id)
    with pytest.raises(GameError):
        games.set_default_action(item.id, second.id)

    # Clearing an item without actions is a harmless no-op.
    games.clear_target(item.id)
    assert games.list_actions(item.id) == []


def test_deleting_the_default_promotes_the_next_action(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe", "bin/Config.exe"))
    games = context.games
    root = Path(item.full_path).resolve()
    first = games.create_action(item, name="Play", executable_path=root / "StarQuest.exe")
    second = games.create_action(
        item, name="Config", executable_path=root / "bin" / "Config.exe", is_default=True
    )
    third = games.create_action(item, name="Alt", executable_path=root / "StarQuest.exe")

    ordered = games.list_actions(item.id)
    assert [action.id for action in ordered] == [first.id, second.id, third.id]
    assert [action.is_default for action in ordered] == [False, True, False]

    games.delete_action(item.id, second.id)
    remaining = games.list_actions(item.id)
    assert [action.id for action in remaining] == [first.id, third.id]
    # The earliest remaining action by sort_order/id is promoted.
    assert [action.is_default for action in remaining] == [True, False]
    assert games.target_for_item(item).action_id == first.id
    with closing(context.database.connect()) as connection:
        legacy = connection.execute(
            "SELECT executable_relative_path FROM game_targets WHERE item_id = ?", (item.id,)
        ).fetchone()
    assert legacy["executable_relative_path"] == "StarQuest.exe"

    # Creating a new default explicitly clears the previous one atomically.
    fourth = games.create_action(
        item, name="Windowed", executable_path=root / "StarQuest.exe", is_default=True
    )
    flags = {action.id: action.is_default for action in games.list_actions(item.id)}
    assert flags == {first.id: False, third.id: False, fourth.id: True}
    assert games.target_for_item(item).action_id == fourth.id

    # Deleting the last action via clear_target empties the default target.
    games.delete_action(item.id, first.id)
    games.delete_action(item.id, third.id)
    games.clear_target(item.id)
    assert games.list_actions(item.id) == []
    assert games.target_for_item(item) is None


def test_create_action_validation_and_foreign_actions(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe", "bin/Config.exe"))
    games = context.games
    root = Path(item.full_path).resolve()
    _write(tmp_path / "outside.exe")
    _write(root / "readme.txt", b"not an executable")

    with pytest.raises(GameError):
        games.create_action(item, name="  ", executable_path=root / "StarQuest.exe")
    with pytest.raises(GameError):
        games.create_action(item, name="Bad", executable_path=tmp_path / "outside.exe")
    with pytest.raises(GameError):
        games.create_action(item, name="Bad", executable_path=root / "readme.txt")
    with pytest.raises(GameError):
        games.create_action(item, name="Bad", executable_path=root / "Missing.exe")
    with pytest.raises(GameError):
        games.create_action(
            item, name="Bad", executable_path=root / "StarQuest.exe", tracking_mode="magic"
        )
    with pytest.raises(GameError):
        games.create_action(
            item, name="Bad", executable_path=root / "StarQuest.exe", working_directory="nope"
        )
    with pytest.raises(GameError):
        games.create_action(
            item,
            name="Bad",
            executable_path=root / "StarQuest.exe",
            working_directory=str(root),
        )
    with pytest.raises(GameError):
        games.create_action(
            item,
            name="Bad",
            executable_path=root / "StarQuest.exe",
            working_directory="data/../../outside",
        )
    assert games.list_actions(item.id) == []

    # Working directories may be given with forward or backslashes and are normalised.
    action = games.create_action(
        item,
        name="Play",
        executable_path=root / "StarQuest.exe",
        working_directory="data\\",
    )
    assert action.working_directory == "data"

    # Validation works for non-folder and unavailable items.
    games_root = context.paths.home / "游戏"
    _write(games_root / "Loose Game.exe")
    _write(games_root / "Notes.txt", b"notes")
    context.library.scan(categories=["games"])
    items = {i.name: i for i in context.library.list_items("games")}
    loose = items["Loose Game.exe"]
    assert is_game_launch_candidate(loose) is True
    with pytest.raises(GameError):
        games.create_action(loose, name="Play", executable_path=Path(loose.full_path))
    notes = items["Notes.txt"]
    with pytest.raises(GameError):
        games.create_action(notes, name="Play", executable_path=root / "StarQuest.exe")
    offline = replace(item, availability="offline")
    with pytest.raises(GameError):
        games.create_action(offline, name="Play", executable_path=root / "StarQuest.exe")
    assert games.target_for_item(offline) is None
    assert games.action_target(offline, action.id) is None

    # Actions belonging to another game can not be edited, defaulted, or launched.
    other = games.create_action(item, name="Other", executable_path=root / "bin" / "Config.exe")
    second_folder = context.paths.home / "游戏" / "Second Game"
    _write(second_folder / "Second.exe")
    context.library.scan(categories=["games"])
    second_item = next(i for i in context.library.list_items("games") if i.name == "Second Game")
    with pytest.raises(GameError):
        games.update_action(second_item, other.id, name="Hijacked")
    with pytest.raises(GameError):
        games.set_default_action(second_item.id, other.id)
    with pytest.raises(GameError):
        games.delete_action(second_item.id, other.id)
    assert games.action_target(second_item, other.id) is None
    assert games.target_for_item(second_item) is None
    assert len(games.list_actions(item.id)) == 2


def test_legacy_set_and_clear_target_map_to_the_default_action(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe", "bin/Config.exe"))
    games = context.games
    root = Path(item.full_path).resolve()

    target = games.set_target(item, root / "StarQuest.exe")
    actions = games.list_actions(item.id)
    assert len(actions) == 1
    assert actions[0].is_default is True
    assert actions[0].name == "Default"
    assert actions[0].executable_relative_path == "StarQuest.exe"
    assert actions[0].tracking_mode == "process_tree"
    assert games.target_for_item(item) == target
    assert target.action_id == actions[0].id

    # Legacy set_target updates the default action and keeps its extra options.
    games.update_action(
        item,
        actions[0].id,
        name="Play",
        arguments="--fast",
        working_directory="data",
        tracking_mode="directory",
    )
    retarget = games.set_target(item, root / "bin" / "Config.exe")
    assert retarget.relative_path == "bin/Config.exe"
    assert retarget.action_id == actions[0].id
    assert retarget.arguments == ("--fast",)
    assert retarget.tracking_mode == "directory"
    assert retarget.working_directory == (root / "data").resolve()
    assert len(games.list_actions(item.id)) == 1
    with closing(context.database.connect()) as connection:
        legacy = connection.execute(
            "SELECT executable_relative_path FROM game_targets WHERE item_id = ?", (item.id,)
        ).fetchone()
    assert legacy["executable_relative_path"] == "bin/Config.exe"

    # Top-level executables never use actions and keep their legacy launch target.
    games_root = context.paths.home / "游戏"
    _write(games_root / "Loose Game.exe")
    context.library.scan(categories=["games"])
    loose = next(i for i in context.library.list_items("games") if i.name == "Loose Game.exe")
    loose_target = games.target_for_item(loose)
    assert loose_target is not None
    assert loose_target.action_id is None
    assert loose_target.arguments == ()
    assert loose_target.working_directory is None
    assert loose_target.tracking_mode == "process_tree"

    # clear_target deletes the default action and promotes the next one.
    second = games.create_action(item, name="Config", executable_path=root / "bin" / "Config.exe")
    assert second.is_default is False
    games.clear_target(item.id)
    remaining = games.list_actions(item.id)
    assert [action.id for action in remaining] == [second.id]
    assert remaining[0].is_default is True
    assert games.target_for_item(item).action_id == second.id
    games.clear_target(item.id)
    assert games.list_actions(item.id) == []
    assert games.target_for_item(item) is None
    with closing(context.database.connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM game_targets").fetchone()[0] == 0


def test_action_rows_cascade_with_their_item_and_launch_target_defaults(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe", "bin/Config.exe"))
    games = context.games
    root = Path(item.full_path).resolve()
    games.create_action(item, name="Play", executable_path=root / "StarQuest.exe")
    games.create_action(item, name="Config", executable_path=root / "bin" / "Config.exe")

    with closing(context.database.connect()) as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (item.id,))
        connection.commit()
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM game_actions WHERE item_id = ?", (item.id,)
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM game_targets WHERE item_id = ?", (item.id,)
            ).fetchone()[0]
            == 0
        )

    legacy = LaunchTarget(Path("C:/Games/StarQuest.exe"), "StarQuest.exe")
    assert legacy.action_id is None
    assert legacy.action_name == ""
    assert legacy.arguments == ()
    assert legacy.raw_arguments == ""
    assert legacy.working_directory is None
    assert legacy.working_directory_relative == ""
    assert legacy.tracking_mode == DEFAULT_TRACKING_MODE


# --------------------------------------------------------------- argument splitting


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ()),
        ("   \t ", ()),
        ("--windowed", ("--windowed",)),
        ('--windowed --save "My Saves"', ("--windowed", "--save", "My Saves")),
        (
            r'--path "C:\Program Files\Game" --x C:\Games\foo',
            ("--path", r"C:\Program Files\Game", "--x", r"C:\Games\foo"),
        ),
        ('a "" b', ("a", "", "b")),
        ('""', ("",)),
        ('"say ""hi"""', ('say "hi"',)),
        ('--opt="a b" --flag', ("--opt=a b", "--flag")),
        (r'"C:\Games\My Game\\" next', ("C:\\Games\\My Game\\", "next")),
        (r'--x "C:\Games\My Game\" tail', ("--x", 'C:\\Games\\My Game" tail')),
        ('--name "My Game', ("--name", "My Game")),
        ("a\tb", ("a", "b")),
    ],
)
def test_split_windows_arguments_follows_windows_quoting(
    text: str, expected: tuple[str, ...]
) -> None:
    assert split_windows_arguments(text) == expected


def test_split_arguments_round_trips_through_launch_target(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe",))
    root = Path(item.full_path).resolve()
    games = context.games
    arguments = '--fullscreen --save "My Saves" --profile "C:\\Games\\My Game\\\\"'
    action = games.create_action(
        item, name="Play", executable_path=root / "StarQuest.exe", arguments=arguments
    )
    target = games.target_for_item(item)
    assert target is not None
    assert target.action_id == action.id
    assert target.raw_arguments == arguments
    assert target.arguments == (
        "--fullscreen",
        "--save",
        "My Saves",
        "--profile",
        "C:\\Games\\My Game\\",
    )


# --------------------------------------------------------------- process tracking helpers


def test_process_count_helpers_match_directory_subtrees_and_names(tmp_path: Path) -> None:
    game_dir = tmp_path / "Games" / "Star Quest"
    nested = game_dir / "bin" / "tools"
    other_dir = tmp_path / "Games" / "Other"
    for folder in (game_dir, nested, other_dir):
        folder.mkdir(parents=True, exist_ok=True)
    processes = [
        ProcessInfo(pid=1, name="StarQuest.exe", executable_path=str(game_dir / "StarQuest.exe")),
        ProcessInfo(pid=2, name="Helper.exe", executable_path=str(nested / "Helper.exe")),
        ProcessInfo(pid=3, name="Other.exe", executable_path=str(other_dir / "Other.exe")),
        ProcessInfo(pid=4, name="StarQuest.exe", executable_path=str(other_dir / "StarQuest.exe")),
        ProcessInfo(pid=5, name="Protected.exe", executable_path=""),
    ]
    assert count_processes_in_directory(game_dir, processes) == 2
    assert count_processes_in_directory(str(game_dir), processes) == 2
    assert count_processes_in_directory(game_dir / "bin", processes) == 1
    assert count_processes_in_directory(other_dir, processes) == 2
    assert count_processes_in_directory(tmp_path / "nowhere", processes) == 0
    assert count_processes_in_directory(game_dir, []) == 0
    assert count_processes_in_directory("", processes) == 0

    assert count_processes_by_name("StarQuest.exe", processes) == 2
    assert count_processes_by_name("starquest.EXE", processes) == 2
    assert count_processes_by_name(str(game_dir / "StarQuest.exe"), processes) == 2
    assert count_processes_by_name("Protected.exe", processes) == 1
    assert count_processes_by_name("Helper.exe", processes) == 1
    assert count_processes_by_name("Missing.exe", processes) == 0
    assert count_processes_by_name("", processes) == 0

    if sys.platform == "win32":
        # Path comparisons are case-insensitive on Windows.
        assert count_processes_in_directory(str(game_dir).upper(), processes) == 2


def test_list_processes_degrades_safely_without_windows_kernel(monkeypatch, tmp_path: Path) -> None:
    import media_library.game_process as game_process_module

    monkeypatch.setattr(game_process_module, "kernel32", None)
    assert list_processes() == []


@pytest.mark.skipif(sys.platform != "win32", reason="Toolhelp32 is Windows-only")
def test_toolhelp_snapshot_includes_the_current_process() -> None:
    processes = list_processes()
    assert processes
    assert all(process.name for process in processes if process.pid > 0)
    current = next(process for process in processes if process.pid == os.getpid())
    assert current.name.casefold() == Path(sys.executable).name.casefold()
    assert current.executable_path
    base = getattr(sys, "_base_executable", None) or sys.executable
    assert Path(current.executable_path).resolve() == Path(base).resolve()


def test_count_helpers_use_the_patched_process_list(monkeypatch, tmp_path: Path) -> None:
    folder = tmp_path / "Game"
    folder.mkdir()
    fake = [
        ProcessInfo(pid=10, name="Game.exe", executable_path=str(folder / "Game.exe")),
        ProcessInfo(pid=11, name="Game.exe", executable_path=str(tmp_path / "Elsewhere.exe")),
    ]
    import media_library.game_process as game_process_module

    monkeypatch.setattr(game_process_module, "list_processes", lambda: fake)
    assert count_processes_in_directory(folder) == 1
    assert count_processes_by_name("game.exe") == 2
