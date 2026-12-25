"""High-DPI layout regression audit across dialogs, three languages and sizes.

The Windows 150 % "About" clipping bug passed every offscreen DPR-1 check.
These tests walk the rendered widget tree with ``tests/ui_layout_audit.py``
and assert that no wrapped label, button or child widget is clipped.  The same
scenario runs on the real Windows platform through ``scripts/ui_layout_smoke.py``.
"""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from ui_layout_audit import (
    AUDIT_DIALOG_NAMES,
    AUDIT_DIALOG_SIZES,
    AUDIT_LANGUAGES,
    AUDIT_WINDOW_SIZES,
    CONTRAST_PAIRS,
    SETTINGS_SECTIONS,
    audit_contrast,
    audit_empty_state_geometry,
    audit_layout,
    audit_scroll_content_width,
    audit_selection_bar_geometry,
    contrast_ratio,
    create_audit_env,
    create_audit_window,
    dialog_factories,
    format_findings,
    seed_audit_home,
)

from media_library.ui.dialog_scaffold import EmptyState, WrappedLabel
from media_library.ui.paint_kit import set_ui_language, text_width, ui_font
from media_library.ui.selection_bar import SelectionActionBar
from media_library.ui.settings_dialog import SettingsDialog


def _settle(app: QApplication, budget_ms: int = 30) -> None:
    deadline = time.monotonic() + budget_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


@pytest.fixture(scope="module")
def audit_env(tmp_path_factory):
    home = tmp_path_factory.mktemp("layout-audit") / "home"
    seed_audit_home(home)
    return create_audit_env(home)


@pytest.fixture(scope="module")
def audit_window(qapp, audit_env):
    window = create_audit_window(qapp, audit_env)
    yield window
    window.close()
    qapp.processEvents()


def _audit_sizes(app: QApplication, target: QWidget) -> None:
    name = f"{type(target).__name__}({target.objectName()})"
    for requested_width, requested_height in AUDIT_DIALOG_SIZES:
        width = max(requested_width, target.minimumWidth())
        height = max(requested_height, target.minimumHeight())
        target.resize(width, height)
        _settle(app)
        findings = audit_layout(target)
        assert findings == [], format_findings(f"{name} at {width}x{height}", findings)


def test_audit_helpers_detect_clipped_wrapped_label(qapp) -> None:
    host = QWidget()
    layout = QVBoxLayout(host)
    label = WrappedLabel("这是一段必须换行显示的说明文字。" * 12, host)
    layout.addWidget(label)
    host.resize(320, 40)
    host.show()
    qapp.processEvents()
    label.setFixedHeight(12)
    qapp.processEvents()
    kinds = {finding.kind for finding in audit_layout(host)}
    assert "wrapped-label-clipped" in kinds
    host.close()


def test_audit_helpers_detect_clipped_plain_label(qapp) -> None:
    host = QWidget()
    layout = QVBoxLayout(host)
    label = QLabel("A label whose text is wider than its box", host)
    label.setFixedWidth(40)
    label.setToolTip("")
    layout.addWidget(label)
    host.resize(240, 60)
    host.show()
    qapp.processEvents()
    findings = audit_layout(host)
    assert "label-clipped" in {finding.kind for finding in findings}
    host.close()


def test_audit_label_fit_measures_real_font_advance_not_budget_estimate(qapp) -> None:
    # Plain non-eliding QLabel fit must use the font engine's real advance
    # (including letter-spacing/kerning), not the conservative CJK per-em budget
    # estimate in paint_kit.text_width (which over-predicts native DirectWrite
    # proportional kana, e.g. 33px budget vs 27px real advance for 大きさ).
    font = ui_font(13, 500)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -4.0)
    host = QWidget()
    layout = QVBoxLayout(host)
    label = QLabel("漢字漢字", host)
    label.setFont(font)
    layout.addWidget(label)
    host.resize(200, 60)
    host.show()
    try:
        label.setFixedWidth(40)  # real advance 36px fits inside 40px
        qapp.processEvents()
        assert text_width("漢字漢字", font) > 40
        assert QFontMetrics(font).horizontalAdvance("漢字漢字") <= 40
        assert "label-clipped" not in {f.kind for f in audit_layout(host)}

        label.setFixedWidth(30)  # narrower than real advance: genuinely clipped
        qapp.processEvents()
        assert "label-clipped" in {f.kind for f in audit_layout(host)}
    finally:
        host.close()


