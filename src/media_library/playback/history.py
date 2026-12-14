"""Persistent media playback sessions and item-level play statistics."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from ..database import Database

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.isoformat(timespec="microseconds")


@dataclass(frozen=True, slots=True)
class PlaybackStats:
    last_played_at: str | None = None
    total_seconds: float = 0.0
    session_count: int = 0


class PlaybackHistory:
    """Stores completed playback sessions and aggregates per-item statistics."""

    def __init__(self, database: Database) -> None:
        self.database = database

    @contextmanager
    def _connection(self):
        connection = self.database.connect()
        try:
            yield connection
        finally:
            connection.close()

    def record_session(
        self,
        item_id: int,
        started_at: str,
        ended_at: str,
        duration_seconds: float,
    ) -> int:
        duration = float(duration_seconds)
        if not math.isfinite(duration) or duration < 0:
            raise ValueError("Playback duration must be a finite non-negative number.")
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?)
                """,
                (item_id, started_at, ended_at, duration),
            )
            connection.commit()
            session_id = int(cursor.lastrowid)
        logger.info(
            "Recorded playback session id=%s item=%s duration=%.3fs",
            session_id,
            item_id,
            duration,
        )
        return session_id

    def stats(self, item_id: int) -> PlaybackStats:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT MAX(started_at) AS last_played_at,
                       COALESCE(SUM(duration_seconds), 0.0) AS total_seconds,
                       COUNT(*) AS session_count
                FROM playback_sessions
                WHERE item_id = ?
                """,
                (item_id,),
            ).fetchone()
        if row is None or int(row["session_count"] or 0) == 0:
            return PlaybackStats()
        return PlaybackStats(
            last_played_at=row["last_played_at"],
            total_seconds=float(row["total_seconds"] or 0.0),
            session_count=int(row["session_count"] or 0),
        )

    def stats_for_items(self, item_ids: list[int] | tuple[int, ...]) -> dict[int, PlaybackStats]:
        unique_ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not unique_ids:
            return {}
        placeholders = ",".join("?" for _ in unique_ids)
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT item_id, MAX(started_at) AS last_played_at,
                       COALESCE(SUM(duration_seconds), 0.0) AS total_seconds,
                       COUNT(*) AS session_count
                FROM playback_sessions
                WHERE item_id IN ({placeholders})
                GROUP BY item_id
                """,
                unique_ids,
            ).fetchall()
        result = {item_id: PlaybackStats() for item_id in unique_ids}
        for row in rows:
            result[int(row["item_id"])] = PlaybackStats(
                last_played_at=row["last_played_at"],
                total_seconds=float(row["total_seconds"] or 0.0),
                session_count=int(row["session_count"] or 0),
            )
        return result


class PlaybackSessionTracker:
    """Measure one playback session with a monotonic clock and persist it."""

    def __init__(
        self,
        history: PlaybackHistory,
        item_id: int,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        utc_now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.history = history
        self.item_id = item_id
        self._monotonic = monotonic
        self._utc_now = utc_now
        self._started_at: str | None = None
        self._started_monotonic: float | None = None

    @property
    def active(self) -> bool:
        return self._started_monotonic is not None

    def start(self) -> None:
        """Start a new session, persisting any session that was still active."""
        if self.active:
            self.finish()
        self._started_at = _iso_utc(self._utc_now())
        self._started_monotonic = self._monotonic()

    def elapsed(self) -> float:
        if not self.active or self._started_monotonic is None:
            return 0.0
        return max(0.0, self._monotonic() - self._started_monotonic)

    def finish(self) -> float | None:
        """End the active session and return its wall-clock duration in seconds."""
        if not self.active or self._started_monotonic is None or self._started_at is None:
            return None
        duration = max(0.0, self._monotonic() - self._started_monotonic)
        ended_at = _iso_utc(self._utc_now())
        started_at = self._started_at
        self._started_monotonic = None
        self._started_at = None
        self.history.record_session(self.item_id, started_at, ended_at, duration)
        return duration

    def reset(self) -> None:
        """Drop the active measurement without recording it."""
        self._started_monotonic = None
        self._started_at = None
