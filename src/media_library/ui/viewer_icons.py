"""Vector icons and icon-only buttons for immersive viewers.

Icons are drawn with QPainter instead of font glyphs so they stay sharp at
every DPI, never depend on a fallback font, and keep the Endfield palette
(solid fills, cut corners, no shadows or rounded pills).
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from .paint_kit import cut_path, draw_focus_keyline, ui_font, widget_token

ICON_CHEVRON_LEFT = "chevron-left"
ICON_CHEVRON_RIGHT = "chevron-right"
ICON_CLOSE = "close"
ICON_FULLSCREEN = "fullscreen"
ICON_EXIT_FULLSCREEN = "exit-fullscreen"
ICON_ZOOM_IN = "zoom-in"
ICON_ZOOM_OUT = "zoom-out"
ICON_FIT = "fit"


def _pt(rect: QRectF, x: float, y: float) -> QPointF:
    return QPointF(rect.left() + x * rect.width(), rect.top() + y * rect.height())


def _line(painter: QPainter, rect: QRectF, x1: float, y1: float, x2: float, y2: float) -> None:
    painter.drawLine(_pt(rect, x1, y1), _pt(rect, x2, y2))


def draw_viewer_icon(
    painter: QPainter,
    name: str,
    rect: QRectF,
    color: QColor,
    *,
    stroke: float | None = None,
) -> None:
    """Draw a named icon inside *rect* using the current painter."""
    width = stroke if stroke is not None else max(1.6, rect.width() * 0.11)
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == ICON_CHEVRON_LEFT:
        painter.drawPolyline([_pt(rect, 0.62, 0.2), _pt(rect, 0.36, 0.5), _pt(rect, 0.62, 0.8)])
    elif name == ICON_CHEVRON_RIGHT:
        painter.drawPolyline([_pt(rect, 0.38, 0.2), _pt(rect, 0.64, 0.5), _pt(rect, 0.38, 0.8)])
    elif name == ICON_CLOSE:
        _line(painter, rect, 0.24, 0.24, 0.76, 0.76)
        _line(painter, rect, 0.76, 0.24, 0.24, 0.76)
    elif name == ICON_FULLSCREEN:
        # Four outward diagonal arrows.
        for cx, cy, sx, sy in (
            (0.22, 0.22, 1, 1),
            (0.78, 0.22, -1, 1),
            (0.22, 0.78, 1, -1),
            (0.78, 0.78, -1, -1),
        ):
            tip_x = cx
            tip_y = cy
            tail_x = cx + sx * 0.16
            tail_y = cy + sy * 0.16
            _line(painter, rect, tail_x, tail_y, tip_x, tip_y)
            _line(painter, rect, tip_x, tip_y, tip_x + sx * 0.13, tip_y)
            _line(painter, rect, tip_x, tip_y, tip_x, tip_y + sy * 0.13)
    elif name == ICON_EXIT_FULLSCREEN:
        # Four inward diagonal arrows.
        for cx, cy, sx, sy in (
            (0.2, 0.2, 1, 1),
            (0.8, 0.2, -1, 1),
            (0.2, 0.8, 1, -1),
            (0.8, 0.8, -1, -1),
        ):
            tip_x = cx + sx * 0.2
            tip_y = cy + sy * 0.2
            _line(painter, rect, cx, cy, tip_x, tip_y)
            _line(painter, rect, tip_x, tip_y, tip_x - sx * 0.13, tip_y)
            _line(painter, rect, tip_x, tip_y, tip_x, tip_y - sy * 0.13)
    elif name in {ICON_ZOOM_IN, ICON_ZOOM_OUT}:
        painter.drawEllipse(_pt(rect, 0.44, 0.44), 0.22 * rect.width(), 0.22 * rect.height())
        _line(painter, rect, 0.6, 0.6, 0.82, 0.82)
        _line(painter, rect, 0.33, 0.44, 0.55, 0.44)
        if name == ICON_ZOOM_IN:
            _line(painter, rect, 0.44, 0.33, 0.44, 0.55)
    elif name == ICON_FIT:
        # Corner brackets around a small central frame.
        for x, y, sx, sy in (
            (0.18, 0.18, 1, 1),
            (0.82, 0.18, -1, 1),
            (0.18, 0.82, 1, -1),
            (0.82, 0.82, -1, -1),
        ):
            _line(painter, rect, x + sx * 0.16, y, x, y)
            _line(painter, rect, x, y, x, y + sy * 0.16)
        painter.drawRect(QRectF(_pt(rect, 0.36, 0.36), _pt(rect, 0.64, 0.64)))
    painter.restore()


class ViewerIconButton(QAbstractButton):
    """Flat, cut-corner overlay button that paints a vector icon or short label.

    ``text()`` still carries the localized accessible name (and acts as the
    default tooltip), so existing keyboard / screen-reader logic and tests can
    keep addressing the button like any other Qt button.
    """

    def __init__(
        self,
        icon: str | None,
        text: str,
        parent: QWidget | None = None,
        *,
        tooltip: str | None = None,
        width: int = 42,
        height: int = 42,
        drawn_label: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon = icon
        self._drawn_label = drawn_label
        self._fixed_size = QSize(width, height)
        self.setFixedSize(self._fixed_size)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.set_content(icon, text, tooltip, drawn_label=drawn_label)

    def set_content(
        self,
        icon: str | None,
        text: str,
        tooltip: str | None = None,
        *,
        drawn_label: str | None = None,
    ) -> None:
        self._icon = icon
        self._drawn_label = drawn_label
        self.setText(text)
        self.setAccessibleName(text)
        self.setToolTip(tooltip if tooltip is not None else text)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self._fixed_size)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self._fixed_size)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        enabled = self.isEnabled()
        hovered = self.underMouse()
        pressed = self.isDown()
        checked = self.isChecked()
        if not enabled:
            bg, fg, border = (
                widget_token(self, "chip"),
                widget_token(self, "ink2"),
                widget_token(self, "rule"),
            )
        elif checked:
            bg, fg, border = (
                widget_token(self, "signal"),
                widget_token(self, "on_signal"),
                widget_token(self, "signal"),
            )
        elif pressed:
            bg, fg, border = (
                widget_token(self, "ink"),
                widget_token(self, "paper"),
                widget_token(self, "ink"),
            )
        elif hovered:
            bg, fg, border = (
                widget_token(self, "signal"),
                widget_token(self, "on_signal"),
                widget_token(self, "signal"),
            )
        else:
            bg, fg, border = (
                widget_token(self, "chip"),
                widget_token(self, "ink"),
                widget_token(self, "rule"),
            )
        path = cut_path(rect, 7.0, corner="bottom-right")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillPath(path, bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        if self._icon is not None:
            side = min(rect.width(), rect.height()) * 0.46
            icon_rect = QRectF(
                rect.center().x() - side / 2,
                rect.center().y() - side / 2,
                side,
                side,
            )
            draw_viewer_icon(painter, self._icon, icon_rect, fg)
        elif self._drawn_label:
            painter.setFont(ui_font(11, 700))
            painter.setPen(fg)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._drawn_label)
        if self.hasFocus():
            draw_focus_keyline(painter, rect, cut=7.0, color=fg)
        painter.end()
