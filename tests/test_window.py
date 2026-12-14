from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QMessageBox

from media_library.app import bootstrap
from media_library.settings import SettingsStore
from media_library.ui.main_window import CATEGORIES, MainWindow


@pytest.fixture
def window(qapp, tmp_path: Path):
    context = bootstrap(tmp_path, console_log=False)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_initial_state_is_chinese_games_shell(window: MainWindow) -> None:
    assert window.windowTitle() == "媒体库"
    assert window.current_category == "games"
    assert window.findChild(QLabel, "pageTitle").text() == "游戏"
    assert window.findChild(QLabel, "heroTitle").text() == "你的游戏，随时开玩"
    assert window.findChild(QLabel, "heroNumber").text() == "01"
    assert window._language_combo.currentData() == "zh_CN"
    assert len(window._nav_buttons) == len(CATEGORIES) == 6
    assert window._nav_buttons["games"].isChecked()
    assert window.findChild(QLabel, "statusHeading").text() == "基础框架状态"


def test_language_switch_retranslates_and_persists(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    assert window.set_language("en") is True
    qapp.processEvents()

    assert window.windowTitle() == "Media Library"
    assert window.findChild(QLabel, "pageTitle").text() == "Games"
    assert window.findChild(QLabel, "heroTitle").text() == "Your games, ready when you are"
    assert window.findChild(QLabel, "sectionLabel").text() == "LIBRARY"
    assert window.findChild(QLabel, "sidebarStage").text() == "Stage 2 of 10"
    assert window.findChild(QLabel, "nextBody").text() == "Library scanning and collection view"
    assert window._nav_buttons["bookmarks"].text().endswith("Bookmarks")
    assert window._nav_buttons["voice"].text().endswith("Voice && ASMR")
    assert window._nav_buttons["voice"].accessibleName() == "Voice & ASMR"
    assert window._language_combo.currentData() == "en"
    assert window._language_combo.accessibleName() == "Language"

    saved = json.loads((tmp_path / "data" / "config.json").read_text(encoding="utf-8"))
    assert saved["language"] == "en"
    assert SettingsStore(tmp_path / "data" / "config.json").load().language == "en"


def test_combo_box_changes_language_and_category_updates_copy(qapp, window: MainWindow) -> None:
    index = window._language_combo.findData("en")
    window._language_combo.setCurrentIndex(index)
    qapp.processEvents()
    window._nav_buttons["voice"].click()
    qapp.processEvents()

    assert window.findChild(QLabel, "pageTitle").text() == "Voice & ASMR"
    assert window.findChild(QLabel, "heroTitle").text() == "Voice works, close at hand"
    assert window.findChild(QLabel, "heroNumber").text() == "05"

    window._nav_buttons["bookmarks"].click()
    qapp.processEvents()
    assert window.findChild(QLabel, "heroTitle").text() == "Websites, kept as bookmarks only"
    assert window.findChild(QLabel, "heroNumber").text() == "06"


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
    assert window.findChild(QLabel, "pageTitle").text() == "游戏"
    assert window._language_combo.currentData() == "zh_CN"
    assert warnings == ["无法把界面语言保存到本机。请检查安装目录是否可写。"]


def test_unknown_language_is_rejected(window: MainWindow) -> None:
    with pytest.raises(ValueError):
        window.set_language("fr")
