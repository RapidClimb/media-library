"""Phase 7 Japanese interface integration: live switch, font fallback and settings."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QLabel

from media_library.app import bootstrap
from media_library.i18n import Translator
from media_library.ui.main_window import MainWindow
from media_library.ui.paint_kit import set_ui_language, ui_families, ui_font
from media_library.ui.settings_dialog import SettingsDialog


def test_japanese_ui_switches_live_with_gothic_font_fallback(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    try:
        window.show()
        dialog.show()
        qapp.processEvents()
        assert wait_for_scan(window) is True

        ja = Translator("ja")
        assert dialog._language_combo.findData("ja") >= 0
        assert dialog._language_combo.itemText(dialog._language_combo.findData("ja")) == "日本語"
        # Japanese is listed right after English, without changing existing order.
        assert [
            dialog._language_combo.itemData(index)
            for index in range(dialog._language_combo.count())
        ] == ["zh_CN", "en", "ja"]

        dialog._language_combo.setCurrentIndex(dialog._language_combo.findData("ja"))
        qapp.processEvents()

        assert window._translator.language == "ja"
        assert window.windowTitle() == ja.tr("app.name")
        assert window.findChild(QLabel, "pageTitle").text() == ja.tr("nav.all")
        assert window._nav_buttons["games"].text().endswith(ja.tr("nav.games"))
        assert window._settings_button.text() == ja.tr("settings.open_button")
        assert dialog.windowTitle() == ja.tr("settings.title")
        assert dialog._page_title.text() == ja.tr("settings.nav.interface")
        assert dialog._update_button.text() == ja.tr("settings.about.update_button")

        # The runtime font stack must move to a Japanese UI face immediately for
        # app font, cached paint_kit fonts and already-polished labels.
        assert "Yu Gothic UI" in qapp.font().families()
        assert ui_families()[:3] == ["Saira", "Segoe UI", "Yu Gothic UI"]
        assert "Yu Gothic UI" in ui_font(13, 600).families()
        assert "Yu Gothic UI" in window.findChild(QLabel, "pageTitle").font().families()

        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["language"] == "ja"

        # Switching back restores the original CJK stack and English copy.
        dialog._language_combo.setCurrentIndex(dialog._language_combo.findData("en"))
        qapp.processEvents()
        assert window._translator.language == "en"
        assert window.findChild(QLabel, "pageTitle").text() == "All titles"
        assert ui_families()[:3] == ["Saira", "Segoe UI", "Microsoft YaHei UI"]
        assert "Yu Gothic UI" not in qapp.font().families()
    finally:
        dialog.close()
        window.close()
        dialog.deleteLater()
        window.deleteLater()
        qapp.processEvents()
        set_ui_language("zh_CN")


def test_switch_language_setting_accepts_japanese(tmp_path: Path, qapp) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    assert context.translator.available_languages == ("zh_CN", "en", "ja")
    assert context.translator.native_name("ja") == "日本語"
