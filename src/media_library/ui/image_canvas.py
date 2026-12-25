"""Zoomable image surface used by the in-app image viewer (and future compare view)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from .paint_kit import widget_token


class ImageViewCanvas(QLabel):
    """Zoomable image surface that fits, shows 100%, or pans a manual zoom.

    The image is painted directly instead of being rescaled into a QLabel
    pixmap, so an enlarged image can be dragged around while its edges always
    stay inside the widget. The offset is the displacement from the centered
    position: ``(0, 0)`` means centered both horizontally and vertically.
    """

    FIT_PADDING = 12
    MIN_ZOOM = 0.05
    MAX_ZOOM = 8.0
    ZOOM_STEP = 1.25

    zoom_changed = Signal()
    view_changed = Signal()
    fullscreen_requested = Signal()
    pointer_moved = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bordered = True
        self._source: QPixmap | None = None
        self._image_size = QSize()
        self._zoom = 0.0
        self._fit_mode = True
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._drag_start = QPointF()
        self._drag_offset = QPointF()
        self._wheel_remainder = 0
        self.setObjectName("imageCanvas")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        # Keep component minimum small so host windows (e.g. 640x420 viewer) and
        # narrow multi-image compare cells control usable minimum size themselves.
        self.setMinimumSize(160, 120)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------------------ state
    @property
    def has_image(self) -> bool:
        return self._source is not None and not self._source.isNull()

    @property
    def zoom(self) -> float:
        """Current scale factor (image pixel -> widget pixel)."""
        return self._zoom if self.has_image else 0.0

    @property
    def zoom_percent(self) -> int:
        return max(1, round(self.zoom * 100)) if self.has_image else 0

    @property
    def fit_mode(self) -> bool:
        return self._fit_mode

    @property
    def bordered(self) -> bool:
        """Whether loaded images get a 1 px ``rule`` frame (for N-10 overlay opt-out)."""
        return self._bordered

    def set_bordered(self, bordered: bool) -> None:
        if self._bordered != bool(bordered):
            self._bordered = bool(bordered)
            self.update()

    @property
    def offset(self) -> QPointF:
        return QPointF(self._offset)

    @property
    def can_pan(self) -> bool:
        if not self.has_image:
            return False
        return (
            self._image_size.width() * self._zoom > self.width() + 0.5
            or self._image_size.height() * self._zoom > self.height() + 0.5
        )

    def set_image(self, image: QImage) -> None:
        self._source = QPixmap.fromImage(image)
        self._image_size = image.size()
        self._dragging = False
        self._wheel_remainder = 0
        self.setText("")
        self.set_fit()

    def set_message(self, text: str) -> None:
        self._source = None
        self._image_size = QSize()
        self._zoom = 0.0
        self._fit_mode = True
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._wheel_remainder = 0
        self.unsetCursor()
        self.setText(text)
        self.zoom_changed.emit()
        self.view_changed.emit()
        self.update()

    # ------------------------------------------------------------------ zoom
    def _fit_zoom(self) -> float:
        if self._image_size.isEmpty():
            return 0.0
        available_w = max(1, self.width() - 2 * self.FIT_PADDING)
        available_h = max(1, self.height() - 2 * self.FIT_PADDING)
        return min(
            available_w / self._image_size.width(),
            available_h / self._image_size.height(),
        )

    def _min_zoom(self) -> float:
        return min(self.MIN_ZOOM, self._fit_zoom())

    def _max_zoom(self) -> float:
        return max(self.MAX_ZOOM, self._fit_zoom())

    def _clamp_zoom(self, value: float) -> float:
        return max(self._min_zoom(), min(self._max_zoom(), value))

    def set_fit(self) -> None:
        """Fit the image inside the canvas, centered: the reset action."""
        self._fit_mode = True
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._zoom = self._fit_zoom() if self.has_image else 0.0
        self._update_cursor()
        self.zoom_changed.emit()
        self.view_changed.emit()
        self.update()

    def set_actual_size(self) -> None:
        """Show the image at 100%, centered in the canvas."""
        if not self.has_image:
            return
        self._fit_mode = False
        self._zoom = self._clamp_zoom(1.0)
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._update_cursor()
        self.zoom_changed.emit()
        self.view_changed.emit()
        self.update()

    def apply_view(self, zoom: float, offset: QPointF, *, fit_mode: bool = False) -> None:
        """Apply an explicit zoom/offset pair, used to synchronize compare cells."""
        if not self.has_image:
            return
        self._fit_mode = bool(fit_mode)
        self._zoom = self._clamp_zoom(float(zoom))
        self._offset = QPointF(offset)
        self._clamp_offset()
        self._dragging = False
        self._update_cursor()
        self.zoom_changed.emit()
        self.view_changed.emit()
        self.update()

    def zoom_in(self) -> None:
        self._zoom_by(self.ZOOM_STEP)

    def zoom_out(self) -> None:
        self._zoom_by(1.0 / self.ZOOM_STEP)

    def _zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        if not self.has_image:
            return
        self._zoom_to(self._zoom * factor, anchor=anchor)

    def _zoom_to(self, target: float, anchor: QPointF | None = None) -> None:
        if not self.has_image:
            return
        current = self._zoom
        new_zoom = self._clamp_zoom(target)
        if abs(new_zoom - current) < 1e-9:
            return
        if anchor is None:
            anchor = QPointF(self.width() / 2, self.height() / 2)
        # Keep the image point under the anchor fixed while zooming.
        origin_x = (self.width() - self._image_size.width() * current) / 2 + self._offset.x()
        origin_y = (self.height() - self._image_size.height() * current) / 2 + self._offset.y()
        image_x = (anchor.x() - origin_x) / current
        image_y = (anchor.y() - origin_y) / current
        self._fit_mode = False
        self._zoom = new_zoom
        new_origin_x = anchor.x() - image_x * new_zoom
        new_origin_y = anchor.y() - image_y * new_zoom
        self._offset = QPointF(
            new_origin_x - (self.width() - self._image_size.width() * new_zoom) / 2,
            new_origin_y - (self.height() - self._image_size.height() * new_zoom) / 2,
        )
        self._clamp_offset()
        self._dragging = False
        self._update_cursor()
        self.zoom_changed.emit()
        self.view_changed.emit()
        self.update()

    def _clamp_offset(self) -> None:
        if not self.has_image:
            self._offset = QPointF(0.0, 0.0)
            return
        limit_x = max(0.0, (self._image_size.width() * self._zoom - self.width()) / 2)
        limit_y = max(0.0, (self._image_size.height() * self._zoom - self.height()) / 2)
        self._offset = QPointF(
            min(max(self._offset.x(), -limit_x), limit_x),
            min(max(self._offset.y(), -limit_y), limit_y),
        )

    def _update_cursor(self) -> None:
        if not self.can_pan:
            self.unsetCursor()
        elif self._dragging:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    # ------------------------------------------------------------------ events
    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if not self.has_image:
            return
        if self._fit_mode:
            new_zoom = self._fit_zoom()
            changed = abs(new_zoom - self._zoom) > 1e-9
            self._zoom = new_zoom
            self._offset = QPointF(0.0, 0.0)
            if changed:
                self.zoom_changed.emit()
                self.view_changed.emit()
        else:
            self._clamp_offset()
        self._update_cursor()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        source = self._source
        if source is None or source.isNull():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        width = self._image_size.width() * self._zoom
        height = self._image_size.height() * self._zoom
        left = (self.width() - width) / 2 + self._offset.x()
        top = (self.height() - height) / 2 + self._offset.y()
        painter.drawPixmap(
            QRectF(left, top, width, height),
            source,
            QRectF(source.rect()),
        )
        if self._bordered:
            left_i = int(left + 0.5)
            top_i = int(top + 0.5)
            w_i = max(1, int(round(width)))
            h_i = max(1, int(round(height)))
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.setPen(QPen(widget_token(self, "rule"), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(left_i, top_i, w_i - 1, h_i - 1)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self.pointer_moved.emit()
        if event.button() == Qt.MouseButton.LeftButton and self.can_pan:
            self._dragging = True
            self._drag_start = event.position()
            self._drag_offset = QPointF(self._offset)
            self._update_cursor()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self.pointer_moved.emit()
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.position() - self._drag_start
            self._offset = QPointF(
                self._drag_offset.x() + delta.x(),
                self._drag_offset.y() + delta.y(),
            )
            self._clamp_offset()
            self.view_changed.emit()
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._update_cursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._update_cursor()
            self.fullscreen_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        if (
            self.has_image
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
            and event.angleDelta().y() != 0
        ):
            self._wheel_remainder += event.angleDelta().y()
            steps = int(self._wheel_remainder / 120)
            if steps:
                self._wheel_remainder -= steps * 120
                self._zoom_by(self.ZOOM_STEP**steps, anchor=event.position())
            event.accept()
            return
        super().wheelEvent(event)
