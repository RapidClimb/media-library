"""Reading position model, locators and SQLite store."""

from __future__ import annotations

import json
import math
import os
import posixpath
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .database import Database
from .reader_models import (
    BookContent,
)
from .text_sources import normalize_text


@dataclass(frozen=True, slots=True)
class ReadingPosition:
    """One saved reading position.

    ``path_key`` is the normalised absolute path of the opened file and keeps
    working for books opened outside the library. Rows saved from a library
    item also carry ``item_id`` and ``relative_path`` (the book's path inside
    the item). The remaining fields are joined library data filled in by
    :meth:`ReadingPositions.list_recent` only.
    """

    path_key: str
    locator: str
    percent: float
    updated_at: str
    item_id: int | None = None
    relative_path: str = ""
    title: str | None = None
    category: str | None = None
    root_id: int | None = None
    item_missing: bool = False

    @property
    def is_library_item(self) -> bool:
        return self.item_id is not None


def normalize_reading_path(path: str | Path) -> str:
    """Return the stable key for a file path: absolute, resolved, case-normalised."""
    expanded = Path(os.path.abspath(os.path.expanduser(os.fspath(path))))
    try:
        resolved = expanded.resolve(strict=False)
    except OSError:
        resolved = expanded
    return os.path.normcase(os.path.normpath(str(resolved)))


def locate_in_book(
    content: BookContent | None,
    query: str,
    absolute_offset: int | None = None,
) -> tuple[int, int] | None:
    """Map a full-text index offset to a reader ``(chapter_index, char_index)``.

    The full-text index stores offsets into ``normalize_text`` of the extracted
    source; the reader renders the raw chapter text.  The offset selects the
    chapter (and an approximate character position), then the nearest literal
    match of ``query`` in the raw chapter text wins.  When ``absolute_offset``
    is ``None`` the first query occurrence is located.  Returns ``None`` for
    comics, empty books, or a blank query with no offset.
    """
    if content is None or content.is_comic or not content.chapters:
        return None
    if content.is_empty:
        return None
    needle = query.strip()
    if not needle and absolute_offset is None:
        return None
    chapters = content.chapters
    normalized = [normalize_text(chapter.text) for chapter in chapters]
    starts: list[int] = []
    cursor = 0
    for index, text in enumerate(normalized):
        if index > 0:
            cursor += 2
        starts.append(cursor)
        cursor += len(text)
    total = cursor

    target: int | None = None
    if absolute_offset is not None:
        try:
            target = int(absolute_offset)
        except TypeError, ValueError:
            target = None
        if target is not None:
            target = max(0, min(target, total))
    if target is None and needle:
        combined = "\n\n".join(normalized)
        found = combined.casefold().find(needle.casefold())
        if found >= 0:
            target = found
    if target is None and absolute_offset is not None:
        target = 0

    if target is None:
        chapter_index = 0
        norm_position = 0
    else:
        chapter_index = len(chapters) - 1
        for index, start in enumerate(starts):
            end = start + len(normalized[index])
            if target <= end:
                chapter_index = index
                break
        norm_length = len(normalized[chapter_index])
        norm_position = max(0, min(target - starts[chapter_index], norm_length))

    raw = chapters[chapter_index].text
    norm_length = len(normalized[chapter_index])
    ratio = norm_position / norm_length if norm_length else 0.0
    approximate = max(0, min(len(raw), int(round(ratio * len(raw)))))
    folded_query = needle.casefold()
    if not folded_query:
        return chapter_index, approximate
    folded_raw = raw.casefold()
    matches: list[int] = []
    search_from = 0
    while len(matches) < 5000:
        found_at = folded_raw.find(folded_query, search_from)
        if found_at < 0:
            break
        matches.append(found_at)
        search_from = found_at + 1
    if matches:
        nearest = min(matches, key=lambda position: abs(position - approximate))
        return chapter_index, nearest
    return chapter_index, approximate


def text_locator(chapter: int, char: int) -> str:
    """Encode a chapter index and character offset as a locator string."""
    return json.dumps(
        {"kind": "text", "chapter": max(0, int(chapter)), "char": max(0, int(char))},
        separators=(",", ":"),
    )


def comic_locator(index: int, scroll_ratio: float | None = None) -> str:
    """Encode a zero-based comic page index as a locator string.

    Webtoon positions also store a clamped vertical scroll ratio; paged
    positions keep the original two-key payload for compatibility.
    """
    payload: dict[str, object] = {"kind": "comic", "index": max(0, int(index))}
    if scroll_ratio is not None:
        try:
            ratio = float(scroll_ratio)
        except TypeError, ValueError, OverflowError:
            ratio = 0.0
        if not math.isfinite(ratio):
            ratio = 0.0
        payload["scroll_ratio"] = max(0.0, min(1.0, ratio))
    return json.dumps(payload, separators=(",", ":"))


