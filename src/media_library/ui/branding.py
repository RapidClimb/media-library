"""Programmatically drawn brand mark and application icon."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

MARK_START = "#6de8d4"
MARK_END = "#3d9be9"
MARK_INK = "#09232d"


def paint_brand_mark(painter: QPainter, size: float) -> None:
    """Paint the rounded gradient mark and play symbol at the painter origin."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)

    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor(MARK_START))
    gradient.setColorAt(1.0, QColor(MARK_END))
    painter.setBrush(QBrush(gradient))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.26, size * 0.26)

    triangle = QPainterPath()
    triangle.moveTo(size * 0.385, size * 0.285)
    triangle.lineTo(size * 0.715, size * 0.5)
    triangle.lineTo(size * 0.385, size * 0.715)
    triangle.closeSubpath()
    ink = QColor(MARK_INK)
    pen = QPen(ink, max(1.0, size * 0.07))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(ink)
    painter.drawPath(triangle)
    painter.restore()


def make_app_icon() -> QIcon:
    """Create a crisp multi-size icon without committing binary assets."""
    icon = QIcon()
    for size in (24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        paint_brand_mark(painter, float(size))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class BrandMark(QWidget):
    """Sidebar brand mark widget."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(42, 42)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName("")

    def paintEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt override
        del event
        painter = QPainter(self)
        paint_brand_mark(painter, float(self.width()))
        painter.end()
