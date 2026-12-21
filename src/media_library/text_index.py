"""Rebuildable full-text index for TXT/EPUB bodies, subtitles, LRC and NFO.

The normalized catalog stays in ``library_items``.  This service owns only the
cache tables introduced in schema v22: ``text_sources`` stores one bounded
status row per discovered text source, and ``library_text_search`` holds its
overlapping FTS5 trigram chunks.  Work can be cancelled cooperatively between
sources; every completed source is committed independently.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .database import Database, escape_like
from .library.models import IGNORED_NAMES, LibraryItem
from .search_index import match_query
from .text_sources import (
    MAX_SOURCES_PER_ITEM,
    SourceTooLarge,
    SourceUnsupported,
    chunk_text_with_offsets,
    extract_source,
    is_book_source,
    normalize_text,
    source_kind_for,
)

if TYPE_CHECKING:
    from .library.service import LibraryService

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, str], None]
CancelCallback = Callable[[], bool]

_TERMINAL_STATUSES = frozenset({"indexed", "empty", "too_large", "unsupported", "error"})


@dataclass(frozen=True, slots=True)
class TextIndexStats:
    total: int
    indexed: int
    skipped: int
    chunks: int
    last_indexed_at: str | None


class TextSearchCancelled(Exception):
    """Raised by :meth:`FullTextIndex.search_hits` when a scan is cancelled."""


@dataclass(frozen=True, slots=True)
class TextIndexReport:
    discovered: int = 0
    indexed: int = 0
    unchanged: int = 0
    skipped: int = 0
    removed: int = 0
    chunks: int = 0
    cancelled: bool = False


@dataclass(frozen=True, slots=True)
class TextHit:
    item_id: int
    source_kind: str
    relative_path: str
    chunk_index: int
    snippet: str
    chunk_offset: int = 0
    match_offset: int = 0


@dataclass(frozen=True, slots=True)
class _Candidate:
    item_id: int
    path: Path
    relative_path: str
    source_kind: str
    file_size: int
    modified_ns: int


@dataclass(frozen=True, slots=True)
class _ExistingSource:
    id: int
    item_id: int
    relative_path: str
    source_kind: str
    file_size: int
    modified_ns: int
    status: str
    chunk_offsets_json: str = ""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _is_ignored_entry(name: str) -> bool:
    """Skip dotfiles and OS metadata, but keep sidecar subtitles/lyrics."""
    return name.startswith(".") or name.casefold() in IGNORED_NAMES


def _snippet(text: str, query: str, *, radius: int = 44) -> str:
    clean = " ".join(text.split())
    if not clean:
        return ""
    folded = clean.casefold()
    tokens = query.split()
    best_position: int | None = None
    best_token = ""
    for token in tokens:
        position = folded.find(token.casefold())
        if position >= 0 and (best_position is None or position < best_position):
            best_position = position
            best_token = token
    if best_position is None:
        clipped = clean[: radius * 2]
        return clipped + ("…" if len(clean) > len(clipped) else "")
    start = max(0, best_position - radius)
    end = min(len(clean), best_position + len(best_token) + radius)
    body = clean[start:end].strip()
    return ("…" if start > 0 else "") + body + ("…" if end < len(clean) else "")


class FullTextIndex:
    """Discovers and indexes bounded text sources for catalog items."""

    def __init__(self, database: Database, library: LibraryService) -> None:
        self.database = database
        self.library = library

    # ------------------------------------------------------------------ discovery
    def _discover_item(self, item: LibraryItem) -> list[_Candidate] | None:
        """Return candidates for one available item, or ``None`` to preserve cache."""
        if item.availability != "available":
            return None
        base = Path(item.full_path)
        if item.kind != "folder":
            if not base.is_file():
                return None
            kind = source_kind_for(item.name)
            if kind is None or (item.category == "games" and is_book_source(item.name)):
                return []
            try:
                stat = base.stat()
            except OSError:
                return None
            return [
                _Candidate(
                    item_id=item.id,
                    path=base,
                    relative_path=item.name,
                    source_kind=kind,
                    file_size=int(stat.st_size),
                    modified_ns=int(stat.st_mtime_ns),
                )
            ]
        if not base.is_dir():
            return None
        found: list[tuple[str, Path, str]] = []
        for directory, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(name for name in dirnames if not _is_ignored_entry(name))
            directory_path = Path(directory)
            for filename in sorted(filenames):
                if _is_ignored_entry(filename):
                    continue
                full = directory_path / filename
                try:
                    relative = full.relative_to(base).as_posix()
                except ValueError:
                    continue
                kind = source_kind_for(relative)
                if kind is None:
                    continue
                if item.category == "games" and is_book_source(relative):
                    continue
                found.append((relative, full, kind))
        found.sort(key=lambda entry: entry[0].casefold())
        candidates: list[_Candidate] = []
        for relative, full, kind in found[:MAX_SOURCES_PER_ITEM]:
            try:
                stat = full.stat()
            except OSError:
                continue
            if not full.is_file():
                continue
            candidates.append(
                _Candidate(
                    item_id=item.id,
                    path=full,
                    relative_path=relative,
                    source_kind=kind,
                    file_size=int(stat.st_size),
                    modified_ns=int(stat.st_mtime_ns),
                )
            )
        return candidates

    @staticmethod
    def _existing_sources(connection: sqlite3.Connection) -> dict[tuple[int, str], _ExistingSource]:
        rows = connection.execute(
            """
            SELECT id, item_id, relative_path, source_kind, file_size, modified_ns, status,
                   chunk_offsets_json
            FROM text_sources
            """
        ).fetchall()
        result: dict[tuple[int, str], _ExistingSource] = {}
        for row in rows:
            record = _ExistingSource(
                id=int(row["id"]),
                item_id=int(row["item_id"]),
                relative_path=str(row["relative_path"]),
                source_kind=str(row["source_kind"]),
                file_size=int(row["file_size"]),
                modified_ns=int(row["modified_ns"]),
                status=str(row["status"]),
                chunk_offsets_json=str(row["chunk_offsets_json"] or ""),
            )
            result[(record.item_id, record.relative_path)] = record
        return result

    @staticmethod
    def _delete_orphan_chunks(connection: sqlite3.Connection) -> None:
        while True:
            rows = connection.execute(
                """
                SELECT rowid FROM library_text_search
                WHERE source_id NOT IN (SELECT id FROM text_sources)
                LIMIT 2000
                """
            ).fetchall()
            if not rows:
                return
            rowids = [int(row[0]) for row in rows]
            placeholders = ", ".join("?" for _ in rowids)
            connection.execute(
                f"DELETE FROM library_text_search WHERE rowid IN ({placeholders})", rowids
            )
            connection.commit()

    @staticmethod
    def _store_source(
        connection: sqlite3.Connection,
        candidate: _Candidate,
        existing_id: int | None,
        *,
        status: str,
        detail: str,
        chunks: list[str],
        now: str,
        chunk_offsets: list[int] | None = None,
    ) -> int:
        offsets_json = json.dumps(list(chunk_offsets or []))
        if existing_id is None:
            cursor = connection.execute(
                """
                INSERT INTO text_sources (
                    item_id, relative_path, source_kind, file_size, modified_ns,
                    status, detail, chunk_count, indexed_at, chunk_offsets_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate.item_id,
                    candidate.relative_path,
                    candidate.source_kind,
                    candidate.file_size,
                    candidate.modified_ns,
                    status,
                    detail,
                    len(chunks),
                    now,
                    offsets_json,
                ),
            )
            source_id = int(cursor.lastrowid or 0)
        else:
            source_id = int(existing_id)
            connection.execute("DELETE FROM library_text_search WHERE source_id = ?", (source_id,))
            connection.execute(
                """
                UPDATE text_sources
                SET source_kind = ?, file_size = ?, modified_ns = ?, status = ?,
                    detail = ?, chunk_count = ?, indexed_at = ?, chunk_offsets_json = ?
                WHERE id = ?
                """,
                (
                    candidate.source_kind,
                    candidate.file_size,
                    candidate.modified_ns,
                    status,
                    detail,
                    len(chunks),
                    now,
                    offsets_json,
                    source_id,
                ),
            )
        if chunks:
            connection.executemany(
                """
                INSERT INTO library_text_search (
                    source_id, item_id, source_kind, relative_path, chunk_index, text
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        source_id,
                        candidate.item_id,
                        candidate.source_kind,
                        candidate.relative_path,
                        index,
                        chunk,
                    )
                    for index, chunk in enumerate(chunks)
                ],
            )
        return source_id

    # ------------------------------------------------------------------ refresh
    def refresh(
        self,
        *,
        force: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelCallback | None = None,
    ) -> TextIndexReport:
        """Incrementally index changed sources; return a truthful report."""

        def report(done: int, total: int, message: str = "") -> None:
            if progress is not None:
                progress(done, total, message)

        def cancelled() -> bool:
            return bool(cancel is not None and cancel())

        items = self.library.list_items(None, include_mixed_hidden=True)
        connection = self.database.connect()
        try:
            self._delete_orphan_chunks(connection)
            existing = self._existing_sources(connection)
            candidates: list[_Candidate] = []
            expected_keys: set[tuple[int, str]] = set()
            preserved_items: set[int] = set()
            total_items = len(items)
            for index, item in enumerate(items):
                if cancelled():
                    return TextIndexReport(cancelled=True)
                discovered = self._discover_item(item)
                if discovered is None:
                    preserved_items.add(item.id)
                    for key in existing:
                        if key[0] == item.id:
                            expected_keys.add(key)
                else:
                    for candidate in discovered:
                        candidates.append(candidate)
                        expected_keys.add((candidate.item_id, candidate.relative_path))
                report(index + 1, total_items, item.effective_title)

            removed = 0
            stale_rows = [
                record
                for key, record in existing.items()
                if key not in expected_keys and record.item_id not in preserved_items
            ]
            if stale_rows:
                try:
                    for record in stale_rows:
                        connection.execute(
                            "DELETE FROM library_text_search WHERE source_id = ?", (record.id,)
                        )
                        connection.execute("DELETE FROM text_sources WHERE id = ?", (record.id,))
                    connection.commit()
                    removed = len(stale_rows)
                except sqlite3.Error:
                    connection.rollback()
                    logger.exception("Could not prune stale full-text sources")
                    removed = 0

            indexed = 0
            unchanged = 0
            skipped = 0
            chunks_written = 0
            was_cancelled = False
            total_candidates = len(candidates)
            for done, candidate in enumerate(candidates, start=1):
                if cancelled():
                    was_cancelled = True
                    break
                key = (candidate.item_id, candidate.relative_path)
                prior = existing.get(key)
                if (
                    not force
                    and prior is not None
                    and prior.source_kind == candidate.source_kind
                    and prior.file_size == candidate.file_size
                    and prior.modified_ns == candidate.modified_ns
                    and prior.status in _TERMINAL_STATUSES
                    and (prior.status != "indexed" or bool(prior.chunk_offsets_json))
                ):
                    unchanged += 1
                    report(done, total_candidates, candidate.relative_path)
                    continue
                status = "indexed"
                detail = ""
                chunks: list[str] = []
                chunk_offsets: list[int] = []
                try:
                    text = normalize_text(
                        extract_source(
                            candidate.path,
                            candidate.source_kind,
                            relative_path=candidate.relative_path,
                        )
                    )
                    pairs = chunk_text_with_offsets(text)
                    chunks = [piece for piece, _offset in pairs]
                    chunk_offsets = [offset for _piece, offset in pairs]
                    if not chunks:
                        status = "empty"
                        detail = "no searchable text"
                except SourceTooLarge as exc:
                    status = "too_large"
                    detail = str(exc)[:200]
                    chunks = []
                except SourceUnsupported as exc:
                    status = "unsupported"
                    detail = str(exc)[:200]
                    chunks = []
                except Exception as exc:  # one broken source must not stop the job
                    status = "error"
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    chunks = []
                try:
                    if status == "indexed" and not chunks:  # pragma: no cover - defensive
                        status = "empty"
                    self._store_source(
                        connection,
                        candidate,
                        prior.id if prior is not None else None,
                        status=status,
                        detail=detail,
                        chunks=chunks if status == "indexed" else [],
                        chunk_offsets=chunk_offsets if status == "indexed" else [],
                        now=_utc_now(),
                    )
                    connection.commit()
                except sqlite3.Error as exc:
                    connection.rollback()
                    logger.exception("Could not store full-text source %s", candidate.relative_path)
                    status = "error"
                    detail = f"database error: {exc}"[:200]
                    chunks = []
                if status == "indexed":
                    indexed += 1
                    chunks_written += len(chunks)
                else:
                    skipped += 1
                report(done, total_candidates, candidate.relative_path)

            return TextIndexReport(
                discovered=len(candidates),
                indexed=indexed,
                unchanged=unchanged,
                skipped=skipped,
                removed=removed,
                chunks=chunks_written,
                cancelled=was_cancelled,
            )
        finally:
            connection.close()

    def clear(self) -> int:
        """Delete every cached source row and chunk; return removed source count."""
        connection = self.database.connect()
        try:
            total = int(connection.execute("SELECT COUNT(*) FROM text_sources").fetchone()[0])
            connection.execute("DELETE FROM library_text_search")
            connection.execute("DELETE FROM text_sources")
            connection.commit()
            return total
        except sqlite3.Error:
            connection.rollback()
            raise
        finally:
            connection.close()

    def stats(self) -> TextIndexStats:
        """Return real cache counts for settings and status summaries."""
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN status = 'indexed' THEN 1 ELSE 0 END) AS indexed,
                       COALESCE(SUM(chunk_count), 0) AS chunks,
                       MAX(indexed_at) AS last_indexed_at
                FROM text_sources
                """
            ).fetchone()
        except sqlite3.Error:
            logger.exception("Could not read full-text index statistics")
            return TextIndexStats(0, 0, 0, 0, None)
        finally:
            connection.close()
        total = int(row["total"] or 0)
        indexed = int(row["indexed"] or 0)
        return TextIndexStats(
            total=total,
            indexed=indexed,
            skipped=max(0, total - indexed),
            chunks=int(row["chunks"] or 0),
            last_indexed_at=row["last_indexed_at"],
        )

    # ------------------------------------------------------------------ search
    def search_hits(
        self,
        query: str,
        *,
        limit: int = 60,
        cancel: Callable[[], bool] | None = None,
    ) -> list[TextHit]:
        """Return chunk-level hits with snippets for the full-text dialog.

        ``cancel`` is polled through SQLite's progress handler; a cancelled
        (especially short-word LIKE) scan raises :class:`TextSearchCancelled`.
        """
        text = query.strip()
        if not text:
            return []
        match = match_query(text)
        rows: list[sqlite3.Row] = []
        safe_limit = max(1, min(int(limit), 500))
        connection = self.database.connect()
        if cancel is not None:
            connection.set_progress_handler(lambda: 1 if cancel() else 0, 10_000)
        try:
            if match is not None:
                try:
                    rows = connection.execute(
                        """
                        SELECT library_text_search.item_id, library_text_search.source_kind,
                               library_text_search.relative_path,
                               library_text_search.chunk_index, library_text_search.text,
                               source.chunk_offsets_json
                        FROM library_text_search
                        JOIN text_sources AS source
                          ON source.id = library_text_search.source_id
                        WHERE library_text_search MATCH ? AND source.status = 'indexed'
                        ORDER BY bm25(library_text_search), library_text_search.item_id,
                                 library_text_search.chunk_index
                        LIMIT ?
                        """,
                        (match, safe_limit),
                    ).fetchall()
                except sqlite3.Error:
                    if cancel is not None and cancel():
                        raise TextSearchCancelled() from None
                    logger.exception("Full-text chunk query failed; falling back to LIKE")
                    rows = []
                    match = None
            if match is None:
                pattern = f"%{escape_like(text)}%"
                rows = connection.execute(
                    """
                    SELECT chunk.item_id, chunk.source_kind, chunk.relative_path,
                           chunk.chunk_index, chunk.text, source.chunk_offsets_json
                    FROM library_text_search AS chunk
                    JOIN text_sources AS source ON source.id = chunk.source_id
                    WHERE source.status = 'indexed' AND chunk.text LIKE ? ESCAPE '\\'
                    ORDER BY chunk.item_id, chunk.chunk_index
                    LIMIT ?
                    """,
                    (pattern, safe_limit),
                ).fetchall()
        except sqlite3.OperationalError:
            if cancel is not None and cancel():
                raise TextSearchCancelled() from None
            raise
        finally:
            connection.close()
        needle = text.casefold()
        hits: list[TextHit] = []
        for row in rows:
            chunk_text_value = str(row["text"])
            chunk_index = int(row["chunk_index"])
            chunk_offset = 0
            raw_offsets = str(row["chunk_offsets_json"] or "")
            if raw_offsets:
                try:
                    offsets = json.loads(raw_offsets)
                except ValueError:
                    offsets = []
                if (
                    isinstance(offsets, list)
                    and 0 <= chunk_index < len(offsets)
                    and isinstance(offsets[chunk_index], int)
                ):
                    chunk_offset = max(0, int(offsets[chunk_index]))
            position = chunk_text_value.casefold().find(needle)
            match_offset = chunk_offset + (position if position >= 0 else 0)
            hits.append(
                TextHit(
                    item_id=int(row["item_id"]),
                    source_kind=str(row["source_kind"]),
                    relative_path=str(row["relative_path"]),
                    chunk_index=chunk_index,
                    snippet=_snippet(chunk_text_value, text),
                    chunk_offset=chunk_offset,
                    match_offset=match_offset,
                )
            )
        return hits


__all__ = [
    "FullTextIndex",
    "TextHit",
    "TextIndexReport",
    "TextIndexStats",
    "TextSearchCancelled",
]
