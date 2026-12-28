"""Behavioural mixin extracted from MaintenanceDialog (maintenance_dialog.py)."""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QThreadPool, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QFileDialog, QListWidgetItem

from ..errors import format_error_for_user, to_app_error
from ..fingerprint_index import FingerprintRefreshReport
from ..library import LibraryError
from ..maintenance import (
    STATE_PATH_MISSING,
    MaintenanceError,
    MaintenanceHistoryRecord,
    RelocationCandidate,
    RootHealth,
)
from ..tasks import FingerprintWorker
from .dialog_base import ToolDialog
from .endfield_polish import set_text_tone
from .formatting import format_local_time, format_size

if TYPE_CHECKING:
    from ..library import LibraryItem


class MaintenanceDialogActionsMixin(ToolDialog):
    """Methods of MaintenanceDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _alive: Any
        _cancel_event: threading.Event | None
        _candidate_hint_label: Any
        _candidate_source_id: int | None
        _candidates: list[RelocationCandidate]
        _candidates_empty: Any
        _candidates_list: Any
        _candidates_stack: Any
        _closing: Any
        _confirm: Any
        _fingerprint_cancel_button: Any
        _fingerprint_progress: Any
        _fingerprint_running: Any
        _fingerprint_status_label: Any
        _fingerprint_worker: FingerprintWorker | None
        _fingerprints: Any
        _fit_item_height: Any
        _health: list[RootHealth]
        _history: list[MaintenanceHistoryRecord]
        _history_kind_text: Any
        _history_list: Any
        _history_target_text: Any
        _last_fingerprint_report: FingerprintRefreshReport | None
        _library: Any
        _maintenance: Any
        _missing_items: list[LibraryItem]
        _missing_list: Any
        _refresh_all: Any
        _roots_list: Any
        _show_status: Any
        _sync_list_stack: Any
        _t: Any
        _update_action_buttons: Any

    def _selected_root_id(self) -> int | None:
        item = self._roots_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, int) else None

    def _selected_root_health(self) -> RootHealth | None:
        root_id = self._selected_root_id()
        if root_id is None:
            return None
        return next((entry for entry in self._health if entry.root_id == root_id), None)

    def _selected_missing_item(self) -> LibraryItem | None:
        item = self._missing_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(value, int):
            return None
        return next((entry for entry in self._missing_items if entry.id == value), None)

    def _selected_candidate(self) -> RelocationCandidate | None:
        item = self._candidates_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(value, int):
            return None
        return next((entry for entry in self._candidates if entry.item_id == value), None)

    def _selected_history_id(self) -> int | None:
        item = self._history_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, int) else None

    def _selected_history_record(self) -> MaintenanceHistoryRecord | None:
        history_id = self._selected_history_id()
        if history_id is None:
            return None
        return next((entry for entry in self._history if entry.id == history_id), None)

    def _on_root_selected(self, _row: int) -> None:
        self._update_action_buttons()

    def _on_missing_selected(self, _row: int) -> None:
        item = self._selected_missing_item()
        if self._candidate_source_id is not None and (
            item is None or item.id != self._candidate_source_id
        ):
            self._clear_candidates()
        self._update_action_buttons()

    def _on_candidate_selected(self, _row: int) -> None:
        self._update_action_buttons()

    def _on_history_selected(self, _row: int) -> None:
        self._update_action_buttons()

    def _clear_candidates(self) -> None:
        self._candidates = []
        self._candidate_source_id = None
        self._candidates_list.blockSignals(True)
        self._candidates_list.clear()
        self._candidates_list.setCurrentRow(-1)
        self._candidates_list.blockSignals(False)
        self._sync_list_stack(self._candidates_stack, self._candidates_list, self._candidates_empty)
        self._candidate_hint_label.setText(self._t("maintenance.missing.find_hint"))
        self._update_action_buttons()

    def _candidate_text(self, candidate: RelocationCandidate) -> str:
        t = self._t
        size = candidate.total_bytes if candidate.total_bytes is not None else candidate.size_bytes
        size_text = format_size(size) or t("maintenance.candidates.size_unknown")
        relationship = (
            t("maintenance.candidates.same_root")
            if candidate.same_root
            else t("maintenance.candidates.other_root")
        )
        return t(
            "maintenance.candidates.entry",
            title=candidate.title or candidate.name,
            kind=candidate.kind,
            path=candidate.full_path,
            root=candidate.root_path,
            relationship=relationship,
            size=size_text,
            algo=candidate.algo,
            digest=candidate.value[:12],
        )

    def _populate_candidates(self, item: LibraryItem | None) -> None:
        t = self._t
        self._candidates_list.blockSignals(True)
        self._candidates_list.clear()
        for candidate in self._candidates:
            entry = QListWidgetItem(self._candidate_text(candidate))
            self._fit_item_height(self._candidates_list, entry)
            entry.setData(Qt.ItemDataRole.UserRole, candidate.item_id)
            entry.setToolTip(candidate.full_path)
            self._candidates_list.addItem(entry)
        self._candidates_list.setCurrentRow(-1)
        self._candidates_list.blockSignals(False)
        self._sync_list_stack(self._candidates_stack, self._candidates_list, self._candidates_empty)
        if item is None:
            self._candidate_hint_label.setText(t("maintenance.missing.find_hint"))
        elif self._candidates:
            self._candidate_hint_label.setText(
                t(
                    "maintenance.missing.find_found",
                    name=item.effective_title or item.name,
                    count=len(self._candidates),
                )
            )
        else:
            self._candidate_hint_label.setText(t("maintenance.missing.find_none"))
        self._update_action_buttons()

    def _on_find_candidates(self) -> None:
        if self._fingerprint_running:
            return
        item = self._selected_missing_item()
        if item is None:
            self._show_status(self._t("maintenance.missing.find_hint"), error=True)
            return
        try:
            candidates = self._maintenance.find_relocation_candidates(item.id)
        except MaintenanceError as exc:
            # Never leave candidates from an earlier lookup next to a failure.
            self._clear_candidates()
            self._show_status(
                self._t("maintenance.missing.find_failed", detail=str(exc)), error=True
            )
            return
        self._candidate_source_id = item.id
        self._candidates = list(candidates)
        self._populate_candidates(item)

    def _on_relink(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        item = self._selected_missing_item()
        candidate = self._selected_candidate()
        if item is None or candidate is None or self._candidate_source_id != item.id:
            self._show_status(t("maintenance.relink.need_selection"), error=True)
            return
        title = item.effective_title or item.name
        if not self._confirm(
            t("maintenance.relink.title"),
            t(
                "maintenance.relink.confirm",
                source=title,
                source_path=item.full_path,
                candidate_path=candidate.full_path,
                algo=candidate.algo,
            ),
        ):
            return
        try:
            self._maintenance.relink_item(item.id, candidate.item_id)
        except MaintenanceError as exc:
            logger.warning(
                "Could not relink item %s: %s",
                item.id,
                to_app_error(exc).detail,
            )
            self._show_status(
                format_error_for_user(exc, self._t, message_key="maintenance.relink.failed"),
                error=True,
            )
            self._refresh_all()
            return
        self._clear_candidates()
        if not self._refresh_all():
            return
        self._show_status(t("maintenance.relink.done", name=title))

    def _on_relocate_root(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        root = self._selected_root_health()
        if root is None or root.state != STATE_PATH_MISSING:
            self._show_status(t("maintenance.roots.needs_selection"), error=True)
            return
        start_dir = self._relocation_start_dir(root)
        folder = QFileDialog.getExistingDirectory(
            self,
            t("maintenance.roots.choose_title"),
            start_dir,
            QFileDialog.Option.ShowDirsOnly,
        )
        if not folder:
            return
        if not self._confirm(
            t("maintenance.roots.relocate_title"),
            t(
                "maintenance.roots.relocate_confirm",
                category=t(f"nav.{root.category}"),
                new_path=folder,
                old_path=root.last_known_path,
            ),
        ):
            return
        try:
            self._maintenance.relocate_root(root.root_id, folder)
        except MaintenanceError as exc:
            logger.warning(
                "Could not relocate root %s: %s",
                root.root_id,
                to_app_error(exc).detail,
            )
            self._show_status(
                format_error_for_user(
                    exc, self._t, message_key="maintenance.roots.relocate_failed"
                ),
                error=True,
            )
            return
        try:
            report = self._library.scan(root_ids=[root.root_id])
        except (LibraryError, MaintenanceError, OSError, sqlite3.Error) as exc:
            self._show_status(
                t(
                    "maintenance.roots.relocate_scan_failed",
                    path=folder,
                    detail=to_app_error(exc).detail,
                ),
                error=True,
            )
            self._refresh_all()
            return
        result = report.roots[0] if report.roots else None
        if result is None or result.status != "scanned":
            detail = (
                result.error
                if result is not None and result.error
                else (result.status if result is not None else "no root")
            )
            self._show_status(
                t("maintenance.roots.relocate_scan_failed", path=folder, detail=detail),
                error=True,
            )
            self._refresh_all()
            return
        if not self._refresh_all():
            return
        self._show_status(t("maintenance.roots.relocate_done", path=result.path or folder))

    @staticmethod
    def _relocation_start_dir(root: RootHealth) -> str:
        last_known = Path(root.last_known_path)
        if last_known.is_dir():
            return str(last_known)
        parent = last_known.parent
        if parent.is_dir():
            return str(parent)
        return str(Path.home())

    def _on_undo(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        record = self._selected_history_record()
        if record is None or record.undone_at is not None:
            self._show_status(t("maintenance.history.need_selection"), error=True)
            return
        if not self._confirm(
            t("maintenance.history.undo_title"),
            t(
                "maintenance.history.undo_confirm",
                kind=self._history_kind_text(record.kind),
                target=self._history_target_text(record),
                time=format_local_time(record.created_at),
            ),
        ):
            return
        try:
            self._maintenance.undo(record.id)
        except MaintenanceError as exc:
            logger.warning(
                "Could not undo maintenance history %s: %s",
                record.id,
                to_app_error(exc).detail,
            )
            self._show_status(
                format_error_for_user(exc, self._t, message_key="maintenance.history.undo_failed"),
                error=True,
            )
            self._refresh_all()
            return
        if not self._refresh_all():
            return
        self._show_status(t("maintenance.history.undo_done"))

    def _on_build_fingerprints(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        self._fingerprint_running = True
        self._last_fingerprint_report = None
        self._closing = False
        self._cancel_event = threading.Event()
        worker = FingerprintWorker(self._fingerprints, cancel_event=self._cancel_event)
        self._fingerprint_worker = worker
        worker.signals.progress.connect(self._on_fingerprint_progress)
        worker.signals.finished.connect(self._on_fingerprint_finished)
        worker.signals.failed.connect(self._on_fingerprint_failed)
        self._fingerprint_progress.setRange(0, 0)
        self._fingerprint_progress.setValue(0)
        self._fingerprint_progress.setVisible(True)
        self._fingerprint_status_label.setText(t("maintenance.fingerprint.starting"))
        set_text_tone(self._fingerprint_status_label, "muted")
        self._update_action_buttons()
        QThreadPool.globalInstance().start(worker)

    def _on_cancel_fingerprints(self) -> None:
        if not self._fingerprint_running or self._fingerprint_worker is None:
            return
        self._fingerprint_worker.cancel()
        self._fingerprint_cancel_button.setEnabled(False)
        self._fingerprint_status_label.setText(self._t("maintenance.fingerprint.cancel_requested"))

    @Slot(int, int)
    def _on_fingerprint_progress(self, done: int, total: int) -> None:
        if self._closing or not self._alive():
            return
        self._fingerprint_progress.setVisible(True)
        if total > 0:
            self._fingerprint_progress.setRange(0, total)
            self._fingerprint_progress.setValue(min(max(done, 0), total))
        else:
            self._fingerprint_progress.setRange(0, 1)
            self._fingerprint_progress.setValue(1 if done > 0 else 0)
        self._fingerprint_status_label.setText(
            self._t("maintenance.fingerprint.progress", done=done, total=total)
        )

    @Slot(object)
    def _on_fingerprint_finished(self, report: object) -> None:
        self._fingerprint_worker = None
        self._fingerprint_running = False
        if self._closing or not self._alive():
            return
        if not isinstance(report, FingerprintRefreshReport):
            self._fingerprint_progress.setRange(0, 1)
            self._fingerprint_progress.setValue(0)
            self._fingerprint_progress.setVisible(False)
            self._fingerprint_status_label.setText(
                self._t("maintenance.fingerprint.failed", detail="Unexpected result")
            )
            set_text_tone(self._fingerprint_status_label, "attention")
            self._update_action_buttons()
            return
        self._last_fingerprint_report = report
        attempted = report.succeeded + report.failed
        if report.candidates > 0:
            self._fingerprint_progress.setRange(0, report.candidates)
            self._fingerprint_progress.setValue(min(max(attempted, 0), report.candidates))
            self._fingerprint_progress.setVisible(True)
        else:
            self._fingerprint_progress.setRange(0, 1)
            self._fingerprint_progress.setValue(0)
            self._fingerprint_progress.setVisible(False)
        key = (
            "maintenance.fingerprint.done_cancelled"
            if report.cancelled
            else "maintenance.fingerprint.done"
        )
        text = self._t(
            key,
            succeeded=report.succeeded,
            failed=report.failed,
            skipped=report.skipped,
        )
        if report.failures:
            first = report.failures[0]
            detail = self._t(
                "maintenance.fingerprint.failure_detail",
                item_id=first.item_id,
                error=first.error,
            )
            text = f"{text} {detail}"
        self._fingerprint_status_label.setText(text)
        set_text_tone(
            self._fingerprint_status_label,
            "attention" if report.failed and not report.succeeded else "ink",
        )
        self._refresh_all()
        self._update_action_buttons()

    @Slot(str)
    def _on_fingerprint_failed(self, message: str) -> None:
        self._fingerprint_worker = None
        self._fingerprint_running = False
        if self._closing or not self._alive():
            return
        self._fingerprint_progress.setRange(0, 1)
        self._fingerprint_progress.setValue(0)
        self._fingerprint_progress.setVisible(False)
        self._fingerprint_status_label.setText(
            self._t("maintenance.fingerprint.failed", detail=message)
        )
        set_text_tone(self._fingerprint_status_label, "attention")
        self._update_action_buttons()

    def _request_fingerprint_cancel(self) -> None:
        worker = self._fingerprint_worker
        if worker is None:
            return
        worker.cancel()
        if self._fingerprint_running and not self._closing:
            self._fingerprint_cancel_button.setEnabled(False)
            self._fingerprint_status_label.setText(
                self._t("maintenance.fingerprint.cancel_requested")
            )

    def reject(self) -> None:
        self._closing = True
        self._request_fingerprint_cancel()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        self._closing = True
        self._request_fingerprint_cancel()
        super().closeEvent(event)


logger = logging.getLogger(__name__)
