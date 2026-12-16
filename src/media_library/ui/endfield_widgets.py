"""Custom-painted Endfield controls and chrome.

The application deliberately uses no Qt style sheets. These widgets paint the
shell: cut-corner buttons, the dark command rail, the telemetry strip, search
field, banners and painted surfaces. The widget hierarchy and click behaviour
stay ordinary Qt so accessibility, keyboard navigation and tests keep working.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QPushButton, QSizePolicy, QWidget

from .paint_kit import (
    button_text,
    draw_corner_brackets,
    draw_focus_keyline,
    elide,
    text_width,
)
from .paint_kit import (
    cut_path as _cut_path,
)
from .paint_kit import ui_font as _font
from .paint_kit import widget_token as _widget_token

__all__ = [
    "AccentTitle",
    "BadgeLabel",
    "ChamferButton",
    "CommandRail",
    "CornerPanel",
    "CoverLabel",
    "EmptyCanvas",
    "Hairline",
    "RailNote",
    "SearchLineEdit",
    "SignalBar",
    "StarRating",
    "TechBackdrop",
    "TelemetryBar",
    "ThemedFrame",
    "ToneFrame",
    "VideoSurface",
]


class ChamferButton(QPushButton):
    """A button painted as a cut-corner block; the role comes from objectName."""

    _NAV = {"navButton", "settingsSidebarButton", "settingsNavButton"}
    _CHOICE = {"themeChoiceButton"}

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._nav_count = ""
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ------------------------------------------------------------------ metrics / roles
    def _kind(self) -> str:
        name = self.objectName()
        if name in self._NAV:
            return "nav"
        if name in self._CHOICE:
            return "choice"
        if name == "primaryButton":
            return "primary"
        if name == "miniButton":
            return "mini"
        return "secondary"

    def _measure_font(self):
        kind = self._kind()
        if kind in {"nav", "choice"}:
            return _font(13, 700)
        if kind == "mini":
            return _font(11, 600)
        return _font(13, 700)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        kind = self._kind()
        if kind == "nav":
            return QSize(196, 42 if self.objectName() != "navButton" else 44)
        if kind == "choice":
            return QSize(200, 52)
        text = button_text(self.text())
        width = text_width(text, self._measure_font()) + 34
        width = max(width, 58)
        if kind == "primary":
            return QSize(width + 4, 38)
        if kind == "mini":
            return QSize(width, 29)
        return QSize(width, 34)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def set_nav_count(self, count: int | None) -> None:
        """Show a right-aligned count inside a navigation button."""
        self._nav_count = "" if count is None else str(count)
        self.update()

    def nav_count(self) -> str:
        return self._nav_count

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    # ------------------------------------------------------------------ painting
    def _colors(
        self, *, kind: str, hovered: bool, pressed: bool, checked: bool, enabled: bool
    ) -> tuple[QColor, QColor, QColor, float]:
        def tok(key: str) -> QColor:
            return _widget_token(self, key)

        if kind == "primary":
            if not enabled:
                return tok("chip"), tok("ink2"), tok("chip"), 8.0
            if pressed:
                return tok("ink"), tok("paper"), tok("ink"), 8.0
            if hovered:
                return tok("signal"), tok("on_signal"), tok("signal"), 8.0
            return tok("ink"), tok("paper"), tok("ink"), 8.0
        if kind == "choice":
            if not enabled:
                return tok("chip"), tok("ink2"), tok("rule"), 8.0
            if checked:
                return tok("signal"), tok("on_signal"), tok("signal"), 8.0
            if hovered:
                return tok("chip"), tok("ink"), tok("ink"), 8.0
            return tok("paper"), tok("ink"), tok("rule"), 8.0
        if not enabled:
            return tok("paper"), tok("ink2"), tok("rule"), 5.0
        if checked:
            return tok("signal"), tok("on_signal"), tok("signal"), 5.0
        if pressed:
            return tok("ink"), tok("paper"), tok("ink"), 5.0
        if hovered:
            return tok("signal"), tok("on_signal"), tok("signal"), 5.0
        return tok("chip"), tok("ink"), tok("rule"), 7.0 if kind == "secondary" else 5.0

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        kind = self._kind()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        checked = self.isChecked()
        if kind == "nav":
            self._paint_nav(
                painter,
                rect,
                hovered=self.underMouse(),
                checked=checked,
                focused=self.hasFocus(),
            )
            painter.end()
            return

        background, foreground, border, cut = self._colors(
            kind=kind,
            hovered=self.underMouse(),
            pressed=self.isDown(),
            checked=checked,
            enabled=self.isEnabled(),
        )
        path = _cut_path(rect, cut)
        painter.fillPath(path, background)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)

        text = button_text(self.text())
        if kind == "choice":
            self._paint_choice(painter, rect, text, foreground, checked)
        else:
            font = _font(13, 800 if kind == "primary" else 700)
            painter.setFont(font)
            painter.setPen(foreground)
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)
        if self.hasFocus():
            draw_focus_keyline(painter, rect, cut=cut, color=foreground)
        painter.end()

    @staticmethod
    def _paint_choice(
        painter: QPainter,
        rect: QRectF,
        text: str,
        foreground: QColor,
        checked: bool,
    ) -> None:
        font = _font(14, 700)
        painter.setFont(font)
        painter.setPen(foreground)
        text_rect = QRectF(rect.left() + 18, rect.top(), rect.width() - 46, rect.height())
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(text, font, text_rect.width()),
        )
        marker = QRectF(rect.right() - 30, rect.center().y() - 6, 12, 12)
        painter.save()
        painter.setPen(QPen(foreground, 1.4))
        if checked:
            painter.fillRect(marker, foreground)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(marker)
        painter.restore()

    def _paint_nav(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        hovered: bool,
        checked: bool,
        focused: bool,
    ) -> None:
        if checked:
            background, foreground = _widget_token(self, "signal"), _widget_token(self, "on_signal")
            border = _widget_token(self, "signal")
        elif hovered:
            background = _widget_token(self, "command_hover")
            foreground = _widget_token(self, "command_text")
            border = _widget_token(self, "command_line")
        else:
            background = _widget_token(self, "command")
            foreground = _widget_token(self, "command_text")
            border = background
        path = _cut_path(rect, 8.0, corner="bottom-right")
        # Explicit fill keeps the cut transparent to the parent rail.
        painter.fillPath(path, background)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        if not checked and not hovered:
            hairline = QColor(_widget_token(self, "command_line"))
            hairline.setAlpha(150)
            painter.setPen(QPen(hairline, 1.0))
            painter.drawLine(
                QPointF(rect.left() + 14, rect.bottom() - 0.5),
                QPointF(rect.right() - 14, rect.bottom() - 0.5),
            )

        raw = self.text().strip()
        code = ""
        label = raw
        if self.objectName() == "navButton":
            parts = raw.split(None, 1)
            if len(parts) == 2 and parts[0].isdigit():
                code, label = parts[0], parts[1]
        elif self.objectName() == "settingsSidebarButton":
            code = "CFG"
        elif self.objectName() == "settingsNavButton":
            code = "UI"
        label = label.replace("&&", "&")

        left = rect.left() + 14
        code_width = 26
        code_font = _font(11, 600)
        code_color = QColor(foreground)
        code_color.setAlpha(170 if not checked else 210)
        painter.setFont(code_font)
        painter.setPen(code_color)
        painter.drawText(
            QRectF(left, rect.top(), code_width, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            code,
        )

        count = self._nav_count
        count_font = _font(11, 700)
        badge_width = (
            max(34, QFontMetrics(count_font).horizontalAdvance(count) + 14) if count else 0
        )
        label_left = left + code_width + 4
        label_right = rect.right() - 12 - (badge_width + 8 if count else 0)
        label_font = _font(13, 800 if checked else 600)
        painter.setFont(label_font)
        painter.setPen(foreground)
        label_rect = QRectF(
            label_left, rect.top(), max(0.0, label_right - label_left), rect.height()
        )
        painter.drawText(
            label_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(label, label_font, label_rect.width()),
        )

        if count:
            badge = QRectF(rect.right() - 12 - badge_width, rect.center().y() - 10, badge_width, 20)
            painter.setFont(count_font)
            if checked:
                painter.fillPath(_cut_path(badge, 4.0), foreground)
                painter.setPen(QColor(_widget_token(self, "signal")))
            else:
                painter.setPen(QColor(_widget_token(self, "command_muted")))
            painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), count)

        if focused:
            draw_focus_keyline(painter, rect, cut=8.0, color=QColor(foreground))


class SignalBar(QWidget):
    """The top signal rule: a sliced yellow block over a thin paper rule."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("signalBar")
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        signal = QColor(_widget_token(self, "signal"))
        block = QPainterPath()
        block.moveTo(0, 0)
        block.lineTo(118, 0)
        block.lineTo(124, 5)
        block.lineTo(0, 5)
        block.closeSubpath()
        painter.fillPath(block, signal)
        rule = QColor(_widget_token(self, "rule"))
        painter.setPen(QPen(rule, 1.0))
        painter.drawLine(QPointF(0, h - 1), QPointF(w, h - 1))
        ink = QColor(_widget_token(self, "ink"))
        ink.setAlpha(150)
        painter.fillRect(QRectF(132, 1, 10, 2), ink)
        painter.fillRect(QRectF(146, 1, 4, 2), ink)
        painter.end()