def test_audit_helpers_detect_missing_glyph_boxes(qapp) -> None:
    # RV-8 regression probe: U+25BE fell into Saira, which has no glyph for
    # it.  Shaping "继续 2 ▾" with the zh_CN stack must surface one .notdef;
    # the same text without the caret is clean.
    set_ui_language("zh_CN")
    host = QWidget()
    layout = QVBoxLayout(host)
    label = QLabel("继续 2 ▾", host)
    label.setFont(ui_font(13, 500))
    layout.addWidget(label)
    host.resize(260, 60)
    host.show()
    qapp.processEvents()
    try:
        findings = audit_layout(host)
        assert "glyph-missing" in {finding.kind for finding in findings}
        label.setText("继续 2")
        qapp.processEvents()
        assert audit_layout(host) == []
    finally:
        host.close()


def test_audit_contrast_passes_both_themes_and_catches_the_rv7_pair() -> None:
    from media_library.ui.endfield import endfield_tokens

    assert audit_contrast() == []
    for theme in ("default", "dark"):
        tokens = endfield_tokens(theme)
        for state, foreground, background, minimum in CONTRAST_PAIRS:
            ratio = contrast_ratio(tokens[foreground], tokens[background])
            assert ratio + 1e-6 >= minimum, (
                f"{theme}/{state} {foreground} on {background} is {ratio:.2f}:1 < {minimum}:1"
            )
    # White text on signal yellow (the old dark selection) is far below AA.
    assert contrast_ratio("#FFFFFF", "#FFFA00") < 1.5
    assert contrast_ratio("#161616", "#FFFA00") > 7.0


def test_audit_helpers_detect_scroll_page_wider_than_viewport(qapp) -> None:
    """RV-26 / RV-18: a resizable scroll page wider than its viewport is flagged."""
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea(host)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    content.setMinimumWidth(331)
    content_layout = QVBoxLayout(content)
    content_layout.addWidget(QLabel("detail content", content))
    scroll.setWidget(content)
    layout.addWidget(scroll)
    host.resize(300, 200)
    host.show()
    qapp.processEvents()
    try:
        findings = audit_scroll_content_width(host)
        assert "scroll-content-overflow" in {finding.kind for finding in findings}
        content.setMinimumWidth(0)
        qapp.processEvents()
        assert audit_scroll_content_width(host) == []
    finally:
        host.close()


def test_audit_helpers_detect_multiline_list_item_below_text_height(qapp) -> None:
    """RV-26 / RV-20: a two-line item squeezed into a 30 px row is flagged."""
    host = QWidget()
    layout = QVBoxLayout(host)
    view = QListWidget(host)
    view.setWordWrap(True)
    view.setTextElideMode(Qt.TextElideMode.ElideNone)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    layout.addWidget(view)
    item = QListWidgetItem("周末清单\n0 个条目 / 评分 0/5")
    view.addItem(item)
    host.resize(360, 200)
    host.show()
    qapp.processEvents()
    try:
        findings = audit_layout(host)
        assert "list-row-height" in {finding.kind for finding in findings}
        item.setSizeHint(QSize(0, 60))
        qapp.processEvents()
        assert "list-row-height" not in {finding.kind for finding in audit_layout(host)}
    finally:
        host.close()


