"""Unified background task runners for scanning, metadata sync, and fingerprints."""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from ..fingerprint_index import FingerprintIndex
from ..library import FOLDER_CATEGORIES, LibraryService
from ..metadata import DlsiteMetadataSync, DlsiteSyncReport, DlsiteSyncTarget
from ..thumbnails import ThumbnailCache
from .jobs import JobEvent, JobManager, JobSpec

logger = logging.getLogger(__name__)

__all__ = ["FingerprintWorker", "JobEvent", "JobSpec", "TaskCenter"]


class _ScanSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _ScanWorker(QRunnable):
    """Run a top-level scan off the UI thread using short-lived SQLite connections."""

    def __init__(self, service: LibraryService, signals: _ScanSignals) -> None:
        super().__init__()
        self._service = service
        self._signals = signals
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            report = self._service.scan(FOLDER_CATEGORIES)
        except Exception as exc:  # pragma: no cover - defensive UI guard
            logger.exception("Unexpected library scan failure")
            try:
                self._signals.failed.emit(str(exc))
            except RuntimeError:
                pass
            return
        try:
            self._signals.finished.emit(report)
        except RuntimeError:
            pass


class _MetadataSignals(QObject):
    item_updated = Signal(int)
    item_started = Signal(str)
    progress = Signal(int, int)
    finished = Signal(object)


class _MetadataWorker(QRunnable):
    """Run one user-requested DLsite metadata fetch off the UI thread."""

    def __init__(
        self,
        sync: DlsiteMetadataSync,
        targets: list[DlsiteSyncTarget],
        cancel_event: threading.Event,
        signals: _MetadataSignals,
        *,
        prefer_cache: bool = False,
    ) -> None:
        super().__init__()
        self._sync = sync
        self._targets = targets
        self._cancel_event = cancel_event
        self._signals = signals
        self._prefer_cache = prefer_cache
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            report = self._sync.sync(
                self._targets,
                force=True,
                prefer_cache=self._prefer_cache,
                cancel_event=self._cancel_event,
                on_updated=self._signals.item_updated.emit,
                on_progress=self._signals.progress.emit,
                on_started=lambda target: self._signals.item_started.emit(target.rj_code),
            )
        except Exception as exc:  # pragma: no cover - defensive UI guard
            logger.exception("Unexpected DLsite metadata sync failure")
            report = DlsiteSyncReport(
                total=len(self._targets),
                stop_reason=f"error: {type(exc).__name__}: {exc}",
            )
        try:
            self._signals.finished.emit(report)
        except RuntimeError:
            pass


