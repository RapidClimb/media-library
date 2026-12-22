"""P3 visual direction: compact toolbar, paper read-outs, tri-colour rule,
flat settings catalogue, and responsive minimum sizes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPalette
from PySide6.QtWidgets import QScrollArea, QWidget

import media_library.ui.main_window_actions as main_window_module
from media_library.app import bootstrap
from media_library.ui.dialog_base import ToolDialog, fit_dialog_to_screen
from media_library.ui.endfield import token_color
from media_library.ui.endfield_widgets import (
    AccentTitle,
    CornerPanel,
    SignalBar,
    TelemetryBar,
    ToneFrame,
)
from media_library.ui.main_window import MainWindow
from media_library.ui.paint_kit import TYPE_SCALE, ui_font
from media_library.ui.settings_dialog import _SECTION_ORDER, SettingsDialog

_REMOVED_BUTTONS = (
    "_manage_button",
    "_maintenance_button",
    "_import_preview_button",
    "_collections_button",
    "_reader_button",
)


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    (home / "游戏").mkdir(parents=True, exist_ok=True)
    (home / "游戏" / "Alpha.exe").write_bytes(b"x" * 10)
    context = bootstrap(home, console_log=False)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win, 10.0) is True
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _render(widget: QWidget, width: int | None = None, height: int | None = None) -> QImage:
    if width is not None and height is not None:
        widget.resize(width, height)
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("#FF00FF"))
    widget.render(image)
    return image


def _count(image: QImage, color: str | QColor) -> int:
    target = QColor(color)
    return sum(
        image.pixelColor(x, y) == target
        for x in range(image.width())
        for y in range(image.height())
    )


def _count_rect(image: QImage, color: str | QColor, x0: int, x1: int, y0: int, y1: int) -> int:
    target = QColor(color)
    return sum(
        image.pixelColor(x, y) == target
        for x in range(max(0, x0), min(image.width(), x1))
        for y in range(max(0, y0), min(image.height(), y1))
    )


def _paper_widget(widget: QWidget) -> None:
    """Force the light theme and a paper window colour for deterministic pixels."""
    widget.setProperty("endfieldTheme", "default")
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(token_color("paper", "default")))
    widget.setPalette(palette)


# ------------------------------------------------------------------ toolbar
def test_toolbar_keeps_search_wide_and_moves_secondary_tools_into_menu(
    qapp, window: MainWindow
) -> None:
    window.resize(1120, 800)
    for _ in range(3):
        qapp.processEvents()

    # Old: search + 7 buttons left the search box at ~112 px. Now only the
    # search, the frequent continue-watching action, tools and scan remain.
    assert window._search_input.width() >= 420
    assert window._search_input.isVisible()
    assert window._continue_button.isVisible() is False
    assert window._continue_button.text() == "继续 0 ▾"
    assert window._continue_reading_action.isVisible() is False
    assert window._continue_watching_action.isVisible() is False
    assert window._tools_button.isVisible()
    assert window._scan_button.isVisible()
    # RV-11: the permanent scan is secondary; empty states own the primary.
    assert window._scan_button.objectName() == "secondaryButton"
    assert window._tools_button.objectName() == "secondaryButton"
    for removed in _REMOVED_BUTTONS:
        assert not hasattr(window, removed), removed

    assert window._tools_button.text() == "工具 ▾"
    assert window._tools_button.accessibleName() == "工具"
    actions = window._tools_menu.actions()
    assert [action.text() for action in actions] == [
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
    ]
    assert [action for action in actions if not action.isSeparator()] == list(window._tool_actions)
    assert [action.text() for action in window._tools_section_actions.values()] == [
        "入库",
        "资料与维护",
        "查找与阅读",
    ]
    assert not hasattr(window, "_move_history_action")

    # Clicking the tools button pops its QMenu.
    window._tools_button.click()
    qapp.processEvents()
    try:
        assert window._tools_menu.isVisible() is True
        assert window._tools_menu.objectName() == "toolsMenu"
    finally:
        window._tools_menu.hide()
        qapp.processEvents()

    # While a scan runs the tools button and its actions (and scan) disable;
    # continue watching stays available.
    window._scanning = True
    try:
        window._update_scan_button()
        assert window._scan_button.isEnabled() is False
        assert window._scan_button.text() == "正在扫描…"
        assert window._tools_button.isEnabled() is False
        assert all(action.isEnabled() is False for action in window._tool_actions)
        assert window._continue_button.isEnabled() is True
    finally:
        window._scanning = False
        window._update_scan_button()
    assert window._scan_button.isEnabled() is True
    assert window._scan_button.text() == "扫描媒体库"
    assert window._tools_button.isEnabled() is True
    assert all(action.isEnabled() is True for action in window._tool_actions if action.isVisible())


def test_tools_menu_actions_trigger_the_existing_handlers(
    qapp, window: MainWindow, tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []

    class FakeDialog:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs
            calls.append("open")
            self.roots_changed = False
            self.rules_changed = False

        def exec(self) -> int:
            calls.append("exec")
            return 0

    for name in (
        "RootsDialog",
        "MaintenanceDialog",
        "ImportPreviewDialog",
        "ReaderDialog",
        "DuplicatesDialog",
    ):
        monkeypatch.setattr(main_window_module, name, FakeDialog)

    book = tmp_path / "book.txt"
    book.write_text("hello", encoding="utf-8")
    monkeypatch.setattr(
        main_window_module.QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(book), ""),
    )

    for action in (
        window._manage_action,
        window._maintenance_action,
        window._import_preview_action,
        window._reader_action,
    ):
        before = len(calls)
        action.trigger()
        qapp.processEvents()
        assert len(calls) == before + 2, action.text()

    for action in (window._duplicates_action,):
        before = len(calls)
        action.trigger()
        qapp.processEvents()
        assert len(calls) == before + 2, action.text()


# ------------------------------------------------------------------ read-outs
def test_telemetry_bar_prints_inline_readouts_on_paper(qapp) -> None:
    # RV-12: one inline row of TYPE_SCALE label/value fields, no hero number.
    bar = TelemetryBar()
    _paper_widget(bar)
    cells = (
        ("媒体条目", "011"),
        ("可用", "010"),
        ("离线", "001"),
        ("缺失", "000"),
        ("总容量", "12.5 MB"),
    )
    bar.set_cells(cells)
    assert bar.cells() == cells
    assert bar.LABEL_SIZE == TYPE_SCALE["micro"]
    assert bar.VALUE_SIZE == TYPE_SCALE["body"]
    assert bar.PREFERRED_HEIGHT <= 32

    image = _render(bar, 696, bar.PREFERRED_HEIGHT)
    # No dark instrument fill: the strip sits on the paper colour.
    assert image.pixelColor(2, 2) == QColor(token_color("paper", "default"))
    assert image.pixelColor(2, 2) != QColor(token_color("command", "default"))
    # No missing items -> no signal yellow anywhere on the strip.
    assert _count(image, "#FFFA00") == 0
    spans = bar.column_spans(696)
    assert len(spans) == len(cells)
    for index, (left, column_width, value_x, value_width, value_size) in enumerate(spans):
        assert value_size == bar.VALUE_SIZE
        assert value_x + value_width <= left + column_width + 1
        value_ink = _count_rect(
            image,
            token_color("ink", "default"),
            int(value_x),
            int(value_x + value_width) + 1,
            0,
            image.height(),
        )
        assert value_ink > 3, (index, value_ink)
        label_pixels = sum(
            1
            for y in range(image.height())
            for x in range(int(left), int(value_x))
            if image.pixel(x, y) != QColor(token_color("paper", "default")).rgb()
        )
        assert label_pixels > 5, (index, label_pixels)

    # Zero offline / size cells are quieted to ink2: their value band has no ink.
    zero_bar = TelemetryBar()
    _paper_widget(zero_bar)
    zero_bar.set_cells(
        (("媒体条目", "000"), ("可用", "000"), ("离线", "000"), ("缺失", "000"), ("总容量", "0 B"))
    )
    zero_image = _render(zero_bar, 696, zero_bar.PREFERRED_HEIGHT)
    zero_spans = zero_bar.column_spans(696)
    for index in (2, 4):
        _left, _width, value_x, value_width, _size = zero_spans[index]
        assert (
            _count_rect(
                zero_image,
                token_color("ink", "default"),
                int(value_x) - 1,
                int(value_x + value_width) + 2,
                0,
                zero_image.height(),
            )
            == 0
        )

    # missing > 0 gets the signal block with on_signal digits; other cells stay clear.
    attention_cells = (
        ("媒体条目", "011"),
        ("可用", "010"),
        ("离线", "001"),
        ("缺失", "002"),
        ("总容量", "12.5 MB"),
    )
    bar.set_cells(attention_cells)
    assert bar.cells() == attention_cells
    image = _render(bar, 696, bar.PREFERRED_HEIGHT)
    spans = bar.column_spans(696)
    missing_left, missing_width, missing_value_x, missing_value_width, _ = spans[3]
    yellow = _count_rect(
        image, "#FFFA00", int(missing_left), int(missing_left + missing_width), 0, image.height()
    )
    assert yellow > 50
    assert (
        _count_rect(
            image,
            token_color("on_signal", "default"),
            int(missing_value_x),
            int(missing_value_x + missing_value_width) + 1,
            0,
            image.height(),
        )
        > 3
    )
    for index in (0, 1, 2, 4):
        left, column_width, *_rest = spans[index]
        assert (
            _count_rect(image, "#FFFA00", int(left), int(left + column_width), 0, image.height())
            == 0
        )

    # A narrow strip steps the value font down and elides instead of overflowing.
    _render(bar, 300, bar.MIN_HEIGHT)
    assert bar.width() == 300 and bar.height() == bar.MIN_HEIGHT
    assert all(size <= bar.VALUE_SIZE for *_, size in bar.column_spans(300))


def test_telemetry_stays_clear_of_the_title_and_fits_at_1120(qapp, window: MainWindow) -> None:
    window.resize(1120, 800)
    for _ in range(3):
        qapp.processEvents()
    bar = window._telemetry_bar
    title = window._page_title
    assert title.geometry().right() < bar.geometry().left()
    assert bar.geometry().right() <= bar.parentWidget().rect().right()
    assert bar.width() >= 500
    assert bar.height() >= bar.MIN_HEIGHT
    assert bar.cells()[0][0] == "媒体条目"

    # The inline layout fits every cell inside the bar at 1120 px.
    cells = bar.cells()
    spans = bar.column_spans(bar.width())
    assert len(spans) == len(cells)
    for left, column_width, value_x, value_width, _size in spans:
        assert left >= 0
        assert left + column_width <= bar.width() + 1
        assert value_x + value_width <= left + column_width + 1
    rendered = _render(bar, bar.width(), bar.height())
    assert rendered.width() == bar.width()
    # The telemetry text sits in the paper band, not over the title.
    assert (
        _count_rect(rendered, token_color("ink", "default"), 0, bar.width(), 0, bar.height()) > 20
    )


def test_signal_bar_is_a_three_pixel_tricolour_rule(qapp) -> None:
    bar = SignalBar()
    assert bar.objectName() == "signalBar"
    assert bar.height() == 3 == SignalBar.HEIGHT
    image = _render(bar, 300, 3)
    colours = [image.pixelColor(x, 1) for x in range(300)]
    assert image.pixelColor(0, 1) == QColor("#FF00F0")
    assert image.pixelColor(100, 1) == QColor("#FFFA00")
    assert image.pixelColor(200, 1) == QColor("#00FFA2")
    assert image.pixelColor(299, 2) == QColor("#00FFA2")
    assert colours.count(QColor("#FF00F0")) == 100
    assert colours.count(QColor("#FFFA00")) == 100
    assert colours.count(QColor("#00FFA2")) == 100


def test_accent_title_has_no_yellow_bar_and_tone_frames_only_alert(qapp) -> None:
    title = AccentTitle("馆藏总览")
    title.setFont(ui_font(38, 800))
    _paper_widget(title)
    image = _render(title, 260, 60)
    assert _count(image, "#FFFA00") == 0
    assert title.indent() <= 0

    neutral = ToneFrame()
    _paper_widget(neutral)
    neutral.resize(220, 32)
    image = _render(neutral)
    assert neutral.is_alert() is False
    assert _count(image, "#FFFA00") == 0
    assert _count(image, token_color("chip", "default")) > 500

    alert = ToneFrame(alert=True)
    _paper_widget(alert)
    alert.resize(220, 32)
    image = _render(alert)
    assert alert.is_alert() is True
    assert _count_rect(image, "#FFFA00", 0, 10, 0, 32) > 20


def test_main_window_tool_strips_are_neutral_except_metadata_progress(
    qapp, window: MainWindow
) -> None:
    assert window._metadata_strip.is_alert() is True
    assert window._text_index_strip.is_alert() is False
    assert window._selection_bar.is_alert() is False
    assert window._signal_bar.height() == 3
    assert window._page_title.indent() <= 0
    # RV-11: the toolbar row carries no primary button any more; the single
    # primary lives with the content (detail play / read or empty state).
    assert window._scan_button.objectName() != "primaryButton"
    for button in (
        window._tools_button,
        window._continue_button,
        window._tag_filter_button,
        window._saved_filters_button,
        window._favorites_only_button,
        window._fulltext_search_button,
    ):
        assert button.objectName() != "primaryButton"


# ------------------------------------------------------------------ settings catalogue
def test_settings_catalogue_shows_one_flat_group_at_a_time(qapp, window: MainWindow) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.minimumSize() == QSize(860, 640)
        assert dialog.width() <= 1000 and dialog.height() <= 820
        assert dialog.findChild(QScrollArea, "settingsScroll") is dialog._scroll

        navs = dialog._nav_buttons
        assert (
            list(navs)
            == list(_SECTION_ORDER)
            == [
                "interface",
                "network",
                "sources",
                "storage",
                "about",
            ]
        )
        assert [button.text() for button in navs.values()] == [
            "01 界面",
            "02 元数据与网络",
            "03 来源与搜索",
            "04 存储与备份",
            "05 关于",
        ]
        assert all(button.objectName() == "settingsNavButton" for button in navs.values())
        assert all(button.isCheckable() for button in navs.values())
        assert dialog._nav_interface_button is navs["interface"]

        # Default: only the interface group (language + appearance) is shown.
        assert navs["interface"].isChecked() is True
        assert dialog._current_section == "interface"
        assert dialog._page_title.text() == "界面"
        assert dialog._section_frames["interface"].isVisible() is True
        assert dialog._language_combo.isVisible() is True
        assert dialog._theme_buttons["dark"].isVisible() is True
        assert [key for key, frame in dialog._section_frames.items() if frame.isVisible()] == [
            "interface"
        ]

        owners = {
            "network": "_proxy_mode_combo",
            "sources": "_tmdb_api_key_edit",
            "storage": "_auto_fingerprints_checkbox",
            "about": "_about_version_label",
        }
        for key, owner in owners.items():
            dialog._scroll.verticalScrollBar().setValue(30)
            navs[key].click()
            qapp.processEvents()
            assert dialog._current_section == key
            assert navs[key].isChecked() is True
            assert [
                name for name, frame in dialog._section_frames.items() if frame.isVisible()
            ] == [key]
            assert dialog._section_frames[key].isVisible() is True
            assert getattr(dialog, owner).isVisible() is True
            assert dialog._scroll.verticalScrollBar().value() == 0
            assert (
                dialog._page_title.text()
                == {
                    "interface": "界面",
                    "network": "元数据与网络",
                    "sources": "来源与搜索",
                    "storage": "存储与备份",
                    "about": "关于",
                }[key]
            )

        navs["interface"].click()
        qapp.processEvents()
        assert dialog._language_combo.isVisible() is True
        assert dialog._storage_title.isVisible() is False

        # Each group carries its own running-head eyebrow, and no cut-corner
        # card survived the flat, hairline-separated rebuild.
        expected_eyebrows = {
            "interface": "// 01  INTERFACE",
            "network": "// 02  NETWORK & METADATA",
            "sources": "// 03  SOURCES & SEARCH",
            "storage": "// 04  STORAGE & BACKUP",
            "about": "// 05  ABOUT",
        }
        assert [dialog._section_eyebrows[key].text() for key in _SECTION_ORDER] == [
            expected_eyebrows[key] for key in _SECTION_ORDER
        ]
        assert not dialog.findChildren(CornerPanel)
        assert not dialog.findChildren(QWidget, "settingsCard")
        assert dialog.findChildren(QWidget, "settingsSection")
    finally:
        dialog.close()
        qapp.processEvents()


def test_settings_storage_controls_survive_navigation_and_language_switch(
    qapp, window: MainWindow, tmp_path: Path
) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        dialog._nav_buttons["storage"].click()
        qapp.processEvents()
        checkbox = dialog._auto_fingerprints_checkbox
        assert checkbox.isVisible() is True
        assert dialog._language_combo.isVisible() is False

        # The storage controls remain functional while their group is shown.
        assert checkbox.isChecked() is True
        checkbox.setChecked(False)
        qapp.processEvents()
        assert window._settings.auto_build_fingerprints is False
        assert window._context.settings.auto_build_fingerprints is False
        saved = json.loads((tmp_path / "home" / "data" / "config.json").read_text("utf-8"))
        assert saved["auto_build_fingerprints"] is False
        checkbox.setChecked(True)
        qapp.processEvents()
        assert window._settings.auto_build_fingerprints is True

        # Retranslation updates the catalogue labels, the page title and the
        # controls in the currently visible group without changing groups.
        assert window.set_language("en") is True
        qapp.processEvents()
        assert [button.text() for button in dialog._nav_buttons.values()] == [
            "01 Interface",
            "02 Metadata & network",
            "03 Sources & search",
            "04 Storage & backups",
            "05 About",
        ]
        assert dialog._page_title.text() == "Storage & backups"
        assert dialog._current_section == "storage"
        assert dialog._section_frames["storage"].isVisible() is True
        assert checkbox.text().startswith("Build fingerprint index automatically")
        assert dialog._auto_fingerprints_checkbox.isChecked() is True

        assert window.set_language("zh_CN") is True
        qapp.processEvents()
        assert dialog._nav_buttons["storage"].text() == "04 存储与备份"
        assert dialog._page_title.text() == "存储与备份"
        assert checkbox.text().startswith("扫描后自动建立指纹索引")
    finally:
        dialog.close()
        qapp.processEvents()
        window.set_language("zh_CN")


def test_settings_dialog_fits_a_short_screen(qapp, window: MainWindow) -> None:
    dialog = SettingsDialog(window._context, window)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.minimumSize() == QSize(860, 640)
        available = QRect(0, 0, 1280, 720)
        frame_extra = dialog.frameGeometry().height() - dialog.height()
        assert fit_dialog_to_screen(dialog, available=available) is True
        assert dialog.width() == 1000
        assert dialog.height() == max(640, 720 - frame_extra - 48)
        assert dialog.height() <= 672
        assert dialog.minimumSize() == QSize(860, 640)
        assert available.contains(dialog.frameGeometry())
    finally:
        dialog.close()
        qapp.processEvents()


# ------------------------------------------------------------------ responsive / fit
def test_main_window_minimum_height_is_680_and_fits_the_catalogue(
    qapp, window: MainWindow, monkeypatch
) -> None:
    assert window.minimumWidth() == 1120
    assert window.minimumHeight() == 680
    window.resize(1120, 680)
    for _ in range(3):
        qapp.processEvents()
    assert window.size() == QSize(1120, 680)
    assert window._search_input.width() >= 420
    assert window._telemetry_bar.height() >= window._telemetry_bar.MIN_HEIGHT
    assert window._stack.height() > 100
    assert window._detail_stack.height() > 100

    # _center_on_screen clamps the 1380x860 default to a 1366x728 work area.
    class FakeScreen:
        def availableGeometry(self) -> QRect:
            return QRect(0, 0, 1366, 728)

    monkeypatch.setattr(window, "screen", lambda: FakeScreen())
    window.resize(1380, 860)
    window._center_on_screen()
    assert window.width() <= 1366
    assert window.height() <= 728
    assert window.minimumHeight() == 680
    frame = window.frameGeometry()
    assert frame.left() >= 0
    assert frame.top() >= 0
    assert frame.right() <= 1365
    assert frame.bottom() <= 727
    assert frame.height() == 728


def test_fit_dialog_to_available_screen_clamps_centres_and_skips_small_screens(
    qapp, monkeypatch
) -> None:
    dialog = ToolDialog()
    try:
        dialog.setMinimumSize(1000, 640)
        dialog.resize(1260, 860)
        available = QRect(0, 0, 1280, 720)
        assert dialog.fit_to_available_screen(available=available) is True
        assert dialog.size() == QSize(1232, 672)
        assert dialog.minimumSize() == QSize(1000, 640)
        assert available.contains(dialog.frameGeometry())
        assert abs(dialog.geometry().center().x() - available.center().x()) <= 1
        assert abs(dialog.geometry().center().y() - available.center().y()) <= 1

        # When the 24 px margin cannot be honoured but the minimum still fits,
        # the minimum wins and the dialog still stays on screen.
        dialog.resize(1260, 860)
        assert dialog.fit_to_available_screen(available=QRect(0, 0, 1280, 650)) is True
        assert dialog.size() == QSize(1232, 640)
        assert dialog.minimumSize() == QSize(1000, 640)
        assert QRect(0, 0, 1280, 650).contains(dialog.frameGeometry())

        # An offscreen / tiny virtual screen is left untouched: never shrink
        # below the designed minimum.
        dialog.resize(1260, 860)
        assert dialog.fit_to_available_screen(available=QRect(0, 0, 800, 800)) is False
        assert dialog.size() == QSize(1260, 860)
        assert dialog.minimumSize() == QSize(1000, 640)
        assert dialog.fit_to_available_screen(available=QRect()) is False

        # A hidden dialog takes its initial screen from primaryScreen(); tests
        # (and callers) can simulate a small work area by monkeypatching it.
        class FakeScreen:
            def availableGeometry(self) -> QRect:
                return QRect(0, 0, 1280, 720)

        monkeypatch.setattr(QGuiApplication, "primaryScreen", lambda: FakeScreen())
        assert dialog.fit_to_available_screen() is True
        assert dialog.size() == QSize(1232, 672)
        assert dialog.minimumSize() == QSize(1000, 640)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
