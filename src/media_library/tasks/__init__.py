"""Background task execution and persisted pending-task records."""

from .boundary import (
    LONG_OPERATIONS,
    LongOperation,
    TaskScope,
    UiThreadExecutionError,
    is_ui_thread,
    long_operation,
    require_background_thread,
)
from .center import FingerprintWorker, TaskCenter
from .pending import PendingMetadataTask, PendingTaskStore
from .watcher import LibraryWatcher

__all__ = [
    "FingerprintWorker",
    "LONG_OPERATIONS",
    "LibraryWatcher",
    "LongOperation",
    "PendingMetadataTask",
    "PendingTaskStore",
    "TaskCenter",
    "TaskScope",
    "UiThreadExecutionError",
    "is_ui_thread",
    "long_operation",
    "require_background_thread",
]
