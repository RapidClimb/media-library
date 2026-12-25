from __future__ import annotations

from pathlib import Path

from media_library.app import bootstrap
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_chrome import (
    NAV_BROWSE,
    NAV_ENTRIES,
    NAV_GROUPS,
    NAV_ORGANIZE,
    TOOLS_GROUPS,
)


def test_sidebar_groups_numbering_and_shortcuts_are_aligned(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    window = MainWindow(bootstrap(tmp_path / "home", console_log=False))
    try:
        window.show()
        qapp.processEvents()
        assert wait_for_scan(window) is True
        assert NAV_GROUPS == (("browse", NAV_BROWSE), ("organize", NAV_ORGANIZE))
        assert len(NAV_ENTRIES) == 9
        assert window._sidebar_group_labels["browse"].text() == "浏览"
        assert window._sidebar_group_labels["organize"].text() == "整理"
        for index, category in enumerate(NAV_ENTRIES, start=1):
            button = window._nav_buttons[category]
            assert button.text().startswith(f"{index:02d}     ")
            assert f"Ctrl+{index}" in button.toolTip()
            assert f"Ctrl+{index}" in button.toolTip()
        # The organize group follows the browse entries in the button group.
        assert window._button_group.buttons() == [
            window._nav_buttons[category] for category in NAV_ENTRIES
        ]
        # The collections entry keeps its shortcut hint and explains mixed vs
        # virtual collections while UI-3 has not split the workspace yet.
        collections = window._nav_buttons["mixed"]
        assert collections.accessibleName() == "合集"
        assert "Ctrl+8" in collections.toolTip()
        assert "混合合集" in collections.toolTip()
        assert "虚拟合集" in collections.toolTip()

        window.resize(1120, 680)
        qapp.processEvents()
        sidebar = window._sidebar_stage.parentWidget()
        assert sidebar is not None
        assert window._sidebar_note.isHidden() is True
        for widget in [window._nav_buttons[category] for category in NAV_ENTRIES] + [
            window._settings_button,
            window._sidebar_stage,
        ]:
            geometry = widget.geometry()
            assert geometry.top() >= 0
            assert geometry.bottom() <= sidebar.height()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_tools_menu_has_three_groups_and_dialog_ellipses(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    window = MainWindow(bootstrap(tmp_path / "home", console_log=False))
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        assert TOOLS_GROUPS == (
            ("ingest", ("manage", "import_preview")),
            ("maintain", ("maintenance", "tag_manager", "metadata_health")),
            (
                "find",
                (
                    "reader",
                    "fulltext_search",
                    "duplicates",
                    "similar_images",
                    "duplicate_pages",
                ),
            ),
        )
        assert [a.text() for a in window._tools_section_actions.values()] == [
            "入库",
            "资料与维护",
            "查找与阅读",
        ]
        assert all(action.text().endswith("…") for action in window._tool_actions)
        assert window._manage_action.text() == "管理目录…"
        assert window._maintenance_action.text() == "文件与目录体检…"
        assert "根目录" in window._maintenance_action.toolTip()
        assert window._metadata_health_action.text() == "元数据完整度…"
        assert "封面" in window._metadata_health_action.toolTip()
        assert "文件与目录体检" in window._metadata_health_action.toolTip()
        assert window._tag_manager_action.text() == "标签管理…"
        assert "虚拟合集" in window._nav_buttons["mixed"].toolTip()
        assert "混合合集" in window._nav_buttons["mixed"].toolTip()
        assert not hasattr(window, "_collections_action")
        assert window._saved_filters_button.text() == "筛选方案 ▾"
        assert window._tag_filter_button.text() == "筛选 ▾"
        assert window._fulltext_search_button.text() == "全文搜索…"
        assert window._sidebar_index_button.text() == "打开全文索引…"
        assert window._scan_button.toolTip() == "扫描已配置的目录（F5）"
        assert "Ctrl+F" in window._search_input.toolTip()
        assert "Ctrl+," in window._settings_button.toolTip()

        # Every language keeps group headers, ellipses, and the unified terms.
        for language in ("en", "ja", "zh_CN"):
            assert window.set_language(language) is True
            qapp.processEvents()
            assert len(window._tools_section_actions) == 3
            assert all(action.text() for action in window._tools_section_actions.values())
            assert all(action.text().endswith("…") for action in window._tool_actions)
            assert window._maintenance_action.text().endswith("…")
            assert window._metadata_health_action.text().endswith("…")
            assert window._tag_manager_action.text().endswith("…")
            assert window._tools_button.text().endswith(" ▾")
            assert window._saved_filters_button.text().endswith(" ▾")
            assert "\u00b7" not in window._tools_button.text()
            for category, button in window._nav_buttons.items():
                index = NAV_ENTRIES.index(category) + 1
                assert button.toolTip().startswith(button.accessibleName())
                assert f"Ctrl+{index}" in button.toolTip()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_empty_library_shows_one_primary_action_and_hides_dead_controls(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    window = MainWindow(bootstrap(tmp_path / "home", console_log=False))
    try:
        # Before the first startup scan finishes, adding an existing folder is
        # the primary path for a first launch.
        assert window._empty_action_kind == "add_folder"
        assert window._empty_action_button.isHidden() is False
        assert window._empty_action_button.text() == "添加已有文件夹…"
        assert window._empty_secondary_button.isHidden() is True
        window.show()
        qapp.processEvents()
        assert wait_for_scan(window) is True

        # With configured directories but no items, rescanning becomes primary
        # and the keyboard-accessible add-folder path stays available.
        assert window._empty_action_kind == "scan"
        assert window._empty_action_button.isVisible() is True
        assert window._empty_action_button.text() == "扫描媒体库"
        assert window._empty_secondary_button.isVisible() is True
        assert window._empty_secondary_button.text() == "添加已有文件夹…"
        assert window._library_controls.isHidden() is True
        assert window._selection_bar.isHidden() is True
        assert window._filter_chips_bar.isHidden() is True
        assert window._library_controls.isVisible() is False
        assert window._tag_filter_button.isVisible() is False
        assert window._selection_bar.isVisible() is False
        assert window._favorites_only_button.isVisible() is False
        assert window._new_bookmark_button.isHidden() is True
        assert window._detail_toggle_button.isHidden() is True
        assert window._results_label.isHidden() is True
        assert window._telemetry_bar.isHidden() is True
        assert window._continue_button.isHidden() is True
        assert all(button.nav_count() == "" for button in window._nav_buttons.values())

        window.resize(1120, 680)
        qapp.processEvents()
        empty_rect = window._empty_state.rect()
        primary = window._empty_action_button.geometry()
        secondary = window._empty_secondary_button.geometry()
        assert empty_rect.contains(primary)
        assert empty_rect.contains(secondary)
        assert not primary.intersects(secondary)
        assert primary.bottom() < secondary.top()

        calls: list[str] = []
        window._start_scan = lambda: calls.append("scan")  # type: ignore[method-assign]
        window._open_roots_dialog = lambda: calls.append("add")  # type: ignore[method-assign]
        window._empty_action_button.click()
        window._empty_secondary_button.click()
        assert calls == ["scan", "add"]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_empty_bookmarks_primary_action_opens_new_bookmark(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    window = MainWindow(bootstrap(tmp_path / "home", console_log=False))
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        window._nav_buttons["bookmarks"].click()
        qapp.processEvents()
        assert window._empty_action_button.isVisible() is True
        assert window._empty_action_button.text() == "新建书签…"
        assert window._empty_secondary_button.isHidden() is True
        calls: list[str] = []
        monkeypatch.setattr(window, "_open_new_bookmark_dialog", lambda: calls.append("new"))
        window._empty_action_button.click()
        assert calls == ["new"]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
