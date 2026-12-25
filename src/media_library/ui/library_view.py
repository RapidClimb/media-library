"""List model and painted card delegate for the library grid."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
)

from ..library import LibraryItem
from .cover_loader import CoverArtLoader
from .formatting import format_local_time, format_modified_ns, format_size
from .item_drag import ItemDragMixin
from .motion import ROW_MS, animations_enabled, make_animation, mech_curve
from .paint_kit import (
    SPACE_SCALE,
    cut_path,
    draw_corner_brackets,
    elide,
    widget_theme,
    widget_token,
)
from .paint_kit import text_width as measure_text
from .paint_kit import ui_font as _font
from .theme import card_palette

if TYPE_CHECKING:
    from ..thumbnails import ThumbnailCache

logger = logging.getLogger(__name__)

ITEM_ROLE = int(Qt.ItemDataRole.UserRole) + 1
CELL_WIDTH = 240
CELL_HEIGHT = 196
GRID_TARGET_WIDTH = 244
GRID_MIN_WIDTH = 214
# QListView reserves the vertical-scrollbar extent while wrapping items, so
# column fitting uses the whole list width minus that reserve. Using the list
# width (not the viewport) keeps the column count stable when the scrollbar
# appears or disappears.
GRID_SCROLL_RESERVE = 18
WHEEL_SCROLL_STEP = 56
_NO_PARENT = QModelIndex()

TABLE_COLUMNS: tuple[str, ...] = (
    "title",
    "category",
    "status",
    "rating",
    "favorite",
    "size",
    "modified",
)
TABLE_HEADER_HEIGHT = 36
TABLE_ROW_HEIGHT = 36
TABLE_CELL_PAD = SPACE_SCALE["sm"]
TABLE_TITLE_MIN_WIDTH = 160
# column -> (ascending sort key, descending sort key, first-click direction)
TABLE_SORT_SPECS: dict[int, tuple[str, str, bool]] = {
    0: ("title", "title_desc", True),
    1: ("default", "category_desc", True),
    2: ("status_asc", "status_desc", True),
    3: ("rating_asc", "rating_desc", False),
    4: ("favorite_last", "favorite_first", False),
    5: ("size_asc", "size", False),
    6: ("modified_asc", "modified", False),
}
BOOKMARK_TABLE_SORT_COLUMNS: frozenset[int] = frozenset({0, 4, 6})
_DEFAULT_HEADERS: tuple[str, ...] = (
    "Title",
    "Category",
    "Status",
    "Rating",
    "Favorite",
    "Size",
    "Modified",
)


def column_alignment(column: int) -> Qt.AlignmentFlag:
    """Alignment shared by the compact-table header and its cell text."""
    if column in (3, 4):
        return Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
    if column == 5:
        return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def table_sort_indicator(sort_key: str) -> tuple[int, bool] | None:
    """Return ``(column, ascending)`` for a sort key shown in the compact table."""
    for column, (ascending_key, descending_key, _first_ascending) in TABLE_SORT_SPECS.items():
        if sort_key == ascending_key:
            return column, True
        if sort_key == descending_key:
            return column, False
    return None


def next_table_sort_key(sort_key: str, column: int) -> str | None:
    """Toggle the sort key when a compact-table header section is clicked."""
    spec = TABLE_SORT_SPECS.get(column)
    if spec is None:
        return None
    ascending_key, descending_key, first_ascending = spec
    indicator = table_sort_indicator(sort_key)
    if indicator is not None and indicator[0] == column:
        next_ascending = not indicator[1]
    else:
        next_ascending = first_ascending
    return ascending_key if next_ascending else descending_key


def fit_grid_size(available_width: int, *, cell_height: int = CELL_HEIGHT) -> QSize:
    """Pick a fluid column count for the available grid width.

    Cards target ~244px; when the nearest column count would squeeze them
    below ``GRID_MIN_WIDTH`` the grid drops a column instead of clipping.
    """
    width = max(1, int(available_width))
    columns = max(1, int(width / GRID_TARGET_WIDTH + 0.5))
    while columns > 1 and width // columns < GRID_MIN_WIDTH:
        columns -= 1
    return QSize(max(1, width // columns), cell_height)


class LibraryGridView(ItemDragMixin, QListView):
    """Icon-mode grid whose cell width follows the viewport width."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._selection_animation: QVariantAnimation | None = None
        self._selection_value = 1.0
        self._animated_row: int | None = None

    def selection_progress(self, row: int) -> float:
        """Return the 0..1 landing progress of the current row's selection trace.

        Every other row — and any row once the animation has finished, or when
        motion is reduced — reports 1.0 (the fully landed state).
        """
        if row == self._animated_row and self._selection_animation is not None:
            return max(0.0, min(1.0, self._selection_value))
        return 1.0

    def _stop_selection_animation(self) -> None:
        animation = self._selection_animation
        self._selection_animation = None
        self._animated_row = None
        self._selection_value = 1.0
        if animation is not None:
            animation.stop()
            animation.deleteLater()

    def _update_row(self, row: int | None) -> None:
        """Repaint one card and its surrounding focus brackets, not the whole grid."""
        model = self.model()
        if row is None or model is None:
            self.viewport().update()
            return
        rect = self.visualRect(model.index(row, 0))
        if rect.isValid():
            self.viewport().update(rect)
        else:
            self.viewport().update()

    def _on_selection_value(self, value: object) -> None:
        if self.sender() is not self._selection_animation:
            return
        if isinstance(value, (int, float)):
            self._selection_value = max(0.0, min(1.0, float(value)))
        else:
            self._selection_value = 1.0
        self._update_row(self._animated_row)

    def _on_selection_finished(self) -> None:
        animation = self.sender()
        if animation is not self._selection_animation:
            return
        row = self._animated_row
        self._selection_animation = None
        self._animated_row = None
        self._selection_value = 1.0
        if animation is not None:
            animation.deleteLater()
        self._update_row(row)

    def currentChanged(  # noqa: N802 - Qt override
        self,
        current: QModelIndex | QPersistentModelIndex,
        previous: QModelIndex | QPersistentModelIndex,
    ) -> None:
        """Animate a newly current row; initial population lands fully."""
        super().currentChanged(current, previous)
        self._stop_selection_animation()
        fresh_selection = (
            animations_enabled()
            and current.isValid()
            and previous.isValid()
            and current.model() is previous.model()
            and current.row() != previous.row()
        )
        if not fresh_selection:
            self.viewport().update()
            return
        self._animated_row = current.row()
        self._selection_value = 0.0
        animation = make_animation(
            self,
            start=0.0,
            end=1.0,
            duration_ms=ROW_MS,
            curve=mech_curve(),
        )
        animation.valueChanged.connect(self._on_selection_value)
        animation.finished.connect(self._on_selection_finished)
        self._selection_animation = animation
        animation.start()
        self.viewport().update()

    def reset(self) -> None:  # noqa: N802 - Qt override
        """Drop a running landing animation when the model is replaced."""
        self._stop_selection_animation()
        super().reset()
        self.viewport().update()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_columns()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        """Use a steady, slower pixel step for mouse-wheel scrolling.

        Qt's icon-mode default can skip a large part of a dense grid per notch.
        High-resolution touchpads keep their native pixel deltas; classic wheel
        notches use a bounded pixel step instead.
        """
        angle = event.angleDelta().y()
        if angle and not event.pixelDelta().y():
            bar = self.verticalScrollBar()
            steps = angle / 120.0
            bar.setValue(bar.value() - round(steps * WHEEL_SCROLL_STEP))
            event.accept()
            return
        super().wheelEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._fit_columns()

    def _fit_columns(self) -> None:
        width = self.width() - GRID_SCROLL_RESERVE
        if width <= 0:
            return
        size = fit_grid_size(width, cell_height=CELL_HEIGHT)
        delegate = self.itemDelegate()
        if hasattr(delegate, "set_cell_width"):
            delegate.set_cell_width(size.width())
        if self.gridSize() != size:
            self.setGridSize(size)
            self.scheduleDelayedItemsLayout()


