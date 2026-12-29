from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QLineEdit, QMessageBox, QScrollArea

from media_library import __version__
from media_library.app import bootstrap
from media_library.credentials import MemoryCredentialStore
from media_library.settings import PROXY_CREDENTIAL_NAME, TMDB_CREDENTIAL_NAME, SettingsStore
from media_library.ui.dialog_scaffold import WrappedLabel
from media_library.ui.features.common.error_presenter import ErrorAction, ErrorPresenter
from media_library.ui.main_window import ALL_VIEW, MIXED_VIEW, NAV_ENTRIES, MainWindow
from media_library.ui.paint_kit import TYPE_SCALE
from media_library.ui.settings_dialog import SettingsDialog
from media_library.ui.theme import active_theme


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
    assert window.findChild(QLabel, "eyebrow").text() == f"// 媒体馆藏 | v{__version__}"
    assert window._sidebar_stage.text() == f"版本 v{__version__}"
    assert len(window._nav_buttons) == len(NAV_ENTRIES) == 9
    assert window._nav_buttons[ALL_VIEW].isChecked()
    assert window._nav_buttons[ALL_VIEW].text() == "01     全部馆藏"
    assert window._nav_buttons["games"].text() == "02     游戏"
    assert window._nav_buttons[ALL_VIEW].toolTip() == "全部馆藏（Ctrl+1）"
    assert window._sidebar_group_labels["browse"].text() == "浏览"
    assert window._sidebar_group_labels["organize"].text() == "整理"
    assert window._nav_buttons[MIXED_VIEW].text() == "08     合集"
    assert window._nav_buttons[MIXED_VIEW].accessibleName() == "合集"
    assert window._nav_buttons["bookmarks"].accessibleName() == "网站书签"
    assert window._settings_button.text() == "设置"
    assert window._settings_button.objectName() == "settingsSidebarButton"
    assert window._delegate.thumbnails is window._context.thumbnails
    assert not hasattr(window, "_language_combo")
    assert window._search_input.isEnabled()
    assert window._search_input.placeholderText() == ("筛选当前视图：标题、正文、合集或筛选方案…")
    assert window._fulltext_search_button.text() == "全文搜索…"
    assert window._scan_button.text() == "扫描媒体库"
    # The toolbar is search + continue watching + tools menu + scan; the other
    # tools live as actions in the tools menu.
    assert window._tools_button.text() == "工具 ▾"
    assert window._tools_button.accessibleName() == "工具"
    assert window._manage_action.text() == "管理目录…"
    assert window._maintenance_action.text() == "文件与目录体检…"
    assert window._maintenance_action.isEnabled()
    assert window._import_preview_action.text() == "导入预览…"
    assert window._import_preview_action.isEnabled()
    assert not hasattr(window, "_collections_action")
    assert window._reader_action.text() == "阅读器…"
    assert [action.text() for action in window._tools_menu.actions()] == [
        "入库",
        "管理目录…",
        "导入预览…",
        "资料与维护",
        "文件与目录体检…",
        "标签管理…",
        "元数据完整度…",
        "查找与阅读",
        "阅读器…",
        "全文搜索…",
        "重复文件…",
        "相似图片…",
        "重复页检查…",
    ]
    assert list(window._tools_section_actions) == ["ingest", "maintain", "find"]
    for removed in (
        "_manage_button",
        "_maintenance_button",
        "_import_preview_button",
        "_collections_button",
        "_reader_button",
    ):
        assert not hasattr(window, removed)
    assert hasattr(window, "_move_history_button")
    assert window._results_label.isHidden() is True
    assert window._library_controls.isHidden() is True
    assert window._selection_bar.isHidden() is True
    assert window._filter_chips_bar.isHidden() is True
    assert window._detail_toggle_button.isHidden() is True
    assert window._telemetry_bar.isHidden() is True
    assert window._continue_button.isHidden() is True
    assert window._stack.currentWidget() is window._empty_state
    assert window._empty_action_button.text() == "扫描媒体库"
    assert window._empty_action_button.isVisible() is True
    assert window._empty_secondary_button.text() == "添加已有文件夹…"
    assert window._empty_secondary_button.isVisible() is True
    assert window._empty_title.text() == "媒体库还是空的"
    roots_text = window._empty_roots.text()
    for label in ("游戏:", "番剧:", "视频:", "图片:", "音声:"):
        assert label in roots_text
    assert window._detail_stack.currentIndex() == 0
    assert window._detail_empty_title.text() == "选择一个条目查看详情"


