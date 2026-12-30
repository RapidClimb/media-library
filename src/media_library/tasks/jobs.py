"""Small unified background-job runtime used by new 1.16.8 features."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..errors import ErrorInfo, to_app_error

logger = logging.getLogger(__name__)


class CancelToken:
    """Thread-safe cooperative cancellation flag passed to job runners."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(slots=True)
class JobContext:
    """Context handed to one job runner."""

    key: str
    kind: str
    token: CancelToken
    _progress: Callable[[int, int, str], None]

    def is_cancelled(self) -> bool:
        return self.token.is_cancelled()

    def report_progress(self, done: int, total: int = 0, message: str = "") -> None:
        self._progress(int(done), int(total), message)


@dataclass(frozen=True, slots=True)
class JobSpec:
    """Description of one background task.

    ``group`` may be shared by tasks that must not run together (for example
    ``heavy_disk``).  ``runner`` runs off the UI thread and receives a
    :class:`JobContext`; returning normally means success.  Lower ``priority``
    values are scheduled first; equal priorities keep FIFO order.
    """

    key: str
    kind: str
    runner: Callable[[JobContext], Any]
    group: str = "default"
    group_limit: int | None = None
    priority: int = 100
    preserve_result_on_cancel: bool = False


class _GlobalSlotGate:
    """Process-wide concurrency limits shared by every JobManager.

    A single heavy disk scan/index job must run at a time even when different
    dialogs or pages own separate JobManagers; cover decoding is likewise
    capped application-wide so multiple card delegates cannot multiply the
    thumbnail concurrency budget.
    """

    _LIMITS = {"heavy_disk": 1, "cover_art": 2}

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._active: dict[str, int] = {}

    def acquire(self, group: str, token: CancelToken) -> bool:
        limit = self._LIMITS.get(group)
        if limit is None:
            return True
        with self._condition:
            while self._active.get(group, 0) >= limit:
                if token.is_cancelled():
                    return False
                self._condition.wait(0.05)
            if token.is_cancelled():
                return False
            self._active[group] = self._active.get(group, 0) + 1
            return True

    def release(self, group: str) -> None:
        if group not in self._LIMITS:
            return
        with self._condition:
            self._active[group] = max(0, self._active.get(group, 0) - 1)
            self._condition.notify_all()

    def active(self) -> dict[str, int]:
        with self._condition:
            return dict(self._active)


_GLOBAL_GATE = _GlobalSlotGate()


