from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QMessageBox

from media_library.app import bootstrap
from media_library.settings import SettingsStore
from media_library.ui.main_window import ALL_VIEW, NAV_ENTRIES, MainWindow


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_initial_library_state_is_chinese_empty_view(window: MainWindow) -> None:
    assert window.windowTitle() == "媒体库"
    assert window.current_category == ALL_VIEW
    assert window.findChild(QLabel, "pageTitle").text() == "全部馆藏"
    assert window.findChild(QLabel, "eyebrow").text() == "阶段 6 · 元数据与 DLsite 边界"
    assert window._sidebar_stage.text() == "阶段 6 / 10"
    assert len(window._nav_buttons) == len(NAV_ENTRIES) == 7
    assert window._nav_buttons[ALL_VIEW].isChecked()
    assert window._nav_buttons[ALL_VIEW].text() == "00     全部馆藏"
    assert window._nav_buttons["games"].text() == "01     游戏"
    assert window._nav_buttons["bookmarks"].accessibleName() == "网站书签"
    assert window._language_combo.currentData() == "zh_CN"
    assert window._search_input.isEnabled()
    assert window._search_input.placeholderText() == "搜索馆藏标题或文件名…"
    assert window._scan_button.text() == "扫描媒体库"
    assert window._manage_button.text() == "管理目录"
    assert window._results_label.text() == "共 0 个条目"
    assert window._stack.currentWidget() is window._empty_state
    assert window._empty_title.text() == "媒体库还是空的"
    roots_text = window._empty_roots.text()
    for label in ("游戏:", "番剧:", "视频:", "图片:", "音声:"):
        assert label in roots_text
    assert window._detail_stack.currentIndex() == 0
    assert window._detail_empty_title.text() == "选择一个条目查看详情"


def test_language_switch_retranslates_and_persists(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    assert window.set_language("en") is True
    qapp.processEvents()

    assert window.windowTitle() == "Media Library"
    assert window.findChild(QLabel, "pageTitle").text() == "All titles"
    assert window.findChild(QLabel, "sectionLabel").text() == "LIBRARY"
    assert window._sidebar_stage.text() == "Stage 6 of 10"
    assert window._scan_button.text() == "Scan library"
    assert window._manage_button.text() == "Manage folders"
    assert window._search_input.placeholderText() == "Search titles or file names…"
    assert window._search_input.accessibleName() == "Search library"
    assert window._results_label.text() == "Items: 0"
    assert window._empty_title.text() == "Your library is empty"
    assert "Games:" in window._empty_roots.text()
    assert window._language_combo.currentData() == "en"
    assert window._nav_buttons["voice"].text().endswith("Voice && ASMR")
    assert window._nav_buttons["voice"].accessibleName() == "Voice & ASMR"

    saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
    assert saved["language"] == "en"
    assert SettingsStore(tmp_path / "home" / "data" / "config.json").load().language == "en"


def test_combo_box_changes_language_and_category_updates_copy(qapp, window: MainWindow) -> None:
    window._language_combo.setCurrentIndex(window._language_combo.findData("en"))
    qapp.processEvents()
    window._nav_buttons["voice"].click()
    qapp.processEvents()

    assert window.findChild(QLabel, "pageTitle").text() == "Voice & ASMR"
    assert window._empty_title.text() == "This category is empty"
    assert window._results_label.text() == "Items: 0"

    window._nav_buttons["bookmarks"].click()
    qapp.processEvents()
    assert window.findChild(QLabel, "pageTitle").text() == "Bookmarks"
    assert window._empty_title.text() == "Website bookmarks arrive in a later stage"
    assert window._search_input.isEnabled() is False
    assert window._empty_roots.isHidden()
    assert window._results_label.text() == ""

    window._nav_buttons[ALL_VIEW].click()
    qapp.processEvents()
    assert window._empty_title.text() == "Your library is empty"
    assert window._search_input.isEnabled() is True


def test_language_save_failure_keeps_previous_language(
    monkeypatch, qapp, window: MainWindow
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(
        window._settings_store,
        "save",
        lambda _settings: (_ for _ in ()).throw(OSError("read only")),
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args, **kwargs: warnings.append(args[2]),
    )

    assert window.set_language("en") is False
    qapp.processEvents()

    assert window._translator.language == "zh_CN"
    assert window.findChild(QLabel, "pageTitle").text() == "全部馆藏"
    assert window._language_combo.currentData() == "zh_CN"
    assert warnings == ["无法把界面语言保存到本机。请检查安装目录是否可写。"]


def test_unknown_language_is_rejected(window: MainWindow) -> None:
    with pytest.raises(ValueError):
        window.set_language("fr")
