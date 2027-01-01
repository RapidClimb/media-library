from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from media_library.app import bootstrap
from media_library.games import GameLaunchError
from media_library.ui.features.common.error_presenter import ErrorPresenter
from media_library.ui.game_history_dialog import GameHistoryDialog
from media_library.ui.main_window import MainWindow


def _write(path: Path, data: bytes = b"MZ") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def game_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    games_root = home / "游戏"
    star_quest = games_root / "Star Quest"
    _write(star_quest / "StarQuest.exe")
    _write(star_quest / "bin" / "Config.exe")
    _write(star_quest / "readme.txt", b"notes")
    _write(games_root / "Loose Game.exe")
    _write(games_root / "Notes.txt", b"notes")
    context.library.scan(categories=["games"])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, tmp_path
    win._game_timer.stop()
    for active in list(win._active_games.values()):
        active.process.close_tracking()
    win._active_games.clear()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select(win: MainWindow, qapp, name: str):
    win._nav_buttons["games"].click()
    qapp.processEvents()
    items = win._model.items()
    row = next(index for index, item in enumerate(items) if item.name == name)
    win._list_view.setCurrentIndex(win._model.index(row, 0))
    qapp.processEvents()
    return win._model.item(row)


def test_game_detail_fields_and_candidate_actions(qapp, game_window) -> None:
    win, _context, _tmp_path = game_window
    folder = _select(win, qapp, "Star Quest")
    assert win._play_button.isHidden() is False
    assert win._play_button.text() == "启动游戏"
    assert win._play_button.isEnabled() is True
    assert win._detail_field_widgets["activity"].isHidden() is True
    assert win._detail_field_widgets["executable"].isHidden() is False
    assert win._detail_field_widgets["game_activity"].isHidden() is False
    assert win._detail_values["executable"].text() == "尚未选择"
    assert win._choose_exe_button.isHidden() is False
    assert win._choose_exe_button.text() == "选择…"
    assert win._game_history_button.isHidden() is False
    assert win._game_history_button.isEnabled() is False
    assert "最近启动：尚未启动" in win._detail_values["game_activity"].text()
    assert "累计时长：00:00" in win._detail_values["game_activity"].text()
    assert folder.kind == "folder"

    exe = _select(win, qapp, "Loose Game.exe")
    assert exe.kind == "exe"
    assert win._play_button.isHidden() is False
    assert win._play_button.text() == "启动游戏"
    assert win._detail_field_widgets["executable"].isHidden() is False
    assert win._detail_values["executable"].text() == "Loose Game.exe"
    assert win._choose_exe_button.isHidden() is True
    assert win._detail_field_widgets["game_activity"].isHidden() is False

    notes = _select(win, qapp, "Notes.txt")
    assert notes.kind == "txt"
    assert win._play_button.isHidden() is True
    assert win._detail_field_widgets["executable"].isHidden() is True
    assert win._choose_exe_button.isHidden() is True
    assert win._detail_field_widgets["game_activity"].isHidden() is False
    assert win._detail_values["executable"].text() == ""


def test_choose_executable_via_file_dialog_and_validation(qapp, game_window, monkeypatch) -> None:
    win, context, tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    nested_exe = Path(item.full_path) / "bin" / "Config.exe"
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(nested_exe), "Windows 程序 (*.exe)"),
    )
    target = win._choose_game_executable(item)
    qapp.processEvents()
    assert target is not None
    assert target.relative_path == "bin/Config.exe"
    assert win._detail_values["executable"].text() == "bin/Config.exe"
    assert win._choose_exe_button.text() == "更改…"
    resolved = context.games.target_for_item(win._current_item)
    assert resolved is not None and resolved.path == nested_exe.resolve()

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: ("", ""))
    assert win._choose_game_executable(win._current_item) is None
    assert win._detail_values["executable"].text() == "bin/Config.exe"

    outside = tmp_path / "outside.exe"
    _write(outside)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(outside), ""))
    warnings: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    assert win._choose_game_executable(win._current_item) is None
    assert len(warnings) == 1
    assert warnings[0][1] == "选择游戏主程序"
    assert warnings[0][2] == "请在这个游戏条目目录内选择一个存在的 .exe 文件。"
    assert win._detail_values["executable"].text() == "bin/Config.exe"


