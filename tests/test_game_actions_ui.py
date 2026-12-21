"""Offscreen UI tests for the launch-action editor and mode-aware game tracking."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from media_library.app import bootstrap
from media_library.games import ProcessInfo
from media_library.i18n import Translator
from media_library.ui.game_actions_dialog import GameActionsDialog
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
    _write(star_quest / "data" / "readme.txt", b"data")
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


def _game_item(context, name: str = "Star Quest"):
    return next(item for item in context.library.list_items("games") if item.name == name)


def _make_dialog(qapp, context, item) -> GameActionsDialog:
    dialog = GameActionsDialog(context.games, item, context.translator)
    dialog.show()
    qapp.processEvents()
    return dialog


def _close_dialog(dialog: GameActionsDialog, qapp) -> None:
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


class FakeGameProcess:
    """A process session whose Job Object count is deliberately observable."""

    def __init__(self, *, exit_code_value=None, remaining: int = 0) -> None:
        self.pid = 43210
        self.exit_code_value = exit_code_value
        self.remaining = remaining
        self.count_calls = 0
        self.closed = False

    def active_process_count(self) -> int:
        self.count_calls += 1
        return self.remaining

    def exit_code(self):
        return self.exit_code_value

    def close_tracking(self) -> None:
        self.closed = True


def test_dialog_creates_edits_deletes_and_switches_default(qapp, game_window, monkeypatch) -> None:
    _win, context, _tmp_path = game_window
    item = _game_item(context)
    root = Path(item.full_path).resolve()
    dialog = _make_dialog(qapp, context, item)
    try:
        assert dialog._actions_list.count() == 0
        assert dialog._status_label.text() == "还没有启动动作。点击「新建动作」添加一个。"
        assert dialog._delete_button.isEnabled() is False
        assert dialog._default_button.isEnabled() is False
        assert dialog._editor_title.text() == "新建启动动作"
        assert dialog.changed is False

        # First action: browse to an executable, set arguments, cwd, and tracking.
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(root / "StarQuest.exe"), ""),
        )
        dialog._new_button_widget.click()
        qapp.processEvents()
        dialog._browse_button.click()
        qapp.processEvents()
        assert dialog._executable_edit.text() == "StarQuest.exe"
        assert dialog._executable_path == str((root / "StarQuest.exe").resolve())
        dialog._name_edit.setText("窗口模式")
        dialog._arguments_edit.setText('--windowed "My Saves"')
        dialog._working_directory_edit.setText("data")
        index = dialog._tracking_combo.findData("original_process")
        assert index >= 0
        dialog._tracking_combo.setCurrentIndex(index)
        qapp.processEvents()
        assert "只计时原始进程" in dialog._tracking_hint_label.text()
        dialog._save_button.click()
        qapp.processEvents()

        actions = context.games.list_actions(item.id)
        assert len(actions) == 1
        first = actions[0]
        assert (
            first.name,
            first.executable_relative_path,
            first.arguments,
            first.working_directory,
            first.tracking_mode,
        ) == ("窗口模式", "StarQuest.exe", '--windowed "My Saves"', "data", "original_process")
        assert first.is_default is True
        assert dialog.changed is True
        assert dialog._editing_id == first.id
        assert dialog._actions_list.count() == 1
        listed = dialog._actions_list.item(0).text()
        assert "窗口模式" in listed and "默认" in listed
        assert dialog._status_label.text() == "启动动作已保存。"
        assert dialog._delete_button.isEnabled() is True
        assert dialog._default_button.isEnabled() is False
        assert dialog._editor_title.text() == "编辑启动动作"

        # New action clears the editor; the second action is not the default.
        dialog._new_button_widget.click()
        qapp.processEvents()
        assert dialog._editing_id is None
        assert dialog._name_edit.text() == "" and dialog._executable_edit.text() == ""
        assert dialog._editor_title.text() == "新建启动动作"
        assert dialog._delete_button.isEnabled() is False
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(root / "bin" / "Config.exe"), ""),
        )
        dialog._browse_button.click()
        dialog._name_edit.setText("配置工具")
        dialog._tracking_combo.setCurrentIndex(dialog._tracking_combo.findData("process_name"))
        dialog._save_button.click()
        qapp.processEvents()
        actions = context.games.list_actions(item.id)
        assert [action.name for action in actions] == ["窗口模式", "配置工具"]
        second = actions[1]
        assert second.is_default is False
        assert second.executable_relative_path == "bin/Config.exe"
        assert dialog._editing_id == second.id
        assert dialog._actions_list.count() == 2
        assert "默认" in dialog._actions_list.item(0).text()
        assert "默认" not in dialog._actions_list.item(1).text()
        assert dialog._default_button.isEnabled() is True
        assert context.games.target_for_item(item).action_id == first.id

        # Make the second action the default.
        dialog._default_button.click()
        qapp.processEvents()
        flags = {action.name: action.is_default for action in context.games.list_actions(item.id)}
        assert flags == {"窗口模式": False, "配置工具": True}
        assert "默认" in dialog._actions_list.item(1).text()
        assert "默认" not in dialog._actions_list.item(0).text()
        assert dialog._status_label.text() == "已设为默认启动动作。"
        assert dialog._editing_id == second.id
        assert context.games.target_for_item(item).action_id == second.id
        assert dialog._default_button.isEnabled() is False

        # Editing the selected action updates only its stored fields.
        dialog._name_edit.setText("配置工具（安全）")
        dialog._arguments_edit.setText("--safe")
        dialog._working_directory_edit.setText("data")
        dialog._tracking_combo.setCurrentIndex(dialog._tracking_combo.findData("directory"))
        dialog._save_button.click()
        qapp.processEvents()
        edited = next(a for a in context.games.list_actions(item.id) if a.id == second.id)
        assert (
            edited.name,
            edited.arguments,
            edited.working_directory,
            edited.tracking_mode,
        ) == ("配置工具（安全）", "--safe", "data", "directory")
        assert edited.is_default is True
        assert dialog._editing_id == second.id
        assert "配置工具（安全）" in dialog._actions_list.item(1).text()
        assert dialog._status_label.text() == "启动动作已保存。"

        # Answering No keeps the default action in place.
        monkeypatch.setattr(
            QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.No
        )
        dialog._delete_button.click()
        qapp.processEvents()
        assert len(context.games.list_actions(item.id)) == 2
        assert dialog._editing_id == second.id

        # Confirming deletes the default and promotes the remaining action.
        monkeypatch.setattr(
            QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
        )
        dialog._delete_button.click()
        qapp.processEvents()
        remaining = context.games.list_actions(item.id)
        assert [action.name for action in remaining] == ["窗口模式"]
        assert remaining[0].is_default is True
        assert dialog._actions_list.count() == 1
        assert dialog._editing_id == remaining[0].id
        assert dialog._status_label.text() == "启动动作已删除。"
        assert "默认" in dialog._actions_list.item(0).text()
        assert context.games.target_for_item(item).action_id == remaining[0].id

        # Deleting the last action returns the editor to the empty state.
        dialog._delete_button.click()
        qapp.processEvents()
        assert context.games.list_actions(item.id) == []
        assert context.games.target_for_item(item) is None
        assert dialog._actions_list.count() == 0
        assert dialog._editing_id is None
        assert dialog._name_edit.text() == "" and dialog._executable_edit.text() == ""
        assert dialog._editor_title.text() == "新建启动动作"
        assert dialog._delete_button.isEnabled() is False
        assert dialog._default_button.isEnabled() is False
    finally:
        _close_dialog(dialog, qapp)


def test_dialog_rejects_bad_executables_and_shows_save_errors_inline(
    qapp, game_window, monkeypatch, tmp_path: Path
) -> None:
    _win, context, _ = game_window
    item = _game_item(context)
    root = Path(item.full_path).resolve()
    dialog = _make_dialog(qapp, context, item)
    try:
        outside = tmp_path / "outside.exe"
        _write(outside)
        for candidate in (outside, root / "Missing.exe", root / "readme.txt"):
            monkeypatch.setattr(
                QFileDialog,
                "getOpenFileName",
                lambda *args, _candidate=candidate, **kwargs: (str(_candidate), ""),
            )
            dialog._browse_button.click()
            qapp.processEvents()
            assert dialog._executable_path == ""
            assert dialog._executable_edit.text() == ""
            assert dialog._status_label.text() == "请选择这个游戏文件夹内一个存在的 .exe 文件。"
        assert context.games.list_actions(item.id) == []

        # Saving without an executable is refused before touching the service.
        dialog._name_edit.setText("坏动作")
        dialog._save_button.click()
        qapp.processEvents()
        assert context.games.list_actions(item.id) == []
        assert dialog._status_label.text() == "请选择这个游戏文件夹内一个存在的 .exe 文件。"
        assert dialog.isVisible() is True

        # A valid executable with an empty name surfaces the service error inline.
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(root / "StarQuest.exe"), ""),
        )
        dialog._browse_button.click()
        dialog._name_edit.setText("   ")
        dialog._save_button.click()
        qapp.processEvents()
        assert context.games.list_actions(item.id) == []
        assert dialog._status_label.text().startswith("无法保存启动动作：")
        assert dialog.isVisible() is True

        # A working directory outside the game folder fails validation and is not stored.
        dialog._name_edit.setText("窗口模式")
        dialog._working_directory_edit.setText("missing-dir")
        dialog._save_button.click()
        qapp.processEvents()
        assert context.games.list_actions(item.id) == []
        assert dialog._status_label.text().startswith("无法保存启动动作：")
        assert dialog.isVisible() is True

        dialog._working_directory_edit.setText("data")
        dialog._save_button.click()
        qapp.processEvents()
        actions = context.games.list_actions(item.id)
        assert len(actions) == 1 and actions[0].working_directory == "data"
        assert dialog._status_label.text() == "启动动作已保存。"

        # A failing update leaves the stored action untouched and keeps the dialog open.
        dialog._arguments_edit.setText("--changed")
        dialog._working_directory_edit.setText("does-not-exist")
        dialog._save_button.click()
        qapp.processEvents()
        stored = context.games.list_actions(item.id)[0]
        assert stored.arguments == ""
        assert stored.working_directory == "data"
        assert dialog._status_label.text().startswith("无法保存启动动作：")
        assert dialog.isVisible() is True

        # A failing delete also stays inline.
        monkeypatch.setattr(
            QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
        )

        def fail_delete(*args, **kwargs):
            from media_library.games import GameError

            raise GameError("synthetic delete failure")

        monkeypatch.setattr(context.games, "delete_action", fail_delete)
        dialog._delete_button.click()
        qapp.processEvents()
        assert len(context.games.list_actions(item.id)) == 1
        assert "无法删除启动动作：" in dialog._status_label.text()
        assert "synthetic delete failure" in dialog._status_label.text()
        assert dialog.isVisible() is True
    finally:
        _close_dialog(dialog, qapp)


def test_dialog_english_labels(qapp, game_window) -> None:
    _win, context, _tmp_path = game_window
    item = _game_item(context)
    dialog = GameActionsDialog(context.games, item, Translator("en"))
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog.windowTitle() == "Star Quest / Launch options"
        assert dialog._new_button_widget.text() == "New action"
        assert dialog._save_button.text() == "Save"
        assert dialog._delete_button.text() == "Delete"
        assert dialog._default_button.text() == "Set default"
        assert dialog._browse_button.text() == "Choose exe…"
        assert dialog._close_button.text() == "Close"
        assert dialog._editor_title.text() == "New launch action"
        assert dialog._status_label.text() == "No launch actions yet. Use “New action” to add one."
        modes = [
            dialog._tracking_combo.itemData(index)
            for index in range(dialog._tracking_combo.count())
        ]
        assert modes == ["process_tree", "original_process", "directory", "process_name"]
        assert dialog._tracking_combo.itemText(0) == "Original process + child processes"
        assert "Job Object" in dialog._tracking_hint_label.text()
        for index in range(1, dialog._tracking_combo.count()):
            dialog._tracking_combo.setCurrentIndex(index)
            qapp.processEvents()
            assert dialog._tracking_hint_label.text() != ""
    finally:
        _close_dialog(dialog, qapp)


def test_dialog_surfaces_load_errors_without_crashing(qapp, game_window, monkeypatch) -> None:
    _win, context, _tmp_path = game_window
    item = _game_item(context)

    def fail_list(item_id):
        raise sqlite3.OperationalError("synthetic list failure")

    monkeypatch.setattr(context.games, "list_actions", fail_list)
    dialog = _make_dialog(qapp, context, item)
    try:
        assert dialog._actions_list.count() == 0
        assert dialog._status_label.text().startswith("无法读取启动动作：")
        assert "synthetic list failure" in dialog._status_label.text()
        assert dialog._editor_title.text() == "新建启动动作"
        assert dialog._delete_button.isEnabled() is False
        assert dialog.isVisible() is True
    finally:
        _close_dialog(dialog, qapp)


def test_main_window_launch_options_button_opens_dialog(qapp, game_window, monkeypatch) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    assert win._game_actions_button.isHidden() is False
    assert win._game_actions_button.text() == "启动配置…"
    assert win._game_actions_button.isEnabled() is True
    assert win._game_history_button.isHidden() is False

    _select(win, qapp, "Loose Game.exe")
    assert win._game_actions_button.isHidden() is True
    _select(win, qapp, "Notes.txt")
    assert win._game_actions_button.isHidden() is True
    item = _select(win, qapp, "Star Quest")

    calls: list[tuple] = []

    class FakeDialog:
        def __init__(self, games, dialog_item, translator, parent) -> None:
            calls.append((games, dialog_item.id, translator, parent))

        def exec(self) -> int:
            calls.append(("exec",))
            return 0

        def deleteLater(self) -> None:
            calls.append(("deleteLater",))

    monkeypatch.setattr(main_window_module, "GameActionsDialog", FakeDialog)
    win._game_actions_button.click()
    qapp.processEvents()
    assert calls[0][0] is context.games
    assert calls[0][1] == item.id
    assert calls[0][2] is context.translator
    assert calls[0][3] is win
    assert ("exec",) in calls
    assert calls[-1] == ("deleteLater",)

    # The entry follows live language switching like the other game-detail controls.
    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._game_actions_button.text() == "Launch options…"
    assert win._game_actions_button.isHidden() is False
    assert win._play_button.text() == "Launch game"


def test_choose_exe_button_still_updates_only_the_default_action(
    qapp, game_window, monkeypatch
) -> None:
    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    root = Path(item.full_path).resolve()
    games = context.games
    first = games.create_action(
        item,
        name="Windowed",
        executable_path=root / "StarQuest.exe",
        arguments="--windowed",
        working_directory="data",
        tracking_mode="original_process",
    )
    second = games.create_action(item, name="Config", executable_path=root / "bin" / "Config.exe")
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    item = win._current_item
    assert win._detail_values["executable"].text() == "StarQuest.exe"

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(root / "bin" / "Config.exe"), ""),
    )
    target = win._choose_game_executable(item)
    qapp.processEvents()
    assert target is not None and target.action_id == first.id
    assert win._detail_values["executable"].text() == "bin/Config.exe"
    actions = {action.id: action for action in games.list_actions(item.id)}
    assert actions[first.id].executable_relative_path == "bin/Config.exe"
    assert actions[first.id].arguments == "--windowed"
    assert actions[first.id].working_directory == "data"
    assert actions[first.id].tracking_mode == "original_process"
    assert actions[first.id].is_default is True
    assert actions[second.id].is_default is False
    assert actions[second.id].executable_relative_path == "bin/Config.exe"
    assert win._game_actions_button.isHidden() is False


def test_launch_uses_default_action_options_and_original_process_tracking(
    qapp, game_window, monkeypatch
) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _tmp_path = game_window
    item = _select(win, qapp, "Star Quest")
    root = Path(item.full_path).resolve()
    games = context.games
    first = games.create_action(
        item,
        name="Windowed",
        executable_path=root / "StarQuest.exe",
        arguments='--windowed "My Saves"',
        working_directory="data",
        tracking_mode="original_process",
    )
    second = games.create_action(item, name="Config", executable_path=root / "bin" / "Config.exe")
    assert second.is_default is False
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    item = win._current_item
    assert win._detail_values["executable"].text() == "StarQuest.exe"

    fake = FakeGameProcess(exit_code_value=None, remaining=99)
    launches: list[tuple[Path, dict]] = []

    def fake_launch(path, **kwargs):
        launches.append((Path(path), kwargs))
        return fake

    monkeypatch.setattr(main_window_module, "launch_game_process", fake_launch)
    win._play_button.click()
    qapp.processEvents()
    win._game_timer.stop()

    assert len(launches) == 1
    launched_path, kwargs = launches[0]
    assert launched_path == (root / "StarQuest.exe").resolve()
    assert kwargs["arguments"] == ("--windowed", "My Saves")
    assert kwargs["cwd"] == (root / "data").resolve()
    active = win._active_games[item.id]
    assert active.tracking_mode == "original_process"
    assert active.action_id == first.id
    assert active.action_name == "Windowed"
    assert active.executable_name == "StarQuest.exe"
    assert active.executable_relative_path == "StarQuest.exe"
    # Directory tracking always watches the executable's folder, never the cwd.
    assert active.tracking_directory == str(root)

    # Only the original process matters: the Job Object count is never consulted.
    win._poll_games()
    qapp.processEvents()
    assert item.id in win._active_games
    assert fake.count_calls == 0

    fake.exit_code_value = 7
    win._poll_games()
    qapp.processEvents()
    assert item.id not in win._active_games
    assert fake.closed is True
    assert fake.count_calls == 0
    stats = games.stats(item.id)
    assert stats.session_count == 1
    recent = games.recent_sessions(item.id)
    assert len(recent) == 1
    assert recent[0].exit_code == 7
    assert recent[0].executable_relative_path == "StarQuest.exe"


def test_directory_tracking_keeps_the_session_alive_while_folder_processes_run(
    qapp, game_window, monkeypatch, tmp_path: Path
) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _ = game_window
    item = _select(win, qapp, "Star Quest")
    root = Path(item.full_path).resolve()
    games = context.games
    games.create_action(
        item,
        name="Play",
        executable_path=root / "StarQuest.exe",
        working_directory="data",
        tracking_mode="directory",
    )
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    item = win._current_item
    fake = FakeGameProcess(exit_code_value=3, remaining=99)
    monkeypatch.setattr(main_window_module, "launch_game_process", lambda path, **kwargs: fake)
    win._play_button.click()
    qapp.processEvents()
    win._game_timer.stop()

    active = win._active_games[item.id]
    assert active.tracking_mode == "directory"
    # The action sets working_directory="data", but the exe lives in the game
    # root: the tracked folder is the exe's parent, not the cwd.
    assert active.tracking_directory == str(root)

    # Only the executable in the game root is running. With the old
    # working-directory-based tracking this first poll counted 0 processes
    # inside "data" and ended the session immediately.
    root_exe_only = [
        ProcessInfo(pid=100, name="StarQuest.exe", executable_path=str(root / "StarQuest.exe"))
    ]
    monkeypatch.setattr(main_window_module, "list_processes", lambda: root_exe_only)
    win._poll_games()
    qapp.processEvents()
    assert item.id in win._active_games
    assert fake.closed is False
    assert fake.count_calls == 0

    # Processes in subfolders of the executable's folder count as well.
    nested_exe = root / "data" / "sub" / "Helper.exe"
    running = [
        ProcessInfo(pid=101, name="StarQuest.exe", executable_path=str(root / "StarQuest.exe")),
        ProcessInfo(pid=102, name="Helper.exe", executable_path=str(nested_exe)),
    ]
    monkeypatch.setattr(main_window_module, "list_processes", lambda: running)
    win._poll_games()
    qapp.processEvents()
    assert item.id in win._active_games
    assert fake.count_calls == 0

    monkeypatch.setattr(
        main_window_module,
        "list_processes",
        lambda: [
            ProcessInfo(pid=103, name="Other.exe", executable_path=str(tmp_path / "Elsewhere.exe"))
        ],
    )
    win._poll_games()
    qapp.processEvents()
    assert item.id not in win._active_games
    assert fake.closed is True
    assert fake.count_calls == 0
    recent = games.recent_sessions(item.id)
    assert len(recent) == 1
    assert recent[0].exit_code == 3


def test_process_name_tracking_counts_system_wide_processes_with_that_exe_name(
    qapp, game_window, monkeypatch, tmp_path: Path
) -> None:
    import media_library.ui.main_window_games as main_window_module

    win, context, _ = game_window
    item = _select(win, qapp, "Star Quest")
    root = Path(item.full_path).resolve()
    games = context.games
    games.create_action(
        item,
        name="Config",
        executable_path=root / "bin" / "Config.exe",
        tracking_mode="process_name",
    )
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    item = win._current_item
    fake = FakeGameProcess(exit_code_value=0, remaining=88)
    launches: list[tuple[Path, dict]] = []
    monkeypatch.setattr(
        main_window_module,
        "launch_game_process",
        lambda path, **kwargs: (launches.append((Path(path), kwargs)), fake)[1],
    )
    win._play_button.click()
    qapp.processEvents()
    win._game_timer.stop()

    assert len(launches) == 1
    assert launches[0][0] == (root / "bin" / "Config.exe").resolve()
    assert launches[0][1]["cwd"] == (root / "bin").resolve()
    active = win._active_games[item.id]
    assert active.tracking_mode == "process_name"
    assert active.executable_name == "Config.exe"

    def snapshot():
        return [
            ProcessInfo(
                pid=201,
                name="config.EXE",
                executable_path=str(tmp_path / "other" / "config.exe"),
            ),
            ProcessInfo(
                pid=202,
                name="Config.exe.bak",
                executable_path=str(root / "bin" / "Config.exe.bak"),
            ),
        ]

    monkeypatch.setattr(main_window_module, "list_processes", snapshot)
    win._poll_games()
    qapp.processEvents()
    assert item.id in win._active_games
    assert fake.count_calls == 0

    monkeypatch.setattr(
        main_window_module,
        "list_processes",
        lambda: [
            ProcessInfo(pid=203, name="Other.exe", executable_path=str(root / "bin" / "Other.exe"))
        ],
    )
    win._poll_games()
    qapp.processEvents()
    assert item.id not in win._active_games
    assert fake.closed is True
    assert games.stats(item.id).session_count == 1
    assert games.recent_sessions(item.id)[0].exit_code == 0
