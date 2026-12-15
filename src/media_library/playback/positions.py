"""Persistent playback positions for resuming video and voice works."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime

from ..database import Database

logger = logging.getLogger(__name__)

RESUME_MIN_SECONDS = 3.0
RESUME_NEAR_END_SECONDS = 3.0


@dataclass(frozen=True, slots=True)
class PlaybackPosition:
    item_id: int
    media_relative_path: str
    position_seconds: float
    duration_seconds: float
    updated_at: str


def is_resumable(position_seconds: float, duration_seconds: float) -> bool:
    """Resume only after a short lead-in and before the final few seconds."""
    if not math.isfinite(position_seconds) or not math.isfinite(duration_seconds):
        return False
    if duration_seconds <= 0:
        return False
    return (
        position_seconds >= RESUME_MIN_SECONDS
        and position_seconds <= duration_seconds - RESUME_NEAR_END_SECONDS
    )


class PlaybackPositions:
    """One resumable position per library item (the last played media file)."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self, item_id: int) -> PlaybackPosition | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT item_id, media_relative_path, position_seconds,
                       duration_seconds, updated_at
                FROM playback_positions WHERE item_id = ?
                """,
                (int(item_id),),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return PlaybackPosition(
            item_id=int(row["item_id"]),
            media_relative_path=str(row["media_relative_path"]),
            position_seconds=float(row["position_seconds"]),
            duration_seconds=float(row["duration_seconds"]),
            updated_at=str(row["updated_at"]),
        )

    def save(
        self,
        item_id: int,
        media_relative_path: str,
        position_seconds: float,
        duration_seconds: float,
    ) -> PlaybackPosition | None:
        path = media_relative_path.strip()
        if not path:
            raise ValueError("Playback position needs a media path")
        if not math.isfinite(position_seconds) or not math.isfinite(duration_seconds):
            raise ValueError("Playback position values must be finite")
        if duration_seconds <= 0:
            return None
        position = max(0.0, min(float(position_seconds), float(duration_seconds)))
        now = datetime.now(UTC).isoformat(timespec="seconds")
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO playback_positions (
                        item_id, media_relative_path, position_seconds,
                        duration_seconds, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(item_id) DO UPDATE SET
                        media_relative_path = excluded.media_relative_path,
                        position_seconds = excluded.position_seconds,
                        duration_seconds = excluded.duration_seconds,
                        updated_at = excluded.updated_at
                    """,
                    (int(item_id), path, position, float(duration_seconds), now),
                )
        finally:
            connection.close()
        return PlaybackPosition(
            item_id=int(item_id),
            media_relative_path=path,
            position_seconds=position,
            duration_seconds=float(duration_seconds),
            updated_at=now,
        )

    def clear(self, item_id: int) -> None:
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    "DELETE FROM playback_positions WHERE item_id = ?", (int(item_id),)
                )
        finally:
            connection.close()
