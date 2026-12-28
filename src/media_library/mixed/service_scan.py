"""Behavioural mixin extracted from MixedCollectionService (service.py)."""

from __future__ import annotations

import logging
import os
import sqlite3
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..filesystem import entry_lstat, entry_stat, is_link_or_reparse
from ..library import is_ignored_name
from ..path_identity import extension_key, natural_key, normalize_relative_key
from .models import (
    MixedCollectionError,
    MixedCollectionNotFound,
    MixedIgnoredPath,
    MixedScanCancelled,
    MixedScanReport,
    MixedValidationError,
)
from .service_common import (
    _EXTENSION_CATEGORIES,
    _INSERT_MANAGED_NODE_SQL,
    _UPDATE_MANAGED_NODE_SQL,
    _choose_directory_category,
    _file_category,
    _source_key,
    _utc_now,
)


@dataclass(slots=True)
class _TopDiscovery:
    """Top-level discovery split into safe entries, ignore count and errors."""

    discovered: dict[str, os.DirEntry[str]]
    kinds: dict[str, str]
    ignored: int
    preserved: set[str]
    errors: list[str]


class MixedScanMixin:
    """Methods of MixedCollectionService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _transaction: Any
        database: Any
        root: Any

    def ensure_root(self) -> Path:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise MixedCollectionError(
                f"Could not create mixed collections folder {self.root}: {exc}"
            ) from exc
        if not self.root.is_dir():
            raise MixedCollectionError(f"Mixed collections path is not a folder: {self.root}")
        return self.root

    def list_ignored_paths(self) -> list[MixedIgnoredPath]:
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM mixed_ignored_paths ORDER BY relative_path COLLATE NOCASE, path_key"
            ).fetchall()
        return [
            MixedIgnoredPath(
                path_key=str(row["path_key"]),
                relative_path=str(row["relative_path"]),
                kind=str(row["kind"]),
                ignored_at=str(row["ignored_at"]),
            )
            for row in rows
        ]

    def restore_ignored_path(self, path_key: str) -> MixedScanReport:
        if not isinstance(path_key, str) or not path_key:
            raise MixedValidationError("Ignored path key must be non-empty text.")
        with self._transaction() as connection:
            connection.execute("DELETE FROM mixed_ignored_paths WHERE path_key = ?", (path_key,))
        return self.scan()

    def _read_ignored(self, connection: sqlite3.Connection) -> dict[str, str]:
        return {
            str(row["path_key"]): str(row["kind"])
            for row in connection.execute("SELECT path_key, kind FROM mixed_ignored_paths")
        }

    def _walk_collection(
        self,
        source_dir: Path,
        collection_key: str,
        ignored: dict[str, str],
        is_cancelled: Callable[[], bool] | None,
    ) -> tuple[list[dict[str, object]], str | None]:
        """Collect managed nodes for a folder collection.

        Returns ``(nodes, error)``.  An unreadable directory anywhere in the
        tree returns an error and leaves the collection untouched so a transient
        permission problem never deletes index records.
        """
        nodes: list[dict[str, object]] = []
        pending: list[tuple[Path, str]] = [(source_dir, "")]
        directory_categories: dict[str, set[str]] = {"": set()}
        while pending:
            if is_cancelled is not None and is_cancelled():
                raise MixedScanCancelled("Mixed collection scan was cancelled.")
            directory, relative_dir = pending.pop()
            depth = relative_dir.count("/") + 2 if relative_dir else 1
            parent_key = relative_dir
            current_categories = directory_categories.setdefault(relative_dir, set())
            try:
                with os.scandir(directory) as iterator:
                    entries = list(iterator)
            except OSError as exc:
                return [], f"Cannot read {directory}: {exc}"
            entries.sort(key=lambda entry: natural_key(entry.name))
            for entry in entries:
                if is_cancelled is not None and is_cancelled():
                    raise MixedScanCancelled("Mixed collection scan was cancelled.")
                name = entry.name
                if is_ignored_name(name):
                    continue
                relative = f"{relative_dir}/{name}" if relative_dir else name
                if ignored:
                    child_key = f"{collection_key}/{relative.casefold()}"
                    if child_key in ignored:
                        continue
                info = entry_stat(entry)
                if info is None:
                    continue
                if stat.S_ISDIR(info.st_mode):
                    directory_categories.setdefault(relative, set())
                    node: dict[str, object] = {
                        "relative_path": relative,
                        "path_key": relative.casefold(),
                        "name": name,
                        "category": "mixed",
                        "kind": "folder",
                        "size_bytes": None,
                        "modified_ns": int(info.st_mtime_ns),
                        "parent_key": parent_key,
                        "depth": depth,
                    }
                    nodes.append(node)
                    pending.append((Path(entry.path), relative))
                elif stat.S_ISREG(info.st_mode):
                    extension = extension_key(name)
                    category = _EXTENSION_CATEGORIES.get(extension)
                    if category is None:
                        continue
                    node = {
                        "relative_path": relative,
                        "path_key": relative.casefold(),
                        "name": name,
                        "category": category,
                        "kind": extension or "file",
                        "size_bytes": int(info.st_size),
                        "modified_ns": int(info.st_mtime_ns),
                        "parent_key": parent_key,
                        "depth": depth,
                    }
                    nodes.append(node)
                    current_categories.add(category)
        # Propagate file categories upward to infer folder categories.
        for relative in sorted(
            directory_categories, key=lambda text: text.count("/"), reverse=True
        ):
            parent = relative.rsplit("/", 1)[0] if "/" in relative else ""
            if relative:
                directory_categories.setdefault(parent, set()).update(
                    directory_categories[relative]
                )
        for node in nodes:
            if node["kind"] == "folder":
                relative = str(node["relative_path"])
                node["category"] = _choose_directory_category(
                    directory_categories.get(relative, set())
                )
        # The scan orders nodes once by (depth, natural relative path) before
        # writing, so sorting here again only repeated regex work.
        return nodes, None

    def _discover_top_entries(
        self,
        top_entries: list[os.DirEntry[str]],
        existing_by_key: dict[str, Any],
        ignored: dict[str, str],
    ) -> _TopDiscovery:
        discovered: dict[str, os.DirEntry[str]] = {}
        discovered_kind: dict[str, str] = {}
        ignored_count = 0
        preserved: set[str] = set()
        errors: list[str] = []
        for entry in top_entries:
            name = entry.name
            if is_ignored_name(name):
                continue
            key = _source_key(name)
            info = entry_lstat(entry)
            if info is None:
                # Permission/transient stat failure: never treat it as a
                # confirmed removal of an existing collection.
                preserved.add(key)
                errors.append(f"Cannot inspect top-level entry {name}")
                continue
            if is_link_or_reparse(info):
                preserved.add(key)
                errors.append(f"Skipping linked or reparse top-level entry {name}")
                continue
            if stat.S_ISDIR(info.st_mode):
                kind = "folder"
            elif stat.S_ISREG(info.st_mode):
                if _file_category(name) is None:
                    continue
                kind = "loose_file"
            else:
                preserved.add(key)
                errors.append(f"Unsupported top-level entry type {name}")
                continue
            if key in ignored and not (key in existing_by_key and ignored[key] == "member"):
                ignored_count += 1
                continue
            discovered[key] = entry
            discovered_kind[key] = kind
        return _TopDiscovery(discovered, discovered_kind, ignored_count, preserved, errors)

    @staticmethod
    def _remove_missing_collections(
        connection: sqlite3.Connection,
        existing_by_key: dict[str, Any],
        discovered: dict[str, os.DirEntry[str]],
        ignored: dict[str, str],
        preserved: set[str] | None = None,
    ) -> tuple[int, int]:
        removed = 0
        ignored_count = 0
        for key, row in list(existing_by_key.items()):
            if key in discovered or (preserved is not None and key in preserved):
                continue
            if key in ignored:
                ignored_count += 1
            collection_id = int(row["id"])
            connection.execute("DELETE FROM mixed_collections WHERE id = ?", (collection_id,))
            existing_by_key.pop(key, None)
            removed += 1
        return removed, ignored_count

    @staticmethod
    def _upsert_collection(
        connection: sqlite3.Connection,
        key: str,
        entry: os.DirEntry[str],
        kind: str,
        existing_by_key: dict[str, Any],
        now: str,
    ) -> tuple[int, bool, int, int]:
        relative_path = normalize_relative_key(entry.name)
        existing = existing_by_key.get(key)
        created = removed = 0
        if existing is not None and str(existing["source_kind"]) != kind:
            # A file/folder replaced the old entry: treat as removal + new collection.
            connection.execute("DELETE FROM mixed_collections WHERE id = ?", (int(existing["id"]),))
            existing_by_key.pop(key, None)
            removed += 1
            existing = None
        if existing is None:
            display_name = entry.name if kind == "folder" else (Path(entry.name).stem or entry.name)
            cursor = connection.execute(
                """
                INSERT INTO mixed_collections (
                    name, source_kind, source_relpath, source_key,
                    ordering_mode, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'natural', ?, ?)
                """,
                (display_name, kind, relative_path, key, now, now),
            )
            collection_id = int(cursor.lastrowid or 0)
            created = 1
            changed = True
            existing = connection.execute(
                "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
            ).fetchone()
            existing_by_key[key] = existing
            return collection_id, changed, created, removed
        collection_id = int(existing["id"])
        changed = False
        # Case-only external renames keep the collection identity.
        new_name = entry.name if kind == "folder" else str(existing["name"])
        if str(existing["source_relpath"]) != relative_path or str(existing["name"]) != new_name:
            connection.execute(
                """
                UPDATE mixed_collections
                SET name = ?, source_relpath = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, relative_path, now, collection_id),
            )
            changed = True
        return collection_id, changed, created, removed

    @staticmethod
    def _sync_loose_file(
        connection: sqlite3.Connection,
        collection_id: int,
        key: str,
        entry: os.DirEntry[str],
        relative_path: str,
        ignored: dict[str, str],
        now: str,
        collection_changed: bool,
    ) -> int:
        category = _file_category(entry.name) or "mixed"
        old_nodes = connection.execute(
            "SELECT id FROM mixed_nodes WHERE collection_id = ? AND source_kind = 'managed'",
            (collection_id,),
        ).fetchall()
        info = entry.stat(follow_symlinks=False)
        member_key = f"{key}::member"
        if member_key in ignored:
            connection.execute(
                "DELETE FROM mixed_nodes WHERE collection_id = ? AND source_kind = 'managed'",
                (collection_id,),
            )
            if old_nodes and not collection_changed:
                return 1
            return 0
        row = connection.execute(
            """
            SELECT id FROM mixed_nodes
            WHERE collection_id = ? AND source_kind = 'managed' AND path_key = ?
            """,
            (collection_id, relative_path.casefold()),
        ).fetchone()
        if row is None:
            connection.execute(
                """
                INSERT INTO mixed_nodes (
                    collection_id, parent_id, source_kind, relative_path, path_key,
                    name, category, kind, size_bytes, modified_ns,
                    sort_order, added_at, updated_at
                ) VALUES (?, NULL, 'managed', ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    collection_id,
                    relative_path,
                    relative_path.casefold(),
                    entry.name,
                    category,
                    Path(entry.name).suffix.lower().lstrip(".") or "file",
                    int(info.st_size),
                    int(info.st_mtime_ns),
                    now,
                    now,
                ),
            )
        else:
            connection.execute(
                """
                UPDATE mixed_nodes
                SET name = ?, category = ?, size_bytes = ?,
                    modified_ns = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    entry.name,
                    category,
                    int(info.st_size),
                    int(info.st_mtime_ns),
                    now,
                    int(row["id"]),
                ),
            )
        return 0

    def _sync_folder_collection(
        self,
        connection: sqlite3.Connection,
        collection_id: int,
        key: str,
        entry: os.DirEntry[str],
        ignored: dict[str, str],
        is_cancelled: Callable[[], bool] | None,
        now: str,
        collection_changed: bool,
    ) -> tuple[int, str | None]:
        collection_row = connection.execute(
            "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
        ).fetchone()
        if collection_row is None:
            raise MixedCollectionNotFound(f"Mixed collection {collection_id} does not exist.")
        nodes, walk_error = self._walk_collection(Path(entry.path), key, ignored, is_cancelled)
        if walk_error is not None:
            return 0, walk_error
        old_rows = connection.execute(
            "SELECT * FROM mixed_nodes WHERE collection_id = ? AND source_kind = 'managed'",
            (collection_id,),
        ).fetchall()
        old_by_key = {str(row["path_key"]): row for row in old_rows}
        seen_keys: set[str] = set()
        parent_ids: dict[str, int | None] = {"": None}
        max_root_row = connection.execute(
            """
            SELECT COALESCE(MAX(sort_order), -1) AS max_order
            FROM mixed_nodes
            WHERE collection_id = ? AND parent_id IS NULL
            """,
            (collection_id,),
        ).fetchone()
        next_root_order = int(max_root_row["max_order"]) + 1
        manual = str(collection_row["ordering_mode"]) == "manual"
        ordered_nodes = sorted(
            nodes,
            key=lambda node: (
                int(str(node["depth"])),
                natural_key(str(node["relative_path"])),
            ),
        )
        # File inserts dominate large collections.  Batch them with
        # executemany; only new folders need an immediate rowid because
        # their children in the next depth reference it as parent_id.
        pending_inserts: list[tuple[object, ...]] = []
        pending_updates: list[tuple[object, ...]] = []
        node_changed = False
        for node in ordered_nodes:
            path_key = str(node["path_key"])
            seen_keys.add(path_key)
            parent_key = str(node["parent_key"])
            parent_id = parent_ids.get(parent_key)
            old_row = old_by_key.get(path_key)
            if old_row is None:
                order = next_root_order if (parent_key == "" and manual) else 0
                if parent_key == "" and manual:
                    next_root_order += 1
                values = (
                    collection_id,
                    parent_id,
                    str(node["relative_path"]),
                    path_key,
                    str(node["name"]),
                    str(node["category"]),
                    str(node["kind"]),
                    node["size_bytes"],
                    node["modified_ns"],
                    order,
                    now,
                    now,
                )
                if str(node["kind"]) == "folder":
                    cursor = connection.execute(_INSERT_MANAGED_NODE_SQL, values)
                    parent_ids[path_key] = int(cursor.lastrowid or 0)
                else:
                    pending_inserts.append(values)
                node_changed = True
            else:
                new_id = int(old_row["id"])
                parent_ids[path_key] = new_id
                differs = (
                    old_row["parent_id"] != parent_id
                    or str(old_row["name"]) != str(node["name"])
                    or str(old_row["category"]) != str(node["category"])
                    or str(old_row["kind"]) != str(node["kind"])
                    or old_row["size_bytes"] != node["size_bytes"]
                    or old_row["modified_ns"] != node["modified_ns"]
                    or old_row["relative_path"] != node["relative_path"]
                )
                if differs:
                    pending_updates.append(
                        (
                            parent_id,
                            str(node["relative_path"]),
                            str(node["name"]),
                            str(node["category"]),
                            str(node["kind"]),
                            node["size_bytes"],
                            node["modified_ns"],
                            now,
                            new_id,
                        )
                    )
                    node_changed = True
        if pending_inserts:
            connection.executemany(_INSERT_MANAGED_NODE_SQL, pending_inserts)
        if pending_updates:
            connection.executemany(_UPDATE_MANAGED_NODE_SQL, pending_updates)
        stale = [str(row["path_key"]) for row in old_rows if str(row["path_key"]) not in seen_keys]
        if stale:
            connection.executemany(
                "DELETE FROM mixed_nodes "
                "WHERE collection_id = ? AND source_kind = 'managed' AND path_key = ?",
                [(collection_id, key_) for key_ in stale],
            )
            node_changed = True
        # A folder collection whose root is present is always current.
        connection.execute(
            "UPDATE mixed_collections SET updated_at = ? WHERE id = ?",
            (now, collection_id),
        )
        return (1 if node_changed and not collection_changed else 0), None

    def scan(
        self,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> MixedScanReport:
        """Refresh filesystem-backed mixed collections.

        Offline/unreadable roots and unreadable subdirectories never remove
        existing rows.  No media file is written, renamed, or deleted.
        """
        root = self.ensure_root()
        if is_cancelled is not None and is_cancelled():
            raise MixedScanCancelled("Mixed collection scan was cancelled.")
        try:
            with os.scandir(root) as iterator:
                top_entries = list(iterator)
        except OSError as exc:
            logger.warning("Cannot read mixed collections folder %s: %s", root, exc)
            return MixedScanReport(root=str(root), errors=(f"Cannot read mixed folder: {exc}",))
        top_entries.sort(key=lambda entry: natural_key(entry.name))
        now = _utc_now()
        created = removed = updated = ignored_count = scanned = 0
        errors: list[str] = []
        with self._transaction() as connection:
            ignored = self._read_ignored(connection)
            existing_rows = connection.execute(
                "SELECT * FROM mixed_collections ORDER BY id"
            ).fetchall()
            existing_by_key = {str(row["source_key"]): row for row in existing_rows}
            top = self._discover_top_entries(top_entries, existing_by_key, ignored)
            discovered = top.discovered
            discovered_kind = top.kinds
            ignored_count = top.ignored
            errors.extend(top.errors)
            removed, extra_ignored = self._remove_missing_collections(
                connection, existing_by_key, discovered, ignored, top.preserved
            )
            ignored_count += extra_ignored

            for key, entry in discovered.items():
                if is_cancelled is not None and is_cancelled():
                    raise MixedScanCancelled("Mixed collection scan was cancelled.")
                scanned += 1
                kind = discovered_kind[key]
                relative_path = normalize_relative_key(entry.name)
                collection_id, changed, created_delta, removed_delta = self._upsert_collection(
                    connection, key, entry, kind, existing_by_key, now
                )
                created += created_delta
                removed += removed_delta
                if changed:
                    updated += 1
                if kind == "loose_file":
                    updated += self._sync_loose_file(
                        connection,
                        collection_id,
                        key,
                        entry,
                        relative_path,
                        ignored,
                        now,
                        changed,
                    )
                    continue
                delta, error = self._sync_folder_collection(
                    connection,
                    collection_id,
                    key,
                    entry,
                    ignored,
                    is_cancelled,
                    now,
                    changed,
                )
                if error is not None:
                    errors.append(error)
                    continue
                updated += delta

        report = MixedScanReport(
            root=str(root),
            scanned=scanned,
            created=created,
            removed=removed,
            updated=updated,
            ignored=ignored_count,
            errors=tuple(errors),
        )
        logger.info(
            "Mixed collection scan finished: %s scanned, %s created, %s updated, %s removed",
            report.scanned,
            report.created,
            report.updated,
            report.removed,
        )
        return report


logger = logging.getLogger(__name__)
