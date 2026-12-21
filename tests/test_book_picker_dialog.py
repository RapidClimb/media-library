"""Offscreen UI tests for the book picker dialog and the detail Read button (phase 4)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from media_library.app import bootstrap
from media_library.reader import ReadingPositions, discover_readable_files, text_locator
from media_library.ui.book_picker_dialog import BookPickerDialog
from media_library.ui.main_window import MainWindow


def _write(path: Path, data: bytes | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("正文".encode() if data is None else data)
    return path


def _prepare(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "音声" / "丛书" / "卷一.txt")
    _write(home / "音声" / "丛书" / "卷二.txt")
    _write(home / "音声" / "丛书" / "番外" / "后记.txt")
    _write(home / "音声" / "单书" / "正文.txt")
    _write(home / "音声" / "笔记.txt")
    _write(home / "音声" / "封面集" / "封面.png", b"png")
    _write(home / "游戏" / "同人小说" / "正文.txt")
    _write(home / "游戏" / "某游戏" / "启动.exe", b"exe")
    _write(home / "游戏" / "读我.txt")
    context = bootstrap(home, console_log=False)
    context.library.scan(["voice", "games"])
    voice = {item.name: item for item in context.library.list_items("voice")}
    games = {item.name: item for item in context.library.list_items("games")}
    return context, voice, games


# --------------------------------------------------------------------- dialog


def test_book_picker_lists_files_with_progress_and_reports_selection(qapp, tmp_path: Path) -> None:
    context, voice, _games = _prepare(tmp_path)
    item = voice["丛书"]
    files = discover_readable_files(item)
    assert [entry.relative_path for entry in files] == ["卷一.txt", "卷二.txt", "番外/后记.txt"]
    store = ReadingPositions(context.database)
    store.save_for_item(item.id, "卷一.txt", files[0].path, text_locator(0, 42), percent=42.4)

    dialog = BookPickerDialog(context, item, files)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.files == files
        assert dialog.item is item
        assert dialog.windowTitle() == "选择要阅读的书"
        assert dialog._list.objectName() == "bookPickerList"
        assert dialog._list.accessibleName() == "可阅读文件"
        assert dialog._summary_label.text() == "3 个可阅读文件"
        assert dialog._open_button.text() == "阅读"
        assert dialog._list.count() == 3

        first = dialog._list.item(0).text()
        assert first == "卷一.txt\n已读 42%"
        assert dialog._list.item(1).text() == "卷二.txt\n尚未阅读"
        assert dialog._list.item(2).text() == "番外/后记.txt\n尚未阅读"
        assert dialog._list.item(0).toolTip() == str(files[0].path)
        assert dialog.entry_row("卷二.txt") == 1
        assert dialog.entry_row("番外/后记.txt") == 2
        assert dialog.entry_row("没有这本.txt") == -1
        assert dialog._list.currentRow() == 0
        # Each two-line entry is tall enough to show its progress line.
        row_height = dialog._list.visualItemRect(dialog._list.item(0)).height()
        assert row_height >= 2 * dialog._list.fontMetrics().lineSpacing()
        assert dialog._open_button.isEnabled() is True
        assert dialog.selected is None

        dialog._list.setCurrentRow(2)
        qapp.processEvents()
        assert dialog._open_button.isEnabled() is True
        dialog._open_button.click()
        qapp.processEvents()
        assert dialog.selected == files[2]
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_book_picker_activation_opens_the_current_row(qapp, tmp_path: Path) -> None:
    context, voice, _games = _prepare(tmp_path)
    item = voice["丛书"]
    files = discover_readable_files(item)
    dialog = BookPickerDialog(context, item, files)
    try:
        dialog.show()
        qapp.processEvents()
        dialog._list.setCurrentRow(1)
        dialog._list.itemActivated.emit(dialog._list.currentItem())
        qapp.processEvents()
        assert dialog.selected == files[1]
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_book_picker_empty_state(qapp, tmp_path: Path) -> None:
    context, voice, _games = _prepare(tmp_path)
    dialog = BookPickerDialog(context, voice["封面集"], [])
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.files == []
        assert dialog._list.count() == 0
        assert dialog._list.isVisible() is False
        assert dialog._empty_label.isVisible() is True
        assert dialog._empty_label.text() == "选择要阅读的书"
        assert dialog._empty_label.description_label.text() == "这个条目里没有可阅读的文件。"
        assert dialog._summary_label.isVisible() is False
        assert dialog._open_button.isEnabled() is False
        assert dialog._open_button.isHidden() is True
        dialog._open_selected()
        assert dialog.selected is None
        assert dialog.result() != int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_book_picker_lookup_failure_falls_back_to_unread(qapp, tmp_path: Path, monkeypatch) -> None:
    import media_library.ui.book_picker_dialog as book_picker_module

    context, voice, _games = _prepare(tmp_path)
    item = voice["丛书"]
    files = discover_readable_files(item)

    def boom(self, item_id, relative_path):
        raise RuntimeError("database locked")

    monkeypatch.setattr(book_picker_module.ReadingPositions, "get_for_item", boom)
    dialog = BookPickerDialog(context, item, files)
    try:
        assert [dialog._list.item(row).text() for row in range(3)] == [
            "卷一.txt\n尚未阅读",
            "卷二.txt\n尚未阅读",
            "番外/后记.txt\n尚未阅读",
        ]
        assert dialog._open_button.isEnabled() is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_book_picker_language_switch_uses_english(qapp, tmp_path: Path) -> None:
    context, voice, _games = _prepare(tmp_path)
    item = voice["丛书"]
    files = discover_readable_files(item)
    ReadingPositions(context.database).save_for_item(
        item.id, "卷一.txt", files[0].path, text_locator(0, 42), percent=42.4
    )
    context.translator.set_language("en")
    dialog = BookPickerDialog(context, item, files)
    try:
        assert dialog.windowTitle() == "Choose a book to read"
        assert dialog._open_button.text() == "Read"
        assert dialog._list.accessibleName() == "Readable files"
        assert dialog._summary_label.text() == "3 readable file(s)"
        assert dialog._list.item(0).text() == "卷一.txt\n42% read"
        assert dialog._list.item(1).text() == "卷二.txt\nNot started"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------- main window


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    context, voice, games = _prepare(tmp_path)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, voice, games
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select(win: MainWindow, qapp, category: str, name: str):
    win._nav_buttons[category].click()
    qapp.processEvents()
    names = [win._model.item(row).name for row in range(win._model.rowCount())]
    for row, entry_name in enumerate(names):
        if entry_name == name:
            win._list_view.setCurrentIndex(win._model.index(row, 0))
            qapp.processEvents()
            return win._current_item
    raise AssertionError(f"{category}/{name} not listed; available: {names}")


def test_main_window_detail_read_button_visibility_labels_and_style(qapp, window) -> None:
    win, _context, voice, _games = window

    # A playable audio item holding books keeps Play as the primary action and
    # steps the Read button back to secondary.
    item = _select(win, qapp, "voice", "丛书")
    assert item is not None and item.id == voice["丛书"].id
    assert win._read_button.isVisible() is True
    assert win._read_button.isEnabled() is True
    assert win._read_button.text() == "阅读"
    assert win._read_button.toolTip() == "在阅读器中打开"
    assert win._read_button.accessibleName() == "在阅读器中打开"
    assert win._read_button.objectName() == "secondaryButton"
    assert win._play_button.isVisible() is True and win._play_button.isEnabled() is True

    # A single-book folder keeps Play primary; a standalone TXT file has no
    # playable audio, so Play stays visible but disabled and Read becomes the
    # row's single primary action.
    _select(win, qapp, "voice", "单书")
    assert win._read_button.isVisible() is True and win._read_button.isEnabled() is True
    assert win._read_button.objectName() == "secondaryButton"
    _select(win, qapp, "voice", "笔记.txt")
    assert win._read_button.isVisible() is True and win._read_button.isEnabled() is True
    assert win._read_button.objectName() == "primaryButton"
    assert win._play_button.isVisible() is True and win._play_button.isEnabled() is False

    # A folder without readable files hides Read entirely.
    _select(win, qapp, "voice", "封面集")
    assert win._read_button.isHidden() is True

    # Games: game folders never offer Read (a stray readme.txt inside a game is
    # not a book); a top-level TXT file does, and becomes the single primary
    # action because the game launcher is disabled for it.
    _select(win, qapp, "games", "某游戏")
    assert win._read_button.isHidden() is True
    assert win._play_button.isVisible() is True
    _select(win, qapp, "games", "同人小说")
    assert win._play_button.isVisible() is True
    assert win._read_button.isHidden() is True
    _select(win, qapp, "games", "读我.txt")
    assert win._read_button.isVisible() is True
    assert win._read_button.objectName() == "primaryButton"
    assert win._read_button.isEnabled() is True
    assert win._play_button.isHidden() is True


def test_main_window_read_button_opens_single_book_picker_and_play_fallback(
    qapp, window, monkeypatch
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    win, context, voice, _games = window
    calls: list[object] = []
    picker_state: dict[str, int | None] = {"select_index": None}

    class FakeReaderDialog:
        def __init__(self, *args, **kwargs) -> None:
            calls.append(("reader", args, kwargs))

        def exec(self) -> int:
            calls.append("reader-exec")
            return int(QDialog.DialogCode.Accepted)

    class FakeBookPickerDialog:
        def __init__(self, context_arg, item_arg, files_arg, parent_arg) -> None:
            calls.append(
                (
                    "picker",
                    context_arg is context,
                    item_arg.id,
                    [entry.relative_path for entry in files_arg],
                    parent_arg is win,
                )
            )
            self.files = list(files_arg)
            self.selected = None

        def exec(self) -> int:
            calls.append("picker-exec")
            index = picker_state["select_index"]
            if index is not None:
                self.selected = self.files[index]
            return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(main_window_module, "ReaderDialog", FakeReaderDialog)
    monkeypatch.setattr(main_window_module, "BookPickerDialog", FakeBookPickerDialog)
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no-media dialog must not show")),
    )

    # One readable file: opens the reader directly with the item binding.
    single = _select(win, qapp, "voice", "单书")
    win._read_button.click()
    qapp.processEvents()
    assert calls[0][0] == "reader"
    assert len(calls) == 2
    _tag, args, kwargs = calls[0]
    assert len(args) == 3
    assert args[0] is context
    assert Path(args[1]) == Path(single.full_path) / "正文.txt"
    assert args[2] is win
    assert kwargs == {"item_id": single.id, "relative_path": "正文.txt"}
    assert calls[1] == "reader-exec"

    # Several readable files: the picker asks which book, then the reader opens it.
    calls.clear()
    multi = _select(win, qapp, "voice", "丛书")
    picker_state["select_index"] = 2  # "番外/后记.txt" (a nested relative path)
    win._read_button.click()
    qapp.processEvents()
    assert calls[0] == (
        "picker",
        True,
        multi.id,
        ["卷一.txt", "卷二.txt", "番外/后记.txt"],
        True,
    )
    assert calls[1] == "picker-exec"
    assert calls[2][0] == "reader"
    _tag, args, kwargs = calls[2]
    assert Path(args[1]) == Path(multi.full_path) / "番外" / "后记.txt"
    assert kwargs == {"item_id": multi.id, "relative_path": "番外/后记.txt"}
    assert calls[3] == "reader-exec"

    # Cancelling the picker opens nothing.
    calls.clear()
    picker_state["select_index"] = None
    win._read_button.click()
    qapp.processEvents()
    assert [entry for entry in calls if entry == "reader-exec"] == []
    assert all(not (isinstance(entry, tuple) and entry[0] == "reader") for entry in calls)
    assert len(calls) == 2 and calls[1] == "picker-exec"

    # Playback entry falls back to the reader when an item holds no playable media.
    calls.clear()
    win._open_media_for_item(single)
    qapp.processEvents()
    assert len(calls) == 2 and calls[0][0] == "reader"
    assert calls[0][2] == {"item_id": single.id, "relative_path": "正文.txt"}

    # The detail button follows the language switch while the item stays selected.
    _select(win, qapp, "voice", "单书")
    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._current_item is not None and win._current_item.id == single.id
    assert win._read_button.text() == "Read"
    assert win._read_button.toolTip() == "Open in the reader"
    assert win.set_language("zh_CN") is True
    qapp.processEvents()
    assert win._read_button.text() == "阅读"
