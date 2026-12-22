"""Offscreen UI tests for the continue-reading dialog and its toolbar entry (phase 4)."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from media_library.app import bootstrap
from media_library.reader import (
    ReadingPosition,
    ReadingPositions,
    normalize_reading_path,
    text_locator,
)
from media_library.ui.continue_reading_dialog import ContinueReadingDialog
from media_library.ui.main_window import MainWindow


def _write(path: Path, text: str = "正文") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _save(
    context,
    item_id: int,
    relative_path: str,
    path: Path,
    percent: float,
    stamp: str,
) -> None:
    store = ReadingPositions(context.database)
    store.save_for_item(
        item_id, relative_path, path, text_locator(0, max(0, int(percent))), percent=percent
    )
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE reading_positions SET updated_at = ? WHERE item_id = ? AND relative_path = ?",
            (stamp, item_id, relative_path),
        )
        connection.commit()


def _prepare(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "音声" / "合集" / "卷一.txt")
    _write(home / "音声" / "合集" / "卷二.txt")
    _write(home / "音声" / "合集" / "卷三.txt")
    loose = _write(tmp_path / "别处" / "散本.txt")
    context = bootstrap(home, console_log=False)
    context.library.scan(["voice"])
    items = {item.name: item for item in context.library.list_items("voice")}
    return context, items, loose


# --------------------------------------------------------------------- dialog


def test_continue_reading_dialog_lists_positions_and_reports_selection(
    qapp, tmp_path: Path
) -> None:
    context, items, loose = _prepare(tmp_path)
    folder = items["合集"]
    folder_path = Path(folder.full_path)
    _save(
        context, folder.id, "卷一.txt", folder_path / "卷一.txt", 40.4, "2026-12-17T10:00:00+00:00"
    )
    _save(
        context, folder.id, "卷二.txt", folder_path / "卷二.txt", 99.6, "2026-12-17T13:00:00+00:00"
    )
    _save(
        context, folder.id, "卷三.txt", folder_path / "卷三.txt", 60.2, "2026-12-17T12:00:00+00:00"
    )
    store = ReadingPositions(context.database)
    store.save(loose, text_locator(0, 5), percent=12.0)
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE reading_positions SET updated_at = ? WHERE path_key = ?",
            ("2026-12-17T09:00:00+00:00", normalize_reading_path(loose)),
        )
        connection.commit()

    dialog = ContinueReadingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        # Finished books (>= 99.5 %) are left out; newest reading comes first.
        assert [entry.relative_path for entry in dialog.entries] == ["卷三.txt", "卷一.txt", ""]
        assert [entry.item_id for entry in dialog.entries] == [folder.id, folder.id, None]
        assert dialog.entries[0].title == "合集 / 卷三"
        assert dialog.entries[0].category == "voice"
        assert dialog.entries[0].root_id == folder.root_id
        assert dialog.entries[2].title is None
        assert dialog.entries[2].is_library_item is False
        assert dialog._list.count() == 3

        first = dialog._list.item(0).text()
        assert first.startswith("合集 / 卷三\n")
        assert "已读 60%" in first and "2026.12.17" in first
        second = dialog._list.item(1).text()
        assert second.startswith("合集 / 卷一\n") and "已读 40%" in second
        third = dialog._list.item(2).text()
        assert third.startswith("散本\n") and "已读 12%" in third
        assert all("卷二" not in dialog._list.item(row).text() for row in range(3))

        assert dialog._list.item(0).toolTip() == "卷三.txt"
        assert dialog._list.item(2).toolTip() == normalize_reading_path(loose)
        assert dialog.entry_row(dialog.entries[1].path_key) == 1
        assert dialog.entry_row("missing-key") == -1

        assert dialog.windowTitle() == "继续阅读"
        assert dialog._list.accessibleName() == "在读书目"
        assert dialog._summary_label.text() == "3 本在读书目，按最近阅读时间排序"
        assert dialog._open_button.text() == "继续阅读"
        assert dialog._open_button.isEnabled() is True
        assert dialog._list.currentRow() == 0
        assert dialog.selected_position is None
        # Two-line entries get a height that fits both lines instead of a 30 px
        # single-line row that elides the progress line.
        row_height = dialog._list.visualItemRect(dialog._list.item(0)).height()
        assert row_height >= 2 * dialog._list.fontMetrics().lineSpacing()

        # Selecting another row and pressing the primary button reports it.
        dialog._list.setCurrentRow(1)
        qapp.processEvents()
        assert dialog._open_button.isEnabled() is True
        dialog._open_button.click()
        qapp.processEvents()
        assert dialog.selected_position is not None
        assert dialog.selected_position.path_key == dialog.entries[1].path_key
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
        # The dialog is read-only: every saved position is still there.
        assert store.get_for_item(folder.id, "卷一.txt") is not None
        assert store.get_for_item(folder.id, "卷二.txt") is not None
        assert store.get(loose) is not None
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_continue_reading_dialog_activates_row_with_keyboard_or_double_click(
    qapp, tmp_path: Path
) -> None:
    context, items, _loose = _prepare(tmp_path)
    folder = items["合集"]
    folder_path = Path(folder.full_path)
    _save(
        context, folder.id, "卷一.txt", folder_path / "卷一.txt", 30.0, "2026-12-17T10:00:00+00:00"
    )
    _save(
        context, folder.id, "卷三.txt", folder_path / "卷三.txt", 70.0, "2026-12-17T12:00:00+00:00"
    )

    dialog = ContinueReadingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        dialog._list.setCurrentRow(1)
        dialog._list.itemActivated.emit(dialog._list.currentItem())
        qapp.processEvents()
        assert dialog.selected_position is not None
        assert dialog.selected_position.relative_path == "卷一.txt"
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_continue_reading_dialog_empty_state(qapp, tmp_path: Path) -> None:
    context, _items, _loose = _prepare(tmp_path)
    dialog = ContinueReadingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.entries == []
        assert dialog.load_error is None
        assert dialog._list.count() == 0
        assert dialog._list.isVisible() is False
        assert dialog._empty_label.isVisible() is True
        assert dialog._empty_label.text() == "暂无在读书目"
        assert "暂无正在阅读的书" in dialog._empty_label.description_label.text()
        assert dialog._summary_label.isVisible() is False
        assert dialog._open_button.isEnabled() is False
        assert dialog._open_button.isVisible() is False
        dialog._open_selected()
        assert dialog.selected_position is None
        assert dialog.result() != int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_continue_reading_dialog_load_failure_shows_error(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import media_library.ui.continue_reading_dialog as continue_reading_module

    context, _items, _loose = _prepare(tmp_path)

    class BrokenPositions:
        def __init__(self, _database) -> None:
            pass

        def list_recent(self, limit: int = 20):
            raise RuntimeError("database locked")

    monkeypatch.setattr(continue_reading_module, "ReadingPositions", BrokenPositions)
    dialog = ContinueReadingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.entries == []
        assert dialog.load_error == "database locked"
        assert dialog._empty_label.isVisible() is True
        assert dialog._empty_label.text() == "暂无在读书目"
        detail = dialog._empty_label.description_label.text()
        assert "读取阅读记录失败" in detail and "database locked" in detail
        assert dialog._open_button.isEnabled() is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_continue_reading_dialog_language_switch_uses_english(qapp, tmp_path: Path) -> None:
    context, items, _loose = _prepare(tmp_path)
    folder = items["合集"]
    _save(
        context,
        folder.id,
        "卷一.txt",
        Path(folder.full_path) / "卷一.txt",
        40.4,
        "2026-12-17T10:00:00+00:00",
    )
    context.translator.set_language("en")
    dialog = ContinueReadingDialog(context)
    try:
        assert dialog.windowTitle() == "Continue reading"
        assert dialog._open_button.text() == "Continue reading"
        assert dialog._list.accessibleName() == "Books in progress"
        assert dialog._summary_label.text() == "1 book(s) in progress, most recently read first"
        first = dialog._list.item(0).text()
        assert first.startswith("合集 / 卷一\n")
        assert "Read 40% / Last read " in first and "2026.12.17" in first
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------- main window


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    context, items, loose = _prepare(tmp_path)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, items, loose
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_main_window_continue_reading_button_opens_reader_by_item_and_standalone(
    qapp, window, monkeypatch
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    win, context, items, loose = window
    folder = items["合集"]
    _save(
        context,
        folder.id,
        "卷一.txt",
        Path(folder.full_path) / "卷一.txt",
        40.0,
        "2026-12-17T10:00:00+00:00",
    )
    ReadingPositions(context.database).save(loose, text_locator(0, 1), percent=12.0)
    win._update_continue_controls()
    calls: list[object] = []
    selected: list[ReadingPosition | None] = []

    class FakeContinueReadingDialog:
        def __init__(self, context_arg, parent) -> None:
            calls.append(("dialog", context_arg is context, parent is win))
            self.selected_position = selected[0]

        def exec(self) -> int:
            calls.append("dialog-exec")
            return int(QDialog.DialogCode.Accepted)

    class FakeReaderDialog:
        def __init__(self, *args, **kwargs) -> None:
            calls.append(("reader", args, kwargs))

        def exec(self) -> int:
            calls.append("reader-exec")
            return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(main_window_module, "ContinueReadingDialog", FakeContinueReadingDialog)
    monkeypatch.setattr(main_window_module, "ReaderDialog", FakeReaderDialog)

    assert win._continue_button.isEnabled() is True
    assert win._continue_button.text() == "继续 2 ▾"
    assert win._continue_button.accessibleName() == "继续观看与阅读，共 2 项"
    assert win._continue_button.toolTip() == "从上次停下的位置继续观看或阅读"
    assert win._continue_reading_action.text() == "继续阅读（2）…"
    assert win._continue_reading_action.isVisible() is True
    assert win._continue_watching_action.isVisible() is False

    def open_reading_dialog() -> None:
        win._continue_reading_action.trigger()
        qapp.processEvents()

    # Cancelling the dialog opens nothing.
    selected.append(None)
    open_reading_dialog()
    assert calls == [("dialog", True, True), "dialog-exec"]

    # A book inside a library item: the path is rebuilt from the item folder
    # plus the saved relative path, and the reader gets the item binding.
    calls.clear()
    book = Path(folder.full_path) / "卷一.txt"
    selected[0] = ReadingPosition(
        path_key=normalize_reading_path(book),
        locator=text_locator(0, 3),
        percent=40.0,
        updated_at="2026-12-17T10:00:00+00:00",
        item_id=folder.id,
        relative_path="卷一.txt",
        title="合集 / 卷一",
        category="voice",
        root_id=folder.root_id,
    )
    open_reading_dialog()
    assert calls[0] == ("dialog", True, True)
    assert calls[1] == "dialog-exec"
    assert calls[2][0] == "reader"
    args, kwargs = calls[2][1], calls[2][2]
    assert len(args) == 3
    assert args[0] is context
    assert Path(args[1]) == book
    assert args[2] is win
    assert kwargs == {"item_id": folder.id, "relative_path": "卷一.txt"}
    assert calls[3] == "reader-exec"

    # A standalone book (opened earlier through the reader file dialog).
    calls.clear()
    selected[0] = ReadingPosition(
        path_key=normalize_reading_path(loose),
        locator=text_locator(0, 1),
        percent=12.0,
        updated_at="2026-12-17T09:00:00+00:00",
    )
    open_reading_dialog()
    assert calls[0] == ("dialog", True, True)
    assert calls[1] == "dialog-exec"
    assert calls[2][0] == "reader"
    args, kwargs = calls[2][1], calls[2][2]
    assert len(args) == 3
    assert args[0] is context
    assert normalize_reading_path(args[1]) == normalize_reading_path(loose)
    assert args[2] is win
    assert kwargs == {}
    assert calls[3] == "reader-exec"

    # A position whose library item no longer exists is skipped quietly.
    calls.clear()
    selected[0] = ReadingPosition(
        path_key="stale-key",
        locator=text_locator(0, 0),
        percent=5.0,
        updated_at="2026-12-17T08:00:00+00:00",
        item_id=999_999,
        relative_path="卷一.txt",
        title="已删除 / 卷一",
    )
    open_reading_dialog()
    assert calls == [("dialog", True, True), "dialog-exec"]

    # The toolbar entry follows the language switch.
    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._continue_button.text() == "Continue 2 ▾"
    assert win._continue_button.accessibleName() == "Continue watching and reading, 2 items"
    assert win._continue_button.toolTip() == ("Resume watching or reading where you stopped")
    assert win._continue_reading_action.text() == "Continue reading (2)…"
    assert win.set_language("zh_CN") is True
    qapp.processEvents()
    assert win._continue_button.text() == "继续 2 ▾"


def test_continue_reading_dialog_lists_every_unfinished_book(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    store = ReadingPositions(context.database)
    for index in range(55):
        book = _write(tmp_path / "loose" / f"book-{index:02d}.txt")
        store.save(book, text_locator(0, 0), percent=10.0 + index)

    assert len(store.list_recent()) == 20
    assert len(store.list_recent(limit=None)) == 55

    dialog = ContinueReadingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        assert len(dialog.entries) == 55
        assert dialog._list.count() == 55
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
