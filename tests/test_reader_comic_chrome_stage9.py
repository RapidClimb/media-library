"""Stage 9B reader chrome regressions: standard controls docking, comic menu and hint."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_reader_dialog import (
    _context,
    _dispose,
    _image_bytes,
    _show,
    _wait_comic_loaded,
    _wait_webtoon_page,
    _wait_webtoon_ready,
    _write_cbz,
)
from ui_layout_audit import audit_layout, format_findings

from media_library.ui.reader_dialog import ReaderDialog


def _pump(qapp, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    qapp.processEvents()


def _six_page_cbz(tmp_path, name: str):
    pages = {
        f"page{i:02d}.png": _image_bytes(
            ((i * 37) % 180 + 30, (i * 53) % 180 + 30, (i * 71) % 180 + 30)
        )
        for i in range(1, 7)
    }
    return _write_cbz(tmp_path / name, pages=pages)


def _non_hint_findings(dialog, findings):
    # 960x640 en Webtoon hint clipping is RV-32 (fixed in 9B-6, unfiltered test there).
    # 9B-4 only ignores label-clipped on the hint label itself; every other finding fails.
    hint_id = dialog._comic_hint_label.objectName()
    return [f for f in findings if not (f.kind == "label-clipped" and hint_id in f.widget)]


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
            findings = _non_hint_findings(dialog, audit_layout(dialog))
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