class LibraryListModel(QAbstractTableModel):
    """Items for both the card grid and the seven-column compact table.

    The grid reads column 0 (title); the table reads all seven columns. Data
    access only touches the already loaded :class:`LibraryItem` fields — no
    per-row database lookups are issued.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[LibraryItem] = []
        self._headers: tuple[str, ...] = _DEFAULT_HEADERS
        self._category_labels: dict[str, str] = {}
        self._status_labels: dict[str, str] = {
            "available": "Available",
            "offline": "Offline",
            "missing": "Missing",
        }
        self._favorite_accessible_yes = "Yes"
        self._favorite_accessible_no = "No"
        self._unrated_accessible = "Unrated"
        self._sort_tooltip = ""

    def rowCount(  # noqa: N802
        self, parent: QModelIndex | QPersistentModelIndex = _NO_PARENT
    ) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(  # noqa: N802
        self, parent: QModelIndex | QPersistentModelIndex = _NO_PARENT
    ) -> int:
        return 0 if parent.isValid() else len(TABLE_COLUMNS)

    def set_texts(
        self,
        *,
        headers: tuple[str, ...] | list[str] | None = None,
        category_labels: dict[str, str] | None = None,
        status_labels: dict[str, str] | None = None,
        favorite_accessible_yes: str | None = None,
        favorite_accessible_no: str | None = None,
        unrated_accessible: str | None = None,
        sort_tooltip: str | None = None,
    ) -> None:
        """Update localized labels without rebuilding the item list."""
        if headers is not None and len(headers) == len(TABLE_COLUMNS):
            self._headers = tuple(str(item) for item in headers)
        if category_labels is not None:
            self._category_labels = dict(category_labels)
        if status_labels is not None:
            self._status_labels = {
                **self._status_labels,
                **{key: str(value) for key, value in status_labels.items()},
            }
        if favorite_accessible_yes is not None:
            self._favorite_accessible_yes = favorite_accessible_yes
        if favorite_accessible_no is not None:
            self._favorite_accessible_no = favorite_accessible_no
        if unrated_accessible is not None:
            self._unrated_accessible = unrated_accessible
        if sort_tooltip is not None:
            self._sort_tooltip = sort_tooltip
        if self._items:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._items) - 1, len(TABLE_COLUMNS) - 1)
            self.dataChanged.emit(top_left, bottom_right)
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(TABLE_COLUMNS) - 1)

    def headerData(  # noqa: N802 - Qt override
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(self._headers):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self._headers[section]
        if role == Qt.ItemDataRole.ToolTipRole and self._sort_tooltip:
            return f"{self._headers[section]}\n{self._sort_tooltip}"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(column_alignment(section))
        return None

    def _display_text(self, item: LibraryItem, column: int) -> str:
        if column == 0:
            return item.effective_title
        if column == 1:
            return self._category_labels.get(item.category, item.category)
        if column == 2:
            return self._status_labels.get(item.availability, item.availability)
        if column == 3:
            return f"{item.rating}/5" if item.rating > 0 else "—"
        if column == 4:
            return "★" if item.is_favorite else "—"
        if column == 5:
            return format_size(item.size_bytes) or "—"
        if column == 6:
            return format_modified_ns(item.modified_ns)
        return ""

    def _accessible_text(self, item: LibraryItem, column: int) -> str:
        if column == 3 and item.rating <= 0:
            return self._unrated_accessible
        if column == 4:
            return (
                self._favorite_accessible_yes if item.is_favorite else self._favorite_accessible_no
            )
        return self._display_text(item, column)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):  # noqa: ANN201
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        item = self._items[index.row()]
        if role == ITEM_ROLE:
            return item
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display_text(item, column)
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 0:
                return f"{item.effective_title}\n{item.full_path}"
            return self._display_text(item, column)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return self._accessible_text(item, column)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(column_alignment(column))
        return None

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled

    def column_widths(self) -> list[int]:
        """Minimum widths that keep headers, arrows and cell text unclipped."""
        header_font = _font(13, 600)
        body_font = _font(13, 400)
        arrow_width = measure_text("↑", header_font) + SPACE_SCALE["xs"]
        content_hints = [
            TABLE_TITLE_MIN_WIDTH,
            max(
                [measure_text(label, body_font) for label in self._category_labels.values()]
                or [measure_text("Category", body_font)]
            ),
            max(measure_text(label, body_font) for label in self._status_labels.values()),
            measure_text("5/5", body_font),
            measure_text("★", body_font),
            measure_text("9999.9 TB", body_font),
            max(
                measure_text("2099.12.31 23:59", body_font),
                measure_text(format_local_time("2099-12-31T23:59:00"), body_font),
            ),
        ]
        widths: list[int] = []
        for column, hint in enumerate(content_hints):
            header_width = measure_text(self._headers[column], header_font) + arrow_width
            widths.append(int(max(header_width, hint) + 2 * TABLE_CELL_PAD))
        return widths

    def set_items(self, items: list[LibraryItem] | tuple[LibraryItem, ...]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def append_items(self, items: list[LibraryItem] | tuple[LibraryItem, ...]) -> int:
        """Append a following page without resetting the whole model."""
        incoming = list(items)
        if not incoming:
            return 0
        first = len(self._items)
        last = first + len(incoming) - 1
        self.beginInsertRows(QModelIndex(), first, last)
        self._items.extend(incoming)
        self.endInsertRows()
        return len(incoming)

    def item(self, row: int) -> LibraryItem | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def replace_item(self, row: int, item: LibraryItem) -> None:
        """Swap one row in place and repaint it without resetting the model."""
        if 0 <= row < len(self._items):
            self._items[row] = item
            self.dataChanged.emit(
                self.index(row, 0),
                self.index(row, len(TABLE_COLUMNS) - 1),
            )

    def items(self) -> tuple[LibraryItem, ...]:
        return tuple(self._items)


class LibraryCardDelegate(QStyledItemDelegate):
    """Paints the Endfield index card: full-bleed cover, title band, file no.

    Selection (RV-13) no longer floods the title band with signal: the card
    keeps its paper ground, draws a 2 px trace border, grows a 4 px signal bar
    along the bottom edge as the landing animation runs and prints the file
    number on a small signal cut-corner block.  Title and meta copy keep their
    ordinary ink / ink2 hierarchy so both themes stay readable.
    """

    cover_ready = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.category_labels: dict[str, str] = {}
        self.cover_labels: dict[str, str] = {}
        self.status_labels: dict[str, str] = {}
        self.folder_label = "Folder"
        self._cell_width = CELL_WIDTH
        self._cover_loader = CoverArtLoader(parent=self)
        self._cover_loader.changed.connect(self.cover_ready.emit)

    @property
    def thumbnails(self) -> ThumbnailCache | None:
        return self._cover_loader.thumbnails

    @thumbnails.setter
    def thumbnails(self, value: ThumbnailCache | None) -> None:
        self._cover_loader.thumbnails = value

    def invalidate_cover_cache(self) -> None:
        """Drop decoded artwork after a coherent catalog change."""
        self._cover_loader.invalidate()

    def set_cell_width(self, width: int) -> None:
        """Fluid card width, driven by :class:`LibraryGridView` on resize."""
        width = max(1, int(width))
        if width == self._cell_width:
            return
        self._cell_width = width
        # Old-size cover requests are stale after a resize; next paint
        # schedules the new dimensions with newest-first priority.
        self._cover_loader.cancel_outstanding()
        self.sizeHintChanged.emit(QModelIndex())

    def set_texts(
        self,
        *,
        category_labels: dict[str, str],
        cover_labels: dict[str, str],
        status_labels: dict[str, str],
        folder_label: str,
    ) -> None:
        self.category_labels = category_labels
        self.cover_labels = cover_labels
        self.status_labels = status_labels
        self.folder_label = folder_label

    def sizeHint(  # noqa: N802
        self,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> QSize:
        del option, index
        return QSize(self._cell_width, CELL_HEIGHT)

    # ------------------------------------------------------------------ painting
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        item = index.data(ITEM_ROLE)
        if not isinstance(item, LibraryItem):
            return
        palette = card_palette(widget_theme(option.widget))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        progress = 1.0
        widget = option.widget
        if isinstance(widget, LibraryGridView):
            progress = max(0.0, min(1.0, widget.selection_progress(index.row())))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        card = QRectF(option.rect).adjusted(4, 4, -4, -4)
        if selected:
            background, border, border_width = (
                palette["card_bg"],
                palette["selected_border"],
                2.0,
            )
        elif hovered:
            background, border, border_width = palette["hover_bg"], palette["hover_border"], 1.0
        else:
            background, border, border_width = palette["card_bg"], palette["card_border"], 1.0
        path = cut_path(card, 12.0)
        painter.fillPath(path, QColor(background))
        painter.setPen(QPen(QColor(border), border_width))
        painter.drawPath(path)

        cover = QRectF(card.left() + 2, card.top() + 2, card.width() - 4, 114)
        self._paint_cover(painter, item, cover, palette, index.row(), widget)
        if item.availability != "available":
            self._paint_status_overlay(painter, item, cover, palette)
        if item.badges:
            self._paint_badges(painter, item, cover, palette, selected)

        # A selected card marks only a narrow bottom bar (grows with the
        # landing animation) and the file-number block; the title band stays
        # on the paper ground so no large signal slab competes with content.
        if selected:
            bar_height = 4.0
            bar_width = max(0.0, (card.width() - 4.0) * progress)
            painter.save()
            painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
            painter.fillRect(
                QRectF(card.left() + 2.0, card.bottom() - bar_height, bar_width, bar_height),
                QColor(palette["selected_bg"]),
            )
            painter.restore()

        title_font = _font(13, 800)
        painter.setFont(title_font)
        if selected:
            title_color = QColor(palette["title_available"])
        elif item.availability == "available":
            title_color = QColor(palette["title_available"])
        else:
            title_color = QColor(palette["title_unavailable"])
        painter.setPen(title_color)
        text_width_available = max(1.0, card.width() - 22.0)
        title_rect = QRectF(
            card.left() + 11.0,
            cover.bottom() + 9,
            text_width_available,
            20,
        )
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(item.effective_title, title_font, title_rect.width()),
        )

        meta_font = _font(11, 600)
        painter.setFont(meta_font)
        meta_color = QColor(palette["meta_text"])
        painter.setPen(meta_color)
        meta_rect = QRectF(
            card.left() + 11.0,
            title_rect.bottom() + 1,
            text_width_available,
            15,
        )
        category_label = self.category_labels.get(item.category, item.category)
        number_text = f"No.{index.row() + 1:03d}"
        left_text = f"{number_text} / {category_label}"
        kind_label = self.folder_label if item.kind == "folder" else item.kind.upper()
        kind_font = _font(11, 600, width=125)
        kind_width = min(
            measure_text(kind_label, kind_font),
            meta_rect.width() * 0.42,
        )
        painter.setFont(kind_font)
        painter.drawText(
            meta_rect,
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            elide(kind_label, kind_font, kind_width),
        )
        painter.setFont(meta_font)
        left_width = max(1.0, meta_rect.width() - kind_width - 8.0)
        if selected:
            number_font = _font(11, 700)
            marker = QRectF(
                meta_rect.left() - 2.0,
                meta_rect.top() + 0.5,
                measure_text(number_text, number_font) + 8.0,
                meta_rect.height() - 1.0,
            )
            painter.fillPath(cut_path(marker, 3.0), QColor(palette["selected_bg"]))
            painter.setFont(number_font)
            painter.setPen(QColor(palette["title_selected"]))
            painter.drawText(marker, int(Qt.AlignmentFlag.AlignCenter), number_text)
            rest_text = f"/ {category_label}"
            rest_x = marker.right() + 5.0
            rest_width = max(0.0, meta_rect.left() + left_width - rest_x)
            painter.setFont(meta_font)
            painter.setPen(meta_color)
            if rest_width > 8.0:
                painter.drawText(
                    QRectF(rest_x, meta_rect.top(), rest_width, 15),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    elide(rest_text, meta_font, rest_width),
                )
        else:
            painter.drawText(
                QRectF(meta_rect.left(), meta_rect.top(), left_width, 15),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elide(left_text, meta_font, left_width),
            )
        if focused:
            # Registration brackets show keyboard focus on both selected and
            # unselected cards. They sit just outside the card on the viewport
            # panel, so plain ink (light) / near-white (dark) is the legible
            # choice for both states; title_selected would vanish on the dark
            # panel background around a yellow selected card.
            draw_corner_brackets(
                painter,
                QRectF(option.rect).adjusted(1.2, 1.2, -1.2, -1.2),
                color=QColor(palette["title_available"]),
                length=9.0,
                width=1.8,
            )
        painter.restore()

    def _paint_cover(
        self,
        painter: QPainter,
        item: LibraryItem,
        cover: QRectF,
        palette: dict[str, str],
        row: int,
        widget: object | None = None,
    ) -> None:
        """Paint the cover area: real art stays clean; placeholder gets a label."""
        dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
        painter.save()
        painter.setClipRect(cover)
        placeholder_bg = QColor(palette["cover_bg"])
        painter.fillRect(cover, placeholder_bg)
        drew_art = False

        if item.cover_path:
            cover_pixmap = self._cover_pixmap(
                item.cover_path,
                cover.toRect().size(),
                fit="cover",
                use_thumbnail=True,
                device_pixel_ratio=dpr,
            )
            if cover_pixmap is not None and not cover_pixmap.isNull():
                painter.drawPixmap(cover.toRect(), cover_pixmap)
                drew_art = True
        if not drew_art and item.icon_path:
            icon_pixmap = self._cover_pixmap(
                item.icon_path,
                QSize(max(1, int(cover.width() - 40)), max(1, int(cover.height() - 26))),
                fit="contain",
                use_thumbnail=False,
                device_pixel_ratio=dpr,
            )
            if icon_pixmap is not None and not icon_pixmap.isNull():
                logical_w = icon_pixmap.width() / max(1.0, icon_pixmap.devicePixelRatio())
                logical_h = icon_pixmap.height() / max(1.0, icon_pixmap.devicePixelRatio())
                painter.drawPixmap(
                    int(cover.center().x() - logical_w / 2),
                    int(cover.center().y() - logical_h / 2),
                    icon_pixmap,
                )
                drew_art = True
        if drew_art:
            painter.restore()
            return

        # Placeholder: large file number as a drafting watermark, plus category.
        number_font = _font(38, 800)
        painter.setFont(number_font)
        watermark = QColor(palette["cover_ink"])
        watermark.setAlpha(44)
        painter.setPen(watermark)
        painter.drawText(
            QRectF(cover.left() + 8, cover.top() + 6, cover.width() - 16, 44),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
            f"{row + 1:03d}",
        )
        hatch = QColor(palette["cover_ink"])
        hatch.setAlpha(34)
        painter.setPen(QPen(hatch, 1.0))
        painter.drawLine(
            QPointF(cover.left(), cover.bottom() - 24), QPointF(cover.left() + 28, cover.bottom())
        )
        painter.drawLine(
            QPointF(cover.left(), cover.bottom() - 16), QPointF(cover.left() + 44, cover.bottom())
        )
        cover_font = _font(15, 800, width=125)
        painter.setFont(cover_font)
        painter.setPen(QColor(palette["cover_ink"]))
        caption = self.cover_labels.get(item.category, item.category.upper())
        painter.drawText(
            QRectF(cover.left() + 14, cover.bottom() - 36, cover.width() - 28, 22),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(f"// {caption}", cover_font, cover.width() - 28),
        )
        painter.restore()

    def _cover_pixmap(
        self,
        source: str,
        target: QSize,
        *,
        fit: str = "cover",
        use_thumbnail: bool = True,
        device_pixel_ratio: float = 1.0,
    ) -> QPixmap | None:
        """Read only the in-memory cover cache; schedule a worker on a miss."""
        return self._cover_loader.lookup(
            source,
            target.width(),
            target.height(),
            fit=fit,
            use_thumbnail=use_thumbnail,
            device_pixel_ratio=device_pixel_ratio,
        )

    def _paint_badges(
        self,
        painter,
        item,
        cover: QRectF,
        palette: dict[str, str],
        selected: bool,
    ) -> None:
        """Paint compact collection membership badges in the cover's top-left."""
        font = _font(11, 700, width=125)
        measure_font = font
        painter.save()
        painter.setClipRect(cover)
        x = cover.left() + 8.0
        y = cover.top() + 8.0
        for text in item.badges[:2]:
            width = min(cover.width() - 16.0, measure_text(text, measure_font) + 14.0)
            rect = QRectF(x, y, width, 20.0)
            painter.fillRect(
                rect,
                QColor(palette["selected_bg"] if selected else palette["title_selected"]),
            )
            painter.setFont(font)
            painter.setPen(QColor(palette["title_selected"] if selected else palette["label_text"]))
            painter.drawText(
                rect, int(Qt.AlignmentFlag.AlignCenter), elide(text, font, width - 6.0)
            )
            x += width + 5.0
            if x >= cover.right() - 40.0:
                break
        painter.restore()

    def _paint_status_overlay(
        self,
        painter: QPainter,
        item: LibraryItem,
        cover: QRectF,
        palette: dict[str, str],
    ) -> None:
        painter.save()
        painter.setClipRect(cover)
        scrim = QColor(palette["title_selected"])
        scrim.setAlpha(150)
        painter.fillRect(cover, scrim)
        status_text = self.status_labels.get(item.availability, item.availability)
        status_font = _font(13, 700)
        painter.setFont(status_font)
        pill_width = measure_text(status_text, status_font) + 26
        pill = QRectF(
            cover.center().x() - pill_width / 2,
            cover.center().y() - 13,
            pill_width,
            26,
        )
        if item.availability == "offline":
            pill_color, text_color = (
                QColor(palette["offline_bg"]),
                QColor(palette["offline_text"]),
            )
        else:
            pill_color, text_color = (
                QColor(palette["missing_bg"]),
                QColor(palette["missing_text"]),
            )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pill_color)
        painter.drawRect(pill)
        painter.setPen(text_color)
        painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), status_text)
        painter.restore()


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


