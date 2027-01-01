"""Observed background-activity records and their small ``activity.json`` store.

Stage 3 only observes the existing ``TaskCenter.job_event`` stream.  It never
schedules, retries or cancels work by itself: cancellation and retry are
delegated to the owning entry point, and the record is updated when the real
lifecycle event arrives.
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from .errors import sanitize_error_detail
from .json_store import preserve_unreadable_json, write_json_atomic
from .tasks.jobs import JobEvent

logger = logging.getLogger(__name__)

ACTIVITY_SCHEMA_VERSION = 1
ACTIVITY_HISTORY_LIMIT = 50

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
STATUS_INTERRUPTED = "interrupted"

ACTIVE_STATUSES = frozenset({STATUS_QUEUED, STATUS_RUNNING})
TERMINAL_STATUSES = frozenset(
    {STATUS_SUCCEEDED, STATUS_FAILED, STATUS_CANCELLED, STATUS_INTERRUPTED}
)
VALID_STATUSES = ACTIVE_STATUSES | TERMINAL_STATUSES

KIND_TITLE_KEYS: dict[str, str] = {
    "scan": "activity.task.scan",
    "mixed_scan": "activity.task.mixed_scan",
    "text_index": "activity.task.text_index",
    "fingerprints": "activity.task.fingerprints",
    "metadata": "activity.task.metadata",
    "comic_pages": "activity.task.comic_pages",
}
DEFAULT_TITLE_KEY = "activity.task.generic"
RETRYABLE_KINDS = frozenset({"scan", "mixed_scan", "text_index", "fingerprints"})


def classify_activity_error(error: object | None) -> str:
    """Return a translation key for a failure summary that is safe to persist."""
    text = (str(error or "")).lower()
    if any(
        marker in text
        for marker in (
            "permissionerror",
            "permission denied",
            "access is denied",
            "winerror 5",
            "eacces",
        )
    ):
        return "activity.error.permission"
    if any(
        marker in text
        for marker in (
            "filenotfounderror",
            "no such file",
            "winerror 2",
            "winerror 3",
            "not found",
        )
    ):
        return "activity.error.not_found"
    if any(marker in text for marker in ("timeout", "timed out", "time out")):
        return "activity.error.timeout"
    if any(
        marker in text
        for marker in (
            "connection",
            "network",
            "ssl",
            "dns",
            "name or service",
            "refused",
            "urlerror",
            "http",
        )
    ):
        return "activity.error.network"
    if any(marker in text for marker in ("sqlite", "database is locked", "database disk image")):
        return "activity.error.database"
    return "activity.error.failed"


def _result_was_cancelled(result: object) -> bool:
    if getattr(result, "cancelled", False) is True:
        return True
    return str(getattr(result, "stop_reason", "")).strip().lower() == "cancelled"


def _coerce_number(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            if not math.isfinite(value):
                return default
        return max(0, int(value))
    if isinstance(value, str):
        try:
            return max(0, int(value))
        except ValueError:
            return default
    return default


def _finite_timestamp(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        timestamp = float(value)
    except OverflowError:
        return None
    return timestamp if math.isfinite(timestamp) else None


def _safe_title_args(value: object) -> dict[str, str | int | float | bool]:
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, str | int | float | bool] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            return {}
        if isinstance(item, (int, float, bool)):
            if isinstance(item, float) and not math.isfinite(item):
                return {}
            result[key] = item
        elif isinstance(item, str) and len(item) <= 64 and "/" not in item and "\\" not in item:
            result[key] = item
        else:
            return {}
    return result


@dataclass(slots=True)
class ActivityRecord:
    id: str
    kind: str
    title_key: str
    title_args: dict[str, str | int | float | bool] = field(default_factory=dict)
    status: str = STATUS_QUEUED
    done: int = 0
    total: int = 0
    message: str = ""
    started_at: float = 0.0
    finished_at: float | None = None
    error: str = ""
    can_cancel: bool = False
    can_retry: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, str) or self.status not in VALID_STATUSES:
            self.status = STATUS_FAILED
        self.title_args = _safe_title_args(self.title_args)
        self.done = _coerce_number(self.done)
        self.total = _coerce_number(self.total)
        started_at = _finite_timestamp(self.started_at)
        self.started_at = 0.0 if started_at is None else started_at
        if self.finished_at is not None:
            self.finished_at = _finite_timestamp(self.finished_at)
        # Progress messages can contain media titles or relative paths; they
        # are deliberately never kept on a record or written to activity.json.
        self.message = ""
        if not isinstance(self.error, str) or not self.error:
            self.error = ""
        elif self.error.startswith("activity.error."):
            pass
        else:
            self.error = classify_activity_error(self.error)

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title_key": self.title_key,
            "title_args": dict(self.title_args),
            "status": self.status,
            "done": int(self.done),
            "total": int(self.total),
            "message": "",
            "started_at": float(self.started_at),
            "finished_at": (None if self.finished_at is None else float(self.finished_at)),
            "error": self.error,
            "can_cancel": bool(self.can_cancel),
            "can_retry": bool(self.can_retry),
        }

    @classmethod
    def from_dict(cls, payload: object) -> ActivityRecord | None:
        if not isinstance(payload, Mapping):
            return None
        record_id = payload.get("id")
        kind = payload.get("kind")
        title_key = payload.get("title_key")
        status = payload.get("status")
        if not isinstance(record_id, str) or not record_id:
            return None
        if not isinstance(kind, str) or not kind:
            return None
        if not isinstance(title_key, str) or not title_key:
            return None
        if not isinstance(status, str) or status not in VALID_STATUSES:
            return None
        started_at = _finite_timestamp(payload.get("started_at"))
        if started_at is None:
            return None
        raw_finished_at = payload.get("finished_at")
        finished_at: float | None = None
        if raw_finished_at is not None:
            finished_at = _finite_timestamp(raw_finished_at)
            if finished_at is None:
                return None
        title_args = _safe_title_args(payload.get("title_args", {}))
        error = payload.get("error", "")
        if not isinstance(error, str):
            error = ""
        if error and not error.startswith("activity.error."):
            error = classify_activity_error(error)
        return cls(
            id=record_id,
            kind=kind,
            title_key=title_key,
            title_args=title_args,
            status=status,
            done=_coerce_number(payload.get("done", 0)),
            total=_coerce_number(payload.get("total", 0)),
            message="",
            started_at=started_at,
            finished_at=finished_at,
            error=error,
            can_cancel=bool(payload.get("can_cancel", False)),
            can_retry=bool(payload.get("can_retry", False)),
        )


class ActivityStore:
    """Atomic JSON persistence for active records and up to 50 finished ones."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self.last_error: str | None = None
        self._unreadable = False
        self._unreadable_error = "invalid"

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> list[ActivityRecord]:
        self.last_error = None
        self._unreadable = False
        self._unreadable_error = "invalid"
        try:
            raw = self._path.read_text(encoding="utf-8")
            payload = json.loads(raw)
        except FileNotFoundError:
            return []
        except OSError, UnicodeDecodeError:
            self.last_error = "read"
            self._unreadable = True
            self._unreadable_error = "read"
            logger.warning("Could not read activity store; starting with no activity history")
            return []
        except json.JSONDecodeError:
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Ignoring corrupt activity store; starting with no activity history")
            return []
        if not isinstance(payload, Mapping):
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Ignoring invalid activity store root")
            return []
        schema = payload.get("schema")
        if (
            isinstance(schema, bool)
            or not isinstance(schema, int)
            or schema != ACTIVITY_SCHEMA_VERSION
        ):
            self.last_error = "version"
            self._unreadable = True
            self._unreadable_error = "version"
            logger.warning("Ignoring activity store with unsupported schema version")
            return []
        raw_records = payload.get("records")
        if not isinstance(raw_records, list):
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Ignoring activity store without a records list")
            return []
        records: list[ActivityRecord] = []
        dropped = 0
        for item in raw_records:
            record = ActivityRecord.from_dict(item)
            if record is None:
                dropped += 1
                continue
            records.append(record)
        if dropped:
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Dropped %d invalid activity record(s)", dropped)
        return records

    def save(self, records: Iterable[ActivityRecord]) -> bool:
        if self._unreadable:
            try:
                preserve_unreadable_json(self._path)
            except OSError as exc:
                self.last_error = self._unreadable_error
                logger.warning(
                    "Could not preserve unreadable activity store; refusing to overwrite: %s", exc
                )
                return False
            self._unreadable = False
            self._unreadable_error = "invalid"
        self.last_error = None
        items = list(records)
        active = [record for record in items if record.is_active]
        ended = [record for record in items if not record.is_active]
        ended.sort(
            key=lambda record: record.finished_at or record.started_at or 0.0,
            reverse=True,
        )
        limited = active + ended[:ACTIVITY_HISTORY_LIMIT]
        payload = {
            "schema": ACTIVITY_SCHEMA_VERSION,
            "records": [record.to_dict() for record in limited],
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self._path, payload)
        except OSError as exc:
            self.last_error = "write"
            logger.warning("Could not write activity store %s: %s", self._path, exc)
            return False
        return True


