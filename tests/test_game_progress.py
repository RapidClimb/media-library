"""N-12 F1/F2: game progress service, catalog filters/sorts and export."""

from __future__ import annotations

import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState
from media_library.game_progress import (
    FILTER_GAME_STATUSES,
    GAME_PROGRESS_SORT_ORDER,
    GAME_PROGRESS_STATUSES,
    GameProgressError,
    GameProgressRecord,
    GameProgressService,
)
from media_library.library import LibraryError
from media_library.undo import UndoService, record_game_progress_change


def _write(path: Path, data: bytes = b"MZ") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _env(
    tmp_path: Path, names: tuple[str, ...] = ("Alpha", "Beta", "Gamma")
) -> tuple[object, dict]:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    for name in names:
        _write(home / "游戏" / name / f"{name}.exe")
    _write(home / "番剧" / "Show" / "ep 1.mp4", b"video")
    context.library.scan(["games", "anime"])
    games = {item.name: item for item in context.library.list_items("games")}
    return context, games


def _rows(context, item_id: int) -> tuple[tuple[int, str, str], ...]:
    with closing(context.database.connect()) as connection:
        rows = connection.execute(
            "SELECT item_id, status, updated_at FROM game_progress WHERE item_id = ?",
            (item_id,),
        ).fetchall()
    return tuple((int(row["item_id"]), str(row["status"]), str(row["updated_at"])) for row in rows)


def test_game_progress_service_validates_snapshots_and_clear(tmp_path: Path) -> None:
    context, games = _env(tmp_path)
    service = context.game_progress
    assert isinstance(service, GameProgressService)
    alpha = games["Alpha"]
    beta = games["Beta"]
    show = next(item for item in context.library.list_items("anime") if item.name == "Show")

    assert service.get(alpha.id) is None
    assert service.status_for(alpha.id) is None
    with pytest.raises(GameProgressError) as excinfo:
        service.set_status(alpha.id, "finished")
    assert excinfo.value.code == "invalid_status"
    with pytest.raises(GameProgressError) as excinfo:
        service.set_status(999_999, "planned")
    assert excinfo.value.code == "item_missing"
    with pytest.raises(GameProgressError) as excinfo:
        service.set_status(show.id, "planned")
    assert excinfo.value.code == "not_game"
    assert _rows(context, alpha.id) == ()
    assert service.revision == 0

    first = service.set_status(alpha.id, "planned")
    assert first.action == "set"
    assert first.success_count == 1 and first.skipped_count == 0
    assert first.before == ()
    assert len(first.after) == 1
    assert first.after[0].item_id == alpha.id and first.after[0].status == "planned"
    assert first.after[0].updated_at
    assert first.revision == service.revision == 1
    record = service.get(alpha.id)
    assert isinstance(record, GameProgressRecord)
    assert record.status == "planned"
    planned_rows = _rows(context, alpha.id)

    same = service.set_status(alpha.id, "planned")
    assert same.action == "set"
    assert (same.success_count, same.skipped_count) == (0, 1)
    assert same.revision == 1
    assert _rows(context, alpha.id) == planned_rows

    changed = service.set_status(alpha.id, "cleared")
    assert (changed.success_count, changed.skipped_count) == (1, 0)
    assert [record.status for record in changed.before] == ["planned"]
    assert [record.status for record in changed.after] == ["cleared"]
    assert changed.revision == 2

    clear_missing = service.set_status(beta.id, None)
    assert clear_missing.action == "clear"
    assert (clear_missing.success_count, clear_missing.skipped_count) == (0, 1)
    assert clear_missing.revision == 2

    cleared = service.set_status(alpha.id, None)
    assert cleared.action == "clear"
    assert (cleared.success_count, cleared.skipped_count) == (1, 0)
    assert [record.status for record in cleared.before] == ["cleared"]
    assert cleared.after == ()
    assert service.get(alpha.id) is None
    assert clear_missing.revision == 2
    assert cleared.revision == 3


def test_game_progress_receipts_undo_latest_only_restart_and_conflicts(tmp_path: Path) -> None:
    context, games = _env(tmp_path)
    service = context.game_progress
    undo = context.undo
    assert isinstance(undo, UndoService)
    alpha = games["Alpha"]
    beta = games["Beta"]
    gamma = games["Gamma"]

    planned = service.set_status(alpha.id, "planned")
    receipt = record_game_progress_change(service, undo, planned)
    assert receipt.action == "game_progress_set_planned"
    assert receipt.undoable is True and receipt.undo_id == undo.latest().id
    outcome = undo.undo_latest()
    assert outcome.ok is True
    assert service.get(alpha.id) is None
    assert _rows(context, alpha.id) == ()
    assert undo.latest() is None

    # Latest-only: setting a second status replaces the first undo token.
    service.set_status(alpha.id, "in_progress")
    record_game_progress_change(service, undo, service.set_status(alpha.id, "completed"))
    assert undo.latest() is not None
    assert undo.undo_latest().ok is True
    restored = service.get(alpha.id)
    assert restored is not None and restored.status == "in_progress"
    assert undo.undo_latest().ok is False

    # Clearing keeps a snapshot; undo restores the exact previous timestamp.
    cleared_before = service.set_status(beta.id, "cleared")
    before_rows = _rows(context, beta.id)
    undo.clear()
    clearing = service.set_status(beta.id, None)
    assert clearing.before == cleared_before.after
    receipt = record_game_progress_change(service, undo, clearing)
    assert receipt.action == "game_progress_clear" and receipt.undoable is True
    assert service.get(beta.id) is None
    assert undo.undo_latest().ok is True
    assert _rows(context, beta.id) == before_rows

    # Another write in this domain invalidates the pending token.
    undo.clear()
    pending = service.set_status(gamma.id, "dropped")
    record_game_progress_change(service, undo, pending)
    service.set_status(alpha.id, "planned")
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.changed"
    assert service.status_for(gamma.id) == "dropped"

    # Deleting the item makes the conflict explicit.
    undo.clear()
    token = service.set_status(gamma.id, "planned")
    record_game_progress_change(service, undo, token)
    with closing(context.database.connect()) as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (gamma.id,))
        connection.commit()
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.item_missing"

    # Undo tokens are session-only; a restarted context starts empty.
    restarted = bootstrap(tmp_path / "other_home", console_log=False)
    assert restarted.undo.latest() is None
    assert restarted.game_progress.revision == 0