def test_secondary_workspaces_are_built_only_when_opened(window: MainWindow, qapp) -> None:
    assert window._image_page_instance is None
    assert window._mixed_page_instance is None
    window._nav_buttons["images"].click()
    qapp.processEvents()
    image_page = window._image_page
    assert window._image_page_instance is image_page
    assert window._mixed_page_instance is None
    assert image_page.empty_title.font().pixelSize() == 30
    assert image_page.empty_title.font().weight() == 800
    assert image_page.breadcrumb_label.font().pixelSize() == 13
    assert image_page.breadcrumb_label.font().weight() == 400
    window._nav_buttons[MIXED_VIEW].click()
    qapp.processEvents()
    assert window._mixed_page_instance is not None
    mixed_page = window._mixed_page
    assert window._stack.currentWidget() is window._collections_workspace
    assert window._collections_workspace.current_tab == "virtual"
    assert window._image_page is image_page
    assert mixed_page.summary_label.font().pixelSize() == 13
    assert mixed_page.summary_label.font().weight() == 400
    assert mixed_page.empty_title.font().pixelSize() == 30
    assert mixed_page.empty_title.font().weight() == 800
    # Every label on a lazily built page must carry a polished pixel size from
    # the shared type scale; an unpolished label keeps Qt's default -1 and
    # silently falls back to the system font.
    allowed_sizes = set(TYPE_SCALE.values())
    unpolished = [
        (label.objectName(), label.font().pixelSize())
        for label in window.findChildren(QLabel)
        if label.font().pixelSize() not in allowed_sizes
    ]
    assert unpolished == []


