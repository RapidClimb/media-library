"""Stage 9C image canvas / viewer regressions: minimum size fit and rule border."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from ui_layout_audit import audit_layout, format_findings

from media_library.app import bootstrap
from media_library.media_files import MediaFile
from media_library.ui.image_canvas import ImageViewCanvas
from media_library.ui.image_viewer import ImageViewerDialog
from media_library.ui.theme import apply_app_style

RED_PIXEL_RGB = (210, 24, 24)


@pytest.fixture(scope="module")
def viewer_context(tmp_path_factory: pytest.TempPathFactory):
    home = tmp_path_factory.mktemp("viewer_stage9_home")
    context = bootstrap(home, console_log=False)
    yield context


def _make_solid_image(path: Path, width: int, height: int, rgb: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(*rgb))
    assert image.save(str(path), "PNG")


def _show_viewer_at_size(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    context,
    files: list[MediaFile],
    width: int,
    height: int,
) -> ImageViewerDialog:
    # Offscreen platform reports an 800x800 virtual screen and fit_dialog_to_screen
    # clamps width to ~748; pin exact window sizes as on a desktop display.
    monkeypatch.setattr(
        "media_library.ui.image_viewer.fit_dialog_to_screen",
        lambda *args, **kwargs: False,
    )
    dialog = ImageViewerDialog(context, None, files, title="stage9-viewer")
    dialog.resize(width, height)
    dialog.show()
    qapp.processEvents()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._decode_inflight == 0 and dialog._canvas.has_image:
            qapp.processEvents()
            break
        time.sleep(0.005)
    else:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
        raise AssertionError("image viewer did not finish decoding in time")
    return dialog


def _red_bounds_in_stage(
    dialog: ImageViewerDialog, tmp_path: Path, tag: str
) -> tuple[int, int, int, int]:
    shot_path = tmp_path / f"{tag}-stage.png"
    pixmap = dialog._stage.grab()
    assert pixmap.save(str(shot_path), "PNG")
    with Image.open(shot_path) as pil:
        rgb = pil.convert("RGB")
        w, h = rgb.size
        px = rgb.load()
        min_x, min_y, max_x, max_y = w, h, -1, -1
        for y in range(h):
            for x in range(w):
                r, g, b = px[x, y][:3]
                if r > 150 and g < 80 and b < 80:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    if y > max_y:
                        max_y = y
        return min_x, min_y, max_x, max_y


def _assert_fit_margins_and_audit(dialog: ImageViewerDialog, tmp_path: Path, tag: str) -> None:
    stage = dialog._stage
    canvas = dialog._canvas
    bar = dialog._bottom_bar
    assert dialog._canvas.has_image, "expected decoded image on canvas"
    assert canvas.y() == 0 and canvas.height() <= stage.height(), (
        f"canvas geometry {canvas.geometry().getRect()} exceeds stage {stage.geometry().getRect()}"
    )
    assert bar.y() >= stage.y() + stage.height(), (
        f"bottom bar y={bar.y()} overlaps stage bottom={stage.y() + stage.height()}"
    )
    findings = audit_layout(dialog)
    assert findings == [], format_findings(tag, findings)

    min_x, min_y, max_x, max_y = _red_bounds_in_stage(dialog, tmp_path, tag)
    assert max_x >= min_x and max_y >= min_y, "no red image pixels found in stage grab"
    pad = ImageViewCanvas.FIT_PADDING
    top_margin = min_y
    bottom_margin = stage.height() - 1 - max_y
    left_margin = min_x
    right_margin = stage.width() - 1 - max_x
    assert top_margin >= pad - 1 and bottom_margin >= pad - 1, (
        f"vertical margins clipped: top={top_margin}, bottom={bottom_margin}, pad={pad}"
    )
    assert abs(top_margin - bottom_margin) <= 2, (
        f"vertical margins asymmetric: top={top_margin}, bottom={bottom_margin}"
    )
    assert left_margin >= pad - 1 and right_margin >= pad - 1, (
        f"horizontal margins clipped: left={left_margin}, right={right_margin}"
    )
    assert abs(left_margin - right_margin) <= 2, (
        f"horizontal margins asymmetric: left={left_margin}, right={right_margin}"
    )


def test_canvas_component_minimum_fits_small_compare_cells(
    qapp: QApplication, tmp_path: Path
) -> None:
    apply_app_style(qapp, "default", "zh_CN")
    canvas = ImageViewCanvas()
    try:
        assert canvas.minimumWidth() <= 160 and canvas.minimumHeight() <= 120, (
            f"canvas minimum {canvas.minimumSize().width()}x{canvas.minimumSize().height()} "
            "still prevents narrow N-10 compare cells"
        )
        image = QImage(400, 300, QImage.Format.Format_RGB32)
        image.fill(QColor(*RED_PIXEL_RGB))
        canvas.set_image(image)
        canvas.resize(220, 150)
        canvas.show()
        qapp.processEvents()
        assert audit_layout(canvas) == [], format_findings("compare-cell", audit_layout(canvas))
    finally:
        canvas.close()
        canvas.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("theme", ["default", "dark"])
@pytest.mark.parametrize("language", ["zh_CN", "en", "ja"])
@pytest.mark.parametrize("size", [(640, 420), (800, 480), (1120, 680), (1280, 800)])
def test_viewer_fit_margins_and_audit_across_sizes_languages_themes(
    qapp: QApplication,
    viewer_context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    size: tuple[int, int],
    language: str,
    theme: str,
) -> None:
    apply_app_style(qapp, theme, language)
    viewer_context.translator.set_language(language)
    src = tmp_path / "landscape1200x700.png"
    _make_solid_image(src, 1200, 700, RED_PIXEL_RGB)
    files = [MediaFile(path=src, relative_path=src.name)]
    dialog = None
    try:
        dialog = _show_viewer_at_size(qapp, monkeypatch, viewer_context, files, *size)
        assert dialog.size() == QSize(*size), f"window size {dialog.size()} != {size}"
        assert (dialog.minimumWidth(), dialog.minimumHeight()) == (640, 420)
        _assert_fit_margins_and_audit(
            dialog, tmp_path, f"rv33-{theme}-{language}-{size[0]}x{size[1]}"
        )
    finally:
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()
        viewer_context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default", "zh_CN")


@pytest.mark.parametrize("theme", ["default", "dark"])
@pytest.mark.parametrize("language", ["zh_CN", "en", "ja"])
def test_viewer_minimum_window_tall_image_keeps_vertical_margins(
    qapp: QApplication,
    viewer_context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    language: str,
    theme: str,
) -> None:
    apply_app_style(qapp, theme, language)
    viewer_context.translator.set_language(language)
    src = tmp_path / "tall300x1600.png"
    _make_solid_image(src, 300, 1600, RED_PIXEL_RGB)
    files = [MediaFile(path=src, relative_path=src.name)]
    dialog = None
    try:
        dialog = _show_viewer_at_size(qapp, monkeypatch, viewer_context, files, 640, 420)
        _assert_fit_margins_and_audit(dialog, tmp_path, f"rv33-tall-{theme}-{language}")
        # Manual zoom out + fit reset also keep full margins and bottom-bar clearance.
        dialog.zoom_out()
        dialog.zoom_to_fit()
        qapp.processEvents()
        _assert_fit_margins_and_audit(dialog, tmp_path, f"rv33-tall-fit-reset-{theme}-{language}")
    finally:
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()
        viewer_context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default", "zh_CN")
