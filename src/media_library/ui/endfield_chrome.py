"""Painted frames, search field, rating, rail and backdrop surfaces."""

from __future__ import annotations

import math

from PySide6.QtCore import (
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QFrame, QLineEdit, QWidget

from .features.theme import DEFAULT_LAYOUT_SPEC as LAYOUT
from .paint_kit import (
    cut_path as _cut_path,
)
from .paint_kit import (
    draw_corner_brackets,
)
from .paint_kit import widget_token as _widget_token


class ToneFrame(QFrame):
    """A cut-corner chip/banner surface.

    Only an ``alert`` frame carries the signal-yellow tab at the left edge;
    ordinary tool strips get the neutral chip fill and rule outline so they do
    not read as warnings.
    """

    def __init__(self, parent: QWidget | None = None, *, alert: bool = False) -> None:
        super().__init__(parent)
        self._alert = alert

    def is_alert(self) -> bool:
        return self._alert

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, LAYOUT.cut_control_large)
        painter.fillPath(path, QColor(_widget_token(self, "chip")))
        if self._alert:
            painter.save()
            painter.setClipPath(path)
            painter.fillRect(
                QRectF(rect.left(), rect.top(), LAYOUT.active_bar_width, rect.height()),
                QColor(_widget_token(self, "signal")),
            )
            painter.restore()
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), LAYOUT.border_width))
        painter.drawPath(path)
        painter.end()