def test_language_switch_retranslates_and_persists(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    assert window.set_language("en") is True
    qapp.processEvents()

    assert window.windowTitle() == "Media Library"
    assert window.findChild(QLabel, "pageTitle").text() == "All titles"
    assert window.findChild(QLabel, "sectionLabel").text() == "Browse"
    assert window._sidebar_group_labels["organize"].text() == "Organize"
    assert window._sidebar_stage.text() == f"Version v{__version__}"
    assert window.findChild(QLabel, "eyebrow").text() == (f"// MEDIA LIBRARY | v{__version__}")
    assert window._settings_button.text() == "Settings"
    assert window._scan_button.text() == "Scan library"
    assert window._tools_button.text() == "Tools ▾"
    assert window._tools_button.accessibleName() == "Tools"
    assert window._manage_action.text() == "Manage folders…"
    assert window._maintenance_action.text() == "File & folder check…"
    assert window._import_preview_action.text() == "Import preview…"
    assert window._import_preview_action.toolTip().startswith(
        "Preview how a source folder would be imported"
    )
    assert "Ctrl+," in window._settings_button.toolTip()
    assert not hasattr(window, "_collections_action")
    assert window._reader_action.text() == "Reader…"
    assert window._fulltext_search_action.text() == "Full-text search…"
    assert window._duplicates_action.text() == "Duplicate files…"
    assert window._similar_images_action.text() == "Similar images…"
    assert window._duplicate_pages_action.text() == "Duplicate pages…"
    assert not hasattr(window, "_disk_usage_action")
    assert not hasattr(window, "_move_history_action")
    assert window._search_input.placeholderText() == (
        "Filter this view: title, body text, collections or saved filters…"
    )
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
        assert dialog._page_title.text() == "界面"
        assert dialog._language_combo.currentData() == "zh_CN"
        assert dialog._theme_buttons["default"].isChecked() is True
        assert dialog._theme_buttons["dark"].isChecked() is False
        assert active_theme() == "default"

        dialog._language_combo.setCurrentIndex(dialog._language_combo.findData("en"))
        qapp.processEvents()
        assert window._translator.language == "en"
        assert dialog.windowTitle() == "Settings"
        assert dialog._page_title.text() == "Interface"
        assert dialog._theme_buttons["dark"].text() == "Dark mode"
        assert window.findChild(QLabel, "pageTitle").text() == "All titles"
        assert dialog._page_title.text() == "Interface"

        dialog._theme_buttons["dark"].click()
        qapp.processEvents()
        assert active_theme() == "dark"
        assert window._settings.theme == "dark"
        assert window._context.settings.theme == "dark"
        assert window.styleSheet() == ""
        assert qapp.palette().window().color().name().upper() == "#1B1A17"
        assert dialog._theme_buttons["dark"].isChecked() is True
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved == {
            "schema_version": 13,
            "language": "en",
            "theme": "dark",
            "proxy_mode": "system",
            "proxy_url": "",
            "metadata_cache_ttl_days": 30,
            "watch_folders": False,
            "auto_build_fingerprints": True,
            "local_metadata_enabled": True,
            "fulltext_search_enabled": True,
            "subtitle_font_size": 44,
            "subtitle_outline": 2.0,
            "reader_font_size": 17,
            "reader_line_height": 185,
            "reader_measure": 640,
            "replaygain_mode": "off",
            "remember_window_state": True,
            "library_view_mode": "cards",
            "reader_comic_immersive": True,
            "reader_comic_direction": "ltr",
            "reader_comic_layout": "single",
            "reader_comic_fit": "height",
            "reader_comic_webtoon": False,
            "online_metadata_sources": ["steam", "bangumi", "vndb", "tmdb", "dlsite"],
            "view_state": {
                "category": "all",
                "tags": [],
                "excluded_tags": [],
                "tag_match": "any",
                "favorites_only": False,
                "rating_min": 0,
                "year_from": None,
                "year_to": None,
                "creator": "",
                "artists": "",
                "voice_actors": "",
                "availability": "all",
                "sort": "default",
                "completion": "all",
            },
        }

        dialog._theme_buttons["default"].click()
        qapp.processEvents()
        assert active_theme() == "default"
        assert window._settings.theme == "default"
        assert window.styleSheet() == ""
        assert qapp.palette().window().color().name().upper() == "#F3F1EA"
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

    def fake_present(_self, error, **kwargs):
        del kwargs
        warnings.append(error.message_key)
        return ErrorAction.NONE

    monkeypatch.setattr(
        window._settings_store,
        "save",
        lambda _settings: (_ for _ in ()).throw(OSError("read only")),
    )
    monkeypatch.setattr(ErrorPresenter, "present", fake_present)

    assert window.set_language("en") is False
    qapp.processEvents()

    assert window._translator.language == "zh_CN"
    assert window.findChild(QLabel, "pageTitle").text() == "全部馆藏"
    assert warnings == ["error.save_settings"]


def test_theme_save_failure_keeps_previous_theme(monkeypatch, qapp, window: MainWindow) -> None:
    warnings: list[str] = []

    def fake_present(_self, error, **kwargs):
        del kwargs
        warnings.append(error.message_key)
        return ErrorAction.NONE

    monkeypatch.setattr(
        window._settings_store,
        "save",
        lambda _settings: (_ for _ in ()).throw(OSError("read only")),
    )
    monkeypatch.setattr(ErrorPresenter, "present", fake_present)
    assert window.set_theme("dark") is False
    assert active_theme() == "default"
    assert window._settings.theme == "default"
    assert warnings == ["error.save_theme"]


def test_network_apply_failure_rolls_back_saved_settings(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    class FailingSync:
        def set_network(self, mode: str, url: str) -> None:
            raise RuntimeError(f"cannot apply {mode} {url}")

    context = window._context
    old_settings = window._settings_ctl.settings
    original_sync = context.dlsite_sync
    context.dlsite_sync = FailingSync()  # type: ignore[assignment]
    try:
        assert window._settings_ctl.set_network_settings("custom", "127.0.0.1:7890") is False
        assert window._settings_ctl.last_error_key == "error.apply_network"
        assert window._settings_ctl.settings == old_settings
        assert context.settings == old_settings
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["proxy_mode"] == old_settings.proxy_mode
        assert saved["proxy_url"] == old_settings.proxy_url
    finally:
        context.dlsite_sync = original_sync


def test_unknown_language_and_theme_are_rejected(window: MainWindow) -> None:
    with pytest.raises(ValueError):
        window.set_language("fr")
    with pytest.raises(ValueError):
        window.set_theme("neon")


def test_set_network_settings_persists_and_updates_live_sync(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    calls: list[tuple[str, str]] = []

    class FakeSync:
        def set_network(self, mode: str, url: str) -> None:
            calls.append((mode, url))

    fake_sync = FakeSync()
    original_sync = window._dlsite_sync
    original_context_sync = window._context.dlsite_sync
    window._dlsite_sync = fake_sync  # type: ignore[assignment]
    window._context.dlsite_sync = fake_sync  # type: ignore[assignment]
    try:
        assert window.set_network_settings("custom", "127.0.0.1:7890") is True
        assert calls == [("custom", "http://127.0.0.1:7890")]
        assert window._settings.proxy_mode == "custom"
        assert window._settings.proxy_url == "http://127.0.0.1:7890"
        assert window._context.settings.proxy_mode == "custom"
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["proxy_mode"] == "custom"
        assert saved["proxy_url"] == "http://127.0.0.1:7890"

        assert window.set_network_settings("none", "") is True
        assert calls[-1] == ("none", "")
        with pytest.raises(ValueError):
            window.set_network_settings("custom", "")
        with pytest.raises(ValueError):
            window.set_network_settings("neon", "")
    finally:
        window._dlsite_sync = original_sync
        window._context.dlsite_sync = original_context_sync


def test_settings_dialog_network_section_saves_and_tests_connection(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._proxy_mode_combo.currentData() == "system"
        assert dialog._proxy_url_edit.isEnabled() is False
        assert "在线元数据已关闭" in dialog._cache_label.text()

        dialog._proxy_mode_combo.setCurrentIndex(dialog._proxy_mode_combo.findData("custom"))
        qapp.processEvents()
        assert dialog._proxy_url_edit.isEnabled() is True
        dialog._proxy_url_edit.setText("127.0.0.1:7890")
        dialog._on_save_network_clicked()
        qapp.processEvents()
        assert window._settings.proxy_mode == "custom"
        assert window._settings.proxy_url == "http://127.0.0.1:7890"
        assert "网络设置已保存" in dialog._network_status_label.text()

        dialog._proxy_url_edit.setText("ftp://bad")
        dialog._on_save_network_clicked()
        assert "请输入有效" in dialog._network_status_label.text()
        assert window._settings.proxy_url == "http://127.0.0.1:7890"

        dialog._proxy_url_edit.setText("127.0.0.1:7890")
        dialog._run_connection_test = lambda mode, url: (True, "HTTP 200")  # type: ignore[method-assign]
        dialog._on_test_connection_clicked()
        assert "连接成功：HTTP 200" in dialog._network_status_label.text()

        dialog._run_connection_test = lambda mode, url: (False, "HTTP 503")  # type: ignore[method-assign]
        dialog._on_test_connection_clicked()
        assert "连接失败：HTTP 503" in dialog._network_status_label.text()
    finally:
        dialog.close()
        qapp.processEvents()
        window.set_network_settings("system", "")


def test_settings_dialog_proxy_credentials_are_not_echoed_or_persisted(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    memory = MemoryCredentialStore()
    store = SettingsStore(tmp_path / "home" / "data" / "config.json", credential_store=memory)
    window._context.settings_store = store
    window._settings_ctl.store = store
    try:
        assert (
            window.set_network_settings(
                "custom",
                "http://proxy.local:8080",
                proxy_username="alice",
                proxy_password="hunter2",
            )
            is True
        )
        saved_path = tmp_path / "home" / "data" / "config.json"
        saved_text = saved_path.read_text(encoding="utf-8")
        assert "hunter2" not in saved_text
        assert "alice" not in saved_text
        assert memory.get(PROXY_CREDENTIAL_NAME) is not None

        dialog = SettingsDialog(window._context, window)
        try:
            assert dialog._proxy_url_edit.text() == "http://proxy.local:8080"
            assert dialog._proxy_username_edit.text() == "alice"
            assert dialog._proxy_password_edit.text() == ""
            assert dialog._proxy_password_edit.echoMode() == QLineEdit.EchoMode.Password

            dialog._proxy_password_edit.setText("new-secret")
            dialog._on_save_network_clicked()
            qapp.processEvents()
            saved_text = saved_path.read_text(encoding="utf-8")
            assert "new-secret" not in saved_text
            assert "hunter2" not in saved_text
            stored = memory.get(PROXY_CREDENTIAL_NAME) or ""
            assert "new-secret" in stored
            assert window._settings.runtime_proxy_url() == (
                "http://alice:new-secret@proxy.local:8080"
            )
            assert dialog._proxy_password_edit.text() == ""
        finally:
            dialog.close()
            qapp.processEvents()
    finally:
        window.set_network_settings("system", "")
        assert memory.get(PROXY_CREDENTIAL_NAME) is None


def test_settings_dialog_storage_backup_export_and_restore(
    qapp, window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._backup_button.text() == "立即备份数据库"
        assert dialog._export_button.text() == "导出元数据 JSON"
        assert dialog._restore_button.text() == "从备份恢复…"

        dialog._on_backup_clicked()
        assert "数据库备份已创建" in dialog._storage_status_label.text()
        backups = list((tmp_path / "home" / "data" / "backups").glob("library-*.db"))
        assert len(backups) == 1

        dialog._on_export_clicked()
        assert "元数据 JSON 已导出" in dialog._storage_status_label.text()
        exports = list((tmp_path / "home" / "data" / "exports").glob("metadata-*.json"))
        assert len(exports) == 1

        info: list[str] = []
        monkeypatch.setattr(
            QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
        )
        monkeypatch.setattr(
            QMessageBox, "information", lambda *args, **kwargs: info.append(args[2])
        )
        assert dialog._restore_from_path(backups[0]) is True
        assert "数据库已恢复" in dialog._storage_status_label.text()
        assert info and "安全备份" in info[-1]
        assert list((tmp_path / "home" / "data" / "backups").glob("library-pre-restore-*.db"))
    finally:
        dialog.close()
        qapp.processEvents()


def test_settings_about_version_summary_and_guide_dialog(
    qapp, window: MainWindow, monkeypatch
) -> None:
    import media_library.ui.settings_dialog_storage as settings_module
    from media_library.ui.guide_dialog import GUIDE_SECTIONS, GuideDialog

    dialog = SettingsDialog(window._context, window)
    guide = None
    try:
        dialog.show()
        qapp.processEvents()
        assert f"版本 v{__version__}" in dialog._about_version_label.text()
        assert "GPL-3.0-only" in dialog._about_version_label.text()
        assert "数据库 schema v26" in dialog._about_summary_label.text()
        assert "设置 schema v13" in dialog._about_summary_label.text()
        assert dialog._guide_button.text() == "打开软件功能与使用指南"
        assert dialog.findChild(QScrollArea, "settingsScroll") is not None

        # The About helper copy is capped to the 640 px measure and measured at
        # that width, so every line gets its full height (no vertical clipping).
        dialog._show_section("about")
        qapp.processEvents()
        for hint in (
            dialog._about_summary_label,
            dialog._about_guide_hint,
            dialog._about_update_hint,
        ):
            assert isinstance(hint, WrappedLabel)
            assert hint.maximumWidth() == 640
            assert hint.heightForWidth(900) == hint.heightForWidth(640)
            assert hint.height() >= hint.heightForWidth(hint.width())

        guide = GuideDialog(window._context, window)
        guide.show()
        qapp.processEvents()
        assert guide._title_label.text() == "软件功能与使用指南"
        assert len(guide._section_titles) == len(GUIDE_SECTIONS) == 9
        assert guide._section_titles["quick_start"].text() == "快速开始"
        assert "获取新媒体" in guide._section_bodies["metadata"].text()
        assert "元数据获取失败" in guide._section_bodies["faq"].text()
        guide.close()
        guide = None

        calls: list[str] = []

        class FakeGuide:
            def __init__(self, context, parent=None) -> None:
                del context, parent
                calls.append("created")

            def exec(self) -> int:
                calls.append("exec")
                return 0

        monkeypatch.setattr(settings_module, "GuideDialog", FakeGuide)
        dialog._open_guide()
        assert calls == ["created", "exec"]
    finally:
        if guide is not None:
            guide.close()
        dialog.close()
        qapp.processEvents()


def test_settings_watch_folders_checkbox_updates_watcher(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._watch_checkbox.isChecked() is False
        assert window._watcher.enabled is False

        dialog._watch_checkbox.setChecked(True)
        qapp.processEvents()
        assert window._settings.watch_folders is True
        assert window._context.settings.watch_folders is True
        assert window._watcher.enabled is True
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["watch_folders"] is True

        dialog._watch_checkbox.setChecked(False)
        qapp.processEvents()
        assert window._settings.watch_folders is False
        assert window._watcher.enabled is False
    finally:
        dialog.close()
        qapp.processEvents()
        window.set_watch_folders(False)


def test_settings_online_sources_switch_and_tmdb_key(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert all(cb.isChecked() for cb in dialog._source_checkboxes.values())
        assert dialog._tmdb_api_key_edit.echoMode() == dialog._tmdb_api_key_edit.EchoMode.Password

        dialog._source_checkboxes["steam"].setChecked(False)
        dialog._tmdb_api_key_edit.setText("saved-key")
        dialog._show_api_key_checkbox.setChecked(True)
        assert dialog._tmdb_api_key_edit.echoMode() == dialog._tmdb_api_key_edit.EchoMode.Normal
        dialog._show_api_key_checkbox.setChecked(False)
        assert dialog._tmdb_api_key_edit.echoMode() == dialog._tmdb_api_key_edit.EchoMode.Password
        dialog._on_save_sources_clicked()
        qapp.processEvents()

        assert window._settings.online_metadata_sources == ("bangumi", "vndb", "tmdb", "dlsite")
        assert window._context.settings.tmdb_api_key == "saved-key"
        assert dialog._sources_status_label.text() == "来源设置已保存并立即生效。"
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["online_metadata_sources"] == ["bangumi", "vndb", "tmdb", "dlsite"]
        assert "tmdb_api_key" not in saved
        assert (
            window._context.settings_store.credential_store.get(TMDB_CREDENTIAL_NAME) == "saved-key"
        )

        registry = window._context.metadata_matcher.registry
        assert registry.get("steam").source_enabled is False
        assert registry.get("tmdb").configured is True
        assert "steam" not in [provider.provider_id for provider in registry.active_providers()]
        assert "tmdb" in [provider.provider_id for provider in registry.active_providers()]
        states = {status.provider_id: status.state for status in registry.statuses()}
        assert states["steam"] == "disabled"
        assert states["tmdb"] == "online"

        index = dialog._language_combo.findData("en")
        dialog._language_combo.setCurrentIndex(index)
        qapp.processEvents()
        assert dialog._sources_title.text() == "Online metadata sources"
        assert dialog._source_checkboxes["tmdb"].text() == "TMDB"
        assert dialog._show_api_key_checkbox.text() == "Show key"
        assert dialog._save_sources_button.text() == "Save source settings"
        assert dialog._sources_status_label.text() == "Source settings saved and applied."
        assert "TMDB" in dialog._source_checkboxes["tmdb"].toolTip()
        # The sync after a language change restores the persisted key value.
        assert dialog._tmdb_api_key_edit.text() == "saved-key"

        # Invalid keys are rejected locally and the previous saved settings survive.
        dialog._tmdb_api_key_edit.setText("bad key")
        dialog._on_save_sources_clicked()
        assert dialog._sources_status_label.text().startswith("The API key must")
        assert window._settings.tmdb_api_key == "saved-key"
    finally:
        dialog.close()
        qapp.processEvents()


def test_settings_diagnostics_previews_then_exports_redacted_zip(
    qapp, window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._diagnostics_button.text() == "导出脱敏诊断包…"
        captured: dict[str, str] = {}

        def confirm(_parent, title: str, text: str, *_args, **_kwargs):
            captured["title"] = title
            captured["text"] = text
            return QMessageBox.StandardButton.Yes

        monkeypatch.setattr(QMessageBox, "question", confirm)
        dialog._on_export_diagnostics_clicked()
        qapp.processEvents()

        assert captured["title"] == "导出脱敏诊断包"
        assert "diagnostics.json" in captured["text"]
        assert "summary.txt" in captured["text"]
        assert "logs/application.log" in captured["text"]
        assert "不会包含" in captured["text"]
        assert "诊断包已导出" in dialog._storage_status_label.text()
        exports = tmp_path / "home" / "data" / "exports"
        bundles = list(exports.glob("MediaLibrary-diagnostics-*.zip"))
        assert len(bundles) == 1
        with zipfile.ZipFile(bundles[0]) as archive:
            assert sorted(archive.namelist()) == [
                "diagnostics.json",
                "logs/application.log",
                "summary.txt",
            ]
            log_text = archive.read("logs/application.log").decode("utf-8")
            diagnostics = json.loads(archive.read("diagnostics.json").decode("utf-8"))
        assert str(tmp_path).lower() not in log_text.lower()
        assert "home" not in diagnostics
        assert "tmdb_api_key" not in diagnostics["settings"]

        # Declining the preview must not write anything.
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
        dialog._on_export_diagnostics_clicked()
        assert len(list(exports.glob("MediaLibrary-diagnostics-*.zip"))) == 1
    finally:
        dialog.close()
        qapp.processEvents()


def test_settings_cache_statistics_failure_is_handled_in_the_ui(
    qapp, window: MainWindow, monkeypatch
) -> None:
    class BrokenCache:
        def stats(self):
            raise sqlite3.DatabaseError("database disk image is malformed")

        def clear(self) -> None:
            raise sqlite3.DatabaseError("database disk image is malformed")

    class BrokenSync:
        cache = BrokenCache()

    context = window._context
    original_sync = context.dlsite_sync
    original_cache = context.online_cache
    context.dlsite_sync = BrokenSync()  # type: ignore[assignment]
    context.online_cache = BrokenCache()  # type: ignore[assignment]
    dialog = None
    try:
        dialog = SettingsDialog(context, window)
        dialog.show()
        qapp.processEvents()
        assert "不可用" in dialog._cache_label.text()
        assert dialog._clear_cache_button.isEnabled() is False
        assert "不可用" in dialog._online_cache_label.text()
        assert dialog._clear_online_cache_button.isEnabled() is False

        dialog._on_clear_cache_clicked()
        assert "清除元数据缓存失败" in dialog._network_status_label.text()
        assert "不可用" in dialog._cache_label.text()

        dialog._on_clear_online_cache_clicked()
        assert "清除在线候选缓存失败" in dialog._network_status_label.text()
        assert "不可用" in dialog._online_cache_label.text()

        # Switching language re-runs the guarded refresh without raising.
        dialog._language_combo.setCurrentIndex(dialog._language_combo.findData("en"))
        qapp.processEvents()
        assert "unavailable" in dialog._cache_label.text()
        assert dialog._clear_cache_button.isEnabled() is False
        assert dialog._clear_online_cache_button.isEnabled() is False
        window.set_language("zh_CN")
    finally:
        if dialog is not None:
            dialog.close()
            qapp.processEvents()
        context.dlsite_sync = original_sync
        context.online_cache = original_cache


def test_tools_menu_maintenance_action_opens_the_collection_health_dialog(
    qapp, window: MainWindow, monkeypatch
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    calls: list[object] = []

    class FakeMaintenanceDialog:
        def __init__(self, context_arg, parent) -> None:
            calls.append((context_arg is window._context, parent is window))

        def exec(self) -> int:
            calls.append("exec")
            return 0

    monkeypatch.setattr(main_window_module, "MaintenanceDialog", FakeMaintenanceDialog)
    window._maintenance_action.trigger()
    qapp.processEvents()
    assert calls == [(True, True), "exec"]


def test_tools_menu_import_preview_action_opens_the_dialog_and_refreshes_after_close(
    qapp, window: MainWindow, monkeypatch
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    folder = window._paths.home / "imported-games"
    game = folder / "New Game"
    game.mkdir(parents=True)
    (game / "Game.exe").write_bytes(b"x")
    calls: list[object] = []

    class FakeImportPreviewDialog:
        def __init__(self, context_arg, parent) -> None:
            calls.append((context_arg is window._context, parent is window))
            self._context = context_arg

        def exec(self) -> int:
            calls.append("exec")
            # A real import inside the dialog must be visible once it closes.
            root = self._context.library.add_root("games", folder)
            self._context.library.scan(root_ids=[root.id])
            return 0

    monkeypatch.setattr(main_window_module, "ImportPreviewDialog", FakeImportPreviewDialog)
    window._import_preview_action.trigger()
    qapp.processEvents()

    assert calls == [(True, True), "exec"]
    names = [window._model.item(row).name for row in range(window._model.rowCount())]
    assert "New Game" in names
    assert window._results_label.text() == "共 1 个条目"
