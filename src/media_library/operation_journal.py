"""Durable journal for operations spanning the filesystem and SQLite.

Schema v26 stores ``operations`` (one row per logical operation, keyed by a
unique idempotency key) and ``operation_resources`` (one row per resource a
successful operation applied).  The journal is intentionally small: it is not
an event bus, only a state machine with deterministic reconciliation for the
operations that can be verified safely without replaying user-data changes.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .database import Database

logger = logging.getLogger(__name__)

OPERATION_STATES = ("intent", "prepared", "applied", "done", "failed", "needs_attention")
ACTIVE_STATES = ("intent", "prepared", "applied")
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_TEXT_LENGTH = 600

_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "passphrase",
    "secret",
    "token",
    "credential",
    "cookie",
    "authorization",
    "api_key",
    "apikey",
    "private_key",
)
_SECRET_TEXT_PATTERN = re.compile(
    r"(?i)\b(password|passwd|passphrase|secret|token|api[_-]?key|authorization|credential)"
    r"(\s*[:=]\s*)(\S+)"
)
_URL_CREDENTIAL_PATTERN = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@")


class OperationJournalError(RuntimeError):
    """An operation journal transition or payload was rejected."""


@dataclass(frozen=True, slots=True)
class Operation:
    """One row from ``operations`` with its decoded JSON payload."""

    id: int
    kind: str
    idempotency_key: str
    state: str
    payload: dict[str, Any]
    last_error: str
    retryable: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class OperationResource:
    """One applied resource recorded for an operation."""

    id: int
    operation_id: int
    resource: str
    detail: str
    recorded_at: str


@dataclass(frozen=True, slots=True)
class ReconcileReport:
    """Outcome of reconciling unfinished operations."""

    finalized: tuple[int, ...] = ()
    failed: tuple[int, ...] = ()
    attention: tuple[int, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.finalized or self.failed or self.attention)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _clean_text(value: Any, *, limit: int = MAX_TEXT_LENGTH) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").strip()
    text = _SECRET_TEXT_PATTERN.sub(r"\1\2[redacted]", text)
    text = _URL_CREDENTIAL_PATTERN.sub(r"\1[redacted]@", text)
    if len(text) > limit:
        return text[: max(0, limit - 1)] + "…"
    return text


def _path_stats(path: Path) -> tuple[int, int]:
    """Count regular files and bytes under a moved destination for recovery."""
    try:
        if path.is_file():
            return 1, path.stat().st_size
        if not path.is_dir():
            return 0, 0
    except OSError:
        return 0, 0
    files = 0
    total = 0
    for directory, _subdirs, names in os.walk(path, followlinks=False):
        for name in names:
            try:
                stats = os.lstat(os.path.join(directory, name))
            except OSError:
                continue
            if os.path.isfile(os.path.join(directory, name)):
                files += 1
                total += stats.st_size
    return files, total


def _sanitize_payload(value: Any, depth: int = 0) -> Any:
    """Drop credentials, binary blobs, and overlong free text from payloads."""
    if depth > 6:
        return "[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _clean_text(value, limit=1000)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "[binary omitted]"
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for raw_key, item in list(value.items())[:200]:
            key = _clean_text(raw_key, limit=120)
            lowered = key.lower()
            if any(part in lowered for part in _SECRET_KEY_PARTS):
                cleaned[key] = "[redacted]"
            else:
                cleaned[key] = _sanitize_payload(item, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize_payload(item, depth + 1) for item in list(value)[:200]]
    return _clean_text(value, limit=300)


def _encode_payload(payload: Any) -> str:
    cleaned = _sanitize_payload(payload)
    try:
        encoded = json.dumps(cleaned, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError) as exc:
        raise OperationJournalError(f"Operation payload is not JSON serialisable: {exc}") from exc
    if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise OperationJournalError("Operation payload exceeds the journal size limit.")
    return encoded


class _OwnedConnection:
    """Open a short-lived connection, commit on success, always close."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self._connection: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self._connection = self._database.connect()
        return self._connection

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        connection = self._connection
        if connection is not None:
            if exc_type is None:
                connection.commit()
            else:
                connection.rollback()
            connection.close()


