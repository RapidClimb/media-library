"""Custom-painted Endfield controls and chrome.

The application deliberately uses no Qt style sheets. These widgets paint the
shell: cut-corner buttons, the dark command rail, the telemetry strip, search
field, banners and painted surfaces. The widget hierarchy and click behaviour
stay ordinary Qt so accessibility, keyboard navigation and tests keep working.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import ClassVar, NamedTuple

from PySide6.QtCore import (
    QAbstractAnimation,
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QPushButton, QSizePolicy, QWidget

from .motion import WIPE_MS, animations_enabled, exit_duration, make_animation, mech_curve
from .paint_kit import (
    TYPE_SCALE,
    button_caret_extra,
    button_font,
    button_text,
    draw_button_label,
    draw_corner_brackets,
    draw_focus_keyline,
    elide,
    elide_middle,
    split_button_caret,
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
    "ElidedLabel",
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
    "set_button_role",
]


def set_button_role(button: QWidget, role: str) -> None:
    """Switch a button between ``primaryButton`` and ``secondaryButton`` live.

    RV-11: multi-step dialogs keep one primary emphasis by moving it to the
    next step as soon as that step becomes available (analyse → confirm,
    find candidates → relink).  The role is the objectName, so the button is
    re-polished to pick up the primary font metrics and size hint again.
    """
    if button.objectName() == role:
        return
    button.setObjectName(role)
    style = button.style()
    if style is not None:
        style.unpolish(button)
        style.polish(button)
    button.updateGeometry()
    button.update()


class ChamferButton(QPushButton):
    """A button painted as a cut-corner block; the role comes from objectName."""

    _NAV: ClassVar[set[str]] = {"navButton", "settingsSidebarButton", "settingsNavButton"}
    _CHOICE: ClassVar[set[str]] = {"themeChoiceButton"}
    _WIPE: ClassVar[set[str]] = {"primary", "secondary", "mini", "filterChip"}

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._nav_count = ""
        # 0 is the resting face, 1 is the full signal face. The animation is a
        # child of the button so it can never outlive the widget.
        self._wipe_progress = 0.0
        self._wipe_animation = make_animation(
            self, start=0.0, end=1.0, duration_ms=WIPE_MS, curve=mech_curve()
        )
        self._wipe_animation.valueChanged.connect(self._on_wipe_value)
        self._wipe_animation.finished.connect(self._on_wipe_finished)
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
        if name == "miniButton" or name == "filterChip":
            return "mini"
        if name == "dangerButton":
            return "danger"
        return "secondary"

    def _measure_font(self, text: str = ""):
        if self._kind() == "mini":
            return button_font(text, size=11, weight=600)
        return button_font(text, size=13, weight=700)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        kind = self._kind()
        if kind == "nav":
            return QSize(196, 42 if self.objectName() != "navButton" else 44)
        if kind == "choice":
            return QSize(200, 52)
        text = button_text(self.text())
        label, _has_caret = split_button_caret(text)
        width = text_width(label, self._measure_font(label)) + 34
        width += int(round(button_caret_extra(text)))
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

    # ------------------------------------------------------------------ motion
    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt override
        self._animate_wipe(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        self._animate_wipe(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        super().mouseReleaseEvent(event)
        self.update()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self._wipe_animation.stop()
            self._wipe_progress = 0.0
            self.update()
            # A button re-enabled under the pointer should show its hover
            # wipe face again rather than waiting for a fresh enterEvent.
            if self.isEnabled() and self.underMouse():
                self._animate_wipe(1.0)

    def _settle_toggled_face(self) -> None:
        """Stop a running wipe once a checkable button toggles."""
        if self.isCheckable() and self._kind() in self._WIPE:
            self._wipe_animation.stop()
            self._wipe_progress = 1.0 if self.underMouse() else 0.0
            self.update()

    def checkStateSet(self) -> None:  # noqa: N802 - Qt override
        super().checkStateSet()
        self._settle_toggled_face()

    def nextCheckState(self) -> None:  # noqa: N802 - Qt override
        # QAbstractButton toggles user clicks / Space through nextCheckState,
        # not checkStateSet; settle the wipe here as well.
        super().nextCheckState()
        self._settle_toggled_face()

    def _on_wipe_value(self, value: float) -> None:
        self._wipe_progress = min(1.0, max(0.0, float(value)))
        self.update()

    def _on_wipe_finished(self) -> None:
        self._wipe_progress = float(self._wipe_animation.endValue())
        self.update()

    def _animate_wipe(self, target: float) -> None:
        """Move the wipe towards *target*, or jump there when motion is off."""
        animation = self._wipe_animation
        kind = self._kind()
        if kind not in self._WIPE:
            animation.stop()
            self.update()
            return
        if not self.isEnabled():
            animation.stop()
            self._wipe_progress = 0.0
            self.update()
            return
        target = min(1.0, max(0.0, float(target)))
        if self.isChecked():
            # Checked buttons stay a solid yellow block; never wipe into it.
            animation.stop()
            self._wipe_progress = target
            self.update()
            return
        if (
            animation.state() == QAbstractAnimation.State.Running
            and float(animation.endValue()) == target
        ):
            return
        if not animations_enabled():
            animation.stop()
            self._wipe_progress = target
            self.update()
            return
        if self._wipe_progress == target:
            animation.stop()
            self.update()
            return
        duration = WIPE_MS if target > self._wipe_progress else exit_duration(WIPE_MS)
        animation.stop()
        animation.setStartValue(self._wipe_progress)
        animation.setEndValue(target)
        animation.setDuration(duration)
        animation.start()
        self.update()

    # ------------------------------------------------------------------ painting
    def _colors(
        self, *, kind: str, hovered: bool, pressed: bool, checked: bool, enabled: bool
    ) -> tuple[QColor, QColor, QColor, float]:
        def tok(key: str) -> QColor:
            return _widget_token(self, key)

        if kind == "danger":
            # Red is reserved for destructive actions: paper face, danger
            # hairline and label; hover / press fill with danger and switch
            # the label to the paper colour for contrast.
            if not enabled:
                return tok("paper"), tok("ink2"), tok("rule"), 5.0
            if pressed or hovered:
                return tok("danger"), tok("paper"), tok("danger"), 5.0
            return tok("paper"), tok("danger"), tok("danger"), 5.0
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
        focused = self.hasFocus()
        if kind == "nav":
            self._paint_nav(
                painter,
                rect,
                hovered=self.underMouse(),
                checked=checked,
                focused=focused,
            )
            painter.end()
            return

        text = button_text(self.text())
        if kind in self._WIPE:
            self._paint_wipe_face(
                painter,
                rect,
                kind=kind,
                text=text,
                enabled=self.isEnabled(),
                pressed=self.isDown(),
                checked=checked,
                focused=focused,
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

        if kind == "choice":
            self._paint_choice(painter, rect, text, foreground, checked)
        else:
            font = _font(13, 800 if kind == "primary" else 700)
            painter.setFont(font)
            painter.setPen(foreground)
            draw_button_label(painter, rect, text, font, foreground)
        if focused:
            draw_focus_keyline(painter, rect, cut=cut, color=foreground)
        painter.end()

    @staticmethod
    def _paint_button_layer(
        painter: QPainter,
        rect: QRectF,
        text: str,
        font: QFont,
        colors: tuple[QColor, QColor, QColor, float],
        *,
        focused: bool,
    ) -> None:
        background, foreground, border, cut = colors
        path = _cut_path(rect, cut)
        painter.fillPath(path, background)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        painter.setFont(font)
        painter.setPen(foreground)
        draw_button_label(painter, rect, text, font, foreground)
        if focused:
            draw_focus_keyline(painter, rect, cut=cut, color=foreground)

    def _paint_wipe_face(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        kind: str,
        text: str,
        enabled: bool,
        pressed: bool,
        checked: bool,
        focused: bool,
    ) -> None:
        font = button_font(text, size=13, weight=800 if kind == "primary" else 700)

        def colors(*, hovered: bool = False, is_pressed: bool = False, is_checked: bool = False):
            return self._colors(
                kind=kind,
                hovered=hovered,
                pressed=is_pressed,
                checked=is_checked,
                enabled=enabled,
            )

        if not enabled:
            self._paint_button_layer(painter, rect, text, font, colors(), focused=focused)
            return
        if checked:
            layer = colors(is_checked=True)
            self._paint_button_layer(painter, rect, text, font, layer, focused=focused)
            return
        if pressed:
            layer = colors(is_pressed=True)
            self._paint_button_layer(painter, rect, text, font, layer, focused=focused)
            return

        rest = colors()
        progress = min(1.0, max(0.0, self._wipe_progress))
        if progress <= 0.0:
            self._paint_button_layer(painter, rect, text, font, rest, focused=focused)
            return
        hover = colors(hovered=True)
        if progress >= 1.0:
            self._paint_button_layer(painter, rect, text, font, hover, focused=focused)
            return

        # Mid-wipe: the rest face stays on the right, the hover face is clipped
        # to the left share. Each side paints its own text colour, so the label
        # never lands as pale paper on the yellow wipe.
        rest_background, rest_foreground, rest_border, rest_cut = rest
        hover_background, hover_foreground, hover_border, hover_cut = hover
        cut = rest_cut + (hover_cut - rest_cut) * progress
        edge = rect.left() + rect.width() * progress
        painter.save()
        painter.setClipRect(
            QRectF(edge, rect.top() - 1.0, rect.right() - edge + 1.0, rect.height() + 2.0)
        )
        self._paint_button_layer(
            painter,
            rect,
            text,
            font,
            (rest_background, rest_foreground, rest_border, cut),
            focused=focused,
        )
        painter.restore()
        painter.save()
        painter.setClipRect(
            QRectF(
                rect.left() - 1.0,
                rect.top() - 1.0,
                edge - rect.left() + 2.0,
                rect.height() + 2.0,
            )
        )
        self._paint_button_layer(
            painter,
            rect,
            text,
            font,
            (hover_background, hover_foreground, hover_border, cut),
            focused=focused,
        )
        painter.restore()

    @staticmethod
    def _paint_choice(
        painter: QPainter,
        rect: QRectF,
        text: str,
        foreground: QColor,
        checked: bool,
    ) -> None:
        font = button_font(text, size=13, weight=700)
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
        if self.objectName() in {"navButton", "settingsNavButton"}:
            # Numbered catalogue rows: "01 界面" paints the number as the code
            # column and the text after it as the label (the settings nav
            # reuses the same painted row as the main library navigation).
            parts = raw.split(None, 1)
            if len(parts) == 2 and parts[0].isdigit():
                code, label = parts[0], parts[1]
            elif self.objectName() == "settingsNavButton":
                code = "UI"
        elif self.objectName() == "settingsSidebarButton":
            code = "CFG"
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
        label_font = button_font(label, size=13, weight=800 if checked else 600)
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(_widget_token(self, "rule")))
        painter.end()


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

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, 8.0)
        painter.fillPath(path, QColor(_widget_token(self, "chip")))
        if self._alert:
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
    """Cut-corner panel behind an empty-state message.

    Carries the signal corner tab and a faint bottom-left hatch block.  The
    former top-right crosshair/circle drafting mark was removed (RV-16): the
    Endfield language does not use crosshair marks, and the mark was so faint
    it only existed in code.
    """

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

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        layout = self.layout()
        if layout is None:
            return super().sizeHint()
        hint = layout.sizeHint()
        if not layout.hasHeightForWidth():
            return hint
        width = self.width() if self.width() > 1 else hint.width()
        return QSize(hint.width(), layout.heightForWidth(width))

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        layout = self.layout()
        if layout is None:
            return super().heightForWidth(width)
        if layout.hasHeightForWidth():
            return layout.heightForWidth(width)
        return layout.sizeHint().height()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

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
    """A plain page-title label (kept as a distinct type for object names).

    The decorative yellow block that used to sit at the left edge was removed
    with the P3 accent reduction: signal yellow is a fill for current/attention
    states, not an ornament beside headings.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        if isinstance(text, QWidget) and parent is None:
            parent = text
            text = ""
        super().__init__(text, parent)


