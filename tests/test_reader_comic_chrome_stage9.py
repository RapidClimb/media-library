"""Stage 9B reader chrome regressions: standard controls docking, comic menu and hint."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel
from test_reader_dialog import (
    _context,
    _dispose,
    _image_bytes,
    _library_comic,
    _profiles,
    _show,
    _wait_comic_loaded,
    _wait_webtoon_page,
    _wait_webtoon_ready,
    _write_cbz,
)
from ui_layout_audit import audit_layout, format_findings

from media_library.ui.endfield_widgets import ElidedLabel
from media_library.ui.paint_kit import text_width
from media_library.ui.reader_dialog import ReaderDialog
from media_library.ui.theme import apply_app_style


def _pump(qapp, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    qapp.processEvents()


def _six_page_pages() -> dict[str, bytes]:
    return {
        f"page{i:02d}.png": _image_bytes(
            ((i * 37) % 180 + 30, (i * 53) % 180 + 30, (i * 71) % 180 + 30)
        )
        for i in range(1, 7)
    }


def _six_page_cbz(tmp_path, name: str):
    return _write_cbz(tmp_path / name, pages=_six_page_pages())


def _remaining_hint_width(dialog) -> float:
    ctrl = dialog._comic_controls
    bar = ctrl.layout()
    hint = dialog._comic_hint_label
    fixed = 0.0
    non_hint_slots = 0
    for index in range(bar.count()):
        item = bar.itemAt(index)
        widget = item.widget() if item is not None else None
        if widget is hint:
            continue
        non_hint_slots += 1
        if widget is not None and not widget.isHidden():
            fixed += max(widget.minimumWidth(), widget.sizeHint().width())
    margins = bar.getContentsMargins()
    return (
        ctrl.contentsRect().width()
        - margins[0]
        - margins[2]
        - fixed
        - bar.spacing() * non_hint_slots
    )


@pytest.mark.parametrize("webtoon", [False, True], ids=["paged", "webtoon"])
@pytest.mark.parametrize("language", ["zh_CN", "en", "ja"])
@pytest.mark.parametrize("size", [(880, 620), (960, 640), (1100, 800), (1120, 680)])
def test_comic_standard_controls_dock_below_canvas_across_matrix(
    qapp, tmp_path, webtoon: bool, language: str, size: tuple[int, int]
) -> None:
    context = _context(tmp_path, f"rv30-{webtoon}-{language}-{size[0]}-home")
    context.translator.set_language(language)
    path = _six_page_cbz(tmp_path, f"rv30-{language}.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=size[0], height=size[1])
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._immersive_button.setChecked(False)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)

        view = dialog._comic_webtoon_view
        if webtoon:
            dialog._set_comic_webtoon(True)
            qapp.processEvents()
            _wait_webtoon_ready(dialog, qapp)
            view.scroll_to_page(2)
            qapp.processEvents()
            _wait_webtoon_page(dialog, qapp, 2)
        else:
            QTest.keyClick(dialog, Qt.Key.Key_Right)
            qapp.processEvents()
            _wait_comic_loaded(dialog, qapp)
            QTest.keyClick(dialog, Qt.Key.Key_Right)
            qapp.processEvents()
            _wait_comic_loaded(dialog, qapp)
            assert dialog.page_index == 2

        def assert_docked_and_clean(label: str) -> None:
            controls = dialog._comic_controls
            stack = dialog._stack
            root = dialog._root
            assert controls.isVisible() is True
            assert controls.overlay is False
            assert dialog._root_layout.indexOf(controls) > dialog._root_layout.indexOf(stack)
            assert controls.y() >= stack.geometry().bottom(), (
                label,
                "controls.y()",
                controls.y(),
                "stack.bottom()",
                stack.geometry().bottom(),
            )
            assert controls.geometry().bottom() <= root.height() - dialog.COMIC_EDGE_MARGIN
            assert controls.geometry().bottom() <= dialog.height()
            findings = audit_layout(dialog)
            assert findings == [], format_findings(f"{label} [{language}/{size}]", findings)

        assert_docked_and_clean("initial-standard")
        y_standard_1 = dialog._comic_controls.y()
        anchor_before = dialog._comic_webtoon_anchor if webtoon else None
        ratio_before = view.scroll_ratio() if webtoon else None

        dialog._immersive_button.setChecked(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp) if webtoon else _wait_comic_loaded(dialog, qapp)
        _pump(qapp, 0.08)
        dialog._show_comic_overlays()
        qapp.processEvents()
        assert dialog._comic_controls.overlay is True
        assert abs(dialog._comic_controls.y() - y_standard_1) <= 1, (
            "immersive controls jumped vertically",
            y_standard_1,
            dialog._comic_controls.y(),
        )
        if webtoon:
            assert dialog._comic_webtoon_anchor == anchor_before

        dialog._immersive_button.setChecked(False)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp) if webtoon else _wait_comic_loaded(dialog, qapp)
        _pump(qapp, 0.05)
        assert_docked_and_clean("after-roundtrip-standard")
        assert dialog._comic_controls.y() == y_standard_1, (
            "standard controls did not return to same bottom y",
            y_standard_1,
            dialog._comic_controls.y(),
        )
        if webtoon:
            assert dialog._comic_webtoon_anchor == anchor_before
            assert view.scroll_ratio() == pytest.approx(ratio_before, abs=0.02)
        else:
            assert dialog.page_index == 2
    finally:
        _dispose(dialog, qapp)
        context.translator.set_language("zh_CN")


def test_comic_programmatic_layout_mode_keeps_controls_at_bottom(qapp, tmp_path) -> None:
    context = _context(tmp_path, "rv30-programmatic-home")
    path = _six_page_cbz(tmp_path, "prog.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._immersive_button.setChecked(False)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 1

        for _ in range(2):
            dialog._apply_comic_layout_mode(True)
            qapp.processEvents()
            y_immersive = dialog._comic_controls.y()
            dialog._apply_comic_layout_mode(False)
            qapp.processEvents()
            controls = dialog._comic_controls
            stack = dialog._stack
            assert dialog._root_layout.indexOf(controls) > dialog._root_layout.indexOf(stack)
            assert controls.y() >= stack.geometry().bottom()
            assert controls.y() == y_immersive
            assert dialog.page_index == 1
    finally:
        _dispose(dialog, qapp)


_RV31_REASONS = {
    "zh_CN": "连续纵向滚动固定单列显示，阅读方向与页面布局在切回分页后生效",
    "en": (
        "Fixed to a single column during continuous scroll. Reading direction "
        "and page layout apply after switching back to paged mode"
    ),
    "ja": "連続スクロール中は 1 列に固定されます。読む向きとページ配置は標準に戻ると反映されます",
}

_RV31_EXPECTED_CHECKED = {
    ("direction", "ltr"): False,
    ("direction", "rtl"): True,
    ("layout", "single"): False,
    ("layout", "double"): True,
    ("layout", "manga_double"): False,
}


def _menu_by_data(menu):
    return {action.data(): action for action in menu.actions() if action.data() is not None}


def _assert_webtoon_locked(menu, expected_reason: str, expected_checked: dict) -> None:
    assert menu.toolTipsVisible() is True
    assert menu.sizeHint().width() <= 520
    by_data = _menu_by_data(menu)
    for data_key, expected_state in expected_checked.items():
        action = by_data[data_key]
        assert action.isEnabled() is False
        assert action.isChecked() is expected_state
        assert action.toolTip() == expected_reason
        assert action.statusTip() == expected_reason
    for fit_value in ("height", "width", "original"):
        assert by_data[("fit", fit_value)].isEnabled() is True


@pytest.mark.parametrize("language", ["zh_CN", "en", "ja"])
def test_comic_webtoon_disables_direction_and_layout_actions_with_reason(
    qapp, tmp_path, language: str
) -> None:
    context = _context(tmp_path, f"rv31-{language}-home")
    context.translator.set_language(language)
    path = _six_page_cbz(tmp_path, f"rv31-{language}.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    menus = []
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._t = context.translator.tr
        reason = _RV31_REASONS[language]
        assert "·" not in reason
        assert context.translator.tr("reader.comic.webtoon_fixed_tooltip") == reason

        for key, value in (("direction", "rtl"), ("layout", "double")):
            menu = dialog._build_comic_options_menu()
            menus.append(menu)
            actions = _menu_by_data(menu)
            assert actions[(key, value)].isEnabled() is True
            actions[(key, value)].trigger()
            qapp.processEvents()
            _wait_comic_loaded(dialog, qapp)
        assert (dialog._comic_direction, dialog._comic_layout) == ("rtl", "double")

        enter_menu = dialog._build_comic_options_menu()
        menus.append(enter_menu)
        _menu_by_data(enter_menu)[("webtoon", False)].trigger()
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        assert dialog._comic_webtoon is True

        menu = dialog._build_comic_options_menu()
        menus.append(menu)
        _assert_webtoon_locked(menu, reason, _RV31_EXPECTED_CHECKED)
        for data_key in _RV31_EXPECTED_CHECKED:
            _menu_by_data(menu)[data_key].trigger()
        qapp.processEvents()

        assert (dialog._comic_direction, dialog._comic_layout) == ("rtl", "double")
        # N-03: without a library item the changes stay session-only (state above),
        # so the global defaults are untouched.
        saved = context.settings_store.load()
        assert (saved.reader_comic_direction, saved.reader_comic_layout) == ("ltr", "single")

        rebuilt = dialog._build_comic_options_menu()
        menus.append(rebuilt)
        _assert_webtoon_locked(rebuilt, reason, _RV31_EXPECTED_CHECKED)

        _menu_by_data(rebuilt)[("fit", "width")].trigger()
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _pump(qapp, 0.05)
        assert dialog._comic_fit == "width"
        assert context.settings_store.load().reader_comic_fit == "height"
        assert (dialog._comic_direction, dialog._comic_layout) == ("rtl", "double")
        after_fit = dialog._build_comic_options_menu()
        menus.append(after_fit)
        _assert_webtoon_locked(after_fit, reason, _RV31_EXPECTED_CHECKED)
        _menu_by_data(after_fit)[("fit", "height")].trigger()
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)

        exit_menu = dialog._build_comic_options_menu()
        menus.append(exit_menu)
        _menu_by_data(exit_menu)[("webtoon", True)].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_webtoon is False
        assert dialog._stack.currentWidget() is dialog._comic_page
        assert dialog._comic_layout == "double"
        assert dialog._comic_direction == "rtl"
        assert dialog._comic_spreads == ((0, 1), (2, 3), (4, 5))
        assert dialog._comic_hint_label.text() == context.translator.tr("reader.hint_rtl")

        paged_after = dialog._build_comic_options_menu()
        menus.append(paged_after)
        for data_key in _RV31_EXPECTED_CHECKED:
            action = _menu_by_data(paged_after)[data_key]
            assert action.isEnabled() is True
            assert action.toolTip() == action.text()
            assert action.statusTip() == ""
        assert _menu_by_data(paged_after)[("direction", "rtl")].isChecked() is True
        assert _menu_by_data(paged_after)[("layout", "double")].isChecked() is True

        _menu_by_data(paged_after)[("direction", "ltr")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_direction == "ltr"
        assert context.settings_store.load().reader_comic_direction == "ltr"

        single_menu = dialog._build_comic_options_menu()
        menus.append(single_menu)
        _menu_by_data(single_menu)[("layout", "single")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_layout == "single"
        assert context.settings_store.load().reader_comic_layout == "single"
        assert dialog._comic_spreads == ((0,), (1,), (2,), (3,), (4,), (5,))
    finally:
        for m in menus:
            m.close()
            m.deleteLater()
        qapp.processEvents()
        _dispose(dialog, qapp)
        context.translator.set_language("zh_CN")


def test_comic_webtoon_menu_state_reopens_with_disabled_prefs(qapp, tmp_path) -> None:
    context = _context(tmp_path, "rv31-reopen-home")
    home = tmp_path / "rv31-reopen-home"
    # N-03: reopening memory needs a library item, so the fixture lives in one.
    item, path, relative = _library_comic(
        context, home, "rv31-reopen 第1卷", "rv31-reopen.cbz", _six_page_pages()
    )
    first = _show(
        ReaderDialog(context, path, item_id=item.id, relative_path=relative),
        qapp,
        width=1100,
        height=800,
    )
    menus = []
    try:
        _wait_comic_loaded(first, qapp)
        first._set_comic_direction("rtl")
        first._set_comic_layout("manga_double")
        first._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(first, qapp)
        assert context.settings_store.load().reader_comic_webtoon is False
        assert _profiles(context) == [
            (
                None,
                "rv31-reopen",
                {"direction": "rtl", "layout": "manga_double", "webtoon": True},
            )
        ]
    finally:
        _dispose(first, qapp)

    reopened = _show(
        ReaderDialog(context, path, item_id=item.id, relative_path=relative),
        qapp,
        width=1100,
        height=800,
    )
    try:
        if reopened._comic_webtoon:
            _wait_webtoon_ready(reopened, qapp)
        else:
            _wait_comic_loaded(reopened, qapp)
        assert reopened._comic_webtoon is True
        expected = dict(_RV31_EXPECTED_CHECKED)
        expected[("layout", "single")] = False
        expected[("layout", "double")] = False
        expected[("layout", "manga_double")] = True
        menu = reopened._build_comic_options_menu()
        menus.append(menu)
        _assert_webtoon_locked(menu, _RV31_REASONS["zh_CN"], expected)

        reopened._set_comic_webtoon(False)
        qapp.processEvents()
        _wait_comic_loaded(reopened, qapp)
        assert _profiles(context) == [
            (
                None,
                "rv31-reopen",
                {"direction": "rtl", "layout": "manga_double", "webtoon": False},
            )
        ]
        paged_menu = reopened._build_comic_options_menu()
        menus.append(paged_menu)
        actions = _menu_by_data(paged_menu)
        for data_key in expected:
            assert actions[data_key].isEnabled() is True
            assert actions[data_key].toolTip() == actions[data_key].text()
            assert actions[data_key].statusTip() == ""
        assert actions[("direction", "rtl")].isChecked() is True
        assert actions[("layout", "manga_double")].isChecked() is True
        assert reopened._comic_layout == "manga_double"
        assert reopened._comic_spreads == ((0,), (1, 2), (3, 4), (5,))
    finally:
        for m in menus:
            m.close()
            m.deleteLater()
        qapp.processEvents()
        _dispose(reopened, qapp)


def test_comic_hint_display_policy_thresholds() -> None:
    from media_library.ui.reader_comic_options import comic_hint_display_mode

    assert comic_hint_display_mode(400, 300) == "full"
    assert comic_hint_display_mode(300, 300) == "full"
    assert comic_hint_display_mode(299, 300) == "elide"
    assert comic_hint_display_mode(120, 300) == "elide"
    assert comic_hint_display_mode(119.5, 300) == "hide"
    assert comic_hint_display_mode(900, 900) == "full"
    assert comic_hint_display_mode(300, 900) == "elide"
    assert comic_hint_display_mode(299, 900) == "hide"
    assert comic_hint_display_mode(150, 240) == "elide"
    assert comic_hint_display_mode(100, 240) == "hide"
    assert comic_hint_display_mode(0, 0) == "full"


@pytest.mark.parametrize("webtoon", [False, True], ids=["paged", "webtoon"])
@pytest.mark.parametrize("theme", ["default", "dark"])
@pytest.mark.parametrize("language", ["zh_CN", "en", "ja"])
@pytest.mark.parametrize("size", [(880, 620), (959, 640), (960, 640), (1024, 640)])
def test_comic_hint_matrix_zero_unfiltered_findings(
    qapp, tmp_path, webtoon: bool, theme: str, language: str, size: tuple[int, int]
) -> None:
    apply_app_style(qapp, theme)
    context = _context(tmp_path, f"rv32-{theme}-{webtoon}-{language}-{size[0]}-home")
    context.translator.set_language(language)
    path = _six_page_cbz(tmp_path, f"rv32-{language}.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=size[0], height=size[1])
    label = f"RV-32 [{theme}/{language}/{'webtoon' if webtoon else 'paged'}/{size[0]}x{size[1]}]"
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._immersive_button.setChecked(False)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        if webtoon:
            dialog._set_comic_webtoon(True)
            qapp.processEvents()
            _wait_webtoon_ready(dialog, qapp)
            _wait_webtoon_page(dialog, qapp, 0)
        _pump(qapp, 0.06)

        hint = dialog._comic_hint_label
        expected = context.translator.tr("reader.hint_webtoon" if webtoon else "reader.hint")
        assert isinstance(hint, ElidedLabel), f"{label}: expected ElidedLabel"
        assert hint.wordWrap() is False
        assert hint.text() == expected
        findings = audit_layout(dialog)
        assert findings == [], format_findings(label, findings)

        if hint.isVisible():
            painted = QLabel.text(hint)
            assert hint.toolTip() == expected, f"{label}: tooltip must expose full text"
            assert hint.accessibleDescription() == expected, label
            assert text_width(painted, hint.font()) <= hint.contentsRect().width() + 1, label
            assert (
                hint.geometry().left() >= 0
                and hint.geometry().right() <= dialog._comic_controls.width()
            )
    finally:
        _dispose(dialog, qapp)
        context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default")


@pytest.mark.parametrize(
    ("language", "size"),
    [("en", (960, 640)), ("ja", (880, 620))],
    ids=["en-webtoon-960x640", "ja-webtoon-880x620"],
)
def test_comic_hint_elides_right_with_full_access_and_no_oscillation(
    qapp, tmp_path, language: str, size: tuple[int, int]
) -> None:
    apply_app_style(qapp, "default")
    context = _context(tmp_path, f"rv32-elide-{language}-home")
    context.translator.set_language(language)
    path = _six_page_cbz(tmp_path, f"rv32-elide-{language}.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=size[0], height=size[1])
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._immersive_button.setChecked(False)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        _pump(qapp, 0.06)

        hint = dialog._comic_hint_label
        full_text = context.translator.tr("reader.hint_webtoon")
        assert isinstance(hint, ElidedLabel)
        assert hint.isVisible() is True
        painted = QLabel.text(hint)
        assert painted.endswith("…"), (language, size, painted)
        assert painted != full_text
        assert full_text.startswith(painted[:-1]), (full_text, painted)
        assert hint.text() == full_text
        assert hint.toolTip() == full_text
        assert hint.accessibleDescription() == full_text
        assert not hint.wordWrap()
        assert audit_layout(dialog) == [], format_findings("elide", audit_layout(dialog))

        snapshots = set()
        for _ in range(6):
            _pump(qapp, 0.05)
            snapshots.add((hint.isVisible(), QLabel.text(hint), hint.width()))
        assert len(snapshots) == 1, (language, snapshots)

        dialog.resize(1180, 760)
        qapp.processEvents()
        _pump(qapp, 0.08)
        assert hint.isVisible() is True
        assert QLabel.text(hint) == full_text
        assert audit_layout(dialog) == [], format_findings("restored-wide", audit_layout(dialog))

        dialog.resize(size[0], size[1])
        qapp.processEvents()
        _pump(qapp, 0.08)
        assert hint.isVisible() is True
        assert QLabel.text(hint).endswith("…")
        assert audit_layout(dialog) == [], format_findings("narrow-again", audit_layout(dialog))
    finally:
        _dispose(dialog, qapp)
        context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default")


@pytest.mark.parametrize("language", ["zh_CN", "en"])
def test_comic_hint_hides_when_remaining_too_narrow_and_recovers(
    qapp, tmp_path, language: str
) -> None:
    context = _context(tmp_path, f"rv32-hide-{language}-home")
    context.translator.set_language(language)
    path = _six_page_cbz(tmp_path, f"rv32-hide-{language}.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=760)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._immersive_button.setChecked(False)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        _pump(qapp, 0.06)

        hint = dialog._comic_hint_label
        full_text = context.translator.tr("reader.hint")
        assert hint.isVisible() is True
        counter = dialog._page_counter_label
        extra = max(0, int(_remaining_hint_width(dialog)) - 40)
        counter.setMinimumWidth(counter.minimumWidth() + extra)
        dialog._update_comic_hint_visibility()
        dialog._comic_controls.layout().activate()
        _pump(qapp, 0.06)
        assert hint.isVisible() is False
        assert audit_layout(dialog) == [], format_findings("hidden", audit_layout(dialog))

        counter.setMinimumWidth(96)
        dialog._update_comic_hint_visibility()
        dialog._comic_controls.layout().activate()
        _pump(qapp, 0.06)
        assert hint.isVisible() is True
        assert QLabel.text(hint) == full_text
        assert hint.toolTip() == full_text
        assert hint.accessibleDescription() == full_text

        dialog._immersive_button.setChecked(True)
        qapp.processEvents()
        _pump(qapp, 0.05)
        assert hint.isVisible() is False
    finally:
        _dispose(dialog, qapp)
        context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default")
