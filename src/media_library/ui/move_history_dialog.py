"""History of inbox moves: method, conflict handling, outcome, paths, and undo."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..errors import format_error_for_user, to_app_error
from .dialog_base import WrappedListDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_local_time, format_size

if TYPE_CHECKING:
    from ..app import AppContext
    from ..moving import MoveRecord, MoveService

logger = logging.getLogger(__name__)


class MoveHistoryDialog(WrappedListDialog):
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
        self._records: list[MoveRecord] = []
        self._undo_reasons: list[str | None] = []
        self.undo_performed = False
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
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        close_button = QPushButton(t("inbox.history.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.close)
        header = DialogHeader(
            root,
            eyebrow=t("inbox.history.badge"),
            title=t("inbox.history.window_title"),
            trailing=close_button,
        )
        self._header = header
        header.add_to(layout)
        layout.addSpacing(12)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        layout.addWidget(self._summary_label)
        layout.addSpacing(12)

        self._list = QListWidget(root)
        self._list.setObjectName("trackList")
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setWordWrap(True)
        self._list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentRowChanged.connect(self._on_selection_changed)
        layout.addWidget(self._list, 1)

        self._empty_state = EmptyState(parent=root)
        self._empty_state.hide()
        layout.addWidget(self._empty_state, 1)
        layout.addSpacing(8)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._status_label = QLabel(root)
        self._status_label.setObjectName("moveHistoryStatus")
        self._status_label.setWordWrap(True)
        footer.addWidget(self._status_label, 1)
        self._undo_button = QPushButton(t("inbox.undo.button"), root)
        self._undo_button.setObjectName("secondaryButton")
        self._undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._undo_button.setEnabled(False)
        self._undo_button.clicked.connect(self._on_undo_clicked)
        footer.addWidget(self._undo_button)
        layout.addLayout(footer)

    def _populate(self) -> None:
        records = self._mover.recent_history(limit=200)
        self._records = records
        self._undo_reasons = [self._mover.undo_block_reason(record) for record in records]
        self._list.clear()
        if not records:
            self._list.hide()
            self._empty_state.set_text(self._t("inbox.history.empty"))
            self._empty_state.show()
            self._summary_label.hide()
            self._undo_button.setEnabled(False)
            return
        self._empty_state.hide()
        self._summary_label.show()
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
            text = "\n".join(lines)
            item = QListWidgetItem(text)
            item.setSizeHint(QSize(0, self._wrapped_item_height(text)))
            item.setToolTip(record.destination_path)
            self._list.addItem(item)
        self._list.show()
        self._on_selection_changed(self._list.currentRow())

    def _selected_record(self) -> tuple[MoveRecord, str | None] | None:
        row = self._list.currentRow()
        if not 0 <= row < len(self._records):
            return None
        return self._records[row], self._undo_reasons[row]

    def _on_selection_changed(self, _row: int = -1) -> None:
        selected = self._selected_record()
        if selected is None:
            self._undo_button.setEnabled(False)
            self._undo_button.setToolTip(self._t("inbox.undo.select_hint"))
            return
        _, reason = selected
        self._undo_button.setEnabled(reason is None)
        self._undo_button.setToolTip(
            self._t("inbox.undo.ready")
            if reason is None
            else self._t(f"inbox.undo.reason.{reason}")
        )

    def _on_undo_clicked(self) -> None:
        selected = self._selected_record()
        if selected is None:
            return
        record, reason = selected
        if reason is not None:
            self._status_label.setText(self._t(f"inbox.undo.reason.{reason}"))
            return
        if not self._confirm(
            self._t("inbox.undo.confirm_title"),
            self._t(
                "inbox.undo.confirm_text",
                name=record.original_name,
                destination=record.destination_path,
                source=record.source_path,
            ),
        ):
            return
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            result = self._mover.undo_move(record.id)
        except Exception as exc:
            logger.warning(
                "Could not undo move record %s: %s",
                record.id,
                to_app_error(exc).detail,
            )
            QApplication.restoreOverrideCursor()
            self._status_label.setText(
                format_error_for_user(exc, self._t, message_key="inbox.undo.failed")
            )
            return
        QApplication.restoreOverrideCursor()
        self.undo_performed = True
        self._populate()
        self._status_label.setText(
            self._t("inbox.undo.done", name=record.original_name, path=str(result.restored_path))
        )