class SearchLineEdit(QLineEdit):
    """Line edit with a vector magnifier and text padding."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTextMargins(28, 0, 4, 0)

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = _widget_token(self, "ink2")
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        cy = self.height() / 2.0
        painter.drawEllipse(QPointF(15.0, cy - 1.0), 4.6, 4.6)
        painter.drawLine(QPointF(18.5, cy + 2.5), QPointF(22.0, cy + 6.0))
        painter.end()


class StarRating(QWidget):
    """A keyboard-accessible 0-5 star rating painted from theme tokens."""

    valueChanged = Signal(int)
    _STAR_SIZE = 20.0
    _STAR_GAP = 4.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = 0
        self._hover = -1
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self._size_for(5))
        self.setAccessibleDescription("Rating from 0 to 5 stars")

    @classmethod
    def _size_for(cls, stars: int) -> QSize:
        return QSize(
            int(cls._STAR_SIZE * stars + cls._STAR_GAP * max(0, stars - 1)),
            int(cls._STAR_SIZE),
        )

    def value(self) -> int:
        return self._value

    def set_value(self, value: int) -> None:
        value = max(0, min(5, int(value)))
        if value == self._value:
            return
        self._value = value
        self.update()

    def _index_at(self, x: float) -> int:
        step = self._STAR_SIZE + self._STAR_GAP
        index = int(max(0.0, x) // step) + 1
        return max(1, min(5, index))

    def mouseMoveEvent(self, event) -> None:  # Qt override
        hover = self._index_at(event.position().x())
        if hover != self._hover:
            self._hover = hover
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # Qt override
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._index_at(event.position().x())
            self._set_from_user(0 if index == self._value else index)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # Qt override
        key = event.key()
        if key in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self._set_from_user(0)
        elif key in {Qt.Key.Key_Right, Qt.Key.Key_Up}:
            self._set_from_user(min(5, self._value + 1))
        elif key in {Qt.Key.Key_Left, Qt.Key.Key_Down}:
            self._set_from_user(max(0, self._value - 1))
        elif key == Qt.Key.Key_Home:
            self._set_from_user(0)
        elif key == Qt.Key.Key_End:
            self._set_from_user(5)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _set_from_user(self, value: int) -> None:
        if value != self._value:
            self._value = value
            self.update()
            self.valueChanged.emit(value)

    @staticmethod
    def _star_path(rect: QRectF) -> QPainterPath:
        cx, cy = rect.center().x(), rect.center().y()
        outer = rect.width() / 2.0
        inner = outer * 0.44
        path = QPainterPath()
        for index in range(10):
            radius = outer if index % 2 == 0 else inner
            angle = -90 + index * 36
            point = QPointF(
                cx + radius * math.cos(math.radians(angle)),
                cy + radius * math.sin(math.radians(angle)),
            )
            if index == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()
        return path

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        active = self._hover if self._hover > 0 else self._value
        ink = QColor(_widget_token(self, "ink"))
        # RV-14: empty stars used the hairline `rule` token (1.41:1 light /
        # 1.30:1 dark on panel).  They are now outlined in ink2, which clears
        # 3:1 on both surfaces, so an unrated control still shows five stars.
        empty = QColor(_widget_token(self, "ink2"))
        step = self._STAR_SIZE + self._STAR_GAP
        outline = QPen(empty, 1.2)
        outline.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        for index in range(5):
            rect = QRectF(index * step, 0, self._STAR_SIZE, self._STAR_SIZE)
            path = self._star_path(rect.adjusted(1.5, 1.5, -1.5, -1.5))
            if index < active:
                painter.fillPath(path, ink)
            else:
                painter.save()
                painter.setPen(outline)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
                painter.restore()
        if self.hasFocus():
            draw_corner_brackets(
                painter, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), color=ink
            )
        painter.end()


class CommandRail(QFrame):
    """Dark sidebar chrome with ruler ticks and a restrained hatch texture."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor(_widget_token(self, "command")))
        painter.setPen(QPen(QColor(_widget_token(self, "command_line")), 1.0))
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        # a narrow measurement ruler on the left edge
        ruler = QColor(_widget_token(self, "command_line"))
        ruler.setAlpha(190)
        painter.setPen(QPen(ruler, 1.0))
        y = 108
        while y < rect.height() - 150:
            tick = 6 if (y // 12) % 2 == 0 else 3
            painter.drawLine(7, y, 7 + tick, y)
            y += 12
        # subtle 45-degree hatch in the lower part of the rail, clipped to a band
        painter.save()
        band = QRectF(0, rect.height() - 132, rect.width(), 132)
        painter.setClipRect(band)
        hatch = QColor(_widget_token(self, "command_text"))
        hatch.setAlpha(13)
        painter.setPen(QPen(hatch, 1.0))
        for offset in range(-int(band.height()), int(band.width() + band.height()), 9):
            painter.drawLine(
                QPointF(offset, band.bottom()),
                QPointF(offset + band.height(), band.top()),
            )
        painter.restore()
        painter.end()


class TechBackdrop(QWidget):
    """Paper canvas with faint contour curves and a short hatch corner."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        painter.fillRect(self.rect(), QColor(_widget_token(self, "paper")))
        # open contour lines, top-right corner only
        ink = QColor(_widget_token(self, "ink"))
        ink.setAlpha(24)
        painter.setPen(QPen(ink, 1.0))
        for index in range(6):
            path = QPainterPath()
            offset = 18.0 * index
            path.moveTo(w * 0.58 + offset * 0.8, -6)
            path.cubicTo(
                w * 0.74 + offset * 0.6,
                h * 0.09 + offset,
                w * 0.86,
                h * 0.2 + offset * 0.6,
                w + 12,
                h * 0.27 + offset * 0.9,
            )
            painter.drawPath(path)
        # hatch block, lower-left near the empty edge
        hatch_ink = QColor(_widget_token(self, "ink"))
        hatch_ink.setAlpha(22)
        painter.setPen(QPen(hatch_ink, 1.0))
        hatch = QRectF(26, h - 72, 170, 46)
        if hatch.top() > h * 0.45:
            painter.save()
            painter.setClipRect(hatch)
            for offset in range(-60, 240, 8):
                painter.drawLine(
                    QPointF(hatch.left() + offset, hatch.bottom()),
                    QPointF(hatch.left() + offset + 46, hatch.top()),
                )
            painter.restore()
        painter.end()


class CornerPanel(QFrame):
    """A flat paper/panel surface with one cut corner and thin border."""

    def __init__(self, parent: QWidget | None = None, *, cut: float | None = None) -> None:
        super().__init__(parent)
        self._cut = LAYOUT.cut_panel if cut is None else cut
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, self._cut, corner="bottom-right")
        painter.fillPath(path, QColor(_widget_token(self, "panel")))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), LAYOUT.border_width))
        painter.drawPath(path)
        if self.objectName() == "itemDetailPanel":
            # heavy tab rule along the top edge (does not cross the cut corner)
            painter.setPen(QPen(QColor(_widget_token(self, "ink")), 5.0))
            painter.drawLine(
                QPointF(rect.left() + 1, rect.top() + 1),
                QPointF(rect.right() - self._cut - 1, rect.top() + 1),
            )
            painter.fillRect(
                QRectF(rect.right() - self._cut - 22, rect.top() + 1, 22, 5),
                QColor(_widget_token(self, "signal")),
            )
        painter.end()


class EmptyCanvas(QFrame):
    """Cut-corner panel behind an empty-state message.

    Carries the signal corner tab and a faint bottom-left hatch block.  The
    former top-right crosshair/circle drafting mark was removed (RV-16): the
    Endfield language does not use crosshair marks, and the mark was so faint
    it only existed in code.
    """

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        if rect.width() <= 8 or rect.height() <= 8:
            painter.end()
            return
        path = _cut_path(rect, LAYOUT.cut_canvas)
        painter.fillPath(path, QColor(_widget_token(self, "panel")))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), LAYOUT.border_width))
        painter.drawPath(path)

        painter.save()
        painter.setClipPath(path)
        # signal corner tab
        painter.fillRect(
            QRectF(rect.left(), rect.top(), 46, 5), QColor(_widget_token(self, "signal"))
        )
        ink = QColor(_widget_token(self, "ink"))
        ink.setAlpha(36)
        painter.setPen(QPen(ink, 1.0))
        # diagonal hatch block, bottom-left
        hatch = QRectF(rect.left() + 30, rect.bottom() - 66, 120, 40)
        painter.save()
        painter.setClipRect(hatch)
        for offset in range(-40, 170, 8):
            painter.drawLine(
                QPointF(hatch.left() + offset, hatch.bottom()),
                QPointF(hatch.left() + offset + 40, hatch.top()),
            )
        painter.restore()
        painter.restore()
        painter.end()


class RailNote(QFrame):
    """Small outlined card on the dark command rail."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def sizeHint(self) -> QSize:  # Qt override
        layout = self.layout()
        if layout is None:
            return super().sizeHint()
        hint = layout.sizeHint()
        if not layout.hasHeightForWidth():
            return hint
        width = self.width() if self.width() > 1 else hint.width()
        return QSize(hint.width(), layout.heightForWidth(width))

    def heightForWidth(self, width: int) -> int:  # Qt override
        layout = self.layout()
        if layout is None:
            return super().heightForWidth(width)
        if layout.hasHeightForWidth():
            return layout.heightForWidth(width)
        return layout.sizeHint().height()

    def hasHeightForWidth(self) -> bool:  # Qt override
        return True

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, LAYOUT.cut_note, corner="bottom-right")
        painter.fillPath(path, QColor(_widget_token(self, "command_hover")))
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(
            QRectF(rect.left(), rect.top() + 12, 3, rect.height() - 24),
            QColor(_widget_token(self, "signal")),
        )
        painter.restore()
        painter.setPen(QPen(QColor(_widget_token(self, "command_line")), 1.0))
        painter.drawPath(path)
        painter.end()
