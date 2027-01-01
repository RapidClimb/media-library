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

from .cache_contract import FULLTEXT_INDEX_CACHE_VERSION
from .database import Database, escape_like
from .filesystem import directory_stat, regular_file_stat, walk_without_links
from .library.models import IGNORED_NAMES, item_is_missing
from .search_index import (
    TEXT_SHORT_TABLE,
    ensure_text_short_index,
    query_plan,
)
from .search_sql import bigram_tokens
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

_DIRECT_EXTRACT_SOURCE = extract_source

if TYPE_CHECKING:
    from .library.service import LibraryService

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, str], None]
CancelCallback = Callable[[], bool]

_TERMINAL_STATUSES = frozenset({"indexed", "empty", "too_large", "unsupported", "error"})
INDEX_CACHE_VERSION = FULLTEXT_INDEX_CACHE_VERSION
INDEX_CACHE_VERSION_KEY = "library_text_index_version"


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
    path: str
    relative_path: str
    source_kind: str
    file_size: int
    modified_ns: int


@dataclass(frozen=True, slots=True)
class _RefreshItem:
    """Lightweight projection needed for full-text source discovery."""

    id: int
    name: str
    category: str
    kind: str
    full_path: str
    effective_title: str
    availability: str


@dataclass(frozen=True, slots=True)
class _FolderListingCache:
    """Directory mtime snapshot plus the sorted source listing it produced."""

    directory_mtimes: tuple[tuple[str, int], ...]
    sources: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class _PreparedSource:
    done_index: int
    candidate: _Candidate
    prior: _ExistingSource | None
    status: str
    detail: str
    chunks: list[str]
    chunk_offsets: list[int]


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
        # Folder listings retain a per-directory mtime snapshot. A refresh
        # validates every cached directory before reusing the listing, so
        # nested additions, deletions and renames invalidate the cache even
        # when the item's root directory mtime is unchanged. Any mismatch
        # triggers a complete safe re-walk; unchanged sources are still
        # skipped by _is_unchanged using size, mtime and terminal status.
        self._folder_listing_cache: dict[str, _FolderListingCache] = {}

    # ------------------------------------------------------------------ discovery
    @staticmethod
    def _folder_cache_is_current(
        base: str,
        cached: _FolderListingCache,
        root_mtime_ns: int,
    ) -> bool:
        for relative_dir, cached_mtime_ns in cached.directory_mtimes:
            if not relative_dir:
                if cached_mtime_ns != root_mtime_ns:
                    return False
                continue
            info = directory_stat(os.path.join(base, relative_dir))
            if info is None or int(info.st_mtime_ns) != cached_mtime_ns:
                return False
        return True

    @staticmethod
    def _scan_folder_listing(
        item: _RefreshItem,
        base: Path,
    ) -> tuple[list[tuple[str, str]], tuple[tuple[str, int], ...]]:
        found: list[tuple[str, str]] = []
        directory_mtimes: list[tuple[str, int]] = []

        def record_directory(directory: Path, _info: os.stat_result) -> None:
            if directory == base:
                relative_dir = ""
            else:
                try:
                    relative_dir = directory.relative_to(base).as_posix()
                except ValueError:
                    return
            actual = directory_stat(directory)
            if actual is None:
                return
            directory_mtimes.append((relative_dir, int(actual.st_mtime_ns)))

        for directory, _dirnames, filenames in walk_without_links(
            base,
            prune_dirs=_is_ignored_entry,
            on_directory=record_directory,
        ):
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
                found.append((relative, kind))
        found.sort(key=lambda entry: entry[0].casefold())
        return found, tuple(directory_mtimes)

    def _discover_item(self, item: _RefreshItem) -> list[_Candidate] | None:
        """Return candidates for one available item, or ``None`` to keep its rows."""
        if item.availability != "available":
            return None
        base = item.full_path
        if item.kind != "folder":
            info = regular_file_stat(base)
            if info is None:
                return None
            kind = source_kind_for(item.name)
            if kind is None or (item.category == "games" and is_book_source(item.name)):
                return []
            return [
                _Candidate(
                    item_id=item.id,
                    path=base,
                    relative_path=item.name,
                    source_kind=kind,
                    file_size=int(info.st_size),
                    modified_ns=int(info.st_mtime_ns),
                )
            ]
        root_info = directory_stat(base)
        if root_info is None:
            self._folder_listing_cache.pop(base, None)
            return None
        root_mtime_ns = int(root_info.st_mtime_ns)
        cached = self._folder_listing_cache.get(base)
        if cached is not None and self._folder_cache_is_current(base, cached, root_mtime_ns):
            found = list(cached.sources)
        else:
            found, directory_mtimes = self._scan_folder_listing(item, Path(base))
            self._folder_listing_cache[base] = _FolderListingCache(
                directory_mtimes=directory_mtimes,
                sources=tuple(found),
            )
        candidates: list[_Candidate] = []
        for relative, kind in found[:MAX_SOURCES_PER_ITEM]:
            full = os.path.join(base, relative)
            info = regular_file_stat(full)
            if info is None:
                continue
            candidates.append(
                _Candidate(
                    item_id=item.id,
                    path=full,
                    relative_path=relative,
                    source_kind=kind,
                    file_size=int(info.st_size),
                    modified_ns=int(info.st_mtime_ns),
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
        try:
            connection.execute(
                f"DELETE FROM {TEXT_SHORT_TABLE} "
                "WHERE source_id NOT IN (SELECT id FROM text_sources)"
            )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            logger.warning("Could not prune orphan short text chunks")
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
        next_chunk_rowid: int = 1,
    ) -> tuple[int, int]:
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
            connection.execute(f"DELETE FROM {TEXT_SHORT_TABLE} WHERE source_id = ?", (source_id,))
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
        next_rowid = next_chunk_rowid
        if chunks:
            chunk_rowids = list(range(next_chunk_rowid, next_chunk_rowid + len(chunks)))
            next_rowid = next_chunk_rowid + len(chunks)
            connection.executemany(
                """
                INSERT INTO library_text_search (
                    rowid, source_id, item_id, source_kind, relative_path, chunk_index, text
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        chunk_rowid,
                        source_id,
                        candidate.item_id,
                        candidate.source_kind,
                        candidate.relative_path,
                        index,
                        chunk,
                    )
                    for chunk_rowid, (index, chunk) in zip(
                        chunk_rowids, enumerate(chunks), strict=True
                    )
                ],
            )
            connection.executemany(
                f"""
                INSERT INTO {TEXT_SHORT_TABLE} (
                    source_id, item_id, chunk_rowid, tokens
                ) VALUES (?, ?, ?, ?)
                """,
                [
                    (source_id, candidate.item_id, chunk_rowid, bigram_tokens(chunk))
                    for chunk_rowid, chunk in zip(chunk_rowids, chunks, strict=True)
                ],
            )
        return source_id, next_rowid

    # ------------------------------------------------------------------ refresh
    def _refresh_items(self) -> list[_RefreshItem]:
        """Load a narrow catalog projection without cover/stat filesystem probes."""
        if not hasattr(self.library, "list_roots"):
            # Minimal test doubles and embedding hosts may only provide list_items.
            return [
                _RefreshItem(
                    id=int(item.id),
                    name=str(item.name),
                    category=str(item.category),
                    kind=str(item.kind),
                    full_path=str(item.full_path),
                    effective_title=str(item.effective_title),
                    availability=str(item.availability),
                )
                for item in self.library.list_items(None, include_mixed_hidden=True)
            ]
        roots = {root.id: root for root in self.library.list_roots()}
        root_bases: dict[int, str] = {}
        for root_id, root_info in roots.items():
            root_base = (
                root_info.resolved_root
                if root_info.online and root_info.resolved_root is not None
                else Path(root_info.last_known_path)
            )
            root_bases[root_id] = str(root_base)
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT li.id, li.name, li.category, li.kind, li.relative_path,
                       li.title, li.is_missing, li.missing_at, li.root_id,
                       COALESCE(manual.value, local.value, provider.value) AS metadata_title
                FROM library_items AS li
                JOIN library_roots AS active_root
                    ON active_root.id = li.root_id AND active_root.removed_at IS NULL
                LEFT JOIN item_metadata_fields AS manual
                    ON manual.item_id = li.id AND manual.field = 'title'
                    AND manual.origin = 'manual'
                LEFT JOIN item_metadata_fields AS local
                    ON local.item_id = li.id AND local.field = 'title'
                    AND local.origin = 'local'
                LEFT JOIN item_metadata_fields AS provider
                    ON provider.item_id = li.id AND provider.field = 'title'
                    AND provider.origin = 'provider'
                WHERE li.is_ignored = 0
                ORDER BY li.id
                """
            ).fetchall()
        items: list[_RefreshItem] = []
        for row in rows:
            root = roots.get(int(row["root_id"]))
            if root is None:
                continue
            online = root.online and root.resolved_root is not None
            missing = item_is_missing(row["is_missing"], row["missing_at"])
            availability = "offline" if not online else ("missing" if missing else "available")
            relative_path = str(row["relative_path"])
            base = root_bases[int(row["root_id"])]
            full_path = os.path.join(base, relative_path) if relative_path else base
            display_title = row["metadata_title"] or row["title"] or row["name"]
            items.append(
                _RefreshItem(
                    id=int(row["id"]),
                    name=str(row["name"]),
                    category=str(row["category"]),
                    kind=str(row["kind"]),
                    full_path=full_path,
                    effective_title=str(display_title),
                    availability=availability,
                )
            )
        return items

    def _discover_candidates(
        self,
        items: list[_RefreshItem],
        existing: dict[tuple[int, str], _ExistingSource],
        cancelled: CancelCallback,
        report: ProgressCallback,
    ) -> tuple[list[_Candidate], set[tuple[int, str]], set[int]] | None:
        candidates: list[_Candidate] = []
        expected_keys: set[tuple[int, str]] = set()
        preserved_items: set[int] = set()
        total_items = len(items)
        for index, item in enumerate(items):
            if cancelled():
                return None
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
        return candidates, expected_keys, preserved_items

    @staticmethod
    def _prune_stale_sources(
        connection: sqlite3.Connection,
        existing: dict[tuple[int, str], _ExistingSource],
        expected_keys: set[tuple[int, str]],
        preserved_items: set[int],
    ) -> int:
        stale_rows = [
            record
            for key, record in existing.items()
            if key not in expected_keys and record.item_id not in preserved_items
        ]
        if not stale_rows:
            return 0
        try:
            for record in stale_rows:
                connection.execute(
                    "DELETE FROM library_text_search WHERE source_id = ?", (record.id,)
                )
                connection.execute(
                    f"DELETE FROM {TEXT_SHORT_TABLE} WHERE source_id = ?", (record.id,)
                )
                connection.execute("DELETE FROM text_sources WHERE id = ?", (record.id,))
            connection.commit()
            return len(stale_rows)
        except sqlite3.Error:
            connection.rollback()
            logger.exception("Could not prune stale full-text sources")
            return 0

    @staticmethod
    def _is_unchanged(candidate: _Candidate, prior: _ExistingSource | None, force: bool) -> bool:
        return (
            not force
            and prior is not None
            and prior.source_kind == candidate.source_kind
            and prior.file_size == candidate.file_size
            and prior.modified_ns == candidate.modified_ns
            and prior.status in _TERMINAL_STATUSES
            and (prior.status != "indexed" or bool(prior.chunk_offsets_json))
        )

    @staticmethod
    def _prepare_source(
        candidate: _Candidate, prior: _ExistingSource | None, done_index: int
    ) -> _PreparedSource:
        status = "indexed"
        detail = ""
        chunks: list[str] = []
        chunk_offsets: list[int] = []
        try:
            if extract_source is _DIRECT_EXTRACT_SOURCE:
                from .media_parse import extract_source_isolated

                raw_text = extract_source_isolated(
                    candidate.path,
                    candidate.source_kind,
                    relative_path=candidate.relative_path,
                )
            else:  # test seam: explicit monkeypatch keeps local fake extraction
                raw_text = extract_source(
                    candidate.path,
                    candidate.source_kind,
                    relative_path=candidate.relative_path,
                )
            text = normalize_text(raw_text)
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
        if status == "indexed" and not chunks:  # pragma: no cover - defensive
            status = "empty"
        return _PreparedSource(
            done_index=done_index,
            candidate=candidate,
            prior=prior,
            status=status,
            detail=detail,
            chunks=chunks if status == "indexed" else [],
            chunk_offsets=chunk_offsets if status == "indexed" else [],
        )

    def _store_batch(
        self,
        connection: sqlite3.Connection,
        prepared: list[_PreparedSource],
        next_chunk_rowid: int,
    ) -> tuple[list[_PreparedSource], int]:
        connection.execute("BEGIN IMMEDIATE")
        stored: list[_PreparedSource] = []
        for entry in prepared:
            connection.execute("SAVEPOINT text_source")
            try:
                _source_id, next_chunk_rowid = self._store_source(
                    connection,
                    entry.candidate,
                    entry.prior.id if entry.prior is not None else None,
                    status=entry.status,
                    detail=entry.detail,
                    chunks=entry.chunks,
                    chunk_offsets=entry.chunk_offsets,
                    now=_utc_now(),
                    next_chunk_rowid=next_chunk_rowid,
                )
                connection.execute("RELEASE SAVEPOINT text_source")
                stored.append(entry)
            except sqlite3.Error as exc:
                connection.execute("ROLLBACK TO SAVEPOINT text_source")
                connection.execute("RELEASE SAVEPOINT text_source")
                logger.exception(
                    "Could not store full-text source %s", entry.candidate.relative_path
                )
                detail = f"database error: {exc}"[:200]
                _source_id, next_chunk_rowid = self._store_source(
                    connection,
                    entry.candidate,
                    entry.prior.id if entry.prior is not None else None,
                    status="error",
                    detail=detail,
                    chunks=[],
                    chunk_offsets=[],
                    now=_utc_now(),
                    next_chunk_rowid=next_chunk_rowid,
                )
                stored.append(
                    _PreparedSource(
                        done_index=entry.done_index,
                        candidate=entry.candidate,
                        prior=entry.prior,
                        status="error",
                        detail=detail,
                        chunks=[],
                        chunk_offsets=[],
                    )
                )
        connection.commit()
        return stored, next_chunk_rowid

    def _run_batches(
        self,
        connection: sqlite3.Connection,
        candidates: list[_Candidate],
        existing: dict[tuple[int, str], _ExistingSource],
        *,
        force: bool,
        cancelled: CancelCallback,
        report: ProgressCallback,
        next_chunk_rowid: int,
    ) -> tuple[int, int, int, int, bool]:
        indexed = 0
        unchanged = 0
        skipped = 0
        chunks_written = 0
        was_cancelled = False
        total_candidates = len(candidates)
        # Extract text in batches outside any write transaction, then store
        # the whole batch in one transaction. Unchanged sources perform
        # zero writes; cancellation keeps every committed batch intact.
        batch_size = 25
        cursor_index = 0
        while cursor_index < total_candidates:
            prepared: list[_PreparedSource] = []
            while cursor_index < total_candidates and len(prepared) < batch_size:
                candidate = candidates[cursor_index]
                done_index = cursor_index + 1
                cursor_index += 1
                if cancelled():
                    was_cancelled = True
                    break
                prior = existing.get((candidate.item_id, candidate.relative_path))
                if self._is_unchanged(candidate, prior, force):
                    unchanged += 1
                    report(done_index, total_candidates, candidate.relative_path)
                    continue
                prepared.append(self._prepare_source(candidate, prior, done_index))
            if prepared:
                try:
                    stored, next_chunk_rowid = self._store_batch(
                        connection, prepared, next_chunk_rowid
                    )
                    for entry in stored:
                        if entry.status == "indexed":
                            indexed += 1
                            chunks_written += len(entry.chunks)
                        else:
                            skipped += 1
                        report(entry.done_index, total_candidates, entry.candidate.relative_path)
                except sqlite3.Error as exc:
                    connection.rollback()
                    logger.exception("Could not store full-text source batch")
                    for entry in prepared:
                        skipped += 1
                        report(entry.done_index, total_candidates, entry.candidate.relative_path)
                        logger.warning(
                            "Full-text source skipped after batch failure: %s (%s)",
                            entry.candidate.relative_path,
                            exc,
                        )
            if was_cancelled:
                break
        return indexed, unchanged, skipped, chunks_written, was_cancelled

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

        items = self._refresh_items()
        connection = self.database.connect()
        try:
            ensure_text_short_index(connection)
            self._ensure_cache_version(connection)
            self._delete_orphan_chunks(connection)
            next_chunk_rowid = (
                int(
                    connection.execute(
                        "SELECT COALESCE(MAX(rowid), 0) FROM library_text_search"
                    ).fetchone()[0]
                )
                + 1
            )
            existing = self._existing_sources(connection)
            discovery = self._discover_candidates(items, existing, cancelled, report)
            if discovery is None:
                return TextIndexReport(cancelled=True)
            candidates, expected_keys, preserved_items = discovery
            removed = self._prune_stale_sources(
                connection, existing, expected_keys, preserved_items
            )
            indexed, unchanged, skipped, chunks_written, was_cancelled = self._run_batches(
                connection,
                candidates,
                existing,
                force=force,
                cancelled=cancelled,
                report=report,
                next_chunk_rowid=next_chunk_rowid,
            )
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

    def _ensure_cache_version(self, connection: sqlite3.Connection) -> bool:
        """Clear old rows when the declared full-text cache version changed."""
        row = connection.execute(
            "SELECT value FROM app_meta WHERE key = ?", (INDEX_CACHE_VERSION_KEY,)
        ).fetchone()
        if row is not None and str(row["value"]) == INDEX_CACHE_VERSION:
            return False
        connection.execute("DELETE FROM library_text_search")
        try:
            connection.execute(f"DELETE FROM {TEXT_SHORT_TABLE}")
        except sqlite3.Error:
            logger.warning("Could not clear the short full-text index during version reset")
        connection.execute("DELETE FROM text_sources")
        connection.execute(
            "INSERT INTO app_meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (INDEX_CACHE_VERSION_KEY, INDEX_CACHE_VERSION),
        )
        connection.commit()
        return True

    def clear(self) -> int:
        """Delete every cached source row and chunk; return removed source count."""
        connection = self.database.connect()
        try:
            total = int(connection.execute("SELECT COUNT(*) FROM text_sources").fetchone()[0])
            connection.execute("DELETE FROM library_text_search")
            try:
                connection.execute(f"DELETE FROM {TEXT_SHORT_TABLE}")
            except sqlite3.Error:
                logger.warning("Could not clear the short full-text index")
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
        if cancel is not None and cancel():
            raise TextSearchCancelled()
        plan = query_plan(text)
        rows: list[sqlite3.Row] = []
        safe_limit = max(1, min(int(limit), 500))
        connection = self.database.connect()
        if cancel is not None:
            connection.set_progress_handler(lambda: 1 if cancel() else 0, 10_000)
        try:
            if plan is not None:
                try:
                    if plan.short_tokens and not ensure_text_short_index(connection, cancel):
                        if cancel is not None and cancel():
                            raise TextSearchCancelled()
                        plan = None
                    elif plan.trigram is not None and plan.short_tokens:
                        trigram_match = plan.trigram
                        short_match = " ".join(
                            '"' + token.replace('"', '""') + '"' for token in plan.short_tokens
                        )
                        rows = connection.execute(
                            """
                            SELECT chunk.item_id, chunk.source_kind, chunk.relative_path,
                                   chunk.chunk_index, chunk.text, source.chunk_offsets_json
                            FROM library_text_search AS chunk
                            JOIN text_sources AS source ON source.id = chunk.source_id
                            JOIN library_items AS li
                              ON li.id = CAST(chunk.item_id AS INTEGER) AND li.is_ignored = 0
                            WHERE chunk.rowid IN (
                                SELECT rowid FROM library_text_search
                                WHERE library_text_search MATCH ?
                                INTERSECT
                                SELECT CAST(chunk_rowid AS INTEGER)
                                FROM library_text_search_short
                                WHERE library_text_search_short MATCH ?
                            )
                            AND source.status = 'indexed'
                            ORDER BY chunk.item_id, chunk.chunk_index
                            LIMIT ?
                            """,
                            (trigram_match, short_match, safe_limit),
                        ).fetchall()
                    elif plan.short_tokens:
                        short_match = " ".join(
                            '"' + token.replace('"', '""') + '"' for token in plan.short_tokens
                        )
                        rows = connection.execute(
                            """
                            SELECT chunk.item_id, chunk.source_kind, chunk.relative_path,
                                   chunk.chunk_index, chunk.text, source.chunk_offsets_json
                            FROM library_text_search_short
                            JOIN library_text_search AS chunk
                              ON chunk.rowid = CAST(
                                  library_text_search_short.chunk_rowid AS INTEGER
                              )
                            JOIN text_sources AS source
                              ON source.id = library_text_search_short.source_id
                            JOIN library_items AS li
                              ON li.id = CAST(chunk.item_id AS INTEGER) AND li.is_ignored = 0
                            WHERE library_text_search_short MATCH ?
                              AND source.status = 'indexed'
                            ORDER BY bm25(library_text_search_short),
                                     chunk.item_id, chunk.chunk_index
                            LIMIT ?
                            """,
                            (short_match, safe_limit),
                        ).fetchall()
                    else:
                        rows = connection.execute(
                            """
                            SELECT library_text_search.item_id, library_text_search.source_kind,
                                   library_text_search.relative_path,
                                   library_text_search.chunk_index, library_text_search.text,
                                   source.chunk_offsets_json
                            FROM library_text_search
                            JOIN text_sources AS source
                              ON source.id = library_text_search.source_id
                            JOIN library_items AS li
                              ON li.id = CAST(library_text_search.item_id AS INTEGER)
                              AND li.is_ignored = 0
                            WHERE library_text_search MATCH ? AND source.status = 'indexed'
                            ORDER BY bm25(library_text_search), library_text_search.item_id,
                                     library_text_search.chunk_index
                            LIMIT ?
                            """,
                            (plan.trigram, safe_limit),
                        ).fetchall()
                except sqlite3.Error:
                    if cancel is not None and cancel():
                        raise TextSearchCancelled() from None
                    logger.exception("Full-text chunk query failed; falling back to LIKE")
                    rows = []
                    plan = None
            if plan is None:
                pattern = f"%{escape_like(text)}%"
                rows = connection.execute(
                    """
                    SELECT chunk.item_id, chunk.source_kind, chunk.relative_path,
                           chunk.chunk_index, chunk.text, source.chunk_offsets_json
                    FROM library_text_search AS chunk
                    JOIN text_sources AS source ON source.id = chunk.source_id
                    JOIN library_items AS li
                      ON li.id = CAST(chunk.item_id AS INTEGER) AND li.is_ignored = 0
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
        for index, row in enumerate(rows):
            if cancel is not None and index % 8 == 0 and cancel():
                raise TextSearchCancelled()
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
