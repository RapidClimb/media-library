"""A QProxyStyle that paints standard controls without any Qt style sheets.

The application uses Fusion as a fallback for uncommon controls. This style
draws the controls that make up the Endfield look: flat cut-corner buttons,
square inputs, check boxes, combo boxes, scroll bars, sliders, progress bars
and tool buttons. It reads the active Endfield tokens and honours a
``endfieldTheme`` property on a dialog (used by the always-dark player).
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QProxyStyle,
    QStyle,
    QStyleOption,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStyleOptionProgressBar,
    QStyleOptionSlider,
    QStyleOptionToolButton,
    QWidget,
)

from .endfield import endfield_tokens, token_color
from .paint_kit import (
    button_font,
    button_text,
    draw_corner_brackets,
    draw_focus_keyline,
    elide,
    text_width,
    widget_theme,
)
from .paint_kit import cut_path as _cut_path
from .paint_kit import ui_font as _font


def _theme_for_widget(widget: QWidget | None) -> str:
    return widget_theme(widget)


def _tok(widget: QWidget | None, key: str) -> str:
    return token_color(key, _theme_for_widget(widget))


def endfield_palette(theme: str | None = None) -> QPalette:
    """Build a complete light or dark palette for the Endfield tokens."""
    if theme not in {"default", "dark"}:
        from .theme import active_theme

        theme = active_theme()
    t = endfield_tokens(theme)
    pal = QPalette()
    group = QPalette.ColorGroup
    role = QPalette.ColorRole
    for g in (group.Active, group.Inactive, group.Disabled):
        pal.setColor(g, role.Window, QColor(t["paper"]))
        pal.setColor(g, role.WindowText, QColor(t["ink"] if g != group.Disabled else t["ink2"]))
        pal.setColor(g, role.Base, QColor(t["panel"]))
        pal.setColor(g, role.AlternateBase, QColor(t["chip"]))
        pal.setColor(g, role.ToolTipBase, QColor(t["command"]))
        pal.setColor(g, role.ToolTipText, QColor(t["command_text"]))
        pal.setColor(g, role.Text, QColor(t["ink"] if g != group.Disabled else t["ink2"]))
        pal.setColor(g, role.Button, QColor(t["chip"]))
        pal.setColor(g, role.ButtonText, QColor(t["ink"] if g != group.Disabled else t["ink2"]))
        pal.setColor(g, role.BrightText, QColor(t["on_signal"]))
        pal.setColor(g, role.Highlight, QColor(t["signal"]))
        pal.setColor(g, role.HighlightedText, QColor(t["on_signal"]))
        pal.setColor(g, role.Light, QColor(t["panel"]))
        pal.setColor(g, role.Midlight, QColor(t["rule"]))
        pal.setColor(g, role.Mid, QColor(t["rule"]))
        pal.setColor(g, role.Dark, QColor(t["ink2"]))
        pal.setColor(g, role.Shadow, QColor(t["ink2"]))
        pal.setColor(g, role.Link, QColor(t["ink"]))
        pal.setColor(g, role.LinkVisited, QColor(t["ink2"]))
        pal.setColor(g, role.PlaceholderText, QColor(t["ink2"]))
    return pal


class EndfieldStyle(QProxyStyle):
    """Paint Endfield controls using QPainter; no QSS involved."""

    def __init__(self) -> None:
        super().__init__("Fusion")

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _state(option: QStyleOption | None, flag: QStyle.StateFlag) -> bool:
        return bool(option is not None and option.state & flag)

    # ------------------------------------------------------------------ metrics
    def sizeFromContents(  # noqa: N802 - Qt override
        self,
        contents_type: QStyle.ContentsType,
        option: QStyleOption,
        size: QSize,
        widget: QWidget | None = None,
    ) -> QSize:
        ct = QStyle.ContentsType
        if contents_type == ct.CT_PushButton:
            # _draw_push_button paints with ui_font(13, ...) and keeps a
            # 12 px horizontal text margin.  Sizing from the widget's default
            # 10 pt font plus 8 px made ordinary QPushButton instances (notably
            # QMessageBox's standard Yes/No/OK buttons) too narrow, so their
            # labels were elided to an unreadable ellipsis.
            opt = QStyleOptionButton(option)
            label = button_text(opt.text)
            if label:
                primary = widget is not None and widget.objectName() == "primaryButton"
                painted_font = button_font(label, size=13, weight=800 if primary else 600)
                size.setWidth(max(size.width() + 8, text_width(label, painted_font) + 24))
            else:
                size.setWidth(size.width() + 8)
            size.setHeight(max(size.height(), 34))
        elif contents_type == ct.CT_LineEdit:
            size.setHeight(max(size.height(), 36))
        elif contents_type == ct.CT_ComboBox:
            size.setHeight(max(size.height(), 34))
            combo_option = QStyleOptionComboBox(option)
            font = widget.font() if widget is not None else QApplication.font()
            size.setWidth(
                max(size.width(), text_width(combo_option.currentText or "", font) + 44, 72)
            )
        elif contents_type == ct.CT_SpinBox:
            # Keep QSpinBox on the same 34 px control row as combos and inputs
            # and give its value / step buttons a readable minimum width.
            size.setHeight(max(size.height(), 34))
            size.setWidth(max(size.width(), 76))
        elif contents_type == ct.CT_ScrollBar:
            if size.width() > size.height():
                size.setHeight(max(size.height(), 10))
            else:
                size.setWidth(max(size.width(), 10))
        elif contents_type == ct.CT_ItemViewItem:
            size.setHeight(max(size.height() + 8, 30))
        elif contents_type in (ct.CT_CheckBox, ct.CT_RadioButton):
            opt = QStyleOptionButton(option)
            font = widget.font() if widget is not None else QApplication.font()
            size.setHeight(max(size.height(), QFontMetrics(font).height() + 4, 24))
            label_width = self._button_label_width(button_text(opt.text), font)
            icon_width = (opt.iconSize.width() + 4) if not opt.icon.isNull() else 0
            size.setWidth(max(18, 16 + 6 + icon_width + label_width + 6))
        else:
            # Unhandled contents types MUST be delegated to the base style.
            # QComboBox popups (and QMenu) size their items via CT_MenuItem;
            # returning the caller's placeholder QSize (e.g. 640x480) makes
            # every popup item enormous and the dropdown unusable.
            return self.baseStyle().sizeFromContents(contents_type, option, size, widget)
        return size

    def subElementRect(  # noqa: N802 - Qt override
        self,
        element: QStyle.SubElement,
        option: QStyleOption,
        widget: QWidget | None = None,
    ) -> QRect:
        rect = super().subElementRect(element, option, widget)
        if element == QStyle.SubElement.SE_LineEditContents:
            return rect.adjusted(8, 0, -8, 0)
        se = QStyle.SubElement
        if element in {se.SE_CheckBoxClickRect, se.SE_RadioButtonClickRect}:
            return option.rect
        if element in {
            se.SE_CheckBoxIndicator,
            se.SE_RadioButtonIndicator,
        }:
            return QRect(
                int(option.rect.left() + 1),
                int(option.rect.center().y() - 8),
                16,
                16,
            )
        if element in {se.SE_CheckBoxContents, se.SE_RadioButtonContents}:
            return option.rect.adjusted(23, 0, 0, 0)
        return rect

    # ------------------------------------------------------------------ primitives
    def drawPrimitive(  # noqa: N802 - Qt override
        self,
        element: QStyle.PrimitiveElement,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        pe = QStyle.PrimitiveElement
        if element == pe.PE_PanelLineEdit:
            self._draw_input_panel(option, painter, widget)
            return
        if element == pe.PE_IndicatorCheckBox:
            self._draw_check_indicator(option, painter, widget, radio=False)
            return
        if element == pe.PE_IndicatorRadioButton:
            self._draw_check_indicator(option, painter, widget, radio=True)
            return
        if element == pe.PE_PanelItemViewItem:
            self._draw_item_panel(option, painter, widget)
            return
        if element == pe.PE_FrameFocusRect:
            # Endfield focus is a set of four registration brackets rather
            # than the legacy dotted rectangle. On a selected row the fill is
            # signal yellow, so the brackets use the ink-on-signal colour
            # instead of trace (which equals signal in the dark theme).
            selected = self._state(option, QStyle.StateFlag.State_Selected)
            draw_corner_brackets(
                painter,
                QRectF(option.rect).adjusted(1.5, 1.5, -1.5, -1.5),
                color=QColor(_tok(widget, "on_signal" if selected else "trace")),
            )
            return
        if element == pe.PE_PanelButtonTool:
            self._draw_tool_panel(option, painter, widget)
            return
        if element == pe.PE_IndicatorArrowDown:
            self._draw_chevron(painter, QRectF(option.rect), widget)
            return
        if element == pe.PE_IndicatorArrowRight:
            self._draw_chevron(painter, QRectF(option.rect), widget, right=True)
            return
        super().drawPrimitive(element, option, painter, widget)

    def _draw_input_panel(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        state = QStyle.StateFlag
        rect = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)
        focused = self._state(option, state.State_HasFocus)
        hovered = self._state(option, state.State_MouseOver)
        enabled = self._state(option, state.State_Enabled)
        background = _tok(widget, "panel") if enabled else _tok(widget, "chip")
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(rect, QColor(background))
        active = enabled and (focused or hovered)
        painter.setPen(QPen(QColor(_tok(widget, "ink") if active else _tok(widget, "rule")), 1.0))
        painter.drawRect(rect)
        if enabled and focused:
            # A trace underline marks the active field: ink on light paper,
            # yellow in the dark theme. Signal is never used as a line.
            painter.fillRect(
                QRectF(rect.left() + 1, rect.bottom() - 3, rect.width() - 2, 3),
                QColor(_tok(widget, "trace")),
            )
        painter.restore()

    def _draw_check_indicator(
        self,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None,
        *,
        radio: bool,
    ) -> None:
        state = QStyle.StateFlag
        enabled = self._state(option, state.State_Enabled)
        checked = self._state(option, state.State_On) or self._state(option, state.State_NoChange)
        rect = QRectF(option.rect)
        # Use a consistent 16px square no matter which control asks.
        rect.setSize(QRectF(0, 0, 16, 16).size())
        rect.moveCenter(QRectF(option.rect).center())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if checked:
            fill = _tok(widget, "signal") if enabled else _tok(widget, "rule")
            border = _tok(widget, "signal") if enabled else _tok(widget, "rule")
        else:
            fill = _tok(widget, "panel") if enabled else _tok(widget, "chip")
            border = _tok(widget, "ink2") if enabled else _tok(widget, "rule")
        if radio:
            path = _cut_path(rect, 0.0)
        else:
            path = _cut_path(rect, 3.0)
        painter.fillPath(path, QColor(fill))
        painter.setPen(QPen(QColor(border), 1.0))
        painter.drawPath(path)
        if checked:
            painter.setPen(QPen(QColor(_tok(widget, "on_signal")), 1.8))
            if radio:
                inner = rect.adjusted(4.5, 4.5, -4.5, -4.5)
                painter.fillRect(inner, QColor(_tok(widget, "on_signal")))
            else:
                painter.drawLine(
                    rect.left() + 3.5,
                    rect.center().y(),
                    rect.center().x() - 0.5,
                    rect.bottom() - 4.0,
                )
                painter.drawLine(
                    rect.center().x() - 0.5,
                    rect.bottom() - 4.0,
                    rect.right() - 3.0,
                    rect.top() + 4.0,
                )
        painter.restore()

    def _draw_item_panel(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        state = QStyle.StateFlag
        selected = self._state(option, state.State_Selected)
        hovered = self._state(option, state.State_MouseOver)
        if not selected and not hovered:
            # list panels are already the base palette; only draw active rows
            return
        painter.save()
        if selected:
            painter.fillRect(option.rect, QColor(_tok(widget, "signal")))
        else:
            painter.fillRect(option.rect, QColor(_tok(widget, "chip")))
        painter.restore()

    def _draw_tool_panel(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        state = QStyle.StateFlag
        if not (
            self._state(option, state.State_MouseOver)
            or self._state(option, state.State_Sunken)
            or self._state(option, state.State_On)
        ):
            return
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        painter.save()
        if self._state(option, state.State_On) or self._state(option, state.State_Sunken):
            color = _tok(widget, "signal")
            painter.fillRect(rect, QColor(color))
        else:
            painter.fillRect(rect, QColor(_tok(widget, "chip")))
        painter.restore()

    @staticmethod
    def _draw_chevron(
        painter: QPainter,
        rect: QRectF,
        widget: QWidget | None,
        *,
        right: bool = False,
    ) -> None:
        painter.save()
        pen = QPen(QColor(_tok(widget, "ink")), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        cx, cy = rect.center().x(), rect.center().y()
        if right:
            painter.drawLine(cx - 3, cy - 4, cx + 1, cy)
            painter.drawLine(cx + 1, cy, cx - 3, cy + 4)
        else:
            painter.drawLine(cx - 4, cy - 2, cx, cy + 2)
            painter.drawLine(cx, cy + 2, cx + 4, cy - 2)
        painter.restore()

    # ------------------------------------------------------------------ controls
    @staticmethod
    def _button_label_width(text: str, font) -> int:
        """Measure checkbox/radio text; fallback CJK widths need an explicit estimate."""
        return text_width(text, font)

    def _draw_check_label(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None, *, radio: bool
    ) -> None:
        opt = QStyleOptionButton(option)
        rect = QRectF(opt.rect)
        enabled = self._state(option, QStyle.StateFlag.State_Enabled)
        indicator_option = QStyleOptionButton(opt)
        indicator_option.rect = QRect(int(rect.left() + 1), int(rect.center().y() - 8), 16, 16)
        self._draw_check_indicator(indicator_option, painter, widget, radio=radio)
        painter.save()
        x = rect.left() + 1 + 16 + 6
        if not opt.icon.isNull():
            mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
            icon_size = opt.iconSize if opt.iconSize.isValid() else QSize(12, 12)
            pixmap = opt.icon.pixmap(icon_size, mode)
            if not pixmap.isNull():
                painter.drawPixmap(
                    int(x),
                    int(rect.center().y() - pixmap.height() / 2),
                    pixmap,
                )
                x += pixmap.width() + 4
        font = widget.font() if widget is not None else QApplication.font()
        painter.setFont(font)
        painter.setPen(QColor(_tok(widget, "ink") if enabled else _tok(widget, "ink2")))
        text = button_text(opt.text)
        if text:
            painter.drawText(
                QRectF(x, rect.top(), max(0.0, rect.right() - x - 1), rect.height()),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elide(text, font, max(0.0, rect.right() - x - 2)),
            )
        if self._state(option, QStyle.StateFlag.State_HasFocus):
            painter.setPen(QPen(QColor(_tok(widget, "trace")), 2.0))
            painter.drawLine(
                QPointF(rect.left() + 1, rect.bottom() - 0.5),
                QPointF(rect.right() - 1, rect.bottom() - 0.5),
            )
        painter.restore()

    def drawControl(  # noqa: N802 - Qt override
        self,
        element: QStyle.ControlElement,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        ce = QStyle.ControlElement
        if element == ce.CE_CheckBox:
            self._draw_check_label(option, painter, widget, radio=False)
            return
        if element == ce.CE_RadioButton:
            self._draw_check_label(option, painter, widget, radio=True)
            return
        if element == ce.CE_PushButton:
            self._draw_push_button(option, painter, widget)
            return
        if element == ce.CE_ComboBoxLabel:
            # QComboBox paints CC_ComboBox first and then asks for the label
            # separately. Drawing the text only here avoids painting every
            # combo text twice (which made glyphs look bold and overlapped).
            self._draw_combo_label(option, painter, widget)
            return
        if element == ce.CE_ProgressBarGroove:
            painter.save()
            painter.fillRect(option.rect, QColor(_tok(widget, "chip")))
            painter.restore()
            return
        if element == ce.CE_ProgressBarContents:
            self._draw_progress(option, painter, widget)
            return
        if element == ce.CE_ProgressBarLabel:
            return
        super().drawControl(element, option, painter, widget)

    def _draw_push_button(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        state = QStyle.StateFlag
        opt = QStyleOptionButton(option)
        enabled = self._state(option, state.State_Enabled)
        hovered = self._state(option, state.State_MouseOver)
        pressed = self._state(option, state.State_Sunken)
        checked = self._state(option, state.State_On)
        name = widget.objectName() if widget is not None else ""
        primary = name == "primaryButton"
        flashing = bool(widget.property("activityFlash")) if widget is not None else False
        if not enabled:
            bg, fg, border = _tok(widget, "chip"), _tok(widget, "ink2"), _tok(widget, "rule")
        elif flashing:
            bg, fg, border = (
                _tok(widget, "signal"),
                _tok(widget, "on_signal"),
                _tok(widget, "signal"),
            )
        elif checked or hovered:
            bg, fg, border = (
                _tok(widget, "signal"),
                _tok(widget, "on_signal"),
                _tok(widget, "signal"),
            )
        elif primary or pressed:
            bg, fg, border = _tok(widget, "ink"), _tok(widget, "paper"), _tok(widget, "ink")
        else:
            bg, fg, border = _tok(widget, "chip"), _tok(widget, "ink"), _tok(widget, "rule")
        rect = QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, 7.0, corner="bottom-right")
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillPath(path, QColor(bg))
        painter.setPen(QPen(QColor(border), 1.0))
        painter.drawPath(path)
        label = button_text(opt.text)
        font = button_font(label, size=13, weight=800 if primary else 600)
        painter.setFont(font)
        painter.setPen(QColor(fg))
        painter.drawText(
            rect,
            int(Qt.AlignmentFlag.AlignCenter),
            elide(label, font, max(0.0, rect.width() - 12)),
        )
        if self._state(option, state.State_HasFocus):
            # Reuse the painted foreground so the keyline stays legible on
            # every fill: chip, ink (primary/pressed) and signal (hover/checked).
            draw_focus_keyline(painter, rect, cut=7.0, color=QColor(fg))
        painter.restore()

    def _draw_progress(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        opt = QStyleOptionProgressBar(option)
        if opt.maximum <= opt.minimum:
            return
        span = max(0.0, min(1.0, (opt.progress - opt.minimum) / (opt.maximum - opt.minimum)))
        rect = QRectF(opt.rect)
        painter.save()
        painter.fillRect(rect, QColor(_tok(widget, "chip")))
        if span > 0:
            painter.fillRect(
                QRectF(rect.left(), rect.top(), rect.width() * span, rect.height()),
                QColor(_tok(widget, "signal")),
            )
        painter.restore()

    # ------------------------------------------------------------------ complex controls
    def drawComplexControl(  # noqa: N802 - Qt override
        self,
        control: QStyle.ComplexControl,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        cc = QStyle.ComplexControl
        if control == cc.CC_ScrollBar:
            self._draw_scrollbar(option, painter, widget)
            return
        if control == cc.CC_Slider:
            self._draw_slider(option, painter, widget)
            return
        if control == cc.CC_ComboBox:
            self._draw_combo(option, painter, widget)
            return
        if control == cc.CC_ToolButton:
            self._draw_toolbutton(option, painter, widget)
            return
        super().drawComplexControl(control, option, painter, widget)

    def _draw_scrollbar(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        opt = QStyleOptionSlider(option)
        base = self.baseStyle()
        slider = base.subControlRect(
            QStyle.ComplexControl.CC_ScrollBar, opt, QStyle.SubControl.SC_ScrollBarSlider, widget
        )
        state = QStyle.StateFlag
        horizontal = opt.orientation == Qt.Orientation.Horizontal
        rect = QRectF(opt.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if horizontal:
            track = QRectF(rect.left(), rect.center().y() - 2, rect.width(), 4)
            handle = QRectF(slider.left(), rect.center().y() - 3, slider.width(), 6)
        else:
            track = QRectF(rect.center().x() - 2, rect.top(), 4, rect.height())
            handle = QRectF(rect.center().x() - 3, slider.top(), 6, slider.height())
        painter.fillRect(track, QColor(_tok(widget, "rule")))
        handle_color = _tok(widget, "ink2")
        if self._state(option, state.State_MouseOver) or self._state(option, state.State_Sunken):
            handle_color = _tok(widget, "ink")
        painter.fillRect(handle, QColor(handle_color))
        painter.restore()

    def _draw_slider(self, option: QStyleOption, painter: QPainter, widget: QWidget | None) -> None:
        opt = QStyleOptionSlider(option)
        base = self.baseStyle()
        groove = QRectF(
            base.subControlRect(
                QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderGroove, widget
            )
        )
        handle_rect = QRectF(
            base.subControlRect(
                QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, widget
            )
        )
        horizontal = opt.orientation == Qt.Orientation.Horizontal
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if horizontal:
            cy = groove.center().y()
            painter.fillRect(
                QRectF(groove.left(), cy - 2, groove.width(), 4), QColor(_tok(widget, "chip"))
            )
            painter.fillRect(
                QRectF(groove.left(), cy - 2, handle_rect.center().x() - groove.left(), 4),
                QColor(_tok(widget, "trace")),
            )
            painter.fillRect(
                QRectF(handle_rect.center().x() - 3, groove.center().y() - 8, 6, 16),
                QColor(_tok(widget, "ink")),
            )
        else:
            cx = groove.center().x()
            painter.fillRect(
                QRectF(cx - 2, groove.top(), 4, groove.height()), QColor(_tok(widget, "chip"))
            )
            painter.fillRect(
                QRectF(
                    cx - 2, handle_rect.center().y(), 4, groove.bottom() - handle_rect.center().y()
                ),
                QColor(_tok(widget, "trace")),
            )
            painter.fillRect(
                QRectF(groove.center().x() - 8, handle_rect.center().y() - 3, 16, 6),
                QColor(_tok(widget, "ink")),
            )
        if self._state(option, QStyle.StateFlag.State_HasFocus):
            # Sliders have no cut silhouette of their own; a trace keyline
            # around the widget keeps keyboard focus visible in both themes.
            draw_focus_keyline(
                painter,
                QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5),
                cut=7.0,
                color=QColor(_tok(widget, "trace")),
            )
        painter.restore()

    def _draw_combo(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None = None
    ) -> None:
        opt = QStyleOptionComboBox(option)
        state = QStyle.StateFlag
        enabled = self._state(option, state.State_Enabled)
        hovered = self._state(option, state.State_MouseOver)
        focused = self._state(option, state.State_HasFocus)
        rect = QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(rect, QColor(_tok(widget, "panel") if enabled else _tok(widget, "chip")))
        painter.setPen(
            QPen(
                QColor(
                    _tok(widget, "ink")
                    if (hovered or focused) and enabled
                    else _tok(widget, "rule")
                ),
                1.0,
            )
        )
        painter.drawRect(rect)
        if enabled and focused:
            # Same trace underline as an input field; hover alone keeps only
            # the ink border it always had.
            painter.fillRect(
                QRectF(rect.left() + 1, rect.bottom() - 3, rect.width() - 2, 3),
                QColor(_tok(widget, "trace")),
            )
        if rect.width() > 90:
            painter.setPen(QPen(QColor(_tok(widget, "rule")), 1.0))
            painter.drawLine(
                QPointF(rect.right() - 30, rect.top() + 7),
                QPointF(rect.right() - 30, rect.bottom() - 7),
            )
        self._draw_chevron(
            painter, QRectF(rect.right() - 24, rect.top(), 24, rect.height()), widget
        )
        painter.restore()

    def _draw_combo_label(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None = None
    ) -> None:
        opt = QStyleOptionComboBox(option)
        enabled = self._state(option, QStyle.StateFlag.State_Enabled)
        font = _font(13, 500)
        painter.save()
        painter.setFont(font)
        painter.setPen(QColor(_tok(widget, "ink") if enabled else _tok(widget, "ink2")))
        # QComboBox hands the full control rect to CE_ComboBoxLabel, so derive
        # the edit-field rect (which excludes the arrow column) ourselves and
        # clip the label to it. Otherwise long values run under the chevron.
        edit_rect = self.subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            opt,
            QStyle.SubControl.SC_ComboBoxEditField,
            widget,
        )
        if not edit_rect.isValid() or edit_rect.width() <= 4:
            edit_rect = QRect(
                opt.rect.left() + 8,
                opt.rect.top(),
                max(0, opt.rect.width() - 36),
                opt.rect.height(),
            )
        painter.setClipRect(edit_rect)
        text_rect = QRectF(edit_rect).adjusted(3, 0, -3, 0)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(opt.currentText, font, text_rect.width()),
        )
        painter.restore()

    def _draw_toolbutton(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        opt = QStyleOptionToolButton(option)
        state = QStyle.StateFlag
        rect = QRectF(opt.rect).adjusted(1, 1, -1, -1)
        active = self._state(option, state.State_On) or self._state(option, state.State_Sunken)
        painter.save()
        if active or self._state(option, state.State_MouseOver):
            painter.fillRect(rect, QColor(_tok(widget, "chip")))
        self.baseStyle().drawControl(QStyle.ControlElement.CE_ToolButtonLabel, opt, painter, widget)
        if active:
            # A checked tool button keeps its original icon/text colours (the
            # player icons are dark-theme ink). A chip fill plus a trace bar
            # marks the active state without putting light icons on yellow.
            painter.fillRect(
                QRectF(rect.left() + 6.0, rect.bottom() - 2.0, max(0.0, rect.width() - 12.0), 2.0),
                QColor(_tok(widget, "trace")),
            )
        if self._state(option, state.State_HasFocus):
            draw_focus_keyline(
                painter,
                QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5),
                cut=7.0,
                color=QColor(_tok(widget, "trace")),
            )
        painter.restore()
