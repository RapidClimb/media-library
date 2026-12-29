"""A QProxyStyle that paints standard controls without any Qt style sheets.

The application uses Fusion as a fallback for uncommon controls. This style
draws the controls that make up the Endfield look: flat cut-corner buttons,
square inputs, check boxes, combo boxes, scroll bars, sliders, progress bars
and tool buttons. It reads the active Endfield tokens and honours a
``endfieldTheme`` property on a dialog (used by the always-dark player).
"""

from __future__ import annotations

from typing import cast

from PySide6.QtCore import QLine, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QProxyStyle,
    QStyle,
    QStyleOption,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStyleOptionComplex,
    QStyleOptionMenuItem,
    QStyleOptionProgressBar,
    QStyleOptionSlider,
    QStyleOptionToolButton,
    QWidget,
)

from .endfield import endfield_tokens, token_color
from .features.theme import DEFAULT_LAYOUT_SPEC as LAYOUT
from .paint_kit import (
    button_caret_extra,
    button_font,
    button_text,
    draw_button_label,
    draw_corner_brackets,
    draw_focus_keyline,
    elide,
    split_button_caret,
    text_width,
    widget_theme,
)
from .paint_kit import cut_path as _cut_path
from .paint_kit import ui_font as _font


def _theme_for_widget(widget: QWidget | None) -> str:
    return widget_theme(widget)


# A static capacity bar (disk usage) turns from neutral ink to signal at 90 %.
CAPACITY_WARN_RATIO = 0.9


def _tok(widget: QWidget | None, key: str) -> str:
    return token_color(key, _theme_for_widget(widget))


