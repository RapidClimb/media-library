"""Dialog listing unfinished playback positions ("continue watching")."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..playback.positions import ResumablePlayback
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_clock, format_local_time

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class ContinueWatchingDialog(QDialog):
    """Show resumable items; ``selected_item_id`` is set when one is opened.

    The dialog only reads the local database. Entries that are missing,
    already finished, on offline roots, or outside the normal resume range
    are not listed. Accepting the dialog never starts playback itself: the
    caller (the main window) reveals the chosen item in the library.
    """

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self.entries: list[ResumablePlayback] = []
        self.selected_item_id: int | None = None
        self.load_error: str | None = None
        self.setObjectName("continueWatchingDialog")
        self.setWindowTitle(self._t("continue.watching.title"))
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
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        badge = QLabel(t("continue.watching.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(t("continue.watching.title"), root)
        title.setObjectName("playerHeaderTitle")
        title.setWordWrap(True)
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        close_button = QPushButton(t("continue.watching.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.reject)
        header.addWidget(close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(10)

        intro = QLabel(t("continue.watching.intro"), root)
        intro.setObjectName("metadataHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(8)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(10)

        self._list = QListWidget(root)
        self._list.setObjectName("continueWatchingList")
        self._list.setAccessibleName(t("continue.watching.list.accessible"))
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setWordWrap(True)
        self._list.itemSelectionChanged.connect(self._update_open_button)
        self._list.itemActivated.connect(self._on_item_activated)
        layout.addWidget(self._list, 1)

        self._empty_label = QLabel(root)
        self._empty_label.setObjectName("metadataHint")
        self._empty_label.setWordWrap(True)
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.hide()
        layout.addWidget(self._empty_label, 1)

        layout.addSpacing(12)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self._open_button = QPushButton(t("continue.watching.open"), root)
        self._open_button.setObjectName("primaryButton")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_selected)
        self._open_button.setEnabled(False)
        footer.addWidget(self._open_button)
        layout.addLayout(footer)

    # ------------------------------------------------------------------ data
    def _load_entries(self) -> None:
        try:
            roots = {root.id: root.online for root in self._context.library.list_roots()}
            self.entries = self._context.playback_positions.resumable(roots=roots)
        except Exception as exc:
            logger.exception("Could not load resumable playback positions")
            self.entries = []
            self.load_error = str(exc)

    def _entry_text(self, entry: ResumablePlayback) -> str:
        return self._t(
            "continue.watching.entry",
            title=entry.title,
            percent=f"{entry.percent:.0f}",
            position=format_clock(entry.position_seconds),
            duration=format_clock(entry.duration_seconds),
            updated=format_local_time(entry.updated_at),
        )

    def _populate(self) -> None:
        t = self._t
        self._list.clear()
        if not self.entries:
            self._list.hide()
            self._empty_label.setText(
                t("continue.watching.load_failed", detail=self.load_error)
                if self.load_error is not None
                else t("continue.watching.empty")
            )
            self._empty_label.show()
            self._summary_label.setText(t("continue.watching.summary_empty"))
            self._open_button.setEnabled(False)
            return
        self._empty_label.hide()
        for entry in self.entries:
            row = QListWidgetItem(self._entry_text(entry))
            row.setData(Qt.ItemDataRole.UserRole, entry.item_id)
            row.setToolTip(entry.media_relative_path)
            self._list.addItem(row)
        self._list.show()
        self._summary_label.setText(t("continue.watching.summary", count=len(self.entries)))
        self._list.setCurrentRow(0)
        self._update_open_button()

    # ------------------------------------------------------------------ actions
    def _current_item_id(self) -> int | None:
        item = self._list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return int(value) if value is not None else None

    def _update_open_button(self) -> None:
        self._open_button.setEnabled(self._current_item_id() is not None)

    def _on_item_activated(self, _item: QListWidgetItem) -> None:
        self._open_selected()

    def _open_selected(self) -> None:
        item_id = self._current_item_id()
        if item_id is None:
            return
        self.selected_item_id = item_id
        self.accept()

    def entry_row(self, item_id: int) -> int:
        """Return the row of ``item_id`` or -1; handy for callers and tests."""
        for row in range(self._list.count()):
            if self._list.item(row).data(Qt.ItemDataRole.UserRole) == item_id:
                return row
        return -1

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())
