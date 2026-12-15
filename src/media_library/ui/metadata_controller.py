"""Controller for user-triggered DLsite metadata sync and pending failures."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from PySide6.QtCore import QObject, Signal

from ..metadata import DlsiteMetadataSync, DlsiteSyncReport, DlsiteSyncTarget
from ..tasks import PendingMetadataTask, PendingTaskStore, TaskCenter

logger = logging.getLogger(__name__)


class MetadataController(QObject):
    """Own metadata sync state; UI widgets stay in ``MainWindow``."""

    item_updated = Signal(int)
    progress_changed = Signal()
    state_changed = Signal()
    finished = Signal(object)

    def __init__(
        self,
        sync: DlsiteMetadataSync | None,
        task_center: TaskCenter,
        pending_store: PendingTaskStore,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._sync = sync
        self._task_center = task_center
        self._pending_store = pending_store
        self._active = False
        self._total = 0
        self._done = 0
        self._updated = 0
        self._failed = 0
        self._stop_reason: str | None = None
        self._summary_visible = False
        self._current_rj = ""
        self._active_targets: dict[int, DlsiteSyncTarget] = {}
        task_center.metadata_started.connect(self._on_started)
        task_center.metadata_item_started.connect(self._on_item_started)
        task_center.metadata_item_updated.connect(self._on_item_updated)
        task_center.metadata_progress.connect(self._on_progress)
        task_center.metadata_finished.connect(self._on_finished)

    @property
    def sync(self) -> DlsiteMetadataSync | None:
        return self._sync

    @property
    def active(self) -> bool:
        return self._active

    @property
    def total(self) -> int:
        return self._total

    @property
    def done(self) -> int:
        return self._done

    @property
    def updated(self) -> int:
        return self._updated

    @property
    def failed(self) -> int:
        return self._failed

    @property
    def stop_reason(self) -> str | None:
        return self._stop_reason

    @property
    def summary_visible(self) -> bool:
        return self._summary_visible

    @property
    def current_rj(self) -> str:
        return self._current_rj

    # ------------------------------------------------------------------ targets / actions
    def new_targets(self) -> list[DlsiteSyncTarget]:
        if self._sync is None:
            return []
        return self._sync.new_media_targets()

    def all_targets(self) -> list[DlsiteSyncTarget]:
        if self._sync is None:
            return []
        return self._sync.full_targets()

    def target_for_item(self, item_id: int) -> DlsiteSyncTarget | None:
        if self._sync is None:
            return None
        return self._sync.target_for_item(item_id)

    def pending_count(self) -> int:
        return len(self._pending_store.load())

    def start(
        self,
        targets: Sequence[DlsiteSyncTarget],
        *,
        prefer_cache: bool = False,
    ) -> bool:
        if self._sync is None:
            return False
        items = list(targets)
        if not items or self._task_center.metadata_active:
            return False
        self._active_targets = {target.item_id: target for target in items}
        started = self._task_center.start_metadata(self._sync, items, prefer_cache=prefer_cache)
        if not started:
            self._active_targets = {}
        return started

    def start_new(self) -> bool:
        try:
            targets = self.new_targets()
        except Exception:
            logger.exception("Could not determine new-media DLsite targets")
            return False
        return self.start(targets, prefer_cache=True) if targets else False

    def start_all(self) -> bool:
        try:
            targets = self.all_targets()
        except Exception:
            logger.exception("Could not determine full DLsite metadata targets")
            return False
        return self.start(targets) if targets else False

    def retry_pending(self) -> bool:
        if self._sync is None:
            return False
        tasks = self._pending_store.load()
        targets: list[DlsiteSyncTarget] = []
        seen: set[int] = set()
        for task in tasks:
            if task.item_id in seen:
                continue
            seen.add(task.item_id)
            targets.append(task.target())
        return self.start(targets) if targets else False

    def cancel(self) -> None:
        self._task_center.cancel_metadata()

    def clear_summary(self) -> None:
        self._summary_visible = False

    # ------------------------------------------------------------------ task callbacks
    def _on_started(self, total: int) -> None:
        self._active = True
        self._total = total
        self._done = 0
        self._updated = 0
        self._failed = 0
        self._stop_reason = None
        self._summary_visible = False
        self._current_rj = ""
        self.state_changed.emit()
        self.progress_changed.emit()

    def _on_item_started(self, rj_code: str) -> None:
        self._current_rj = rj_code
        self.progress_changed.emit()

    def _on_item_updated(self, item_id: int) -> None:
        if self._active:
            self._updated += 1
        self.item_updated.emit(item_id)

    def _on_progress(self, done: int, total: int) -> None:
        if not self._active:
            return
        self._done = done
        self._total = total
        self.progress_changed.emit()

    def _on_finished(self, report: object) -> None:
        self._active = False
        self._current_rj = ""
        self._done = self._total
        if isinstance(report, DlsiteSyncReport):
            self._updated = len(report.updated)
            self._failed = len(report.failed)
            self._stop_reason = report.stop_reason
            self._summary_visible = bool(report.updated or report.failed or report.stop_reason)
            self._persist_failures(report)
        else:
            logger.warning("Unexpected DLsite metadata sync result: %r", report)
            self._stop_reason = "error"
            self._summary_visible = True
        self._active_targets = {}
        self.state_changed.emit()
        self.finished.emit(report)

    def _persist_failures(self, report: DlsiteSyncReport) -> None:
        failures: list[PendingMetadataTask] = []
        for failure in report.failed:
            target = self._active_targets.get(failure.item_id)
            if target is not None:
                failures.append(
                    PendingTaskStore.failure_from_report(target, failure.code, failure.message)
                )
        touched = {*report.updated, *(failure.item_id for failure in report.failed)}
        try:
            self._pending_store.apply_metadata_result(touched, failures)
        except Exception:
            logger.exception("Could not persist pending metadata failures")