def test_audit_helpers_detect_stretched_empty_state_label(qapp) -> None:
    """RV-26 / RV-19: an empty-state title stretched taller than its text is flagged."""
    host = QWidget()
    layout = QVBoxLayout(host)
    state = EmptyState("还没有整理记录。", "", host)
    layout.addWidget(state)
    host.resize(420, 300)
    host.show()
    qapp.processEvents()
    try:
        assert audit_empty_state_geometry(host) == []
        state.title_label.setFixedHeight(state.title_label.height() + 80)
        qapp.processEvents()
        findings = audit_empty_state_geometry(host)
        assert "empty-state-label-stretched" in {finding.kind for finding in findings}
    finally:
        host.close()


def test_audit_helpers_detect_selection_bar_orphan_rows(qapp, audit_env, monkeypatch) -> None:
    """RV-26 / RV-21: a default-width selection bar with wrapped rows is flagged."""
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    bar = SelectionActionBar(audit_env.context.translator.tr, host)
    layout.addWidget(bar)
    bar.setFixedWidth(436)
    bar.set_state(
        count=2,
        tags_enabled=True,
        collections_enabled=True,
        metadata_enabled=True,
        complete_visible=True,
        complete_enabled=True,
    )
    host.show()
    qapp.processEvents()
    try:
        bar.show()
        bar.resize(436, bar.height_for_width(436))
        bar._relayout()
        qapp.processEvents()
        assert audit_selection_bar_geometry(bar) == []
        monkeypatch.setattr(bar, "_relayout", lambda: None)
        bar._layout_legacy(bar.width())
        qapp.processEvents()
        findings = audit_selection_bar_geometry(bar)
        assert "selection-bar-orphan-row" in {finding.kind for finding in findings}
        monkeypatch.undo()
        bar._relayout()
        qapp.processEvents()
        assert audit_selection_bar_geometry(bar) == []
    finally:
        host.close()


def test_audit_helpers_detect_overlapping_siblings(qapp) -> None:
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    first = QWidget(host)
    second = QWidget(host)
    first.setMinimumHeight(40)
    second.setMinimumHeight(40)
    layout.addWidget(first)
    layout.addWidget(second)
    # An explicit minimum smaller than the layout's own minimum is what lets a
    # dialog shrink below its content and overlap siblings in production.
    host.setMinimumSize(200, 60)
    host.show()
    host.resize(200, 60)
    qapp.processEvents()
    assert first.geometry().intersects(second.geometry())
    kinds = {finding.kind for finding in audit_layout(host)}
    assert "sibling-overlap" in kinds

    host.resize(200, 100)
    qapp.processEvents()
    assert not first.geometry().intersects(second.geometry())
    kinds = {finding.kind for finding in audit_layout(host)}
    assert "sibling-overlap" not in kinds
    host.close()


@pytest.mark.parametrize("dialog_name", AUDIT_DIALOG_NAMES)
def test_dialog_layout_audit_across_languages_and_sizes(
    qapp, audit_env, audit_window, dialog_name: str
) -> None:
    factories = dialog_factories(audit_env, audit_window)
    for language in AUDIT_LANGUAGES:
        assert audit_window.set_language(language) is True
        _settle(qapp)
        dialog = factories[dialog_name]()
        try:
            dialog.show()
            _settle(qapp, 40)
            if dialog_name == "settings":
                for section in SETTINGS_SECTIONS:
                    dialog._show_section(section)
                    _settle(qapp)
                    _audit_sizes(qapp, dialog)
            else:
                _audit_sizes(qapp, dialog)
        finally:
            dialog.close()
            _settle(qapp, 10)
    assert audit_window.set_language("zh_CN") is True
    _settle(qapp)


def test_main_window_layout_audit_across_themes_languages_and_sizes(
    qapp, audit_env, audit_window
) -> None:
    window = audit_window
    try:
        for theme in ("default", "dark"):
            assert window.set_theme(theme) is True
            _settle(qapp, 40)
            for language in AUDIT_LANGUAGES:
                assert window.set_language(language) is True
                _settle(qapp)
                for width, height in AUDIT_WINDOW_SIZES:
                    window.resize(width, height)
                    _settle(qapp, 40)
                    if window._model.rowCount() > 0:
                        window._list_view.setCurrentIndex(window._model.index(0, 0))
                        _settle(qapp)
                    findings = audit_layout(window)
                    assert findings == [], format_findings(
                        f"MainWindow [{theme}] at {window.width()}x{window.height()} [{language}]",
                        findings,
                    )
    finally:
        assert window.set_theme("default") is True
        assert window.set_language("zh_CN") is True
        window.resize(1280, 800)
        _settle(qapp)


