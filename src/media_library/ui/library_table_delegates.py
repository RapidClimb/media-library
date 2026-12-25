"""Table header / row delegates and the column helpers they share."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..library import LibraryItem
from .library_grid_view import ITEM_ROLE
from .paint_kit import SPACE_SCALE, draw_corner_brackets, elide, widget_token
from .paint_kit import text_width as measure_text
from .paint_kit import ui_font as _font

TABLE_HEADER_HEIGHT = 36


TABLE_CELL_PAD = SPACE_SCALE["sm"]


def column_alignment(column: int) -> Qt.AlignmentFlag:
    """Alignment shared by the compact-table header and its cell text."""
    if column in (3, 4):
        return Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
    if column == 5:
        return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class LibraryTableHeader(QHeaderView):
    """Painted compact-table header: clickable, sorted column is signal-filled."""

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._sort_column = -1
        self._sort_ascending = True
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.setSortIndicatorShown(False)
        self.setFixedHeight(TABLE_HEADER_HEIGHT)
        self.setMouseTracking(True)
        self.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def sort_indicator(self) -> tuple[int, bool]:
        return self._sort_column, self._sort_ascending

    def set_sort_indicator(self, column: int, ascending: bool) -> None:
        column = int(column) if column is not None else -1
        ascending = bool(ascending)
        if column == self._sort_column and ascending == self._sort_ascending:
            return
        previous = self._sort_column
        self._sort_column = column
        self._sort_ascending = ascending
        self.viewport().update()
        del previous

    def clear_sort_indicator(self) -> None:
        self.set_sort_indicator(-1, True)

    def paintSection(  # noqa: N802 - Qt override
        self, painter: QPainter, rect, logicalIndex: int
    ) -> None:
        painter.save()
        active = logicalIndex == self._sort_column
        background = widget_token(self, "signal" if active else "panel")
        foreground = widget_token(self, "on_signal" if active else "ink")
        painter.fillRect(rect, background)
        painter.fillRect(
            rect.left(),
            rect.bottom(),
            rect.width(),
            1,
            widget_token(self, "rule"),
        )
        model = self.model()
        label = ""
        if model is not None:
            label = str(
                model.headerData(
                    logicalIndex,
                    Qt.Orientation.Horizontal,
                    Qt.ItemDataRole.DisplayRole,
                )
                or ""
            )
        arrow_reserve = measure_text("↑", _font(13, 600)) + SPACE_SCALE["xs"]
        text_rect = QRectF(rect).adjusted(
            TABLE_CELL_PAD,
            0,
            -(TABLE_CELL_PAD + arrow_reserve),
            0,
        )
        font = _font(13, 600)
        painter.setFont(font)
        painter.setPen(foreground)
        ellipsized = elide(label, font, text_rect.width())
        if ellipsized:
            painter.drawText(text_rect, int(column_alignment(logicalIndex)), ellipsized)
        if active:
            arrow = "↑" if self._sort_ascending else "↓"
            arrow_rect = QRectF(rect).adjusted(
                rect.width() - TABLE_CELL_PAD - arrow_reserve,
                0,
                -TABLE_CELL_PAD,
                0,
            )
            painter.drawText(arrow_rect, int(Qt.AlignmentFlag.AlignCenter), arrow)
        painter.restore()


class LibraryRowDelegate(QStyledItemDelegate):
    """Paints one compact-table cell: title hierarchy, chip + trace selection."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        item = index.data(ITEM_ROLE)
        if not isinstance(item, LibraryItem):
            return
        column = index.column()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        rect = QRectF(option.rect)
        if selected:
            background = widget_token(option.widget, "chip")
            foreground = widget_token(option.widget, "ink" if column == 0 else "ink2")
        else:
            background = widget_token(option.widget, "chip" if hovered else "paper")
            foreground = widget_token(option.widget, "ink" if column == 0 else "ink2")
        painter.save()
        painter.fillRect(option.rect, background)
        if selected:
            # RV-13: a 4 px trace bar marks the selected row instead of a
            # full-width signal fill; trace is ink in light, signal in dark.
            painter.fillRect(
                QRectF(rect.left(), rect.top(), 4.0, rect.height()),
                widget_token(option.widget, "trace"),
            )
        else:
            painter.fillRect(
                QRectF(rect.left(), rect.bottom(), rect.width(), 1.0),
                widget_token(option.widget, "rule"),
            )
        display = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        font = _font(13, 600 if column == 0 else 400)
        left_pad = TABLE_CELL_PAD + (4.0 if selected and column == 0 else 0.0)
        text_rect = rect.adjusted(left_pad, 0, -TABLE_CELL_PAD, 0)
        painter.setFont(font)
        painter.setPen(foreground)
        ellipsized = elide(display, font, text_rect.width())
        if ellipsized:
            painter.drawText(text_rect, int(column_alignment(column)), ellipsized)
        if focused:
            draw_corner_brackets(painter, rect.adjusted(2, 2, -2, -2), color=foreground)
        painter.restore()
