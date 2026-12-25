"""Telemetry strip, signal bars and hairline dividers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from PySide6.QtCore import (
    QPointF,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .paint_kit import (
    TYPE_SCALE,
    elide,
    text_width,
)
from .paint_kit import (
    cut_path as _cut_path,
)
from .paint_kit import ui_font as _font
from .paint_kit import widget_token as _widget_token


class SignalBar(QWidget):
    """The three-colour signal rule at the top of the content page.

    The acid accent is reserved for fills that mark the current place or a
    number that needs attention; this 3 px rule is the only decoration the
    page header gets. It uses the same magenta / yellow / mint triplet as the
    proposal (the tokens live here, not in the shared palette).
    """

    COLORS: tuple[str, ...] = ("#FF00F0", "#FFFA00", "#00FFA2")
    HEIGHT = 3

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("signalBar")
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            painter.end()
            return
        count = len(self.COLORS)
        for index, color in enumerate(self.COLORS):
            left = round(width * index / count)
            right = round(width * (index + 1) / count)
            if right > left:
                painter.fillRect(left, 0, right - left, height, QColor(color))
        painter.end()


class _TelemetryColumn(NamedTuple):
    """Geometry of one readout in the inline telemetry strip."""

    left: float
    width: float
    label: str
    label_width: float
    value: str
    value_width: float
    value_x: float
    value_size: int
    separator_x: float | None


class TelemetryBar(QWidget):
    """Single-line whole-library readouts printed straight on the page paper.

    RV-12: the old 40 / 26 px hero strip made the five whole-library totals the
    largest text on every screen, repeated them on every category page and
    read as a dashboard header.  The strip is now one inline row of
    label / value fields using TYPE_SCALE: micro label (11 / 600, muted) and
    body value (15 / 800, ink), stepping the value down to 13 / 11 only when a
    narrow window needs it.  Cells are transparent on the paper, separated by
    hairlines, and only a non-zero "missing" value gets the signal block; zero
    offline / size values stay muted.
    """

    LABEL_SIZE = TYPE_SCALE["micro"]  # 11
    VALUE_SIZE = TYPE_SCALE["body"]  # 15
    MIN_VALUE_SIZE = TYPE_SCALE["micro"]  # 11
    MISSING_INDEX = 3  # data order: items, available, offline, missing, size
    MIN_HEIGHT = 28
    PREFERRED_HEIGHT = 28
    _LABEL_GAP = 5.0
    # 6 px either side of a hairline: 48 px of separators keeps the full ja
    # labels at 15 px inside the 504 px strip at the 1120 px minimum width.
    _SEP_PAD = 6.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("telemetryBar")
        self._cells: list[tuple[str, str]] = []
        self.setMinimumHeight(self.MIN_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_cells(self, cells: Sequence[tuple[str, str]]) -> None:
        self._cells = [(str(label), str(value)) for label, value in cells]
        self.update()

    def cells(self) -> tuple[tuple[str, str], ...]:
        return tuple(self._cells)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(520, self.PREFERRED_HEIGHT)

    @staticmethod
    def _is_zero(value: str) -> bool:
        """Whether a read-out (``000`` / ``0 B``) is an empty quantity."""
        return not value.strip("0. BKMGT")

    def _compute_columns(self, width: float) -> list[_TelemetryColumn]:
        cells = self._cells
        count = len(cells)
        if count == 0 or width <= 1.0:
            return []
        label_font = _font(self.LABEL_SIZE, 600)
        label_widths = [float(text_width(label, label_font)) for label, _ in cells]
        sep_total = 2.0 * self._SEP_PAD * (count - 1)
        value_size = self.MIN_VALUE_SIZE
        value_widths: list[float] = []
        for candidate in (self.VALUE_SIZE, TYPE_SCALE["small"], self.MIN_VALUE_SIZE):
            widths = [float(text_width(value, _font(candidate, 800))) for _, value in cells]
            if sum(
                lw + self._LABEL_GAP + vw for lw, vw in zip(label_widths, widths, strict=True)
            ) + sep_total <= (width):
                value_size = candidate
                value_widths = widths
                break
        else:
            value_size = self.MIN_VALUE_SIZE
            value_widths = [float(text_width(value, _font(value_size, 800))) for _, value in cells]
        natural = [
            lw + self._LABEL_GAP + vw for lw, vw in zip(label_widths, value_widths, strict=True)
        ]
        available = max(1.0, width - sep_total)
        total_natural = sum(natural)
        scale = min(1.0, available / total_natural) if total_natural > 0 else 1.0
        widths = [
            max(self._LABEL_GAP + vw + 2.0, nat * scale)
            for nat, vw in zip(natural, value_widths, strict=True)
        ]
        slack = available - sum(widths)
        if slack > 0 and count > 1:
            widths = [column_width + slack / count for column_width in widths]
        value_font = _font(value_size, 800)
        columns: list[_TelemetryColumn] = []
        x = 0.0
        for index, ((label, value), lw, vw, column_width) in enumerate(
            zip(cells, label_widths, value_widths, widths, strict=True)
        ):
            label_draw = label
            drawn_label_width = lw
            if lw + self._LABEL_GAP + vw > column_width:
                allowed = max(0.0, column_width - self._LABEL_GAP - vw)
                if allowed < lw:
                    label_draw = elide(label, label_font, allowed)
                    drawn_label_width = float(text_width(label_draw, label_font))
            value_x = x + drawn_label_width + self._LABEL_GAP
            value_draw = value
            drawn_value_width = vw
            if value_x + vw > x + column_width:
                allowed_value = max(0.0, x + column_width - value_x)
                value_draw = elide(value, value_font, allowed_value)
                drawn_value_width = float(text_width(value_draw, value_font))
            separator_x = x + column_width + self._SEP_PAD if index < count - 1 else None
            columns.append(
                _TelemetryColumn(
                    left=x,
                    width=column_width,
                    label=label_draw,
                    label_width=drawn_label_width,
                    value=value_draw,
                    value_width=drawn_value_width,
                    value_x=value_x,
                    value_size=value_size,
                    separator_x=separator_x,
                )
            )
            x += column_width + 2.0 * self._SEP_PAD
        return columns

    def column_spans(
        self, width: float | None = None
    ) -> list[tuple[float, float, float, float, int]]:
        """Return ``(left, width, value_x, value_width, value_size)`` per cell."""
        target = self.width() if width is None else float(width)
        return [
            (col.left, col.width, col.value_x, col.value_width, col.value_size)
            for col in self._compute_columns(target)
        ]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        columns = self._compute_columns(float(self.width()))
        if not columns:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        height = float(self.height())
        ink = QColor(_widget_token(self, "ink"))
        muted = QColor(_widget_token(self, "ink2"))
        rule = QColor(_widget_token(self, "rule"))
        signal = QColor(_widget_token(self, "signal"))
        on_signal = QColor(_widget_token(self, "on_signal"))
        label_font = _font(self.LABEL_SIZE, 600)
        for index, column in enumerate(columns):
            if column.separator_x is not None:
                painter.setPen(QPen(rule, 1.0))
                painter.drawLine(
                    QPointF(column.separator_x, 6.0), QPointF(column.separator_x, height - 6.0)
                )
            painter.setFont(label_font)
            painter.setPen(muted)
            painter.drawText(
                QRectF(column.left, 0.0, column.width, height),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                column.label,
            )
            original = self._cells[index][1]
            value_font = _font(column.value_size, 800)
            metrics = QFontMetrics(value_font)
            attention = index == self.MISSING_INDEX and not self._is_zero(original)
            if attention:
                block = QRectF(
                    column.value_x - 4.0,
                    (height - (metrics.height() + 2.0)) / 2.0,
                    column.value_width + 8.0,
                    metrics.height() + 2.0,
                )
                painter.fillPath(_cut_path(block, 4.0), signal)
                value_color = on_signal
            elif index in (2, 4) and self._is_zero(original):
                value_color = muted
            else:
                value_color = ink
            painter.setFont(value_font)
            painter.setPen(value_color)
            painter.drawText(
                QRectF(
                    column.value_x,
                    0.0,
                    max(column.value_width, column.left + column.width - column.value_x),
                    height,
                ),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                column.value,
            )
        painter.end()


class Hairline(QWidget):
    """A one-pixel rule painted from the theme tokens (no style sheet needed)."""

    def __init__(self, parent: QWidget | None = None, *, vertical: bool = False) -> None:
        super().__init__(parent)
        if vertical:
            self.setFixedWidth(1)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedHeight(1)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(_widget_token(self, "rule")))
        painter.end()