def test_telemetry_bar_and_header_stay_identical_across_views(
    qapp, audit_env, audit_window
) -> None:
    """Every category / filter shares the All header: left title + whole-library strip."""
    window = audit_window
    try:
        for theme in ("default", "dark"):
            assert window.set_theme(theme) is True
            for language in AUDIT_LANGUAGES:
                assert window.set_language(language) is True
                _settle(qapp, 30)
                window._nav_buttons["all"].click()
                _settle(qapp, 60)
                assert window._telemetry_bar.isVisible() is True
                assert len(window._telemetry_bar.cells()) == 5
                # The detail badge's ja fallback glyphs depend on a freshly
                # polished widget; the main-window audit above already covers
                # selected details, so keep this check on the header chrome.
                window._show_no_detail()
                _settle(qapp, 20)
                for width, height in AUDIT_WINDOW_SIZES:
                    window.resize(width, height)
                    _settle(qapp, 40)
                    findings = audit_layout(window)
                    assert findings == [], format_findings(
                        f"All telemetry [{theme}] at {width}x{height} [{language}]",
                        findings,
                    )
                window.resize(1280, 800)
                _settle(qapp, 60)
                title_x = window._title_column.geometry().x()
                strip_geometry = window._telemetry_bar.geometry()

                for category in (key for key in window._nav_buttons if key != "all"):
                    window._nav_buttons[category].click()
                    _settle(qapp, 60)
                    assert window._telemetry_bar.isVisible() is True, (
                        f"[{theme}/{language}] telemetry missing in {category}"
                    )
                    assert window._title_column.geometry().x() == title_x, category
                    assert window._telemetry_bar.geometry() == strip_geometry, category

                window._nav_buttons["all"].click()
                _settle(qapp, 80)
                window._search_input.setText("Orbit Foundry")
                window._on_search_submitted()
                _settle(qapp, 100)
                assert window._telemetry_bar.isVisible() is True
                assert window._title_column.geometry().x() == title_x
                window._search_input.clear()
                window._on_search_submitted()
                _settle(qapp, 100)
                assert window._telemetry_bar.isVisible() is True

                window._favorites_only_button.click()
                _settle(qapp, 100)
                assert window._telemetry_bar.isVisible() is True
                assert window._title_column.geometry().x() == title_x
                window._favorites_only_button.click()
                _settle(qapp, 100)
    finally:
        window._search_input.clear()
        if window._favorites_only:
            window._favorites_only_button.click()
        window._nav_buttons["all"].click()
        assert window.set_theme("default") is True
        assert window.set_language("zh_CN") is True
        window.resize(1280, 800)
        _settle(qapp)


