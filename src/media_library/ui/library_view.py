"""List model and painted card delegate for the library grid."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    Qt,
    Signal,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QTableView,
)

from ..library import LibraryItem
from .formatting import format_local_time, format_modified_ns, format_size
from .item_drag import ItemDragMixin
from .library_grid_view import CELL_HEIGHT as CELL_HEIGHT
from .library_grid_view import CELL_WIDTH as CELL_WIDTH
from .library_grid_view import GRID_MIN_WIDTH as GRID_MIN_WIDTH
from .library_grid_view import GRID_SCROLL_RESERVE as GRID_SCROLL_RESERVE
from .library_grid_view import GRID_TARGET_WIDTH as GRID_TARGET_WIDTH
from .library_grid_view import ITEM_ROLE as ITEM_ROLE
from .library_grid_view import WHEEL_SCROLL_STEP as WHEEL_SCROLL_STEP
from .library_grid_view import LibraryCardDelegate as LibraryCardDelegate
from .library_grid_view import LibraryGridView as LibraryGridView
from .library_grid_view import fit_grid_size as fit_grid_size
from .library_table_delegates import TABLE_CELL_PAD as TABLE_CELL_PAD
from .library_table_delegates import TABLE_HEADER_HEIGHT as TABLE_HEADER_HEIGHT
from .library_table_delegates import LibraryRowDelegate as LibraryRowDelegate
from .library_table_delegates import LibraryTableHeader as LibraryTableHeader
from .library_table_delegates import column_alignment as column_alignment
from .paint_kit import (
    SPACE_SCALE,
)
from .paint_kit import text_width as measure_text
from .paint_kit import ui_font as _font

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# QListView reserves the vertical-scrollbar extent while wrapping items, so
# column fitting uses the whole list width minus that reserve. Using the list
# width (not the viewport) keeps the column count stable when the scrollbar
# appears or disappears.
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
TABLE_ROW_HEIGHT = 36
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
