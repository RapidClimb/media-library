"""Persistent playback positions for resuming video and voice works."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from ..database import Database
from ..library.models import missing_item_predicate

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


@dataclass(frozen=True, slots=True)
class ResumablePlayback:
    """One unfinished playback position joined with its library item."""

    item_id: int
    title: str
    category: str
    media_relative_path: str
    position_seconds: float
    duration_seconds: float
    updated_at: str

    @property
    def position(self) -> float:
        """Alias for :attr:`position_seconds`."""
        return self.position_seconds

    @property
    def duration(self) -> float:
        """Alias for :attr:`duration_seconds`."""
        return self.duration_seconds

    @property
    def percent(self) -> float:
        """Progress from 0 to 100 (percent, not a 0..1 fraction)."""
        if not math.isfinite(self.duration_seconds) or self.duration_seconds <= 0:
            return 0.0
        value = self.position_seconds / self.duration_seconds * 100.0
        return max(0.0, min(100.0, value))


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

    def resumable(
        self,
        *,
        include_completed: bool = False,
        roots: Mapping[int, bool] | None = None,
    ) -> list[ResumablePlayback]:
        """List unfinished, resumable positions with their item title.

        Only items that are not marked missing (by either ``is_missing`` or
        ``missing_at``) are returned, and only
        positions within the normal resume range (>= 3s and more than 3s
        before the end). Finished items (``playback_completion``) are skipped
        unless ``include_completed`` is True, so "continue watching" never
        offers something already watched to the end.

        ``roots`` optionally maps root id -> online; when supplied, rows on
        offline roots are excluded as well. Callers holding a ``LibraryService``
        should pass ``{root.id: root.online for root in library.list_roots()}``.
        """
        connection = self.database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT p.item_id, p.media_relative_path, p.position_seconds,
                       p.duration_seconds, p.updated_at, i.root_id, i.category,
                       COALESCE(
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'manual'),
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'provider'),
                           i.title
                       ) AS display_title,
                       c.item_id AS completed_item_id
                FROM playback_positions AS p
                JOIN library_items AS i ON i.id = p.item_id
                JOIN library_roots AS active_root
                    ON active_root.id = i.root_id AND active_root.removed_at IS NULL
                LEFT JOIN playback_completion AS c ON c.item_id = p.item_id
                WHERE i.is_ignored = 0 AND NOT {missing_item_predicate("i")}
                ORDER BY p.updated_at DESC, p.item_id DESC
                """
            ).fetchall()
        finally:
            connection.close()
        entries: list[ResumablePlayback] = []
        for row in rows:
            if not include_completed and row["completed_item_id"] is not None:
                continue
            if roots is not None and not roots.get(int(row["root_id"]), False):
                continue
            position = float(row["position_seconds"])
            duration = float(row["duration_seconds"])
            if not is_resumable(position, duration):
                continue
            entries.append(
                ResumablePlayback(
                    item_id=int(row["item_id"]),
                    title=str(row["display_title"]),
                    category=str(row["category"]),
                    media_relative_path=str(row["media_relative_path"]),
                    position_seconds=position,
                    duration_seconds=duration,
                    updated_at=str(row["updated_at"]),
                )
            )
        return entries
