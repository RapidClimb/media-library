"""Behavioural mixin extracted from MixedCollectionService (service.py)."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..library import FOLDER_CATEGORIES
from ..path_identity import is_within, natural_key
from .models import (
    MixedCollection,
    MixedCollectionError,
    MixedCollectionNotFound,
    MixedMembershipError,
    MixedValidationError,
)
from .service_common import (
    _coerce_id,
    _normalize_ids,
    _normalize_member_category,
    _source_key,
    _utc_now,
    _validate_collection_name,
)


def _migrate_folder_ignored_paths(
    connection: sqlite3.Connection,
    *,
    old_key: str,
    old_relpath: str,
    new_key: str,
    new_relpath: str,
) -> None:
    """Rewrite ignored member keys/paths after a folder collection rename.

    Existing target keys win on collision: the old-prefix row is dropped while
    the target ignore row is kept as-is, so no ignore marker is overwritten or
    lost. Case-only renames keep the same casefolded key and only refresh the
    display relative path.
    """
    old_prefix = f"{old_key}/"
    old_relative_prefix = f"{old_relpath}/"
    rows = connection.execute("SELECT path_key, relative_path FROM mixed_ignored_paths").fetchall()
    for row in rows:
        old_path_key = str(row["path_key"])
        if not old_path_key.startswith(old_prefix):
            continue
        suffix = old_path_key[len(old_prefix) :]
        new_path_key = f"{new_key}/{suffix}"
        relative_path = str(row["relative_path"])
        if relative_path.casefold().startswith(old_relative_prefix.casefold()):
            new_relative_path = f"{new_relpath}/{relative_path[len(old_relative_prefix) :]}"
        else:
            new_relative_path = f"{new_relpath}/{suffix}"
        if new_path_key == old_path_key:
            if new_relative_path != relative_path:
                connection.execute(
                    "UPDATE mixed_ignored_paths SET relative_path = ? WHERE path_key = ?",
                    (new_relative_path, old_path_key),
                )
            continue
        existing = connection.execute(
            "SELECT 1 FROM mixed_ignored_paths WHERE path_key = ?", (new_path_key,)
        ).fetchone()
        if existing is not None:
            connection.execute(
                "DELETE FROM mixed_ignored_paths WHERE path_key = ?", (old_path_key,)
            )
            continue
        connection.execute(
            "UPDATE mixed_ignored_paths SET path_key = ?, relative_path = ? WHERE path_key = ?",
            (new_path_key, new_relative_path, old_path_key),
        )


class MixedWriteMixin:
    """Methods of MixedCollectionService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _transaction: Any
        database: Any
        ensure_root: Any
        get_collection: Any
        library: Any
        root: Any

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
                    _migrate_folder_ignored_paths(
                        connection,
                        old_key=current.source_key,
                        old_relpath=current.source_relpath,
                        new_key=new_key,
                        new_relpath=cleaned,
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


logger = logging.getLogger(__name__)