class TelemetryBar(QWidget):
    """A dark instrument strip that reads out whole-library totals."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("telemetryBar")
        self._cells: list[tuple[str, str]] = []
        self.setMinimumHeight(70)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_cells(self, cells: Sequence[tuple[str, str]]) -> None:
        self._cells = [(str(label), str(value)) for label, value in cells]
        self.update()

    def cells(self) -> tuple[tuple[str, str], ...]:
        return tuple(self._cells)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(520, 70)

    @staticmethod
    def _is_zero(value: str) -> bool:
        """Whether a read-out (``000`` / ``0 B``) is an empty quantity."""
        return not value.strip("0. BKMGT")

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        painter.fillRect(self.rect(), QColor(_widget_token(self, "command")))
        # signal tab on the left edge
        painter.fillRect(QRectF(0, 0, 5, h), _widget_token(self, "signal"))
        # restrained diagonal hatch on the right edge
        hatch = QColor(_widget_token(self, "command_line"))
        hatch.setAlpha(180)
        painter.save()
        painter.setClipRect(QRectF(w - 30, 0, 30, h))
        painter.setPen(QPen(hatch, 1.0))
        for x in range(0, 70, 8):
            painter.drawLine(QPointF(w - 30 + x, h), QPointF(w + x, 0))
        painter.restore()

        cells = self._cells
        if not cells:
            painter.end()
            return
        left, right = 24.0, w - 40.0
        cell_width = max(1.0, (right - left) / len(cells))
        label_font = _font(10, 600)
        for index, (label, value) in enumerate(cells):
            x = left + index * cell_width
            if index > 0:
                painter.setPen(QPen(QColor(_widget_token(self, "command_line")), 1.0))
                painter.drawLine(QPointF(x, 15), QPointF(x, h - 15))
            text_left = x + (16 if index > 0 else 0)
            available = cell_width - (16 if index > 0 else 0) - 8
            painter.setFont(label_font)
            painter.setPen(QColor(_widget_token(self, "command_muted")))
            painter.drawText(
                QRectF(text_left, 14, available, 14),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elide(label, label_font, available),
            )
            # Long localized page titles can squeeze the strip at the minimum
            # window width. Step the numeric read-out down until the value
            # fits, so totals such as "17.3 MB" are never elided.
            value_size = 22
            value_font = _font(value_size, 800)
            while value_size > 13 and QFontMetrics(value_font).horizontalAdvance(value) > available:
                value_size -= 1
                value_font = _font(value_size, 800)
            painter.setFont(value_font)
            if index == 0:
                value_color = _widget_token(self, "signal")
            elif self._is_zero(value):
                value_color = _widget_token(self, "command_muted")
            else:
                value_color = _widget_token(self, "command_text")
            painter.setPen(value_color)
            painter.drawText(
                QRectF(text_left, 29, available, 30),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elide(value, value_font, available),
            )
        painter.end()


class Hairline(QWidget):
    """A one-pixel rule painted from the theme tokens (no style sheet needed)."""

    def __init__(self, parent: QWidget | None = None, *, vertical: bool = False) -> None:
        super().__init__(parent)
        self._vertical = vertical
        if vertical:
            self.setFixedWidth(1)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedHeight(1)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(_widget_token(self, "rule")))
        painter.end()


class ToneFrame(QFrame):
    """A cut-corner notice/banner surface with a signal tab on the left."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, 8.0)
        painter.fillPath(path, QColor(_widget_token(self, "chip")))
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(
            QRectF(rect.left(), rect.top(), 4, rect.height()),
            QColor(_widget_token(self, "signal")),
        )
        painter.restore()
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawPath(path)
        painter.end()