class BadgeLabel(QLabel):
    """Small painted status badge (replaces QSS dynamic-property rules)."""

    _FLAG_STATES: ClassVar[set[str]] = {"offline", "missing", "error"}
    _ALERT_STATES: ClassVar[set[str]] = {
        "offline",
        "missing",
        "staged",
        "bookmark",
        "paused",
        "ended",
        "error",
    }

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        extra = 14 if str(self.property("state") or "") in self._FLAG_STATES else 0
        return QSize(max(40, text_width(self.text(), self.font()) + 22 + extra), 24)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0, 0, -0.5, -1)
        state = str(self.property("state") or "")
        flagged = state in self._FLAG_STATES
        if flagged:
            background, foreground = _widget_token(self, "signal"), _widget_token(self, "on_signal")
        else:
            background, foreground = _widget_token(self, "chip"), _widget_token(self, "ink2")
        path = _cut_path(rect, 5.0, corner="bottom-right")
        painter.fillPath(path, background)
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawPath(path)
        painter.setFont(self.font())
        painter.setPen(foreground)
        text_rect = self.rect()
        if flagged:
            # Yellow flag only for true attention states; the flag shape means
            # the status is not conveyed by colour alone.
            left = rect.left() + 9.0
            top = rect.top() + 6.0
            painter.drawLine(QPointF(left, top), QPointF(left, rect.bottom() - 5.0))
            painter.setBrush(foreground)
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(left, top),
                        QPointF(left + 9.0, top + 2.5),
                        QPointF(left, top + 5.0),
                    ]
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            text_rect = self.rect().adjusted(13, 0, 0, 0)
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignCenter), self.text())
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