def test_game_detail_english_labels(qapp, game_window) -> None:
    win, _context, _tmp_path = game_window
    _select(win, qapp, "Star Quest")
    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._play_button.text() == "Launch game"
    assert win._detail_key_labels["executable"].text() == "Main program"
    assert win._detail_values["executable"].text() == "Not selected"
    assert win._choose_exe_button.text() == "Choose…"
    assert win._game_history_button.text() == "View history"
    assert win._game_history_button.isEnabled() is False
    activity = win._detail_values["game_activity"].text()
    assert "Last launched: Never" in activity
    assert "Total time: 00:00" in activity


class FakeGameProcess:
    def __init__(self, remaining: int = 2, exit_code: int = 9) -> None:
        self.pid = 43210
        self.remaining = remaining
        self.exit_code_value = exit_code
        self.closed = False

    def active_process_count(self) -> int:
        return self.remaining

    def exit_code(self) -> int:
        return self.exit_code_value

    def close_tracking(self) -> None:
        self.closed = True


def test_launch_tracks_session_until_process_tree_ends(qapp, game_window, monkeypatch) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    target_path = Path(item.full_path) / "StarQuest.exe"
    context.games.set_target(item, target_path)
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    item = win._current_item
    fake = FakeGameProcess(remaining=2, exit_code=9)
    launches: list[Path] = []

    def fake_launch(path, **kwargs):
        launches.append(Path(path))
        return fake

    monkeypatch.setattr(main_window_module, "launch_game_process", fake_launch)
    win._play_button.click()
    qapp.processEvents()
    win._game_timer.stop()

    assert launches == [target_path.resolve()]
    assert item.id in win._active_games
    assert win._game_status_label.isHidden() is False
    assert "游戏运行中：Star Quest" in win._game_status_label.text()
    assert win._play_button.text() == "游戏运行中"
    assert win._play_button.isEnabled() is False
    assert "正在运行：" in win._detail_values["game_activity"].text()
    time.sleep(0.05)
    win._poll_games()
    qapp.processEvents()
    assert item.id in win._active_games
    assert fake.closed is False

    fake.remaining = 0
    win._poll_games()
    qapp.processEvents()
    assert item.id not in win._active_games
    assert fake.closed is True
    stats = context.games.stats(item.id)
    assert stats.session_count == 1
    assert stats.total_seconds > 0.0
    assert stats.last_started_at is not None
    recent = context.games.recent_sessions(item.id)
    assert len(recent) == 1
    assert recent[0].exit_code == 9
    assert recent[0].executable_relative_path == "StarQuest.exe"
    assert win._game_status_label.isHidden() is True
    assert win._play_button.text() == "启动游戏"
    assert win._play_button.isEnabled() is True
    activity = win._detail_values["game_activity"].text()
    assert "最近启动：" in activity
    assert "尚未启动" not in activity
    assert "正在运行" not in activity
    assert win._game_history_button.isEnabled() is True

    history_calls: list[tuple] = []

    class FakeHistoryDialog:
        def __init__(self, games, item_arg, translator, parent) -> None:
            history_calls.append((games, item_arg.id, parent is win))

        def exec(self) -> int:
            history_calls.append(("exec",))
            return 0

    monkeypatch.setattr(main_window_module, "GameHistoryDialog", FakeHistoryDialog)
    win._game_history_button.click()
    assert history_calls[0][1] == item.id
    assert history_calls[0][2] is True
    assert ("exec",) in history_calls


def test_launch_without_target_prompts_then_launches(qapp, game_window, monkeypatch) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    assert context.games.target_for_item(item) is None
    exe = Path(item.full_path) / "bin" / "Config.exe"
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(exe), "Windows 程序 (*.exe)"),
    )
    fake = FakeGameProcess(remaining=1, exit_code=0)
    launches: list[Path] = []
    monkeypatch.setattr(
        main_window_module,
        "launch_game_process",
        lambda path, **kwargs: (launches.append(Path(path)), fake)[1],
    )
    win._play_button.click()
    qapp.processEvents()
    win._game_timer.stop()
    assert launches == [exe.resolve()]
    assert item.id in win._active_games
    target = context.games.target_for_item(win._current_item)
    assert target is not None
    assert target.relative_path == "bin/Config.exe"
    assert win._detail_values["executable"].text() == "bin/Config.exe"
    fake.remaining = 0
    win._poll_games()
    qapp.processEvents()
    assert item.id not in win._active_games
    assert context.games.stats(item.id).session_count == 1
    assert fake.closed is True


