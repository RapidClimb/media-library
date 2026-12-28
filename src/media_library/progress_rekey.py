"""Rekey saved playback and reading positions after a single-file item moves."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .reader_positions import normalize_reading_path

logger = logging.getLogger(__name__)


class ProgressRekeyError(RuntimeError):
    """Raised when strict rekeying would overwrite or duplicate saved progress."""


@dataclass(frozen=True, slots=True)
class ProgressRekeyResult:
    """Summary of rows touched by :func:`rekey_single_file_progress`."""

    playback_updated: int = 0
    reading_updated: int = 0
    path_key_updated: int = 0
    warnings: tuple[str, ...] = ()


def _path_key_in_use(connection: sqlite3.Connection, candidate_key: str, current_key: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM reading_positions WHERE path_key = ? AND path_key <> ?",
        (candidate_key, current_key),
    ).fetchone()
    return row is not None


def rekey_single_file_progress(
    connection: sqlite3.Connection,
    item_id: int,
    *,
    new_relative_path: str,
    new_full_path: str | Path | None = None,
    strict: bool = False,
) -> ProgressRekeyResult:
    """Align item-bound saved paths with a single-file item's new location.

    Playback timing and reading locator/percent/timestamp values are left
    untouched. Folder items must not call this helper because their internal
    media paths are independent of the folder item's own top-level path.

    With ``strict=True`` (relink/undo), any would-be collision raises
    :class:`ProgressRekeyError` so the caller's transaction rolls back. With
    ``strict=False`` (routine scan), conflicting reading rows are left intact
    and reported through warnings/logging instead of being overwritten.
    """
    target_relative = str(new_relative_path)
    if not target_relative.strip():
        raise ProgressRekeyError("A new relative path is required to rekey progress.")

    playback_cursor = connection.execute(
        "UPDATE playback_positions SET media_relative_path = ? "
        "WHERE item_id = ? AND media_relative_path <> ?",
        (target_relative, int(item_id), target_relative),
    )
    playback_updated = max(0, int(playback_cursor.rowcount or 0))

    rows = connection.execute(
        "SELECT path_key, relative_path FROM reading_positions WHERE item_id = ?",
        (int(item_id),),
    ).fetchall()
    targets = [row for row in rows if str(row["relative_path"]) == target_relative]
    sources = [row for row in rows if str(row["relative_path"]) != target_relative]
    warnings: list[str] = []

    def conflict(message: str) -> ProgressRekeyResult:
        if strict:
            raise ProgressRekeyError(message)
        logger.warning("%s item_id=%s", message, int(item_id))
        warnings.append(message)
        return ProgressRekeyResult(
            playback_updated=playback_updated,
            warnings=tuple(warnings),
        )

    if sources:
        if targets or len(sources) > 1:
            return conflict(
                "Reading progress conflict while moving a single-file item path; left unchanged."
            )
        source = sources[0]
        source_key = str(source["path_key"])
        next_key = source_key
        if new_full_path is not None:
            candidate_key = normalize_reading_path(new_full_path)
            if candidate_key != source_key:
                if _path_key_in_use(connection, candidate_key, source_key):
                    return conflict(
                        "Reading progress path key conflict while moving a single-file item path."
                    )
                next_key = candidate_key
        try:
            connection.execute(
                "UPDATE reading_positions SET path_key = ?, relative_path = ? WHERE path_key = ?",
                (next_key, target_relative, source_key),
            )
        except sqlite3.IntegrityError:
            return conflict("Reading progress conflict while moving a single-file item path.")
        return ProgressRekeyResult(
            playback_updated=playback_updated,
            reading_updated=1,
            path_key_updated=1 if next_key != source_key else 0,
            warnings=tuple(warnings),
        )

    if len(targets) == 1:
        target = targets[0]
        source_key = str(target["path_key"])
        if new_full_path is None:
            return ProgressRekeyResult(playback_updated=playback_updated)
        candidate_key = normalize_reading_path(new_full_path)
        if candidate_key == source_key:
            return ProgressRekeyResult(playback_updated=playback_updated)
        if _path_key_in_use(connection, candidate_key, source_key):
            return conflict(
                "Reading progress path key conflict while moving a single-file item path."
            )
        try:
            connection.execute(
                "UPDATE reading_positions SET path_key = ? WHERE path_key = ?",
                (candidate_key, source_key),
            )
        except sqlite3.IntegrityError:
            return conflict(
                "Reading progress path key conflict while moving a single-file item path."
            )
        return ProgressRekeyResult(
            playback_updated=playback_updated,
            path_key_updated=1,
            warnings=tuple(warnings),
        )

    return ProgressRekeyResult(playback_updated=playback_updated, warnings=tuple(warnings))
