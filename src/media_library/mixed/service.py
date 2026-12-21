"""Read-only scanning and local metadata for independent mixed collections."""

from __future__ import annotations

import logging
import os
import sqlite3
import stat
from collections.abc import Callable, Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from ..database import Database
from ..filesystem import entry_stat
from ..library import FOLDER_CATEGORIES, LibraryItem, LibraryService, is_ignored_name
from ..media_files import CATEGORY_MEDIA_EXTENSIONS, MEDIA_EXTENSION_CATEGORIES
from ..path_identity import extension_key, is_within, natural_key, normalize_relative_key
from ..paths import AppPaths
from .models import (
    MixedCollection,
    MixedCollectionError,
    MixedCollectionNotFound,
    MixedIgnoredPath,
    MixedMember,
    MixedMembershipError,
    MixedScanCancelled,
    MixedScanReport,
    MixedValidationError,
)

logger = logging.getLogger(__name__)

_WINDOWS_BAD_CHARS = frozenset('<>:"/\\|?*')
_WINDOWS_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_CATEGORY_EXTENSIONS = {**CATEGORY_MEDIA_EXTENSIONS, "games": frozenset({"exe"})}
_EXTENSION_CATEGORIES = {**MEDIA_EXTENSION_CATEGORIES, "exe": "games"}
_INSERT_MANAGED_NODE_SQL = """
    INSERT INTO mixed_nodes (
        collection_id, parent_id, source_kind, relative_path, path_key,
        name, category, kind, size_bytes, modified_ns,
        sort_order, added_at, updated_at
    ) VALUES (?, ?, 'managed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
_UPDATE_MANAGED_NODE_SQL = """
    UPDATE mixed_nodes SET
        parent_id = ?, relative_path = ?, name = ?, category = ?,
        kind = ?, size_bytes = ?, modified_ns = ?, updated_at = ?
    WHERE id = ?
"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _file_category(name: str) -> str | None:
    return _EXTENSION_CATEGORIES.get(extension_key(name))


def _normalize_member_category(category: str) -> str:
    if category == "anime":
        return "videos"
    if category in _CATEGORY_EXTENSIONS:
        return category
    return "mixed"


def _validate_collection_name(name: object) -> str:
    if not isinstance(name, str):
        raise MixedValidationError("Mixed collection name must be text.")
    cleaned = name.strip()
    if not cleaned:
        raise MixedValidationError("Mixed collection name cannot be empty.")
    if cleaned in {".", ".."} or cleaned.endswith((".", " ")):
        raise MixedValidationError("Mixed collection name is not a valid folder name.")
    if any(char in _WINDOWS_BAD_CHARS or ord(char) < 32 for char in cleaned):
        raise MixedValidationError("Mixed collection name contains invalid characters.")
    if cleaned.casefold() in _WINDOWS_RESERVED:
        raise MixedValidationError("Mixed collection name is reserved by Windows.")
    if cleaned.startswith("."):
        raise MixedValidationError("Mixed collection name cannot start with a dot.")
    return cleaned


