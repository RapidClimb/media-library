"""User-supplied catgirl brand mark and application icon.

The artwork is stored under ``assets/branding`` (see the README there for
provenance). The original painted yellow mark remains only as a fallback for
source trees where those assets are missing.
"""

from __future__ import annotations

from pathlib import Path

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

BRANDING_DIR = Path(__file__).resolve().parent.parent / "assets" / "branding"
APP_ICON_FILE = BRANDING_DIR / "catgirl_icon_rounded_dark.ico"
BRAND_MARK_FILE = BRANDING_DIR / "catgirl_icon_transparent.png"
BRAND_MARK_SIZE = 48

MARK_START = "#FFFA00"
MARK_END = "#FFFA00"
MARK_INK = "#161616"


def paint_brand_mark(painter: QPainter, size: float) -> None:
    """Fallback logo: the original painted yellow tile with a play triangle."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)

    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor(MARK_START))
    gradient.setColorAt(1.0, QColor(MARK_END))
    painter.setBrush(QBrush(gradient))
    painter.drawRect(QRectF(0, 0, size, size))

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
    """Load the supplied multi-size ICO, falling back to the painted mark."""
    if APP_ICON_FILE.is_file():
        icon = QIcon(str(APP_ICON_FILE))
        if not icon.isNull():
            return icon
    if BRAND_MARK_FILE.is_file():
        icon = QIcon(str(BRAND_MARK_FILE))
        if not icon.isNull():
            return icon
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
    """Sidebar brand tile: the transparent 48x48 catgirl artwork."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(BRAND_MARK_SIZE, BRAND_MARK_SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName("")
        self._pixmap = QPixmap(str(BRAND_MARK_FILE)) if BRAND_MARK_FILE.is_file() else QPixmap()

    def paintEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt override
        del event
        painter = QPainter(self)
        if self._pixmap.isNull():
            paint_brand_mark(painter, float(self.width()))
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(self.rect(), self._pixmap)
        painter.end()