class SearchLineEdit(QLineEdit):
    """Line edit with a vector magnifier and text padding."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTextMargins(28, 0, 4, 0)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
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

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        hover = self._index_at(event.position().x())
        if hover != self._hover:
            self._hover = hover
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._index_at(event.position().x())
            self._set_from_user(0 if index == self._value else index)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        active = self._hover if self._hover > 0 else self._value
        ink = QColor(_widget_token(self, "ink"))
        empty = QColor(_widget_token(self, "rule"))
        step = self._STAR_SIZE + self._STAR_GAP
        for index in range(5):
            rect = QRectF(index * step, 0, self._STAR_SIZE, self._STAR_SIZE)
            path = self._star_path(rect.adjusted(1.5, 1.5, -1.5, -1.5))
            color = ink if index < active else empty
            painter.fillPath(path, color)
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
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
        painter.setPen(QPen(QColor(237, 237, 237, 13), 1.0))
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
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

    def __init__(self, parent: QWidget | None = None, *, cut: float = 14.0) -> None:
        super().__init__(parent)
        self._cut = cut
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, self._cut, corner="bottom-right")
        painter.fillPath(path, QColor(_widget_token(self, "panel")))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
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
    """Cut-corner panel behind an empty-state message, with drafting marks."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        if rect.width() <= 8 or rect.height() <= 8:
            painter.end()
            return
        path = _cut_path(rect, 22.0)
        painter.fillPath(path, QColor(_widget_token(self, "panel")))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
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
        # drafting registration mark, top-right
        cx, cy = rect.right() - 46, rect.top() + 42
        painter.drawLine(QPointF(cx - 10, cy), QPointF(cx + 10, cy))
        painter.drawLine(QPointF(cx, cy - 10), QPointF(cx, cy + 10))
        painter.drawEllipse(QPointF(cx, cy), 16.0, 16.0)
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, 9.0, corner="bottom-right")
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


