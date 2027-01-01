"""Task-boundary contract between UI objects and background job runners.

UI widgets own a :class:`TaskScope`.  A scope submits jobs to the shared
:class:`~media_library.tasks.jobs.JobManager`, receives results on the UI
thread, and gives dialogs an explicit ownership policy when closed:

* ``close(cancel=True)`` (default) cancels tracked work and disconnects all
  callbacks before returning, so late worker events never touch a closed or
  destroyed widget.
* ``release()`` hands a long-running job to the long-lived manager without
  cancelling it or sending results back to the releasing widget.

Long-running UI operations must run through a job runner, never on the GUI
thread.  :func:`require_background_thread` enforces that convention inside
runners; the inventory below records migrated and deliberately deferred slots.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal

from ..errors import ErrorInfo, sanitize_error_detail
from .jobs import JobEvent, JobManager, JobSpec


class UiThreadExecutionError(RuntimeError):
    """Raised when a contractually background-only operation runs on the UI thread."""


@dataclass(frozen=True, slots=True)
class LongOperation:
    """Inventory entry for a long-running UI-triggered operation."""

    key: str
    label: str
    owner: str
    status: str
    runner: str
    notes: str = ""


LONG_OPERATIONS: tuple[LongOperation, ...] = (
    LongOperation(
        "backup_database",
        "Database backup",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.backup_database",
    ),
    LongOperation(
        "backup_full",
        "Full backup package",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.backup_full",
    ),
    LongOperation(
        "restore_database",
        "Restore database backup",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.restore_database",
    ),
    LongOperation(
        "restore_full_backup",
        "Restore full backup package",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.restore_full_backup",
    ),
    LongOperation(
        "export_metadata",
        "Export metadata JSON",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.export_metadata",
    ),
    LongOperation(
        "export_portable_metadata",
        "Export portable metadata package",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.export_portable_metadata",
    ),
    LongOperation(
        "import_metadata_preview",
        "Preview metadata JSON import",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.preview_metadata_import",
    ),
    LongOperation(
        "import_metadata",
        "Apply metadata JSON import",
        "ui/settings_dialog_storage.py",
        "migrated",
        "BackupService.import_metadata",
    ),
    LongOperation(
        "export_diagnostics",
        "Build and write diagnostic bundle",
        "ui/settings_dialog_storage.py",
        "migrated",
        "diagnostics.build_diagnostic_bundle",
    ),
    LongOperation(
        "local_metadata_probe",
        "Local metadata probe",
        "ui/local_metadata_dialog.py, ui/metadata_dialog.py",
        "migrated",
        "LocalMetadataService.probe",
    ),
    LongOperation(
        "metadata_search_remote",
        "Online metadata search",
        "ui/metadata_dialog.py",
        "migrated",
        "MetadataMatcher.search",
        "Dialog TaskScope + JobSpec; close cancels token and disconnects callbacks.",
    ),
    LongOperation(
        "metadata_batch",
        "Batch metadata sync",
        "ui/metadata_batch_dialog.py",
        "migrated",
        "MetadataSyncService",
        "Dialog TaskScope + JobSpec; stop/close cancel cooperatively.",
    ),
    LongOperation(
        "update_check",
        "Manual update check",
        "ui/update_check_dialog.py",
        "migrated",
        "UpdateChecker.check",
        "Dialog TaskScope + JobSpec; close disconnects scope callbacks.",
    ),
    LongOperation(
        "fulltext_body_search",
        "Threaded body search",
        "ui/fulltext_search_dialog.py",
        "migrated",
        "FullTextIndex.body_matches",
        "Application-level _BodySearchRuntime with cancel token (F-02).",
    ),
    LongOperation(
        "image_viewer_decode",
        "Image viewer full decode",
        "ui/image_viewer.py",
        "migrated",
        "QImageReader/QThreadPool",
        "Application-level named decode pool with cancel/drop (F-08).",
    ),
    LongOperation(
        "image_compare_decode",
        "Image comparison decode",
        "ui/image_compare.py, ui/image_compare_state.py",
        "migrated",
        "QThreadPool",
        "Application-level named decode pool with cancel/drop (F-08).",
    ),
    LongOperation(
        "reader_comic_decode",
        "Comic reader page decode",
        "ui/reader_dialog.py, reader_comic.py",
        "migrated",
        "QThreadPool",
        "Application-level named decode pool with cancel/drop (F-08).",
    ),
    LongOperation(
        "import_preview_commit",
        "Import preview scan and commit",
        "ui/import_preview_dialog.py",
        "migrated",
        "ImportPreviewWorker/ImportCommitWorker",
        "Dialog TaskScope + JobSpec; commit uses preserve_result_on_cancel.",
    ),
)

_LONG_OPERATIONS_BY_KEY = {spec.key: spec for spec in LONG_OPERATIONS}


def long_operation(key: str) -> LongOperation:
    """Return the inventory entry for ``key`` or fail loudly for typos."""
    try:
        return _LONG_OPERATIONS_BY_KEY[key]
    except KeyError as exc:
        raise ValueError(f"Unknown long-running operation: {key}") from exc


def is_ui_thread() -> bool:
    """Return True when called from the Qt application/UI thread."""
    app = QCoreApplication.instance()
    if app is None:
        return True
    return QThread.currentThread() is app.thread()


def require_background_thread(operation: str) -> None:
    """Reject accidental execution of long I/O on the Qt GUI thread."""
    if is_ui_thread():
        spec = _LONG_OPERATIONS_BY_KEY.get(operation)
        label = spec.label if spec is not None else operation
        raise UiThreadExecutionError(
            f"{label} ({operation}) must run on a background task, not the UI thread."
        )


class TaskScope(QObject):
    """Per-widget subscription to a shared :class:`JobManager`.

    Results, failures, cancellations, and progress are emitted on the scope's
    thread (the UI thread).  Keys are tracked from submit until a terminal
    event, so duplicate submissions are rejected and closing the scope can
    cancel exactly the work it owns.
    """

    succeeded = Signal(str, object)
    failed = Signal(str, str)
    failed_info = Signal(str, object)
    cancelled = Signal(str, str)
    progress = Signal(str, int, int, str)

    def __init__(self, manager: JobManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._keys: set[str] = set()
        self._closed = False
        manager.event.connect(self._on_event)

    @property
    def manager(self) -> JobManager:
        return self._manager

    @property
    def closed(self) -> bool:
        return self._closed

    def active_keys(self) -> tuple[str, ...]:
        if self._closed:
            return ()
        return tuple(sorted(self._keys))

    def is_active(self, key: str) -> bool:
        return not self._closed and key in self._keys

    def submit(self, spec: JobSpec) -> bool:
        """Submit ``spec`` once; returns False for closed scopes or duplicate keys."""
        if self._closed:
            return False
        if spec.key in self._keys or self._manager.is_active(spec.key):
            return False
        self._keys.add(spec.key)
        try:
            started = self._manager.start(spec)
        except Exception:
            self._keys.discard(spec.key)
            raise
        if not started:
            self._keys.discard(spec.key)
        return started

    def cancel(self, key: str | None = None) -> bool:
        """Cancel one tracked key (or every tracked key when ``key`` is None)."""
        if self._closed:
            return False
        keys = sorted(self._keys) if key is None else [key]
        cancelled_any = False
        for item in keys:
            if item not in self._keys:
                continue
            if self._manager.cancel(item):
                cancelled_any = True
        return cancelled_any

    def close(self, *, cancel: bool = True) -> None:
        """Detach from the manager; by default cancel all tracked work first."""
        if self._closed:
            return
        self._closed = True
        try:
            self._manager.event.disconnect(self._on_event)
        except RuntimeError, TypeError:
            pass
        keys = tuple(self._keys)
        self._keys.clear()
        if cancel:
            for key in keys:
                self._manager.cancel(key)

    def release(self) -> None:
        """Hand work off to the long-lived manager without cancelling it."""
        self.close(cancel=False)

    def _on_event(self, event: JobEvent) -> None:
        if self._closed or event.key not in self._keys:
            return
        if event.event == "progress":
            self.progress.emit(event.key, event.done, event.total, event.message)
            return
        if event.event == "finished":
            self._keys.discard(event.key)
            self.succeeded.emit(event.key, event.result)
            return
        if event.event == "failed":
            self._keys.discard(event.key)
            error_text = event.error or ""
            self.failed.emit(event.key, error_text)
            info = event.error_info
            if info is None:
                info = ErrorInfo(
                    code="unexpected",
                    message_key="error.app.unexpected",
                    detail=sanitize_error_detail(error_text),
                )
            self.failed_info.emit(event.key, info)
            return
        if event.event == "cancelled":
            self._keys.discard(event.key)
            self.cancelled.emit(event.key, event.message or "cancelled")


__all__ = [
    "LONG_OPERATIONS",
    "LongOperation",
    "TaskScope",
    "UiThreadExecutionError",
    "is_ui_thread",
    "long_operation",
    "require_background_thread",
]
