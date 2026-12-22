"""Stage 4 batch 2 (D): operation receipts and session-only undo snapshots."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QDialog

from media_library.app import bootstrap
from media_library.collections import CollectionService
from media_library.playback.completion import PlaybackCompletion
from media_library.tagging import TagManualRow, TagService
from media_library.ui.collection_picker_dialog import AddToCollectionDialog
from media_library.ui.collections_dialog import CollectionItemPickerDialog, CollectionsDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.metadata_batch_dialog import MetadataBatchDialog
from media_library.ui.tag_picker_dialog import TagAssignmentDialog
from media_library.undo import (
    OperationReceipt,
    UndoService,
    record_collection_change,
    record_completion_change,
    record_tag_change,
)


def _write(path: Path, size: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _library_items(context, home: Path):
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    _write(home / "游戏" / "Beta" / "b.txt", 12)
    _write(home / "游戏" / "Gamma" / "c.txt", 14)
    _write(home / "视频" / "Clip.mp4", 16)
    context.library.scan()
    return {item.name: item for item in context.library.list_items()}


def _manual_rows(context, item_id: int) -> tuple[TagManualRow, ...]:
    with context.database.connection() as connection:
        rows = connection.execute(
            """
            SELECT item_id, tag_id, created_at FROM item_tags
            WHERE origin = 'manual' AND item_id = ? ORDER BY item_id, tag_id
            """,
            (item_id,),
        ).fetchall()
    return tuple(
        TagManualRow(int(row["item_id"]), int(row["tag_id"]), str(row["created_at"]))
        for row in rows
    )


def _tag_origins(context, item_id: int, tag_id: int) -> set[str]:
    with context.database.connection() as connection:
        rows = connection.execute(
            "SELECT origin FROM item_tags WHERE item_id = ? AND tag_id = ?",
            (item_id, tag_id),
        ).fetchall()
    return {str(row["origin"]) for row in rows}


def _membership_rows(context, collection_id: int) -> tuple[tuple[int, str, int], ...]:
    with context.database.connection() as connection:
        rows = connection.execute(
            """
            SELECT item_id, added_at, sort_order FROM collection_items
            WHERE collection_id = ? ORDER BY sort_order, added_at, item_id
            """,
            (collection_id,),
        ).fetchall()
    return tuple((int(r["item_id"]), str(r["added_at"]), int(r["sort_order"])) for r in rows)


def _collection_meta(context, collection_id: int) -> tuple[str, int | None]:
    with context.database.connection() as connection:
        row = connection.execute(
            "SELECT updated_at, cover_item_id FROM collections WHERE id = ?", (collection_id,)
        ).fetchone()
    cover = row["cover_item_id"]
    return str(row["updated_at"]), (int(cover) if cover is not None else None)


def _completion_rows(context, item_id: int) -> tuple[tuple[int, str, str], ...]:
    with context.database.connection() as connection:
        rows = connection.execute(
            "SELECT item_id, completed_at, updated_at FROM playback_completion WHERE item_id = ?",
            (item_id,),
        ).fetchall()
    return tuple((int(r["item_id"]), str(r["completed_at"]), str(r["updated_at"])) for r in rows)


# --------------------------------------------------------------------------- domain undo


def test_tag_snapshots_counts_undo_conflict_and_source_separation(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    items = _library_items(context, tmp_path / "home")
    alpha, beta = items["Alpha"], items["Beta"]
    tags = context.tags
    t1 = tags.create_tag("RPG", "items")
    t2 = tags.create_tag("PC", "items")
    undo = context.undo
    assert isinstance(undo, UndoService)
    assert isinstance(tags, TagService)

    tags.set_metadata_tags(alpha.id, [t1.id])
    result = tags.apply_manual_tag_change([alpha.id, beta.id], [t1.id], action="add")
    assert result.action == "add"
    assert (result.success_count, result.skipped_count) == (2, 0)
    assert _tag_origins(context, alpha.id, t1.id) == {"manual", "metadata"}
    receipt = record_tag_change(tags, undo, result)
    assert receipt.action == "tag_add"
    assert receipt.undoable is True and receipt.undo_id == undo.latest().id
    assert undo.validate_latest() == ""

    outcome = undo.undo_latest()
    assert outcome.ok is True
    assert _manual_rows(context, alpha.id) == ()
    assert _manual_rows(context, beta.id) == ()
    # Undo never touches metadata-origin links.
    assert _tag_origins(context, alpha.id, t1.id) == {"metadata"}
    assert undo.latest() is None
    assert undo.undo_latest().reason_key == "undo.error.unavailable"

    # Remove manual links and restore them with exact timestamps; metadata stays.
    add_pc = tags.apply_manual_tag_change([alpha.id, beta.id], [t2.id], action="add")
    assert add_pc.success_count == 2
    tags.set_metadata_tags(alpha.id, [t1.id, t2.id])
    before_rows = _manual_rows(context, alpha.id)
    before_both = tuple(
        sorted(
            (*before_rows, *_manual_rows(context, beta.id)),
            key=lambda row: (row.item_id, row.tag_id),
        )
    )
    remove_pc = tags.apply_manual_tag_change([alpha.id, beta.id], [t2.id], action="remove")
    assert (remove_pc.success_count, remove_pc.skipped_count) == (2, 0)
    assert remove_pc.before == before_both
    assert _tag_origins(context, alpha.id, t2.id) == {"metadata"}
    receipt = record_tag_change(tags, undo, remove_pc)
    assert receipt.action == "tag_remove" and receipt.undoable is True
    assert undo.undo_latest().ok is True
    assert _manual_rows(context, alpha.id) == before_rows
    assert _tag_origins(context, alpha.id, t2.id) == {"manual", "metadata"}

    # Re-adding an existing pair is counted as skipped and does not create an undo token.
    undo.clear()
    skipped = tags.apply_manual_tag_change([alpha.id, beta.id], [t2.id], action="add")
    assert (skipped.success_count, skipped.skipped_count) == (0, 2)
    receipt = record_tag_change(tags, undo, skipped)
    assert receipt.undoable is False and undo.latest() is None

    # Single-item replace keeps unchanged timestamps and restores exactly on undo.
    replace = tags.replace_manual_tags_with_snapshot(alpha.id, [t1.id])
    assert replace.action == "replace"
    assert replace.success_count == 2 and replace.skipped_count == 0
    assert _tag_origins(context, alpha.id, t2.id) == {"metadata"}
    assert _tag_origins(context, alpha.id, t1.id) == {"manual", "metadata"}
    receipt = record_tag_change(tags, undo, replace)
    assert receipt.action == "tag_edit" and receipt.undoable is True
    assert undo.undo_latest().ok is True
    assert _manual_rows(context, alpha.id) == before_rows
    assert _tag_origins(context, alpha.id, t1.id) == {"metadata"}

    # Any later write in the tag domain invalidates the captured token.
    undo.clear()
    added = tags.apply_manual_tag_change([alpha.id], [t1.id], action="add")
    assert added.success_count == 1
    record_tag_change(tags, undo, added)
    tags.set_metadata_tags(beta.id, [t1.id])
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.changed"
    assert _tag_origins(context, alpha.id, t1.id) == {"manual", "metadata"}


def test_tag_undo_conflicts_when_tag_or_item_disappears(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    items = _library_items(context, tmp_path / "home")
    alpha, beta = items["Alpha"], items["Beta"]
    tags = context.tags
    tag = tags.create_tag("RPG", "items")
    result = tags.apply_manual_tag_change([alpha.id], [tag.id], action="add")
    record_tag_change(tags, context.undo, result)
    tags.delete_tag(tag.id)
    outcome = context.undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.tag_missing"
    assert context.undo.latest() is not None

    context.undo.clear()
    tag2 = tags.create_tag("PC", "items")
    added = tags.apply_manual_tag_change([beta.id], [tag2.id], action="add")
    assert added.success_count == 1
    record_tag_change(tags, context.undo, added)
    with context.database.connection() as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (beta.id,))
        connection.commit()
    assert tags.manual_tag_conflict(added) == "undo.error.item_missing"
    outcome = context.undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.item_missing"


def test_collection_snapshots_cover_order_cover_and_conflicts(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    items = _library_items(context, tmp_path / "home")
    alpha, beta, gamma = items["Alpha"], items["Beta"], items["Gamma"]
    collections = context.collections
    assert isinstance(collections, CollectionService)
    undo = context.undo
    record = collections.create_collection("合辑")
    created_meta = _collection_meta(context, record.id)

    added = collections.add_items_with_snapshot(record.id, [alpha.id, beta.id])
    assert (added.success_count, added.skipped_count) == (2, 0)
    assert added.before == ()
    membership_after = _membership_rows(context, record.id)
    assert [row[0] for row in membership_after] == [alpha.id, beta.id]
    receipt = record_collection_change(collections, undo, added)
    assert receipt.action == "collection_add" and receipt.arg("name") == "合辑"
    assert receipt.undoable is True
    assert undo.undo_latest().ok is True
    assert _membership_rows(context, record.id) == ()
    assert _collection_meta(context, record.id) == (
        added.before_updated_at,
        added.before_cover_item_id,
    )
    # Restoring the empty pre-state also restores the original updated_at.
    assert created_meta[0] == _collection_meta(context, record.id)[0]

    # Re-add, then add one duplicate + one new member: skipped is real.
    collections.add_items(record.id, [alpha.id, beta.id])
    before_more = _membership_rows(context, record.id)
    more = collections.add_items_with_snapshot(record.id, [beta.id, gamma.id])
    assert (more.success_count, more.skipped_count) == (1, 1)
    assert [row.item_id for row in more.before] == [alpha.id, beta.id]
    assert [row.item_id for row in more.after] == [alpha.id, beta.id, gamma.id]
    record_collection_change(collections, undo, more)
    assert undo.undo_latest().ok is True
    assert _membership_rows(context, record.id) == before_more
    assert _collection_meta(context, record.id) == (more.before_updated_at, None)

    # Remove members including the cover: cover clearing is transactional and undoable.
    collections.add_items(record.id, [gamma.id])
    collections.update_collection(record.id, cover_item_id=alpha.id)
    removed = collections.remove_items_with_snapshot(
        record.id, [alpha.id, beta.id], clear_cover_if_removed=True
    )
    assert (removed.success_count, removed.skipped_count) == (2, 0)
    assert removed.before_cover_item_id == alpha.id
    assert removed.after_cover_item_id is None
    assert [row.item_id for row in removed.after] == [gamma.id]
    assert _collection_meta(context, record.id)[1] is None
    receipt = record_collection_change(collections, undo, removed)
    assert receipt.action == "collection_remove" and receipt.arg("name") == "合辑"
    assert undo.undo_latest().ok is True
    assert [row[0] for row in _membership_rows(context, record.id)] == [
        alpha.id,
        beta.id,
        gamma.id,
    ]
    assert _membership_rows(context, record.id) == tuple(
        (row.item_id, row.added_at, row.sort_order) for row in removed.before
    )
    assert _collection_meta(context, record.id) == (removed.before_updated_at, alpha.id)

    # A newer rename bumps the domain revision and rejects the old undo token.
    undo.clear()
    token_result = collections.remove_items_with_snapshot(record.id, [alpha.id])
    assert token_result.success_count == 1
    record_collection_change(collections, undo, token_result)
    collections.update_collection(record.id, name="改名")
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.changed"
    assert alpha.id not in [row[0] for row in _membership_rows(context, record.id)]

    # Deleting the collection reports a specific conflict.
    other = collections.create_collection("会被删除")
    ok_add = collections.add_items_with_snapshot(other.id, [beta.id])
    record_collection_change(collections, undo, ok_add)
    collections.delete_collection(other.id)
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.collection_missing"

    # Removing a library item reports a specific conflict without overwriting anything.
    third = collections.create_collection("条目消失")
    ok_add2 = collections.add_items_with_snapshot(third.id, [gamma.id])
    assert ok_add2.success_count == 1
    record_collection_change(collections, undo, ok_add2)
    with context.database.connection() as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (gamma.id,))
        connection.commit()
    assert collections.collection_mutation_conflict(ok_add2) == "undo.error.item_missing"
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.item_missing"
    assert _membership_rows(context, third.id) == ()


def test_completion_snapshots_counts_undo_and_conflicts(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    items = _library_items(context, tmp_path / "home")
    alpha, beta, gamma = items["Alpha"], items["Beta"], items["Gamma"]
    completion = context.playback_completion
    assert isinstance(completion, PlaybackCompletion)
    undo = context.undo

    completion.mark_completed(alpha.id)
    initial_alpha = _completion_rows(context, alpha.id)
    undo.clear()
    mark = completion.set_completed_bulk([alpha.id, beta.id], completed=True)
    assert mark.action == "mark"
    assert (mark.success_count, mark.skipped_count) == (1, 1)
    assert len(mark.before) == 1 and len(mark.after) == 2
    assert _completion_rows(context, alpha.id) == initial_alpha  # existing row untouched
    receipt = record_completion_change(completion, undo, mark)
    assert receipt.action == "completion_mark" and receipt.undoable is True
    assert undo.undo_latest().ok is True
    assert _completion_rows(context, alpha.id) == initial_alpha
    assert _completion_rows(context, beta.id) == ()

    # Unmarking both rows restores exact completed_at / updated_at timestamps on undo.
    completion.set_completed_bulk([beta.id], completed=True)
    before_unmark = _completion_rows(context, alpha.id) + _completion_rows(context, beta.id)
    unmark = completion.set_completed_bulk([alpha.id, beta.id], completed=False)
    assert (unmark.success_count, unmark.skipped_count) == (2, 0)
    assert _completion_rows(context, alpha.id) == ()
    assert _completion_rows(context, beta.id) == ()
    receipt = record_completion_change(completion, undo, unmark)
    assert receipt.action == "completion_unmark" and receipt.undoable is True
    assert undo.undo_latest().ok is True
    restored = _completion_rows(context, alpha.id) + _completion_rows(context, beta.id)
    assert restored == before_unmark

    # Another completion write invalidates the pending token.
    undo.clear()
    mark_gamma = completion.set_completed_bulk([gamma.id], completed=True)
    assert mark_gamma.success_count == 1
    record_completion_change(completion, undo, mark_gamma)
    completion.mark_completed(alpha.id)
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.changed"
    assert _completion_rows(context, gamma.id) != ()

    # A deleted item is an explicit conflict.
    undo.clear()
    token = completion.set_completed_bulk([beta.id], completed=False)
    if token.success_count == 0:
        token = completion.set_completed_bulk([beta.id], completed=True)
    assert token.success_count == 1
    record_completion_change(completion, undo, token)
    with context.database.connection() as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (beta.id,))
        connection.commit()
    outcome = undo.undo_latest()
    assert outcome.ok is False and outcome.reason_key == "undo.error.item_missing"

    # A fresh bootstrap is a new session: no tokens survive a restart.
    restarted = bootstrap(tmp_path / "other_home", console_log=False)
    assert isinstance(restarted.undo, UndoService)
    assert restarted.undo.latest() is None
    assert restarted.undo.undo_latest().reason_key == "undo.error.unavailable"


# --------------------------------------------------------------------------- UI receipts


def _settle(qapp, window: MainWindow, timeout: float = 6.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        task_center = getattr(window, "_task_center", None)
        busy = bool(task_center and task_center.jobs.active_keys())
        fingerprints = bool(task_center and task_center.fingerprint_active)
        if not busy and not fingerprints and not window.text_index_active():
            break
        time.sleep(0.01)
    qapp.processEvents()


def _select_rows(qapp, window: MainWindow, rows: list[int]) -> None:
    selection = window._list_view.selectionModel()
    selection.clearSelection()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for row in rows:
        selection.select(window._model.index(row, 0), flags)
    selection.setCurrentIndex(
        window._model.index(rows[0], 0),
        QItemSelectionModel.SelectionFlag.NoUpdate,
    )
    window._update_selection_bar()
    qapp.processEvents()


def _row_named(window: MainWindow, name: str) -> int:
    return next(index for index, item in enumerate(window._model.items()) if item.name == name)


@pytest.fixture
def receipt_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    _write(home / "游戏" / "Beta" / "b.txt", 12)
    _write(home / "视频" / "Clip.mp4", 16)
    context.library.scan()
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    _settle(qapp, window)
    window._clear_selection()
    qapp.processEvents()
    yield window, context, home
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_receipt_bar_tag_undo_completion_conflict_and_collection_skip(
    qapp, receipt_window, monkeypatch
) -> None:
    window, context, _home = receipt_window
    t = context.translator.tr
    bar = window._receipt_bar
    assert bar.isHidden() is True

    tag = context.tags.create_tag("RPG", "items")

    def fake_tag_exec(dialog: TagAssignmentDialog):
        dialog._checks[tag.id].setChecked(True)
        dialog._submit()
        return dialog.result()

    monkeypatch.setattr(TagAssignmentDialog, "exec", fake_tag_exec)
    rows = [_row_named(window, "Alpha"), _row_named(window, "Beta")]
    _select_rows(qapp, window, rows)
    window._selection_bar.tags_button.click()
    qapp.processEvents()

    assert bar.isHidden() is False
    assert bar._action_label.text() == t("receipt.action.tag_add")
    assert bar._summary_label.text() == t("receipt.summary", success=2, skipped=0, failed=0)
    assert bar._undo_button.isHidden() is False and bar._undo_button.isEnabled() is True
    assert bar._retry_button.isHidden() is True
    assert bar._details_button.isHidden() is True
    assert context.undo.latest() is not None
    stack = window._stack
    assert bar.geometry().left() == 12
    assert bar.geometry().width() == max(280, stack.width() - 24)
    if not window._selection_bar.isHidden():
        assert bar.geometry().bottom() < window._selection_bar.geometry().top()

    alpha = next(item for item in window._model.items() if item.name == "Alpha")
    beta = next(item for item in window._model.items() if item.name == "Beta")
    assert _tag_origins(context, alpha.id, tag.id) == {"manual"}
    assert _tag_origins(context, beta.id, tag.id) == {"manual"}

    bar._undo_button.click()
    qapp.processEvents()
    assert bar.isHidden() is True
    assert _tag_origins(context, alpha.id, tag.id) == set()
    assert _tag_origins(context, beta.id, tag.id) == set()
    assert context.undo.latest() is None

    # Completion command -> receipt; a later domain write rejects the old undo with a reason.
    clip_row = _row_named(window, "Clip.mp4")
    _select_rows(qapp, window, [clip_row])
    window._selection_bar.complete_button.click()
    qapp.processEvents()
    clip = next(item for item in window._model.items() if item.name == "Clip.mp4")
    assert bar.isHidden() is False
    assert bar._action_label.text() == t("receipt.action.completion_mark")
    assert bar._summary_label.text() == t("receipt.summary", success=1, skipped=0, failed=0)
    assert bar._undo_button.isEnabled() is True
    context.playback_completion.mark_completed(alpha.id)  # unrelated completion-domain write
    bar._undo_button.click()
    qapp.processEvents()
    assert bar.isHidden() is False
    assert bar._status_label.isHidden() is False
    assert bar._status_label.text() == t("undo.error.changed")
    assert bar._undo_button.isEnabled() is False
    assert context.playback_completion.is_completed(clip.id) is True

    # Dismiss, then a collection add with one skipped existing member: details expand.
    bar._close_button.click()
    qapp.processEvents()
    assert bar.isHidden() is True
    collection = context.collections.create_collection("合辑")
    context.collections.add_items(collection.id, [alpha.id])
    opened: list[AddToCollectionDialog] = []

    def fake_collection_exec(dialog: AddToCollectionDialog):
        opened.append(dialog)
        dialog._list.setCurrentRow(0)
        dialog._add_selected()
        return dialog.result()

    monkeypatch.setattr(AddToCollectionDialog, "exec", fake_collection_exec)
    _select_rows(qapp, window, rows)
    window._selection_bar.collections_button.click()
    qapp.processEvents()
    assert len(opened) == 1
    assert bar.isHidden() is False
    assert bar._action_label.text() == t("receipt.action.collection_add", name="合辑")
    assert bar._summary_label.text() == t("receipt.summary", success=1, skipped=1, failed=0)
    assert bar._undo_button.isEnabled() is True
    assert bar._details_button.isHidden() is False
    assert bar.details_expanded() is False and bar._details_label.isHidden() is True
    collapsed_height = bar.height()
    bar._details_button.click()
    qapp.processEvents()
    assert bar.details_expanded() is True
    assert bar._details_label.isHidden() is False
    assert t("receipt.details.skipped", count=1) in bar.details_text()
    assert bar.height() > collapsed_height
    bar._details_button.click()
    qapp.processEvents()
    assert bar.details_expanded() is False and bar.height() == collapsed_height

    bar._undo_button.click()
    qapp.processEvents()
    assert bar.isHidden() is True
    member_ids = [member.item_id for member in context.collections.list_members(collection.id)]
    assert member_ids == [alpha.id]


def test_receipt_metadata_batch_has_retry_but_no_undo(qapp, receipt_window, monkeypatch) -> None:
    window, context, _home = receipt_window
    t = context.translator.tr
    bar = window._receipt_bar
    calls: list[list[int]] = []

    def fake_batch_exec(dialog: MetadataBatchDialog):
        ids = [item.id for item in dialog._items]
        calls.append(ids)
        dialog._binding_outcomes[ids[0]] = "bound"
        if len(ids) > 1:
            dialog._binding_outcomes[ids[1]] = "failed"
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(MetadataBatchDialog, "exec", fake_batch_exec)
    alpha_row = _row_named(window, "Alpha")
    beta_row = _row_named(window, "Beta")
    _select_rows(qapp, window, [alpha_row, beta_row])
    window._open_metadata_batch_dialog()
    qapp.processEvents()

    assert bar.isHidden() is False
    assert bar._action_label.text() == t("receipt.action.metadata_batch")
    assert bar._summary_label.text() == t("receipt.summary", success=1, skipped=0, failed=1)
    assert bar._undo_button.isHidden() is True
    assert bar._retry_button.isHidden() is False and bar._retry_button.isEnabled() is True
    assert bar._details_button.isHidden() is False
    assert context.undo.latest() is None
    bar._details_button.click()
    qapp.processEvents()
    assert f"{t('metadata.apply.failed')} × 1" in bar.details_text()

    # Retrying reopens the dialog for only the unbound item.
    bar._retry_button.click()
    qapp.processEvents()
    assert len(calls) == 2 and len(calls[1]) == 1
    assert bar._summary_label.text() == t("receipt.summary", success=1, skipped=0, failed=0)
    assert bar._retry_button.isHidden() is True
    assert bar._undo_button.isHidden() is True
    assert context.undo.latest() is None


def test_collections_dialog_membership_receipt_survives_dialog_close(
    qapp, receipt_window, monkeypatch
) -> None:
    window, context, _home = receipt_window
    t = context.translator.tr
    bar = window._receipt_bar
    alpha = next(item for item in context.library.list_items() if item.name == "Alpha")
    collection = context.collections.create_collection("对话合集")
    opened: list[CollectionsDialog] = []

    monkeypatch.setattr(
        CollectionItemPickerDialog, "exec", lambda picker: QDialog.DialogCode.Accepted
    )
    monkeypatch.setattr(CollectionItemPickerDialog, "selected_item_ids", lambda picker: [alpha.id])

    def fake_collections_exec(dialog: CollectionsDialog):
        opened.append(dialog)
        dialog._on_add_items()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(CollectionsDialog, "exec", fake_collections_exec)
    window._open_collections_dialog(collection.id)
    qapp.processEvents()
    assert len(opened) == 1
    assert opened[0].last_receipt is not None
    assert opened[0].last_receipt.action == "collection_add"
    assert bar.isHidden() is False
    assert bar._action_label.text() == t("receipt.action.collection_add", name="对话合集")
    assert bar._undo_button.isEnabled() is True
    members = context.collections.list_members(collection.id)
    assert [member.item_id for member in members] == [alpha.id]

    bar._undo_button.click()
    qapp.processEvents()
    assert bar.isHidden() is True
    assert context.collections.list_members(collection.id) == []


def test_receipt_model_helpers_expose_receipt_metadata() -> None:
    receipt = OperationReceipt(
        action="tag_add",
        success=2,
        skipped=1,
        failed=1,
        failures=(("metadata.apply.failed", 1),),
        undoable=False,
        args=(("name", "合辑"),),
    )
    assert receipt.arg("name") == "合辑"
    assert receipt.arg("missing", 0) == 0
    assert receipt.total == 4