def pdf_locator(page: int, scroll_ratio: float = 0.0) -> str:
    """Encode a zero-based PDF page index and vertical scroll ratio."""
    try:
        ratio = float(scroll_ratio)
    except TypeError, ValueError, OverflowError:
        ratio = 0.0
    if not math.isfinite(ratio):
        ratio = 0.0
    return json.dumps(
        {
            "kind": "pdf",
            "page": max(0, int(page)),
            "ratio": max(0.0, min(1.0, ratio)),
        },
        separators=(",", ":"),
    )


def _validate_position(locator: str, percent: float) -> float:
    if not isinstance(locator, str) or not locator.strip():
        raise ValueError("Reading position needs a non-empty locator")
    if isinstance(percent, bool) or not isinstance(percent, (int, float)):
        raise ValueError("Reading position percent must be a finite number")
    try:
        numeric = float(percent)
    except OverflowError:
        raise ValueError("Reading position percent must be a finite number") from None
    if not math.isfinite(numeric):
        raise ValueError("Reading position percent must be a finite number")
    return max(0.0, min(100.0, numeric))


def _position_from_row(row: sqlite3.Row) -> ReadingPosition:
    item_id = row["item_id"]
    return ReadingPosition(
        path_key=str(row["path_key"]),
        locator=str(row["locator"]),
        percent=float(row["percent"]),
        updated_at=str(row["updated_at"]),
        item_id=int(item_id) if item_id is not None else None,
        relative_path=str(row["relative_path"] or ""),
    )


