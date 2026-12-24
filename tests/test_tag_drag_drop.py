"""Offscreen UI tests for N-07 drag-to-tag and bulk tag add/remove."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel, QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent

from media_library.app import bootstrap
from media_library.ui.item_drag import ITEM_IDS_MIME, decode_item_ids, encode_item_ids
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_chrome import MIXED_VIEW


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def drag_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", b"a")
    _write(home / "游戏" / "Beta" / "b.txt", b"b")
    _write(home / "视频" / "Clip.mp4", b"clip")
    _write(home / "视频" / "Holiday 2026.mp4", b"holiday")
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    tags = {
        "asmr": context.tags.create_tag("ASMR", "highlights", "#5ad5c6"),
        "heal": context.tags.create_tag("癒し", "highlights", "#f5c56b"),
        "ear": context.tags.create_tag("耳かき", "situations", "#7fc8ff"),
        "maid": context.tags.create_tag("メイド", "characters", "#e3a7d8"),
    }
    context.tags.set_manual_tags(
        items["Alpha"].id, [tags["asmr"].id, tags["ear"].id, tags["heal"].id]
    )
    context.tags.set_manual_tags(items["Beta"].id, [tags["asmr"].id])
    context.tags.set_manual_tags(items["Clip.mp4"].id, [tags["ear"].id])
    context.tags.set_metadata_tags(items["Clip.mp4"].id, [tags["maid"].id])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home, tags, items
    win._game_timer.stop()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select_names(win: MainWindow, qapp, *names: str) -> None:
    view = win._active_catalog_view()
    model = win._model
    selection = view.selectionModel()
    selection.clearSelection()
    rows = {item.name: row for row, item in enumerate(model.items())}
    first = model.index(rows[names[0]], 0)
    view.setCurrentIndex(first)
    selection.select(
        first,
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
    )
    for name in names[1:]:
        selection.select(
            model.index(rows[name], 0),
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
        )
    qapp.processEvents()
    assert [item.name for item in win._selected_items()] == list(names)


def _mime_for(item_ids: list[int]) -> QMimeData:
    mime = QMimeData()
    mime.setData(ITEM_IDS_MIME, encode_item_ids(item_ids))
    return mime


def _enter_chip(chip, mime: QMimeData) -> QDragEnterEvent:
    event = QDragEnterEvent(
        QPoint(4, 4),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    chip.dragEnterEvent(event)
    return event


def _drop_on_chip(chip, item_ids: list[int], qapp) -> None:
    mime = _mime_for(item_ids)
    enter = _enter_chip(chip, mime)
    assert enter.isAccepted()
    drop = QDropEvent(
        QPointF(4, 4),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    chip.dropEvent(drop)
    qapp.processEvents()
    assert drop.isAccepted()


def _origins(context, item_id: int) -> dict[str, tuple[str, ...]]:
    return {tag.name: tag.origins for tag in context.tags.tags_for_item(item_id)}


def test_tag_drop_bar_visibility_drag_payload_and_language(qapp, drag_window) -> None:
    win, context, _home, tags, items = drag_window
    bar = win._tag_drop_bar
    assert bar.isHidden() is False
    assert bar.mode == "add"
    assert bar._label.text() == "标签落点"
    assert set(bar._chips) == {tag.id for tag in tags.values()}

    chip = bar._chips[tags["maid"].id]
    assert "メイド" in chip.accessibleName()
    assert "添加" in chip.accessibleName()
    assert "メイド" in chip.toolTip()
    assert chip.focusPolicy() != Qt.FocusPolicy.NoFocus

    # With no selection there is nothing to drag.
    win._clear_selection()
    qapp.processEvents()
    assert win._drag_item_ids() == ()
    assert win._list_view.drag_mime_data() is None

    _select_names(win, qapp, "Alpha", "Beta")
    expected = {items["Alpha"].id, items["Beta"].id}
    assert set(win._drag_item_ids()) == expected
    mime = win._list_view.drag_mime_data()
    assert mime is not None and mime.hasFormat(ITEM_IDS_MIME)
    assert set(decode_item_ids(bytes(mime.data(ITEM_IDS_MIME)))) == expected

    # The compact table view shares the same drag payload and visible drop bar.
    win._set_catalog_view_mode("compact")
    qapp.processEvents()
    assert win._stack.currentWidget() is win._table_view
    _select_names(win, qapp, "Alpha", "Beta")
    table_mime = win._table_view.drag_mime_data()
    assert table_mime is not None
    assert set(decode_item_ids(bytes(table_mime.data(ITEM_IDS_MIME)))) == expected

    # Other workspaces hide the library-only tag drop bar.
    win._nav_buttons[MIXED_VIEW].click()
    qapp.processEvents()
    assert bar.isHidden() is True
    assert win._drag_item_ids() == ()
    win._nav_buttons["all"].click()
    qapp.processEvents()
    assert bar.isHidden() is False

    assert win.set_language("en") is True
    qapp.processEvents()
    assert bar._label.text() == "Tag targets"
    assert bar._add_button.text() == "Add"
    assert "Add" in bar._chips[tags["maid"].id].accessibleName()
    assert win.set_language("zh_CN") is True
    qapp.processEvents()
    assert bar._label.text() == "标签落点"


def test_drop_adds_and_removes_tags_in_bulk_with_undo(qapp, drag_window) -> None:
    win, context, _home, tags, items = drag_window
    bar = win._tag_drop_bar

    _select_names(win, qapp, "Alpha", "Beta")
    _drop_on_chip(bar._chips[tags["maid"].id], [items["Alpha"].id, items["Beta"].id], qapp)
    assert _origins(context, items["Alpha"].id)["メイド"] == ("manual",)
    assert _origins(context, items["Beta"].id)["メイド"] == ("manual",)
    receipt = win._last_receipt
    assert receipt is not None
    assert receipt.action == "tag_add"
    assert (receipt.success, receipt.skipped, receipt.failed) == (2, 0, 0)
    assert receipt.undoable is True
    assert win._receipt_bar.isHidden() is False
    assert win._receipt_bar.y() + win._receipt_bar.height() <= bar.y()

    win._receipt_bar._undo_button.click()
    qapp.processEvents()
    assert "メイド" not in _origins(context, items["Alpha"].id)
    assert "メイド" not in _origins(context, items["Beta"].id)
    assert context.undo.latest() is None

    # Remove manual links from a mixed selection through the same entry.
    bar._remove_button.click()
    qapp.processEvents()
    assert bar.mode == "remove"
    _select_names(win, qapp, "Alpha", "Clip.mp4")
    _drop_on_chip(bar._chips[tags["ear"].id], [items["Alpha"].id, items["Clip.mp4"].id], qapp)
    assert "耳かき" not in _origins(context, items["Alpha"].id)
    assert "耳かき" not in _origins(context, items["Clip.mp4"].id)
    assert _origins(context, items["Clip.mp4"].id)["メイド"] == ("metadata",)
    receipt = win._last_receipt
    assert receipt is not None
    assert receipt.action == "tag_remove"
    assert (receipt.success, receipt.skipped) == (2, 0)
    assert receipt.undoable is True

    win._receipt_bar._undo_button.click()
    qapp.processEvents()
    assert _origins(context, items["Alpha"].id)["耳かき"] == ("manual",)
    assert _origins(context, items["Clip.mp4"].id)["耳かき"] == ("manual",)
    assert _origins(context, items["Clip.mp4"].id)["メイド"] == ("metadata",)


def test_drop_groups_duplicate_not_tagged_and_metadata_reasons(qapp, drag_window) -> None:
    win, context, _home, tags, items = drag_window
    bar = win._tag_drop_bar

    # Alpha already has ASMR; Holiday has no tags.
    _select_names(win, qapp, "Alpha", "Holiday 2026.mp4")
    _drop_on_chip(
        bar._chips[tags["asmr"].id], [items["Alpha"].id, items["Holiday 2026.mp4"].id], qapp
    )
    receipt = win._last_receipt
    assert receipt is not None
    assert receipt.action == "tag_add"
    assert (receipt.success, receipt.skipped, receipt.failed) == (1, 1, 0)
    assert receipt.failures == (("tag.batch.reason.already_tagged", 1),)
    assert receipt.undoable is True
    win._receipt_bar._details_button.click()
    qapp.processEvents()
    details = win._receipt_bar._details_label.text()
    assert "跳过 1 项" in details
    assert "已添加该标签 × 1" in details

    # Clip's maid tag comes only from metadata; Alpha and Beta have no maid tag.
    bar._remove_button.click()
    qapp.processEvents()
    undo_before = context.undo.latest()
    _select_names(win, qapp, "Alpha", "Beta", "Clip.mp4")
    _drop_on_chip(
        bar._chips[tags["maid"].id],
        [items["Alpha"].id, items["Beta"].id, items["Clip.mp4"].id],
        qapp,
    )
    receipt = win._last_receipt
    assert receipt is not None
    assert receipt.action == "tag_remove"
    assert (receipt.success, receipt.skipped, receipt.failed) == (0, 3, 0)
    assert receipt.failures == (
        ("tag.batch.reason.not_tagged", 2),
        ("tag.batch.reason.metadata_readonly", 1),
    )
    assert receipt.undoable is False
    assert context.undo.latest() is undo_before
    assert _origins(context, items["Clip.mp4"].id)["メイド"] == ("metadata",)
    assert "メイド" not in _origins(context, items["Alpha"].id)
    win._receipt_bar._details_button.click()
    qapp.processEvents()
    details = win._receipt_bar._details_label.text()
    assert "未添加该标签 × 2" in details
    assert "来自元数据，只读 × 1" in details


def test_drop_cancel_invalid_payload_and_keyboard_chip_click(qapp, drag_window) -> None:
    win, context, _home, tags, items = drag_window
    bar = win._tag_drop_bar
    chip = bar._chips[tags["maid"].id]
    _select_names(win, qapp, "Alpha")
    before = _origins(context, items["Alpha"].id)

    # Dragging over a chip then leaving cancels without any write or receipt.
    mime = _mime_for([items["Alpha"].id])
    enter = _enter_chip(chip, mime)
    assert enter.isAccepted()
    assert chip.isDown() is True
    chip.dragLeaveEvent(QDragLeaveEvent())
    assert chip.isDown() is False
    assert _origins(context, items["Alpha"].id) == before
    assert win._last_receipt is None
    assert context.undo.latest() is None

    # An unrelated payload is ignored even when it is dropped on a tag chip.
    foreign = QMimeData()
    foreign.setText("not a library drag")
    assert _enter_chip(chip, foreign).isAccepted() is False
    drop = QDropEvent(
        QPointF(4, 4),
        Qt.DropAction.CopyAction,
        foreign,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    chip.dropEvent(drop)
    qapp.processEvents()
    assert drop.isAccepted() is False
    assert _origins(context, items["Alpha"].id) == before
    assert win._last_receipt is None
    assert context.undo.latest() is None

    # Keyboard-equivalent path: focus a tag chip and activate it with the current mode.
    bar._remove_button.click()
    qapp.processEvents()
    bar._chips[tags["asmr"].id].click()
    qapp.processEvents()
    assert "ASMR" not in _origins(context, items["Alpha"].id)
    assert win._last_receipt is not None
    assert win._last_receipt.action == "tag_remove"
    assert win._last_receipt.success == 1
    bar._add_button.click()
    qapp.processEvents()
    bar._chips[tags["asmr"].id].click()
    qapp.processEvents()
    assert _origins(context, items["Alpha"].id)["ASMR"] == ("manual",)


def test_tag_drop_bar_layout_audit_three_languages(qapp, drag_window) -> None:
    from ui_layout_audit import audit_layout

    win, _context, _home, _tags, _items = drag_window
    win.resize(1120, 680)
    qapp.processEvents()
    for language in ("zh_CN", "en", "ja"):
        assert win.set_language(language) is True
        qapp.processEvents()
        bar = win._tag_drop_bar
        assert bar.isHidden() is False
        assert bar.x() >= 0 and bar.y() >= 0
        assert bar.x() + bar.width() <= win._stack.width()
        assert bar.y() + bar.height() <= win._selection_bar.y()
        findings = audit_layout(bar)
        assert findings == [], [f"{language}: {finding}" for finding in findings]
    assert win.set_language("zh_CN") is True
    qapp.processEvents()
