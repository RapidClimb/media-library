"""Small painted widgets used by the PotPlayer-style media player."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QSizePolicy, QSlider

ICON_COLOR = "#e4e4e4"


def _pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _fill_polygon(painter: QPainter, color: QColor, points: list[tuple[float, float]]) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    polygon = QPolygonF([QPointF(x, y) for x, y in points])
    painter.drawPolygon(polygon)


def _paint_icon(painter: QPainter, name: str, color: QColor) -> None:
    """Paint one glyph in a 24 x 24 logical coordinate box."""
    painter.setBrush(color)
    if name == "play":
        _fill_polygon(painter, color, [(7.0, 4.5), (20.0, 12.0), (7.0, 19.5)])
    elif name == "pause":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(6.5, 5.0, 4.0, 14.0), 1.0, 1.0)
        painter.drawRoundedRect(QRectF(13.5, 5.0, 4.0, 14.0), 1.0, 1.0)
    elif name == "stop":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(6.0, 6.0, 12.0, 12.0), 1.0, 1.0)
    elif name == "previous":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(5.0, 5.0, 2.4, 14.0), 0.8, 0.8)
        _fill_polygon(painter, color, [(18.5, 5.0), (18.5, 19.0), (9.0, 12.0)])
    elif name == "next":
        painter.setPen(Qt.PenStyle.NoPen)
        _fill_polygon(painter, color, [(5.5, 5.0), (15.0, 12.0), (5.5, 19.0)])
        painter.drawRoundedRect(QRectF(16.6, 5.0, 2.4, 14.0), 0.8, 0.8)
    elif name in {"back10", "forward10"}:
        painter.save()
        if name == "forward10":
            painter.translate(24.0, 0.0)
            painter.scale(-1.0, 1.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(_pen(color, 1.7))
        painter.drawArc(QRectF(3.5, 3.5, 17.0, 17.0), 55 * 16, 295 * 16)
        # Arrow head at the clockwise end of the arc (upper left).
        _fill_polygon(painter, color, [(3.2, 8.6), (3.2, 2.6), (9.2, 4.4)])
        painter.restore()
        font = QFont("Segoe UI")
        font.setPixelSize(8)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(QRectF(0.0, 1.0, 24.0, 22.0), Qt.AlignmentFlag.AlignCenter, "10")
    elif name == "replay":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(_pen(color, 1.8))
        painter.drawArc(QRectF(4.0, 4.0, 16.0, 16.0), 40 * 16, 295 * 16)
        _fill_polygon(painter, color, [(2.8, 9.0), (2.8, 3.4), (8.2, 5.2)])
    elif name in {"volume", "volume_muted"}:
        _fill_polygon(
            painter,
            color,
            [(3.5, 9.2), (7.5, 9.2), (12.0, 5.2), (12.0, 18.8), (7.5, 14.8), (3.5, 14.8)],
        )
        if name == "volume":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(_pen(color, 1.7))
            painter.drawArc(QRectF(10.5, 7.5, 8.5, 9.0), -55 * 16, 110 * 16)
            painter.drawArc(QRectF(10.5, 4.8, 13.0, 14.4), -50 * 16, 100 * 16)
        else:
            painter.setPen(_pen(color, 1.9))
            painter.drawLine(QPointF(15.0, 9.2), QPointF(20.0, 14.8))
            painter.drawLine(QPointF(20.0, 9.2), QPointF(15.0, 14.8))
    elif name == "playlist":
        painter.setPen(_pen(color, 2.0))
        for y in (7.0, 12.0, 17.0):
            painter.drawLine(QPointF(9.5, y), QPointF(20.0, y))
            painter.drawPoint(QPointF(4.3, y))
    elif name in {"fullscreen", "fullscreen_exit"}:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(_pen(color, 2.0))
        if name == "fullscreen":
            paths = [
                [(4.0, 9.0), (4.0, 4.0), (9.0, 4.0)],
                [(15.0, 4.0), (20.0, 4.0), (20.0, 9.0)],
                [(20.0, 15.0), (20.0, 20.0), (15.0, 20.0)],
                [(9.0, 20.0), (4.0, 20.0), (4.0, 15.0)],
            ]
        else:
            paths = [
                [(4.0, 9.0), (9.0, 9.0), (9.0, 4.0)],
                [(15.0, 4.0), (15.0, 9.0), (20.0, 9.0)],
                [(20.0, 15.0), (15.0, 15.0), (15.0, 20.0)],
                [(9.0, 20.0), (9.0, 15.0), (4.0, 15.0)],
            ]
        for points in paths:
            for start, end in zip(points, points[1:], strict=False):
                painter.drawLine(QPointF(*start), QPointF(*end))


def make_player_icon(name: str, size: int = 24, color: str = ICON_COLOR) -> QIcon:
    """Create a crisp multi-size QIcon for the player buttons."""
    icon = QIcon()
    ink = QColor(color)
    for pixel_size in sorted({size, size * 2, max(12, size - 6)}):
        pixmap = QPixmap(pixel_size, pixel_size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(pixel_size / 24.0, pixel_size / 24.0)
        _paint_icon(painter, name, ink)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class SeekBar(QSlider):
    """PotPlayer-style seek bar: click or drag anywhere, commit on release.

    ``previewChanged`` fires with a target time in seconds while the pointer is
    held down; ``seekCommitted`` fires once the button is released. The parent
    keeps its own playback clock from overwriting the handle during a drag.
    """

    previewChanged = Signal(float)
    seekCommitted = Signal(float)

    HANDLE_RADIUS = 5.0
    TRACK_HEIGHT = 3.0
    ACCENT = QColor("#e7b52f")

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._duration = 0.0
        self._dragging = False
        self._hover_value: int | None = None
        self.setObjectName("seekBar")
        self.setRange(0, 1000)
        self.setSingleStep(10)
        self.setPageStep(100)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(22)
        self.setMouseTracking(True)

    def set_duration(self, seconds: float) -> None:
        self._duration = max(0.0, float(seconds or 0.0))
        self.update()

    def seconds_for_value(self, value: int) -> float:
        if self._duration <= 0:
            return 0.0
        bounded = max(self.minimum(), min(self.maximum(), int(value)))
        return self._duration * (bounded - self.minimum()) / max(1, self.maximum() - self.minimum())

    def value_for_seconds(self, seconds: float) -> int:
        if self._duration <= 0:
            return 0
        clamped = max(0.0, min(self._duration, float(seconds)))
        span = self.maximum() - self.minimum()
        return int(round(self.minimum() + clamped / self._duration * span))

    def _track_bounds(self) -> tuple[float, float]:
        margin = self.HANDLE_RADIUS + 1.0
        return margin, max(margin, self.width() - margin)

    def x_for_value(self, value: int) -> float:
        left, right = self._track_bounds()
        span = max(1, self.maximum() - self.minimum())
        bounded = max(self.minimum(), min(self.maximum(), int(value)))
        return left + (right - left) * (bounded - self.minimum()) / span

    def value_at_x(self, x: float) -> int:
        left, right = self._track_bounds()
        ratio = min(1.0, max(0.0, (float(x) - left) / max(1.0, right - left)))
        span = self.maximum() - self.minimum()
        return int(round(self.minimum() + ratio * span))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(480, 22)

    # ------------------------------------------------------------------ input
    def _scrubbable(self) -> bool:
        return self.isEnabled() and self._duration > 0

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._scrubbable():
            self._dragging = True
            self.setSliderDown(True)
            value = self.value_at_x(event.position().x())
            self.setValue(value)
            self.previewChanged.emit(self.seconds_for_value(value))
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._dragging:
            value = self.value_at_x(event.position().x())
            if value != self.value():
                self.setValue(value)
            self.previewChanged.emit(self.seconds_for_value(value))
            self.update()
            event.accept()
            return
        if self.isEnabled():
            self._hover_value = self.value_at_x(event.position().x())
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            value = self.value_at_x(event.position().x())
            self.setValue(value)
            self._dragging = False
            self._hover_value = None
            self.setSliderDown(False)
            self.update()
            self.seekCommitted.emit(self.seconds_for_value(value))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._hover_value = None
        self.update()
        super().leaveEvent(event)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        left, right = self._track_bounds()
        center_y = self.height() / 2.0
        half = self.TRACK_HEIGHT / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#4a4a4a"))
        painter.drawRoundedRect(
            QRectF(left, center_y - half, right - left, self.TRACK_HEIGHT), half, half
        )
        if self._duration <= 0:
            return

        position = self.x_for_value(self.value())
        enabled = self.isEnabled()
        accent = QColor(self.ACCENT) if enabled else QColor("#777777")
        if position > left:
            painter.setBrush(accent)
            painter.drawRoundedRect(
                QRectF(left, center_y - half, position - left, self.TRACK_HEIGHT), half, half
            )

        if enabled and not self._dragging and self._hover_value is not None:
            hover_x = self.x_for_value(self._hover_value)
            if hover_x > position:
                painter.setBrush(QColor(231, 181, 47, 90))
                painter.drawRoundedRect(
                    QRectF(position, center_y - half, hover_x - position, self.TRACK_HEIGHT),
                    half,
                    half,
                )
            painter.setPen(QPen(QColor("#d0d0d0"), 1.2))
            painter.drawLine(QPointF(hover_x, center_y - 6.0), QPointF(hover_x, center_y + 6.0))

        if enabled:
            radius = self.HANDLE_RADIUS + (1.0 if self._dragging else 0.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ffffff") if self._dragging else QColor("#e2e2e2"))
            painter.drawEllipse(QPointF(position, center_y), radius, radius)
