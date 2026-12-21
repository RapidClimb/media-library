"""Dialog listing unfinished reading positions ("continue reading")."""

from __future__ import annotations

import logging
from pathlib import Path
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

from ..reader import ReadingPosition, ReadingPositions
from .dialog_base import WrappedListDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_local_time
from .list_rows import apply_two_line_row

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class ContinueReadingDialog(WrappedListDialog):
    """Show saved reading positions; ``selected_position`` is set when one is opened.

    The dialog only reads the local database. Positions read to the end
    (99.5 % or more) are not listed. Accepting never opens a file itself: the
    caller (the main window) opens the chosen book in the reader.
    """

    FINISHED_PERCENT = 99.5
    LIMIT: int | None = None

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self.entries: list[ReadingPosition] = []
        self.selected_position: ReadingPosition | None = None
        self.load_error: str | None = None
        self.setObjectName("continueReadingDialog")
        self.setWindowTitle(self._t("continue.reading.title"))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(640, 440)
        self.resize(820, 580)
        self._build_ui()
        polish_endfield(self)
        self._load_entries()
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

        close_button = QPushButton(t("continue.reading.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.reject)
        header = DialogHeader(
            root,
            eyebrow=t("continue.reading.badge"),
            title=t("continue.reading.title"),
            description=t("continue.reading.intro"),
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
        self._list.setObjectName("continueReadingList")
        self._list.setAccessibleName(t("continue.reading.list.accessible"))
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
        self._open_button = QPushButton(t("continue.reading.open"), root)
        self._open_button.setObjectName("primaryButton")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_selected)
        self._open_button.setEnabled(False)
        self._footer.addWidget(self._open_button)
        layout.addLayout(self._footer)

    # ------------------------------------------------------------------ data
    def _load_entries(self) -> None:
        try:
            positions = ReadingPositions(self._context.database)
            recent = positions.list_recent(limit=None)
        except Exception as exc:
            logger.exception("Could not load reading positions")
            self.entries = []
            self.load_error = str(exc)
            return
        self.entries = [entry for entry in recent if entry.percent < self.FINISHED_PERCENT]

    def _entry_title(self, entry: ReadingPosition) -> str:
        if entry.title:
            return entry.title
        return Path(entry.path_key).stem or entry.path_key

    def _entry_text(self, entry: ReadingPosition) -> str:
        return self._t(
            "continue.reading.entry",
            title=self._entry_title(entry),
            percent=f"{entry.percent:.0f}",
            updated=format_local_time(entry.updated_at),
        )

    def _populate(self) -> None:
        t = self._t
        self._list.clear()
        if not self.entries:
            self._list.hide()
            detail = (
                t("continue.reading.load_failed", detail=self.load_error)
                if self.load_error is not None
                else t("continue.reading.empty")
            )
            self._empty_label.set_text(t("continue.reading.summary_empty"), detail)
            self._empty_label.show()
            self._summary_label.hide()
            self._open_button.setEnabled(False)
            self._open_button.hide()
            return
        self._empty_label.hide()
        self._summary_label.show()
        self._open_button.show()
        for index, entry in enumerate(self.entries):
            row = QListWidgetItem(self._entry_text(entry))
            row.setData(Qt.ItemDataRole.UserRole, index)
            row.setToolTip(entry.relative_path or entry.path_key)
            self._list.addItem(row)
            apply_two_line_row(self._list, row)
        self._list.show()
        self._summary_label.setText(t("continue.reading.summary", count=len(self.entries)))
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
        if 0 <= value < len(self.entries):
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
        self.selected_position = self.entries[index]
        self.accept()

    def entry_row(self, path_key: str) -> int:
        """Return the row of ``path_key`` or -1; handy for callers and tests."""
        for row, entry in enumerate(self.entries):
            if entry.path_key == path_key:
                return row
        return -1
