from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.inbox import INBOX_CATEGORY
from media_library.ui.main_window import MainWindow
from media_library.ui.move_dialog import MoveDialog
from media_library.ui.move_history_dialog import MoveHistoryDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def inbox_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    inbox = context.paths.inbox_dir
    _write(inbox / "Conflict Clip.mp4", b"new content")
    _write(home / "视频" / "Conflict Clip.mp4", b"old content")
    _write(inbox / "Games Pack" / "Game.exe", b"MZ")
    _write(inbox / "Games Pack" / "data.dat", b"data")
    _write(inbox / "Loose Audio.mp3", b"audio")
    _write(inbox / "S01E01 合成番剧.mp4", b"video")
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home
    win._game_timer.stop()
    for active in list(win._active_games.values()):
        active.process.close_tracking()
    win._active_games.clear()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select_inbox(win: MainWindow, qapp, name: str):
    win._nav_buttons[INBOX_CATEGORY].click()
    qapp.processEvents()
    items = win._model.items()
    row = next(index for index, item in enumerate(items) if item.name == name)
    win._list_view.setCurrentIndex(win._model.index(row, 0))
    qapp.processEvents()
    return win._model.item(row)


def test_inbox_navigation_details_search_and_empty_state(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    empty_context = bootstrap(tmp_path / "empty-home", console_log=False)
    empty_win = MainWindow(empty_context)
    empty_win.show()
    qapp.processEvents()
    assert wait_for_scan(empty_win) is True
    try:
        empty_win._nav_buttons[INBOX_CATEGORY].click()
        qapp.processEvents()
        assert empty_win._page_title.text() == "待整理"
        assert empty_win._model.rowCount() == 0
        assert empty_win._results_label.text() == "共 0 个条目"
        assert empty_win._stack.currentWidget() is empty_win._empty_state
        assert empty_win._empty_title.text() == "待整理文件夹是空的"
        assert str(empty_context.paths.inbox_dir) in empty_win._empty_description.text()
        assert empty_win._empty_roots.isHidden() is True
        assert empty_win._move_history_action.isVisible() is True
        assert empty_win._search_input.isEnabled() is True
    finally:
        empty_win.close()
        empty_win.deleteLater()
        qapp.processEvents()

    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    inbox = context.paths.inbox_dir
    _write(inbox / "Conflict Clip.mp4", b"new")
    _write(home / "视频" / "Conflict Clip.mp4", b"old")
    _write(inbox / "Games Pack" / "Game.exe", b"MZ")
    _write(inbox / "Games Pack" / "data.dat", b"data")
    _write(inbox / "Loose Audio.mp3", b"audio")
    _write(inbox / "S01E01 合成番剧.mp4", b"video")
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    try:
        win._nav_buttons[INBOX_CATEGORY].click()
        qapp.processEvents()
        assert win._page_title.text() == "待整理"
        assert win._results_label.text() == "共 4 个条目"
        assert [item.name for item in win._model.items()] == [
            "Conflict Clip.mp4",
            "Games Pack",
            "Loose Audio.mp3",
            "S01E01 合成番剧.mp4",
        ]
        assert all(item.category == "inbox" for item in win._model.items())
        assert all(item.id < 0 for item in win._model.items())
        assert win._move_history_action.isVisible() is True

        _select_inbox(win, qapp, "Games Pack")
        assert win._detail_title.text() == "Games Pack"
        assert win._detail_cover.text() == "待整理"
        assert win._detail_status.text() == "待整理"
        assert win._detail_values["category"].text() == "待整理"
        assert win._detail_values["location"].text() == str(inbox / "Games Pack")
        assert win._detail_values["root"].text() == str(inbox)
        assert win._play_button.isHidden() is False
        assert win._play_button.text() == "整理到媒体库…"
        assert win._play_button.isEnabled() is True
        assert win._metadata_button.isHidden() is True
        assert win._detail_field_widgets["metadata"].isHidden() is True
        assert win._detail_field_widgets["activity"].isHidden() is True
        assert win._detail_field_widgets["indexed"].isHidden() is True
        assert win._detail_field_widgets["executable"].isHidden() is True
        assert win._detail_field_widgets["game_activity"].isHidden() is True

        win._search_input.setText("S01E01")
        qapp.processEvents()
        assert [item.name for item in win._model.items()] == ["S01E01 合成番剧.mp4"]
        assert win._results_label.text() == "找到 1 个条目"
        assert win._detail_title.text() == "S01E01 合成番剧"
        win._search_input.clear()
        qapp.processEvents()
        assert win._model.rowCount() == 4

        win._nav_buttons["videos"].click()
        qapp.processEvents()
        assert win._move_history_action.isVisible() is False
        row = next(
            index
            for index, entry in enumerate(win._model.items())
            if entry.name == "Conflict Clip.mp4"
        )
        win._list_view.setCurrentIndex(win._model.index(row, 0))
        qapp.processEvents()
        assert win._metadata_button.isHidden() is False
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_move_dialog_conflict_preview_and_execute(qapp, inbox_window) -> None:
    win, context, home = inbox_window
    del win
    source_item = next(
        item for item in context.inbox.library_items() if item.name == "Conflict Clip.mp4"
    )
    dialog = MoveDialog(context, Path(source_item.full_path))
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._category_combo.currentData() == "videos"
        suggestions = dialog._suggestion_label.text()
        assert "视频 · 置信度 80%" in suggestions
        assert "包含视频文件" in suggestions
        assert "番剧 · 置信度 55%" in suggestions
        assert dialog._root_combo.currentData() == str((home / "视频").resolve())
        assert dialog._root_combo.currentText().endswith("（默认）")
        assert "Conflict Clip (2).mp4" in dialog._target_label.text()
        assert dialog._conflict_label.isHidden() is False
        assert "保留两者" in dialog._conflict_label.text()
        assert "Conflict Clip (2).mp4" in dialog._conflict_label.text()
        assert dialog._move_button.isEnabled() is True
        assert dialog._move_button.text() == "确认移动"
        assert dialog._status_label.text() == ""

        dialog._move_button.click()
        qapp.processEvents()
        assert dialog.moved is True
        result = dialog.result
        assert result is not None
        assert result.status == "completed"
        assert result.method == "rename"
        assert result.plan.final_name == "Conflict Clip (2).mp4"
        assert "已移动：" in dialog._status_label.text()
        assert "Conflict Clip (2).mp4" in dialog._status_label.text()
        assert dialog._move_button.text() == "完成"
        assert dialog._category_combo.isEnabled() is False
        assert dialog._root_combo.isEnabled() is False
        assert dialog._conflict_label.isHidden() is True
        assert not (context.paths.inbox_dir / "Conflict Clip.mp4").exists()
        assert (home / "视频" / "Conflict Clip.mp4").read_bytes() == b"old content"
        assert (home / "视频" / "Conflict Clip (2).mp4").read_bytes() == b"new content"
        dialog._move_button.click()
        qapp.processEvents()
        assert dialog.isVisible() is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
    record = context.mover.recent_history()[0]
    assert record.conflict_renamed is True
    assert record.final_name == "Conflict Clip (2).mp4"
    assert record.method == "rename"


def test_move_dialog_games_suggestion_and_english(qapp, inbox_window) -> None:
    win, context, home = inbox_window
    item = _select_inbox(win, qapp, "Games Pack")
    assert win.set_language("en") is True
    qapp.processEvents()
    dialog = MoveDialog(context, Path(item.full_path))
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.windowTitle() == "Games Pack · Sort into library"
        assert dialog._category_combo.currentData() == "games"
        assert "Games · confidence 90%" in dialog._suggestion_label.text()
        assert "contains an executable" in dialog._suggestion_label.text()
        assert dialog._root_combo.currentData() == str((home / "游戏").resolve())
        assert dialog._move_button.text() == "Confirm move"
        assert dialog._conflict_label.isHidden() is True

        dialog._category_combo.setCurrentIndex(dialog._category_combo.findData("images"))
        qapp.processEvents()
        assert dialog._root_combo.currentData() == str((home / "图片").resolve())
        assert "After moving:" in dialog._target_label.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_main_window_move_button_moves_item_refreshes_and_scans(
    qapp, inbox_window, monkeypatch, wait_for_scan
) -> None:
    win, context, home = inbox_window
    _select_inbox(win, qapp, "Loose Audio.mp3")
    assert win._play_button.text() == "整理到媒体库…"

    def auto_exec(dialog) -> int:
        dialog._confirm_move()
        dialog.accept()
        return 1

    monkeypatch.setattr(MoveDialog, "exec", auto_exec)
    win._play_button.click()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    assert not (context.paths.inbox_dir / "Loose Audio.mp3").exists()
    assert (home / "音声" / "Loose Audio.mp3").read_bytes() == b"audio"
    assert [item.name for item in win._model.items()] == [
        "Conflict Clip.mp4",
        "Games Pack",
        "S01E01 合成番剧.mp4",
    ]
    assert win._results_label.text() == "共 3 个条目"
    moved_items = context.library.list_items("voice")
    assert any(item.name == "Loose Audio.mp3" for item in moved_items)
    win._nav_buttons["voice"].click()
    qapp.processEvents()
    assert "Loose Audio.mp3" in [item.name for item in win._model.items()]
    record = context.mover.recent_history()[0]
    assert record.final_name == "Loose Audio.mp3"
    assert record.category == "voice"
    assert record.method == "rename"
    assert record.status == "completed"

    history = MoveHistoryDialog(context)
    try:
        history.show()
        qapp.processEvents()
        assert history._summary_label.text() == "共 1 条整理记录"
        assert history._list.count() == 1
        text = history._list.item(0).text()
        assert "Loose Audio.mp3 → 音声 · 已完成" in text
        assert "同盘重命名" in text
        assert "来自：" in text and "到：" in text
        assert str(home / "音声") in text
        assert history._list.isHidden() is False
    finally:
        history.close()
        history.deleteLater()
        qapp.processEvents()


def test_move_history_empty_state_and_button_wiring(qapp, inbox_window, monkeypatch) -> None:
    import media_library.ui.main_window as main_window_module

    win, context, _home = inbox_window
    win._nav_buttons[INBOX_CATEGORY].click()
    qapp.processEvents()
    empty = MoveHistoryDialog(context)
    try:
        empty.show()
        qapp.processEvents()
        assert empty._summary_label.text() == "还没有整理记录。"
        assert empty._list.isHidden() is True
        assert empty._list.count() == 0
    finally:
        empty.close()
        empty.deleteLater()
        qapp.processEvents()

    calls: list[tuple] = []

    class FakeHistoryDialog:
        def __init__(self, context_arg, parent) -> None:
            calls.append((context_arg is context, parent is win))

        def exec(self) -> int:
            calls.append("exec")
            return 0

    monkeypatch.setattr(main_window_module, "MoveHistoryDialog", FakeHistoryDialog)
    win._move_history_action.trigger()
    qapp.processEvents()
    assert calls[0] == (True, True)
    assert "exec" in calls