class LibraryTableView(ItemDragMixin, QTableView):
    """Virtualized seven-column compact list sharing the catalog model.

    Sorting stays with the catalog query (header clicks emit ``sort_requested``)
    so a 50k library never gets sorted or fully loaded in the GUI thread.
    """

    sort_requested = Signal(int)
    column_widths_changed = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._header = LibraryTableHeader(self)
        self.setHorizontalHeader(self._header)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(TABLE_ROW_HEIGHT)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setShowGrid(False)
        self.setAlternatingRowColors(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSortingEnabled(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setCornerButtonEnabled(False)
        self.setItemDelegate(LibraryRowDelegate(self))
        self._header.sectionClicked.connect(self.sort_requested.emit)
        self._header.sectionResized.connect(self._on_section_resized)
        self._last_fit_width = -1
        self._bound_model = None
        self._custom_widths: tuple[int, ...] | None = None
        self._applying_widths = False
        self.viewport().installEventFilter(self)

    def setModel(self, model) -> None:  # noqa: N802 - Qt override
        previous = self._bound_model
        if previous is not None:
            try:
                previous.headerDataChanged.disconnect(self._on_header_data_changed)
            except (RuntimeError, TypeError):
                pass
        super().setModel(model)
        self._bound_model = model
        if model is not None:
            model.headerDataChanged.connect(self._on_header_data_changed)
        self._last_fit_width = -1
        self.fit_columns()

    def _on_header_data_changed(self, *_args) -> None:
        self._last_fit_width = -1
        self.fit_columns(force=True)
        self._header.viewport().update()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            self.fit_columns()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.fit_columns()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.fit_columns(force=True)

    def refresh_columns(self) -> None:
        self._last_fit_width = -1
        self.fit_columns(force=True)

    def column_widths_snapshot(self) -> tuple[int, ...]:
        """Current section widths in logical pixels (seven columns)."""
        return tuple(self._header.sectionSize(column) for column in range(len(TABLE_COLUMNS)))

    def custom_column_widths(self) -> tuple[int, ...]:
        """User/resolved widths to remember, or ``()`` while auto-fitting."""
        return self._custom_widths or ()

    def set_saved_column_widths(self, widths: object) -> None:
        """Apply remembered widths; ``None``/invalid resets to auto-fit."""
        normalized: tuple[int, ...] | None = None
        if isinstance(widths, (list, tuple)) and len(widths) == len(TABLE_COLUMNS):
            if all(isinstance(width, int) and width > 0 for width in widths):
                normalized = tuple(int(width) for width in widths)
        if normalized == self._custom_widths:
            self._last_fit_width = -1
            self.fit_columns(force=True)
            return
        self._custom_widths = normalized
        self._last_fit_width = -1
        self.fit_columns(force=True)

    def _on_section_resized(self, _logical: int, _old: int, _new: int) -> None:
        if self._applying_widths:
            return
        widths = self.column_widths_snapshot()
        if len(widths) != len(TABLE_COLUMNS) or any(width <= 0 for width in widths):
            return
        self._custom_widths = widths
        self.column_widths_changed.emit(widths)

    def sync_sort_indicator(self, sort_key: str) -> None:
        """Mirror the active catalog sort key on the compact header."""
        indicator = table_sort_indicator(sort_key)
        if indicator is None:
            self._header.clear_sort_indicator()
        else:
            self._header.set_sort_indicator(indicator[0], indicator[1])

    def fit_columns(self, *, force: bool = False) -> None:
        """Apply remembered widths, otherwise size from hints (extra feeds title)."""
        model = self.model()
        if model is None or not hasattr(model, "column_widths"):
            return
        available = self.viewport().width()
        if available < 80:
            return
        if not force and available == self._last_fit_width:
            return
        self._last_fit_width = available
        minimums = list(model.column_widths())
        if len(minimums) != len(TABLE_COLUMNS):
            return
        if self._custom_widths is not None:
            widths = [
                max(minimums[column], self._custom_widths[column])
                for column in range(len(TABLE_COLUMNS))
            ]
        else:
            widths = minimums
            extra = max(0, available - sum(widths))
            widths[0] += extra
        self._applying_widths = True
        try:
            for column, width in enumerate(widths):
                if self._header.sectionSize(column) != width:
                    self._header.resizeSection(column, width)
        finally:
            self._applying_widths = False
