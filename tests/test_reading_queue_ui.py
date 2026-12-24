"""Offscreen UI tests for N-04 reading / watch queues."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from media_library.app import bootstrap
from media_library.ui import reading_queue_panel as panel_module
from media_library.ui.collections_workspace import TAB_QUEUE, CollectionsWorkspacePage
from media_library.ui.main_window import MainWindow
from media_library.ui.reading_queue_dialog import ReadingQueueDialog
from media_library.ui.reading_queue_panel import ReadingQueuePanel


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
    return {item.name: item.id for item in context.library.list_items(None)}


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


def _mark_missing(context, item_id: int) -> None:
    with context.database.connection() as connection:
        connection.execute(
            "UPDATE library_items SET is_missing = 1, missing_at = '2026-12-24T10:00:00+00:00' "
            "WHERE id = ?",
            (item_id,),
        )
        connection.commit()


def _row_for(panel: ReadingQueuePanel, item_id: int) -> int:
    for row in range(panel._members_list.count()):
        if panel._members_list.item(row).data(Qt.ItemDataRole.UserRole) == item_id:
            return row
    raise AssertionError(f"item {item_id} is not listed in the queue panel")


def _panel(qapp, context) -> ReadingQueuePanel:
    panel = ReadingQueuePanel(context)
    panel.resize(900, 600)
    panel.show()
    qapp.processEvents()
    return panel


def _make_queue(context, name: str, item_ids: list[int]) -> int:
    record = context.reading_lists.create_list(name)
    context.reading_lists.add_items(record.id, item_ids)
    return record.id


def _order(panel: ReadingQueuePanel) -> list[int]:
    return panel._member_ids_in_order()


# --------------------------------------------------------------------------- CRUD + rows


def test_create_rename_delete_queue_through_ui(qapp, tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    panel = _panel(qapp, context)
    try:
        panel._name_edit.setText("周末待看")
        panel._create_button.click()
        qapp.processEvents()
        assert [record.name for record in context.reading_lists.list_lists()] == ["周末待看"]
        assert panel._lists.count() == 1
        assert panel._lists.item(0).text() == "周末待看（0）"
        assert "已创建队列" in panel._status_label.text()

        panel._name_edit.setText("周末待看（新）")
        panel._rename_button.click()
        qapp.processEvents()
        assert context.reading_lists.list_lists()[0].name == "周末待看（新）"
        assert panel._name_edit.text() == "周末待看（新）"

        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
        panel._delete_button.click()
        qapp.processEvents()
        assert len(context.reading_lists.list_lists()) == 1
        assert "已取消删除" in panel._status_label.text()

        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
        panel._delete_button.click()
        qapp.processEvents()
        assert context.reading_lists.list_lists() == []
        assert panel._right_stack.currentWidget() is panel._empty_page
    finally:
        panel.close()


def test_empty_queue_validation_and_duplicate_name(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    panel = _panel(qapp, context)
    try:
        panel._name_edit.setText("   ")
        panel._create_button.click()
        assert "队列名称不能为空" in panel._status_label.text()
        context.reading_lists.create_list("已有")
        panel.refresh()
        panel._name_edit.setText("已有")
        panel._create_button.click()
        assert "无法创建队列" in panel._status_label.text()
    finally:
        panel.close()


def test_add_items_picker_appends_and_emits_receipt(qapp, tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "添加测试", [])
    receipts = []

    class FakePicker:
        def __init__(self, *args, **kwargs) -> None:
            self.description = kwargs.get("description_override")

        def exec(self) -> int:
            return QDialog.DialogCode.Accepted

        def selected_item_ids(self) -> list[int]:
            return [items["Beta"], items["Alpha"]]

    monkeypatch.setattr(panel_module, "CollectionItemPickerDialog", FakePicker)
    panel = _panel(qapp, context)
    panel.receiptRecorded.connect(receipts.append)
    try:
        assert panel._current_id == queue_id
        panel._add_button.click()
        qapp.processEvents()
        assert _order(panel) == [items["Beta"], items["Alpha"]]
        assert receipts and receipts[-1].action == "reading_list_add"
        assert receipts[-1].undoable is True
        assert "已添加 2 个条目" in panel._status_label.text()

        # Calling add again with the same items is skipped without a new undo token.
        before = len(receipts)
        panel._add_button.click()
        qapp.processEvents()
        assert receipts[before].undoable is False
        assert "已在队列中" in panel._status_label.text()
    finally:
        panel.close()


# --------------------------------------------------------------------------- progress + next


def test_members_show_progress_next_item_and_missing_placeholder(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    _save_reading(context, items["Alpha"], 40.0)
    _mark_missing(context, items["Beta"])
    queue_id = _make_queue(context, "进度", [items["Alpha"], items["Beta"]])
    panel = _panel(qapp, context)
    try:
        panel.refresh(select_id=queue_id)
        qapp.processEvents()
        texts = [panel._members_list.item(i).text() for i in range(panel._members_list.count())]
        assert texts[0].startswith("01  Alpha")
        assert "进度 40%" in texts[0]
        assert "条目缺失（保留占位）" in texts[1]
        # The missing item is skipped; Alpha is the next unfinished item.
        assert panel._next_label.text() == "下一项：Alpha"

        panel._members_list.setCurrentRow(1)
        qapp.processEvents()
        assert panel._open_button.isEnabled() is False
        # Viewing the queue never writes an undo token or item state.
        assert context.undo.latest() is None
    finally:
        panel.close()


def test_opening_member_is_explicit_and_emits_item_id(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "打开", [items["Alpha"], items["Beta"]])
    panel = _panel(qapp, context)
    opened: list[int] = []
    panel.openItemRequested.connect(opened.append)
    try:
        panel.refresh(select_id=queue_id)
        assert opened == []
        panel._members_list.setCurrentRow(1)
        panel._open_button.click()
        qapp.processEvents()
        assert opened == [items["Beta"]]

        panel._members_list.setCurrentRow(0)
        panel._members_list.itemDoubleClicked.emit(panel._members_list.item(0))
        qapp.processEvents()
        assert opened == [items["Beta"], items["Alpha"]]
    finally:
        panel.close()


# --------------------------------------------------------------------------- ordering + undo


def test_move_down_up_reorder_receipt_and_undo(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "排序", [items["Alpha"], items["Beta"], items["Clip.mp4"]])
    panel = _panel(qapp, context)
    receipts = []
    panel.receiptRecorded.connect(receipts.append)
    try:
        panel.refresh(select_id=queue_id)
        panel._select_member(items["Alpha"])
        qapp.processEvents()
        assert panel._move_up_button.isEnabled() is False
        assert panel._move_down_button.isEnabled() is True
        panel._move_down_button.click()
        qapp.processEvents()
        assert _order(panel) == [items["Beta"], items["Alpha"], items["Clip.mp4"]]
        assert receipts[-1].action == "reading_list_reorder"
        assert receipts[-1].success == 3
        assert panel._members_list.currentRow() == 1
        assert "已更新队列顺序" in panel._status_label.text()

        assert context.undo.undo_latest().ok is True
        panel.refresh(select_id=queue_id)
        assert _order(panel) == [items["Alpha"], items["Beta"], items["Clip.mp4"]]

        panel._select_member(items["Clip.mp4"])
        panel._move_up_button.click()
        qapp.processEvents()
        assert _order(panel) == [items["Alpha"], items["Clip.mp4"], items["Beta"]]
    finally:
        panel.close()


def test_drag_drop_order_change_records_receipt(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "拖拽", [items["Alpha"], items["Beta"], items["Clip.mp4"]])
    panel = _panel(qapp, context)
    receipts = []
    panel.receiptRecorded.connect(receipts.append)
    try:
        panel.refresh(select_id=queue_id)
        row = panel._members_list.takeItem(0)
        panel._members_list.addItem(row)
        panel._members_list.orderChanged.emit()
        qapp.processEvents()
        assert _order(panel) == [items["Beta"], items["Clip.mp4"], items["Alpha"]]
        assert receipts and receipts[-1].action == "reading_list_reorder"
        assert [m.item_id for m in context.reading_lists.list_members(queue_id)] == [
            items["Beta"],
            items["Clip.mp4"],
            items["Alpha"],
        ]
    finally:
        panel.close()


def test_remove_selected_receipt_and_undo_restores(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "移除", [items["Alpha"], items["Beta"]])
    panel = _panel(qapp, context)
    receipts = []
    panel.receiptRecorded.connect(receipts.append)
    try:
        panel.refresh(select_id=queue_id)
        panel._select_member(items["Alpha"])
        panel._remove_button.click()
        qapp.processEvents()
        assert _order(panel) == [items["Beta"]]
        assert receipts[-1].action == "reading_list_remove"
        assert "已移除 1 个条目" in panel._status_label.text()

        assert context.undo.undo_latest().ok is True
        panel.refresh(select_id=queue_id)
        assert _order(panel) == [items["Alpha"], items["Beta"]]
    finally:
        panel.close()


# --------------------------------------------------------------------------- workspace + dialog


def test_workspace_queue_tab_and_open_signal(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "工作区", [items["Alpha"], items["Beta"]])
    workspace = CollectionsWorkspacePage(context)
    workspace.resize(1100, 760)
    workspace.show()
    qapp.processEvents()
    opened = []
    receipts = []
    workspace.openLibraryItem.connect(opened.append)
    workspace.receiptRecorded.connect(receipts.append)
    try:
        assert workspace._queue_tab_button.text() == "阅读队列"
        workspace.open_queue()
        qapp.processEvents()
        assert workspace.current_tab == TAB_QUEUE
        assert workspace._stack.currentWidget() is workspace.queue_panel
        assert workspace.result_count == 1
        panel = workspace.queue_panel
        panel.refresh(select_id=queue_id)
        panel._select_member(items["Alpha"])
        panel._move_down_button.click()
        qapp.processEvents()
        assert receipts and receipts[-1].action == "reading_list_reorder"
        panel._select_member(items["Beta"])
        panel._open_button.click()
        qapp.processEvents()
        assert [item.id for item in opened] == [items["Beta"]]

        panel._name_edit.setText("工作区二号")
        panel._create_button.click()
        qapp.processEvents()
        assert workspace.result_count == 2
    finally:
        workspace.close()


def test_dialog_localizes_three_languages_and_accepts_open(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "对话框", [items["Alpha"]])
    expected = {
        "zh_CN": ("阅读与观看队列", "新建队列", "关闭"),
        "en": ("Reading and watch queues", "New queue", "Close"),
        "ja": ("読書と視聴のキュー", "キューを作成", "閉じる"),
    }
    for language, (title, create, _close) in expected.items():
        context.translator.set_language(language)
        dialog = ReadingQueueDialog(context)
        dialog.show()
        qapp.processEvents()
        try:
            assert dialog.windowTitle() == title
            assert dialog.panel._create_button.text() == create
            dialog.panel.refresh(select_id=queue_id)
            dialog.panel._select_member(items["Alpha"])
            assert dialog.panel._open_button.text() != ""
            dialog.panel._open_button.click()
            qapp.processEvents()
            assert dialog.result() == QDialog.DialogCode.Accepted
            assert dialog.selected_item_id == items["Alpha"]
        finally:
            dialog.close()
            dialog.deleteLater()


def test_queue_dialog_layout_audit_three_languages(qapp, tmp_path: Path) -> None:
    from ui_layout_audit import audit_layout

    context = _context(tmp_path)
    items = _items(context)
    _save_reading(context, items["Alpha"], 42.0)
    _mark_missing(context, items["Beta"])
    queue_id = _make_queue(
        context, "布局审计队列", [items["Alpha"], items["Beta"], items["Clip.mp4"]]
    )
    for language in ("zh_CN", "en", "ja"):
        context.translator.set_language(language)
        for width, height in ((900, 620), (1080, 740)):
            dialog = ReadingQueueDialog(context)
            dialog.resize(width, height)
            dialog.show()
            qapp.processEvents()
            try:
                dialog.panel.refresh(select_id=queue_id)
                qapp.processEvents()
                findings = audit_layout(dialog)
                assert findings == [], [f"{language} {width}x{height}: {f}" for f in findings]
            finally:
                dialog.close()
                dialog.deleteLater()
                qapp.processEvents()


def test_continue_menu_exposes_reading_queues(qapp, tmp_path: Path, wait_for_scan) -> None:
    context = _context(tmp_path)
    items = _items(context)
    queue_id = _make_queue(context, "继续菜单", [items["Alpha"]])
    _save_reading(context, items["Beta"], 35.0)
    window = MainWindow(context)
    window.resize(1120, 680)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window) is True
        window._update_continue_controls()
        assert window._continue_queue_action.text() == "阅读队列…"
        assert window._continue_queue_action in window._continue_menu.actions()
        workspace = window._collections_workspace
        workspace.open_queue()
        qapp.processEvents()
        assert workspace.queue_panel._current_id == queue_id
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
