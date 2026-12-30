"""Unified background task runners for scanning, metadata sync, and fingerprints."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Sequence

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from ..fingerprint_index import FingerprintIndex
from ..library import FOLDER_CATEGORIES, LibraryService
from ..metadata import (
    DlsiteMetadataSync,
    DlsiteSyncReport,
    DlsiteSyncTarget,
)
from .jobs import JobContext, JobEvent, JobManager, JobSpec

logger = logging.getLogger(__name__)

SCAN_JOB_KEY = "scan:library"
METADATA_JOB_KEY = "metadata:sync"
FINGERPRINT_JOB_KEY = "fingerprints:refresh"
COMIC_PAGES_JOB_KEY = "duplicate_pages:scan"

__all__ = [
    "COMIC_PAGES_JOB_KEY",
    "FINGERPRINT_JOB_KEY",
    "METADATA_JOB_KEY",
    "FingerprintWorker",
    "JobEvent",
    "JobSpec",
    "SCAN_JOB_KEY",
    "TaskCenter",
]


class _TokenCancelEvent:
    """Adapt a JobContext cancellation token to the threading.Event API."""

    def __init__(self, token: object, also: threading.Event | None = None) -> None:
        self._token = token
        self._also = also

    def is_set(self) -> bool:
        if self._also is not None and self._also.is_set():
            return True
        return bool(self._token.is_cancelled())  # type: ignore[attr-defined]

    def wait(self, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        while not self.is_set():
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(0.02)
        return True


class _MetadataSignals(QObject):
    item_updated = Signal(int)
    item_started = Signal(str)
    progress = Signal(int, int)
    finished = Signal(object)


class _FingerprintSignals(QObject):
    """Signals emitted from the fingerprint worker thread."""

    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)


class FingerprintWorker(QRunnable):
    """Run ``FingerprintIndex.refresh_missing_fingerprints`` off the UI thread.

    Progress and the final report are emitted as Qt signals, so receivers'
    slots run on their own thread. Any exception is reported through ``failed``
    instead of escaping into the thread pool.
    """

    def __init__(
        self,
        index: FingerprintIndex,
        *,
        cancel_event: threading.Event | None = None,
    ) -> None:
        super().__init__()
        self.signals = _FingerprintSignals()
        self._index = index
        self._cancel_event = cancel_event if cancel_event is not None else threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @Slot()
    def run(self) -> None:
        try:
            report = self._index.refresh_missing_fingerprints(
                progress=self._emit_progress,
                cancel=self._cancel_event.is_set,
            )
        except Exception as exc:  # never let a worker exception escape the pool
            logger.exception("Fingerprint refresh worker failed")
            try:
                self.signals.failed.emit(str(exc) or type(exc).__name__)
            except RuntimeError:
                pass
        else:
            try:
                self.signals.finished.emit(report)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int) -> None:
        self.signals.progress.emit(int(done), int(total))


class TaskCenter(QObject):
    """Owns running workers and exposes one task lifecycle for scan / metadata / fingerprints."""

    scan_started = Signal()
    scan_finished = Signal(object)
    scan_failed = Signal(str)
    scan_cancelled = Signal()
    metadata_started = Signal(int)
    metadata_item_started = Signal(str)
    metadata_item_updated = Signal(int)
    metadata_progress = Signal(int, int)
    metadata_finished = Signal(object)
    fingerprints_started = Signal()
    fingerprints_progress = Signal(int, int)
    fingerprints_finished = Signal(object)
    fingerprints_failed = Signal(str)
    fingerprints_cancelled = Signal()
    busy_changed = Signal()
    job_event = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._scan_job_active = False
        self._metadata_active = False
        self._metadata_total = 0
        self._metadata_cancel: threading.Event | None = None
        self._metadata_signals: _MetadataSignals | None = None
        self._fingerprint_job_active = False
        self._shutting_down = False
        self._maintenance_active = False
        self.jobs = JobManager(self)
        self.jobs.event.connect(self._on_jobs_event)

    @property
    def scan_active(self) -> bool:
        return self._scan_job_active

    @property
    def metadata_active(self) -> bool:
        return self._metadata_active

    @property
    def metadata_worker(self) -> object | None:
        # Metadata now runs through the unified JobManager; kept for callers
        # that use this attribute only as an idle/busy hint.
        return None

    @property
    def fingerprint_active(self) -> bool:
        return self._fingerprint_job_active

    @property
    def maintenance_active(self) -> bool:
        return self._maintenance_active

    def _on_jobs_event(self, event: object) -> None:
        if isinstance(event, JobEvent):
            if event.key == SCAN_JOB_KEY:
                if event.event == "finished":
                    self._scan_job_active = False
                    self.scan_finished.emit(event.result)
                    self.busy_changed.emit()
                elif event.event == "failed":
                    self._scan_job_active = False
                    self.scan_failed.emit(event.error or "scan failed")
                    self.busy_changed.emit()
                elif event.event == "cancelled":
                    self._scan_job_active = False
                    self.scan_cancelled.emit()
                    self.busy_changed.emit()
            elif event.key == METADATA_JOB_KEY:
                if event.event == "finished":
                    self._finish_metadata(event.result)
                elif event.event == "failed":
                    self._finish_metadata(
                        DlsiteSyncReport(
                            total=self._metadata_total,
                            stop_reason=f"error: {event.error or 'metadata failed'}",
                        )
                    )
                elif event.event == "cancelled":
                    self._finish_metadata(
                        DlsiteSyncReport(
                            total=self._metadata_total,
                            stop_reason="cancelled",
                        )
                    )
            elif event.key == FINGERPRINT_JOB_KEY:
                if event.event == "progress":
                    self.fingerprints_progress.emit(int(event.done), int(event.total))
                elif event.event == "finished":
                    self._fingerprint_job_active = False
                    self.fingerprints_finished.emit(event.result)
                    self.busy_changed.emit()
                elif event.event == "failed":
                    self._fingerprint_job_active = False
                    self.fingerprints_failed.emit(event.error or "fingerprint failed")
                    self.busy_changed.emit()
                elif event.event == "cancelled":
                    self._fingerprint_job_active = False
                    self.fingerprints_cancelled.emit()
                    self.busy_changed.emit()
        self.job_event.emit(event)

    def start_scan(self, service: LibraryService) -> bool:
        if self._scan_job_active or self._shutting_down or self._maintenance_active:
            return False
        self._scan_job_active = True

        def runner(context: JobContext) -> object:
            return service.scan(FOLDER_CATEGORIES, is_cancelled=context.is_cancelled)

        started = self.jobs.start(
            JobSpec(
                SCAN_JOB_KEY,
                "scan",
                runner,
                group="heavy_disk",
                priority=20,
            )
        )
        if not started:
            self._scan_job_active = False
            return False
        self.scan_started.emit()
        self.busy_changed.emit()
        return True

    def start_metadata(
        self,
        sync: DlsiteMetadataSync,
        targets: Sequence[DlsiteSyncTarget],
        *,
        prefer_cache: bool = False,
    ) -> bool:
        items = list(targets)
        if self._metadata_active or not items or self._shutting_down or self._maintenance_active:
            return False
        signals = _MetadataSignals(self)
        cancel_event = threading.Event()
        signals.item_updated.connect(self.metadata_item_updated.emit)
        signals.item_started.connect(self.metadata_item_started.emit)
        signals.progress.connect(self.metadata_progress.emit)
        signals.progress.connect(self._emit_metadata_activity_progress)

        def runner(context: JobContext) -> object:
            cancel_adapter: object = _TokenCancelEvent(context.token, cancel_event)
            return sync.sync(
                items,
                force=True,
                prefer_cache=prefer_cache,
                cancel_event=cancel_adapter,  # type: ignore[arg-type]
                on_updated=signals.item_updated.emit,
                on_progress=signals.progress.emit,
                on_started=lambda target: signals.item_started.emit(target.rj_code),
            )

        started = self.jobs.start(
            JobSpec(
                METADATA_JOB_KEY,
                "metadata",
                runner,
                group="metadata",
                priority=40,
                preserve_result_on_cancel=True,
            )
        )
        if not started:
            signals.deleteLater()
            return False
        self._metadata_signals = signals
        self._metadata_active = True
        self._metadata_total = len(items)
        self._metadata_cancel = cancel_event
        self.metadata_started.emit(len(items))
        self.busy_changed.emit()
        return True

    def _emit_metadata_activity_progress(self, done: int, total: int) -> None:
        """Mirror metadata progress into the unified job event stream."""
        self.job_event.emit(
            JobEvent(
                key=METADATA_JOB_KEY,
                kind="metadata",
                event="progress",
                group="metadata",
                done=int(done),
                total=int(total),
            )
        )

    def _finish_metadata(self, report: object) -> None:
        signals = self._metadata_signals
        self._metadata_signals = None
        self._metadata_active = False
        self._metadata_total = 0
        self._metadata_cancel = None
        if signals is not None:
            signals.deleteLater()
        self.metadata_finished.emit(report)
        self.busy_changed.emit()

    def cancel_metadata(self) -> None:
        if self._metadata_cancel is not None:
            self._metadata_cancel.set()
        if self._metadata_active:
            self.jobs.cancel(METADATA_JOB_KEY)

    def start_fingerprints(self, index: FingerprintIndex) -> bool:
        """Start one fingerprint refresh through the shared heavy-disk scheduler."""
        if self._fingerprint_job_active or self._shutting_down or self._maintenance_active:
            return False
        self._fingerprint_job_active = True

        def runner(context: JobContext) -> object:
            def on_progress(done: int, total: int) -> None:
                context.report_progress(done, total)

            return index.refresh_missing_fingerprints(
                progress=on_progress,
                cancel=context.is_cancelled,
            )

        started = self.jobs.start(
            JobSpec(
                FINGERPRINT_JOB_KEY,
                "fingerprints",
                runner,
                group="heavy_disk",
                priority=30,
                preserve_result_on_cancel=True,
            )
        )
        if not started:
            self._fingerprint_job_active = False
            return False
        self.fingerprints_started.emit()
        self.busy_changed.emit()
        return True

    def _on_fingerprints_finished(self, report: object) -> None:
        self._fingerprint_job_active = False
        self.fingerprints_finished.emit(report)
        self.busy_changed.emit()

    def _on_fingerprints_failed(self, message: str) -> None:
        self._fingerprint_job_active = False
        self.fingerprints_failed.emit(message)
        self.busy_changed.emit()

    def cancel_fingerprints(self) -> None:
        if self._fingerprint_job_active:
            self.jobs.cancel(FINGERPRINT_JOB_KEY)

    def begin_maintenance(self, timeout_ms: int = 10000) -> bool:
        """Stop background writers and block new jobs until maintenance ends."""
        if self._maintenance_active:
            return False
        self._maintenance_active = True
        self.cancel_metadata()
        self.jobs.cancel_all()
        if not self.jobs.wait_for_done(timeout_ms):
            self._maintenance_active = False
            return False
        return True

    def end_maintenance(self) -> None:
        self._maintenance_active = False

    def shutdown(self, timeout_ms: int = 1500) -> bool:
        """Cancel metadata/fingerprint work and wait briefly for running jobs."""
        self._shutting_down = True
        self.cancel_metadata()
        self.cancel_fingerprints()
        return self.jobs.shutdown(timeout_ms)

    def start_job(self, spec: JobSpec) -> bool:
        """Start one new-style job through the unified runtime."""
        if self._shutting_down or self._maintenance_active:
            return False
        return self.jobs.start(spec)

    def cancel_job(self, key: str) -> bool:
        return self.jobs.cancel(key)
