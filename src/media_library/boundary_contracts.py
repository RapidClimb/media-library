"""Small immutable DTOs for high-traffic UI/worker/service boundaries.

Existing Qt ``Signal(object)`` connections remain compatible; new or migrated
paths can exchange these frozen dataclasses (or their ``to_dict()`` payloads)
without leaking raw exception strings.  Every serializer recursively redacts
path/credential-like text and converts non-JSON values to a safe preview.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import ErrorInfo, sanitize_error_detail


def _serialize(value: object) -> object:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        return value
    if isinstance(value, str):
        return sanitize_error_detail(value)
    if isinstance(value, Mapping):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_serialize(item) for item in value), key=str)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    return sanitize_error_detail(value)


def _error_payload(error: ErrorInfo | None) -> dict[str, object] | None:
    return error.to_dict() if error is not None else None


@dataclass(frozen=True, slots=True)
class OpenRequest:
    """Request to open an item/reader/external target across a UI boundary."""

    target: str
    action: str = "open"
    item_id: int | None = None
    relative_path: str | None = None
    category: str | None = None
    locator: Mapping[str, object] | None = None
    mode: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": "open_request",
            "target": _serialize(self.target),
            "action": _serialize(self.action),
            "item_id": self.item_id,
            "relative_path": _serialize(self.relative_path),
            "category": _serialize(self.category),
            "locator": _serialize(self.locator),
            "mode": _serialize(self.mode),
        }


@dataclass(frozen=True, slots=True)
class SelectionRequest:
    """Request to select/focus items (e.g. after navigation or search)."""

    item_ids: tuple[int, ...] = ()
    category: str | None = None
    query: str = ""
    focus_item_id: int | None = None
    select_all: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": "selection_request",
            "item_ids": list(self.item_ids),
            "category": _serialize(self.category),
            "query": _serialize(self.query),
            "focus_item_id": self.focus_item_id,
            "select_all": self.select_all,
        }


@dataclass(frozen=True, slots=True)
class ScanOutcome:
    """Compact, serializable summary of one scan or rescan boundary."""

    added: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: bool = False
    error: ErrorInfo | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": "scan_outcome",
            "added": self.added,
            "updated": self.updated,
            "skipped": self.skipped,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "error": _error_payload(self.error),
        }


@dataclass(frozen=True, slots=True)
class IndexOutcome:
    """Compact, serializable summary of one search/text index boundary."""

    indexed: int = 0
    skipped: int = 0
    removed: int = 0
    failed: int = 0
    cancelled: bool = False
    error: ErrorInfo | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": "index_outcome",
            "indexed": self.indexed,
            "skipped": self.skipped,
            "removed": self.removed,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "error": _error_payload(self.error),
        }


@dataclass(frozen=True, slots=True)
class WorkerResult:
    """Generic worker outcome carrying either a safe value or an ErrorInfo."""

    ok: bool
    value: Any = None
    error: ErrorInfo | None = None
    cancelled: bool = False
    progress: int = 0
    total: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": "worker_result",
            "ok": self.ok,
            "value": _serialize(self.value),
            "error": _error_payload(self.error),
            "cancelled": self.cancelled,
            "progress": self.progress,
            "total": self.total,
        }


__all__ = [
    "IndexOutcome",
    "OpenRequest",
    "ScanOutcome",
    "SelectionRequest",
    "WorkerResult",
]