def _coerce_id(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MixedValidationError(f"{label} must be an integer.")
    return value


def _normalize_ids(values: Iterable[int], label: str) -> list[int]:
    if isinstance(values, (str, bytes)):
        raise MixedValidationError(f"{label} must be an iterable of integers.")
    result: list[int] = []
    seen: set[int] = set()
    for value in values:
        item_id = _coerce_id(value, label)
        if item_id not in seen:
            seen.add(item_id)
            result.append(item_id)
    return result


def _source_key(relative_path: str) -> str:
    return normalize_relative_key(relative_path).casefold()


def _choose_directory_category(categories: set[str]) -> str:
    if not categories:
        return "mixed"
    if len(categories) == 1:
        return next(iter(categories))
    if "games" in categories:
        return "games"
    if "videos" in categories:
        return "videos"
    return "mixed"


class MixedCollectionService:
    """Owns mixed collections; never moves or deletes media files."""

    def __init__(self, database: Database, paths: AppPaths, library: LibraryService) -> None:
        self.database = database
        self.paths = paths
        self.library = library
        self.root = paths.mixed_collections_dir
        self._revision = 0

    @property
    def revision(self) -> int:
        """Monotonic write revision used to cache membership lookups in the UI."""
        return self._revision

    @contextmanager
    def _transaction(self):
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
                self._revision += 1
            except Exception:
                connection.rollback()
                raise
        finally:
            connection.close()

    # ------------------------------------------------------------------ directory/root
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

    # ------------------------------------------------------------------ binding/scans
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
        changed_ids: list[int] = []
        with self._transaction() as connection:
            ignored = self._read_ignored(connection)
            existing_rows = connection.execute(
                "SELECT * FROM mixed_collections ORDER BY id"
            ).fetchall()
            existing_by_key = {str(row["source_key"]): row for row in existing_rows}
            discovered: dict[str, os.DirEntry[str]] = {}
            discovered_kind: dict[str, str] = {}
            for entry in top_entries:
                name = entry.name
                if is_ignored_name(name):
                    continue
                info = entry_stat(entry)
                if info is None:
                    continue
                is_dir = stat.S_ISDIR(info.st_mode)
                is_file = stat.S_ISREG(info.st_mode)
                if is_dir:
                    kind = "folder"
                elif is_file and _file_category(name) is not None:
                    kind = "loose_file"
                else:
                    continue
                key = _source_key(name)
                if key in ignored and not (key in existing_by_key and ignored[key] == "member"):
                    ignored_count += 1
                    continue
                discovered[key] = entry
                discovered_kind[key] = kind

            # Remove collections whose filesystem entry disappeared or became ignored.
            for key, row in list(existing_by_key.items()):
                if key in discovered:
                    continue
                if key in ignored:
                    ignored_count += 1
                collection_id = int(row["id"])
                connection.execute("DELETE FROM mixed_collections WHERE id = ?", (collection_id,))
                existing_by_key.pop(key, None)
                removed += 1
                changed_ids.append(collection_id)

            for key, entry in discovered.items():
                if is_cancelled is not None and is_cancelled():
                    raise MixedScanCancelled("Mixed collection scan was cancelled.")
                scanned += 1
                kind = discovered_kind[key]
                relative_path = normalize_relative_key(entry.name)
                existing = existing_by_key.get(key)
                if existing is not None and str(existing["source_kind"]) != kind:
                    # A file/folder replaced the old entry: treat as removal + new collection.
                    connection.execute(
                        "DELETE FROM mixed_collections WHERE id = ?", (int(existing["id"]),)
                    )
                    existing_by_key.pop(key, None)
                    removed += 1
                    existing = None
                if existing is None:
                    display_name = (
                        entry.name if kind == "folder" else (Path(entry.name).stem or entry.name)
                    )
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
                    created += 1
                    changed = True
                    existing = connection.execute(
                        "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
                    ).fetchone()
                    existing_by_key[key] = existing
                    changed_ids.append(collection_id)
                else:
                    collection_id = int(existing["id"])
                    changed = False
                    # Case-only external renames keep the collection identity.
                    if str(existing["source_relpath"]) != relative_path or str(
                        existing["name"]
                    ) != (entry.name if kind == "folder" else str(existing["name"])):
                        new_name = entry.name if kind == "folder" else str(existing["name"])
                        connection.execute(
                            """
                            UPDATE mixed_collections
                            SET name = ?, source_relpath = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (new_name, relative_path, now, collection_id),
                        )
                        changed = True
                if changed:
                    updated += 1

                if kind == "loose_file":
                    category = _file_category(entry.name) or "mixed"
                    old_nodes = connection.execute(
                        "SELECT id FROM mixed_nodes "
                        "WHERE collection_id = ? AND source_kind = 'managed'",
                        (collection_id,),
                    ).fetchall()
                    info = entry.stat(follow_symlinks=False)
                    member_key = f"{key}::member"
                    if member_key in ignored:
                        connection.execute(
                            "DELETE FROM mixed_nodes "
                            "WHERE collection_id = ? AND source_kind = 'managed'",
                            (collection_id,),
                        )
                        if old_nodes and not changed:
                            updated += 1
                        continue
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
                    continue

                # Folder collection.
                collection_row = connection.execute(
                    "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
                ).fetchone()
                if collection_row is None:
                    raise MixedCollectionNotFound(
                        f"Mixed collection {collection_id} does not exist."
                    )
                nodes, walk_error = self._walk_collection(
                    Path(entry.path), key, ignored, is_cancelled
                )
                if walk_error is not None:
                    errors.append(walk_error)
                    continue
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
                        if not changed:
                            updated += 1
                            changed = True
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
                            if not changed:
                                updated += 1
                                changed = True
                if pending_inserts:
                    connection.executemany(_INSERT_MANAGED_NODE_SQL, pending_inserts)
                if pending_updates:
                    connection.executemany(_UPDATE_MANAGED_NODE_SQL, pending_updates)
                stale = [
                    str(row["path_key"])
                    for row in old_rows
                    if str(row["path_key"]) not in seen_keys
                ]
                if stale:
                    connection.executemany(
                        "DELETE FROM mixed_nodes "
                        "WHERE collection_id = ? AND source_kind = 'managed' AND path_key = ?",
                        [(collection_id, key_) for key_ in stale],
                    )
                    if not changed:
                        updated += 1
                # A folder collection whose root is present is always current.
                connection.execute(
                    "UPDATE mixed_collections SET updated_at = ? WHERE id = ?",
                    (now, collection_id),
                )

        if changed_ids:
            # Preserve first-seen order while keeping ids unique.
            changed_ids = list(dict.fromkeys(changed_ids))
        report = MixedScanReport(
            root=str(root),
            scanned=scanned,
            created=created,
            removed=removed,
            updated=updated,
            ignored=ignored_count,
            errors=tuple(errors),
            changed_collection_ids=tuple(changed_ids),
        )
        logger.info(
            "Mixed collection scan finished: %s scanned, %s created, %s updated, %s removed",
            report.scanned,
            report.created,
            report.updated,
            report.removed,
        )
        return report

    # ------------------------------------------------------------------ read API
    def _library_items_by_ids(self, item_ids: Iterable[int]) -> dict[int, LibraryItem]:
        ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not ids:
            return {}
        try:
            return self.library.get_items_by_ids(ids)
        except Exception:
            logger.exception("Could not load library items for mixed collection display")
            return {}

    def _collection_from_row(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        nodes: Sequence[sqlite3.Row] | None = None,
    ) -> MixedCollection:
        collection_id = int(row["id"])
        if nodes is None:
            all_nodes: Sequence[sqlite3.Row] = connection.execute(
                "SELECT id, parent_id, source_kind, category, kind, name, sort_order "
                "FROM mixed_nodes WHERE collection_id = ?",
                (collection_id,),
            ).fetchall()
        else:
            all_nodes = nodes
        roots = [node for node in all_nodes if node["parent_id"] is None]
        counts: dict[str, int] = {}
        for node in all_nodes:
            if node["source_kind"] == "library" or node["kind"] != "folder":
                category = str(node["category"])
                counts[category] = counts.get(category, 0) + 1
        root_count = len(roots)
        member_count = sum(counts.values())
        cover_id = row["cover_node_id"]
        cover_id_int = int(cover_id) if cover_id is not None else None
        root_by_id = {int(node["id"]): node for node in roots}
        if cover_id_int not in root_by_id:
            if str(row["ordering_mode"]) == "manual":
                first_root = min(
                    roots,
                    key=lambda node: (int(node["sort_order"]), int(node["id"])),
                    default=None,
                )
            else:
                first_root = min(
                    roots,
                    key=lambda node: (natural_key(str(node["name"])), int(node["id"])),
                    default=None,
                )
            cover_id_int = int(first_root["id"]) if first_root is not None else None
        source_path = self.root / str(row["source_relpath"])
        return MixedCollection(
            id=collection_id,
            name=str(row["name"]),
            source_kind=str(row["source_kind"]),
            source_relpath=str(row["source_relpath"]),
            source_key=str(row["source_key"]),
            cover_node_id=int(cover_id) if cover_id is not None else None,
            effective_cover_node_id=cover_id_int,
            ordering_mode=str(row["ordering_mode"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            source_path=str(source_path),
            root_count=root_count,
            member_count=member_count,
            type_counts=counts,
        )

    def list_collections(self) -> list[MixedCollection]:
        with self.database.connection() as connection:
            rows = connection.execute("SELECT * FROM mixed_collections").fetchall()
            node_rows = connection.execute(
                "SELECT collection_id, id, parent_id, source_kind, category, kind, name, "
                "sort_order FROM mixed_nodes ORDER BY collection_id"
            ).fetchall()
            nodes_by_collection: dict[int, list[sqlite3.Row]] = {}
            for node in node_rows:
                nodes_by_collection.setdefault(int(node["collection_id"]), []).append(node)
            records = [
                self._collection_from_row(
                    connection, row, nodes=nodes_by_collection.get(int(row["id"]), ())
                )
                for row in rows
            ]
        records.sort(key=lambda record: (natural_key(record.name), record.id))
        return records

    def list_visible_collections(self) -> list[MixedCollection]:
        """Collections with at least one root member (empty ones stay in manager)."""
        return [record for record in self.list_collections() if not record.is_empty]

    def get_collection(self, collection_id: int) -> MixedCollection:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
            ).fetchone()
            if row is None:
                raise MixedCollectionNotFound(f"Mixed collection {collection_id} does not exist.")
            return self._collection_from_row(connection, row)

    def _member_from_row(
        self,
        row: sqlite3.Row,
        collection: sqlite3.Row,
        library_items: dict[int, LibraryItem],
    ) -> MixedMember:
        source_kind = str(row["source_kind"])
        item: LibraryItem | None = None
        if source_kind == "library":
            item_id = row["library_item_id"]
            item = library_items.get(int(item_id)) if item_id is not None else None
            full_path = item.full_path if item is not None else ""
            availability = item.availability if item is not None else "missing"
            title = item.effective_title if item is not None else str(row["name"])
            library_item_id = int(item_id) if item_id is not None else None
        else:
            source_rel = str(collection["source_relpath"])
            if str(collection["source_kind"]) == "loose_file":
                full_path = str(self.root / Path(source_rel))
            else:
                relative = str(row["relative_path"])
                full_path = str(self.root / Path(source_rel) / Path(*relative.split("/")))
            availability = "available" if os.path.exists(full_path) else "missing"
            if str(row["kind"]) == "folder":
                title = str(row["name"])
            else:
                title = Path(str(row["name"])).stem or str(row["name"])
            library_item_id = None
        return MixedMember(
            id=int(row["id"]),
            collection_id=int(row["collection_id"]),
            parent_id=int(row["parent_id"]) if row["parent_id"] is not None else None,
            source_kind=source_kind,
            library_item_id=library_item_id,
            relative_path=str(row["relative_path"]),
            path_key=str(row["path_key"]),
            name=str(row["name"]),
            title=title,
            category=str(row["category"]),
            kind=str(row["kind"]),
            size_bytes=row["size_bytes"],
            modified_ns=row["modified_ns"],
            sort_order=int(row["sort_order"]),
            added_at=str(row["added_at"]),
            updated_at=str(row["updated_at"]),
            full_path=full_path,
            availability=availability,
            library_item=item,
        )

    def list_root_members(
        self, collection_id: int, *, category: str | None = None
    ) -> list[MixedMember]:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        with self.database.connection() as connection:
            collection = connection.execute(
                "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
            ).fetchone()
            if collection is None:
                raise MixedCollectionNotFound(f"Mixed collection {collection_id} does not exist.")
            rows = connection.execute(
                """
                SELECT * FROM mixed_nodes
                WHERE collection_id = ? AND parent_id IS NULL
                ORDER BY sort_order, id
                """,
                (collection_id,),
            ).fetchall()
        library_items = self._library_items_by_ids(
            int(row["library_item_id"]) for row in rows if row["library_item_id"] is not None
        )
        members = [self._member_from_row(row, collection, library_items) for row in rows]
        if str(collection["ordering_mode"]) != "manual":
            members.sort(key=lambda member: (natural_key(member.name), member.id))
        if category is not None and category != "all":
            members = [member for member in members if member.category == category]
        return members

    def list_child_members(self, parent_id: int) -> list[MixedMember]:
        parent_id = _coerce_id(parent_id, "Mixed member id")
        with self.database.connection() as connection:
            parent = connection.execute(
                "SELECT * FROM mixed_nodes WHERE id = ?", (parent_id,)
            ).fetchone()
            if parent is None:
                raise MixedCollectionNotFound(f"Mixed member {parent_id} does not exist.")
            collection = connection.execute(
                "SELECT * FROM mixed_collections WHERE id = ?", (int(parent["collection_id"]),)
            ).fetchone()
            if collection is None:
                raise MixedCollectionNotFound(
                    f"Mixed collection {int(parent['collection_id'])} does not exist."
                )
            rows = connection.execute(
                "SELECT * FROM mixed_nodes WHERE parent_id = ? ORDER BY sort_order, id",
                (parent_id,),
            ).fetchall()
        library_items = self._library_items_by_ids(
            int(row["library_item_id"]) for row in rows if row["library_item_id"] is not None
        )
        members = [self._member_from_row(row, collection, library_items) for row in rows]
        members.sort(key=lambda member: (not member.is_folder, natural_key(member.name), member.id))
        return members

    def membership_conflicts(self, item_ids: Iterable[int]) -> dict[int, MixedCollection]:
        ids = _normalize_ids(item_ids, "Library item id")
        if not ids:
            return {}
        rows: list[sqlite3.Row] = []
        with self.database.connection() as connection:
            for offset in range(0, len(ids), 500):
                chunk = ids[offset : offset + 500]
                placeholders = ", ".join("?" for _ in chunk)
                rows.extend(
                    connection.execute(
                        f"""
                        SELECT mn.library_item_id, mc.id AS collection_id,
                               mc.name AS collection_name
                        FROM mixed_nodes AS mn
                        JOIN mixed_collections AS mc ON mc.id = mn.collection_id
                        WHERE mn.library_item_id IN ({placeholders})
                        """,
                        chunk,
                    ).fetchall()
                )
        result: dict[int, MixedCollection] = {}
        names = {
            int(row["library_item_id"]): (int(row["collection_id"]), str(row["collection_name"]))
            for row in rows
        }
        for item_id in ids:
            found = names.get(item_id)
            if found is not None:
                result[item_id] = MixedCollection(
                    id=found[0],
                    name=found[1],
                    source_kind="folder",
                    source_relpath="",
                    source_key="",
                    cover_node_id=None,
                    effective_cover_node_id=None,
                    ordering_mode="natural",
                    created_at="",
                    updated_at="",
                    source_path="",
                )
        return result

    def member_for_library_item(self, item_id: int) -> MixedMember | None:
        """Return the mixed member node for one library item, if assigned anywhere."""
        item_id = _coerce_id(item_id, "Library item id")
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM mixed_nodes WHERE library_item_id = ? LIMIT 1", (item_id,)
            ).fetchone()
            if row is None:
                return None
            collection = connection.execute(
                "SELECT * FROM mixed_collections WHERE id = ?", (int(row["collection_id"]),)
            ).fetchone()
            if collection is None:
                raise MixedCollectionNotFound(
                    f"Mixed collection {int(row['collection_id'])} does not exist."
                )
        library_items = self._library_items_by_ids([item_id])
        return self._member_from_row(row, collection, library_items)

    def library_item_memberships(self) -> dict[int, int]:
        """Return a mapping of library item id -> mixed collection id."""
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT library_item_id, collection_id FROM mixed_nodes "
                "WHERE library_item_id IS NOT NULL"
            ).fetchall()
        return {int(row["library_item_id"]): int(row["collection_id"]) for row in rows}

    # ------------------------------------------------------------------ write API
    def create_collection(self, name: str) -> MixedCollection:
        cleaned = _validate_collection_name(name)
        root = self.ensure_root()
        target = root / cleaned
        key = _source_key(cleaned)
        if not is_within(target, root, resolve_links=False):
            raise MixedValidationError("Collection path must be inside the mixed root.")
        with self.database.connection() as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM mixed_collections WHERE source_key = ?", (key,)
                ).fetchone()
                is not None
            ):
                raise MixedValidationError(f"Mixed collection '{cleaned}' already exists.")
        if target.exists():
            raise MixedValidationError(f"A folder named '{cleaned}' already exists.")
        try:
            target.mkdir()
        except OSError as exc:
            raise MixedCollectionError(f"Could not create collection folder: {exc}") from exc
        now = _utc_now()
        try:
            with self._transaction() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO mixed_collections (
                        name, source_kind, source_relpath, source_key,
                        ordering_mode, created_at, updated_at
                    ) VALUES (?, 'folder', ?, ?, 'natural', ?, ?)
                    """,
                    (cleaned, cleaned, key, now, now),
                )
                collection_id = int(cursor.lastrowid or 0)
        except sqlite3.IntegrityError as exc:
            # Best effort rollback of the new empty folder; never touch media.
            try:
                target.rmdir()
            except OSError:
                pass
            raise MixedValidationError(f"Mixed collection '{cleaned}' already exists.") from exc
        except Exception:
            try:
                target.rmdir()
            except OSError:
                pass
            raise
        return self.get_collection(collection_id)

    def rename_collection(self, collection_id: int, new_name: str) -> MixedCollection:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        cleaned = _validate_collection_name(new_name)
        current = self.get_collection(collection_id)
        if cleaned == current.name:
            return current
        new_key = _source_key(cleaned)
        now = _utc_now()
        if current.source_kind == "folder":
            old_path = self.root / Path(current.source_relpath)
            new_path = self.root / cleaned
            with self.database.connection() as connection:
                other = connection.execute(
                    "SELECT id FROM mixed_collections WHERE source_key = ? AND id <> ?",
                    (new_key, collection_id),
                ).fetchone()
                ignored = connection.execute(
                    "SELECT 1 FROM mixed_ignored_paths WHERE path_key = ?", (new_key,)
                ).fetchone()
            if other is not None or ignored is not None:
                raise MixedValidationError(f"Mixed collection '{cleaned}' already exists.")
            if new_key != current.source_key and new_path.exists():
                raise MixedValidationError(f"A folder named '{cleaned}' already exists.")
            if not old_path.is_dir():
                raise MixedCollectionError(
                    f"Collection folder is not available: {current.source_path}"
                )
            if not is_within(new_path, self.root, resolve_links=False):
                raise MixedValidationError("Collection path must be inside the mixed root.")
            try:
                os.rename(old_path, new_path)
            except OSError as exc:
                raise MixedCollectionError(f"Could not rename collection folder: {exc}") from exc
            try:
                with self._transaction() as connection:
                    connection.execute(
                        """
                        UPDATE mixed_collections
                        SET name = ?, source_relpath = ?, source_key = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (cleaned, cleaned, new_key, now, collection_id),
                    )
            except Exception:
                try:
                    os.rename(new_path, old_path)
                except OSError:
                    logger.exception("Could not roll back collection folder rename")
                raise
        else:
            with self.database.connection() as connection:
                duplicate = connection.execute(
                    "SELECT 1 FROM mixed_ignored_paths WHERE path_key = ?", (new_key,)
                ).fetchone()
            if duplicate is not None:
                raise MixedValidationError(f"Mixed collection '{cleaned}' already exists.")
            with self._transaction() as connection:
                connection.execute(
                    "UPDATE mixed_collections SET name = ?, updated_at = ? WHERE id = ?",
                    (cleaned, now, collection_id),
                )
        return self.get_collection(collection_id)

    def delete_collection(self, collection_id: int) -> Path | None:
        """Delete only mixed records and record an ignore marker; never delete files."""
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        record = self.get_collection(collection_id)
        now = _utc_now()
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO mixed_ignored_paths(path_key, relative_path, kind, ignored_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path_key) DO UPDATE SET
                    relative_path = excluded.relative_path,
                    kind = excluded.kind,
                    ignored_at = excluded.ignored_at
                """,
                (record.source_key, record.source_relpath, record.source_kind, now),
            )
            connection.execute("DELETE FROM mixed_collections WHERE id = ?", (collection_id,))
        return self.root / Path(record.source_relpath)

    def add_library_items(self, collection_id: int, item_ids: Iterable[int]) -> int:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        ids = _normalize_ids(item_ids, "Library item id")
        if not ids:
            return 0
        items_by_id = self.library.get_items_by_ids(ids)
        missing = [item_id for item_id in ids if item_id not in items_by_id]
        if missing:
            raise MixedValidationError(f"Library items do not exist: {missing}")
        invalid_category = [
            item_id for item_id in ids if items_by_id[item_id].category not in FOLDER_CATEGORIES
        ]
        if invalid_category:
            raise MixedValidationError(
                f"Only library media items can join mixed collections: {invalid_category}"
            )
        now = _utc_now()
        added = 0
        with self._transaction() as connection:
            collection = connection.execute(
                "SELECT * FROM mixed_collections WHERE id = ?", (collection_id,)
            ).fetchone()
            if collection is None:
                raise MixedCollectionNotFound(f"Mixed collection {collection_id} does not exist.")
            for item_id in ids:
                existing = connection.execute(
                    """
                    SELECT mc.id, mc.name FROM mixed_nodes AS mn
                    JOIN mixed_collections AS mc ON mc.id = mn.collection_id
                    WHERE mn.library_item_id = ?
                    """,
                    (item_id,),
                ).fetchone()
                if existing is not None:
                    if int(existing["id"]) == collection_id:
                        continue
                    raise MixedMembershipError(item_id, int(existing["id"]), str(existing["name"]))
                max_row = connection.execute(
                    """
                    SELECT COALESCE(MAX(sort_order), -1) AS max_order FROM mixed_nodes
                    WHERE collection_id = ? AND parent_id IS NULL
                    """,
                    (collection_id,),
                ).fetchone()
                sort_order = int(max_row["max_order"]) + 1
                item = items_by_id[item_id]
                try:
                    connection.execute(
                        """
                        INSERT INTO mixed_nodes (
                            collection_id, parent_id, source_kind, library_item_id,
                            relative_path, path_key, name, category, kind, size_bytes,
                            modified_ns, sort_order, added_at, updated_at
                        ) VALUES (?, NULL, 'library', ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            collection_id,
                            item_id,
                            item.relative_path,
                            item.name,
                            _normalize_member_category(item.category),
                            item.kind,
                            item.size_bytes,
                            item.modified_ns,
                            sort_order,
                            now,
                            now,
                        ),
                    )
                except sqlite3.IntegrityError as exc:
                    raise MixedMembershipError(
                        item_id, collection_id, str(collection["name"])
                    ) from exc
                added += 1
            if added:
                connection.execute(
                    "UPDATE mixed_collections SET updated_at = ? WHERE id = ?",
                    (now, collection_id),
                )
        return added

    def remove_members(self, node_ids: Iterable[int]) -> int:
        """Remove memberships/nodes; managed nodes gain an ignore marker to stay removed."""
        ids = _normalize_ids(node_ids, "Mixed member id")
        if not ids:
            return 0
        now = _utc_now()
        removed = 0
        with self._transaction() as connection:
            for node_id in ids:
                row = connection.execute(
                    "SELECT * FROM mixed_nodes WHERE id = ?", (node_id,)
                ).fetchone()
                if row is None:
                    continue
                if str(row["source_kind"]) == "library":
                    connection.execute("DELETE FROM mixed_nodes WHERE id = ?", (node_id,))
                    removed += 1
                    continue
                collection = connection.execute(
                    "SELECT * FROM mixed_collections WHERE id = ?", (int(row["collection_id"]),)
                ).fetchone()
                if collection is None:
                    continue
                if str(collection["source_kind"]) == "loose_file":
                    ignore_key = f"{collection['source_key']}::member"
                    relative_path = str(collection["source_relpath"])
                    connection.execute(
                        "DELETE FROM mixed_nodes "
                        "WHERE collection_id = ? AND source_kind = 'managed'",
                        (int(collection["id"]),),
                    )
                else:
                    relative_path = f"{collection['source_relpath']}/{row['relative_path']}"
                    ignore_key = f"{collection['source_key']}/{str(row['path_key']).casefold()}"
                    connection.execute("DELETE FROM mixed_nodes WHERE id = ?", (node_id,))
                connection.execute(
                    """
                    INSERT INTO mixed_ignored_paths(path_key, relative_path, kind, ignored_at)
                    VALUES (?, ?, 'member', ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        relative_path = excluded.relative_path,
                        kind = excluded.kind,
                        ignored_at = excluded.ignored_at
                    """,
                    (ignore_key, relative_path, now),
                )
                removed += 1
            if removed:
                connection.execute(
                    "UPDATE mixed_collections SET updated_at = ? WHERE id IN "
                    "(SELECT DISTINCT collection_id FROM mixed_nodes)",
                    (now,),
                )
        return removed

    def _root_order(self, connection: sqlite3.Connection, collection_id: int) -> list[int]:
        collection = connection.execute(
            "SELECT ordering_mode FROM mixed_collections WHERE id = ?", (collection_id,)
        ).fetchone()
        if collection is None:
            raise MixedCollectionNotFound(f"Mixed collection {collection_id} does not exist.")
        rows = connection.execute(
            "SELECT id, name, sort_order FROM mixed_nodes "
            "WHERE collection_id = ? AND parent_id IS NULL",
            (collection_id,),
        ).fetchall()
        if str(collection["ordering_mode"]) == "manual":
            rows = sorted(rows, key=lambda row: (int(row["sort_order"]), int(row["id"])))
        else:
            rows = sorted(rows, key=lambda row: (natural_key(str(row["name"])), int(row["id"])))
        return [int(row["id"]) for row in rows]

    def set_manual_order(self, collection_id: int, ordered_node_ids: Sequence[int]) -> None:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        if isinstance(ordered_node_ids, (str, bytes)):
            raise MixedValidationError("Mixed member id must be an iterable of integers.")
        raw_order = list(ordered_node_ids)
        order = _normalize_ids(raw_order, "Mixed member id")
        if len(order) != len(raw_order):
            raise MixedValidationError("Manual order must not contain duplicate member ids.")
        with self._transaction() as connection:
            current = self._root_order(connection, collection_id)
            if set(order) != set(current):
                raise MixedValidationError(
                    "Manual order must contain every root member exactly once."
                )
            now = _utc_now()
            connection.execute(
                "UPDATE mixed_collections SET ordering_mode = 'manual', updated_at = ? "
                "WHERE id = ?",
                (now, collection_id),
            )
            for index, node_id in enumerate(order):
                connection.execute(
                    "UPDATE mixed_nodes SET sort_order = ?, updated_at = ? WHERE id = ?",
                    (index, now, node_id),
                )

    def move_root_member(self, collection_id: int, node_id: int, target_index: int) -> None:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        node_id = _coerce_id(node_id, "Mixed member id")
        if isinstance(target_index, bool) or not isinstance(target_index, int):
            raise MixedValidationError("Target index must be an integer.")
        with self.database.connection() as connection:
            current = self._root_order(connection, collection_id)
        if node_id not in current:
            raise MixedValidationError("Member is not a root member of this collection.")
        target_index = max(0, min(target_index, len(current) - 1))
        current.remove(node_id)
        current.insert(target_index, node_id)
        self.set_manual_order(collection_id, current)

    def reset_natural_order(self, collection_id: int) -> None:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        with self._transaction() as connection:
            now = _utc_now()
            connection.execute(
                "UPDATE mixed_collections SET ordering_mode = 'natural', updated_at = ? "
                "WHERE id = ?",
                (now, collection_id),
            )
            rows = connection.execute(
                "SELECT id, name FROM mixed_nodes WHERE collection_id = ? AND parent_id IS NULL",
                (collection_id,),
            ).fetchall()
            ordered = sorted(rows, key=lambda row: (natural_key(str(row["name"])), int(row["id"])))
            for index, row in enumerate(ordered):
                connection.execute(
                    "UPDATE mixed_nodes SET sort_order = ?, updated_at = ? WHERE id = ?",
                    (index, now, int(row["id"])),
                )

    def set_cover(self, collection_id: int, node_id: int | None) -> None:
        collection_id = _coerce_id(collection_id, "Mixed collection id")
        if node_id is not None:
            node_id = _coerce_id(node_id, "Mixed member id")
        with self._transaction() as connection:
            collection = connection.execute(
                "SELECT id FROM mixed_collections WHERE id = ?", (collection_id,)
            ).fetchone()
            if collection is None:
                raise MixedCollectionNotFound(f"Mixed collection {collection_id} does not exist.")
            if node_id is not None:
                node = connection.execute(
                    "SELECT 1 FROM mixed_nodes "
                    "WHERE id = ? AND collection_id = ? AND parent_id IS NULL",
                    (node_id, collection_id),
                ).fetchone()
                if node is None:
                    raise MixedValidationError("Cover must be a root member of this collection.")
            connection.execute(
                "UPDATE mixed_collections SET cover_node_id = ?, updated_at = ? WHERE id = ?",
                (node_id, _utc_now(), collection_id),
            )

    def clear_cover(self, collection_id: int) -> None:
        self.set_cover(collection_id, None)

    def clear_all(self) -> None:
        """Test helper: remove all mixed metadata without touching media files."""
        with self._transaction() as connection:
            connection.execute("DELETE FROM mixed_collections")
            connection.execute("DELETE FROM mixed_ignored_paths")


__all__ = ["MixedCollectionService"]
