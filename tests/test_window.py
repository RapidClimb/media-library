from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QMessageBox

from media_library import __version__
from media_library.app import bootstrap
from media_library.settings import SettingsStore
from media_library.ui.main_window import ALL_VIEW, NAV_ENTRIES, MainWindow
from media_library.ui.settings_dialog import SettingsDialog
from media_library.ui.theme import active_theme, style_for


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
    assert window.findChild(QLabel, "eyebrow").text() == f"v{__version__} · 本地优先的媒体馆藏"
    assert window._sidebar_stage.text() == f"版本 v{__version__}"
    assert len(window._nav_buttons) == len(NAV_ENTRIES) == 8
    assert window._nav_buttons[ALL_VIEW].isChecked()
    assert window._nav_buttons[ALL_VIEW].text() == "00     全部馆藏"
    assert window._nav_buttons["games"].text() == "01     游戏"
    assert window._nav_buttons["bookmarks"].accessibleName() == "网站书签"
    assert window._settings_button.text() == "设置"
    assert window._settings_button.objectName() == "settingsSidebarButton"
    assert not hasattr(window, "_language_combo")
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
    assert window._sidebar_stage.text() == f"Version v{__version__}"
    assert window.findChild(QLabel, "eyebrow").text() == (
        f"v{__version__} · A local-first home for your media"
    )
    assert window._settings_button.text() == "Settings"
    assert window._scan_button.text() == "Scan library"
    assert window._manage_button.text() == "Manage folders"
    assert window._search_input.placeholderText() == "Search titles or file names…"
    assert window._search_input.accessibleName() == "Search library"
    assert window._results_label.text() == "Items: 0"
    assert window._empty_title.text() == "Your library is empty"
    assert "Games:" in window._empty_roots.text()
    assert window._nav_buttons["voice"].text().endswith("Voice && ASMR")
    assert window._nav_buttons["voice"].accessibleName() == "Voice & ASMR"

    saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
    assert saved["language"] == "en"
    assert saved["theme"] == "default"
    assert SettingsStore(tmp_path / "home" / "data" / "config.json").load().language == "en"


def test_settings_dialog_changes_language_and_theme_live(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.windowTitle() == "设置"
        assert dialog._page_title.text() == "外观与语言"
        assert dialog._language_combo.currentData() == "zh_CN"
        assert dialog._theme_buttons["default"].isChecked() is True
        assert dialog._theme_buttons["dark"].isChecked() is False
        assert active_theme() == "default"

        dialog._language_combo.setCurrentIndex(dialog._language_combo.findData("en"))
        qapp.processEvents()
        assert window._translator.language == "en"
        assert dialog.windowTitle() == "Settings"
        assert dialog._page_title.text() == "Appearance & language"
        assert dialog._theme_buttons["dark"].text() == "Dark mode"
        assert window.findChild(QLabel, "pageTitle").text() == "All titles"
        assert dialog._page_title.text() == "Appearance & language"

        dialog._theme_buttons["dark"].click()
        qapp.processEvents()
        assert active_theme() == "dark"
        assert window._settings.theme == "dark"
        assert window._context.settings.theme == "dark"
        assert window.styleSheet() == style_for("app", "dark")
        assert dialog._theme_buttons["dark"].isChecked() is True
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved == {"schema_version": 1, "language": "en", "theme": "dark"}

        dialog._theme_buttons["default"].click()
        qapp.processEvents()
        assert active_theme() == "default"
        assert window._settings.theme == "default"
        assert window.styleSheet() == style_for("app", "default")
        assert dialog._theme_buttons["default"].isChecked() is True

        window._nav_buttons["voice"].click()
        qapp.processEvents()
        assert window.findChild(QLabel, "pageTitle").text() == "Voice & ASMR"
    finally:
        dialog.close()
        qapp.processEvents()
        window.set_theme("default")
        window.set_language("zh_CN")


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
    assert warnings == ["无法把界面语言保存到本机。请检查安装目录是否可写。"]


def test_theme_save_failure_keeps_previous_theme(monkeypatch, qapp, window: MainWindow) -> None:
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
    assert window.set_theme("dark") is False
    assert active_theme() == "default"
    assert window._settings.theme == "default"
    assert warnings == ["无法把外观设置保存到本机。请检查安装目录是否可写。"]


def test_unknown_language_and_theme_are_rejected(window: MainWindow) -> None:
    with pytest.raises(ValueError):
        window.set_language("fr")
    with pytest.raises(ValueError):
        window.set_theme("neon")
