"""Tests for root health checks, root relocation, and undo (schema v13)."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.collections import CollectionService
from media_library.database import Database
from media_library.games import GameService
from media_library.identity import Fingerprint
from media_library.library import LibraryService
from media_library.maintenance import (
    MaintenanceError,
    MaintenanceHistoryRecord,
    MaintenanceService,
    RelocationCandidate,
    RootHealth,
)
from media_library.paths import AppPaths
from media_library.playback.completion import PlaybackCompletion


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_library(tmp_path: Path, resolver_class) -> SimpleNamespace:
    drive_a = tmp_path / "drive_a"
    drive_b = tmp_path / "drive_b"
    drive_a.mkdir()
    drive_b.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 25
    resolver = resolver_class({"VOL1": drive_a, "VOL2": drive_b})
    library = LibraryService(database, paths, resolver)
    maintenance = MaintenanceService(database, resolver, library=library)
    return SimpleNamespace(
        database=database,
        resolver=resolver,
        library=library,
        maintenance=maintenance,
        drive_a=drive_a,
        drive_b=drive_b,
    )


def _root_row(database: Database, root_id: int) -> dict:
    connection = database.connect()
    try:
        row = connection.execute("SELECT * FROM library_roots WHERE id = ?", (root_id,)).fetchone()
    finally:
        connection.close()
    assert row is not None
    return dict(row)


def _history_rows(database: Database) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute("SELECT * FROM maintenance_history ORDER BY id").fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _item_rows(database: Database) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute("SELECT * FROM library_items ORDER BY id").fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _insert_history(database: Database, kind: str, target_id: int) -> int:
    timestamp = "2026-01-01T00:00:00+00:00"
    connection = database.connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO maintenance_history (
                kind, target_id, before_json, after_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (kind, target_id, "{}", "{}", timestamp),
        )
        connection.commit()
        return int(cursor.lastrowid)
    finally:
        connection.close()


def _file_inventory(root: Path) -> list[tuple[str, bytes]]:
    return sorted(
        (path.relative_to(root).as_posix(), path.read_bytes())
        for path in root.rglob("*")
        if path.is_file()
    )


def _resolved(path: Path | None) -> Path:
    assert path is not None
    return Path(path).resolve()


# ------------------------------------------------------------------ list_root_health
def test_list_root_health_reports_online_roots_in_category_order(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    for category in ("videos", "games", "anime"):
        (env.drive_a / category).mkdir()
    videos = env.library.add_root("videos", env.drive_a / "videos")
    games = env.library.add_root("games", env.drive_a / "games")
    anime = env.library.add_root("anime", env.drive_a / "anime")

    health = env.maintenance.list_root_health()

    assert [entry.root_id for entry in health] == [games.id, anime.id, videos.id]
    assert all(isinstance(entry, RootHealth) for entry in health)
    assert all(entry.state == "online" for entry in health)
    by_id = {entry.root_id: entry for entry in health}
    for root in (games, anime, videos):
        entry = by_id[root.id]
        assert entry.category == root.category
        assert _resolved(entry.resolved_root) == (env.drive_a / root.category).resolve()
        assert entry.last_known_path == str((env.drive_a / root.category).resolve())
        assert entry.volume_serial == "VOL1"
        assert entry.volume_label == "Fake VOL1"
        assert entry.relative_path == root.category


def test_list_root_health_distinguishes_path_missing_from_volume_offline(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    games_dir = env.drive_a / "games"
    anime_dir = env.drive_a / "anime"
    games_dir.mkdir()
    anime_dir.mkdir()
    games = env.library.add_root("games", games_dir)
    anime = env.library.add_root("anime", anime_dir)

    # Volume is still mounted, but the anime directory has been moved away.
    moved = env.drive_a / "anime-renamed"
    anime_dir.rename(moved)

    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[games.id].state == "online"
    assert _resolved(health[games.id].resolved_root) == games_dir.resolve()
    assert health[anime.id].state == "path_missing"
    assert health[anime.id].resolved_root is None
    assert health[anime.id].last_known_path == str(anime_dir.resolve())

    # The volume itself is gone: even the healthy-looking directory is offline.
    env.resolver.remove("VOL1")
    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[games.id].state == "volume_offline"
    assert health[games.id].resolved_root is None
    assert health[anime.id].state == "volume_offline"
    assert health[anime.id].resolved_root is None
    assert health[games.id].last_known_path == str(games_dir.resolve())


def test_list_root_health_treats_a_file_at_the_relative_path_as_path_missing(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    root_dir = env.drive_a / "games"
    root_dir.mkdir()
    root = env.library.add_root("games", root_dir)

    shutil.rmtree(root_dir)
    root_dir.write_text("not a directory", encoding="utf-8")

    entry = env.maintenance.list_root_health()[0]
    assert entry.root_id == root.id
    assert entry.state == "path_missing"
    assert entry.resolved_root is None


def test_root_without_volume_serial_falls_back_to_the_last_known_directory(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    folder = env.drive_a / "games"
    folder.mkdir()
    root = env.library.add_root("games", folder)
    connection = env.database.connect()
    try:
        connection.execute(
            "UPDATE library_roots SET volume_serial = '', volume_label = '' WHERE id = ?",
            (root.id,),
        )
        connection.commit()
    finally:
        connection.close()

    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "online"
    assert _resolved(entry.resolved_root) == folder.resolve()
    assert entry.volume_serial == ""

    # Without a serial the resolver is not consulted; last_known_path decides.
    env.resolver.remove("VOL1")
    assert env.maintenance.list_root_health()[0].state == "online"

    folder.rename(env.drive_a / "games-old")
    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "path_missing"
    assert entry.resolved_root is None


# ------------------------------------------------------------------ relocate_root
def test_relocate_root_updates_fields_records_history_and_keeps_items(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    old_root_dir = env.drive_a / "games"
    _write(old_root_dir / "Game A" / "Game.exe", b"game-a")
    _write(old_root_dir / "Game B" / "readme.txt", b"readme")
    root = env.library.add_root("games", old_root_dir)
    report = env.library.scan()
    assert report.error_count == 0
    items_before = _item_rows(env.database)
    assert len(items_before) == 2

    # The user moved the folder to another volume; the root is now path_missing.
    new_root_dir = env.drive_b / "collection" / "games"
    new_root_dir.parent.mkdir(parents=True)
    shutil.move(str(old_root_dir), str(new_root_dir))
    health_before = env.maintenance.list_root_health()[0]
    assert health_before.state == "path_missing"
    disk_before = (_file_inventory(env.drive_a), _file_inventory(env.drive_b))

    history_id = env.maintenance.relocate_root(root.id, new_root_dir)

    assert isinstance(history_id, int)
    row = _root_row(env.database, root.id)
    assert row["category"] == "games"
    assert row["volume_serial"] == "VOL2"
    assert row["volume_label"] == "Fake VOL2"
    assert row["relative_path"] == "collection/games"
    assert row["last_known_path"] == str(new_root_dir.resolve())

    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "online"
    assert _resolved(entry.resolved_root) == new_root_dir.resolve()

    # library_items ids and every stored column are untouched, and no media
    # file was moved, renamed, or deleted by the relocation itself.
    assert _item_rows(env.database) == items_before
    assert (_file_inventory(env.drive_a), _file_inventory(env.drive_b)) == disk_before

    items_after = env.library.list_items("games")
    assert [item.id for item in items_after] == [int(item["id"]) for item in items_before]
    assert all(item.availability == "available" for item in items_after)
    assert {_resolved(Path(item.full_path)) for item in items_after} == {
        (new_root_dir / "Game A").resolve(),
        (new_root_dir / "Game B").resolve(),
    }

    history = _history_rows(env.database)
    assert len(history) == 1
    record = history[0]
    assert record["id"] == history_id
    assert record["kind"] == "root_relocate"
    assert record["target_id"] == root.id
    assert record["created_at"]
    assert record["undone_at"] is None
    before = json.loads(record["before_json"])
    after = json.loads(record["after_json"])
    assert before == {
        "category": "games",
        "volume_serial": "VOL1",
        "volume_label": "Fake VOL1",
        "relative_path": "games",
        "last_known_path": str(old_root_dir.resolve()),
    }
    assert after == {
        "category": "games",
        "volume_serial": "VOL2",
        "volume_label": "Fake VOL2",
        "relative_path": "collection/games",
        "last_known_path": str(new_root_dir.resolve()),
    }
    evidence = json.loads(record["evidence_json"])
    assert evidence["previous_state"] == "path_missing"
    assert evidence["previous_resolved_root"] is None
    assert evidence["new_resolved_root"] == str(new_root_dir.resolve())


def test_relocate_root_rejects_missing_file_and_unidentified_targets(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    root_dir = env.drive_a / "games"
    root_dir.mkdir()
    root = env.library.add_root("games", root_dir)
    row_before = _root_row(env.database, root.id)

    missing = env.drive_b / "does-not-exist"
    not_a_folder = env.drive_b / "not-a-folder.txt"
    not_a_folder.write_text("x", encoding="utf-8")
    outside_any_volume = tmp_path / "outside"
    outside_any_volume.mkdir()

    for bad_target in (missing, not_a_folder, "", outside_any_volume):
        with pytest.raises(MaintenanceError):
            env.maintenance.relocate_root(root.id, bad_target)
        assert _root_row(env.database, root.id) == row_before
        assert _history_rows(env.database) == []

    with pytest.raises(MaintenanceError):
        env.maintenance.relocate_root(999_999, root_dir)
    assert _history_rows(env.database) == []


def test_relocate_root_rejects_conflict_with_existing_root_in_same_category(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    games_a = env.drive_a / "games"
    games_b = env.drive_b / "games"
    games_a.mkdir()
    games_b.mkdir()
    first = env.library.add_root("games", games_a)
    second = env.library.add_root("games", games_b)
    first_before = _root_row(env.database, first.id)
    second_before = _root_row(env.database, second.id)

    with pytest.raises(MaintenanceError):
        env.maintenance.relocate_root(first.id, games_b)

    assert _root_row(env.database, first.id) == first_before
    assert _root_row(env.database, second.id) == second_before
    assert _history_rows(env.database) == []
    assert [entry.state for entry in env.maintenance.list_root_health()] == ["online", "online"]


def test_relocate_root_allows_the_same_folder_in_another_category(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    games_a = env.drive_a / "games"
    shared_b = env.drive_b / "games"
    games_a.mkdir()
    shared_b.mkdir()
    games_root = env.library.add_root("games", games_a)
    anime_root = env.library.add_root("anime", shared_b)

    history_id = env.maintenance.relocate_root(games_root.id, shared_b)

    assert isinstance(history_id, int)
    games_row = _root_row(env.database, games_root.id)
    assert games_row["volume_serial"] == "VOL2"
    assert games_row["relative_path"] == "games"
    assert games_row["category"] == "games"
    assert _root_row(env.database, anime_root.id)["category"] == "anime"


# ------------------------------------------------------------------ undo
def test_undo_restores_root_fields_and_reverts_relocation(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    old_root_dir = env.drive_a / "games"
    _write(old_root_dir / "Game A" / "Game.exe", b"game-a")
    _write(old_root_dir / "Loose.exe", b"loose")
    root = env.library.add_root("games", old_root_dir)
    env.library.scan()
    row_before = _root_row(env.database, root.id)
    items_before = _item_rows(env.database)

    # Copy (not move) so the original directory still exists after undo.
    new_root_dir = env.drive_b / "games"
    shutil.copytree(old_root_dir, new_root_dir)
    history_id = env.maintenance.relocate_root(root.id, new_root_dir)
    assert _root_row(env.database, root.id) != row_before
    assert env.maintenance.list_root_health()[0].state == "online"
    assert _resolved(env.maintenance.list_root_health()[0].resolved_root) == new_root_dir.resolve()

    assert env.maintenance.undo(history_id) is None

    assert _root_row(env.database, root.id) == row_before
    assert _item_rows(env.database) == items_before
    record = _history_rows(env.database)[0]
    assert record["id"] == history_id
    assert record["undone_at"] is not None
    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "online"
    assert _resolved(entry.resolved_root) == old_root_dir.resolve()
    # Undo changed only the catalog target; the copied files stay untouched.
    assert (new_root_dir / "Game A" / "Game.exe").read_bytes() == b"game-a"


def test_undo_requires_newer_relocations_to_be_undone_first(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    first_dir = env.drive_a / "games"
    second_dir = env.drive_b / "games_v2"
    third_dir = env.drive_b / "archive" / "games_v3"
    _write(first_dir / "Game A" / "Game.exe", b"game-a")
    second_dir.mkdir()
    third_dir.mkdir(parents=True)
    root = env.library.add_root("games", first_dir)
    env.library.scan()
    initial_row = _root_row(env.database, root.id)
    items_before = _item_rows(env.database)

    first_history = env.maintenance.relocate_root(root.id, second_dir)
    row_after_first = _root_row(env.database, root.id)
    second_history = env.maintenance.relocate_root(root.id, third_dir)
    row_after_second = _root_row(env.database, root.id)
    assert row_after_first != initial_row
    assert row_after_second != row_after_first

    # The root has moved on since the first relocation: undoing it would
    # silently roll the catalog back to an older location.
    with pytest.raises(MaintenanceError):
        env.maintenance.undo(first_history)
    assert _root_row(env.database, root.id) == row_after_second
    assert _item_rows(env.database) == items_before
    history = {row["id"]: row for row in _history_rows(env.database)}
    assert history[first_history]["undone_at"] is None
    assert history[second_history]["undone_at"] is None
    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "online"
    assert _resolved(entry.resolved_root) == third_dir.resolve()

    # Undoing newest first restores the intermediate location, then the
    # original one; the older history becomes undoable again.
    env.maintenance.undo(second_history)
    assert _root_row(env.database, root.id) == row_after_first
    history = {row["id"]: row for row in _history_rows(env.database)}
    assert history[first_history]["undone_at"] is None
    assert history[second_history]["undone_at"] is not None
    assert _item_rows(env.database) == items_before
    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "online"
    assert _resolved(entry.resolved_root) == second_dir.resolve()

    env.maintenance.undo(first_history)
    assert _root_row(env.database, root.id) == initial_row
    history = {row["id"]: row for row in _history_rows(env.database)}
    assert history[first_history]["undone_at"] is not None
    assert history[second_history]["undone_at"] is not None
    assert _item_rows(env.database) == items_before
    entry = env.maintenance.list_root_health()[0]
    assert entry.state == "online"
    assert _resolved(entry.resolved_root) == first_dir.resolve()


def test_undo_rejects_repeated_unknown_and_unsupported_history(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    old_root_dir = env.drive_a / "games"
    new_root_dir = env.drive_b / "games"
    old_root_dir.mkdir()
    new_root_dir.mkdir()
    root = env.library.add_root("games", old_root_dir)
    history_id = env.maintenance.relocate_root(root.id, new_root_dir)
    env.maintenance.undo(history_id)
    record = _history_rows(env.database)[0]
    assert record["undone_at"] is not None
    undone_at = record["undone_at"]
    row_after_undo = _root_row(env.database, root.id)

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(history_id)
    assert _history_rows(env.database)[0]["undone_at"] == undone_at
    assert _root_row(env.database, root.id) == row_after_undo

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(123_456)

    item_relink_id = _insert_history(env.database, "item_relink", target_id=999)
    with pytest.raises(MaintenanceError):
        env.maintenance.undo(item_relink_id)
    stored = next(row for row in _history_rows(env.database) if row["id"] == item_relink_id)
    assert stored["undone_at"] is None
    assert _root_row(env.database, root.id) == row_after_undo


def test_undo_conflict_rolls_back_and_keeps_history_active(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    old_root_dir = env.drive_a / "games"
    new_root_dir = env.drive_b / "games"
    old_root_dir.mkdir()
    new_root_dir.mkdir()
    root = env.library.add_root("games", old_root_dir)
    history_id = env.maintenance.relocate_root(root.id, new_root_dir)
    moved_row = _root_row(env.database, root.id)

    # The old identity is now used by another root of the same category.
    replacement = env.library.add_root("games", old_root_dir)
    replacement_row = _root_row(env.database, replacement.id)

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(history_id)

    assert _root_row(env.database, root.id) == moved_row
    assert _root_row(env.database, replacement.id) == replacement_row
    record = next(row for row in _history_rows(env.database) if row["id"] == history_id)
    assert record["undone_at"] is None


# ------------------------------------------------------------------ relocation fixtures
_MISSING_AT = "2026-01-02T03:04:05+00:00"
_STAMP = "2026-01-01T00:00:00+00:00"
_GAME_CONTENT = b"shared game content"
_USER_TABLES = (
    "library_items",
    "library_item_fingerprints",
    "maintenance_history",
    "tags",
    "item_tags",
    "item_metadata_fields",
    "item_metadata_links",
    "collections",
    "collection_items",
    "playback_sessions",
    "playback_positions",
    "playback_completion",
    "game_sessions",
    "game_targets",
    "game_actions",
)


def _execute(database: Database, sql: str, parameters: tuple = ()) -> None:
    connection = database.connect()
    try:
        connection.execute(sql, parameters)
        connection.commit()
    finally:
        connection.close()


def _table_rows(database: Database, table: str) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _database_snapshot(database: Database) -> dict[str, list[dict]]:
    """Every row of every user-data, fingerprint, item, and history table."""
    return {table: _table_rows(database, table) for table in _USER_TABLES}


def _create_source_item(env: SimpleNamespace) -> int:
    """Scan one games folder item and store its fingerprint under its old name."""
    root_dir = env.drive_a / "games"
    _write(root_dir / "Old Game" / "Game.exe", _GAME_CONTENT)
    env.library.add_root("games", root_dir)
    env.library.scan()
    source = next(item for item in env.library.list_items("games") if item.name == "Old Game")
    env.maintenance.compute_fingerprint(source.id)
    return source.id


def _move_and_scan_candidate(
    env: SimpleNamespace, source_id: int, *, candidate_name: str = "New Game"
) -> int:
    """Rename the folder, rescan (old item becomes missing), fingerprint the new item."""
    root_dir = env.drive_a / "games"
    (root_dir / "Old Game").rename(root_dir / candidate_name)
    env.library.scan()
    candidate = next(
        item for item in env.library.list_items("games") if item.name == candidate_name
    )
    env.maintenance.compute_fingerprint(candidate.id)
    _execute(
        env.database,
        "UPDATE library_items SET missing_at = ? WHERE id = ?",
        (_MISSING_AT, source_id),
    )
    return candidate.id


def _prepare_missing_and_candidate(
    env: SimpleNamespace, *, candidate_name: str = "New Game"
) -> SimpleNamespace:
    source_id = _create_source_item(env)
    candidate_id = _move_and_scan_candidate(env, source_id, candidate_name=candidate_name)
    root = env.library.list_roots("games")[0]
    return SimpleNamespace(
        root=root,
        root_dir=env.drive_a / "games",
        source_id=source_id,
        candidate_id=candidate_id,
    )


def _add_source_user_data(env: SimpleNamespace, item_id: int) -> None:
    """Attach every kind of user data the relink must preserve to the old item."""
    connection = env.database.connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO tags (name, name_key, kind, color, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("Favourite Genre", "favourite genre", "highlights", "#ffcc00", _STAMP, _STAMP),
        )
        tag_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO item_tags (item_id, tag_id, origin, created_at) VALUES (?, ?, ?, ?)",
            (item_id, tag_id, "manual", _STAMP),
        )
        connection.execute(
            "UPDATE library_items SET favorite = 1, rating = 5 WHERE id = ?", (item_id,)
        )
        connection.execute(
            """
            INSERT INTO item_metadata_fields
                (item_id, field, origin, value, provider_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item_id, "title", "manual", "Manual Title", None, _STAMP),
        )
        connection.execute(
            """
            INSERT INTO item_metadata_links
                (item_id, provider_id, provider_item_id, source_url, confidence, reason,
                 bound_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, "dlsite", "RJ000001", None, 80, "manual link", _STAMP, _STAMP),
        )
        connection.execute(
            """
            INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
            VALUES (?, ?, ?, ?)
            """,
            (item_id, _STAMP, _STAMP, 12.5),
        )
        connection.execute(
            """
            INSERT INTO playback_positions
                (item_id, media_relative_path, position_seconds, duration_seconds, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item_id, "Game.exe", 30.0, 120.0, _STAMP),
        )
        connection.execute(
            """
            INSERT INTO game_sessions
                (item_id, started_at, ended_at, duration_seconds,
                 executable_relative_path, exit_code)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item_id, _STAMP, _STAMP, 60.0, "Game.exe", 0),
        )
        connection.execute(
            """
            INSERT INTO game_targets (item_id, executable_relative_path, updated_at)
            VALUES (?, ?, ?)
            """,
            (item_id, "Game.exe", _STAMP),
        )
        connection.commit()
    finally:
        connection.close()


def _add_candidate_user_data(env: SimpleNamespace, item_id: int, feature: str) -> None:
    """Give the candidate item one kind of user data that must block relinking."""
    connection = env.database.connect()
    try:
        if feature == "tag":
            cursor = connection.execute(
                """
                INSERT INTO tags (name, name_key, kind, color, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("Candidate Tag", "candidate tag", "highlights", "#000000", _STAMP, _STAMP),
            )
            connection.execute(
                "INSERT INTO item_tags (item_id, tag_id, origin, created_at) VALUES (?, ?, ?, ?)",
                (item_id, int(cursor.lastrowid), "manual", _STAMP),
            )
        elif feature == "favorite":
            connection.execute("UPDATE library_items SET favorite = 1 WHERE id = ?", (item_id,))
        elif feature == "rating":
            connection.execute("UPDATE library_items SET rating = 3 WHERE id = ?", (item_id,))
        elif feature == "metadata_field":
            connection.execute(
                """
                INSERT INTO item_metadata_fields
                    (item_id, field, origin, value, provider_id, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, "creator", "manual", "Someone", None, _STAMP),
            )
        elif feature == "metadata_link":
            connection.execute(
                """
                INSERT INTO item_metadata_links
                    (item_id, provider_id, provider_item_id, source_url, confidence, reason,
                     bound_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (item_id, "dlsite", "RJ000002", None, 50, "candidate link", _STAMP, _STAMP),
            )
        elif feature == "playback_session":
            connection.execute(
                """
                INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?)
                """,
                (item_id, _STAMP, _STAMP, 4.0),
            )
        elif feature == "playback_position":
            connection.execute(
                """
                INSERT INTO playback_positions
                    (item_id, media_relative_path, position_seconds, duration_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (item_id, "Game.exe", 5.0, 100.0, _STAMP),
            )
        elif feature == "game_session":
            connection.execute(
                """
                INSERT INTO game_sessions
                    (item_id, started_at, ended_at, duration_seconds,
                     executable_relative_path, exit_code)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, _STAMP, _STAMP, 3.0, "Game.exe", 0),
            )
        elif feature == "game_target":
            connection.execute(
                """
                INSERT INTO game_targets (item_id, executable_relative_path, updated_at)
                VALUES (?, ?, ?)
                """,
                (item_id, "Game.exe", _STAMP),
            )
        elif feature == "game_action":
            item = next(entry for entry in env.library.list_items("games") if entry.id == item_id)
            GameService(env.database).create_action(
                item, name="Play", executable_path=Path(item.full_path) / "Game.exe"
            )
        elif feature == "playback_completion":
            PlaybackCompletion(env.database).mark_completed(item_id)
        elif feature == "collection_member":
            service = CollectionService(env.database)
            collection = service.create_collection("Members Only")
            service.add_items(collection.id, [item_id])
        elif feature == "mixed_member":
            cursor = connection.execute(
                """
                INSERT INTO mixed_collections (
                    name, source_kind, source_relpath, source_key,
                    ordering_mode, created_at, updated_at
                ) VALUES ('Mixed Shelf', 'folder', 'Mixed Shelf', 'mixed shelf', 'natural', ?, ?)
                """,
                (_STAMP, _STAMP),
            )
            connection.execute(
                """
                INSERT INTO mixed_nodes (
                    collection_id, source_kind, library_item_id,
                    relative_path, path_key, name, category, kind,
                    sort_order, added_at, updated_at
                ) VALUES (?, 'library', ?, '', '', 'Game', 'games', 'folder', 0, ?, ?)
                """,
                (int(cursor.lastrowid), item_id, _STAMP, _STAMP),
            )
        elif feature == "collection_cover":
            CollectionService(env.database).create_collection("Cover Only", cover_item_id=item_id)
        else:  # pragma: no cover - guards the parameter list below
            raise AssertionError(f"Unknown user-data feature: {feature}")
        connection.commit()
    finally:
        connection.close()


def _assert_relink_refused(env: SimpleNamespace, item_id: int, candidate_id: int) -> None:
    before = _database_snapshot(env.database)
    with pytest.raises(MaintenanceError):
        env.maintenance.relink_item(item_id, candidate_id)
    assert _database_snapshot(env.database) == before


def _item_search_text(database: Database) -> dict[int, str]:
    connection = database.connect()
    try:
        rows = connection.execute(
            "SELECT entity_id, text FROM library_search WHERE entity_type = 'item'"
        ).fetchall()
    finally:
        connection.close()
    return {int(row["entity_id"]): str(row["text"]) for row in rows}


# ------------------------------------------------------------------ candidates
def test_find_relocation_candidates_matches_only_same_category_fingerprints(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    root_dir = env.drive_a / "games"

    # Same contents in another category: identical tree-v1 value, never offered.
    _write(env.drive_a / "anime" / "Anime Copy" / "Game.exe", _GAME_CONTENT)
    env.library.add_root("anime", env.drive_a / "anime")
    # A same-category item with different contents: different fingerprint.
    _write(root_dir / "Other Game" / "Game.exe", b"different content")
    env.library.scan()
    by_name = {item.name: item for item in env.library.list_items("all")}
    anime_fp = env.maintenance.compute_fingerprint(by_name["Anime Copy"].id)
    other_fp = env.maintenance.compute_fingerprint(by_name["Other Game"].id)
    source_fp = env.maintenance.get_fingerprint(prepared.source_id)
    assert source_fp is not None
    assert anime_fp.value == source_fp.value
    assert other_fp.value != source_fp.value

    candidates = env.maintenance.find_relocation_candidates(prepared.source_id)

    assert [candidate.item_id for candidate in candidates] == [prepared.candidate_id]
    candidate = candidates[0]
    assert isinstance(candidate, RelocationCandidate)
    assert candidate.name == "New Game"
    assert candidate.title == "New Game"
    assert candidate.category == "games"
    assert candidate.kind == "folder"
    assert candidate.relative_path == "New Game"
    assert _resolved(Path(candidate.full_path)) == (root_dir / "New Game").resolve()
    assert _resolved(Path(candidate.root_path)) == root_dir.resolve()
    assert candidate.root_id == prepared.root.id
    assert candidate.same_root is True
    candidate_fp = env.maintenance.get_fingerprint(prepared.candidate_id)
    assert candidate_fp is not None
    assert candidate.algo == candidate_fp.algo
    assert candidate.value == candidate_fp.value
    assert candidate.file_count == candidate_fp.file_count
    assert candidate.total_bytes == candidate_fp.total_bytes
    assert candidate.computed_at == candidate_fp.computed_at
    candidate_row = next(
        row for row in _item_rows(env.database) if row["id"] == prepared.candidate_id
    )
    assert candidate.indexed_at == candidate_row["indexed_at"]
    assert candidate.modified_ns == candidate_row["modified_ns"]
    assert candidate.size_bytes == candidate_row["size_bytes"]

    # Non-missing items have no relocation candidates; unknown ids are an error.
    assert env.maintenance.find_relocation_candidates(prepared.candidate_id) == []
    with pytest.raises(MaintenanceError):
        env.maintenance.find_relocation_candidates(999_999)


def test_find_relocation_candidates_returns_all_matches_same_root_first(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    root_dir = env.drive_a / "games"
    other_root_dir = env.drive_b / "games_other"

    shutil.copytree(root_dir / "New Game", root_dir / "Zeta Copy")
    shutil.copytree(root_dir / "New Game", other_root_dir / "Other Root Copy")
    shutil.copytree(root_dir / "New Game", root_dir / "No Fingerprint")
    second_root = env.library.add_root("games", other_root_dir)
    env.library.scan()
    by_name = {item.name: item for item in env.library.list_items("games")}
    for name in ("Zeta Copy", "Other Root Copy"):
        env.maintenance.compute_fingerprint(by_name[name].id)
    # "No Fingerprint" deliberately gets no fingerprint row.

    candidates = env.maintenance.find_relocation_candidates(prepared.source_id)

    assert [candidate.name for candidate in candidates] == [
        "New Game",
        "Zeta Copy",
        "Other Root Copy",
    ]
    assert [candidate.same_root for candidate in candidates] == [True, True, False]
    assert [candidate.root_id for candidate in candidates] == [
        prepared.root.id,
        prepared.root.id,
        second_root.id,
    ]
    assert (
        _resolved(Path(candidates[-1].full_path)) == (other_root_dir / "Other Root Copy").resolve()
    )
    assert by_name["No Fingerprint"].id not in {c.item_id for c in candidates}


def test_find_relocation_candidates_needs_source_and_candidate_fingerprints(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    root_dir = env.drive_a / "games"
    _write(root_dir / "Old Game" / "Game.exe", _GAME_CONTENT)
    env.library.add_root("games", root_dir)
    env.library.scan()
    source_id = next(item.id for item in env.library.list_items("games") if item.name == "Old Game")
    (root_dir / "Old Game").rename(root_dir / "New Game")
    env.library.scan()
    candidate_id = next(
        item.id for item in env.library.list_items("games") if item.name == "New Game"
    )
    env.maintenance.compute_fingerprint(candidate_id)
    candidate_fp = env.maintenance.get_fingerprint(candidate_id)
    assert candidate_fp is not None

    # The missing source has no fingerprint yet.
    assert env.maintenance.find_relocation_candidates(source_id) == []
    # Give the source the same fingerprint, then remove the candidate's.
    env.maintenance.store_fingerprint(
        source_id,
        Fingerprint(
            algo=candidate_fp.algo,
            value=candidate_fp.value,
            file_count=candidate_fp.file_count,
            total_bytes=candidate_fp.total_bytes,
        ),
    )
    env.maintenance.clear_fingerprint(candidate_id)
    assert env.maintenance.find_relocation_candidates(source_id) == []

    # Same value under a different algorithm is not a match.
    env.maintenance.store_fingerprint(
        candidate_id,
        Fingerprint(
            algo="file-v1" if candidate_fp.algo != "file-v1" else "tree-v1",
            value=candidate_fp.value,
            file_count=candidate_fp.file_count,
            total_bytes=candidate_fp.total_bytes,
        ),
    )
    assert env.maintenance.find_relocation_candidates(source_id) == []
    env.maintenance.store_fingerprint(
        candidate_id,
        Fingerprint(
            algo=candidate_fp.algo,
            value=candidate_fp.value,
            file_count=candidate_fp.file_count,
            total_bytes=candidate_fp.total_bytes,
        ),
    )
    matches = env.maintenance.find_relocation_candidates(source_id)
    assert [candidate.item_id for candidate in matches] == [candidate_id]


def test_find_relocation_candidates_skips_offline_and_path_missing_roots(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    root_dir = env.drive_a / "games"
    other_root_dir = env.drive_b / "games_other"
    shutil.copytree(root_dir / "New Game", other_root_dir / "Other Root Copy")
    second_root = env.library.add_root("games", other_root_dir)
    env.library.scan()
    by_name = {item.name: item for item in env.library.list_items("games")}
    env.maintenance.compute_fingerprint(by_name["Other Root Copy"].id)

    found = env.maintenance.find_relocation_candidates(prepared.source_id)
    assert [candidate.name for candidate in found] == ["New Game", "Other Root Copy"]
    assert found[-1].root_id == second_root.id

    # The volume holding the second root is offline: its candidate would fail
    # relink's path check, so it must not be offered at all.
    env.resolver.remove("VOL2")
    assert [
        candidate.name
        for candidate in env.maintenance.find_relocation_candidates(prepared.source_id)
    ] == ["New Game"]

    # The volume is back, but the root folder itself has moved away.
    env.resolver.register("VOL2", env.drive_b)
    other_root_dir.rename(env.drive_b / "games_other_moved")
    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[second_root.id].state == "path_missing"
    assert health[second_root.id].resolved_root is None
    assert [
        candidate.name
        for candidate in env.maintenance.find_relocation_candidates(prepared.source_id)
    ] == ["New Game"]


def test_relink_service_built_with_library_only_reuses_its_resolver(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    library_only = MaintenanceService(env.database, library=env.library)

    candidates = library_only.find_relocation_candidates(prepared.source_id)
    assert [candidate.item_id for candidate in candidates] == [prepared.candidate_id]
    history_id = library_only.relink_item(prepared.source_id, prepared.candidate_id)
    row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    assert row["name"] == "New Game"
    assert row["is_missing"] == 0
    library_only.undo(history_id)
    row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    assert row["name"] == "Old Game"
    assert row["is_missing"] == 1


# ------------------------------------------------------------------ relink
def test_relink_item_keeps_source_id_and_user_data_and_records_history(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    source_id = _create_source_item(env)
    _add_source_user_data(env, source_id)
    candidate_id = _move_and_scan_candidate(env, source_id)
    root_dir = env.drive_a / "games"
    rows_before = {row["id"]: row for row in _item_rows(env.database)}
    source_before = rows_before[source_id]
    candidate_before = rows_before[candidate_id]
    source_fp_before = env.maintenance.get_fingerprint(source_id)
    candidate_fp_before = env.maintenance.get_fingerprint(candidate_id)
    assert source_fp_before is not None
    assert candidate_fp_before is not None
    assert source_before["is_missing"] == 1
    assert source_before["missing_at"] == _MISSING_AT
    disk_before = _file_inventory(root_dir)
    user_tables_before = {
        table: _table_rows(env.database, table)
        for table in (
            "item_tags",
            "item_metadata_fields",
            "item_metadata_links",
            "playback_sessions",
            "playback_positions",
            "game_sessions",
            "game_targets",
        )
    }

    history_id = env.maintenance.relink_item(source_id, candidate_id)

    assert isinstance(history_id, int)
    rows_after = {row["id"]: row for row in _item_rows(env.database)}
    assert candidate_id not in rows_after
    assert len(rows_after) == len(rows_before) - 1
    source_after = rows_after[source_id]
    for field in (
        "root_id",
        "relative_path",
        "name",
        "title",
        "category",
        "kind",
        "size_bytes",
        "modified_ns",
        "indexed_at",
    ):
        assert source_after[field] == candidate_before[field], field
    assert source_after["is_missing"] == 0
    assert source_after["missing_at"] is None
    # The source's own user columns and all related rows survive on its old id.
    assert source_after["favorite"] == source_before["favorite"] == 1
    assert source_after["rating"] == source_before["rating"] == 5
    user_tables_after = {table: _table_rows(env.database, table) for table in user_tables_before}
    assert user_tables_after == user_tables_before
    # The source fingerprint stays; the candidate's cascades away with its row.
    assert env.maintenance.get_fingerprint(source_id) == source_fp_before
    assert env.maintenance.get_fingerprint(candidate_id) is None
    # Relink only changed catalog rows; every media file is still where it was.
    assert _file_inventory(root_dir) == disk_before
    assert (root_dir / "New Game" / "Game.exe").read_bytes() == _GAME_CONTENT

    item = next(item for item in env.library.list_items("games") if item.id == source_id)
    assert item.name == "New Game"
    assert _resolved(Path(item.full_path)) == (root_dir / "New Game").resolve()
    assert item.availability == "available"
    assert item.is_missing is False
    assert item.is_favorite is True
    assert item.rating == 5
    assert item.display_title == "Manual Title"

    # FTS was rebuilt after the commit: the new name finds the old id and the
    # deleted candidate entity is gone.
    search_text = _item_search_text(env.database)
    assert candidate_id not in search_text
    assert "New Game" in search_text[source_id]
    assert "Old Game" not in search_text[source_id]
    assert [entry.id for entry in env.library.list_items("all", "New Game")] == [source_id]

    history = {row["id"]: row for row in _history_rows(env.database)}
    assert set(history) == {history_id}
    record = history[history_id]
    assert record["kind"] == "item_relink"
    assert record["target_id"] == source_id
    assert record["created_at"]
    assert record["undone_at"] is None
    before = json.loads(record["before_json"])
    after = json.loads(record["after_json"])
    assert before["item"] == source_before
    assert before["candidate"] == candidate_before
    assert before["candidate_fingerprint"] == asdict(candidate_fp_before)
    assert after == {"item": source_after}
    evidence = json.loads(record["evidence_json"])
    assert evidence["match"] == "fingerprint"
    assert evidence["algo"] == candidate_fp_before.algo
    assert evidence["value"] == candidate_fp_before.value
    assert evidence["file_count"] == candidate_fp_before.file_count
    assert evidence["total_bytes"] == candidate_fp_before.total_bytes
    assert evidence["candidate_verified"] is True
    assert evidence["candidate_id"] == candidate_id
    assert evidence["source_computed_at"] == source_fp_before.computed_at
    assert evidence["candidate_computed_at"] == candidate_fp_before.computed_at
    assert _resolved(Path(evidence["candidate_path"])) == (root_dir / "New Game").resolve()
    assert _resolved(Path(evidence["source_path"])) == (root_dir / "Old Game").resolve()


@pytest.mark.parametrize(
    "feature",
    [
        "tag",
        "favorite",
        "rating",
        "metadata_field",
        "metadata_link",
        "playback_session",
        "playback_position",
        "game_session",
        "game_target",
        "game_action",
        "playback_completion",
        "collection_member",
        "mixed_member",
        "collection_cover",
    ],
)
def test_relink_refuses_candidate_with_user_data_and_changes_nothing(
    tmp_path, resolver_class, feature
) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    _add_candidate_user_data(env, prepared.candidate_id, feature)
    before = _database_snapshot(env.database)

    with pytest.raises(MaintenanceError):
        env.maintenance.relink_item(prepared.source_id, prepared.candidate_id)

    assert _database_snapshot(env.database) == before
    source_row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    assert source_row["is_missing"] == 1
    assert source_row["missing_at"] == _MISSING_AT


def test_relink_refuses_candidate_used_only_as_collection_cover(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    service = CollectionService(env.database)
    collection = service.create_collection("Cover Only", cover_item_id=prepared.candidate_id)
    assert collection.item_count == 0  # the candidate is not a member
    before = _database_snapshot(env.database)

    with pytest.raises(MaintenanceError, match="collection cover"):
        env.maintenance.relink_item(prepared.source_id, prepared.candidate_id)

    assert _database_snapshot(env.database) == before
    [stored] = service.list_collections()
    assert stored.cover_item_id == prepared.candidate_id
    assert stored.item_count == 0
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is not None
    assert [
        candidate.item_id
        for candidate in env.maintenance.find_relocation_candidates(prepared.source_id)
    ] == [prepared.candidate_id]


def test_relink_item_validates_source_candidate_category_and_fingerprints(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    source_id = prepared.source_id
    candidate_id = prepared.candidate_id

    # Self-relink, unknown ids, and a source that is not missing.
    _assert_relink_refused(env, source_id, source_id)
    _assert_relink_refused(env, 999_999, candidate_id)
    _assert_relink_refused(env, source_id, 888_888)
    _assert_relink_refused(env, candidate_id, source_id)

    # A fingerprint-identical item in another category is still refused.
    _write(env.drive_a / "anime" / "Anime Copy" / "Game.exe", _GAME_CONTENT)
    env.library.add_root("anime", env.drive_a / "anime")
    env.library.scan()
    anime = next(item for item in env.library.list_items("anime") if item.name == "Anime Copy")
    env.maintenance.compute_fingerprint(anime.id)
    assert env.maintenance.get_fingerprint(anime.id).value == (
        env.maintenance.get_fingerprint(source_id).value
    )
    _assert_relink_refused(env, source_id, anime.id)

    # A candidate flagged missing cannot receive the old id.
    _execute(env.database, "UPDATE library_items SET is_missing = 1 WHERE id = ?", (candidate_id,))
    _assert_relink_refused(env, source_id, candidate_id)
    _execute(env.database, "UPDATE library_items SET is_missing = 0 WHERE id = ?", (candidate_id,))

    # Source fingerprint missing.
    source_fp = env.maintenance.get_fingerprint(source_id)
    assert source_fp is not None
    env.maintenance.clear_fingerprint(source_id)
    _assert_relink_refused(env, source_id, candidate_id)
    env.maintenance.store_fingerprint(
        source_id,
        Fingerprint(
            algo=source_fp.algo,
            value=source_fp.value,
            file_count=source_fp.file_count,
            total_bytes=source_fp.total_bytes,
        ),
    )

    # Candidate fingerprint missing.
    candidate_fp = env.maintenance.get_fingerprint(candidate_id)
    assert candidate_fp is not None
    env.maintenance.clear_fingerprint(candidate_id)
    _assert_relink_refused(env, source_id, candidate_id)

    # Stored fingerprints with the same value but a different algorithm.
    env.maintenance.store_fingerprint(
        candidate_id,
        Fingerprint(
            algo="file-v1" if candidate_fp.algo != "file-v1" else "tree-v1",
            value=candidate_fp.value,
            file_count=candidate_fp.file_count,
            total_bytes=candidate_fp.total_bytes,
        ),
    )
    _assert_relink_refused(env, source_id, candidate_id)

    # Matching stored fingerprints whose value is not the candidate's real
    # fingerprint are refused by the re-fingerprint guard.
    env.maintenance.store_fingerprint(
        source_id,
        Fingerprint(
            algo=candidate_fp.algo,
            value="0" * 64,
            file_count=candidate_fp.file_count,
            total_bytes=candidate_fp.total_bytes,
        ),
    )
    env.maintenance.store_fingerprint(
        candidate_id,
        Fingerprint(
            algo=candidate_fp.algo,
            value="0" * 64,
            file_count=candidate_fp.file_count,
            total_bytes=candidate_fp.total_bytes,
        ),
    )
    _assert_relink_refused(env, source_id, candidate_id)


def test_relink_refuses_stale_candidate_fingerprint(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    candidate_exe = prepared.root_dir / "New Game" / "Game.exe"
    candidate_exe.write_bytes(b"changed after fingerprinting, now longer")
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is not None

    _assert_relink_refused(env, prepared.source_id, prepared.candidate_id)

    assert candidate_exe.read_bytes() == b"changed after fingerprinting, now longer"
    assert (prepared.root_dir / "New Game").is_dir()


def test_relink_refuses_candidate_whose_path_disappeared(tmp_path, resolver_class) -> None:
    env = _make_library(tmp_path, resolver_class)
    prepared = _prepare_missing_and_candidate(env)
    shutil.rmtree(prepared.root_dir / "New Game")

    _assert_relink_refused(env, prepared.source_id, prepared.candidate_id)


# ------------------------------------------------------------------ relink undo
def _relinked_env(tmp_path, resolver_class, *, with_user_data: bool = False) -> SimpleNamespace:
    env = _make_library(tmp_path, resolver_class)
    if with_user_data:
        source_id = _create_source_item(env)
        _add_source_user_data(env, source_id)
        candidate_id = _move_and_scan_candidate(env, source_id)
        prepared = SimpleNamespace(
            root=env.library.list_roots("games")[0],
            root_dir=env.drive_a / "games",
            source_id=source_id,
            candidate_id=candidate_id,
        )
    else:
        prepared = _prepare_missing_and_candidate(env)
    before = _database_snapshot(env.database)
    history_id = env.maintenance.relink_item(prepared.source_id, prepared.candidate_id)
    return SimpleNamespace(
        env=env,
        prepared=prepared,
        before=before,
        history_id=history_id,
    )


def test_undo_item_relink_restores_both_rows_fingerprints_and_search(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class, with_user_data=True)
    env = relinked.env
    prepared = relinked.prepared
    root_dir = prepared.root_dir
    disk_before = _file_inventory(root_dir)
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is None  # cascaded by the relink

    assert env.maintenance.undo(relinked.history_id) is None

    # Every user-data, item, and fingerprint row is back exactly as before the
    # relink. Only the history row itself changed (undone_at).
    after = _database_snapshot(env.database)
    for table in _USER_TABLES:
        if table == "maintenance_history":
            continue
        assert after[table] == relinked.before[table], table
    rows = _item_rows(env.database)
    assert {row["id"] for row in rows} == {
        prepared.source_id,
        prepared.candidate_id,
    }
    source = next(row for row in rows if row["id"] == prepared.source_id)
    candidate = next(row for row in rows if row["id"] == prepared.candidate_id)
    assert source["name"] == "Old Game"
    assert source["relative_path"] == "Old Game"
    assert source["is_missing"] == 1
    assert source["missing_at"] == _MISSING_AT
    assert source["favorite"] == 1
    assert source["rating"] == 5
    assert candidate["name"] == "New Game"
    assert candidate["is_missing"] == 0
    assert candidate["missing_at"] is None
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is not None
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is not None
    assert record["kind"] == "item_relink"

    # Both names are searchable again, each on its own restored item id.
    search_text = _item_search_text(env.database)
    assert "Old Game" in search_text[prepared.source_id]
    assert "New Game" in search_text[prepared.candidate_id]
    assert "New Game" not in search_text[prepared.source_id]
    assert [entry.id for entry in env.library.list_items("all", "Old Game")] == [prepared.source_id]
    assert [entry.id for entry in env.library.list_items("all", "New Game")] == [
        prepared.candidate_id
    ]
    # The restored state is relinkable again: both fingerprints are usable.
    candidates = env.maintenance.find_relocation_candidates(prepared.source_id)
    assert [candidate.item_id for candidate in candidates] == [prepared.candidate_id]
    # Nothing on disk was changed by the relink or its undo.
    assert _file_inventory(root_dir) == disk_before
    assert (root_dir / "New Game" / "Game.exe").read_bytes() == _GAME_CONTENT
    assert not (root_dir / "Old Game").exists()


def test_undo_item_relink_rejects_repeated_undo_and_missing_target(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    prepared = relinked.prepared
    env.maintenance.undo(relinked.history_id)
    after_undo = _database_snapshot(env.database)
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    undone_at = record["undone_at"]
    assert undone_at is not None

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(relinked.history_id)
    assert _database_snapshot(env.database) == after_undo
    assert (
        next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)[
            "undone_at"
        ]
        == undone_at
    )

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(123_456)
    assert _database_snapshot(env.database) == after_undo

    # Re-relink, then remove the old item row: the second history can no
    # longer be undone and stays active.
    second_history = env.maintenance.relink_item(prepared.source_id, prepared.candidate_id)
    _execute(env.database, "DELETE FROM library_items WHERE id = ?", (prepared.source_id,))
    before_failed = _database_snapshot(env.database)
    with pytest.raises(MaintenanceError):
        env.maintenance.undo(second_history)
    assert _database_snapshot(env.database) == before_failed
    assert (
        next(row for row in _history_rows(env.database) if row["id"] == second_history)["undone_at"]
        is None
    )


def test_undo_item_relink_succeeds_after_a_regular_scan_refreshes_indexed_at(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class, with_user_data=True)
    env = relinked.env
    prepared = relinked.prepared
    relinked_row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    relinked_fp = env.maintenance.get_fingerprint(prepared.source_id)
    assert relinked_fp is not None

    # A routine scan refreshes indexed_at of every matched item (also on app
    # start). That timestamp alone must not make the relink undo impossible.
    # Scan timestamps only have second precision, so age the row first to make
    # the refresh observable even when the scan runs in the same second.
    _execute(
        env.database,
        "UPDATE library_items SET indexed_at = ? WHERE id = ?",
        (_STAMP, prepared.source_id),
    )
    relinked_row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    assert relinked_row["indexed_at"] == _STAMP
    report = env.library.scan(["games"])
    assert [result.status for result in report.roots] == ["scanned"]
    assert report.roots[0].root_id == prepared.root.id
    scanned_row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    assert scanned_row["indexed_at"] != relinked_row["indexed_at"]
    for column, value in relinked_row.items():
        if column != "indexed_at":
            assert scanned_row[column] == value, column
    assert env.maintenance.get_fingerprint(prepared.source_id) == relinked_fp

    assert env.maintenance.undo(relinked.history_id) is None

    after = _database_snapshot(env.database)
    for table in _USER_TABLES:
        if table == "maintenance_history":
            continue
        assert after[table] == relinked.before[table], table
    rows = {row["id"]: row for row in _item_rows(env.database)}
    assert rows[prepared.source_id]["name"] == "Old Game"
    assert rows[prepared.source_id]["is_missing"] == 1
    before_rows = {row["id"]: row for row in relinked.before["library_items"]}
    assert rows[prepared.source_id]["indexed_at"] == before_rows[prepared.source_id]["indexed_at"]
    assert rows[prepared.candidate_id]["name"] == "New Game"
    assert rows[prepared.candidate_id]["is_missing"] == 0
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is not None
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is not None

    search_text = _item_search_text(env.database)
    assert "Old Game" in search_text[prepared.source_id]
    assert "New Game" in search_text[prepared.candidate_id]
    assert "New Game" not in search_text[prepared.source_id]


def test_undo_item_relink_requires_newer_item_changes_to_be_reverted(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    prepared = relinked.prepared
    relinked_snapshot = _database_snapshot(env.database)

    # A newer change to the relinked item must block the older undo.
    env.library.set_rating(prepared.source_id, 4)
    changed_snapshot = _database_snapshot(env.database)
    with pytest.raises(MaintenanceError):
        env.maintenance.undo(relinked.history_id)
    assert _database_snapshot(env.database) == changed_snapshot
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is None
    assert (
        next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)["name"]
        == "New Game"
    )

    # Reverting that newer change restores the exact after_json state, so the
    # undo is allowed again.
    env.library.set_rating(prepared.source_id, 0)
    assert _database_snapshot(env.database) == relinked_snapshot
    env.maintenance.undo(relinked.history_id)
    rows = {row["id"]: row for row in _item_rows(env.database)}
    assert rows[prepared.source_id]["name"] == "Old Game"
    assert rows[prepared.source_id]["is_missing"] == 1
    assert prepared.candidate_id in rows


def test_undo_item_relink_rolls_back_when_candidate_id_is_in_use(tmp_path, resolver_class) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    prepared = relinked.prepared
    source_row = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    _execute(
        env.database,
        """
        INSERT INTO library_items (
            id, root_id, relative_path, name, title, category, kind, indexed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            prepared.candidate_id,
            source_row["root_id"],
            "Somewhere Else",
            "Somewhere Else",
            "Somewhere Else",
            "games",
            "folder",
            _STAMP,
        ),
    )
    before = _database_snapshot(env.database)

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(relinked.history_id)

    assert _database_snapshot(env.database) == before
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is None
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is None


def test_undo_item_relink_rolls_back_when_previous_path_is_occupied(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    prepared = relinked.prepared
    # Simulate a fresh scan that created an item at the old item's old path.
    _execute(
        env.database,
        """
        INSERT INTO library_items (
            root_id, relative_path, name, title, category, kind, indexed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            prepared.root.id,
            "Old Game",
            "Old Game Again",
            "Old Game Again",
            "games",
            "folder",
            _STAMP,
        ),
    )
    before = _database_snapshot(env.database)

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(relinked.history_id)

    assert _database_snapshot(env.database) == before
    item = next(row for row in _item_rows(env.database) if row["id"] == prepared.source_id)
    assert item["name"] == "New Game"
    assert item["is_missing"] == 0
    assert item["missing_at"] is None
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is None
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is None


def test_undo_item_relink_rejects_corrupted_snapshot(tmp_path, resolver_class) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    _execute(
        env.database,
        "UPDATE maintenance_history SET before_json = ? WHERE id = ?",
        (
            json.dumps({"item": {"id": relinked.prepared.source_id}, "candidate": {}}),
            relinked.history_id,
        ),
    )
    before = _database_snapshot(env.database)

    with pytest.raises(MaintenanceError):
        env.maintenance.undo(relinked.history_id)

    assert _database_snapshot(env.database) == before
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is None


def test_undo_item_relink_restores_fingerprint_freshness_snapshot(tmp_path, resolver_class) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    prepared = relinked.prepared
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    before = json.loads(record["before_json"])
    stored_snapshot = before["candidate_fingerprint"]
    assert "source_size_bytes" in stored_snapshot
    assert "source_modified_ns" in stored_snapshot
    assert isinstance(stored_snapshot["source_modified_ns"], int)
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is None

    assert env.maintenance.undo(relinked.history_id) is None

    restored = next(
        row
        for row in _table_rows(env.database, "library_item_fingerprints")
        if row["item_id"] == prepared.candidate_id
    )
    before_row = next(
        row
        for row in relinked.before["library_item_fingerprints"]
        if row["item_id"] == prepared.candidate_id
    )
    assert restored == before_row
    assert restored["source_size_bytes"] is None
    assert restored["source_modified_ns"] == stored_snapshot["source_modified_ns"]


def test_undo_item_relink_accepts_legacy_fingerprint_snapshot_without_freshness(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env
    prepared = relinked.prepared
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    before = json.loads(record["before_json"])
    legacy_snapshot = dict(before["candidate_fingerprint"])
    legacy_snapshot.pop("source_size_bytes", None)
    legacy_snapshot.pop("source_modified_ns", None)
    before["candidate_fingerprint"] = legacy_snapshot
    _execute(
        env.database,
        "UPDATE maintenance_history SET before_json = ? WHERE id = ?",
        (json.dumps(before), relinked.history_id),
    )

    assert env.maintenance.undo(relinked.history_id) is None

    restored = next(
        row
        for row in _table_rows(env.database, "library_item_fingerprints")
        if row["item_id"] == prepared.candidate_id
    )
    for field in ("item_id", "algo", "value", "file_count", "total_bytes", "computed_at"):
        assert restored[field] == legacy_snapshot[field]
    # Schema-v17 history has no freshness snapshot: the restored columns are
    # NULL and the row is treated as stale (to be rebuilt by the next refresh).
    assert restored["source_size_bytes"] is None
    assert restored["source_modified_ns"] is None
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is not None
    record = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record["undone_at"] is not None


# ------------------------------------------------------------------ list_history
def test_list_history_returns_newest_first_records_with_evidence_and_undone_state(
    tmp_path, resolver_class
) -> None:
    env = _make_library(tmp_path, resolver_class)
    first_dir = env.drive_a / "games"
    second_dir = env.drive_b / "games_v2"
    third_dir = env.drive_b / "archive" / "games_v3"
    first_dir.mkdir()
    second_dir.mkdir()
    third_dir.mkdir(parents=True)
    root = env.library.add_root("games", first_dir)
    assert env.maintenance.list_history() == []

    first_id = env.maintenance.relocate_root(root.id, second_dir)
    second_id = env.maintenance.relocate_root(root.id, third_dir)

    records = env.maintenance.list_history()
    assert [record.id for record in records] == [second_id, first_id]
    assert all(isinstance(record, MaintenanceHistoryRecord) for record in records)
    rows = {row["id"]: row for row in _history_rows(env.database)}
    for record in records:
        assert record.kind == "root_relocate"
        assert record.target_id == root.id
        assert record.created_at == rows[record.id]["created_at"]
        assert record.undone_at is None
        assert record.evidence == json.loads(rows[record.id]["evidence_json"])
    assert records[0].evidence is not None
    assert records[0].evidence["new_resolved_root"] == str(third_dir.resolve())
    assert records[1].evidence is not None
    assert records[1].evidence["new_resolved_root"] == str(second_dir.resolve())

    env.maintenance.undo(second_id)
    records = env.maintenance.list_history()
    assert [record.id for record in records] == [second_id, first_id]
    assert records[0].undone_at == next(
        row["undone_at"] for row in _history_rows(env.database) if row["id"] == second_id
    )
    assert records[0].undone_at is not None
    assert records[1].undone_at is None

    # Optional filters: only active records, only one kind, or a result limit.
    assert [record.id for record in env.maintenance.list_history(include_undone=False)] == [
        first_id
    ]
    assert [record.id for record in env.maintenance.list_history(kind="root_relocate")] == [
        second_id,
        first_id,
    ]
    assert env.maintenance.list_history(kind="item_relink") == []
    assert [record.id for record in env.maintenance.list_history(limit=1)] == [second_id]
    assert env.maintenance.list_history(limit=0) == []
    with pytest.raises(MaintenanceError):
        env.maintenance.list_history(limit=-1)


def test_list_history_exposes_relink_evidence_and_tolerates_bad_evidence(
    tmp_path, resolver_class
) -> None:
    relinked = _relinked_env(tmp_path, resolver_class)
    env = relinked.env

    [record] = env.maintenance.list_history()
    stored = next(row for row in _history_rows(env.database) if row["id"] == relinked.history_id)
    assert record.id == relinked.history_id
    assert record.kind == "item_relink"
    assert record.target_id == relinked.prepared.source_id
    assert record.created_at == stored["created_at"]
    assert record.undone_at is None
    assert record.evidence == json.loads(stored["evidence_json"])
    assert record.evidence is not None
    assert record.evidence["match"] == "fingerprint"
    assert record.evidence["candidate_id"] == relinked.prepared.candidate_id

    # A corrupted evidence blob must not hide the rest of the history row.
    _execute(
        env.database,
        "UPDATE maintenance_history SET evidence_json = ? WHERE id = ?",
        ("not json", relinked.history_id),
    )
    [broken] = env.maintenance.list_history()
    assert broken.id == relinked.history_id
    assert broken.evidence is None
    assert broken.kind == "item_relink"
