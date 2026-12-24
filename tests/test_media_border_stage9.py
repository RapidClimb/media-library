"""Stage 9C RV-34: 1px rule border on actual drawn image target rects."""

from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from test_reader_dialog import (
    _context,
    _dispose,
    _image_bytes,
    _show,
    _wait_comic_loaded,
    _write_cbz,
)

from media_library.ui.endfield import token_color
from media_library.ui.image_canvas import ImageViewCanvas
from media_library.ui.paint_kit import widget_theme, widget_token
from media_library.ui.reader_comic_webtoon import ComicWebtoonCanvas
from media_library.ui.reader_dialog import ReaderDialog
from media_library.ui.theme import apply_app_style

WHITE_RGB = (255, 255, 255)


def _rgb(color: QColor) -> tuple[int, int, int]:
    return color.red(), color.green(), color.blue()


def _px(qimage: QImage, x: int, y: int) -> tuple[int, int, int]:
    return _rgb(qimage.pixelColor(x, y))


def _close(qapp: QApplication, widget) -> None:
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def test_image_view_canvas_rule_border_pixels_and_bordered_toggle(
    qapp: QApplication,
) -> None:
    apply_app_style(qapp, "default", "zh_CN")
    canvas = ImageViewCanvas()
    try:
        image = QImage(300, 200, QImage.Format.Format_RGB32)
        image.fill(QColor(*WHITE_RGB))
        canvas.set_image(image)
        canvas.resize(500, 400)
        canvas.set_actual_size()
        canvas.show()
        qapp.processEvents()

        rule = _rgb(widget_token(canvas, "rule"))
        # 300x200 image at 100% inside 500x400 canvas -> exact integer rect x=100..399, y=100..299.
        shot = canvas.grab().toImage()
        for point in ((100, 150), (399, 150), (250, 100), (250, 299)):
            assert _px(shot, *point) == rule, (
                f"border pixel {point} is {_px(shot, *point)} != {rule}"
            )
        for point in ((101, 101), (250, 200), (398, 298), (100 + 1, 200), (399 - 1, 200)):
            assert _px(shot, *point) == WHITE_RGB
        for point in ((99, 150), (400, 150), (250, 99), (250, 300)):
            assert _px(shot, *point) != rule, f"outside target {point} also got border color"

        # Opt-out API for future N-10 overlay compare mode.
        assert canvas.bordered is True
        canvas.set_bordered(False)
        qapp.processEvents()
        assert canvas.bordered is False
        unbordered = canvas.grab().toImage()
        for point in ((100, 150), (399, 150), (250, 100), (250, 299)):
            assert _px(unbordered, *point) == WHITE_RGB
        canvas.set_bordered(True)
        qapp.processEvents()
        assert _px(canvas.grab().toImage(), 100, 150) == rule
    finally:
        _close(qapp, canvas)
        apply_app_style(qapp, "default", "zh_CN")


def test_image_view_canvas_border_follows_theme_switch(qapp: QApplication) -> None:
    apply_app_style(qapp, "default", "zh_CN")
    canvas = ImageViewCanvas()
    try:
        image = QImage(300, 200, QImage.Format.Format_RGB32)
        image.fill(QColor(*WHITE_RGB))
        canvas.set_image(image)
        canvas.resize(500, 400)
        canvas.set_actual_size()
        canvas.show()
        qapp.processEvents()

        default_rule = _rgb(widget_token(canvas, "rule"))
        assert _px(canvas.grab().toImage(), 100, 150) == default_rule

        apply_app_style(qapp, "dark", "zh_CN")
        canvas.update()
        qapp.processEvents()
        dark_rule = _rgb(widget_token(canvas, "rule"))
        assert dark_rule != default_rule
        dark_shot = canvas.grab().toImage()
        assert _px(dark_shot, 100, 150) == dark_rule
        assert _px(dark_shot, 399, 150) == dark_rule
        assert _px(dark_shot, 101, 101) == WHITE_RGB

        # Forced window-level theme property also wins via widget_theme.
        canvas.setProperty("endfieldTheme", "default")
        canvas.update()
        qapp.processEvents()
        assert widget_theme(canvas) == "default"
        assert _px(canvas.grab().toImage(), 100, 150) == default_rule
    finally:
        _close(qapp, canvas)
        apply_app_style(qapp, "default", "zh_CN")