class _SelectConnection:
    """Open a read connection and always close it."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self._connection: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self._connection = self._database.connect()
        return self._connection

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        connection = self._connection
        if connection is not None:
            connection.close()


Transition = Callable[[sqlite3.Connection, Operation], bool]


class OperationJournal:
    """State machine and reconciliation helpers for schema v26 operations."""

    def __init__(self, database: Database) -> None:
        self.database = database

    @staticmethod
    def _decode_payload(raw: str | None) -> dict[str, Any]:
        if not raw:
            return {}
        try:
            decoded = json.loads(raw)
        except TypeError, ValueError:
            return {}
        return decoded if isinstance(decoded, dict) else {}

    @classmethod
    def _row_to_operation(cls, row: sqlite3.Row) -> Operation:
        return Operation(
            id=int(row["id"]),
            kind=str(row["kind"]),
            idempotency_key=str(row["idempotency_key"]),
            state=str(row["state"]),
            payload=cls._decode_payload(row["payload_json"]),
            last_error=str(row["last_error"] or ""),
            retryable=bool(row["retryable"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def _owned(self) -> _OwnedConnection:
        return _OwnedConnection(self.database)

    def _read(self) -> _SelectConnection:
        return _SelectConnection(self.database)

    def begin(
        self,
        kind: str,
        idempotency_key: str,
        payload: dict[str, Any] | None = None,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> int:
        """Start an operation or return the existing id for the same key."""
        kind_text = _clean_text(kind, limit=80)
        key_text = _clean_text(idempotency_key, limit=240)
        if not kind_text or not key_text:
            raise OperationJournalError("Operation kind and idempotency key are required.")
        encoded = _encode_payload(payload or {})
        if connection is not None:
            return self._begin_on(connection, kind_text, key_text, encoded)
        with self._owned() as conn:
            return self._begin_on(conn, kind_text, key_text, encoded)

    def _begin_on(self, connection: sqlite3.Connection, kind: str, key: str, encoded: str) -> int:
        existing = connection.execute(
            "SELECT id, kind FROM operations WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if existing is not None:
            if str(existing["kind"]) != kind:
                raise OperationJournalError(
                    "The idempotency key is already used by a different operation kind."
                )
            return int(existing["id"])
        now = _utc_now()
        try:
            cursor = connection.execute(
                """
                INSERT INTO operations (
                    kind, idempotency_key, state, payload_json,
                    last_error, retryable, created_at, updated_at
                ) VALUES (?, ?, 'intent', ?, '', 0, ?, ?)
                """,
                (kind, key, encoded, now, now),
            )
            operation_id = cursor.lastrowid
            if operation_id is None:
                raise OperationJournalError("Could not allocate an operation id.")
            operation_id = int(operation_id)
        except sqlite3.IntegrityError:
            row = connection.execute(
                "SELECT id, kind FROM operations WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if row is None or str(row["kind"]) != kind:
                raise OperationJournalError(
                    "The idempotency key is already used by another operation."
                ) from None
            return int(row["id"])
        return operation_id

    def get(self, op_id: int) -> Operation | None:
        with self._read() as connection:
            row = connection.execute(
                "SELECT * FROM operations WHERE id = ?", (int(op_id),)
            ).fetchone()
        return self._row_to_operation(row) if row is not None else None

    def get_by_key(self, idempotency_key: str) -> Operation | None:
        with self._read() as connection:
            row = connection.execute(
                "SELECT * FROM operations WHERE idempotency_key = ?",
                (str(idempotency_key),),
            ).fetchone()
        return self._row_to_operation(row) if row is not None else None

    def list_operations(
        self,
        *,
        kind: str | None = None,
        state: str | None = None,
        limit: int = 100,
    ) -> tuple[Operation, ...]:
        clauses: list[str] = []
        params: list[Any] = []
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        if state is not None:
            clauses.append("state = ?")
            params.append(state)
        safe_limit = max(1, min(int(limit), 500))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safe_limit)
        with self._read() as connection:
            rows = connection.execute(
                f"SELECT * FROM operations {where} ORDER BY id DESC LIMIT ?", params
            ).fetchall()
        return tuple(self._row_to_operation(row) for row in rows)

    def resources(self, op_id: int) -> tuple[OperationResource, ...]:
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT id, operation_id, resource, detail, recorded_at
                FROM operation_resources WHERE operation_id = ? ORDER BY id
                """,
                (int(op_id),),
            ).fetchall()
        return tuple(
            OperationResource(
                id=int(row["id"]),
                operation_id=int(row["operation_id"]),
                resource=str(row["resource"]),
                detail=str(row["detail"] or ""),
                recorded_at=str(row["recorded_at"]),
            )
            for row in rows
        )

    def needs_attention(self, *, limit: int = 100) -> tuple[Operation, ...]:
        safe_limit = max(1, min(int(limit), 500))
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT * FROM operations WHERE state = 'needs_attention'
                ORDER BY updated_at DESC, id DESC LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return tuple(self._row_to_operation(row) for row in rows)

    def mark_prepared(self, op_id: int, *, connection: sqlite3.Connection | None = None) -> None:
        self._transition(op_id, connection, self._mark_prepared_on)

    def _mark_prepared_on(self, connection: sqlite3.Connection, op: Operation) -> bool:
        if op.state in ("prepared", "applied", "done"):
            return False
        if op.state in ("failed", "needs_attention"):
            raise OperationJournalError(f"Cannot prepare a {op.state} operation.")
        connection.execute(
            """
            UPDATE operations SET state = 'prepared', updated_at = ?
            WHERE id = ? AND state = 'intent'
            """,
            (_utc_now(), op.id),
        )
        return True

    def update_payload(
        self,
        op_id: int,
        updates: dict[str, Any],
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        """Merge journal metadata into an active operation's payload."""
        self._transition(
            op_id,
            connection,
            lambda conn, op: self._update_payload_on(conn, op, updates),
        )

    def _update_payload_on(
        self, connection: sqlite3.Connection, op: Operation, updates: dict[str, Any]
    ) -> bool:
        if op.state in ("done", "failed", "needs_attention"):
            raise OperationJournalError(f"Cannot update a {op.state} operation.")
        merged = dict(op.payload)
        merged.update(updates)
        encoded = _encode_payload(merged)
        connection.execute(
            "UPDATE operations SET payload_json = ?, updated_at = ? WHERE id = ?",
            (encoded, _utc_now(), op.id),
        )
        return True

    def mark_applied(
        self,
        op_id: int,
        resource: str,
        detail: str = "",
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        resource_text = _clean_text(resource, limit=120)
        if not resource_text:
            raise OperationJournalError("An operation resource name is required.")
        detail_text = _clean_text(detail, limit=MAX_TEXT_LENGTH)
        self._transition(
            op_id,
            connection,
            lambda conn, op: self._mark_applied_on(conn, op, resource_text, detail_text),
        )

    def _mark_applied_on(
        self,
        connection: sqlite3.Connection,
        op: Operation,
        resource: str,
        detail: str,
    ) -> bool:
        if op.state in ("failed", "needs_attention"):
            raise OperationJournalError(f"Cannot mark a {op.state} operation as applied.")
        existing = connection.execute(
            """
            SELECT id FROM operation_resources
            WHERE operation_id = ? AND resource = ?
            """,
            (op.id, resource),
        ).fetchone()
        if existing is not None:
            if op.state != "applied":
                raise OperationJournalError("An operation with resources must be applied.")
            return False
        if op.state == "done":
            raise OperationJournalError("Cannot add resources to a completed operation.")
        now = _utc_now()
        connection.execute(
            """
            INSERT INTO operation_resources (operation_id, resource, detail, recorded_at)
            VALUES (?, ?, ?, ?)
            """,
            (op.id, resource, detail, now),
        )
        connection.execute(
            "UPDATE operations SET state = 'applied', updated_at = ? WHERE id = ?",
            (now, op.id),
        )
        return True

    def mark_done(self, op_id: int, *, connection: sqlite3.Connection | None = None) -> None:
        self._transition(op_id, connection, self._mark_done_on)

    def _mark_done_on(self, connection: sqlite3.Connection, op: Operation) -> bool:
        if op.state == "done":
            return False
        if op.state in ("failed", "needs_attention"):
            raise OperationJournalError(f"Cannot complete a {op.state} operation.")
        connection.execute(
            "UPDATE operations SET state = 'done', updated_at = ? WHERE id = ?",
            (_utc_now(), op.id),
        )
        return True

    def mark_failed(
        self,
        op_id: int,
        message: str,
        retryable: bool = False,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        error_text = _clean_text(message, limit=MAX_TEXT_LENGTH)
        self._transition(
            op_id,
            connection,
            lambda conn, op: self._mark_failed_on(conn, op, error_text, bool(retryable)),
        )

    def _mark_failed_on(
        self,
        connection: sqlite3.Connection,
        op: Operation,
        message: str,
        retryable: bool,
    ) -> bool:
        if op.state == "failed":
            return False
        if op.state in ("done", "needs_attention"):
            raise OperationJournalError(f"Cannot fail a {op.state} operation.")
        connection.execute(
            """
            UPDATE operations
            SET state = 'failed', last_error = ?, retryable = ?, updated_at = ?
            WHERE id = ?
            """,
            (message, int(retryable), _utc_now(), op.id),
        )
        return True

    def mark_needs_attention(
        self,
        op_id: int,
        message: str = "",
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        error_text = _clean_text(message, limit=MAX_TEXT_LENGTH)
        self._transition(
            op_id,
            connection,
            lambda conn, op: self._mark_needs_attention_on(conn, op, error_text),
        )

    def _mark_needs_attention_on(
        self, connection: sqlite3.Connection, op: Operation, message: str
    ) -> bool:
        if op.state == "needs_attention":
            return False
        if op.state == "done":
            raise OperationJournalError("Cannot flag a completed operation for attention.")
        final_message = message or op.last_error or "Manual review is required."
        connection.execute(
            """
            UPDATE operations
            SET state = 'needs_attention', last_error = ?, retryable = 0, updated_at = ?
            WHERE id = ?
            """,
            (final_message, _utc_now(), op.id),
        )
        return True

    def _transition(
        self,
        op_id: int,
        connection: sqlite3.Connection | None,
        action: Transition,
    ) -> None:
        if connection is not None:
            op = self._get_on(connection, int(op_id))
            if op is None:
                raise OperationJournalError("The operation does not exist.")
            if action(connection, op):
                connection.execute(
                    "UPDATE operations SET updated_at = ? WHERE id = ?",
                    (_utc_now(), op.id),
                )
            return
        with self._owned() as conn:
            op = self._get_on(conn, int(op_id))
            if op is None:
                raise OperationJournalError("The operation does not exist.")
            if action(conn, op):
                conn.execute(
                    "UPDATE operations SET updated_at = ? WHERE id = ?",
                    (_utc_now(), op.id),
                )

    @staticmethod
    def _get_on(connection: sqlite3.Connection, op_id: int) -> Operation | None:
        row = connection.execute("SELECT * FROM operations WHERE id = ?", (op_id,)).fetchone()
        return OperationJournal._row_to_operation(row) if row is not None else None

    def reconcile(self) -> ReconcileReport:
        """Resolve unfinished controlled operations without replaying side effects."""
        finalized: list[int] = []
        failed: list[int] = []
        attention: list[int] = []
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT id FROM operations
                WHERE state IN ('intent', 'prepared', 'applied')
                ORDER BY id
                """
            ).fetchall()
        for row in rows:
            op_id = int(row["id"])
            try:
                outcome = self._reconcile_one(op_id)
            except Exception:
                logger.exception("Could not reconcile operation %s", op_id)
                try:
                    self.mark_needs_attention(
                        op_id, "Reconciliation failed; inspect this operation manually."
                    )
                    outcome = "attention"
                except Exception:
                    logger.exception("Could not flag operation %s for attention", op_id)
                    outcome = "unresolved"
            if outcome == "done":
                finalized.append(op_id)
                logger.warning("Operation %s finalized during reconciliation", op_id)
            elif outcome == "failed":
                failed.append(op_id)
                logger.warning("Operation %s marked as failed during reconciliation", op_id)
            elif outcome == "attention":
                attention.append(op_id)
                logger.warning("Operation %s needs attention after reconciliation", op_id)
        return ReconcileReport(tuple(finalized), tuple(failed), tuple(attention))

    def _reconcile_one(self, op_id: int) -> str:
        op = self.get(op_id)
        if op is None or op.state not in ACTIVE_STATES:
            return "none"
        if op.kind in ("move", "undo"):
            return self._reconcile_move(op)
        if op.kind == "metadata-import":
            try:
                self.mark_failed(
                    op.id,
                    "The metadata import did not commit; no metadata was changed. "
                    "Retry explicitly.",
                    retryable=True,
                )
            except OperationJournalError:
                return "none"
            return "failed"
        if op.kind in ("metadata-export", "portable-export"):
            return self._reconcile_export(op)
        if op.kind in ("full-restore", "database-restore"):
            label = "full restore" if op.kind == "full-restore" else "database restore"
            try:
                self.mark_needs_attention(
                    op.id,
                    f"The {label} did not finish; inspect the data and use the "
                    "safety backup if needed.",
                )
            except OperationJournalError:
                return "none"
            return "attention"
        try:
            self.mark_needs_attention(
                op.id, "Unrecognized unfinished operation; manual review is required."
            )
        except OperationJournalError:
            return "none"
        return "attention"

    def _reconcile_export(self, op: Operation) -> str:
        destination_text = str(op.payload.get("destination_path") or "").strip()
        if not destination_text:
            try:
                self.mark_needs_attention(
                    op.id,
                    "The export journal entry lacks a destination path; "
                    "inspect the export destination manually.",
                )
            except OperationJournalError:
                return "none"
            return "attention"
        destination = Path(destination_text)
        try:
            exists = os.path.lexists(destination)
        except OSError:
            exists = True
        if not exists:
            try:
                self.mark_failed(
                    op.id,
                    "The export did not reach atomic commit and its destination "
                    "was not written; safe to retry.",
                    retryable=True,
                )
            except OperationJournalError:
                return "none"
            return "failed"
        archive = bool(op.payload.get("archive"))
        if _export_destination_complete(op.kind, destination, archive=archive):
            try:
                self.mark_done(op.id)
            except OperationJournalError:
                return "none"
            return "done"
        try:
            self.mark_needs_attention(
                op.id,
                "The export destination exists but failed integrity verification; "
                "inspect or remove the incomplete output before retrying.",
            )
        except OperationJournalError:
            return "none"
        return "attention"

    def _reconcile_move(self, op: Operation) -> str:
        source = str(op.payload.get("source_path") or "")
        destination = str(op.payload.get("destination_path") or "")
        if not source or not destination:
            self.mark_needs_attention(
                op.id, "The move journal entry is incomplete; inspect the inbox and destination."
            )
            return "attention"
        source_exists = os.path.lexists(source)
        destination_exists = os.path.lexists(destination)
        partial = op.kind == "move" and op.payload.get("status") == "partial"
        completed = destination_exists and ((not source_exists) or (partial and source_exists))
        if completed:
            if op.kind == "move":
                return self._finalize_move(op)
            self._finalize_undo(op)
            return "done"
        if source_exists and not destination_exists:
            try:
                self.mark_failed(
                    op.id,
                    "Interrupted before the filesystem action completed; no file was moved.",
                    retryable=True,
                )
            except OperationJournalError:
                return "none"
            return "failed"
        self.mark_needs_attention(
            op.id,
            "The move outcome could not be verified automatically; inspect both paths "
            "before retrying.",
        )
        return "attention"

    def _finalize_move(self, op: Operation) -> str:
        status = str(op.payload.get("status") or "completed")
        if status == "pending":
            status = "completed"
        file_count = int(op.payload.get("file_count") or 0)
        bytes_moved = int(op.payload.get("bytes_moved") or 0)
        if status == "completed" and file_count == 0 and bytes_moved == 0:
            computed_count, computed_bytes = _path_stats(
                Path(str(op.payload.get("destination_path") or ""))
            )
            if computed_count:
                file_count, bytes_moved = computed_count, computed_bytes
        finishes: dict[str, Any] = {
            "method": op.payload.get("method") or "rename",
            "status": status,
            "file_count": file_count,
            "bytes_moved": bytes_moved,
            "message": op.payload.get("message"),
            "finished_at": op.payload.get("finished_at") or _utc_now(),
        }
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            current = self._get_on(connection, op.id)
            if current is None or current.state not in ACTIVE_STATES:
                connection.rollback()
                return "none"
            history_id = self._insert_history_if_missing(connection, current, finishes)
            finishes["record_id"] = history_id
            self._update_payload_on(connection, current, finishes)
            current = self._get_on(connection, op.id)
            assert current is not None
            self._mark_done_on(connection, current)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return "done"

    def _finalize_undo(self, op: Operation) -> None:
        finishes: dict[str, Any] = {
            "method": op.payload.get("method") or "rename",
            "status": "completed",
            "finished_at": op.payload.get("finished_at") or _utc_now(),
        }
        with self._owned() as connection:
            current = self._get_on(connection, op.id)
            if current is None or current.state not in ACTIVE_STATES:
                return
            self._update_payload_on(connection, current, finishes)
            current = self._get_on(connection, op.id)
            assert current is not None
            self._mark_done_on(connection, current)

    def _insert_history_if_missing(
        self,
        connection: sqlite3.Connection,
        op: Operation,
        finishes: dict[str, Any],
    ) -> int:
        payload = op.payload
        source = str(payload.get("source_path") or "")
        destination = str(payload.get("destination_path") or "")
        started_at = str(payload.get("started_at") or op.created_at)
        existing = connection.execute(
            """
            SELECT id FROM move_history
            WHERE source_path = ? AND destination_path = ? AND started_at = ?
            ORDER BY id LIMIT 1
            """,
            (source, destination, started_at),
        ).fetchone()
        if existing is not None:
            return int(existing["id"])
        cursor = connection.execute(
            """
            INSERT INTO move_history (
                source_path, destination_path, original_name, final_name,
                destination_category, method, conflict_renamed, status,
                file_count, bytes_moved, message, started_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source,
                destination,
                str(payload.get("original_name") or ""),
                str(payload.get("final_name") or ""),
                str(payload.get("category") or ""),
                str(finishes["method"]),
                int(bool(payload.get("conflict_renamed"))),
                str(finishes["status"]),
                int(finishes["file_count"]),
                int(finishes["bytes_moved"]),
                finishes["message"],
                started_at,
                str(finishes["finished_at"]),
            ),
        )
        history_id = cursor.lastrowid
        if history_id is None:  # pragma: no cover - SQLite always assigns rowids here
            raise OperationJournalError("Could not allocate a move history id.")
        return int(history_id)


_EXPORT_JSON_LIMIT = 64 * 1024 * 1024
_EXPORT_MANIFEST_LIMIT = 16 * 1024 * 1024


def _read_bounded_json(path: Path, max_bytes: int) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        size = path.stat().st_size
        if size <= 0 or size > max_bytes:
            return None
        value: Any = json.loads(path.read_bytes().decode("utf-8"))
    except OSError, ValueError:
        return None
    return value if isinstance(value, dict) else None


def _sidecar_sizes(manifest: dict[str, Any]) -> dict[str, int] | None:
    if manifest.get("format") != "media-library-portable-metadata" or manifest.get("version") != 1:
        return None
    items = manifest.get("items")
    if not isinstance(items, list):
        return None
    sizes: dict[str, int] = {}
    for item in items:
        if not isinstance(item, dict):
            return None
        rel = item.get("sidecar")
        size = item.get("size")
        if (
            not isinstance(rel, str)
            or not rel
            or "\\" in rel
            or rel.startswith("/")
            or ".." in rel.split("/")
            or "" in rel.split("/")
            or isinstance(size, bool)
            or not isinstance(size, int)
            or size < 0
        ):
            return None
        sizes[rel] = size
    return sizes


def _export_destination_complete(kind: str, destination: Path, *, archive: bool) -> bool:
    try:
        if kind == "metadata-export":
            payload = _read_bounded_json(destination, _EXPORT_JSON_LIMIT)
            return bool(
                payload is not None
                and payload.get("format") == "media-library-metadata"
                and payload.get("version") == 2
                and isinstance(payload.get("tables"), dict)
            )
        if destination.is_symlink():
            return False
        if archive:
            if not destination.is_file() or destination.stat().st_size <= 0:
                return False
            with zipfile.ZipFile(destination, "r") as package:
                manifest_info = package.getinfo("manifest.json")
                if manifest_info.file_size <= 0 or manifest_info.file_size > _EXPORT_MANIFEST_LIMIT:
                    return False
                manifest_value: Any = json.loads(package.read(manifest_info).decode("utf-8"))
                if not isinstance(manifest_value, dict):
                    return False
                sizes = _sidecar_sizes(manifest_value)
                if sizes is None:
                    return False
                stored = {info.filename: info.file_size for info in package.infolist()}
                return all(stored.get(rel) == size for rel, size in sizes.items())
        manifest_value = _read_bounded_json(destination / "manifest.json", _EXPORT_MANIFEST_LIMIT)
        if manifest_value is None:
            return False
        sizes = _sidecar_sizes(manifest_value)
        if sizes is None:
            return False
        base = destination.resolve()
        for rel, size in sizes.items():
            candidate = destination / rel
            if (
                candidate.is_symlink()
                or not candidate.resolve().is_relative_to(base)
                or not candidate.is_file()
                or candidate.stat().st_size != size
            ):
                return False
        return True
    except OSError, ValueError, KeyError, NotImplementedError, zipfile.BadZipFile:
        return False
