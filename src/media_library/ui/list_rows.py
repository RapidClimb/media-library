"""Shared two-level typography for dialog list rows.

Primary line: 13 / 600 ink; secondary line: 11 / 400 muted (ink2).  The item's
plain ``text()`` stays unchanged for accessibility, tests and activation data,
while a transparent widget renders the visual hierarchy.  Labels elide instead
of wrapping so row heights stay safe at 100-150 % Windows scaling in all three
languages.

Selected rows are a ``chip`` surface with a 4 px left ``trace`` bar (RV-13),
so the row labels keep their normal ``ink`` / ``muted`` tones: ``on_signal``
is reserved for text that sits on a ``signal`` fill.  The delegate still
syncs the selection flag to the row widget, which keeps the tones correct
even when a dialog repopulates its list with signals blocked.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from .endfield_polish import set_text_tone
from .endfield_widgets import ElidedLabel
from .paint_kit import ui_font

PRIMARY_SIZE = (13, 600)
SECONDARY_SIZE = (11, 400)
ROW_WIDGET_ROLE = Qt.ItemDataRole.UserRole + 21


class TwoLineRowWidget(QWidget):
    """Transparent row widget whose labels follow the item's selection state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tones: list[tuple[QLabel, str]] = []
        self._selected = False

    def add_toned_label(self, label: QLabel, tone: str) -> None:
        self._tones.append((label, tone))
        set_text_tone(label, tone)

    def set_row_selected(self, selected: bool) -> None:
        """Record the painted selection state; tones stay ink / muted (RV-13)."""
        self._selected = bool(selected)


class RowWidgetDelegate(QStyledItemDelegate):
    """Skip the built-in text paint for items covered by a row widget.

    The item keeps its plain ``text()`` for accessibility and existing callers,
    while the transparent two/three-line widget above it does the painting.
    Drawing both would overlap at every row height.  The delegate also tells
    the row widget whether the row is selected before painting its panel.
    """

    def paint(self, painter, option, index) -> None:  # noqa: ANN001 - Qt override
        if not index.data(ROW_WIDGET_ROLE):
            super().paint(painter, option, index)
            return
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        view = self.parent()
        if isinstance(view, QAbstractItemView):
            row_widget = view.indexWidget(index)
            if isinstance(row_widget, TwoLineRowWidget):
                row_widget.set_row_selected(bool(styled.state & QStyle.StateFlag.State_Selected))
        styled.text = ""
        widget = styled.widget
        style = widget.style() if widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, widget)


def split_row_text(text: str) -> tuple[str, str]:
    """Split a stored row text into ``(primary, secondary)`` at the first newline."""
    parts = text.split("\n", 1)
    primary = parts[0]
    secondary = parts[1] if len(parts) > 1 else ""
    return primary, secondary


def two_line_row_widget(
    parent: QWidget,
    primary: str,
    secondary: str = "",
    *,
    extra: str = "",
    primary_tone: str = "ink",
) -> TwoLineRowWidget:
    """Build the transparent widget drawn on top of one ``QListWidgetItem``."""
    container = TwoLineRowWidget(parent)
    container.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    layout = QVBoxLayout(container)
    layout.setContentsMargins(8, 4, 8, 4)
    layout.setSpacing(4)

    primary_label = ElidedLabel(container)
    primary_label.setObjectName("listRowPrimary")
    primary_label.setFont(ui_font(*PRIMARY_SIZE))
    container.add_toned_label(primary_label, primary_tone)
    primary_label.setText(primary)
    primary_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    layout.addWidget(primary_label)

    secondary_lines = [line for line in (secondary, extra) if line]
    for index, line in enumerate(secondary_lines):
        secondary_label = ElidedLabel(container)
        secondary_label.setObjectName("listRowSecondary" if index == 0 else "listRowTertiary")
        secondary_label.setFont(ui_font(*SECONDARY_SIZE))
        container.add_toned_label(secondary_label, "muted")
        secondary_label.setText(line)
        secondary_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(secondary_label)

    hint = container.sizeHint()
    container.setMinimumHeight(hint.height())
    return container


def apply_two_line_row(
    list_widget: QListWidget,
    item: QListWidgetItem,
    *,
    primary: str | None = None,
    secondary: str | None = None,
    extra: str = "",
    primary_tone: str = "ink",
) -> TwoLineRowWidget:
    """Attach a two-level row widget to an item that is already in *list_widget*."""
    if primary is None or secondary is None:
        split_primary, split_secondary = split_row_text(item.text())
        primary = split_primary if primary is None else primary
        secondary = split_secondary if secondary is None else secondary
    widget = two_line_row_widget(
        list_widget, primary, secondary, extra=extra, primary_tone=primary_tone
    )
    height = max(int(item.sizeHint().height()), widget.minimumHeight())
    item.setSizeHint(QSize(0, height))
    item.setData(ROW_WIDGET_ROLE, True)
    if not isinstance(list_widget.itemDelegate(), RowWidgetDelegate):
        list_widget.setItemDelegate(RowWidgetDelegate(list_widget))
    list_widget.setItemWidget(item, widget)
    widget.set_row_selected(item.isSelected())
    return widget


__all__ = [
    "PRIMARY_SIZE",
    "ROW_WIDGET_ROLE",
    "SECONDARY_SIZE",
    "RowWidgetDelegate",
    "TwoLineRowWidget",
    "apply_two_line_row",
    "split_row_text",
    "two_line_row_widget",
]