class _ThumbnailPrefetchWorker(QRunnable):
    """Generate thumbnails for a bounded batch away from the UI thread."""

    def __init__(self, cache: ThumbnailCache, paths: Sequence[str]) -> None:
        super().__init__()
        self._cache = cache
        self._paths = list(paths)
        self.setAutoDelete(True)

    def run(self) -> None:
        for path in self._paths:
            try:
                self._cache.get_or_create(path)
            except Exception:
                logger.exception("Unexpected thumbnail prefetch error for %s", path)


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
    metadata_started = Signal(int)
    metadata_item_started = Signal(str)
    metadata_item_updated = Signal(int)
    metadata_progress = Signal(int, int)
    metadata_finished = Signal(object)
    fingerprints_started = Signal()
    fingerprints_progress = Signal(int, int)
    fingerprints_finished = Signal(object)
    fingerprints_failed = Signal(str)
    busy_changed = Signal()
    job_event = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._scan_worker: _ScanWorker | None = None
        self._scan_signals: _ScanSignals | None = None
        self._metadata_worker: _MetadataWorker | None = None
        self._metadata_signals: _MetadataSignals | None = None
        self._metadata_cancel: threading.Event | None = None
        self._fingerprint_worker: FingerprintWorker | None = None
        self._fingerprint_signals: _FingerprintSignals | None = None
        self._fingerprint_cancel: threading.Event | None = None
        self._prefetch_pool = QThreadPool(self)
        self._prefetch_pool.setMaxThreadCount(2)
        self._shutting_down = False
        self.jobs = JobManager(self)
        self.jobs.event.connect(self.job_event.emit)

    @property
    def scan_active(self) -> bool:
        return self._scan_worker is not None

    @property
    def metadata_active(self) -> bool:
        return self._metadata_worker is not None

    @property
    def metadata_worker(self) -> _MetadataWorker | None:
        return self._metadata_worker

    @property
    def fingerprint_active(self) -> bool:
        return self._fingerprint_worker is not None

    def start_scan(self, service: LibraryService) -> bool:
        if self._scan_worker is not None or self._shutting_down:
            return False
        signals = _ScanSignals(self)
        worker = _ScanWorker(service, signals)
        signals.finished.connect(self._on_scan_finished)
        signals.failed.connect(self._on_scan_failed)
        self._scan_signals = signals
        self._scan_worker = worker
        self.scan_started.emit()
        self.busy_changed.emit()
        QThreadPool.globalInstance().start(worker)
        return True

    def _on_scan_finished(self, report: object) -> None:
        self._release_scan_signals()
        self._scan_worker = None
        self.scan_finished.emit(report)
        self.busy_changed.emit()

    def _on_scan_failed(self, message: str) -> None:
        self._release_scan_signals()
        self._scan_worker = None
        self.scan_failed.emit(message)
        self.busy_changed.emit()

    def _release_scan_signals(self) -> None:
        signals = self._scan_signals
        self._scan_signals = None
        if signals is not None:
            # Parented QObjects would otherwise stay alive until TaskCenter
            # dies, accumulating one per scan. deleteLater keeps the emitting
            # signal alive until the current slot returns.
            signals.deleteLater()

    def start_metadata(
        self,
        sync: DlsiteMetadataSync,
        targets: Sequence[DlsiteSyncTarget],
        *,
        prefer_cache: bool = False,
    ) -> bool:
        items = list(targets)
        if self._metadata_worker is not None or not items or self._shutting_down:
            return False
        signals = _MetadataSignals(self)
        cancel_event = threading.Event()
        worker = _MetadataWorker(
            sync,
            items,
            cancel_event,
            signals,
            prefer_cache=prefer_cache,
        )
        signals.item_updated.connect(self.metadata_item_updated.emit)
        signals.item_started.connect(self.metadata_item_started.emit)
        signals.progress.connect(self.metadata_progress.emit)
        signals.finished.connect(self._on_metadata_finished)
        self._metadata_signals = signals
        self._metadata_worker = worker
        self._metadata_cancel = cancel_event
        self.metadata_started.emit(len(items))
        self.busy_changed.emit()
        QThreadPool.globalInstance().start(worker)
        return True

    def _on_metadata_finished(self, report: object) -> None:
        signals = self._metadata_signals
        self._metadata_signals = None
        self._metadata_worker = None
        self._metadata_cancel = None
        if signals is not None:
            signals.deleteLater()
        self.metadata_finished.emit(report)
        self.busy_changed.emit()

    def cancel_metadata(self) -> None:
        if self._metadata_cancel is not None:
            self._metadata_cancel.set()

    def start_fingerprints(self, index: FingerprintIndex) -> bool:
        """Start one fingerprint refresh on the global pool; refuse while one runs."""
        if self._fingerprint_worker is not None or self._shutting_down:
            return False
        cancel_event = threading.Event()
        worker = FingerprintWorker(index, cancel_event=cancel_event)
        signals = worker.signals
        signals.setParent(self)
        signals.progress.connect(self.fingerprints_progress.emit)
        signals.finished.connect(self._on_fingerprints_finished)
        signals.failed.connect(self._on_fingerprints_failed)
        self._fingerprint_signals = signals
        self._fingerprint_worker = worker
        self._fingerprint_cancel = cancel_event
        self.fingerprints_started.emit()
        self.busy_changed.emit()
        QThreadPool.globalInstance().start(worker)
        return True

    def _on_fingerprints_finished(self, report: object) -> None:
        signals = self._fingerprint_signals
        self._fingerprint_signals = None
        self._fingerprint_worker = None
        self._fingerprint_cancel = None
        if signals is not None:
            signals.deleteLater()
        self.fingerprints_finished.emit(report)
        self.busy_changed.emit()

    def _on_fingerprints_failed(self, message: str) -> None:
        signals = self._fingerprint_signals
        self._fingerprint_signals = None
        self._fingerprint_worker = None
        self._fingerprint_cancel = None
        if signals is not None:
            signals.deleteLater()
        self.fingerprints_failed.emit(message)
        self.busy_changed.emit()

    def cancel_fingerprints(self) -> None:
        if self._fingerprint_cancel is not None:
            self._fingerprint_cancel.set()

    def shutdown(self, timeout_ms: int = 1500) -> None:
        """Cancel metadata/fingerprint work, drop queued thumbnails and wait briefly.

        Running SQLite work is allowed a bounded amount of time to finish so
        window teardown does not cut a transaction short. Queued thumbnail
        jobs are discarded; currently running ones are awaited.
        """
        self._shutting_down = True
        self.cancel_metadata()
        self.cancel_fingerprints()
        self.jobs.shutdown(timeout_ms)
        self._prefetch_pool.clear()
        if (
            self._scan_worker is not None
            or self._metadata_worker is not None
            or self._fingerprint_worker is not None
        ):
            QThreadPool.globalInstance().waitForDone(timeout_ms)
        self._prefetch_pool.waitForDone(timeout_ms)

    def prefetch_thumbnails(self, cache: ThumbnailCache, paths: Sequence[str]) -> bool:
        """Queue a bounded best-effort thumbnail batch; failures are non-fatal."""
        unique = list(dict.fromkeys(str(path) for path in paths if path))[:200]
        if not unique or self._shutting_down:
            return False
        self._prefetch_pool.start(_ThumbnailPrefetchWorker(cache, unique))
        return True

    def start_job(self, spec: JobSpec) -> bool:
        """Start one new-style job through the unified runtime."""
        if self._shutting_down:
            return False
        return self.jobs.start(spec)

    def cancel_job(self, key: str) -> bool:
        return self.jobs.cancel(key)