def test_webtoon_canvas_border_on_target_rect_not_full_slot(qapp: QApplication) -> None:
    apply_app_style(qapp, "default", "zh_CN")
    canvas = ComicWebtoonCanvas()
    try:
        canvas.configure([870], [600])
        canvas.resize(870, 600)
        image = QImage(300, 400, QImage.Format.Format_RGB32)
        image.fill(QColor(*WHITE_RGB))
        canvas.set_image(0, image)
        canvas.show()
        qapp.processEvents()

        target = canvas.target_rect(0)
        slot = canvas.page_rect(0)
        assert target.width() == 450 and slot.width() == 870, (
            f"expected narrow 450px target in 870px slot, got target={target} slot={slot}"
        )
        left = int(target.left() + 0.5)
        right = left + int(round(target.width())) - 1
        mid_y = int(target.top() + target.height() / 2)

        rule = _rgb(widget_token(canvas, "rule"))
        paper = _rgb(QColor(token_color("paper", widget_theme(canvas))))
        shot = canvas.grab().toImage()
        assert _px(shot, left, mid_y) == rule, (
            f"left target edge ({left}) is {_px(shot, left, mid_y)}"
        )
        assert _px(shot, right, mid_y) == rule, (
            f"right target edge ({right}) is {_px(shot, right, mid_y)}"
        )
        assert _px(shot, left + 1, mid_y) == WHITE_RGB
        assert _px(shot, right - 1, mid_y) == WHITE_RGB
        # Slot left/right borders far outside the narrow page stay plain paper.
        for x in (0, 1, 2, slot.width() - 3, slot.width() - 2, slot.width() - 1):
            assert _px(shot, x, mid_y) != rule, f"slot edge x={x} got rule border outside target"
            assert _px(shot, x, mid_y) == paper, f"slot edge x={x} background changed"
    finally:
        _close(qapp, canvas)
        apply_app_style(qapp, "default", "zh_CN")


def test_paged_reader_page_label_border_keeps_pixmap_contract(qapp: QApplication, tmp_path) -> None:
    pages = {f"p{i}.png": _image_bytes((255, 255, 255), size=(600, 900)) for i in range(1, 4)}
    for theme in ("default", "dark"):
        apply_app_style(qapp, theme, "zh_CN")
        context = _context(tmp_path, f"rv34-paged-{theme}")
        cbz = _write_cbz(tmp_path / f"white-{theme}.cbz", pages=pages)
        dialog: ReaderDialog | None = None
        try:
            dialog = _show(ReaderDialog(context, cbz), qapp, width=1000, height=800)
            _wait_comic_loaded(dialog, qapp)
            dialog._immersive_button.setChecked(False)
            qapp.processEvents()
            _wait_comic_loaded(dialog, qapp)
            label = dialog._page_label
            qapp.processEvents()
            pm = label.pixmap()
            assert pm is not None and not pm.isNull()
            expected_size = pm.size()
            expected_color = pm.toImage().pixelColor(pm.width() // 2, pm.height() // 2)

            shot = dialog.grab().toImage()
            top_left = label.mapTo(dialog, QPoint(0, 0))
            x0, y0 = top_left.x(), top_left.y()
            w, h = label.width(), label.height()
            rule = _rgb(widget_token(label, "rule"))
            mid_y = y0 + h // 2
            mid_x = x0 + w // 2
            assert x0 >= 3 and y0 >= 3, (
                f"label origin ({x0},{y0}) too close to window edge to sample"
            )

            for point in ((x0, mid_y), (x0 + w - 1, mid_y), (mid_x, y0), (mid_x, y0 + h - 1)):
                assert _px(shot, *point) == rule, f"{theme} border {point} got {_px(shot, *point)}"
            for point in ((x0 + 1, y0 + 1), (mid_x, mid_y), (x0 + w - 2, y0 + h - 2)):
                assert _px(shot, *point) == WHITE_RGB
            assert _px(shot, x0 - 3, mid_y) != rule
            assert _px(shot, x0 + w + 2, mid_y) != rule

            # Pixmap pixel content and geometry contract stay untouched.
            after_pm = label.pixmap()
            assert after_pm.size() == expected_size
            assert (
                after_pm.toImage().pixelColor(pm.width() // 2, pm.height() // 2) == expected_color
            )
        finally:
            if dialog is not None:
                _dispose(dialog, qapp)
            apply_app_style(qapp, "default", "zh_CN")