def endfield_palette(theme: str | None = None) -> QPalette:
    """Build a complete light or dark palette for the Endfield tokens."""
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
        # RV-13: selected rows are a chip surface with a trace bar, not a
        # full-width signal fill, so default text stays ink (dark-mode safe).
        pal.setColor(g, role.Highlight, QColor(t["chip"]))
        pal.setColor(g, role.HighlightedText, QColor(t["ink"]))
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
    def pixelMetric(  # Qt override
        self,
        metric: QStyle.PixelMetric,
        option: QStyleOption | None = None,
        widget: QWidget | None = None,
    ) -> int:
        pm = QStyle.PixelMetric
        if metric == pm.PM_MenuPanelWidth:
            return 1
        if metric == pm.PM_MenuHMargin:
            return 0
        if metric == pm.PM_MenuVMargin:
            return 4
        if metric in (pm.PM_MenuDesktopFrameWidth, pm.PM_MenuHMargin):
            return 0
        return super().pixelMetric(metric, option, widget)

    def sizeFromContents(  # Qt override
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
            button_opt = QStyleOptionButton(cast(QStyleOptionButton, option))
            raw_label = button_text(button_opt.text)
            label, has_caret = split_button_caret(raw_label)
            caret_extra = int(round(button_caret_extra(raw_label)))
            if label:
                primary = widget is not None and widget.objectName() == "primaryButton"
                painted_font = button_font(label, size=13, weight=800 if primary else 600)
                size.setWidth(
                    max(size.width() + 8, text_width(label, painted_font) + caret_extra + 24)
                )
            elif has_caret:
                size.setWidth(max(size.width() + 8, caret_extra + 24))
            else:
                size.setWidth(size.width() + 8)
            size.setHeight(max(size.height(), 34))
        elif contents_type == ct.CT_LineEdit:
            size.setHeight(max(size.height(), 36))
        elif contents_type == ct.CT_ComboBox:
            size.setHeight(max(size.height(), 34))
            combo_option = QStyleOptionComboBox(cast(QStyleOptionComboBox, option))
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
            check_opt = QStyleOptionButton(cast(QStyleOptionButton, option))
            font = widget.font() if widget is not None else QApplication.font()
            size.setHeight(max(size.height(), QFontMetrics(font).height() + 4, 24))
            label_width = self._button_label_width(button_text(check_opt.text), font)
            icon_width = (check_opt.iconSize.width() + 4) if not check_opt.icon.isNull() else 0
            size.setWidth(max(18, 16 + 6 + icon_width + label_width + 6))
        elif contents_type == ct.CT_MenuItem:
            menu_opt = QStyleOptionMenuItem(cast(QStyleOptionMenuItem, option))
            if menu_opt.menuItemType == QStyleOptionMenuItem.MenuItemType.Separator:
                heading = button_text(menu_opt.text)
                if heading:
                    heading_font = _font(11, 700, width=125)
                    size.setWidth(max(0, text_width(heading, heading_font) + 28))
                    size.setHeight(30)
                else:
                    size.setWidth(max(1, size.width()))
                    size.setHeight(11)
                return size
            text = button_text(menu_opt.text)
            label, _, shortcut = text.partition("\t")
            label_font = _font(13, 500)
            shortcut_font = _font(11, 500, width=125)
            left = 40 + (max(16, menu_opt.maxIconWidth) if menu_opt.maxIconWidth > 0 else 0)
            shortcut_width = text_width(shortcut, shortcut_font) if shortcut else 0
            right = 28 + (shortcut_width + 16 if shortcut_width else 0)
            if menu_opt.menuItemType == QStyleOptionMenuItem.MenuItemType.SubMenu:
                right += 16
            width = max(196, left + text_width(label, label_font) + right)
            size.setWidth(width)
            size.setHeight(34)
        else:
            # Unhandled contents types MUST be delegated to the base style.
            # QComboBox popups size their rows through CT_ItemViewItem; QMenu
            # rows are fully painted and sized above without Fusion defaults.
            return self.baseStyle().sizeFromContents(contents_type, option, size, widget)
        return size

    def subElementRect(  # Qt override
        self,
        element: QStyle.SubElement,
        option: QStyleOption,
        widget: QWidget | None = None,
    ) -> QRect:
        rect = super().subElementRect(element, option, cast(QWidget, widget))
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
    def drawPrimitive(  # Qt override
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
            # than the legacy dotted rectangle.  Selected rows are now a chip
            # surface with a trace bar (RV-13), so trace reads on both.
            draw_corner_brackets(
                painter,
                QRectF(option.rect).adjusted(1.5, 1.5, -1.5, -1.5),
                color=QColor(_tok(widget, "trace")),
            )
            return
        if element == pe.PE_PanelButtonTool:
            self._draw_tool_panel(option, painter, widget)
            return
        if element == pe.PE_PanelMenu:
            self._draw_menu_panel(option, painter, widget)
            return
        if element == pe.PE_FrameMenu:
            # Fusion draws a focus frame around menus; our panel primitive
            # already paints the border, so never let the base style add one.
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
            path = _cut_path(rect, LAYOUT.cut_chip)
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
                    QLine(
                        int(rect.left() + 3.5),
                        int(rect.center().y()),
                        int(rect.center().x() - 0.5),
                        int(rect.bottom() - 4.0),
                    )
                )
                painter.drawLine(
                    QLine(
                        int(rect.center().x() - 0.5),
                        int(rect.bottom() - 4.0),
                        int(rect.right() - 3.0),
                        int(rect.top() + 4.0),
                    )
                )
        painter.restore()

    def _draw_item_panel(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        """List / table / result selection: chip fill plus a 4 px trace bar.

        RV-13: filling whole rows with signal turned multi-line results into
        large yellow slabs and forced white-on-yellow text in dark mode.  The
        selected row keeps ordinary ink text on chip and marks the edge with
        the theme's trace colour (ink in light, signal in dark).
        """
        state = QStyle.StateFlag
        selected = self._state(option, state.State_Selected)
        hovered = self._state(option, state.State_MouseOver)
        if not selected and not hovered:
            # list panels are already the base palette; only draw active rows
            return
        painter.save()
        rect = QRectF(option.rect)
        painter.fillRect(option.rect, QColor(_tok(widget, "chip")))
        if selected:
            bar_width = min(float(LAYOUT.active_bar_width), rect.width())
            painter.fillRect(
                QRectF(rect.left(), rect.top(), bar_width, rect.height()),
                QColor(_tok(widget, "trace")),
            )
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
            painter.drawLine(QLine(int(cx - 3), int(cy - 4), int(cx + 1), int(cy)))
            painter.drawLine(QLine(int(cx + 1), int(cy), int(cx - 3), int(cy + 4)))
        else:
            painter.drawLine(QLine(int(cx - 4), int(cy - 2), int(cx), int(cy + 2)))
            painter.drawLine(QLine(int(cx), int(cy + 2), int(cx + 4), int(cy - 2)))
        painter.restore()

    # ------------------------------------------------------------------ menus
    def _draw_menu_panel(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        """Paint the rectangular overlay panel: panel fill + 1px rule border."""
        rect = QRectF(option.rect)
        if widget is not None and widget.rect().isValid():
            rect = QRectF(widget.rect())
        if not rect.isValid() or rect.isEmpty():
            return
        rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(rect, QColor(_tok(widget, "panel")))
        painter.setPen(QPen(QColor(_tok(widget, "rule")), 1.0))
        painter.drawRect(rect)
        painter.restore()

    def _draw_menu_item(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        """Paint section labels, separators and command rows without Fusion."""
        opt = QStyleOptionMenuItem(cast(QStyleOptionMenuItem, option))
        state = QStyle.StateFlag
        rect = QRectF(opt.rect)
        enabled = self._state(option, state.State_Enabled)
        active = enabled and (
            self._state(option, state.State_Selected)
            or self._state(option, state.State_MouseOver)
            or self._state(option, state.State_Sunken)
        )
        text = button_text(opt.text)
        item_type = opt.menuItemType

        if item_type == QStyleOptionMenuItem.MenuItemType.Separator:
            painter.save()
            if text:
                font = _font(11, 700, width=125)
                painter.setFont(font)
                painter.setPen(QColor(_tok(widget, "ink2")))
                text_rect = rect.adjusted(14, 0, -14, 0)
                painter.drawText(
                    text_rect,
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    elide(text, font, text_rect.width()),
                )
            else:
                painter.setPen(QPen(QColor(_tok(widget, "rule")), 1.0))
                y = rect.center().y() + 0.5
                painter.drawLine(QPointF(rect.left() + 12, y), QPointF(rect.right() - 12, y))
            painter.restore()
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if active:
            row = rect.adjusted(4.0, 1.0, -4.0, -1.0)
            painter.fillRect(row, QColor(_tok(widget, "signal")))

        foreground = _tok(widget, "on_signal" if active else ("ink" if enabled else "ink2"))
        muted = _tok(widget, "on_signal" if active else "ink2")
        label, _, shortcut = text.partition("\t")
        label_font = _font(13, 500)
        shortcut_font = _font(11, 500, width=125)
        shortcut_width = text_width(shortcut, shortcut_font) if shortcut else 0
        has_submenu = item_type == QStyleOptionMenuItem.MenuItemType.SubMenu
        submenu_space = 16.0 if has_submenu else 0.0

        # Fixed check column keeps toggleable and plain rows aligned.  A check
        # mark is always drawn for the checked state so state never relies on
        # colour alone.
        check_center_x = rect.left() + 18.0
        check_center_y = rect.center().y()
        checkable = opt.checkType != QStyleOptionMenuItem.CheckType.NotCheckable
        if opt.checked or checkable:
            box = QRectF(check_center_x - 7.0, check_center_y - 7.0, 14.0, 14.0)
            if opt.checked:
                fill = _tok(widget, "signal")
                border = _tok(widget, "on_signal" if active else "signal")
                painter.fillPath(_cut_path(box, LAYOUT.cut_chip), QColor(fill))
                painter.setPen(QPen(QColor(border), 1.0))
                painter.drawPath(_cut_path(box, LAYOUT.cut_chip))
                painter.setPen(QPen(QColor(_tok(widget, "on_signal")), 1.8))
                painter.drawLine(
                    QLine(
                        int(box.left() + 3.0),
                        int(box.center().y()),
                        int(box.center().x() - 0.5),
                        int(box.bottom() - 4.0),
                    )
                )
                painter.drawLine(
                    QLine(
                        int(box.center().x() - 0.5),
                        int(box.bottom() - 4.0),
                        int(box.right() - 3.0),
                        int(box.top() + 4.0),
                    )
                )
            else:
                painter.setPen(QPen(QColor(_tok(widget, "on_signal" if active else "ink2")), 1.0))
                painter.drawPath(_cut_path(box, LAYOUT.cut_chip))

        x = rect.left() + 40.0
        if opt.maxIconWidth > 0 and not opt.icon.isNull():
            icon_size = 16
            pixmap = opt.icon.pixmap(
                QSize(icon_size, icon_size),
                QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled,
            )
            if not pixmap.isNull():
                painter.drawPixmap(int(x), int(rect.center().y() - pixmap.height() / 2), pixmap)
            x += max(16, opt.maxIconWidth)

        right_space = 14.0 + (shortcut_width + 16.0 if shortcut_width else 0.0) + submenu_space
        text_width_available = max(0.0, rect.right() - right_space - x)
        painter.setFont(label_font)
        painter.setPen(QColor(foreground))
        painter.drawText(
            QRectF(x, rect.top(), text_width_available, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(label, label_font, text_width_available),
        )

        if shortcut_width:
            sx = rect.right() - 14.0 - submenu_space - shortcut_width
            painter.setFont(shortcut_font)
            painter.setPen(QColor(muted))
            painter.drawText(
                QRectF(sx, rect.top(), shortcut_width, rect.height()),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                shortcut,
            )
        if has_submenu:
            chevron_rect = QRectF(rect.right() - 20.0, rect.center().y() - 7.0, 12.0, 14.0)
            self._draw_chevron(painter, chevron_rect, widget, right=True)

        if active:
            # Keyboard / current row: fill plus a registration-bracket keyline
            # so the current command is readable beyond colour alone.
            draw_corner_brackets(
                painter,
                rect.adjusted(5.0, 2.0, -5.0, -2.0),
                color=QColor(_tok(widget, "on_signal")),
            )
        painter.restore()

    # ------------------------------------------------------------------ controls
    @staticmethod
    def _button_label_width(text: str, font) -> int:
        """Measure checkbox/radio text; fallback CJK widths need an explicit estimate."""
        return text_width(text, font)

    def _draw_check_label(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None, *, radio: bool
    ) -> None:
        opt = QStyleOptionButton(cast(QStyleOptionButton, option))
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

    def drawControl(  # Qt override
        self,
        element: QStyle.ControlElement,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        ce = QStyle.ControlElement
        if element == ce.CE_MenuItem:
            self._draw_menu_item(option, painter, widget)
            return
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
        opt = QStyleOptionButton(cast(QStyleOptionButton, option))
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
        path = _cut_path(rect, LAYOUT.cut_control, corner="bottom-right")
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillPath(path, QColor(bg))
        painter.setPen(QPen(QColor(border), 1.0))
        painter.drawPath(path)
        label = button_text(opt.text)
        font = button_font(label, size=13, weight=800 if primary else 600)
        painter.setFont(font)
        painter.setPen(QColor(fg))
        draw_button_label(painter, rect, label, font, QColor(fg))
        if self._state(option, state.State_HasFocus):
            # Reuse the painted foreground so the keyline stays legible on
            # every fill: chip, ink (primary/pressed) and signal (hover/checked).
            draw_focus_keyline(painter, rect, cut=LAYOUT.cut_control, color=QColor(fg))
        painter.restore()

    def _draw_progress(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        opt = QStyleOptionProgressBar(cast(QStyleOptionProgressBar, option))
        if opt.maximum <= opt.minimum:
            return
        span = max(0.0, min(1.0, (opt.progress - opt.minimum) / (opt.maximum - opt.minimum)))
        rect = QRectF(opt.rect)
        # RV-15: task progress (metadata sync, indexing, disk scan) keeps the
        # signal fill because it means "running now".  Static capacity bars set
        # endfieldProgressTone="capacity": neutral ink while there is room, and
        # signal only once the volume crosses the warning threshold.
        tone = str(widget.property("endfieldProgressTone") or "") if widget is not None else ""
        fill = _tok(widget, "signal")
        if tone == "capacity" and span < CAPACITY_WARN_RATIO:
            fill = _tok(widget, "ink")
        painter.save()
        painter.fillRect(rect, QColor(_tok(widget, "chip")))
        if span > 0:
            painter.fillRect(
                QRectF(rect.left(), rect.top(), rect.width() * span, rect.height()),
                QColor(fill),
            )
        painter.restore()

    # ------------------------------------------------------------------ complex controls
    def drawComplexControl(  # Qt override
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
        super().drawComplexControl(control, cast(QStyleOptionComplex, option), painter, widget)

    def _draw_scrollbar(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None
    ) -> None:
        opt = QStyleOptionSlider(cast(QStyleOptionSlider, option))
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
        opt = QStyleOptionSlider(cast(QStyleOptionSlider, option))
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
                cut=LAYOUT.cut_control,
                color=QColor(_tok(widget, "trace")),
            )
        painter.restore()

    def _draw_combo(
        self, option: QStyleOption, painter: QPainter, widget: QWidget | None = None
    ) -> None:
        opt = QStyleOptionComboBox(cast(QStyleOptionComboBox, option))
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
        opt = QStyleOptionComboBox(cast(QStyleOptionComboBox, option))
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
            cast(QWidget, widget),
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
        opt = QStyleOptionToolButton(cast(QStyleOptionToolButton, option))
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
                cut=LAYOUT.cut_control,
                color=QColor(_tok(widget, "trace")),
            )
        painter.restore()
