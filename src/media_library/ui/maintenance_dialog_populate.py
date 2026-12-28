"""Behavioural mixin extracted from MaintenanceDialog (maintenance_dialog.py)."""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QListWidgetItem

from ..fingerprint_index import FingerprintIndexError
from ..library import LibraryError
from ..maintenance import (
    STATE_ONLINE,
    STATE_PATH_MISSING,
    STATE_VOLUME_OFFLINE,
    MaintenanceError,
    MaintenanceHistoryRecord,
    RootHealth,
)
from ..operation_journal import Operation, OperationJournalError
from .dialog_base import ToolDialog
from .formatting import format_local_time
from .maintenance_dialog_common import _HISTORY_KINDS
from .paint_kit import text_width

if TYPE_CHECKING:
    from ..library import LibraryItem


class MaintenanceDialogPopulateMixin(ToolDialog):
    """Methods of MaintenanceDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _all_items: dict[int, LibraryItem]
        _attention_label: Any
        _candidate_source_id: int | None
        _clear_candidates: Any
        _context: Any
        _find_candidates_button: Any
        _fingerprint_button: Any
        _fingerprint_cancel_button: Any
        _fingerprints: Any
        _fingerprint_running: Any
        _fingerprint_section_summary_label: Any
        _fingerprint_summary_label: Any
        _fit_item_height: Any
        _health: list[RootHealth]
        _history: list[MaintenanceHistoryRecord]
        _history_empty: Any
        _history_list: Any
        _history_stack: Any
        _journal: Any
        _library: Any
        _maintenance: Any
        _missing_empty: Any
        _missing_items: list[LibraryItem]
        _missing_list: Any
        _missing_stack: Any
        _missing_summary_label: Any
        _on_missing_selected: Any
        _relink_button: Any
        _relocate_button: Any
        _roots_empty: Any
        _roots_list: Any
        _roots_stack: Any
        _roots_summary_label: Any
        _selected_candidate: Any
        _selected_history_id: Any
        _selected_history_record: Any
        _selected_missing_item: Any
        _selected_root_health: Any
        _selected_root_id: Any
        _show_status: Any
        _sync_list_stack: Any
        _t: Any
        _undo_button: Any

    def _refresh_all(self) -> bool:
        """Reload roots, missing items, history and fingerprint stats from disk.

        Selections are kept when the same row still exists; the candidate list
        is dropped when its missing item is no longer the selected one.
        """
        previous_root_id = self._selected_root_id()
        previous_missing = self._selected_missing_item()
        previous_missing_id = previous_missing.id if previous_missing is not None else None
        previous_history_id = self._selected_history_id()
        try:
            self._journal.reconcile()
            attention = self._journal.needs_attention()
        except OperationJournalError, sqlite3.Error:
            logger.exception("Could not reconcile the operation journal")
            attention = ()
        try:
            health = self._maintenance.list_root_health()
            missing_items = self._library.list_items("all", availability="missing")
            all_items = self._library.list_items()
            history = self._maintenance.list_history()
        except (MaintenanceError, LibraryError, sqlite3.Error) as exc:
            logger.exception("Could not refresh the maintenance dialog")
            self._show_status(self._t("maintenance.refresh_failed", detail=str(exc)), error=True)
            return False
        self._update_attention(attention)
        self._health = list(health)
        self._missing_items = list(missing_items)
        self._all_items = {item.id: item for item in all_items}
        self._history = list(history)
        self._populate_roots(select_root_id=previous_root_id)
        self._populate_missing(select_missing_id=previous_missing_id)
        self._populate_history(select_history_id=previous_history_id)
        selected_missing = self._selected_missing_item()
        if (
            self._candidate_source_id is None
            or selected_missing is None
            or selected_missing.id != self._candidate_source_id
        ):
            self._clear_candidates()
        self._update_overview()
        self._update_action_buttons()
        return True

    def _update_attention(self, operations: tuple[Operation, ...]) -> None:
        if operations:
            kinds = ", ".join(sorted({operation.kind for operation in operations}))
            self._attention_label.setText(
                self._t(
                    "maintenance.attention.summary",
                    count=len(operations),
                    kinds=kinds,
                )
            )
            self._attention_label.setVisible(True)
        else:
            self._attention_label.clear()
            self._attention_label.setVisible(False)

    def _populate_roots(self, *, select_root_id: int | None) -> None:
        t = self._t
        self._roots_list.blockSignals(True)
        self._roots_list.clear()
        row_to_select = -1
        for index, entry in enumerate(self._health):
            state_text = t(f"maintenance.roots.state.{entry.state}")
            if entry.state == STATE_ONLINE and entry.resolved_root is not None:
                path_text = str(entry.resolved_root)
            else:
                path_text = entry.last_known_path
            text = t(
                "maintenance.roots.entry",
                category=t(f"nav.{entry.category}"),
                state=state_text,
                path=path_text,
                label=entry.volume_label or "—",
                serial=entry.volume_serial or "—",
                relative=entry.relative_path or "/",
            )
            item = QListWidgetItem(text)
            self._fit_item_height(self._roots_list, item)
            item.setData(Qt.ItemDataRole.UserRole, entry.root_id)
            item.setToolTip(path_text)
            self._roots_list.addItem(item)
            if entry.root_id == select_root_id:
                row_to_select = index
        if row_to_select >= 0:
            self._roots_list.setCurrentRow(row_to_select)
        self._roots_list.blockSignals(False)
        self._sync_list_stack(self._roots_stack, self._roots_list, self._roots_empty)

    def _populate_missing(self, *, select_missing_id: int | None) -> None:
        t = self._t
        self._missing_list.blockSignals(True)
        self._missing_list.clear()
        row_to_select = -1
        for index, entry in enumerate(self._missing_items):
            title = entry.effective_title or entry.name
            if title != entry.name:
                title = f"{title} / {entry.name}"
            missing_at = (
                format_local_time(entry.missing_at)
                if entry.missing_at is not None
                else t("maintenance.missing.unknown_time")
            )
            text = t(
                "maintenance.missing.entry",
                title=title,
                category=t(f"nav.{entry.category}"),
                path=entry.full_path,
                missing_at=missing_at,
            )
            item = QListWidgetItem(text)
            self._fit_item_height(self._missing_list, item)
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            item.setToolTip(entry.full_path)
            self._missing_list.addItem(item)
            if entry.id == select_missing_id:
                row_to_select = index
        if row_to_select >= 0:
            self._missing_list.setCurrentRow(row_to_select)
        self._missing_list.blockSignals(False)
        self._sync_list_stack(self._missing_stack, self._missing_list, self._missing_empty)
        self._on_missing_selected(self._missing_list.currentRow())

    def _history_kind_text(self, kind: str) -> str:
        if kind in _HISTORY_KINDS:
            return self._t(f"maintenance.history.kind.{kind}")
        return kind

    def _history_target_text(self, record: MaintenanceHistoryRecord) -> str:
        if record.kind == "item_relink":
            item = self._all_items.get(record.target_id)
            if item is not None:
                return self._t(
                    "maintenance.history.target_item",
                    name=item.effective_title or item.name,
                    id=record.target_id,
                )
        elif record.kind == "root_relocate":
            health = next(
                (entry for entry in self._health if entry.root_id == record.target_id),
                None,
            )
            if health is not None:
                return self._t(
                    "maintenance.history.target_root",
                    category=self._t(f"nav.{health.category}"),
                    id=record.target_id,
                )
        return self._t("maintenance.history.unknown_target", id=record.target_id)

    def _populate_history(self, *, select_history_id: int | None) -> None:
        t = self._t
        self._history_list.blockSignals(True)
        self._history_list.clear()
        row_to_select = -1
        for index, record in enumerate(self._history):
            kind_text = self._history_kind_text(record.kind)
            target_text = self._history_target_text(record)
            state_text = (
                t("maintenance.history.undone")
                if record.undone_at is not None
                else t("maintenance.history.active")
            )
            text = t(
                "maintenance.history.entry",
                kind=kind_text,
                target=target_text,
                time=format_local_time(record.created_at),
                state=state_text,
            )
            item = QListWidgetItem(text)
            self._fit_item_height(self._history_list, item)
            item.setData(Qt.ItemDataRole.UserRole, record.id)
            self._history_list.addItem(item)
            if record.id == select_history_id:
                row_to_select = index
        if row_to_select >= 0:
            self._history_list.setCurrentRow(row_to_select)
        self._history_list.blockSignals(False)
        self._sync_list_stack(self._history_stack, self._history_list, self._history_empty)

    @staticmethod
    def _fit_summary_label(label: QLabel) -> None:
        text = label.text()
        if text:
            label.setMinimumWidth(text_width(text, label.font()) + 4)

    def _update_overview(self) -> None:
        t = self._t
        online = sum(1 for entry in self._health if entry.state == STATE_ONLINE)
        offline = sum(1 for entry in self._health if entry.state == STATE_VOLUME_OFFLINE)
        path_missing = sum(1 for entry in self._health if entry.state == STATE_PATH_MISSING)
        self._roots_summary_label.setText(
            t("maintenance.overview.roots", online=online, offline=offline, missing=path_missing)
        )
        self._missing_summary_label.setText(
            t("maintenance.overview.missing", count=len(self._missing_items))
        )
        try:
            status = self._fingerprints.count_status()
        except FingerprintIndexError, sqlite3.Error:
            logger.exception("Could not read fingerprint statistics")
            self._fingerprint_summary_label.setText(t("maintenance.fingerprint.stats_failed"))
            self._fingerprint_section_summary_label.setText(
                t("maintenance.fingerprint.stats_failed")
            )
            for label in (
                self._roots_summary_label,
                self._missing_summary_label,
                self._fingerprint_summary_label,
            ):
                self._fit_summary_label(label)
            return
        stored, total, pending = status.stored, status.total, status.pending
        self._fingerprint_summary_label.setText(
            t(
                "maintenance.overview.fingerprints",
                done=stored,
                total=total,
                pending=pending,
            )
        )
        for label in (
            self._roots_summary_label,
            self._missing_summary_label,
            self._fingerprint_summary_label,
        ):
            self._fit_summary_label(label)
        self._fingerprint_section_summary_label.setText(
            t(
                "maintenance.fingerprint.summary",
                done=stored,
                total=total,
                pending=pending,
            )
        )

    def _update_action_buttons(self) -> None:
        busy = self._fingerprint_running
        root = self._selected_root_health()
        self._relocate_button.setEnabled(
            not busy and root is not None and root.state == STATE_PATH_MISSING
        )
        self._find_candidates_button.setEnabled(
            not busy and self._selected_missing_item() is not None
        )
        self._relink_button.setEnabled(not busy and self._selected_candidate() is not None)
        record = self._selected_history_record()
        self._undo_button.setEnabled(not busy and record is not None and record.undone_at is None)
        # Refreshing and cancelling stay available while the index is rebuilt;
        # every action that mutates catalog rows or root paths waits for it.
        self._fingerprint_button.setEnabled(not busy)
        self._fingerprint_cancel_button.setEnabled(busy)


logger = logging.getLogger(__name__)
