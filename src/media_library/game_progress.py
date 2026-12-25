"""Game completion / play-status records backed by ``game_progress``.

The table is created by schema v25. Each game item stores at most one status
from :data:`GAME_PROGRESS_STATUSES`; removing the status deletes the row. The
service mirrors :class:`media_library.playback.completion.PlaybackCompletion`
so a status change can be captured as a before/after snapshot, undone in the
current session, and rejected when the domain changed after the snapshot.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from .database import Database

# Display / validation order follows the work-item specification.
GAME_PROGRESS_STATUSES: tuple[str, ...] = (
    "in_progress",
    "cleared",
    "completed",
    "dropped",
    "planned",
)
# Catalog sort order: planned -> active -> cleared -> completed -> dropped.
GAME_PROGRESS_SORT_ORDER: tuple[str, ...] = (
    "planned",
    "in_progress",
    "cleared",
    "completed",
    "dropped",
)
GAME_PROGRESS_SORT_RANK: dict[str, int] = {
    status: index + 1 for index, status in enumerate(GAME_PROGRESS_SORT_ORDER)
}
FILTER_GAME_STATUSES: tuple[str, ...] = ("all", "unset", *GAME_PROGRESS_STATUSES)


class GameProgressError(RuntimeError):
    """A user-facing game progress update failed validation."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class GameProgressRecord:
    """One row of ``game_progress``."""

    item_id: int
    status: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class GameProgressMutationResult:
    """Before/after snapshot for one status change, used by session undo."""

    action: str
    item_ids: tuple[int, ...]
    success_count: int
    skipped_count: int
    before: tuple[GameProgressRecord, ...]
    after: tuple[GameProgressRecord, ...]
    revision: int


class GameProgressService:
    """Stores one play status per game item (deleting the row clears it)."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._revision = 0

    @property
    def revision(self) -> int:
        """Monotonic write revision used to reject stale session undo tokens."""
        return self._revision

    def get(self, item_id: int) -> GameProgressRecord | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT item_id, status, updated_at FROM game_progress WHERE item_id = ?",
                (int(item_id),),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None

    def status_for(self, item_id: int) -> str | None:
        record = self.get(item_id)
        return record.status if record is not None else None

    @staticmethod
    def _rows(
        connection: sqlite3.Connection, item_ids: Iterable[int]
    ) -> tuple[GameProgressRecord, ...]:
        ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not ids:
            return ()
        placeholders = ", ".join("?" for _ in ids)
        rows = connection.execute(
            f"""
            SELECT item_id, status, updated_at FROM game_progress
            WHERE item_id IN ({placeholders}) ORDER BY item_id
            """,
            ids,
        ).fetchall()
        return tuple(_record_from_row(row) for row in rows)

    def set_status(self, item_id: int, status: str | None) -> GameProgressMutationResult:
        """Set or clear one game's status with a before/after snapshot."""
        item_id = int(item_id)
        if status is not None and status not in GAME_PROGRESS_STATUSES:
            raise GameProgressError("invalid_status")
        action = "set" if status is not None else "clear"
        connection = self.database.connect()
        try:
            try:
                connection.execute("BEGIN IMMEDIATE")
                item_row = connection.execute(
                    "SELECT category FROM library_items WHERE id = ?", (item_id,)
                ).fetchone()
                if item_row is None:
                    raise GameProgressError("item_missing")
                if str(item_row["category"]) != "games":
                    raise GameProgressError("not_game")
                before = self._rows(connection, (item_id,))
                existing = before[0] if before else None
                success = 0
                if status is None:
                    if existing is not None:
                        connection.execute(
                            "DELETE FROM game_progress WHERE item_id = ?", (item_id,)
                        )
                        success = 1
                elif existing is None or existing.status != status:
                    now = _utc_now()
                    connection.execute(
                        """
                        INSERT INTO game_progress (item_id, status, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(item_id) DO UPDATE SET
                            status = excluded.status,
                            updated_at = excluded.updated_at
                        """,
                        (item_id, status, now),
                    )
                    success = 1
                after = self._rows(connection, (item_id,))
                connection.commit()
            except GameProgressError:
                connection.rollback()
                raise
            except sqlite3.Error:
                connection.rollback()
                raise
        finally:
            connection.close()
        if success:
            self._revision += 1
        return GameProgressMutationResult(
            action=action,
            item_ids=(item_id,),
            success_count=success,
            skipped_count=0 if success else 1,
            before=before,
            after=after,
            revision=self._revision,
        )

    def progress_conflict(self, result: GameProgressMutationResult) -> str:
        """Return an undo conflict key, or '' when the captured after-state still holds."""
        connection = self.database.connect()
        try:
            items = list(result.item_ids)
            if items:
                placeholders = ", ".join("?" for _ in items)
                found = {
                    int(row["id"])
                    for row in connection.execute(
                        f"SELECT id FROM library_items WHERE id IN ({placeholders})", items
                    ).fetchall()
                }
                if any(item_id not in found for item_id in items):
                    return "undo.error.item_missing"
            current = self._rows(connection, items)
        finally:
            connection.close()
        if current != result.after or self._revision != result.revision:
            return "undo.error.changed"
        return ""

    def restore_progress_snapshot(self, result: GameProgressMutationResult) -> bool:
        """Restore exact progress rows if nothing in this domain changed."""
        if self.progress_conflict(result):
            return False
        ids = list(result.item_ids)
        if not ids:
            return False
        connection = self.database.connect()
        try:
            try:
                connection.execute("BEGIN IMMEDIATE")
                current = self._rows(connection, ids)
                if current != result.after or self._revision != result.revision:
                    connection.rollback()
                    return False
                placeholders = ", ".join("?" for _ in ids)
                connection.execute(
                    f"DELETE FROM game_progress WHERE item_id IN ({placeholders})", ids
                )
                for record in result.before:
                    connection.execute(
                        """
                        INSERT INTO game_progress (item_id, status, updated_at)
                        VALUES (?, ?, ?)
                        """,
                        (record.item_id, record.status, record.updated_at),
                    )
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                return False
        finally:
            connection.close()
        self._revision += 1
        return True


def _record_from_row(row: sqlite3.Row) -> GameProgressRecord:
    return GameProgressRecord(
        item_id=int(row["item_id"]),
        status=str(row["status"]),
        updated_at=str(row["updated_at"]),
    )
