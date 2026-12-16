"""History of inbox moves: method, conflict handling, outcome, and paths."""

from __future__ import annotations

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

from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_local_time, format_size

if TYPE_CHECKING:
    from ..app import AppContext
    from ..moving import MoveService


class MoveHistoryDialog(QDialog):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._mover: MoveService = context.mover
        self._t = context.translator.tr
        self.setObjectName("moveHistoryDialog")
        self.setWindowTitle(self._t("inbox.history.window_title"))
        self.setModal(True)
        self.setMinimumSize(720, 460)
        self.resize(980, 640)
        self._build_ui()
        polish_endfield(self)
        self._populate()
        self._center_on_parent(parent)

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
        badge = QLabel(t("inbox.history.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(t("inbox.history.window_title"), root)
        title.setObjectName("playerHeaderTitle")
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        close_button = QPushButton(t("inbox.history.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.close)
        header.addWidget(close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(10)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        layout.addWidget(self._summary_label)
        layout.addSpacing(12)

        self._list = QListWidget(root)
        self._list.setObjectName("trackList")
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._list.setWordWrap(True)
        self._list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self._list, 1)

    def _populate(self) -> None:
        records = self._mover.recent_history(limit=200)
        if not records:
            self._summary_label.setText(self._t("inbox.history.empty"))
            self._list.hide()
            return
        self._summary_label.setText(self._t("inbox.history.summary", count=len(records)))
        for record in records:
            method = self._t(f"inbox.method.{record.method}")
            status = self._t(f"inbox.status.{record.status}")
            lines = [
                self._t(
                    "inbox.history.entry_title",
                    original=record.original_name,
                    category=self._t(f"nav.{record.category}"),
                    status=status,
                ),
                self._t(
                    "inbox.history.entry_detail",
                    finished=format_local_time(record.finished_at),
                    method=method,
                    files=record.file_count,
                    size=format_size(record.bytes_moved),
                ),
                self._t(
                    "inbox.history.entry_paths",
                    source=record.source_path,
                    destination=record.destination_path,
                ),
            ]
            if record.conflict_renamed:
                lines.append(self._t("inbox.history.entry_renamed", final=record.final_name))
            if record.message:
                lines.append(self._t("inbox.history.entry_message", message=record.message))
            item = QListWidgetItem("\n".join(lines))
            item.setToolTip(record.destination_path)
            self._list.addItem(item)
        self._list.show()

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())