@dataclass(frozen=True, slots=True)
class JobEvent:
    key: str
    kind: str
    event: str
    group: str = "default"
    done: int = 0
    total: int = 0
    message: str = ""
    result: Any = None
    error: str | None = None
    error_info: ErrorInfo | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe event payload with sanitized error info."""
        if self.result is None or isinstance(self.result, (bool, int, float, str)):
            result: object = self.result
        else:
            result = type(self.result).__name__
        return {
            "key": self.key,
            "kind": self.kind,
            "event": self.event,
            "group": self.group,
            "done": self.done,
            "total": self.total,
            "message": self.message,
            "result": result,
            "error": self.error,
            "error_info": self.error_info.to_dict() if self.error_info is not None else None,
        }


class _JobSignals(QObject):
    event = Signal(object)  # type: ignore[assignment]  # Qt signal, not QObject.event


class _JobRunnable(QRunnable):
    def __init__(self, spec: JobSpec, token: CancelToken, signals: _JobSignals) -> None:
        super().__init__()
        self._spec = spec
        self._token = token
        self._signals = signals
        self.setAutoDelete(True)

    def _emit(self, event: JobEvent) -> None:
        try:
            self._signals.event.emit(event)
        except RuntimeError:
            pass

    def run(self) -> None:
        context = JobContext(
            key=self._spec.key,
            kind=self._spec.kind,
            token=self._token,
            _progress=lambda done, total, message: self._emit(
                JobEvent(
                    key=self._spec.key,
                    kind=self._spec.kind,
                    event="progress",
                    group=self._spec.group,
                    done=done,
                    total=total,
                    message=message,
                )
            ),
        )
        if self._token.is_cancelled():
            self._emit(
                JobEvent(
                    key=self._spec.key,
                    kind=self._spec.kind,
                    event="cancelled",
                    group=self._spec.group,
                )
            )
            return
        if not _GLOBAL_GATE.acquire(self._spec.group, self._token):
            self._emit(
                JobEvent(
                    key=self._spec.key,
                    kind=self._spec.kind,
                    event="cancelled",
                    group=self._spec.group,
                )
            )
            return
        try:
            result = self._spec.runner(context)
        except Exception as exc:
            app_error = to_app_error(exc)
            safe_detail = app_error.detail or type(exc).__name__
            if self._token.is_cancelled() and not self._spec.preserve_result_on_cancel:
                logger.info("Job %s stopped after cancellation: %s", self._spec.key, safe_detail)
                event = JobEvent(
                    key=self._spec.key,
                    kind=self._spec.kind,
                    event="cancelled",
                    group=self._spec.group,
                )
            else:
                logger.exception(
                    "Background job %s failed (%s): %s",
                    self._spec.key,
                    app_error.code,
                    safe_detail,
                )
                event = JobEvent(
                    key=self._spec.key,
                    kind=self._spec.kind,
                    event="failed",
                    group=self._spec.group,
                    error=safe_detail,
                    error_info=app_error.info,
                )
            self._emit(event)
            return
        finally:
            _GLOBAL_GATE.release(self._spec.group)
        if self._token.is_cancelled() and not self._spec.preserve_result_on_cancel:
            self._emit(
                JobEvent(
                    key=self._spec.key,
                    kind=self._spec.kind,
                    event="cancelled",
                    group=self._spec.group,
                )
            )
            return
        self._emit(
            JobEvent(
                key=self._spec.key,
                kind=self._spec.kind,
                event="finished",
                group=self._spec.group,
                result=result,
            )
        )


class _RunningJob:
    def __init__(self, spec: JobSpec, token: CancelToken, signals: _JobSignals) -> None:
        self.spec = spec
        self.token = token
        self.signals = signals


class JobManager(QObject):
    """Schedules jobs with per-key single-flight and per-group concurrency limits."""

    event = Signal(object)  # type: ignore[assignment]  # Qt signal, not QObject.event

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pending: list[JobSpec] = []
        self._running: dict[str, _RunningJob] = {}
        self._group_limits: dict[str, int] = {
            "default": 4,
            "heavy_disk": 1,
            "metadata": 1,
            "cover_art": 2,
        }
        self._shutting_down = False
        self._max_pending = 128

    def active_keys(self) -> tuple[str, ...]:
        return tuple(self._running) + tuple(spec.key for spec in self._pending)

    def is_active(self, key: str) -> bool:
        return key in self._running or any(spec.key == key for spec in self._pending)

    def start(self, spec: JobSpec) -> bool:
        if self._shutting_down or self.is_active(spec.key):
            return False
        if not spec.key or not callable(spec.runner):
            raise ValueError("JobSpec requires a key and a callable runner.")
        if len(self._pending) >= self._max_pending:
            return False
        self._pending.append(spec)
        self.event.emit(
            JobEvent(
                key=spec.key,
                kind=spec.kind,
                event="queued",
                group=spec.group,
            )
        )
        self._pump()
        return True

    def _group_limit(self, spec: JobSpec) -> int:
        if spec.group_limit is not None:
            return max(1, int(spec.group_limit))
        return max(1, int(self._group_limits.get(spec.group, 4)))

    def _group_running(self, group: str) -> int:
        return sum(1 for running in self._running.values() if running.spec.group == group)

    def _pump(self) -> None:
        if self._shutting_down:
            return
        progressed = True
        while progressed:
            progressed = False
            for spec in sorted(self._pending, key=lambda item: item.priority):
                if spec.key in self._running:
                    continue
                if self._group_running(spec.group) >= self._group_limit(spec):
                    continue
                self._pending.remove(spec)
                token = CancelToken()
                signals = _JobSignals(self)
                signals.event.connect(self._on_worker_event)
                running = _RunningJob(spec, token, signals)
                self._running[spec.key] = running
                self.event.emit(
                    JobEvent(
                        key=spec.key,
                        kind=spec.kind,
                        event="started",
                        group=spec.group,
                    )
                )
                QThreadPool.globalInstance().start(_JobRunnable(spec, token, signals))
                progressed = True
                break

    def _on_worker_event(self, event: JobEvent) -> None:
        if event.event == "progress":
            if event.key in self._running:
                self.event.emit(event)
            return
        running = self._running.pop(event.key, None)
        if running is not None:
            token = running.token
            if (
                event.event == "finished"
                and running is not None
                and token.is_cancelled()
                and not running.spec.preserve_result_on_cancel
            ):
                event = JobEvent(
                    key=event.key,
                    kind=event.kind,
                    event="cancelled",
                    group=event.group,
                )
            signals = running.signals
            signals.deleteLater()
        self.event.emit(event)
        self._pump()

    def cancel(self, key: str) -> bool:
        running = self._running.get(key)
        if running is not None:
            running.token.cancel()
            return True
        for spec in list(self._pending):
            if spec.key == key:
                self._pending.remove(spec)
                self.event.emit(
                    JobEvent(
                        key=spec.key,
                        kind=spec.kind,
                        event="cancelled",
                        group=spec.group,
                    )
                )
                return True
        return False

    def cancel_group(self, group: str) -> None:
        for key, running in list(self._running.items()):
            if running.spec.group == group:
                self.cancel(key)
        for spec in list(self._pending):
            if spec.group == group:
                self.cancel(spec.key)

    def cancel_all(self) -> None:
        """Cancel every pending and running job without permanently shutting down."""
        for key in list(self._running):
            self.cancel(key)
        for spec in list(self._pending):
            self.cancel(spec.key)

    def wait_for_done(self, timeout_ms: int = 1500) -> bool:
        """Wait for currently running runnables; return whether they finished."""
        if not self._running:
            return True
        return bool(QThreadPool.globalInstance().waitForDone(max(0, int(timeout_ms))))

    def set_group_limit(self, group: str, limit: int) -> None:
        self._group_limits[group] = max(1, int(limit))
        self._pump()

    def group_limits(self) -> Mapping[str, int]:
        return dict(self._group_limits)

    def shutdown(self, timeout_ms: int = 1500) -> bool:
        if self._shutting_down:
            return self.wait_for_done(timeout_ms)
        self._shutting_down = True
        for spec in self._pending:
            self.event.emit(
                JobEvent(
                    key=spec.key,
                    kind=spec.kind,
                    event="cancelled",
                    group=spec.group,
                )
            )
        self._pending.clear()
        for running in list(self._running.values()):
            running.token.cancel()
        return self.wait_for_done(timeout_ms)


__all__ = [
    "CancelToken",
    "JobContext",
    "JobEvent",
    "JobManager",
    "JobSpec",
]