class AccentTitle(QLabel):
    """A label with the signature yellow block at its left edge."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        if isinstance(text, QWidget) and parent is None:
            parent = text
            text = ""
        super().__init__(text, parent)
        self.setIndent(18)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.fillRect(2, 3, 8, max(0, self.height() - 6), QColor(_widget_token(self, "signal")))
        painter.end()
        super().paintEvent(event)


class BadgeLabel(QLabel):
    """Small painted status badge (replaces QSS dynamic-property rules)."""

    _ALERT_STATES = {
        "offline",
        "missing",
        "staged",
        "bookmark",
        "paused",
        "ended",
        "error",
    }

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(max(40, text_width(self.text(), self.font()) + 22), 24)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0, 0, -0.5, -1)
        state = str(self.property("state") or "")
        if state in self._ALERT_STATES:
            background, foreground = _widget_token(self, "signal"), _widget_token(self, "on_signal")
        else:
            background, foreground = _widget_token(self, "chip"), _widget_token(self, "ink2")
        path = _cut_path(rect, 5.0, corner="bottom-right")
        painter.fillPath(path, background)
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawPath(path)
        painter.setFont(self.font())
        painter.setPen(foreground)
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self.text())
        painter.end()


class CoverLabel(QLabel):
    """Hatched chip surface drawn before its pixmap or placeholder text."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.fillRect(rect, QColor(_widget_token(self, "chip")))
        hatch = QColor(_widget_token(self, "rule"))
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(QPen(hatch, 1.0))
        step = 12
        for offset in range(-int(rect.height()), int(rect.width() + rect.height()), step):
            painter.drawLine(
                QPointF(rect.left() + offset, rect.bottom()),
                QPointF(rect.left() + offset + rect.height(), rect.top()),
            )
        painter.restore()
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawRect(rect)
        painter.end()
        super().paintEvent(event)


class ThemedFrame(QFrame):
    """Flat surface frame for the player; role comes from its objectName."""

    _SURFACES: dict[str, tuple[str, str | None, str | None]] = {
        "playerControls": ("command", "top", "rule"),
        "playlistPanel": ("panel", "left", "rule"),
        "playlistFooter": ("paper", "top", "rule"),
        "playbackOptions": ("paper", "top", "rule"),
        "transportBar": ("panel", "top", "rule"),
        "sidePanel": ("panel", "left", "rule"),
    }

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        surface = self._SURFACES.get(self.objectName())
        if surface is None:
            super().paintEvent(event)
            return
        del event
        color_key, edge, edge_color_key = surface
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor(_widget_token(self, color_key)))
        if edge and edge_color_key:
            painter.setPen(QPen(QColor(_widget_token(self, edge_color_key)), 1.0))
            if edge == "top":
                painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())
            elif edge == "left":
                painter.drawLine(rect.left(), rect.top(), rect.left(), rect.bottom())
        painter.end()


class VideoSurface(QWidget):
    """Always-black viewing surface behind the native mpv window."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0d0d0d"))
        painter.end()