@pytest.mark.parametrize(
    ("category", "item_attr"),
    [
        ("all", "game_item"),
        ("all", "story_item"),
        ("bookmarks", None),
    ],
)
def test_detail_page_fits_scroll_viewport_across_languages_and_sizes(
    qapp, audit_env, audit_window, category, item_attr
) -> None:
    """RV-18: en / ja detail content used to push the page past its viewport."""
    window = audit_window
    try:
        for language in AUDIT_LANGUAGES:
            assert window.set_language(language) is True
            _settle(qapp)
            for width, height in AUDIT_WINDOW_SIZES:
                window.resize(width, height)
                _settle(qapp, 30)
                window._nav_buttons[category].click()
                _settle(qapp, 30)
                item = getattr(audit_env, item_attr) if item_attr else None
                row = (
                    0
                    if item is None
                    else next(
                        index
                        for index, candidate in enumerate(window._model.items())
                        if candidate.id == item.id
                    )
                )
                window._list_view.setCurrentIndex(window._model.index(row, 0))
                _settle(qapp, 30)
                scroll = window._detail_scroll
                page = scroll.widget()
                viewport = scroll.viewport()
                assert page.width() <= viewport.width(), (
                    f"[{language}] {category} at {width}x{height}: detail page "
                    f"{page.width()}px > viewport {viewport.width()}px"
                )
                assert audit_scroll_content_width(scroll) == [], (
                    f"[{language}] {category} at {width}x{height}: {scroll.objectName()}"
                )
                for field, label in window._detail_key_labels.items():
                    if not window._detail_field_widgets[field].isVisible():
                        continue
                    needed = text_width(label.text(), label.font())
                    assert needed <= label.width() + 1, (
                        f"[{language}] key {field!r} needs {needed}px > column {label.width()}px"
                    )
                rows = (
                    window._detail_badge_row,
                    window._detail_tool_row,
                    window._detail_footer,
                    *window._detail_action_widgets.values(),
                )
                for row_widget in rows:
                    if not row_widget.isVisible():
                        continue
                    for button in row_widget.findChildren(QAbstractButton):
                        if not button.isVisible():
                            continue
                        assert button.width() >= button.sizeHint().width(), (
                            f"[{language}] {category} button {button.text()!r} "
                            f"clipped: {button.width()}px < {button.sizeHint().width()}px"
                        )
                        geometry = button.geometry()
                        assert geometry.right() < row_widget.width(), (
                            f"[{language}] {category} button {button.text()!r} "
                            f"overflows row width {row_widget.width()}px"
                        )
                        assert geometry.bottom() < row_widget.height(), (
                            f"[{language}] {category} button {button.text()!r} "
                            f"overflows row height {row_widget.height()}px"
                        )
    finally:
        assert window.set_language("zh_CN") is True
        window._nav_buttons["all"].click()
        window.resize(1280, 800)
        _settle(qapp)


def test_detail_primary_actions_stay_visible_at_minimum_size(qapp, audit_env, audit_window) -> None:
    # The 1120x680 layout leaves the detail dossier only ~250px tall. Primary
    # actions live in a pinned footer so starting and favouriting never fall
    # below the scroll fold in any supported language.
    window = audit_window
    try:
        for language in AUDIT_LANGUAGES:
            assert window.set_language(language) is True
            _settle(qapp)
            for width, height in AUDIT_WINDOW_SIZES:
                window.resize(width, height)
                _settle(qapp, 30)
                row = next(
                    index
                    for index, item in enumerate(window._model.items())
                    if item.id == audit_env.game_item.id
                )
                window._list_view.setCurrentIndex(window._model.index(row, 0))
                _settle(qapp, 30)
                assert window._detail_stack.currentIndex() == 1
                panel = window._detail_panel
                for button in (window._play_button, window._favorite_button):
                    assert button.isVisible()
                    top_left = button.mapTo(panel, button.rect().topLeft())
                    assert top_left.y() >= 0
                    assert top_left.y() + button.height() <= panel.height()
    finally:
        assert window.set_language("zh_CN") is True
        window.resize(1280, 800)
        _settle(qapp)


def test_wrapped_labels_are_never_capped_below_measure(qapp, audit_env, audit_window) -> None:
    # Guard the specific class of the About-page regression: every visible
    # WrappedLabel in Settings -> About must fit at every supported size.
    dialog = SettingsDialog(audit_env.context, audit_window)
    try:
        dialog.show()
        _settle(qapp, 40)
        dialog._show_section("about")
        _settle(qapp)
        for width, height in AUDIT_DIALOG_SIZES:
            dialog.resize(width, height)
            _settle(qapp)
            labels = [
                label
                for label in dialog.findChildren(QLabel)
                if isinstance(label, WrappedLabel) and label.isVisible()
            ]
            assert labels
            for label in labels:
                assert label.height() >= label.heightForWidth(label.width())
    finally:
        dialog.close()
        _settle(qapp)
