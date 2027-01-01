"""Cut-corner, paint-only button controls (Endfield flavour)."""

from __future__ import annotations

from typing import ClassVar

from PySide6.QtCore import (
    QAbstractAnimation,
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QPushButton

from .features.theme import DEFAULT_LAYOUT_SPEC as LAYOUT
from .motion import WIPE_MS, animations_enabled, exit_duration, make_animation, mech_curve
from .paint_kit import (
    button_caret_extra,
    button_font,
    button_text,
    draw_button_label,
    draw_focus_keyline,
    elide,
    split_button_caret,
    text_width,
)
from .paint_kit import (
    cut_path as _cut_path,
)
from .paint_kit import ui_font as _font
from .paint_kit import widget_token as _widget_token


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

    def sizeHint(self) -> QSize:  # Qt override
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

    def minimumSizeHint(self) -> QSize:  # Qt override
        return self.sizeHint()

    def set_nav_count(self, count: int | None) -> None:
        """Show a right-aligned count inside a navigation button."""
        self._nav_count = "" if count is None else str(count)
        self.update()

    def nav_count(self) -> str:
        return self._nav_count

    # ------------------------------------------------------------------ motion
    def enterEvent(self, event: QEnterEvent) -> None:  # Qt override
        self._animate_wipe(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # Qt override
        self._animate_wipe(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # Qt override
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # Qt override
        super().mouseReleaseEvent(event)
        self.update()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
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

    def checkStateSet(self) -> None:  # Qt override
        super().checkStateSet()
        self._settle_toggled_face()

    def nextCheckState(self) -> None:  # Qt override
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
                return (
                    tok("paper"),
                    tok("ink2"),
                    tok("rule"),
                    LAYOUT.cut_control_small,
                )
            if pressed or hovered:
                return (
                    tok("danger"),
                    tok("paper"),
                    tok("danger"),
                    LAYOUT.cut_control_small,
                )
            return (
                tok("paper"),
                tok("danger"),
                tok("danger"),
                LAYOUT.cut_control_small,
            )
        if kind == "primary":
            if not enabled:
                return tok("chip"), tok("ink2"), tok("chip"), LAYOUT.cut_control_large
            if pressed:
                return tok("ink"), tok("paper"), tok("ink"), LAYOUT.cut_control_large
            if hovered:
                return (
                    tok("signal"),
                    tok("on_signal"),
                    tok("signal"),
                    LAYOUT.cut_control_large,
                )
            return tok("ink"), tok("paper"), tok("ink"), LAYOUT.cut_control_large
        if kind == "choice":
            if not enabled:
                return tok("chip"), tok("ink2"), tok("rule"), LAYOUT.cut_control_large
            if checked:
                return (
                    tok("signal"),
                    tok("on_signal"),
                    tok("signal"),
                    LAYOUT.cut_control_large,
                )
            if hovered:
                return tok("chip"), tok("ink"), tok("ink"), LAYOUT.cut_control_large
            return tok("paper"), tok("ink"), tok("rule"), LAYOUT.cut_control_large
        if not enabled:
            return tok("paper"), tok("ink2"), tok("rule"), LAYOUT.cut_control_small
        if checked:
            return tok("signal"), tok("on_signal"), tok("signal"), LAYOUT.cut_control_small
        if pressed:
            return tok("ink"), tok("paper"), tok("ink"), LAYOUT.cut_control_small
        if hovered:
            return tok("signal"), tok("on_signal"), tok("signal"), LAYOUT.cut_control_small
        return (
            tok("chip"),
            tok("ink"),
            tok("rule"),
            LAYOUT.cut_control if kind == "secondary" else LAYOUT.cut_control_small,
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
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
        painter.setPen(QPen(border, LAYOUT.border_width))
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
        painter.setPen(QPen(border, LAYOUT.border_width))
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
        path = _cut_path(rect, LAYOUT.cut_control_large, corner="bottom-right")
        # Explicit fill keeps the cut transparent to the parent rail.
        painter.fillPath(path, background)
        painter.setPen(QPen(border, LAYOUT.border_width))
        painter.drawPath(path)
        if not checked and not hovered:
            hairline = QColor(_widget_token(self, "command_line"))
            hairline.setAlpha(150)
            painter.setPen(QPen(hairline, LAYOUT.border_width))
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
                painter.fillPath(_cut_path(badge, LAYOUT.cut_badge), foreground)
                painter.setPen(QColor(_widget_token(self, "signal")))
            else:
                painter.setPen(QColor(_widget_token(self, "command_muted")))
            painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), count)

        if focused:
            draw_focus_keyline(
                painter, rect, cut=LAYOUT.cut_control_large, color=QColor(foreground)
            )