class ElidedLabel(QLabel):
    """Single-line label that middle-elides long paths without widening layouts.

    ``text()`` still returns the full source string, while the painted label
    uses the available width. Set the full value as tooltip or accessible name
    by the caller when the complete value should remain discoverable.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideMiddle,
    ) -> None:
        super().__init__(parent)
        self._full_text = ""
        self._elide_mode = mode
        self.setWordWrap(False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        self._full_text = str(text)
        self._apply_elision()

    def text(self) -> str:
        return self._full_text

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._apply_elision()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._apply_elision()

    def _apply_elision(self) -> None:
        width = max(0.0, float(self.contentsRect().width()))
        if self._elide_mode == Qt.TextElideMode.ElideMiddle:
            shown = elide_middle(self._full_text, self.font(), width)
        else:
            shown = elide(self._full_text, self.font(), width)
        QLabel.setText(self, shown)


class ThemedFrame(QFrame):
    """Flat surface frame for the player; role comes from its objectName."""

    _SURFACES: ClassVar[dict[str, tuple[str, str | None, str | None]]] = {
        "playerControls": ("command", "top", "rule"),
        "playlistPanel": ("panel", "left", "rule"),
        "nowPlayingBlock": ("paper", "bottom", "rule"),
        "playlistFooter": ("paper", "top", "rule"),
        "playbackOptions": ("paper", "top", "rule"),
        "chaptersPanel": ("panel", "top", "rule"),
        "transportBar": ("panel", "top", "rule"),
        "sidePanel": ("panel", "left", "rule"),
        "readerPaper": ("panel", "all", "rule"),
        "readerToc": ("panel", "right", "rule"),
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
            elif edge == "right":
                painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
            elif edge == "all":
                pen = QPen(QColor(_widget_token(self, edge_color_key)), 1.0)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.end()


class VideoSurface(QWidget):
    """Always-black viewing surface behind the native mpv window."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), _widget_token(self, "command"))
        painter.end()
