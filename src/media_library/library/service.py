"""Library folders, top-level scanning, and searchable catalog persistence."""

from __future__ import annotations

import logging
import os
import sqlite3
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..database import Database
from ..filesystem import entry_lstat, is_link_or_reparse
from ..metadata.local_sources import discover_local_cover
from ..paths import AppPaths
from ..progress_rekey import rekey_single_file_progress
from ..scan_rules import ScanRules, ScanRulesError
from ..search_index import insert_items, remove_items, sync_items
from .models import (
    CATEGORY_FOLDER_NAMES,
    CATEGORY_ORDER,
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryScanCancelled,
    RootRecord,
    RootScanResult,
    ScanReport,
    is_ignored_name,
    missing_item_predicate,
)
from .service_common import (
    SEED_META_KEY,
    _require_lastrowid,
    _utc_now,
)
from .service_queries import LibraryQueryMixin
from .service_rows import LibraryRowsMixin
from .volumes import VolumeResolver, WindowsVolumeResolver

logger = logging.getLogger(__name__)


class LibraryService(LibraryQueryMixin, LibraryRowsMixin):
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

    def scan(
        self,
        categories: Sequence[str] | None = None,
        root_ids: Sequence[int] | None = None,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> ScanReport:
        """Refresh top-level entries for selected roots; keep offline history."""
        if is_cancelled is not None and is_cancelled():
            raise LibraryScanCancelled("Library scan was cancelled before it started.")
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
            results = []
            for row in targets:
                if is_cancelled is not None and is_cancelled():
                    raise LibraryScanCancelled("Library scan was cancelled between roots.")
                results.append(self._scan_root(connection, row, is_cancelled=is_cancelled))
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

    def _scan_root(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> RootScanResult:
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
            if is_cancelled is not None and is_cancelled():
                raise LibraryScanCancelled("Library scan was cancelled before updating a root.")
            connection.execute("BEGIN IMMEDIATE")
            old_rows = connection.execute(
                """
                SELECT li.id, li.relative_path, li.name, li.title, li.kind, li.category,
                       li.size_bytes, li.modified_ns, li.is_missing, li.is_ignored,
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
            # Search rows are removed when an item becomes ignored and
            # reinserted when it becomes visible again.  Catalog rows and all
            # related data are kept: ignoring only changes visibility.
            removed_search_ids: list[int] = []
            for old_row in old_rows:
                old_id = int(old_row["id"])
                relative = str(old_row["relative_path"])
                if ignored(relative):
                    if not bool(old_row["is_ignored"]):
                        connection.execute(
                            "UPDATE library_items SET is_ignored = 1 WHERE id = ?", (old_id,)
                        )
                        removed_search_ids.append(old_id)
                elif bool(old_row["is_ignored"]):
                    connection.execute(
                        "UPDATE library_items SET is_ignored = 0 WHERE id = ?", (old_id,)
                    )
                    changed_search_ids.append(old_id)
            indexed = 0
            added = 0
            updated = 0
            skipped = 0
            failed = 0
            seen_item_ids: set[int] = set()
            cover_listing_cache: dict[Path, dict[str, str]] = {}
            for entry in entries:
                if is_cancelled is not None and is_cancelled():
                    raise LibraryScanCancelled("Library scan was cancelled while reading a root.")
                if ignored(entry.name):
                    skipped += 1
                    continue
                info = entry_lstat(entry)
                if info is None:
                    failed += 1
                    logger.warning(
                        "Skipping unreadable top-level entry %s in root %s",
                        entry.name,
                        root_id,
                    )
                    continue
                if is_link_or_reparse(info):
                    skipped += 1
                    logger.warning(
                        "Skipping linked or reparse top-level entry %s in root %s",
                        entry.name,
                        root_id,
                    )
                    continue
                is_directory = stat.S_ISDIR(info.st_mode)
                name = entry.name
                kind = (
                    "folder" if is_directory else (Path(name).suffix.lower().lstrip(".") or "file")
                )
                title = name if is_directory else (Path(name).stem or name)
                size_bytes = None if is_directory else int(info.st_size)
                modified_ns = int(info.st_mtime_ns)
                match = existing.get(name.casefold())
                if match is not None:
                    item_id = int(match["id"])
                    seen_item_ids.add(item_id)
                    was_missing = bool(match["is_missing"])
                    was_ignored = bool(match["is_ignored"])
                    search_changed = (
                        was_ignored
                        or str(match["relative_path"]) != name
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
                                missing_at = NULL, is_ignored = 0, indexed_at = ?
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
                        if (
                            str(match["kind"]) != "folder"
                            and kind != "folder"
                            and str(match["relative_path"]) != name
                        ):
                            rekey_single_file_progress(
                                connection,
                                item_id,
                                new_relative_path=name,
                                new_full_path=Path(entry.path),
                                strict=False,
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
                        and not was_ignored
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
            if removed_search_ids:
                remove_items(connection, removed_search_ids)
            if changed_search_ids:
                sync_items(connection, list(dict.fromkeys(changed_search_ids)))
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
                "UPDATE library_items SET indexed_at = ? WHERE root_id = ? "
                "AND is_ignored = 0 AND " + "NOT " + missing_item_predicate("library_items"),
                (now, root_id),
            )
            missing_row = connection.execute(
                "SELECT COUNT(*) AS count FROM library_items WHERE root_id = ? "
                "AND is_ignored = 0 AND " + missing_item_predicate(),
                (root_id,),
            ).fetchone()
            missing_count = int(missing_row["count"]) if missing_row else 0
            connection.execute(
                "UPDATE library_roots SET last_scan_at = ?, last_scan_error = NULL WHERE id = ?",
                (now, root_id),
            )
            if is_cancelled is not None and is_cancelled():
                raise LibraryScanCancelled("Library scan was cancelled before committing a root.")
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
        except LibraryScanCancelled:
            connection.rollback()
            raise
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
