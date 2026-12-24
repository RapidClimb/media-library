"""N-04 reading / watch queues: service, progress, ordering, and session undo."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.playback.completion import PlaybackCompletion
from media_library.reading_lists import ReadingListError, ReadingListsService
from media_library.undo import (
    UndoService,
    record_reading_list_change,
)


def _write(path: Path, data: bytes = b"x" * 12) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha" / "a.txt")
    _write(home / "游戏" / "Beta" / "b.txt")
    _write(home / "视频" / "Clip.mp4")
    _write(home / "图片" / "Pics" / "01.png", b"png")
    context = bootstrap(home, console_log=False, online_metadata=False)
    context.library.scan(["games", "videos", "images"])
    return context


def _items(context) -> dict[str, int]:
    return {item.name: item.id for item in context.library.list_items()}


def _save_reading(
    context, item_id: int, percent: float, updated: str = "2026-12-24T10:00:00+00:00"
) -> None:
    with context.database.connection() as connection:
        connection.execute(
            """
            INSERT INTO reading_positions
                (path_key, locator, percent, updated_at, item_id, relative_path)
            VALUES (?, 'p1', ?, ?, ?, 'a.txt')
            ON CONFLICT(path_key) DO UPDATE SET percent = excluded.percent,
                updated_at = excluded.updated_at, item_id = excluded.item_id
            """,
            (f"item:{item_id}:a.txt", percent, updated, item_id),
        )
        connection.commit()


def _save_playback(context, item_id: int, position: float, duration: float) -> None:
    with context.database.connection() as connection:
        connection.execute(
            """
            INSERT INTO playback_positions
                (item_id, media_relative_path, position_seconds, duration_seconds, updated_at)
            VALUES (?, 'clip.mp4', ?, ?, '2026-12-24T10:00:00+00:00')
            ON CONFLICT(item_id) DO UPDATE SET position_seconds = excluded.position_seconds,
                duration_seconds = excluded.duration_seconds
            """,
            (item_id, position, duration),
        )
        connection.commit()


def _order(context, list_id: int) -> list[int]:
    return [
        member.item_id for member in ReadingListsService(context.database).list_members(list_id)
    ]


# --------------------------------------------------------------------------- CRUD


def test_queue_crud_and_persistent_names(tmp_path: Path) -> None:
    context = _context(tmp_path)
    service = context.reading_lists
    assert service.list_lists() == []

    first = service.create_list("  周末待看  ")
    second = service.create_list("Reading night")
    assert first.name == "周末待看"
    assert [record.id for record in service.list_lists()] == [first.id, second.id]

    with pytest.raises(ReadingListError):
        service.create_list("周末待看")
    with pytest.raises(ReadingListError):
        service.create_list("reading NIGHT")
    with pytest.raises(ReadingListError):
        service.create_list("   ")

    renamed = service.rename_list(second.id, "Night list")
    assert renamed.name == "Night list"
    with pytest.raises(ReadingListError):
        service.rename_list(second.id, "周末待看")
    with pytest.raises(ReadingListError):
        service.rename_list(99999, "missing")

    reopened = ReadingListsService(context.database)
    assert [record.name for record in reopened.list_lists()] == ["周末待看", "Night list"]

    reopened.delete_list(first.id)
    assert [record.name for record in reopened.list_lists()] == ["Night list"]
    with pytest.raises(ReadingListError):
        reopened.delete_list(first.id)


# --------------------------------------------------------------------------- members


def test_add_remove_members_keep_order_and_skip_duplicates(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    alpha, beta, clip = items["Alpha"], items["Beta"], items["Clip.mp4"]
    service = context.reading_lists
    queue = service.create_list("Order")

    added = service.add_items_with_snapshot(queue.id, [beta, alpha, beta])
    assert added.success_count == 2
    assert added.skipped_count == 0
    assert added.item_ids == (beta, alpha)
    assert _order(context, queue.id) == [beta, alpha]

    again = service.add_items_with_snapshot(queue.id, [alpha, clip])
    assert again.success_count == 1
    assert again.skipped_count == 1
    assert _order(context, queue.id) == [beta, alpha, clip]

    removed = service.remove_items_with_snapshot(queue.id, [alpha, 424242])
    assert removed.success_count == 1
    assert removed.skipped_count == 1
    assert _order(context, queue.id) == [beta, clip]

    with pytest.raises(ReadingListError):
        service.add_items_with_snapshot(queue.id, [999999])


def test_rename_queue_keeps_members_and_delete_cascades(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Before")
    service.add_items(queue.id, [items["Alpha"], items["Beta"]])

    service.rename_list(queue.id, "After")
    assert len(service.list_members(queue.id)) == 2

    # Library items survive queue deletion.
    service.delete_list(queue.id)
    assert len(context.library.list_items()) == 4


def test_missing_member_stays_as_placeholder_until_removed(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Missing")
    service.add_items(queue.id, [items["Alpha"], items["Beta"]])
    with context.database.connection() as connection:
        connection.execute(
            "UPDATE library_items SET is_missing = 1, missing_at = '2026-12-24T10:00:00+00:00' "
            "WHERE id = ?",
            (items["Alpha"],),
        )
        connection.commit()

    members = service.list_members(queue.id)
    assert [member.item_id for member in members] == [items["Alpha"], items["Beta"]]
    assert members[0].is_missing is True
    assert members[1].is_missing is False
    assert members[0].effective_title == "Alpha"

    # A missing member is never chosen as the next item.
    assert service.next_member(queue.id).item_id == items["Beta"]

    removed = service.remove_items_with_snapshot(queue.id, [items["Alpha"]])
    assert removed.success_count == 1
    assert [member.item_id for member in service.list_members(queue.id)] == [items["Beta"]]


def test_reorder_requires_exact_membership(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Reorder")
    service.add_items(queue.id, [items["Alpha"], items["Beta"], items["Clip.mp4"]])

    with pytest.raises(ReadingListError):
        service.reorder_items_with_snapshot(queue.id, [items["Alpha"], items["Beta"]])
    with pytest.raises(ReadingListError):
        service.reorder_items_with_snapshot(
            queue.id, [items["Alpha"], items["Beta"], items["Beta"]]
        )
    assert _order(context, queue.id) == [items["Alpha"], items["Beta"], items["Clip.mp4"]]

    reordered = service.reorder_items_with_snapshot(
        queue.id, [items["Clip.mp4"], items["Alpha"], items["Beta"]]
    )
    assert reordered.success_count == 3
    assert _order(context, queue.id) == [items["Clip.mp4"], items["Alpha"], items["Beta"]]
    assert [member.sort_order for member in service.list_members(queue.id)] == [0, 1, 2]

    unchanged = service.reorder_items_with_snapshot(
        queue.id, [items["Clip.mp4"], items["Alpha"], items["Beta"]]
    )
    assert unchanged.success_count == 0
    assert unchanged.skipped_count == 3


# --------------------------------------------------------------------------- progress


def test_progress_next_item_and_queue_never_writes_progress(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    alpha, beta, clip, pics = items["Alpha"], items["Beta"], items["Clip.mp4"], items["Pics"]
    service = context.reading_lists
    queue = service.create_list("Progress")
    service.add_items(queue.id, [alpha, beta, clip, pics])

    _save_reading(context, alpha, 40.0)
    _save_reading(context, beta, 100.0)
    _save_playback(context, clip, 30.0, 120.0)
    PlaybackCompletion(context.database).mark_completed(pics)

    with context.database.connection() as connection:
        before = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            for table in ("reading_positions", "playback_positions", "playback_completion")
        }

    members = {member.item_id: member for member in service.list_members(queue.id)}
    assert members[alpha].progress_kind == "in_progress"
    assert members[alpha].progress_percent == pytest.approx(40.0)
    assert members[beta].progress_kind == "completed"
    assert members[clip].progress_kind == "in_progress"
    assert members[clip].progress_percent == pytest.approx(25.0)
    assert members[pics].progress_kind == "completed"
    assert service.next_member(queue.id).item_id == alpha

    # Queue edits and undo never write any item progress/state tables.
    added = service.add_items_with_snapshot(queue.id, [])
    assert added.success_count == 0
    record = record_reading_list_change(
        service, context.undo, service.remove_items_with_snapshot(queue.id, [alpha])
    )
    assert context.undo.undo_latest().ok
    record_reading_list_change(
        service,
        context.undo,
        service.reorder_items_with_snapshot(queue.id, [pics, clip, beta, alpha]),
    )
    assert context.undo.undo_latest().ok
    assert record.undoable is True

    with context.database.connection() as connection:
        after = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            for table in ("reading_positions", "playback_positions", "playback_completion")
        }
    assert [tuple(row) for row in before["reading_positions"]] == [
        tuple(row) for row in after["reading_positions"]
    ]
    assert [tuple(row) for row in before["playback_positions"]] == [
        tuple(row) for row in after["playback_positions"]
    ]
    assert [tuple(row) for row in before["playback_completion"]] == [
        tuple(row) for row in after["playback_completion"]
    ]
    # Only queue tables changed.
    assert _order(context, queue.id) == [alpha, beta, clip, pics]


def test_next_item_is_none_when_everything_is_finished_or_missing(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Done")
    service.add_items(queue.id, [items["Alpha"], items["Beta"]])
    _save_reading(context, items["Alpha"], 99.8)
    with context.database.connection() as connection:
        connection.execute(
            "UPDATE library_items SET is_missing = 1, missing_at = '2026-12-24T10:00:00+00:00' "
            "WHERE id = ?",
            (items["Beta"],),
        )
        connection.commit()
    assert service.next_member(queue.id) is None


# --------------------------------------------------------------------------- undo


def test_add_undo_restores_membership_and_order(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Add undo")
    service.add_items(queue.id, [items["Beta"]])

    result = service.add_items_with_snapshot(queue.id, [items["Alpha"], items["Clip.mp4"]])
    receipt = record_reading_list_change(service, context.undo, result)
    assert receipt.action == "reading_list_add"
    assert receipt.success == 2
    assert receipt.undoable is True
    assert receipt.arg("name") == "Add undo"
    assert _order(context, queue.id) == [items["Beta"], items["Alpha"], items["Clip.mp4"]]

    outcome = context.undo.undo_latest()
    assert outcome.ok is True
    assert _order(context, queue.id) == [items["Beta"]]
    assert context.undo.latest() is None


def test_remove_undo_restores_rows_including_missing(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Remove undo")
    service.add_items(queue.id, [items["Alpha"], items["Beta"], items["Clip.mp4"]])
    with context.database.connection() as connection:
        connection.execute(
            "UPDATE library_items SET is_missing = 1, missing_at = '2026-12-24T10:00:00+00:00' "
            "WHERE id = ?",
            (items["Beta"],),
        )
        connection.commit()

    result = service.remove_items_with_snapshot(queue.id, [items["Alpha"], items["Beta"]])
    receipt = record_reading_list_change(service, context.undo, result)
    assert receipt.action == "reading_list_remove"
    assert receipt.success == 2
    assert _order(context, queue.id) == [items["Clip.mp4"]]

    assert context.undo.undo_latest().ok is True
    assert _order(context, queue.id) == [items["Alpha"], items["Beta"], items["Clip.mp4"]]
    assert service.list_members(queue.id)[1].is_missing is True


def test_reorder_undo_restores_previous_order(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Reorder undo")
    service.add_items(queue.id, [items["Alpha"], items["Beta"], items["Clip.mp4"]])

    result = service.reorder_items_with_snapshot(
        queue.id, [items["Clip.mp4"], items["Beta"], items["Alpha"]]
    )
    receipt = record_reading_list_change(service, context.undo, result)
    assert receipt.action == "reading_list_reorder"
    assert receipt.success == 3
    assert context.undo.undo_latest().ok is True
    assert _order(context, queue.id) == [items["Alpha"], items["Beta"], items["Clip.mp4"]]


def test_undo_conflict_rules(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Conflict")
    service.add_items(queue.id, [items["Alpha"]])

    # A later membership change in the same domain invalidates the old token.
    result = service.add_items_with_snapshot(queue.id, [items["Beta"]])
    record_reading_list_change(service, context.undo, result)
    service.add_items(queue.id, [items["Clip.mp4"]])
    assert context.undo.undo_latest().reason_key == "undo.error.changed"
    assert _order(context, queue.id) == [items["Alpha"], items["Beta"], items["Clip.mp4"]]

    # Deleting the queue reports list_missing.
    fresh = ReadingListsService(context.database)
    fresh.undo = UndoService()
    doomed = fresh.create_list("Doomed")
    result = fresh.add_items_with_snapshot(doomed.id, [items["Beta"]])
    record_reading_list_change(fresh, fresh.undo, result)
    fresh.delete_list(doomed.id)
    assert fresh.undo.undo_latest().reason_key == "undo.error.list_missing"

    # Deleting an affected library item reports item_missing and never resurrects it.
    other = ReadingListsService(context.database)
    target = other.create_list("Item gone")
    other.undo = UndoService()
    result = other.add_items_with_snapshot(target.id, [items["Alpha"]])
    record_reading_list_change(other, other.undo, result)
    with context.database.connection() as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (items["Alpha"],))
        connection.commit()
    assert other.undo.undo_latest().reason_key == "undo.error.item_missing"


def test_undo_requires_matching_after_state_and_only_latest_token(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Token")
    service.add_items(queue.id, [items["Alpha"]])

    first = service.add_items_with_snapshot(queue.id, [items["Beta"]])
    second = service.add_items_with_snapshot(queue.id, [items["Clip.mp4"]])
    record_reading_list_change(service, context.undo, first)
    record_reading_list_change(service, context.undo, second)
    assert context.undo.latest().action == "reading_list_add"
    assert context.undo.undo_latest().ok is True
    assert _order(context, queue.id) == [items["Alpha"], items["Beta"]]
    assert context.undo.undo_latest().ok is False
    assert context.undo.latest() is None


def test_new_session_has_no_undo_tokens(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    service = context.reading_lists
    queue = service.create_list("Session")
    result = service.add_items_with_snapshot(queue.id, [items["Alpha"]])
    record_reading_list_change(service, context.undo, result)
    restarted = bootstrap(tmp_path / "home", console_log=False, online_metadata=False)
    assert restarted.undo.latest() is None
    assert restarted.undo.undo_latest().reason_key == "undo.error.unavailable"
    assert _order(restarted, queue.id) == [items["Alpha"]]