def test_game_progress_filters_sorts_and_paged_sql_match_memory(tmp_path: Path) -> None:
    names = ("G1", "G2", "G3", "G4", "G5", "G6")
    context, games = _env(tmp_path, names)
    service = context.game_progress
    statuses = {
        "G1": "planned",
        "G2": "in_progress",
        "G3": "cleared",
        "G4": "completed",
        "G5": "dropped",
        "G6": None,
    }
    for name in names:
        status = statuses[name]
        if status is not None:
            service.set_status(games[name].id, status)
    show = next(item for item in context.library.list_items("anime") if item.name == "Show")
    assert service.status_for(show.id) is None

    library = context.library
    listed = {item.name: item for item in library.list_items("games")}
    assert listed["G3"].game_status == "cleared"
    assert listed["G3"].game_updated_at
    assert listed["G6"].game_status is None
    assert listed["G6"].game_last_started_at is None

    expected_filters = {
        "unset": {"G6"},
        "planned": {"G1"},
        "in_progress": {"G2"},
        "cleared": {"G3"},
        "completed": {"G4"},
        "dropped": {"G5"},
    }
    for filter_value, expected in expected_filters.items():
        assert {
            item.name for item in library.list_items("games", game_status=filter_value)
        } == expected
        page = library.query_items_page(category="games", game_status=filter_value, limit=50)
        assert {item.name for item in page.items} == expected
        assert page.total == len(expected)
        assert library.count_items("games", game_status=filter_value) == len(expected)
    assert {item.name for item in library.list_items("games", game_status="all")} == set(names)
    with pytest.raises(LibraryError):
        library.list_items("games", game_status="invalid")
    with pytest.raises(LibraryError):
        library.query_items_page(category="games", game_status="invalid")
    assert {item.name for item in library.list_items("anime", game_status="unset")} == {"Show"}
    assert library.list_items("anime", game_status="cleared") == []

    # game_status sort: planned -> in_progress -> cleared -> completed -> dropped -> unset.
    memory_order = [item.name for item in library.list_items("games", sort="game_status")]
    assert memory_order == ["G1", "G2", "G3", "G4", "G5", "G6"]
    sql_order: list[str] = []
    for offset in range(0, len(names), 2):
        page = library.query_items_page(
            category="games", sort="game_status", limit=2, offset=offset
        )
        sql_order.extend(item.name for item in page.items)
    assert sql_order == memory_order
    assert library.query_items_page(category="games", sort="game_status", limit=2).total == 6
    assert [
        item.name for item in library.list_items("games", sort="game_status", limit=2, offset=4)
    ] == ["G5", "G6"]

    # game_recent sort uses the latest recorded session and puts never-launched last.
    for name, started in (
        ("G1", "2026-12-21T10:00:00+00:00"),
        ("G2", "2026-12-22T10:00:00+00:00"),
        ("G4", "2026-12-20T10:00:00+00:00"),
    ):
        context.games.record_session(
            games[name].id,
            started,
            "2026-12-22T12:00:00+00:00",
            30.0,
            f"{name}.exe",
            0,
        )
    recent_memory = [item.name for item in library.list_items("games", sort="game_recent")]
    assert recent_memory[:3] == ["G2", "G1", "G4"]
    assert set(recent_memory[3:]) == {"G3", "G5", "G6"}
    recent_sql: list[str] = []
    for offset in range(0, len(names), 2):
        page = library.query_items_page(
            category="games", sort="game_recent", limit=2, offset=offset
        )
        recent_sql.extend(item.name for item in page.items)
    assert recent_sql == recent_memory
    recent = {item.name: item for item in library.list_items("games", sort="game_recent")}
    assert recent["G2"].game_last_started_at == "2026-12-22T10:00:00+00:00"

    # Filter state round-trips while keeping the default view-state dict unchanged.
    default_state = LibraryFilterState()
    assert default_state.game_status == "all"
    assert default_state.advanced_active is False
    assert "game_status" not in default_state.to_dict()
    custom = replace(default_state, game_status="cleared")
    assert custom.advanced_active is True
    assert custom.to_dict()["game_status"] == "cleared"
    restored = LibraryFilterState.from_dict(custom.to_dict())
    assert restored.game_status == "cleared"
    assert LibraryFilterState.from_dict({"game_status": "bogus"}).game_status == "all"
    assert FILTER_GAME_STATUSES == ("all", "unset", *GAME_PROGRESS_STATUSES)
    assert GAME_PROGRESS_SORT_ORDER == ("planned", "in_progress", "cleared", "completed", "dropped")


def test_game_progress_is_exported_in_portable_metadata(tmp_path: Path) -> None:
    context, games = _env(tmp_path, ("Quest",))
    alpha = games["Quest"]
    context.game_progress.set_status(alpha.id, "cleared")
    path = context.backup_service.export_metadata()
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload["tables"]["game_progress"]
    assert len(rows) == 1
    assert rows[0]["item_id"] == alpha.id
    assert rows[0]["status"] == "cleared"
    assert rows[0]["updated_at"]
    with closing(context.database.connect()) as connection:
        version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    assert version == 25
