"""Library folders, top-level scanning, and searchable catalog persistence."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, overload

from ..database import Database, escape_like
from ..game_progress import FILTER_GAME_STATUSES, GAME_PROGRESS_SORT_RANK
from ..metadata.covers import resolve_cover_source
from ..metadata.local_sources import discover_local_cover
from ..paths import AppPaths
from ..scan_rules import ScanRules, ScanRulesError
from ..search_index import insert_items, remove_items, search_entity_ids, sync_items
from ..tagging import descendant_tag_sets
from .models import (
    CATEGORY_FOLDER_NAMES,
    CATEGORY_ORDER,
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryItem,
    LibraryStats,
    RootRecord,
    RootScanResult,
    ScanReport,
    is_ignored_name,
    item_is_missing,
    missing_item_predicate,
)
from .volumes import VolumeResolver, WindowsVolumeResolver

logger = logging.getLogger(__name__)
SEED_META_KEY = "default_library_seeded"
LIBRARY_SORTS = (
    "default",
    "title",
    "title_desc",
    "recent",
    "modified",
    "modified_asc",
    "size",
    "size_asc",
    "favorite_first",
    "favorite_last",
    "rating_desc",
    "rating_asc",
    "category_desc",
    "status_asc",
    "status_desc",
    "game_status",
    "game_recent",
)
_ITEM_FROM = """
    FROM library_items
    JOIN library_roots AS active_root
        ON active_root.id = library_items.root_id
        AND active_root.removed_at IS NULL
    LEFT JOIN item_metadata_fields AS manual_title
        ON manual_title.item_id = library_items.id
        AND manual_title.field = 'title' AND manual_title.origin = 'manual'
    LEFT JOIN item_metadata_fields AS local_title
        ON local_title.item_id = library_items.id
        AND local_title.field = 'title' AND local_title.origin = 'local'
    LEFT JOIN item_metadata_fields AS provider_title
        ON provider_title.item_id = library_items.id
        AND provider_title.field = 'title' AND provider_title.origin = 'provider'
    LEFT JOIN item_metadata_links AS metadata_link
        ON metadata_link.item_id = library_items.id
    LEFT JOIN item_manual_covers AS manual_cover
        ON manual_cover.item_id = library_items.id
    LEFT JOIN item_local_covers AS local_cover
        ON local_cover.item_id = library_items.id
    LEFT JOIN game_progress AS game_progress
        ON game_progress.item_id = library_items.id
"""
# Counts only test predicates on library_items and correlated subqueries, so
# they skip the projection-only metadata and cover LEFT JOINs above.
_COUNT_FROM = """
    FROM library_items
    JOIN library_roots AS active_root
        ON active_root.id = library_items.root_id
        AND active_root.removed_at IS NULL
"""
_ITEM_SELECT = (
    """
    SELECT library_items.*,
           COALESCE(manual_title.value, local_title.value, provider_title.value)
               AS metadata_title,
           metadata_link.provider_id AS metadata_provider_id,
           metadata_link.provider_item_id AS metadata_provider_item_id,
           manual_cover.stored_filename AS manual_cover_filename,
           local_cover.relative_path AS local_cover_relative,
           game_progress.status AS game_status,
           game_progress.updated_at AS game_updated_at,
           (
               SELECT MAX(game_sessions.started_at)
               FROM game_sessions
               WHERE game_sessions.item_id = library_items.id
           ) AS game_last_started_at
