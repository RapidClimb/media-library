from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QItemSelectionModel
from PySide6.QtWidgets import QFileDialog, QMessageBox
from shiboken6 import isValid

from media_library.app import bootstrap
from media_library.ui.main_window import (
    ALL_VIEW,
    MainWindow,
    format_local_time,
    format_size,
)
from media_library.ui.roots_dialog import RootsDialog


def _write(path: Path, size: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _wait_for_background_fingerprints(qapp, window: MainWindow, timeout: float = 5.0) -> None:
    """Let post-scan background jobs finish before checking status text."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if (
            not window._task_center.fingerprint_active
            and not window._task_center.jobs.active_keys()
        ):
            break
        time.sleep(0.01)
    qapp.processEvents()
    assert window._task_center.fingerprint_active is False
    assert not window._task_center.jobs.active_keys()


def _wait_for_text_index_idle(qapp, window: MainWindow, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not window.text_index_active():
            break
        time.sleep(0.01)
    qapp.processEvents()
    assert window.text_index_active() is False


@pytest.fixture
def populated(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha Quest" / "Game.exe", 10)
    _write(home / "游戏" / "Beta Racer.exe", 24)
    (home / "游戏" / "Star Quest").mkdir(parents=True)
    _write(home / "番剧" / "My Anime" / "episode01.mkv", 8)
    _write(home / "视频" / "My Video.mp4", 11)
    _write(home / "图片" / "My Image.png", 7)
    _write(home / "音声" / "My Voice" / "track.mp3", 9)
    context = bootstrap(home, console_log=False)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home
    if isValid(win):
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_grid_selection_search_and_category_navigation(qapp, populated) -> None:
    win, _context, home = populated
    assert win._model.rowCount() == 7
    assert [item.title for item in win._model.items()] == [
        "Alpha Quest",
        "Beta Racer",
        "Star Quest",
        "My Anime",
        "My Video",
        "My Image",
        "My Voice",
    ]
    assert win._results_label.text() == "共 7 个条目"
    assert win._stack.currentWidget() is win._list_view
    assert win._current_item.title == "Alpha Quest"
    assert win._detail_stack.currentIndex() == 1
    assert win._detail_title.text() == "Alpha Quest"
    assert win._detail_cover.text() == "游戏"
    assert win._detail_status.text() == "可用"
    assert win._detail_values["category"].text() == "游戏"
    assert win._detail_values["meta"].text() == "文件夹"
    assert win._detail_values["location"].text() == ""
    assert win._detail_field_widgets["location"].isHidden() is True
    assert win._detail_values["root"].toolTip() == str(home / "游戏" / "Alpha Quest")
    assert win._open_folder_button.isHidden() is False
    assert win._detail_values["root"].text() == str(home / "游戏")
    assert re.fullmatch(r"\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}", win._detail_values["indexed"].text())

    win._search_input.setText("quest")
    qapp.processEvents()
    assert [item.title for item in win._model.items()] == ["Alpha Quest", "Star Quest"]
    assert win._results_label.text() == "找到 2 个条目"
    assert win._detail_title.text() == "Alpha Quest"

    win._search_input.setText("beta")
    qapp.processEvents()
    assert [item.title for item in win._model.items()] == ["Beta Racer"]
    assert win._detail_title.text() == "Beta Racer"
    assert win._detail_status.text() == "可用"
    assert win._detail_values["meta"].text() == "EXE 文件 / 24 B"
    assert win._detail_values["root"].toolTip() == str(home / "游戏" / "Beta Racer.exe")
    assert win._detail_values["location"].text() == ""

    win._search_input.setText("no such title")
    qapp.processEvents()
    assert win._model.rowCount() == 0
    assert win._results_label.text() == "找到 0 个条目"
    assert win._stack.currentWidget() is win._empty_state
    assert win._empty_title.text() == "没有找到匹配的条目"
    assert win._detail_stack.currentIndex() == 0
    assert win._current_item is None

    win._search_input.clear()
    qapp.processEvents()
    assert win._model.rowCount() == 7

    win._nav_buttons["games"].click()
    qapp.processEvents()
    assert win.findChild(type(win._page_title), "pageTitle").text() == "游戏"
    assert win._model.rowCount() == 3
    assert win._results_label.text() == "共 3 个条目"
    assert win._detail_title.text() == "Alpha Quest"

    win._nav_buttons["anime"].click()
    qapp.processEvents()
    assert win._model.rowCount() == 1
    assert win._detail_title.text() == "My Anime"
    assert win._detail_cover.text() == "番剧"
    assert win._detail_values["meta"].text() == "文件夹"

    win._nav_buttons["bookmarks"].click()
    qapp.processEvents()
    assert win._page_title.text() == "网站书签"
    assert win._model.rowCount() == 0
    assert win._search_input.isEnabled() is True
    assert win._empty_title.text() == "还没有网站书签"
    assert win._empty_roots.isHidden()
    assert win._results_label.text() == "共 0 个条目"

    win._nav_buttons[ALL_VIEW].click()
    qapp.processEvents()
    assert win._model.rowCount() == 7
    assert win._search_input.isEnabled() is True
    assert win._results_label.text() == "共 7 个条目"


def test_language_switch_preserves_selection_and_updates_details(qapp, populated) -> None:
    win, _context, _home = populated
    win._nav_buttons["games"].click()
    qapp.processEvents()
    win._search_input.setText("beta")
    qapp.processEvents()

    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._page_title.text() == "Games"
    assert win._search_input.text() == "beta"
    assert [item.title for item in win._model.items()] == ["Beta Racer"]
    assert win._results_label.text() == "Matches: 1"
    assert win._detail_title.text() == "Beta Racer"
    assert win._detail_cover.text() == "GAMES"
    assert win._detail_status.text() == "Available"
    assert win._detail_values["category"].text() == "Games"
    assert win._detail_values["meta"].text() == "EXE file / 24 B"
    assert win._delegate.folder_label == "Folder"


def test_pending_selection_sync_is_safe_after_window_deleted(qapp, populated) -> None:
    win, _context, _home = populated
    model = win._model
    index = model.index(1, 0)
    view = win._list_view
    view.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    assert win._selection_sync_pending is True

    # Deleting the window must make the queued selection sync a no-op instead
    # of dispatching into an already-deleted LibraryGridView.
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    qapp.processEvents()
    assert not isValid(win)


def test_selection_only_change_updates_current_item_and_detail(qapp, populated) -> None:
    win, _context, _home = populated
    assert win._current_item.title == "Alpha Quest"
    rows = [item.title for item in win._model.items()]
    target_row = rows.index("My Video")
    index = win._model.index(target_row, 0)
    win._list_view.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    qapp.processEvents()
    expected = win._model.item(target_row)
    assert win._current_item.id == expected.id
    assert win._detail_title.text() == expected.title


def test_detail_actions_and_playback_activity(qapp, populated) -> None:
    win, context, _home = populated
    win._nav_buttons["games"].click()
    qapp.processEvents()
    assert win._play_button.isHidden() is False
    assert win._play_button.text() == "启动游戏"
    assert win._play_button.isEnabled() is True
    assert win._detail_field_widgets["activity"].isHidden() is True
    assert win._detail_field_widgets["executable"].isHidden() is False
    assert win._detail_field_widgets["game_activity"].isHidden() is False
    assert "最近启动：尚未启动" in win._detail_values["game_activity"].text()
    assert "累计时长：00:00" in win._detail_values["game_activity"].text()

    win._nav_buttons["voice"].click()
    qapp.processEvents()
    voice_item = win._current_item
    assert voice_item.title == "My Voice"
    assert win._play_button.isHidden() is False
    assert win._play_button.text() == "播放"
    assert win._play_button.isEnabled() is True
    assert win._detail_field_widgets["executable"].isHidden() is True
    assert win._detail_field_widgets["game_activity"].isHidden() is True
    assert win._detail_field_widgets["activity"].isHidden() is False
    assert "最近播放：尚未播放" in win._detail_values["activity"].text()
    assert "累计时长：00:00" in win._detail_values["activity"].text()

    context.history.record_session(
        voice_item.id,
        "2026-12-14T10:00:00+00:00",
        "2026-12-14T10:00:20+00:00",
        20.0,
    )
    context.history.record_session(
        voice_item.id,
        "2026-12-14T11:00:00+00:00",
        "2026-12-14T11:00:45+00:00",
        45.0,
    )
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    activity = win._detail_values["activity"].text()
    assert "累计时长：01:05" in activity
    assert "最近播放：" in activity
    assert "尚未播放" not in activity

    win._nav_buttons["images"].click()
    qapp.processEvents()
    assert win._stack.currentWidget() is win._image_page
    assert win._current_item is None
    assert win._image_page.card_count == 1


def test_open_media_dispatches_to_player_or_viewer(qapp, populated, monkeypatch) -> None:
    import media_library.ui.features.images.image_page as image_page_module
    import media_library.ui.main_window_actions as main_window_module

    win, _context, home = populated
    calls: list[tuple] = []

    class FakePlayerDialog:
        def __init__(self, context, item, files, parent) -> None:
            calls.append(("player", item.title, [media.path for media in files], parent is win))

        def exec(self) -> int:
            calls.append(("player.exec",))
            return 0

    class FakeImageViewerDialog:
        def __init__(self, context, item, files, parent=None, *, title=None) -> None:
            calls.append(
                (
                    "viewer",
                    title or (item.effective_title if item is not None else ""),
                    [media.path for media in files],
                    parent is win._image_page,
                )
            )

        def exec(self) -> int:
            calls.append(("viewer.exec",))
            return 0

    monkeypatch.setattr(main_window_module, "PlayerDialog", FakePlayerDialog)
    monkeypatch.setattr(image_page_module, "ImageViewerDialog", FakeImageViewerDialog)

    win._nav_buttons["voice"].click()
    qapp.processEvents()
    win._open_current_media()
    assert calls[0][0] == "player"
    assert calls[0][1] == "My Voice"
    assert calls[0][2] == [home / "音声" / "My Voice" / "track.mp3"]
    assert calls[0][3] is True
    assert ("player.exec",) in calls

    win._nav_buttons["images"].click()
    qapp.processEvents()
    image_key = next(iter(win._image_page._grid_row_keys))
    win._image_page._activate_card(image_key)
    assert calls[-1] == ("viewer.exec",)
    viewer_call = next(call for call in calls if call[0] == "viewer")
    assert viewer_call[1] == "My Image"
    assert viewer_call[2] == [home / "图片" / "My Image.png"]


def test_opening_empty_image_folder_shows_message(qapp, populated, monkeypatch) -> None:
    win, context, home = populated
    (home / "图片" / "Empty Art").mkdir()
    context.library.scan(categories=["images"])
    item = next(item for item in context.library.list_items("images") if item.name == "Empty Art")
    info: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *args, **kwargs: info.append(args),
    )
    win._open_media_for_item(item)
    assert len(info) == 1
    assert info[0][1] == "无法打开播放"


def test_scan_formats_size_and_local_time_helpers() -> None:
    assert format_size(None) == ""
    assert format_size(0) == "0 B"
    assert format_size(1024) == "1.0 KB"
    assert format_size(1536) == "1.5 KB"
    assert format_size(1024 * 1024 * 3) == "3.0 MB"
    assert format_local_time("not-a-timestamp") == "not-a-timestamp"
    assert re.fullmatch(
        r"\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}", format_local_time("2026-12-14T15:00:00+00:00")
    )


@pytest.fixture
def offline_window(qapp, tmp_path: Path, resolver_class, wait_for_scan):
    drive = tmp_path / "drive"
    home = drive / "home"
    _write(home / "游戏" / "Offline Game" / "Game.exe", 12)
    _write(home / "音声" / "Offline Voice.mp3", 16)
    resolver = resolver_class({"VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, resolver, drive, home, wait_for_scan, qapp
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_offline_scan_preserves_items_and_marks_them_in_ui(offline_window) -> None:
    win, context, resolver, drive, home, wait_for_scan, qapp = offline_window
    assert win._model.rowCount() == 2
    assert win._current_item.title == "Offline Game"
    assert win._detail_status.text() == "可用"
    online_ids = [item.id for item in win._model.items()]
    assert all(item.availability == "available" for item in win._model.items())

    resolver.remove("VOL1")
    win._scan_button.click()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    _wait_for_background_fingerprints(qapp, win)
    _wait_for_text_index_idle(qapp, win)
    assert win._scan_status_label.text() == ""
    # Steady-state recaps stay out of the single-line status; per-item
    # availability is still visible in the detail dossier below.
    offline_items = win._model.items()
    assert [item.id for item in offline_items] == online_ids
    assert {item.availability for item in offline_items} == {"offline"}
    assert win._results_label.text() == "共 2 个条目"
    assert win._detail_title.text() == "Offline Game"
    assert win._detail_status.text() == "离线"
    assert win._detail_status.property("state") == "offline"
    assert win._detail_values["location"].text() == ""
    assert win._detail_values["root"].toolTip() == str(home / "游戏" / "Offline Game")
    assert win._current_item.availability == "offline"
    assert context.library.counts_by_category()["all"] == 2

    resolver.register("VOL1", drive)
    win._scan_button.click()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    assert win._detail_title.text() == "Offline Game"
    assert win._detail_status.text() == "可用"
    assert win._detail_status.property("state") == "available"
    assert all(item.availability == "available" for item in win._model.items())
    _wait_for_background_fingerprints(qapp, win)
    _wait_for_text_index_idle(qapp, win)
    assert "离线" not in win._scan_status_label.text()
    assert win._scan_status_label.text() == ""

    shutil.rmtree(home / "游戏" / "Offline Game")
    win._scan_button.click()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    assert win._model.rowCount() == 2
    missing = next(item for item in win._model.items() if item.title == "Offline Game")
    assert missing.availability == "missing"
    assert win._detail_title.text() == "Offline Game"
    assert win._detail_status.text() == "文件缺失"
    assert win._detail_status.property("state") == "missing"

    (home / "游戏" / "Offline Game").mkdir()
    win._scan_button.click()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    assert win._detail_title.text() == "Offline Game"
    assert win._detail_status.text() == "可用"


def test_roots_dialog_add_duplicate_and_remove(qapp, monkeypatch, tmp_path, resolver_class) -> None:
    drive = tmp_path / "drive"
    home = drive / "home"
    extra = drive / "extra_games"
    extra.mkdir(parents=True)
    resolver = resolver_class({"VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    dialog = RootsDialog(context.library, context.translator, initial_category="games")
    try:
        assert dialog._roots_list.count() == 1
        initial_text = dialog._roots_list.item(0).text()
        assert "在线" in initial_text
        assert "默认" in initial_text
        assert str(home / "游戏") in initial_text
        assert dialog.roots_changed is False
        assert dialog._remove_button.isEnabled() is True

        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args, **kwargs: str(extra))
        dialog._on_add_folder()
        qapp.processEvents()
        assert dialog.roots_changed is True
        assert dialog._roots_list.count() == 2
        roots = context.library.list_roots("games")
        assert len(roots) == 2
        added = roots[-1]
        assert added.is_default is False
        assert added.resolved_root == extra.resolve()
        assert dialog.selected_root_id() == added.id
        assert str(extra.resolve()) in dialog._roots_list.currentItem().text()

        warnings: list[tuple] = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
        dialog._on_add_folder()
        qapp.processEvents()
        assert dialog._roots_list.count() == 2
        assert len(warnings) == 1
        assert warnings[0][1] == "无法添加目录"

        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
        )
        dialog._on_remove_folder()
        qapp.processEvents()
        assert dialog._roots_list.count() == 1
        assert len(context.library.list_roots("games")) == 1
        assert extra.is_dir()

        # Adding the same folder again restores the same root entry.
        dialog._on_add_folder()
        qapp.processEvents()
        assert dialog._roots_list.count() == 2
        assert dialog.selected_root_id() == added.id
        restored_roots = context.library.list_roots("games")
        assert [root.id for root in restored_roots] == [roots[0].id, added.id]

        index = dialog._category_combo.findData("voice")
        dialog._category_combo.setCurrentIndex(index)
        qapp.processEvents()
        assert dialog.current_category == "voice"
        assert dialog._roots_list.count() == 1
        assert str(home / "音声") in dialog._roots_list.item(0).text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
