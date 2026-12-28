"""Errors, evidence constants and pure helpers shared by the maintenance service and its mixins."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class MaintenanceError(RuntimeError):
    """A user-facing maintenance problem (invalid target, conflict, undo, ...)."""


@dataclass(frozen=True, slots=True)
class RootHealth:
    """Current accessibility of one configured library root."""

    root_id: int
    category: str
    state: str
    resolved_root: Path | None
    last_known_path: str
    volume_serial: str = ""
    volume_label: str = ""
    relative_path: str = ""


@dataclass(frozen=True, slots=True)
class RelocationCandidate:
    """One non-missing item whose stored fingerprint equals a missing item's.

    Only items on an online root are returned, so ``full_path`` and
    ``root_path`` are always derived from the resolved root (never from a
    stale ``last_known_path``).
    """

    item_id: int
    root_id: int
    category: str
    name: str
    title: str
    kind: str
    relative_path: str
    full_path: str
    root_path: str
    size_bytes: int | None
    modified_ns: int | None
    indexed_at: str
    algo: str
    value: str
    file_count: int | None
    total_bytes: int | None
    computed_at: str
    same_root: bool = False


@dataclass(frozen=True, slots=True)
class MaintenanceHistoryRecord:
    """One ``maintenance_history`` row as returned by ``list_history``.

    ``evidence`` is the parsed ``evidence_json`` object (``None`` when the
    row has no evidence or the stored JSON is not an object). ``undone_at``
    is ``None`` while the change is still active and therefore undoable.
    """

    id: int
    kind: str
    target_id: int
    created_at: str
    undone_at: str | None
    evidence: dict[str, Any] | None


_ROOT_PATH_FIELDS = ("volume_serial", "volume_label", "relative_path", "last_known_path")

_HISTORY_KIND_ROOT_RELOCATE = "root_relocate"

_HISTORY_KIND_ITEM_RELINK = "item_relink"

_CONFLICT_MESSAGE = "Another library root already uses this folder in this category."

_ITEM_CHANGED_MESSAGE = (
    "Cannot undo: this library item has changed since that relocation. Undo newer changes first."
)

_BASE_ITEM_SNAPSHOT_FIELDS = frozenset(
    {
        "id",
        "root_id",
        "relative_path",
        "name",
        "title",
        "category",
        "kind",
        "size_bytes",
        "modified_ns",
        "is_missing",
        "indexed_at",
        "favorite",
        "rating",
        "missing_at",
    }
)

_FINGERPRINT_SNAPSHOT_FIELDS = (
    "item_id",
    "algo",
    "value",
    "file_count",
    "total_bytes",
    "computed_at",
)

_UNDO_IGNORED_ITEM_FIELDS = frozenset({"indexed_at"})


@dataclass(frozen=True, slots=True)
class _RelinkState:
    """Validated rows and paths for one relink attempt (no file is changed)."""

    source: dict[str, Any]
    candidate: dict[str, Any]
    source_fingerprint: dict[str, Any]
    candidate_fingerprint: dict[str, Any]
    source_path: str
    candidate_path: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _dump_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _root_snapshot(row: sqlite3.Row) -> dict[str, str]:
    """Snapshot of the root identity/path fields stored in maintenance history."""
    snapshot = {"category": str(row["category"])}
    snapshot.update({field: str(row[field]) for field in _ROOT_PATH_FIELDS})
    return snapshot


def _coerce_item_id(value: Any, message: str = "The library item does not exist.") -> int:
    if isinstance(value, bool):
        raise MaintenanceError(message)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise MaintenanceError(message) from exc


def _item_row_fields(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Column names of ``library_items`` in their current schema order."""
    return tuple(str(row["name"]) for row in connection.execute("PRAGMA table_info(library_items)"))


def _snapshot_row(row: sqlite3.Row | dict[str, Any], fields: Sequence[str]) -> dict[str, Any]:
    return {field: row[field] for field in fields}


def _require_lastrowid(cursor: sqlite3.Cursor, message: str) -> int:
    """Return the rowid of a just-inserted history row, or fail loudly."""
    value = cursor.lastrowid
    if value is None:  # pragma: no cover - defensive: the INSERT succeeded
        raise MaintenanceError(message)
    return int(value)


_LOCAL_COVER_SNAPSHOT_FIELDS = ("relative_path", "detected_at")


def _local_cover_snapshot(connection: sqlite3.Connection, item_id: int) -> dict[str, str] | None:
    """Snapshot an item's automatic local-cover row for item relink undo."""
    row = connection.execute(
        """
        SELECT relative_path, detected_at
        FROM item_local_covers
        WHERE item_id = ?
        """,
        (int(item_id),),
    ).fetchone()
    if row is None:
        return None
    return {"relative_path": str(row["relative_path"]), "detected_at": str(row["detected_at"])}


def _write_local_cover_snapshot(
    connection: sqlite3.Connection, item_id: int, snapshot: dict[str, str] | None
) -> None:
    """Restore or clear one item's automatic local-cover row."""
    if snapshot is None:
        connection.execute(
            "DELETE FROM item_local_covers WHERE item_id = ?",
            (int(item_id),),
        )
        return
    connection.execute(
        """
        INSERT INTO item_local_covers (item_id, relative_path, detected_at)
        VALUES (?, ?, ?)
        ON CONFLICT(item_id) DO UPDATE SET
            relative_path = excluded.relative_path,
            detected_at = excluded.detected_at
        """,
        (int(item_id), snapshot["relative_path"], snapshot["detected_at"]),
    )


def _parse_evidence(raw: Any) -> dict[str, Any] | None:
    """Parse ``evidence_json``; absent or malformed evidence becomes ``None``."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except TypeError, ValueError:
        return None
    return value if isinstance(value, dict) else None