"""
    + _ITEM_FROM
)


def _casefold_value(value: object) -> str:
    return str(value if value is not None else "").casefold()


def order_by_sql(sort: str, offline_root_ids: Sequence[int] = ()) -> str:
    """SQL ORDER BY equivalent to the catalog's in-memory sort rules.

    ``CASEFOLD(expr)`` maps to a deterministic SQLite scalar function evaluated
    once per row, so the B-tree sorts native strings instead of calling back
    into Python for every comparison (``COLLATE`` with a Python collation was
    an order of magnitude slower on 50k rows).

    ``offline_root_ids`` lets the table view's status column sort the same
    way the UI displays availability (offline roots before missing files).
    """
    category = (
        "CASE library_items.category WHEN 'games' THEN 0 WHEN 'anime' THEN 1 "
        "WHEN 'videos' THEN 2 WHEN 'images' THEN 3 WHEN 'voice' THEN 4 ELSE 99 END"
    )
    title = "CASEFOLD(COALESCE(metadata_title, library_items.title))"
    name = "CASEFOLD(library_items.name)"
    default = f"{category}, {title}, {name}, library_items.id"
    if sort == "title":
        return f"{title}, {name}, library_items.id"
    if sort == "title_desc":
        return f"{title} DESC, {name} DESC, library_items.id DESC"
    if sort == "category_desc":
        return f"{category} DESC, {title}, {name}, library_items.id"
    if sort == "recent":
        return f"library_items.indexed_at DESC, {default}"
    if sort == "modified":
        return f"COALESCE(library_items.modified_ns, 0) DESC, {default}"
    if sort == "modified_asc":
        return (
            "CASE WHEN library_items.modified_ns IS NULL THEN 1 ELSE 0 END, "
            f"COALESCE(library_items.modified_ns, 0) ASC, {default}"
        )
    if sort == "size":
        return f"COALESCE(library_items.size_bytes, -1) DESC, {default}"
    if sort == "size_asc":
        return (
            "CASE WHEN library_items.size_bytes IS NULL THEN 1 ELSE 0 END, "
            f"COALESCE(library_items.size_bytes, 0) ASC, {default}"
        )
    if sort == "favorite_first":
        return f"library_items.favorite DESC, {default}"
    if sort == "favorite_last":
        return f"library_items.favorite ASC, {default}"
    if sort == "rating_desc":
        return f"library_items.rating DESC, {default}"
    if sort == "rating_asc":
        return (
            "CASE WHEN library_items.rating = 0 THEN 1 ELSE 0 END, "
            f"library_items.rating ASC, {default}"
        )
    if sort in ("status_asc", "status_desc"):
        missing = missing_item_predicate("library_items")
        offline = ", ".join(str(int(root_id)) for root_id in offline_root_ids)
        if offline:
            status = (
                f"CASE WHEN library_items.root_id IN ({offline}) THEN 1 "
                f"WHEN {missing} THEN 2 ELSE 0 END"
            )
        else:
            status = f"CASE WHEN {missing} THEN 2 ELSE 0 END"
        direction = "ASC" if sort == "status_asc" else "DESC"
        return f"{status} {direction}, {default}"
    if sort == "game_recent":
        return (
            "CASE WHEN game_last_started_at IS NULL THEN 1 ELSE 0 END, "
            f"game_last_started_at DESC, {default}"
        )
    if sort == "game_status":
        ranks = " ".join(
            f"WHEN '{status}' THEN {rank}" for status, rank in GAME_PROGRESS_SORT_RANK.items()
        )
        return (
            "CASE WHEN game_progress.status IS NULL THEN 1 ELSE 0 END, "
            f"CASE game_progress.status {ranks} ELSE 99 END ASC, {default}"
        )
    return default


@dataclass(frozen=True, slots=True)
class CatalogPage:
    """One bounded page of catalog results plus the full matching total."""

    items: list[LibraryItem]
    total: int


def _require_lastrowid(cursor: sqlite3.Cursor, message: str) -> int:
    """Return the id of a freshly inserted row (INSERT always sets it on success)."""
    if cursor.lastrowid is None:  # pragma: no cover - defensive
        raise LibraryError(message)
    return int(cursor.lastrowid)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class LibraryService:
    """Owns folder registrations and the searchable top-level catalog.

    Each top-level file or folder under a configured category folder becomes
    one library item. Scanning is explicit (startup/manual), never a watcher.
    Media files are only read; scanning never renames, moves, or deletes them.
    """

    def __init__(
        self,
        database: Database,
        paths: AppPaths,
        resolver: VolumeResolver | None = None,
    ) -> None:
        self.database = database
        self.paths = paths
        self.resolver: VolumeResolver = resolver or WindowsVolumeResolver()
        self._resolve_generation = 0
        self._locate_cache: dict[str, tuple[Path | None, tuple | None, float]] = {}

    # ------------------------------------------------------------------ default layout
    def ensure_default_library(self) -> None:
        """Create the install-style category folders and register them once."""
        with self.database.connection() as connection:
            seeded = connection.execute(
                "SELECT value FROM app_meta WHERE key = ?", (SEED_META_KEY,)
            ).fetchone()
            if seeded is not None:
                return
            created_at = _utc_now()
            try:
                for category in FOLDER_CATEGORIES:
                    folder = (self.paths.home / CATEGORY_FOLDER_NAMES[category]).resolve()
                    try:
                        folder.mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        raise LibraryError(
                            f"Could not create library folder {folder}: {exc}"
                        ) from exc
                    identity = self.resolver.identify(folder)
                    existing = connection.execute(
                        """
                        SELECT id FROM library_roots
                        WHERE category = ?
                          AND volume_serial = ?
                          AND relative_path = ? COLLATE NOCASE
                        """,
                        (category, identity.serial, identity.relative_path),
                    ).fetchone()
                    if existing is None:
                        self._insert_root(connection, category, folder, identity, True, created_at)
                connection.execute(
                    """
                    INSERT INTO app_meta(key, value) VALUES(?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (SEED_META_KEY, "1"),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            logger.info("Seeded default library folders under %s", self.paths.home)

    def _insert_root(
        self,
        connection: sqlite3.Connection,
        category: str,
        folder: Path,
        identity,
        is_default: bool,
        created_at: str,
    ) -> int:
        cursor = connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                category,
                identity.serial,
                identity.label,
                identity.relative_path,
                str(folder),
                1 if is_default else 0,
                created_at,
            ),
        )
        return _require_lastrowid(cursor, "Could not create the library root.")

    # ------------------------------------------------------------------ root management
    def add_root(self, category: str, folder: Path | str) -> RootRecord:
        if category not in FOLDER_CATEGORIES:
            raise LibraryError(f"Category does not use folders: {category}")
        try:
            resolved = Path(folder).expanduser().resolve(strict=True)
        except OSError as exc:
            raise LibraryError("The selected folder does not exist.") from exc
        if not resolved.is_dir():
            raise LibraryError("The selected path is not a folder.")
        identity = self.resolver.identify(resolved)
        self._locate_cache.clear()
        restored = False
        try:
            with self.database.connection() as connection:
                existing = connection.execute(
                    """
                    SELECT id, removed_at FROM library_roots
                    WHERE category = ?
                      AND volume_serial = ?
                      AND relative_path = ? COLLATE NOCASE
                    """,
                    (category, identity.serial, identity.relative_path),
                ).fetchone()
                if existing is not None:
                    if existing["removed_at"] is None:
                        raise LibraryError("This folder is already configured for this category.")
                    root_id = int(existing["id"])
                    connection.execute(
                        """
                        UPDATE library_roots
                        SET removed_at = NULL, volume_label = ?, last_known_path = ?,
                            last_scan_error = NULL
                        WHERE id = ?
                        """,
                        (identity.label, str(resolved), root_id),
                    )
                    restored = True
                else:
                    root_id = self._insert_root(
                        connection, category, resolved, identity, False, _utc_now()
                    )
                connection.commit()
                row = connection.execute(
                    "SELECT * FROM library_roots WHERE id = ?", (root_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise LibraryError("This folder is already configured for this category.") from exc
        if row is None:  # pragma: no cover - defensive
            raise LibraryError("The folder could not be registered.")
        root = self._root_from_row(row)
        if restored:
            logger.info("Restored library folder for %s: %s", category, resolved)
        else:
            logger.info("Added library folder for %s: %s", category, resolved)
        return root

    def remove_root(self, root_id: int) -> bool:
        """Take a folder out of the library without deleting its catalog data.

        The root row, its items and their ratings, tags, collection memberships,
        metadata and playback / reading / game history stay in the database but
        become inactive: the root is no longer listed, scanned or shown in any
        catalog query. Adding the same folder again reactivates this root and
        restores all of that data. Local media files are never touched.
        """
        with self.database.connection() as connection:
            cursor = connection.execute(
                "UPDATE library_roots SET removed_at = ? WHERE id = ? AND removed_at IS NULL",
                (_utc_now(), int(root_id)),
            )
            connection.commit()
        if cursor.rowcount:
            self._locate_cache.clear()
            logger.info(
                "Removed library folder id=%s from the library (catalog data preserved)", root_id
            )
        return cursor.rowcount > 0

    def list_roots(
        self, category: str | None = None, *, include_removed: bool = False
    ) -> list[RootRecord]:
        clauses: list[str] = []
        parameters: list[object] = []
        if category is not None:
            clauses.append("category = ?")
            parameters.append(category)
        if not include_removed:
            clauses.append("removed_at IS NULL")
        sql = "SELECT * FROM library_roots"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id"
        with self.database.connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        roots = [self._root_from_row(row) for row in rows]
        roots.sort(key=lambda root: (CATEGORY_ORDER.get(root.category, 99), root.id))
        return roots

    def _resolver_state(self) -> tuple | None:
        """Snapshot of an in-memory volume table, when the resolver has one.

        The Windows resolver has no cheap mount table; its cached mount is
        refreshed on scan / root changes and after a short TTL, while the
        folder existence check still runs on every call.
        """
        mounts = getattr(self.resolver, "mounts", None)
        if isinstance(mounts, Mapping):
            try:
                return tuple(sorted((str(key), str(value)) for key, value in mounts.items()))
            except Exception:
                return None
        return None

    def _locate_volume(self, serial: str, fallback_path: Path) -> Path | None:
        state = self._resolver_state()
        now = time.monotonic()
        cached = self._locate_cache.get(serial)
        if cached is not None:
            path, cached_state, checked_at = cached
            if state is not None:
                if cached_state == state:
                    return path
            elif now - checked_at < 5.0:
                return path
        try:
            located = self.resolver.locate(serial, fallback_path)
        except OSError:
            located = None
        except Exception:
            logger.debug("Could not locate volume %s", serial, exc_info=True)
            located = None
        self._locate_cache[serial] = (located, state, now)
        return located

    def _resolve_root_info(self, row: sqlite3.Row) -> tuple[Path | None, bool]:
        """Return ``(resolved_root, volume_mounted)`` for one root row."""
        serial = str(row["volume_serial"] or "")
        last_known = Path(row["last_known_path"])
        if not serial:
            try:
                return (last_known if last_known.is_dir() else None), True
            except OSError:
                return None, True
        mounted = self._locate_volume(serial, last_known)
        if mounted is None:
            return None, False
        relative = str(row["relative_path"] or "")
        candidate = Path(mounted) / Path(relative) if relative else Path(mounted)
        try:
            return (candidate if candidate.is_dir() else None), True
        except OSError:
            return None, True

    def _resolve_root(self, row: sqlite3.Row) -> Path | None:
        return self._resolve_root_info(row)[0]

    def _root_from_row(self, row: sqlite3.Row) -> RootRecord:
        resolved, volume_mounted = self._resolve_root_info(row)
        return RootRecord(
            id=int(row["id"]),
            category=str(row["category"]),
            volume_serial=str(row["volume_serial"]),
            volume_label=str(row["volume_label"]),
            relative_path=str(row["relative_path"]),
            last_known_path=str(row["last_known_path"]),
            is_default=bool(row["is_default"]),
            last_scan_at=row["last_scan_at"],
            last_scan_error=row["last_scan_error"],
            resolved_root=resolved,
            online=resolved is not None,
            volume_mounted=volume_mounted,
        )

    # ------------------------------------------------------------------ per-root scan rules
    def get_scan_rules(self, root_id: int) -> ScanRules:
        """Return the extra scan rules stored for one root (empty when none)."""
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT rules_json FROM root_scan_rules WHERE root_id = ?", (int(root_id),)
            ).fetchone()
        if row is None:
            return ScanRules()
        try:
            return ScanRules.from_json(str(row["rules_json"]))
        except ScanRulesError:
            logger.warning("Ignoring malformed scan rules for root %s", root_id, exc_info=True)
            return ScanRules()

    def set_scan_rules(self, root_id: int, rules: ScanRules | Mapping[str, Any]) -> ScanRules:
        """Validate and replace one root's scan rules; returns the stored value."""
        validated = rules if isinstance(rules, ScanRules) else ScanRules.from_mapping(rules)
        now = _utc_now()
        with self.database.connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM library_roots WHERE id = ?", (int(root_id),)
            ).fetchone()
            if exists is None:
                raise LibraryError(f"Library root does not exist: {root_id}")
            connection.execute(
                """
                INSERT INTO root_scan_rules (root_id, rules_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(root_id) DO UPDATE SET
                    rules_json = excluded.rules_json,
                    updated_at = excluded.updated_at
                """,
                (int(root_id), validated.to_json(), now),
            )
            connection.commit()
        return validated

    def merge_scan_rules(self, root_id: int, updates: Mapping[str, Any]) -> ScanRules:
        """Merge top-level keys into the root's stored rules without losing others."""
        merged = self.get_scan_rules(root_id).to_mapping()
        merged.update({str(key): value for key, value in updates.items()})
        return self.set_scan_rules(root_id, ScanRules.from_mapping(merged))

    # ------------------------------------------------------------------ scanning
    def scan(
        self,
        categories: Sequence[str] | None = None,
        root_ids: Sequence[int] | None = None,
    ) -> ScanReport:
        """Refresh top-level entries for selected roots; keep offline history."""
        if categories is None:
            selected_categories = set(FOLDER_CATEGORIES)
        else:
            selected_categories = set(categories)
            unknown = selected_categories.difference(FOLDER_CATEGORIES)
            if unknown:
                raise LibraryError(f"Unknown folder categories: {sorted(unknown)}")
        selected_ids = set(root_ids) if root_ids is not None else None
        self._locate_cache.clear()
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM library_roots WHERE removed_at IS NULL ORDER BY id"
            ).fetchall()
            targets = [
                row
                for row in rows
                if str(row["category"]) in selected_categories
                and (selected_ids is None or int(row["id"]) in selected_ids)
            ]
            targets.sort(key=lambda row: (CATEGORY_ORDER.get(str(row["category"]), 99), row["id"]))
            results = [self._scan_root(connection, row) for row in targets]
        # Search metadata rows are synchronised per added/changed item inside
        # each root scan, so an unchanged scan does not rebuild the whole index.
        report = ScanReport(tuple(results))
        logger.info(
            "Library scan finished: %s roots, %s entries indexed, %s offline, %s errors",
            len(report.roots),
            report.indexed_count,
            report.offline_count,
            report.error_count,
        )
        return report

    def _scan_root(self, connection: sqlite3.Connection, row: sqlite3.Row) -> RootScanResult:
        root_id = int(row["id"])
        category = str(row["category"])
        now = _utc_now()
        root_dir = self._resolve_root(row)
        if root_dir is None:
            connection.execute(
                "UPDATE library_roots SET last_scan_at = ?, last_scan_error = ? WHERE id = ?",
                (now, "offline", root_id),
            )
            connection.commit()
            logger.info("Library folder offline; history retained: %s", row["last_known_path"])
            return RootScanResult(root_id, category, "offline", None, 0, 0, failed=1)
        rules = self.get_scan_rules(root_id)

        def ignored(name: str) -> bool:
            return is_ignored_name(name) or rules.ignores(name)

        try:
            entries = list(os.scandir(root_dir))
            connection.execute("BEGIN IMMEDIATE")
            old_rows = connection.execute(
                """
                SELECT li.id, li.relative_path, li.name, li.title, li.kind, li.category,
                       li.size_bytes, li.modified_ns, li.is_missing,
                       lc.relative_path AS local_cover_relative
                FROM library_items AS li
                LEFT JOIN item_local_covers AS lc ON lc.item_id = li.id
                WHERE li.root_id = ?
                """,
                (root_id,),
            ).fetchall()
            # Windows file names are case-insensitive. Keying existing rows by
            # their casefolded relative path means a case-only rename updates
            # that row in place (keeping its id, favorite, tags and history)
            # instead of leaving a phantom "missing" duplicate behind.
            existing: dict[str, sqlite3.Row] = {}
            for old_row in old_rows:
                relative = str(old_row["relative_path"])
                if not ignored(relative):
                    existing[relative.casefold()] = old_row
            new_item_ids: list[int] = []
            changed_search_ids: list[int] = []
            removed_ids: list[int] = []
            for old_row in old_rows:
                if ignored(str(old_row["relative_path"])):
                    old_id = int(old_row["id"])
                    removed_ids.append(old_id)
                    connection.execute("DELETE FROM library_items WHERE id = ?", (old_id,))
            indexed = 0
            added = 0
            updated = 0
            skipped = 0
            failed = 0
            seen_item_ids: set[int] = set()
            cover_listing_cache: dict[Path, dict[str, str]] = {}
            for entry in entries:
                if ignored(entry.name):
                    skipped += 1
                    continue
                try:
                    is_directory = entry.is_dir()
                    stat = entry.stat()
                except OSError:
                    failed += 1
                    logger.warning(
                        "Skipping unreadable top-level entry %s", entry.path, exc_info=True
                    )
                    continue
                name = entry.name
                kind = (
                    "folder" if is_directory else (Path(name).suffix.lower().lstrip(".") or "file")
                )
                title = name if is_directory else (Path(name).stem or name)
                size_bytes = None if is_directory else int(stat.st_size)
                modified_ns = int(stat.st_mtime_ns)
                match = existing.get(name.casefold())
                if match is not None:
                    item_id = int(match["id"])
                    seen_item_ids.add(item_id)
                    was_missing = bool(match["is_missing"])
                    search_changed = (
                        str(match["relative_path"]) != name
                        or str(match["name"]) != name
                        or str(match["title"]) != title
                        or str(match["kind"]) != kind
                        or str(match["category"]) != category
                    )
                    fields_changed = (
                        search_changed
                        or match["size_bytes"] != size_bytes
                        or int(match["modified_ns"] or 0) != modified_ns
                        or was_missing
                    )
                    if fields_changed:
                        updated += 1
                        connection.execute(
                            """
                            UPDATE library_items SET
                                relative_path = ?, name = ?, title = ?, category = ?, kind = ?,
                                size_bytes = ?, modified_ns = ?, is_missing = 0,
                                missing_at = NULL, indexed_at = ?
                            WHERE id = ?
                            """,
                            (
                                name,
                                name,
                                title,
                                category,
                                kind,
                                size_bytes,
                                modified_ns,
                                now,
                                item_id,
                            ),
                        )
                    else:
                        skipped += 1
                    if search_changed:
                        changed_search_ids.append(item_id)
                    # Folder mtime changes whenever a top-level cover file is
                    # added or removed, so an unchanged present folder can skip
                    # cover discovery entirely during a routine scan.
                    folder_unchanged = (
                        is_directory
                        and not was_missing
                        and int(match["modified_ns"] or 0) == modified_ns
                    )
                    if not folder_unchanged:
                        self._sync_local_cover(
                            connection,
                            item_id,
                            Path(entry.path),
                            is_directory=is_directory,
                            category=category,
                            detected_at=now,
                            existing_relative=match["local_cover_relative"],
                            listing_cache=cover_listing_cache,
                        )
                else:
                    added += 1
                    cursor = connection.execute(
                        """
                        INSERT INTO library_items (
                            root_id, relative_path, name, title, category, kind,
                            size_bytes, modified_ns, is_missing, indexed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            root_id,
                            name,
                            name,
                            title,
                            category,
                            kind,
                            size_bytes,
                            modified_ns,
                            now,
                        ),
                    )
                    item_id = _require_lastrowid(cursor, "Could not index the library item.")
                    seen_item_ids.add(item_id)
                    new_item_ids.append(item_id)
                    self._sync_local_cover(
                        connection,
                        item_id,
                        Path(entry.path),
                        is_directory=is_directory,
                        category=category,
                        detected_at=now,
                        listing_cache=cover_listing_cache,
                    )
                indexed += 1
            # Search metadata rows are synchronised in batches: deleted rows
            # are dropped once, changed titles refreshed together and brand-new
            # items inserted in bulk (no per-row FTS scan on large imports).
            if removed_ids:
                remove_items(connection, removed_ids)
            if changed_search_ids:
                sync_items(connection, changed_search_ids)
            if new_item_ids:
                insert_items(connection, new_item_ids)
            # Mark only entries that disappeared as missing (no blanket
            # miss-then-clear churn on every unchanged row).
            for old_row in old_rows:
                old_id = int(old_row["id"])
                if old_id in seen_item_ids or ignored(str(old_row["relative_path"])):
                    continue
                if not bool(old_row["is_missing"]):
                    connection.execute(
                        """
                        UPDATE library_items
                        SET is_missing = 1, missing_at = COALESCE(missing_at, ?)
                        WHERE id = ?
                        """,
                        (now, old_id),
                    )
            # A routine scan refreshes indexed_at for every present item in one
            # statement instead of rewriting all columns row by row.
            connection.execute(
                "UPDATE library_items SET indexed_at = ? WHERE root_id = ? AND "
                + "NOT "
                + missing_item_predicate("library_items"),
                (now, root_id),
            )
            missing_row = connection.execute(
                "SELECT COUNT(*) AS count FROM library_items WHERE root_id = ? AND "
                + missing_item_predicate(),
                (root_id,),
            ).fetchone()
            missing_count = int(missing_row["count"]) if missing_row else 0
            connection.execute(
                "UPDATE library_roots SET last_scan_at = ?, last_scan_error = NULL WHERE id = ?",
                (now, root_id),
            )
            connection.commit()
            return RootScanResult(
                root_id,
                category,
                "scanned",
                str(root_dir),
                indexed,
                missing_count,
                new_item_ids=tuple(new_item_ids),
                added=added,
                updated=updated,
                skipped=skipped,
                failed=failed,
            )
        except Exception as exc:
            connection.rollback()
            message = f"{type(exc).__name__}: {exc}"[:600]
            try:
                connection.execute(
                    "UPDATE library_roots SET last_scan_at = ?, last_scan_error = ? WHERE id = ?",
                    (now, message, root_id),
                )
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
            logger.exception("Could not scan library folder %s", root_dir)
            return RootScanResult(
                root_id, category, "error", str(root_dir), 0, 0, message, failed=1
            )

    @staticmethod
    def _sync_local_cover(
        connection: sqlite3.Connection,
        item_id: int,
        item_path: Path,
        *,
        is_directory: bool,
        category: str,
        detected_at: str,
        existing_relative: str | None = None,
        listing_cache: dict[Path, dict[str, str]] | None = None,
    ) -> None:
        """Persist the read-only local cover path found during a scan."""
        try:
            relative = discover_local_cover(
                item_path,
                is_folder=is_directory,
                category=category,
                listing_cache=listing_cache,
            )
        except Exception:
            logger.exception("Could not discover local cover for %s", item_path)
            return
        if relative == existing_relative:
            return
        if relative is None:
            if existing_relative is not None:
                connection.execute("DELETE FROM item_local_covers WHERE item_id = ?", (item_id,))
            return
        connection.execute(
            """
            INSERT INTO item_local_covers (item_id, relative_path, detected_at)
            VALUES (?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                relative_path = excluded.relative_path,
                detected_at = excluded.detected_at
            """,
            (item_id, relative, detected_at),
        )

    # ------------------------------------------------------------------ catalog queries
    @staticmethod
    def _effective_field_sql(field_name: str) -> str:
        """SQL expression for the effective metadata value (manual > local > provider)."""
        return (
            "COALESCE("
            "(SELECT value FROM item_metadata_fields "
            f"WHERE item_id = library_items.id AND field = '{field_name}' AND origin = 'manual'), "
            "(SELECT value FROM item_metadata_fields "
            f"WHERE item_id = library_items.id AND field = '{field_name}' AND origin = 'local'), "
            "(SELECT value FROM item_metadata_fields "
            f"WHERE item_id = library_items.id AND field = '{field_name}' AND origin = 'provider'))"
        )

    def _item_from_row(
        self,
        row: sqlite3.Row,
        roots: dict[int, RootRecord],
        *,
        covers_dir: Path | None = None,
    ) -> LibraryItem | None:
        """Build one display item from a catalog join row."""
        root_record = roots.get(int(row["root_id"]))
        if root_record is None:
            return None
        online = root_record.online
        missing = item_is_missing(row["is_missing"], row["missing_at"])
        item_availability = "offline" if not online else ("missing" if missing else "available")
        base_root = (
            root_record.resolved_root
            if online and root_record.resolved_root is not None
            else Path(root_record.last_known_path)
        )
        full_path = base_root / str(row["relative_path"])
        if (
            row["manual_cover_filename"] is None
            and row["metadata_provider_id"] is None
            and row["local_cover_relative"] is None
        ):
            cover_path = None
        else:
            cover_state = resolve_cover_source(
                covers_dir if covers_dir is not None else self.paths.covers_dir,
                manual_filename=row["manual_cover_filename"],
                provider_id=row["metadata_provider_id"],
                provider_item_id=row["metadata_provider_item_id"],
                local_relative=row["local_cover_relative"],
                item_path=full_path,
                is_folder=str(row["kind"]) == "folder",
                available=item_availability == "available",
            )
            cover_path = cover_state.path
        return LibraryItem(
            id=int(row["id"]),
            root_id=int(row["root_id"]),
            category=str(row["category"]),
            relative_path=str(row["relative_path"]),
            name=str(row["name"]),
            title=str(row["title"]),
            kind=str(row["kind"]),
            size_bytes=row["size_bytes"],
            modified_ns=row["modified_ns"],
            indexed_at=str(row["indexed_at"]),
            is_missing=missing,
            availability=item_availability,
            root_path=str(base_root),
            full_path=str(full_path),
            display_title=(str(row["metadata_title"]) if row["metadata_title"] else None),
            is_favorite=bool(row["favorite"]),
            cover_path=cover_path,
            rating=int(row["rating"]),
            missing_at=row["missing_at"],
            game_status=(str(row["game_status"]) if row["game_status"] else None),
            game_updated_at=(str(row["game_updated_at"]) if row["game_updated_at"] else None),
            game_last_started_at=(
                str(row["game_last_started_at"]) if row["game_last_started_at"] else None
            ),
        )

    def get_items_by_ids(self, item_ids: Sequence[int]) -> dict[int, LibraryItem]:
        """Return only the requested catalog items keyed by id.

        Search and display commands often need a handful of related items.  A
        targeted lookup avoids materializing the complete catalog for those
        callers while keeping the same path, availability and metadata-cover
        rules as :meth:`list_items`.
        """
        ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not ids:
            return {}
        roots = {root.id: root for root in self.list_roots()}
        result: dict[int, LibraryItem] = {}
        with self.database.connection() as connection:
            # Stay well below SQLite's variable limit across supported builds.
            for offset in range(0, len(ids), 500):
                chunk = ids[offset : offset + 500]
                placeholders = ", ".join("?" for _ in chunk)
                rows = connection.execute(
                    _ITEM_SELECT + f" WHERE library_items.id IN ({placeholders})",
                    chunk,
                ).fetchall()
                for row in rows:
                    item = self._item_from_row(row, roots)
                    if item is not None:
                        result[item.id] = item
        return result

    @overload
    def list_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int | None = None,
        offset: int = 0,
        count_only: Literal[False] = False,
    ) -> list[LibraryItem]: ...

    @overload
    def list_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int | None = None,
        offset: int = 0,
        count_only: Literal[True] = ...,
    ) -> int: ...

    def list_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int | None = None,
        offset: int = 0,
        count_only: bool = False,
    ) -> list[LibraryItem] | int:
        """Return catalog items filtered by category, text, tags and metadata.

        ``completion`` filters on the playback finished state stored in
        ``playback_completion``: ``all``, ``finished`` (watched to the end or
        marked manually), or ``unfinished`` (never finished).

        ``game_status`` filters games by ``game_progress.status``: ``all``,
        ``unset`` (no row), or one of the five stored statuses.

        ``include_text`` merges chunk hits from the rebuildable full-text cache
        (TXT/EPUB bodies, subtitles, LRC, NFO).  Callers that respect the
        "full-text search" setting pass ``False`` when it is switched off.

        Category listings omit items assigned to a mixed collection by default.
        ``include_mixed_hidden=True`` keeps them so composite views can apply
        their own visibility rules (for example built-in image collection cards).
        """
        if category == "bookmarks":
            return 0 if count_only else []
        if category in (None, "all"):
            category_filter: str | None = None
        elif category in FOLDER_CATEGORIES:
            category_filter = category
        else:
            raise LibraryError(f"Unknown category: {category}")
        if tag_match not in ("any", "all"):
            raise LibraryError(f"Unknown tag match mode: {tag_match}")
        if sort not in LIBRARY_SORTS:
            raise LibraryError(f"Unknown sort mode: {sort}")
        if (
            isinstance(rating_min, bool)
            or not isinstance(rating_min, int)
            or not 0 <= rating_min <= 5
        ):
            raise LibraryError("Rating filter must be an integer from 0 to 5")
        if availability not in ("all", "available", "offline", "missing"):
            raise LibraryError(f"Unknown availability filter: {availability}")
        if completion not in ("all", "finished", "unfinished"):
            raise LibraryError(f"Unknown completion filter: {completion}")
        if game_status not in FILTER_GAME_STATUSES:
            raise LibraryError(f"Unknown game status filter: {game_status}")
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
        ):
            raise LibraryError("Query limit must be a non-negative integer")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise LibraryError("Query offset must be a non-negative integer")
        selected_tag_ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        excluded_ids = list(dict.fromkeys(int(tag_id) for tag_id in excluded_tag_ids))
        roots = {root.id: root for root in self.list_roots()}
        offline_root_ids = tuple(root_id for root_id, root in roots.items() if not root.online)
        clauses: list[str] = []
        parameters: list[object] = []
        if category_filter is not None:
            clauses.append("library_items.category = ?")
            parameters.append(category_filter)
            # Members of mixed collections disappear from their original category
            # but remain visible in "all", search and stats.  Composite views
            # that rebuild their own visibility (for example image collection
            # cards) can ask for the unfiltered category explicitly.
            if not include_mixed_hidden:
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM mixed_nodes AS mixed_hidden "
                    "WHERE mixed_hidden.library_item_id = library_items.id)"
                )
        text = query.strip()
        fts_allowed: set[int] | None = None
        if text:
            pattern = f"%{escape_like(text)}%"
            with self.database.connection() as connection:
                fts_ids = search_entity_ids(connection, text, "item", include_text=include_text)
            if fts_ids is not None:
                if not fts_ids:
                    clauses.append("0")
                elif len(fts_ids) <= 500:
                    placeholders = ", ".join("?" for _ in fts_ids)
                    clauses.append(f"library_items.id IN ({placeholders})")
                    parameters.extend(sorted(fts_ids))
                else:
                    # Very common search terms can match more rows than SQLite's
                    # bound-variable limit; filter the candidate rows in Python.
                    fts_allowed = fts_ids
            else:
                # Short queries (trigram needs 3+ characters) and FTS failures
                # keep the original LIKE behavior, extended to metadata/tags.
                metadata_terms = " OR ".join(
                    self._effective_field_sql(field_name) + " LIKE ? ESCAPE '\\'"
                    for field_name in (
                        "title",
                        "original_title",
                        "creator",
                        "release_date",
                        "description",
                        "artists",
                        "voice_actors",
                    )
                )
                body_clause = ""
                if include_text:
                    body_clause = (
                        " OR EXISTS (SELECT 1 FROM library_text_search AS chunk "
                        "JOIN text_sources AS src "
                        "ON src.id = chunk.source_id "
                        "WHERE chunk.item_id = library_items.id "
                        "AND src.status = 'indexed' "
                        "AND chunk.text LIKE ? ESCAPE '\\')"
                    )
                clauses.append(
                    "(library_items.title LIKE ? ESCAPE '\\' "
                    "OR library_items.name LIKE ? ESCAPE '\\' "
                    f"OR {metadata_terms} "
                    "OR EXISTS (SELECT 1 FROM item_tags JOIN tags "
                    "ON tags.id = item_tags.tag_id WHERE item_tags.item_id = library_items.id "
                    "AND tags.name LIKE ? ESCAPE '\\') "
                    "OR EXISTS (SELECT 1 FROM item_tags JOIN tag_aliases "
                    "ON tag_aliases.tag_id = item_tags.tag_id "
                    "WHERE item_tags.item_id = library_items.id "
                    "AND tag_aliases.alias LIKE ? ESCAPE '\\')"
                    f"{body_clause})"
                )
                fallback_parameters: list[object] = [
                    pattern,
                    pattern,
                    *(pattern for _ in range(7)),
                    pattern,
                    pattern,
                ]
                if include_text:
                    fallback_parameters.append(pattern)
                parameters.extend(fallback_parameters)
        if selected_tag_ids:
            with self.database.connection() as connection:
                descendant_sets = descendant_tag_sets(connection, selected_tag_ids)
            if tag_match == "all":
                # Every selected tag must be matched by at least one tag in
                # its own subtree (the selected tag itself or a descendant).
                for root in selected_tag_ids:
                    subtree = sorted(descendant_sets.get(root, {root}))
                    placeholders = ", ".join("?" for _ in subtree)
                    clauses.append(
                        "EXISTS (SELECT 1 FROM item_tags "
                        "WHERE item_tags.item_id = library_items.id "
                        f"AND item_tags.tag_id IN ({placeholders}))"
                    )
                    parameters.extend(subtree)
            else:
                all_ids = (
                    sorted(set().union(*(values for values in descendant_sets.values())))
                    if descendant_sets
                    else []
                )
                if all_ids:
                    placeholders = ", ".join("?" for _ in all_ids)
                    clauses.append(
                        "EXISTS (SELECT 1 FROM item_tags "
                        "WHERE item_tags.item_id = library_items.id "
                        f"AND item_tags.tag_id IN ({placeholders}))"
                    )
                    parameters.extend(all_ids)
                else:
                    clauses.append("0")
        if excluded_ids:
            with self.database.connection() as connection:
                excluded_sets = descendant_tag_sets(connection, excluded_ids)
            excluded_all = (
                sorted(set().union(*(values for values in excluded_sets.values())))
                if excluded_sets
                else []
            )
            if excluded_all:
                placeholders = ", ".join("?" for _ in excluded_all)
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM item_tags "
                    "WHERE item_tags.item_id = library_items.id "
                    f"AND item_tags.tag_id IN ({placeholders}))"
                )
                parameters.extend(excluded_all)
        if favorites_only:
            clauses.append("library_items.favorite = 1")
        if rating_min > 0:
            clauses.append("library_items.rating >= ?")
            parameters.append(rating_min)
        for term_text, field_name in (
            (creator, "creator"),
            (artists, "artists"),
            (voice_actors, "voice_actors"),
        ):
            term = term_text.strip()
            if term:
                pattern = f"%{escape_like(term)}%"
                clauses.append(self._effective_field_sql(field_name) + " LIKE ? ESCAPE '\\'")
                parameters.append(pattern)
        release_expr = self._effective_field_sql("release_date")
        if year_from is not None:
            clauses.append(f"CAST(substr({release_expr}, 1, 4) AS INTEGER) >= ?")
            parameters.append(int(year_from))
        if year_to is not None:
            clauses.append(f"CAST(substr({release_expr}, 1, 4) AS INTEGER) <= ?")
            parameters.append(int(year_to))
        if completion == "finished":
            clauses.append(
                "EXISTS (SELECT 1 FROM playback_completion "
                "WHERE playback_completion.item_id = library_items.id)"
            )
        elif completion == "unfinished":
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM playback_completion "
                "WHERE playback_completion.item_id = library_items.id)"
            )
        if game_status == "unset":
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM game_progress "
                "WHERE game_progress.item_id = library_items.id)"
            )
        elif game_status != "all":
            clauses.append(
                "EXISTS (SELECT 1 FROM game_progress "
                "WHERE game_progress.item_id = library_items.id "
                "AND game_progress.status = ?)"
            )
            parameters.append(game_status)
        if availability != "all":
            online_ids = sorted(root_id for root_id, root in roots.items() if root.online)
            offline_ids = sorted(root_id for root_id, root in roots.items() if not root.online)
            if availability == "offline":
                if offline_ids:
                    placeholders = ", ".join("?" for _ in offline_ids)
                    clauses.append(f"library_items.root_id IN ({placeholders})")
                    parameters.extend(offline_ids)
                else:
                    clauses.append("0")
            else:
                if online_ids:
                    placeholders = ", ".join("?" for _ in online_ids)
                    clauses.append(f"library_items.root_id IN ({placeholders})")
                    parameters.extend(online_ids)
                else:
                    clauses.append("0")
                missing_sql = missing_item_predicate("library_items")
                clauses.append(f"NOT {missing_sql}" if availability == "available" else missing_sql)
        where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
        if count_only:
            with self.database.connection() as connection:
                if fts_allowed is None:
                    row = connection.execute(
                        "SELECT COUNT(*) " + _COUNT_FROM + where_sql, parameters
                    ).fetchone()
                    return int(row[0]) if row is not None else 0
                rows = connection.execute(_ITEM_SELECT + where_sql, parameters).fetchall()
                return sum(1 for row in rows if int(row["id"]) in fts_allowed)
        sql = _ITEM_SELECT + where_sql
        if fts_allowed is None and limit is not None:
            # Bounded pages sort in SQLite so only ``limit`` rows are
            # projected; full listings keep the faster Python sort below.
            with self.database.connection() as connection:
                connection.create_function("CASEFOLD", 1, _casefold_value, deterministic=True)
                sql += f" ORDER BY {order_by_sql(sort, offline_root_ids)} LIMIT ? OFFSET ?"
                parameters.extend((limit, offset))
                rows = connection.execute(sql, parameters).fetchall()
            items: list[LibraryItem] = []
            covers_dir = self.paths.covers_dir
            for row in rows:
                item = self._item_from_row(row, roots, covers_dir=covers_dir)
                if item is not None:
                    items.append(item)
            return items
        with self.database.connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        if fts_allowed is not None:
            rows = [row for row in rows if int(row["id"]) in fts_allowed]
        items = []
        covers_dir = self.paths.covers_dir
        for row in rows:
            item = self._item_from_row(row, roots, covers_dir=covers_dir)
            if item is not None:
                items.append(item)

        def default_key(item: LibraryItem):
            return (
                CATEGORY_ORDER.get(item.category, 99),
                item.effective_title.casefold(),
                item.name.casefold(),
                item.id,
            )

        if sort == "title":
            items.sort(
                key=lambda item: (item.effective_title.casefold(), item.name.casefold(), item.id)
            )
        elif sort == "title_desc":
            items.sort(
                key=lambda item: (item.effective_title.casefold(), item.name.casefold(), item.id),
                reverse=True,
            )
        elif sort == "category_desc":
            items.sort(
                key=lambda item: (
                    -CATEGORY_ORDER.get(item.category, 99),
                    item.effective_title.casefold(),
                    item.name.casefold(),
                    item.id,
                )
            )
        elif sort == "rating_desc":
            items.sort(key=lambda item: (-item.rating, *default_key(item)))
        elif sort == "rating_asc":
            items.sort(key=lambda item: (0 if item.rating else 1, item.rating, *default_key(item)))
        elif sort in ("status_asc", "status_desc"):
            status_rank = {"available": 0, "offline": 1, "missing": 2}
            sign = 1 if sort == "status_asc" else -1
            items.sort(
                key=lambda item: (sign * status_rank.get(item.availability, 2), *default_key(item))
            )
        elif sort == "game_status":
            items.sort(
                key=lambda item: (
                    item.game_status is None,
                    GAME_PROGRESS_SORT_RANK.get(item.game_status or "", 99),
                    *default_key(item),
                )
            )
        elif sort == "game_recent":
            items.sort(key=default_key)
            items.sort(key=lambda item: item.game_last_started_at or "", reverse=True)
        else:
            items.sort(key=default_key)
            if sort == "recent":
                items.sort(key=lambda item: item.indexed_at, reverse=True)
            elif sort == "modified":
                items.sort(key=lambda item: item.modified_ns or 0, reverse=True)
            elif sort == "modified_asc":
                items.sort(
                    key=lambda item: (
                        item.modified_ns is None,
                        item.modified_ns or 0,
                        *default_key(item),
                    )
                )
            elif sort == "size":
                items.sort(
                    key=lambda item: item.size_bytes if item.size_bytes is not None else -1,
                    reverse=True,
                )
            elif sort == "size_asc":
                items.sort(
                    key=lambda item: (
                        item.size_bytes is None,
                        item.size_bytes or 0,
                        *default_key(item),
                    )
                )
            elif sort == "favorite_first":
                items.sort(key=lambda item: 0 if item.is_favorite else 1)
            elif sort == "favorite_last":
                items.sort(key=lambda item: 1 if item.is_favorite else 0)
        if limit is not None:
            return items[offset : offset + limit]
        return items[offset:]

    def query_items_page(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int = 500,
        offset: int = 0,
    ) -> CatalogPage:
        """Return one page plus the full matching total (SQL-side count)."""
        if category == "bookmarks":
            return CatalogPage([], 0)
        if sort not in LIBRARY_SORTS:
            raise LibraryError(f"Unknown sort mode: {sort}")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise LibraryError("Query limit must be a non-negative integer")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise LibraryError("Query offset must be a non-negative integer")
        items = self.list_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=tag_match,
            favorites_only=favorites_only,
            sort=sort,
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=creator,
            artists=artists,
            voice_actors=voice_actors,
            availability=availability,
            completion=completion,
            game_status=game_status,
            include_mixed_hidden=include_mixed_hidden,
            include_text=include_text,
            limit=limit,
            offset=offset,
        )
        total = self.count_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=tag_match,
            favorites_only=favorites_only,
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=creator,
            artists=artists,
            voice_actors=voice_actors,
            availability=availability,
            completion=completion,
            game_status=game_status,
            include_mixed_hidden=include_mixed_hidden,
            include_text=include_text,
        )
        return CatalogPage(items, total)

    def count_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
    ) -> int:
        """Count matching items with one SQL count (or filtered rows for rare FTS terms)."""
        return self.list_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=tag_match,
            favorites_only=favorites_only,
            sort="default",
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=creator,
            artists=artists,
            voice_actors=voice_actors,
            availability=availability,
            completion=completion,
            game_status=game_status,
            include_mixed_hidden=include_mixed_hidden,
            include_text=include_text,
            count_only=True,
        )

    def set_rating(self, item_id: int, rating: int) -> int:
        """Set the 0-5 star personal rating for one media item."""
        if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= 5:
            raise LibraryError("Rating must be an integer from 0 to 5")
        with self.database.connection() as connection:
            cursor = connection.execute(
                "UPDATE library_items SET rating = ? WHERE id = ?",
                (rating, int(item_id)),
            )
            connection.commit()
            if cursor.rowcount == 0:
                raise LibraryError("Library item not found")
        return rating

    def set_favorite(self, item_id: int, favorite: bool) -> bool:
        with self.database.connection() as connection:
            cursor = connection.execute(
                "UPDATE library_items SET favorite = ? WHERE id = ?",
                (int(bool(favorite)), int(item_id)),
            )
            connection.commit()
            if cursor.rowcount == 0:
                raise LibraryError("Library item not found")
        return bool(favorite)

    def counts_by_category(self) -> dict[str, int]:
        counts: dict[str, int] = dict.fromkeys(FOLDER_CATEGORIES, 0)
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT library_items.category AS category, COUNT(*) AS count
                FROM library_items
                JOIN library_roots AS active_root
                    ON active_root.id = library_items.root_id
                    AND active_root.removed_at IS NULL
                WHERE NOT EXISTS (
                    SELECT 1 FROM mixed_nodes AS mixed_hidden
                    WHERE mixed_hidden.library_item_id = library_items.id
                )
                GROUP BY library_items.category
                """
            ).fetchall()
            total_row = connection.execute(
                """
                SELECT COUNT(*) AS count FROM library_items
                JOIN library_roots AS active_root
                    ON active_root.id = library_items.root_id
                    AND active_root.removed_at IS NULL
                """
            ).fetchone()
        for row in rows:
            category = str(row["category"])
            if category in counts:
                counts[category] = int(row["count"])
        counts["all"] = int(total_row["count"]) if total_row is not None else 0
        return counts

    def hidden_counts_by_category(self) -> dict[str, int]:
        """Return how many library items each category hides due to mixed membership."""
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT li.category AS category, COUNT(*) AS count
                FROM mixed_nodes AS mn
                JOIN library_items AS li ON li.id = mn.library_item_id
                JOIN library_roots AS active_root
                    ON active_root.id = li.root_id
                    AND active_root.removed_at IS NULL
                GROUP BY li.category
                """
            ).fetchall()
        return {str(row["category"]): int(row["count"]) for row in rows}

    def hidden_library_item_ids(self) -> set[int]:
        """Return catalog item ids hidden from original categories by mixed membership."""
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT library_item_id FROM mixed_nodes WHERE library_item_id IS NOT NULL"
            ).fetchall()
        return {int(row["library_item_id"]) for row in rows}

    def catalog_stats(self) -> LibraryStats:
        """Aggregate whole-library totals without materialising every item.

        Availability mirrors :meth:`list_items`: an item is offline while its
        root volume is unavailable, otherwise it is missing when either missing
        marker says it was removed. Bookmark and inbox entries are not included.
        """
        roots = {root.id: root for root in self.list_roots()}
        with self.database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT root_id, favorite,
                       CASE WHEN {missing_item_predicate()} THEN 1 ELSE 0 END
                           AS effective_missing,
                       COUNT(*) AS count, COALESCE(SUM(size_bytes), 0) AS size
                FROM library_items
                GROUP BY root_id, effective_missing, favorite
                """
            ).fetchall()
        total = available = offline = missing = favorites = size_bytes = 0
        for row in rows:
            root = roots.get(int(row["root_id"]))
            if root is None:
                continue
            count = int(row["count"])
            total += count
            size_bytes += int(row["size"])
            if int(row["favorite"]):
                favorites += count
            if not root.online:
                offline += count
            elif row["effective_missing"]:
                missing += count
            else:
                available += count
        return LibraryStats(
            total=total,
            available=available,
            offline=offline,
            missing=missing,
            favorites=favorites,
            size_bytes=size_bytes,
        )