def test_launch_failure_shows_warning_and_records_nothing(qapp, game_window, monkeypatch) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    context.games.set_target(item, Path(item.full_path) / "StarQuest.exe")
    win._reload_items(preserve_selection=True)
    qapp.processEvents()

    def fail_launch(path, **kwargs):
        raise GameLaunchError("synthetic launch failure")

    monkeypatch.setattr(main_window_module, "launch_game_process", fail_launch)
    presentations: list[tuple[object, dict, str]] = []

    def capture_present(self, error, **kwargs):
        result = self.describe(error, message_key=kwargs.get("message_key"))
        presentations.append((error, kwargs, result.message))
        return result

    monkeypatch.setattr(ErrorPresenter, "present", capture_present)
    win._play_button.click()
    qapp.processEvents()
    assert len(presentations) == 1
    error, kwargs, message = presentations[0]
    assert isinstance(error, GameLaunchError)
    assert kwargs["title"] == "无法启动游戏"
    assert kwargs["message_key"] == "game.launch.failed_message"
    assert "synthetic launch failure" in message
    assert callable(kwargs["retry"])
    assert item.id not in win._active_games
    assert win._game_status_label.isHidden() is True
    assert win._play_button.text() == "启动游戏"
    assert context.games.stats(item.id).session_count == 0


def test_close_confirmation_no_then_yes_finalizes_game(qapp, game_window, monkeypatch) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    context.games.set_target(item, Path(item.full_path) / "StarQuest.exe")
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    fake = FakeGameProcess(remaining=1, exit_code=0)
    monkeypatch.setattr(main_window_module, "launch_game_process", lambda path, **kwargs: fake)
    win._play_button.click()
    qapp.processEvents()
    win._game_timer.stop()
    assert win._current_item.id in win._active_games

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.No,
    )
    win.close()
    qapp.processEvents()
    assert win.isVisible() is True
    assert win._current_item.id in win._active_games
    assert fake.closed is False

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    win.close()
    qapp.processEvents()
    assert win.isVisible() is False
    assert win._active_games == {}
    assert fake.closed is True
    assert context.games.stats(item.id).session_count == 1
    assert context.games.stats(item.id).total_seconds >= 0.0


def test_game_history_dialog_lists_recent_sessions_and_empty_state(qapp, game_window) -> None:
    win, context, _tmp_path = game_window
    del win
    items = {item.name: item for item in context.library.list_items("games")}
    item = items["Star Quest"]
    empty_item = items["Loose Game.exe"]
    context.games.record_session(
        item.id,
        "2026-12-15T10:00:00+00:00",
        "2026-12-15T10:00:30+00:00",
        30.0,
        "StarQuest.exe",
        0,
    )
    context.games.record_session(
        item.id,
        "2026-12-15T11:00:00+00:00",
        "2026-12-15T11:00:45+00:00",
        45.0,
        "StarQuest.exe",
        0,
    )
    dialog = GameHistoryDialog(context.games, item, context.translator)
    empty_dialog = GameHistoryDialog(context.games, empty_item, context.translator)
    try:
        dialog.show()
        empty_dialog.show()
        qapp.processEvents()
        assert dialog._list.count() == 2
        assert dialog._list.isHidden() is False
        assert "共 2 次已完成会话 / 累计 01:15" in dialog._summary_label.text()
        assert "时长 00:45" in dialog._list.item(0).text()
        assert "时长 00:30" in dialog._list.item(1).text()
        assert dialog._list.item(0).toolTip() == "StarQuest.exe"
        assert empty_dialog._list.count() == 0
        assert empty_dialog._list.isHidden() is True
        assert empty_dialog._summary_label.text() == "还没有已完成的启动记录。"
    finally:
        dialog.close()
        empty_dialog.close()
        dialog.deleteLater()
        empty_dialog.deleteLater()
        qapp.processEvents()
