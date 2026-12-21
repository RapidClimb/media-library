"""Dialog choosing one readable book file inside a multi-book library item.

Brief: primary = the book file name with its saved reading percentage;
secondary = "尚未阅读" for unread files; one primary action ("阅读"); the list
uses the same 1 px rule / accent-fill selection as the other list dialogs.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..reader import ReadableFile, ReadingPositions
from .dialog_base import WrappedListDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


class BookPickerDialog(WrappedListDialog):
    """List the readable files of one item; ``selected`` is set when accepted."""

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        files: list[ReadableFile],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self.item = item
        self.files: list[ReadableFile] = list(files)
        self.selected: ReadableFile | None = None
        self._positions = ReadingPositions(context.database)
        self.setObjectName("bookPickerDialog")
        self.setWindowTitle(self._t("book.picker.title"))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(640, 440)
        self.resize(820, 580)
        self._build_ui()
        polish_endfield(self)
        self._populate()
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        close_button = QPushButton(t("book.picker.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.reject)
        header = DialogHeader(
            root,
            eyebrow=t("book.picker.badge"),
            title=t("book.picker.title"),
            description=t("book.picker.intro"),
            trailing=close_button,
        )
        self._header = header
        header.add_to(layout)
        layout.addSpacing(16)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(12)

        self._list = QListWidget(root)
        self._list.setObjectName("bookPickerList")
        self._list.setAccessibleName(t("book.picker.list.accessible"))
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setWordWrap(True)
        self._list.itemSelectionChanged.connect(self._update_open_button)
        self._list.itemActivated.connect(self._on_item_activated)
        layout.addWidget(self._list, 1)

        self._empty_label = EmptyState(parent=root)
        self._empty_label.hide()
        layout.addWidget(self._empty_label, 1)

        layout.addSpacing(12)
        self._footer = QHBoxLayout()
        self._footer.setSpacing(8)
        self._footer.addStretch(1)
        self._open_button = QPushButton(t("book.picker.open"), root)
        self._open_button.setObjectName("primaryButton")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_selected)
        self._open_button.setEnabled(False)
        self._footer.addWidget(self._open_button)
        layout.addLayout(self._footer)

    # ------------------------------------------------------------------ data
    def _status_text(self, entry: ReadableFile) -> str:
        try:
            position = self._positions.get_for_item(self.item.id, entry.relative_path)
        except Exception:
            logger.exception(
                "Could not read reading position for item %s (%s)",
                self.item.id,
                entry.relative_path,
            )
            position = None
        if position is None:
            return self._t("book.picker.unread")
        return self._t("reader.progress", percent=f"{position.percent:.0f}")

    def _populate(self) -> None:
        t = self._t
        self._list.clear()
        if not self.files:
            self._list.hide()
            self._empty_label.set_text(t("book.picker.title"), t("book.picker.empty"))
            self._empty_label.show()
            self._summary_label.hide()
            self._open_button.setEnabled(False)
            self._open_button.hide()
            return
        self._empty_label.hide()
        self._summary_label.show()
        self._open_button.show()
        for index, entry in enumerate(self.files):
            row = QListWidgetItem(
                t("book.picker.entry", title=entry.relative_path, status=self._status_text(entry))
            )
            row.setData(Qt.ItemDataRole.UserRole, index)
            row.setToolTip(str(entry.path))
            self._list.addItem(row)
        self._list.show()
        self._summary_label.setText(t("book.picker.summary", count=len(self.files)))
        self._refresh_item_heights()
        self._list.setCurrentRow(0)
        self._update_open_button()

    # ------------------------------------------------------------------ actions
    def _current_index(self) -> int | None:
        item = self._list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        if 0 <= value < len(self.files):
            return value
        return None

    def _update_open_button(self) -> None:
        self._open_button.setEnabled(self._current_index() is not None)

    def _on_item_activated(self, _item: QListWidgetItem) -> None:
        self._open_selected()

    def _open_selected(self) -> None:
        index = self._current_index()
        if index is None:
            return
        self.selected = self.files[index]
        self.accept()

    def entry_row(self, relative_path: str) -> int:
        """Return the row of ``relative_path`` or -1; handy for callers and tests."""
        for row, entry in enumerate(self.files):
            if entry.relative_path == relative_path:
                return row
        return -1
