"""Behavioural mixin extracted from MaintenanceService (maintenance.py)."""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import TYPE_CHECKING, Any

from .maintenance_common import (
    _BASE_ITEM_SNAPSHOT_FIELDS,
    _FINGERPRINT_SNAPSHOT_FIELDS,
    _HISTORY_KIND_ITEM_RELINK,
    _HISTORY_KIND_ROOT_RELOCATE,
    _ITEM_CHANGED_MESSAGE,
    _LOCAL_COVER_SNAPSHOT_FIELDS,
    _ROOT_PATH_FIELDS,
    _UNDO_IGNORED_ITEM_FIELDS,
    MaintenanceError,
    MaintenanceHistoryRecord,
    _item_row_fields,
    _parse_evidence,
    _utc_now,
    _write_local_cover_snapshot,
)
from .progress_rekey import ProgressRekeyError, rekey_single_file_progress
from .search_index import rebuild_database_index


class MaintenanceUndoMixin:
    """Methods of MaintenanceService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        database: Any

    def list_history(
        self,
        *,
        kind: str | None = None,
        include_undone: bool = True,
        limit: int | None = None,
    ) -> list[MaintenanceHistoryRecord]:
        """Return maintenance history records for the history/undo UI.

        Records are ordered newest first (``id`` descending). ``kind`` limits
        the result to ``root_relocate`` or ``item_relink``; ``include_undone``
        can hide changes that were already undone; ``limit`` caps the number
        of rows. ``evidence`` is parsed from ``evidence_json`` (``None`` if it
        is absent or not a JSON object); malformed evidence does not hide the
        rest of the history.
        """
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
        ):
            raise MaintenanceError("The history limit must be a non-negative integer.")
        clauses: list[str] = []
        parameters: list[object] = []
        if kind is not None:
            clauses.append("kind = ?")
            parameters.append(str(kind))
        if not include_undone:
            clauses.append("undone_at IS NULL")
        sql = (
            "SELECT id, kind, target_id, evidence_json, created_at, undone_at "
            "FROM maintenance_history"
        )
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(limit)
        with self.database.connection() as connection:
            try:
                rows = connection.execute(sql, parameters).fetchall()
            except sqlite3.Error as exc:
                raise MaintenanceError(f"Could not read the maintenance history: {exc}") from exc
        return [
            MaintenanceHistoryRecord(
                id=int(row["id"]),
                kind=str(row["kind"]),
                target_id=int(row["target_id"]),
                created_at=str(row["created_at"]),
                undone_at=(str(row["undone_at"]) if row["undone_at"] is not None else None),
                evidence=_parse_evidence(row["evidence_json"]),
            )
            for row in rows
        ]

    def undo(self, history_id: int) -> None:
        """Undo one ``root_relocate`` or ``item_relink`` history row.

        Only catalog fields are restored; no file on disk is touched. The
        history row is marked with ``undone_at`` in the same transaction.
        Unknown ids, already-undone rows, rows whose target has changed since
        the recorded change (newer changes must be undone first), and undo
        attempts that would conflict with existing catalog data raise
        :class:`MaintenanceError` without changing any row. Undoing an
        ``item_relink`` restores the old item row, re-inserts the removed
        candidate row (with its original id and fields) and its fingerprint,
        then rebuilds the FTS index.
        """
        try:
            normalized_id = int(history_id)
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record does not exist.") from exc
        kind = ""
        target_id = 0
        with self.database.connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                record = connection.execute(
                    "SELECT * FROM maintenance_history WHERE id = ?", (normalized_id,)
                ).fetchone()
                if record is None:
                    raise MaintenanceError("The maintenance history record does not exist.")
                kind = str(record["kind"])
                if kind not in (_HISTORY_KIND_ROOT_RELOCATE, _HISTORY_KIND_ITEM_RELINK):
                    raise MaintenanceError(f"Undo is not supported for history kind: {kind}")
                if record["undone_at"] is not None:
                    raise MaintenanceError("This change has already been undone.")
                if kind == _HISTORY_KIND_ROOT_RELOCATE:
                    target_id = self._undo_root_relocate(connection, record)
                else:
                    target_id = self._undo_item_relink(connection, record)
                connection.execute(
                    "UPDATE maintenance_history SET undone_at = ? WHERE id = ?",
                    (_utc_now(), normalized_id),
                )
                connection.commit()
            except MaintenanceError:
                connection.rollback()
                raise
            except sqlite3.Error as exc:
                connection.rollback()
                raise MaintenanceError(f"Could not undo the maintenance history: {exc}") from exc
        if kind == _HISTORY_KIND_ROOT_RELOCATE:
            logger.info(
                "Undid root relocation history id=%s (root id=%s)", normalized_id, target_id
            )
        else:
            rebuild_database_index(self.database)
            logger.info("Undid item relink history id=%s (item id=%s)", normalized_id, target_id)

    def _undo_root_relocate(self, connection: sqlite3.Connection, record: sqlite3.Row) -> int:
        """Restore the root fields recorded in ``before_json``; return the root id."""
        try:
            before = json.loads(str(record["before_json"]))
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if not isinstance(before, dict) or any(
            not isinstance(before.get(field), str) for field in _ROOT_PATH_FIELDS
        ):
            raise MaintenanceError("The maintenance history record is corrupted.")
        try:
            after = json.loads(str(record["after_json"]))
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if not isinstance(after, dict) or any(
            not isinstance(after.get(field), str) for field in _ROOT_PATH_FIELDS
        ):
            raise MaintenanceError("The maintenance history record is corrupted.")
        try:
            root_id = int(record["target_id"])
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        row = connection.execute("SELECT * FROM library_roots WHERE id = ?", (root_id,)).fetchone()
        if row is None:
            raise MaintenanceError("The library root for this history record no longer exists.")
        if any(str(row[field]) != after[field] for field in _ROOT_PATH_FIELDS):
            raise MaintenanceError(
                "Cannot undo: this library root has changed since that relocation. "
                "Undo newer changes first."
            )
        conflict = self._find_conflict(
            connection,
            str(row["category"]),
            before["volume_serial"],
            before["relative_path"],
            exclude_root_id=root_id,
        )
        if conflict is not None:
            raise MaintenanceError(
                "Cannot undo: another library root already uses the previous folder "
                "in this category."
            )
        try:
            connection.execute(
                """
                UPDATE library_roots
                SET volume_serial = ?, volume_label = ?, relative_path = ?,
                    last_known_path = ?
                WHERE id = ?
                """,
                (
                    before["volume_serial"],
                    before["volume_label"],
                    before["relative_path"],
                    before["last_known_path"],
                    root_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise MaintenanceError(
                "Cannot undo: another library root already uses the previous folder "
                "in this category."
            ) from exc
        return root_id

    def _undo_item_relink(self, connection: sqlite3.Connection, record: sqlite3.Row) -> int:
        """Restore the item row and the removed candidate row; return the item id."""
        try:
            before = json.loads(str(record["before_json"]))
            after = json.loads(str(record["after_json"]))
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise MaintenanceError("The maintenance history record is corrupted.")
        local_cover_snapshots: dict[str, dict[str, str] | None] = {}
        for key in ("source_local_cover", "candidate_local_cover"):
            if key not in before:
                continue
            covers = before[key]
            if covers is not None and (
                not isinstance(covers, dict)
                or not set(_LOCAL_COVER_SNAPSHOT_FIELDS).issubset(covers)
                or not all(
                    isinstance(covers[field], str) and covers[field].strip()
                    for field in _LOCAL_COVER_SNAPSHOT_FIELDS
                )
            ):
                raise MaintenanceError("The maintenance history record is corrupted.")
            local_cover_snapshots[key] = covers
        before_item = before.get("item")
        candidate_item = before.get("candidate")
        after_item = after.get("item")
        if (
            not isinstance(before_item, dict)
            or not isinstance(candidate_item, dict)
            or not isinstance(after_item, dict)
            or not _BASE_ITEM_SNAPSHOT_FIELDS.issubset(before_item)
            or not _BASE_ITEM_SNAPSHOT_FIELDS.issubset(candidate_item)
            or not _BASE_ITEM_SNAPSHOT_FIELDS.issubset(after_item)
        ):
            raise MaintenanceError("The maintenance history record is corrupted.")
        try:
            target_id = int(record["target_id"])
            before_id = int(before_item["id"])
            candidate_id = int(candidate_item["id"])
            after_id = int(after_item["id"])
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if before_id != target_id or after_id != target_id or candidate_id == target_id:
            raise MaintenanceError("The maintenance history record is corrupted.")
        columns = _item_row_fields(connection)
        row = connection.execute(
            "SELECT * FROM library_items WHERE id = ?", (target_id,)
        ).fetchone()
        if row is None:
            raise MaintenanceError("The library item for this history record no longer exists.")
        if any(
            column in after_item
            and column not in _UNDO_IGNORED_ITEM_FIELDS
            and row[column] != after_item[column]
            for column in columns
        ):
            raise MaintenanceError(_ITEM_CHANGED_MESSAGE)
        existing = connection.execute(
            "SELECT 1 FROM library_items WHERE id = ?", (candidate_id,)
        ).fetchone()
        if existing is not None:
            raise MaintenanceError("Cannot undo: the original candidate item id is already in use.")
        restore_fields = [column for column in columns if column != "id" and column in before_item]
        assignments = ", ".join(f'"{column}" = ?' for column in restore_fields)
        try:
            connection.execute(
                f"UPDATE library_items SET {assignments} WHERE id = ?",
                [before_item[column] for column in restore_fields] + [target_id],
            )
        except sqlite3.IntegrityError as exc:
            raise MaintenanceError(
                "Cannot undo: the previous catalog entry conflicts with existing data."
            ) from exc
        insert_fields = [column for column in columns if column in candidate_item]
        column_sql = ", ".join(f'"{column}"' for column in insert_fields)
        placeholder_sql = ", ".join("?" for _ in insert_fields)
        try:
            connection.execute(
                f"INSERT INTO library_items ({column_sql}) VALUES ({placeholder_sql})",
                [candidate_item[column] for column in insert_fields],
            )
        except sqlite3.IntegrityError as exc:
            raise MaintenanceError(
                "Cannot undo: the original candidate entry conflicts with existing data."
            ) from exc
        if str(before_item.get("kind", "")) != "folder":
            evidence = _parse_evidence(record["evidence_json"]) or {}
            source_path = evidence.get("source_path")
            try:
                rekey_single_file_progress(
                    connection,
                    target_id,
                    new_relative_path=str(before_item["relative_path"]),
                    new_full_path=source_path if isinstance(source_path, str) else None,
                    strict=True,
                )
            except ProgressRekeyError as exc:
                raise MaintenanceError(f"Cannot undo: {exc}") from exc
        if "source_local_cover" in local_cover_snapshots:
            _write_local_cover_snapshot(
                connection, target_id, local_cover_snapshots["source_local_cover"]
            )
        if "candidate_local_cover" in local_cover_snapshots:
            _write_local_cover_snapshot(
                connection, candidate_id, local_cover_snapshots["candidate_local_cover"]
            )
        fingerprint_snapshot = before.get("candidate_fingerprint")
        if fingerprint_snapshot is not None:
            if not isinstance(fingerprint_snapshot, dict) or not set(
                _FINGERPRINT_SNAPSHOT_FIELDS
            ).issubset(fingerprint_snapshot):
                raise MaintenanceError("The maintenance history record is corrupted.")
            try:
                snapshot_item_id = int(fingerprint_snapshot["item_id"])
            except (TypeError, ValueError) as exc:
                raise MaintenanceError("The maintenance history record is corrupted.") from exc
            if snapshot_item_id != candidate_id:
                raise MaintenanceError("The maintenance history record is corrupted.")
            try:
                connection.execute(
                    """
                    INSERT INTO library_item_fingerprints (
                        item_id, algo, value, file_count, total_bytes, computed_at,
                        source_size_bytes, source_modified_ns
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        *(fingerprint_snapshot[field] for field in _FINGERPRINT_SNAPSHOT_FIELDS),
                        fingerprint_snapshot.get("source_size_bytes"),
                        fingerprint_snapshot.get("source_modified_ns"),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise MaintenanceError(
                    "Cannot undo: the original candidate fingerprint conflicts with existing data."
                ) from exc
        return target_id

    @staticmethod
    def _find_conflict(
        connection: sqlite3.Connection,
        category: str,
        serial: str,
        relative_path: str,
        *,
        exclude_root_id: int,
    ) -> sqlite3.Row | None:
        """Find another root with the same unique identity (category/serial/relative)."""
        return connection.execute(
            """
            SELECT id FROM library_roots
            WHERE category = ?
              AND volume_serial = ?
              AND relative_path = ? COLLATE NOCASE
              AND id <> ?
            """,
            (category, serial, relative_path, exclude_root_id),
        ).fetchone()


logger = logging.getLogger(__name__)