class ActivityService(QObject):
    """Observes ``TaskCenter.job_event`` and exposes records to the UI."""

    changed = Signal()
    record_finished = Signal(object)

    def __init__(self, path: Path | str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = ActivityStore(path)
        self._records: list[ActivityRecord] = []
        self._active_by_key: dict[tuple[str, str], str] = {}
        self._finished_by_key: dict[tuple[str, str], str] = {}
        self._cancel_handler: Callable[[ActivityRecord], bool] | None = None
        self._retry_handler: Callable[[ActivityRecord], bool] | None = None
        self._counter = 0
        self._load()

    @property
    def store(self) -> ActivityStore:
        return self._store

    @property
    def active_count(self) -> int:
        return sum(1 for record in self._records if record.is_active)

    def records(self) -> tuple[ActivityRecord, ...]:
        return tuple(self._records)

    def active_records(self) -> list[ActivityRecord]:
        active = [record for record in self._records if record.is_active]
        active.sort(key=lambda record: record.started_at)
        return active

    def recent_records(self) -> list[ActivityRecord]:
        ended = [record for record in self._records if not record.is_active]
        ended.sort(
            key=lambda record: record.finished_at or record.started_at or 0.0,
            reverse=True,
        )
        return ended[:ACTIVITY_HISTORY_LIMIT]

    def record_for(self, record_id: str) -> ActivityRecord | None:
        for record in self._records:
            if record.id == record_id:
                return record
        return None

    def set_cancel_handler(self, handler: Callable[[ActivityRecord], bool] | None) -> None:
        self._cancel_handler = handler

    def set_retry_handler(self, handler: Callable[[ActivityRecord], bool] | None) -> None:
        self._retry_handler = handler

    def _load(self) -> None:
        loaded = self._store.load()
        now = time.time()
        changed = False
        for record in loaded:
            if record.is_active:
                record.status = STATUS_INTERRUPTED
                record.finished_at = now
                record.can_cancel = False
                record.can_retry = record.kind in RETRYABLE_KINDS
                changed = True
            elif record.kind in RETRYABLE_KINDS:
                record.can_cancel = False
                record.can_retry = True
            self._records.append(record)
        # Keep only the newest finished summaries, preserving active entries.
        ended = [record for record in self._records if not record.is_active]
        if len(ended) > ACTIVITY_HISTORY_LIMIT:
            ended.sort(
                key=lambda record: record.finished_at or record.started_at or 0.0,
                reverse=True,
            )
            keep = {id(record) for record in ended[:ACTIVITY_HISTORY_LIMIT]}
            self._records = [
                record for record in self._records if record.is_active or id(record) in keep
            ]
            changed = True
        if changed and (self._records or self._store.path.exists()):
            self._save()

    def _save(self) -> bool:
        # Persist active + newest finished summaries; the store applies the 50
        # item cap to finished records.
        active = [record for record in self._records if record.is_active]
        ended = [record for record in self._records if not record.is_active]
        ended.sort(key=lambda record: record.finished_at or record.started_at or 0.0, reverse=True)
        self._records = active + ended[:ACTIVITY_HISTORY_LIMIT]
        return self._store.save(self._records)

    def _new_record(self, event: JobEvent) -> ActivityRecord:
        self._counter += 1
        title_key = KIND_TITLE_KEYS.get(event.kind, DEFAULT_TITLE_KEY)
        title_args: dict[str, str | int | float | bool] = {}
        if title_key == DEFAULT_TITLE_KEY and event.kind:
            title_args = {"kind": event.kind[:64]}
        return ActivityRecord(
            id=f"activity-{time.time_ns()}-{self._counter}",
            kind=event.kind or "generic",
            title_key=title_key,
            title_args=title_args,
            status=STATUS_QUEUED,
            started_at=time.time(),
        )

    def observe(self, event: object) -> None:
        """Apply one real job lifecycle event (must run on the UI thread)."""
        if not isinstance(event, JobEvent):
            return
        key = (event.kind, event.key)
        name = event.event
        record: ActivityRecord | None = None
        if name in ("queued", "started"):
            active_id = self._active_by_key.get(key)
            if active_id is not None:
                record = self.record_for(active_id)
            if record is None:
                record = self._new_record(event)
                self._records.append(record)
                self._active_by_key[key] = record.id
            record.status = STATUS_QUEUED if name == "queued" else STATUS_RUNNING
            record.can_cancel = True
            record.can_retry = False
            record.error = ""
            record.finished_at = None
            if event.total:
                record.total = _coerce_number(event.total)
                record.done = min(_coerce_number(event.done), record.total)
            self._save()
            self.changed.emit()
            return
        if name == "progress":
            active_id = self._active_by_key.get(key)
            if active_id is None:
                return
            record = self.record_for(active_id)
            if record is None or not record.is_active:
                return
            record.status = STATUS_RUNNING
            record.total = _coerce_number(event.total)
            record.done = min(_coerce_number(event.done), record.total)
            self.changed.emit()
            return
        if name not in ("finished", "failed", "cancelled"):
            return
        active_id = self._active_by_key.pop(key, None)
        if active_id is None:
            return
        self._finished_by_key[key] = active_id
        record = self.record_for(active_id)
        if record is None:
            return
        record.finished_at = time.time()
        record.can_cancel = False
        record.can_retry = record.kind in RETRYABLE_KINDS
        if name == "finished":
            if _result_was_cancelled(event.result):
                record.status = STATUS_CANCELLED
            else:
                record.status = STATUS_SUCCEEDED
                if record.total > 0:
                    record.done = record.total
            record.error = ""
            if record.total > 0:
                record.done = min(record.done, record.total)
        elif name == "failed":
            record.status = STATUS_FAILED
            record.error = classify_activity_error(event.error)
            logger.warning(
                "Activity %s (%s) failed: %s",
                record.kind,
                record.id,
                sanitize_error_detail(event.error),
            )
        else:
            record.status = STATUS_CANCELLED
            record.error = ""
        self._save()
        self.changed.emit()
        self.record_finished.emit(record)

    def cancel(self, record_id: str) -> bool:
        record = self.record_for(record_id)
        if record is None or not record.is_active or not record.can_cancel:
            return False
        if self._cancel_handler is None:
            return False
        return bool(self._cancel_handler(record))

    def retry(self, record_id: str) -> bool:
        record = self.record_for(record_id)
        if record is None or record.is_active or not record.can_retry:
            return False
        if self._retry_handler is None:
            return False
        return bool(self._retry_handler(record))

    def clear_history(self) -> None:
        active = [record for record in self._records if record.is_active]
        if len(active) == len(self._records):
            return
        self._records = active
        self._save()
        self.changed.emit()

    # ------------------------------------------------------------------ test/inspection helpers
    def payload(self) -> dict[str, Any]:
        active = [record for record in self._records if record.is_active]
        ended = [record for record in self._records if not record.is_active]
        ended.sort(
            key=lambda record: record.finished_at or record.started_at or 0.0,
            reverse=True,
        )
        return {
            "schema": ACTIVITY_SCHEMA_VERSION,
            "records": [record.to_dict() for record in (active + ended[:ACTIVITY_HISTORY_LIMIT])],
        }


__all__ = [
    "ACTIVITY_HISTORY_LIMIT",
    "ACTIVITY_SCHEMA_VERSION",
    "ACTIVE_STATUSES",
    "ActivityRecord",
    "ActivityService",
    "ActivityStore",
    "DEFAULT_TITLE_KEY",
    "KIND_TITLE_KEYS",
    "RETRYABLE_KINDS",
    "STATUS_CANCELLED",
    "STATUS_FAILED",
    "STATUS_INTERRUPTED",
    "STATUS_QUEUED",
    "STATUS_RUNNING",
    "STATUS_SUCCEEDED",
    "TERMINAL_STATUSES",
    "classify_activity_error",
    "sanitize_error_detail",
]
