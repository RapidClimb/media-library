"""Painter-level checks for the reusable viewer icon set."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from media_library.ui.paint_kit import widget_token
from media_library.ui.viewer_icons import (
    ICON_CHEVRON_LEFT,
    ICON_CHEVRON_RIGHT,
    ICON_CLOSE,
    ICON_EXIT_FULLSCREEN,
    ICON_FIT,
    ICON_FULLSCREEN,
    ICON_ZOOM_IN,
    ICON_ZOOM_OUT,
    ViewerIconButton,
    draw_viewer_icon,
)

ALL_ICONS = (
    ICON_CHEVRON_LEFT,
    ICON_CHEVRON_RIGHT,
    ICON_CLOSE,
    ICON_FULLSCREEN,
    ICON_EXIT_FULLSCREEN,
    ICON_ZOOM_IN,
    ICON_ZOOM_OUT,
    ICON_FIT,
)


@pytest.mark.parametrize("name", ALL_ICONS)
def test_every_viewer_icon_paints_visible_pixels(qapp, name: str) -> None:
    image = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    try:
        draw_viewer_icon(painter, name, QRectF(12, 12, 24, 24), QColor("#161616"))
    finally:
        painter.end()
    painted = sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    )
    assert painted >= 20


def test_icon_button_pressed_state_wins_over_hover(qapp) -> None:
    host = QWidget()
    host.resize(120, 120)
    button = ViewerIconButton(ICON_CLOSE, "关闭", host)
    button.move(20, 20)
    host.show()
    qapp.processEvents()
    try:
        # Offscreen QTest mouse moves can lose hover when another top-level
        # window is still active after earlier UI tests; set the same Qt hover
        # attribute directly so this paint-precedence check stays deterministic.
        button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
        qapp.processEvents()
        QTest.mousePress(button, Qt.MouseButton.LeftButton, pos=QPoint(21, 21))
        qapp.processEvents()
        assert button.isDown() is True
        assert button.underMouse() is True
        image = button.grab().toImage()
        # A pressed button keeps its dark pressed fill even while hovered.
        assert image.pixelColor(10, 10) == widget_token(button, "ink")
    finally:
        QTest.mouseRelease(button, Qt.MouseButton.LeftButton, pos=QPoint(21, 21))
        host.close()
        host.deleteLater()
        qapp.processEvents()
