"""N-10 multi-image compare view: modes, sync and cleanup."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from image_compare_helpers import (
    BLUE,
    GRAY,
    GREEN,
    RED,
    _canvas_pixel,
    _canvas_point,
    _close,
    _diff_source,
    _drag_canvas,
    _files,
    _is_blue,
    _is_bright,
    _is_dark,
    _is_green,
    _is_red,
    _quadrants,
    _show_dialog,
    _solid,
    _stage_pixel,
)
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from media_library.app import bootstrap
from media_library.ui import image_compare_parts, image_compare_state
from media_library.ui.image_compare import (
    MODE_DIFF,
    MODE_OVERLAY,
    MODE_SIDE,
    ImageCompareDialog,
)


@pytest.fixture(scope="module")
def compare_context(tmp_path_factory: pytest.TempPathFactory):
    home = tmp_path_factory.mktemp("compare_n10_home")
    home.mkdir(parents=True, exist_ok=True)
    context = bootstrap(home, console_log=False)
    yield context
    context.translator.set_language("zh_CN")


# ------------------------------------------------------------------ pure image helpers
def test_difference_image_marks_changed_pixels_and_normalizes_sizes() -> None:
    reference = QImage(80, 60, QImage.Format.Format_RGB32)
    reference.fill(QColor(*GRAY))
    target = QImage(80, 60, QImage.Format.Format_RGB32)
    target.fill(QColor(*GRAY))
    for image, corner in ((reference, (220, 40, 40)), (target, (40, 40, 220))):
        painter = QPainter(image)
        painter.fillRect(0, 0, 25, 20, QColor(*corner))
        painter.end()

    diff = image_compare_parts.difference_image(reference, target)
    assert diff.size() == reference.size()
    bright = diff.pixelColor(10, 10)
    assert max(bright.red(), bright.green(), bright.blue()) >= 150
    assert bright.alpha() == 255
    unchanged = diff.pixelColor(60, 45)
    assert _is_dark((unchanged.red(), unchanged.green(), unchanged.blue()))

    same = image_compare_parts.difference_image(reference, reference)
    for point in ((10, 10), (60, 45)):
        color = same.pixelColor(*point)
        assert _is_dark((color.red(), color.green(), color.blue()))

    smaller = QImage(40, 30, QImage.Format.Format_RGB32)
    smaller.fill(QColor(*GRAY))
    scaled = image_compare_parts.difference_image(reference, smaller)
    assert scaled.size() == reference.size()
    corner = scaled.pixelColor(60, 45)
    assert _is_dark((corner.red(), corner.green(), corner.blue()))
    grown = image_compare_parts.scaled_to_reference(smaller, 80, 60)
    assert grown.size() == reference.size()
    assert image_compare_parts.scaled_to_reference(smaller, 40, 30).size() == smaller.size()


def test_compare_dialog_requires_two_to_four_images(compare_context) -> None:
    path = Path("only.png")
    for files in ([], _files(path), _files(path, path, path, path, path)):
        with pytest.raises(ValueError):
            ImageCompareDialog(compare_context, files)


# ------------------------------------------------------------------ side / overlay / diff
def test_side_by_side_captions_and_synchronized_zoom_pan(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _quadrants(tmp_path / "first_scene.png")
    second = _quadrants(tmp_path / "second_scene.png")
    dialog = _show_dialog(qapp, monkeypatch, compare_context, _files(first, second))
    try:
        assert dialog.mode == MODE_SIDE
        cells = dialog._side_cells
        assert len(cells) == 2
        assert cells[0].name_label.text() == "first_scene.png"
        assert cells[1].name_label.text() == "second_scene.png"
        assert cells[0].meta_label.text() == "240×160"
        assert str(first) in cells[0].name_label.toolTip()
        assert "first_scene.png" in cells[0].canvas.accessibleName()
        assert "240×160" in cells[0].canvas.accessibleName()
        assert all(cell.canvas.bordered for cell in cells)

        left, right = cells[0].canvas, cells[1].canvas
        assert left.has_image and right.has_image
        assert _is_red(_canvas_pixel(left, 0.25, 0.25))
        assert _is_green(_canvas_pixel(left, 0.75, 0.25))
        assert _is_blue(_canvas_pixel(left, 0.25, 0.75))
        assert abs(left.zoom - right.zoom) < 1e-9
        assert left.fit_mode and right.fit_mode

        fit_zoom = left.zoom
        dialog._zoom_in_button.click()
        qapp.processEvents()
        assert left.zoom > fit_zoom
        assert abs(left.zoom - right.zoom) < 1e-9
        assert not left.fit_mode and not right.fit_mode
        assert "%" in dialog._zoom_label.text()

        while not left.can_pan or left._image_size.height() * left.zoom <= left.height() + 0.5:
            left.zoom_in()
            qapp.processEvents()
        _drag_canvas(left, 36.0, 22.0)
        qapp.processEvents()
        assert abs(left.offset.x()) > 1.0 and abs(left.offset.y()) > 1.0
        assert abs(left.offset.x() - right.offset.x()) < 1e-6
        assert abs(left.offset.y() - right.offset.y()) < 1e-6

        QTest.keyClick(dialog, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert left.fit_mode and right.fit_mode
        assert left.offset == QPointF(0.0, 0.0) and right.offset == QPointF(0.0, 0.0)
        QTest.keyClick(dialog, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert abs(left.zoom - 1.0) < 1e-9 and abs(right.zoom - 1.0) < 1e-9
    finally:
        _close(qapp, dialog)


def test_overlay_slider_divider_and_target_switching(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    red = _solid(tmp_path / "red.png", RED)
    green = _solid(tmp_path / "green.png", GREEN)
    blue = _solid(tmp_path / "blue.png", BLUE)
    dialog = _show_dialog(qapp, monkeypatch, compare_context, _files(red, green, blue))
    try:
        QTest.keyClick(dialog, Qt.Key.Key_2)
        qapp.processEvents()
        assert dialog.mode == MODE_OVERLAY
        assert dialog._mode_buttons[MODE_OVERLAY].isChecked()
        stage = dialog._overlay_stage
        assert stage.isVisible()
        back, front = stage.back_canvas, stage.front_canvas
        assert back.has_image and front.has_image
        assert not back.bordered and not front.bordered
        assert dialog._info_row.isVisible()
        assert "red.png" in dialog._reference_label.text()
        assert "240×160" in dialog._reference_label.text()
        assert "green.png" in dialog._target_label.text()
        assert "B（2/3）" in dialog._target_label.text()

        left_px, right_px = 0.25, 0.75
        width = stage.width()
        center_y = stage.height() // 2
        ratio = dialog.divider_ratio
        assert 0.45 <= ratio <= 0.55
        divider_x = int(round(ratio * width))
        assert _is_red(_stage_pixel(stage, divider_x - 24, center_y))
        assert _is_green(_stage_pixel(stage, divider_x + 24, center_y))
        assert int(left_px * width) < divider_x < int(right_px * width)

        dialog.set_divider_ratio(0.3)
        qapp.processEvents()
        divider_x = int(round(dialog.divider_ratio * width))
        assert abs(dialog.divider_ratio - 0.3) < 1e-9
        assert _is_red(_stage_pixel(stage, divider_x - 24, center_y))
        assert _is_green(_stage_pixel(stage, divider_x + 24, center_y))

        QTest.keyClick(dialog, Qt.Key.Key_BracketRight)
        qapp.processEvents()
        assert dialog.divider_ratio > 0.3 + 0.02
        QTest.keyClick(dialog, Qt.Key.Key_BracketLeft)
        qapp.processEvents()
        assert abs(dialog.divider_ratio - 0.3) < 0.02

        divider = stage.divider
        start = QPointF(divider.width() / 2.0, divider.height() / 2.0)
        end = QPointF(start.x() + 40.0, start.y())
        QApplication.sendEvent(
            divider,
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                start,
                start,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        QApplication.sendEvent(
            divider,
            QMouseEvent(
                QEvent.Type.MouseMove,
                end,
                end,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        QApplication.sendEvent(
            divider,
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                end,
                end,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        qapp.processEvents()
        assert dialog.divider_ratio > 0.33

        assert dialog._target_next_button.isEnabled()
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert "blue.png" in dialog._target_label.text()
        assert "B（3/3）" in dialog._target_label.text()
        divider_x = int(round(dialog.divider_ratio * width))
        assert _is_blue(_stage_pixel(stage, divider_x + 24, center_y))
        assert _is_red(_stage_pixel(stage, divider_x - 24, center_y))

        dialog._target_prev_button.click()
        qapp.processEvents()
        assert "green.png" in dialog._target_label.text()
        divider_x = int(round(dialog.divider_ratio * width))
        assert _is_green(_stage_pixel(stage, divider_x + 24, center_y))
    finally:
        _close(qapp, dialog)


def test_difference_mode_renders_pixel_diff_and_mode_shortcuts(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_a = _diff_source(tmp_path / "source_a.png", (220, 40, 40))
    source_b = _diff_source(tmp_path / "source_b.png", (40, 40, 220))
    source_c = _diff_source(tmp_path / "source_c.png", (220, 40, 40), (220, 220, 220))
    dialog = _show_dialog(qapp, monkeypatch, compare_context, _files(source_a, source_b, source_c))
    try:
        QTest.keyClick(dialog, Qt.Key.Key_3)
        qapp.processEvents()
        assert dialog.mode == MODE_DIFF
        assert dialog._mode_buttons[MODE_DIFF].isChecked()
        canvas = dialog._diff_canvas
        assert canvas.isVisible() and canvas.has_image
        assert canvas.bordered
        assert "source_a.png" in dialog._reference_label.text()
        assert "source_b.png" in dialog._target_label.text()
        assert "240×160" in dialog._target_label.text()
        assert _is_bright(_canvas_pixel(canvas, 0.25, 0.25))
        assert _is_dark(_canvas_pixel(canvas, 0.75, 0.75))

        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert "source_c.png" in dialog._target_label.text()
        assert _is_dark(_canvas_pixel(canvas, 0.25, 0.25))
        assert _is_bright(_canvas_pixel(canvas, 0.75, 0.75))

        QTest.keyClick(dialog, Qt.Key.Key_1)
        qapp.processEvents()
        assert dialog.mode == MODE_SIDE
        assert dialog._stack.currentWidget() is dialog._side_page
        assert not dialog._info_row.isVisible()
        QTest.keyClick(dialog, Qt.Key.Key_2)
        qapp.processEvents()
        assert dialog.mode == MODE_OVERLAY
        assert dialog._stack.currentWidget() is dialog._overlay_page
        assert dialog._info_row.isVisible()
    finally:
        _close(qapp, dialog)


def test_three_and_four_image_grid_geometry(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = [_quadrants(tmp_path / f"pic{i}.png", (200, 120)) for i in range(1, 5)]
    dialog = _show_dialog(
        qapp, monkeypatch, compare_context, _files(paths[0], paths[1], paths[2]), size=(1120, 760)
    )
    try:
        cells = dialog._side_cells
        assert len(cells) == 3
        geos = [cell.geometry() for cell in cells]
        assert geos[0].y() == geos[1].y() == geos[2].y()
        assert geos[0].x() < geos[1].x() < geos[2].x()
        assert all(cell.canvas.has_image for cell in cells)
    finally:
        _close(qapp, dialog)

    dialog = _show_dialog(qapp, monkeypatch, compare_context, _files(*paths), size=(1120, 760))
    try:
        cells = dialog._side_cells
        assert len(cells) == 4
        geos = [cell.geometry() for cell in cells]
        assert geos[0].y() == geos[1].y()
        assert geos[2].y() == geos[3].y()
        assert geos[0].y() < geos[2].y()
        assert geos[0].x() == geos[2].x()
        assert geos[1].x() == geos[3].x()
        assert geos[0].x() < geos[1].x()
        widths = [geo.width() for geo in geos]
        heights = [geo.height() for geo in geos]
        # QGridLayout distributes an odd number of pixels between equal-stretch rows
        # with a one-pixel rounding difference; no visibly uneven grid is accepted.
        assert max(widths) - min(widths) <= 1
        assert max(heights) - min(heights) <= 1
        assert all(cell.name_label.text().startswith("pic") for cell in cells)
    finally:
        _close(qapp, dialog)


def test_zoom_keeps_edges_crisp_on_quadrant_image(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _quadrants(tmp_path / "crisp.png")
    dialog = _show_dialog(qapp, monkeypatch, compare_context, _files(path, path))
    try:
        canvas = dialog._side_cells[0].canvas
        canvas.apply_view(2.0, QPointF(0.0, 0.0), fit_mode=False)
        qapp.processEvents()
        image = canvas.grab().toImage()
        x0, y = _canvas_point(canvas, 0.0, 0.25)
        x1, _ = _canvas_point(canvas, 1.0, 0.25)
        row = [image.pixelColor(x, y) for x in range(max(0, x0), min(image.width(), x1))]
        crop = row[len(row) // 4 : len(row) * 3 // 4]
        reds = sum(1 for c in crop if c.red() > 180 and c.green() < 80 and c.blue() < 80)
        greens = sum(1 for c in crop if c.green() > 140 and c.red() < 90)
        blended = sum(
            1
            for c in crop
            if not (c.red() > 180 and c.green() < 80 and c.blue() < 80)
            and not (c.green() > 140 and c.red() < 90)
        )
        assert reds > 20 and greens > 20
        assert blended <= 4, f"zoomed edge spread over {blended} blended pixels"
    finally:
        _close(qapp, dialog)


def test_close_cancels_pending_decode(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = [_solid(tmp_path / f"slow{i}.png", RED) for i in range(1, 5)]
    started = threading.Event()
    release = threading.Event()
    calls: list[Path] = []
    real_load = image_compare_state.load_qimage

    def slow_load(path: Path) -> QImage:
        calls.append(Path(path))
        started.set()
        release.wait(5.0)
        return real_load(path)

    monkeypatch.setattr(image_compare_state, "load_qimage", slow_load)
    monkeypatch.setattr(
        "media_library.ui.image_compare.fit_dialog_to_screen", lambda *args, **kwargs: False
    )
    dialog = ImageCompareDialog(compare_context, _files(*paths))
    dialog.show()
    qapp.processEvents()
    try:
        assert started.wait(2.0)
        dialog.close()
        qapp.processEvents()
        assert dialog._shut_down is True
        assert dialog._decode_token is None
        assert dialog._decode_inflight == 0
        release.set()
        deadline = time.monotonic() + 3.0
        while dialog._decode_pool.activeThreadCount() > 0 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        assert dialog._decode_pool.activeThreadCount() == 0
        assert dialog._images == {}
        assert all(not cell.canvas.has_image for cell in dialog._side_cells)
        assert len(calls) >= 1
    finally:
        release.set()
        _close(qapp, dialog)
