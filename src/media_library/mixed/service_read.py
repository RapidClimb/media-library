"""Behavioural mixin extracted from MixedCollectionService (service.py)."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..library import LibraryItem
from ..path_identity import natural_key
from .models import MixedCollection, MixedCollectionNotFound, MixedMember
from .service_common import _coerce_id, _normalize_ids


class MixedReadMixin:
    """Methods of MixedCollectionService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        database: Any
        library: Any
        root: Any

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
                "SELECT mn.id, mn.parent_id, mn.source_kind, mn.category, mn.kind, "
                "mn.name, mn.sort_order "
                "FROM mixed_nodes AS mn "
                "LEFT JOIN library_items AS li ON li.id = mn.library_item_id "
                "WHERE mn.collection_id = ? AND COALESCE(li.is_ignored, 0) = 0",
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
                "SELECT mn.collection_id, mn.id, mn.parent_id, mn.source_kind, mn.category, "
                "mn.kind, mn.name, mn.sort_order FROM mixed_nodes AS mn "
                "LEFT JOIN library_items AS li ON li.id = mn.library_item_id "
                "WHERE COALESCE(li.is_ignored, 0) = 0 ORDER BY mn.collection_id"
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
                SELECT mn.* FROM mixed_nodes AS mn
                LEFT JOIN library_items AS li ON li.id = mn.library_item_id
                WHERE mn.collection_id = ? AND mn.parent_id IS NULL
                  AND COALESCE(li.is_ignored, 0) = 0
                ORDER BY mn.sort_order, mn.id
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
                "SELECT mn.* FROM mixed_nodes AS mn "
                "LEFT JOIN library_items AS li ON li.id = mn.library_item_id "
                "WHERE mn.parent_id = ? AND COALESCE(li.is_ignored, 0) = 0 "
                "ORDER BY mn.sort_order, mn.id",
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
                "SELECT mn.library_item_id, mn.collection_id FROM mixed_nodes AS mn "
                "JOIN library_items AS li ON li.id = mn.library_item_id "
                "WHERE mn.library_item_id IS NOT NULL AND li.is_ignored = 0"
            ).fetchall()
        return {int(row["library_item_id"]): int(row["collection_id"]) for row in rows}


logger = logging.getLogger(__name__)
