"""Persistent "watched to the end" state for playback items.

A playback item counts as finished when the player reaches the end of the
media or reports at least ``COMPLETION_RATIO`` (95%) of its duration. The
state lives in its own table so clearing the resume point never loses the
fact that the item was finished. Completion is sticky: replaying an item or
saving a new resume position does not clear it; only an explicit
:meth:`PlaybackCompletion.clear_completed` call does.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from ..database import Database

COMPLETION_RATIO = 0.95

_EPSILON = 1e-9


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def is_completed_position(position_seconds: float, duration_seconds: float) -> bool:
    """Return True when playback reached the completion threshold (95%)."""
    try:
        position = float(position_seconds)
        duration = float(duration_seconds)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(position) or not math.isfinite(duration):
        return False
    if duration <= 0 or position <= 0:
        return False
    return position + _EPSILON >= duration * COMPLETION_RATIO


@dataclass(frozen=True, slots=True)
class CompletedPlayback:
    """One row of ``playback_completion``."""

    item_id: int
    completed_at: str
    updated_at: str


class PlaybackCompletion:
    """Stores finished state per library item (one row per item)."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self, item_id: int) -> CompletedPlayback | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT item_id, completed_at, updated_at
                FROM playback_completion WHERE item_id = ?
                """,
                (int(item_id),),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return CompletedPlayback(
            item_id=int(row["item_id"]),
            completed_at=str(row["completed_at"]),
            updated_at=str(row["updated_at"]),
        )

    def is_completed(self, item_id: int) -> bool:
        return self.get(item_id) is not None

    def mark_completed(self, item_id: int) -> CompletedPlayback:
        """Mark an item finished; repeated calls keep the first completion time."""
        now = _utc_now()
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO playback_completion (item_id, completed_at, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(item_id) DO UPDATE SET
                        updated_at = excluded.updated_at
                    """,
                    (int(item_id), now, now),
                )
        finally:
            connection.close()
        record = self.get(item_id)
        if record is None:  # pragma: no cover - defensive, the insert just committed
            raise sqlite3.DatabaseError("playback completion was not stored")
        return record

    def clear_completed(self, item_id: int) -> bool:
        """Remove the finished state; return whether a row was removed."""
        connection = self.database.connect()
        try:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM playback_completion WHERE item_id = ?", (int(item_id),)
                )
        finally:
            connection.close()
        return cursor.rowcount > 0

    def completed_item_ids(self, item_ids: Iterable[int] | None = None) -> set[int]:
        """Return the finished item ids, optionally restricted to ``item_ids``."""
        connection = self.database.connect()
        try:
            if item_ids is None:
                rows = connection.execute("SELECT item_id FROM playback_completion").fetchall()
            else:
                selected = list(dict.fromkeys(int(item_id) for item_id in item_ids))
                if not selected:
                    return set()
                placeholders = ", ".join("?" for _ in selected)
                rows = connection.execute(
                    f"SELECT item_id FROM playback_completion WHERE item_id IN ({placeholders})",
                    selected,
                ).fetchall()
        finally:
            connection.close()
        return {int(row["item_id"]) for row in rows}

    def count(self) -> int:
        connection = self.database.connect()
        try:
            row = connection.execute("SELECT COUNT(*) AS count FROM playback_completion").fetchone()
        finally:
            connection.close()
        return int(row["count"]) if row is not None else 0