class ReadingPositions:
    """Reading positions: one per absolute path, optionally tied to a library item.

    A row is identified by ``path_key`` (the normalised absolute file path).
    When the book was opened from a library item the row additionally stores
    ``item_id`` and ``relative_path``; lookups by that pair survive a library
    root moving to another drive or folder.
    """

    def __init__(self, database: Database) -> None:
        self.database = database

    # ------------------------------------------------------------------ reads
    def get(self, path: str | Path) -> ReadingPosition | None:
        key = normalize_reading_path(path)
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT path_key, locator, percent, updated_at, item_id, relative_path
                FROM reading_positions WHERE path_key = ?
                """,
                (key,),
            ).fetchone()
        finally:
            connection.close()
        return _position_from_row(row) if row is not None else None

    def get_for_item(self, item_id: int, relative_path: str) -> ReadingPosition | None:
        """Return the position saved for a library item's book, if any."""
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return None
        if not isinstance(relative_path, str) or not relative_path:
            return None
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT path_key, locator, percent, updated_at, item_id, relative_path
                FROM reading_positions WHERE item_id = ? AND relative_path = ?
                """,
                (item_id, relative_path),
            ).fetchone()
        finally:
            connection.close()
        return _position_from_row(row) if row is not None else None

    # ------------------------------------------------------------------ writes
    def save(self, path: str | Path, locator: str, percent: float = 0.0) -> ReadingPosition:
        """Save a position keyed by absolute path (books opened outside the library)."""
        key = normalize_reading_path(path)
        value = _validate_position(locator, percent)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO reading_positions (path_key, locator, percent, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        locator = excluded.locator,
                        percent = excluded.percent,
                        updated_at = excluded.updated_at
                    """,
                    (key, locator, value, now),
                )
            row = connection.execute(
                "SELECT item_id, relative_path FROM reading_positions WHERE path_key = ?",
                (key,),
            ).fetchone()
        finally:
            connection.close()
        item_id = row["item_id"] if row is not None else None
        return ReadingPosition(
            path_key=key,
            locator=locator,
            percent=value,
            updated_at=now,
            item_id=int(item_id) if item_id is not None else None,
            relative_path=str(row["relative_path"] or "") if row is not None else "",
        )

    def save_for_item(
        self,
        item_id: int,
        relative_path: str,
        path: str | Path,
        locator: str,
        percent: float = 0.0,
    ) -> ReadingPosition:
        """Save a position tied to a library item and its book path.

        A legacy standalone row for the same absolute path is adopted in
        place; when the root moved since the last save, the stale absolute
        path row for this ``(item_id, relative_path)`` pair is replaced.
        """
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            raise ValueError("Reading position needs a library item id")
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise ValueError("Reading position needs a non-empty relative path")
        key = normalize_reading_path(path)
        value = _validate_position(locator, percent)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    DELETE FROM reading_positions
                    WHERE item_id = ? AND relative_path = ? AND path_key <> ?
                    """,
                    (item_id, relative_path, key),
                )
                connection.execute(
                    """
                    INSERT INTO reading_positions
                        (path_key, item_id, relative_path, locator, percent, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        item_id = excluded.item_id,
                        relative_path = excluded.relative_path,
                        locator = excluded.locator,
                        percent = excluded.percent,
                        updated_at = excluded.updated_at
                    """,
                    (key, item_id, relative_path, locator, value, now),
                )
        finally:
            connection.close()
        return ReadingPosition(
            path_key=key,
            locator=locator,
            percent=value,
            updated_at=now,
            item_id=item_id,
            relative_path=relative_path,
        )

    def clear(self, path: str | Path) -> None:
        key = normalize_reading_path(path)
        connection = self.database.connect()
        try:
            with connection:
                connection.execute("DELETE FROM reading_positions WHERE path_key = ?", (key,))
        finally:
            connection.close()

    def clear_for_item(self, item_id: int, relative_path: str) -> None:
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    "DELETE FROM reading_positions WHERE item_id = ? AND relative_path = ?",
                    (item_id, relative_path),
                )
        finally:
            connection.close()

    # ------------------------------------------------------------------ listing
    def list_recent(self, limit: int | None = 20) -> list[ReadingPosition]:
        """Most recently updated positions first, joined with their library item.

        Item-linked rows get ``title`` (the item's effective title, plus the
        book file name for folder items), ``category``, ``root_id`` and
        ``item_missing`` so the "continue reading" UI can list them without
        another lookup. Standalone rows keep ``item_id`` ``None``. Passing
        ``limit=None`` returns every saved position (the full continue-reading
        list); the default keeps the historical 20-row window.
        """
        connection = self.database.connect()
        try:
            query = """
                SELECT p.path_key, p.locator, p.percent, p.updated_at,
                       p.item_id, p.relative_path,
                       i.kind AS item_kind,
                       i.name AS item_name,
                       i.category AS item_category,
                       i.root_id AS item_root_id,
                       (i.id IS NOT NULL) AS has_item,
                       (i.is_missing = 1 OR i.missing_at IS NOT NULL) AS item_missing,
                       COALESCE(
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'manual'),
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'local'),
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'provider'),
                           i.title
                       ) AS display_title
                FROM reading_positions AS p
                LEFT JOIN library_items AS i ON i.id = p.item_id
                LEFT JOIN library_roots AS item_root
                    ON item_root.id = i.root_id AND item_root.removed_at IS NULL
                WHERE p.item_id IS NULL OR item_root.id IS NOT NULL
                ORDER BY p.updated_at DESC, p.path_key ASC
            """
            params: tuple[object, ...] = ()
            if limit is not None:
                query += " LIMIT ?"
                params = (max(1, int(limit)),)
            rows = connection.execute(query, params).fetchall()
        finally:
            connection.close()
        positions: list[ReadingPosition] = []
        for row in rows:
            position = _position_from_row(row)
            if not row["has_item"]:
                positions.append(position)
                continue
            item_title = str(row["display_title"] or row["item_name"] or "")
            if row["item_kind"] == "folder":
                book_stem = posixpath.splitext(str(row["relative_path"]))[0]
                if book_stem:
                    item_title = f"{item_title} / {book_stem}" if item_title else book_stem
            positions.append(
                ReadingPosition(
                    path_key=position.path_key,
                    locator=position.locator,
                    percent=position.percent,
                    updated_at=position.updated_at,
                    item_id=position.item_id,
                    relative_path=position.relative_path,
                    title=item_title or None,
                    category=str(row["item_category"]) if row["item_category"] else None,
                    root_id=int(row["item_root_id"]) if row["item_root_id"] is not None else None,
                    item_missing=bool(row["item_missing"]),
                )
            )
        return positions


def find_reading_position(database: Database, path: str | Path) -> ReadingPosition | None:
    """Convenience wrapper around :meth:`ReadingPositions.get`."""
    return ReadingPositions(database).get(path)


def save_reading_position(
    database: Database,
    path: str | Path,
    locator: str,
    percent: float = 0.0,
) -> ReadingPosition:
    """Convenience wrapper around :meth:`ReadingPositions.save`."""
    return ReadingPositions(database).save(path, locator, percent)
