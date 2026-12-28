"""Shared base for the tag service mixins (database access and lookups)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from .database import Database
from .search_index import sync_bookmarks, sync_items
from .tag_models import (
    Tag,
    TagError,
    _kind_rank,
)


class TagServiceBase:
    """Persists tags and their item associations; never touches media files."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._revision = 0

    @property
    def revision(self) -> int:
        """Monotonic write revision used to invalidate stale session undo tokens."""
        return self._revision

    def _require_item(self, connection, item_id: int) -> None:
        row = connection.execute(
            "SELECT 1 FROM library_items WHERE id = ?", (int(item_id),)
        ).fetchone()
        if row is None:
            raise TagError("这个条目已经不在馆藏中。", code="tag.error.item_missing")

    def _require_bookmark(self, connection, bookmark_id: int) -> None:
        row = connection.execute(
            "SELECT 1 FROM bookmarks WHERE id = ?", (int(bookmark_id),)
        ).fetchone()
        if row is None:
            raise TagError("这个书签已经不存在。", code="tag.error.bookmark_missing")

    def _require_tags(self, connection, tag_ids: Iterable[int]) -> list[int]:
        ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        if not ids:
            return []
        placeholders = ", ".join("?" for _ in ids)
        rows = connection.execute(
            f"SELECT id FROM tags WHERE id IN ({placeholders})", ids
        ).fetchall()
        found = {int(row["id"]) for row in rows}
        if len(found) != len(ids):
            raise TagError(
                "一个或多个标签已经不存在，请重新打开标签列表。",
                code="tag.error.tag_missing",
            )
        return ids

    def _tag_search_targets(
        self, connection: sqlite3.Connection, tag_ids: Iterable[int]
    ) -> tuple[list[int], list[int]]:
        """Return item and bookmark ids whose search text mentions these tags."""
        ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        if not ids:
            return [], []
        placeholders = ", ".join("?" for _ in ids)
        item_ids = [
            int(row[0])
            for row in connection.execute(
                f"SELECT DISTINCT it.item_id FROM item_tags AS it "
                f"JOIN library_items AS li ON li.id = it.item_id AND li.is_ignored = 0 "
                f"WHERE it.tag_id IN ({placeholders})",
                ids,
            ).fetchall()
        ]
        bookmark_ids = [
            int(row[0])
            for row in connection.execute(
                f"SELECT DISTINCT bookmark_id FROM bookmark_tags WHERE tag_id IN ({placeholders})",
                ids,
            ).fetchall()
        ]
        return item_ids, bookmark_ids

    @staticmethod
    def _sync_tag_search(
        connection: sqlite3.Connection,
        item_ids: Iterable[int] = (),
        bookmark_ids: Iterable[int] = (),
    ) -> None:
        """Refresh only the search rows affected by a tag change."""
        items = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        bookmarks = list(dict.fromkeys(int(bookmark_id) for bookmark_id in bookmark_ids))
        if items:
            sync_items(connection, items)
        if bookmarks:
            sync_bookmarks(connection, bookmarks)

    def _tag_from_row(self, row) -> Tag:
        aliases_raw = str(row["aliases"]) if row["aliases"] else ""
        aliases = tuple(
            sorted((item for item in aliases_raw.split("\x1f") if item), key=str.casefold)
        )
        return Tag(
            id=int(row["id"]),
            name=str(row["name"]),
            kind=str(row["kind"]),
            color=str(row["color"]),
            manual_count=int(row["manual_count"]),
            metadata_count=int(row["metadata_count"]),
            total_count=int(row["total_count"]),
            bookmark_count=int(row["bookmark_count"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            parent_id=(int(row["parent_id"]) if row["parent_id"] is not None else None),
            aliases=aliases,
        )

    _TAG_SELECT = """
        SELECT tags.id, tags.name, tags.kind, tags.color, tags.parent_id,
               tags.created_at, tags.updated_at,
               (SELECT COUNT(DISTINCT item_id) FROM item_tags
                  WHERE tag_id = tags.id AND origin = 'manual'
                    AND item_id IN (SELECT id FROM library_items WHERE is_ignored = 0)
               ) AS manual_count,
               (SELECT COUNT(DISTINCT item_id) FROM item_tags
                  WHERE tag_id = tags.id AND origin = 'metadata'
                    AND item_id IN (SELECT id FROM library_items WHERE is_ignored = 0)
               ) AS metadata_count,
               (SELECT COUNT(DISTINCT item_id) FROM item_tags
                  WHERE tag_id = tags.id
                    AND item_id IN (SELECT id FROM library_items WHERE is_ignored = 0)
               ) AS total_count
               , (SELECT COUNT(*) FROM bookmark_tags
                  WHERE tag_id = tags.id) AS bookmark_count
               , COALESCE((SELECT group_concat(alias, char(31)) FROM tag_aliases
                  WHERE tag_id = tags.id), '') AS aliases
        FROM tags
    """

    def list_tags(self) -> list[Tag]:
        with self.database.connection() as connection:
            rows = connection.execute(self._TAG_SELECT).fetchall()
        tags = [self._tag_from_row(row) for row in rows]
        tags.sort(key=lambda tag: (_kind_rank(tag.kind), tag.name.casefold(), tag.id))
        return tags

    def get_tag(self, tag_id: int) -> Tag:
        with self.database.connection() as connection:
            row = connection.execute(
                self._TAG_SELECT + " WHERE tags.id = ?", (int(tag_id),)
            ).fetchone()
        if row is None:
            raise TagError("这个标签已经不存在。", code="tag.error.tag_gone")
        return self._tag_from_row(row)

    def _validate_parent(
        self,
        connection: sqlite3.Connection,
        tag_id: int | None,
        parent_id: int | None,
        kind: str,
    ) -> int | None:
        if parent_id is None:
            return None
        parent_value = int(parent_id)
        if tag_id is not None and parent_value == int(tag_id):
            raise TagError("不能把标签设为自己的父标签。", code="tag.error.parent_self")
        parent_row = connection.execute(
            "SELECT id, kind FROM tags WHERE id = ?", (parent_value,)
        ).fetchone()
        if parent_row is None:
            raise TagError("父标签已经不存在。", code="tag.error.parent_missing")
        if str(parent_row["kind"]) != kind:
            raise TagError("父标签必须与子标签属于同一个标签类型。", code="tag.error.parent_kind")
        current: int | None = parent_value
        seen: set[int] = set()
        while current is not None and current not in seen:
            if tag_id is not None and current == int(tag_id):
                raise TagError("不能把标签移动到它自己的后代下面。", code="tag.error.parent_cycle")
            seen.add(current)
            row = connection.execute(
                "SELECT parent_id FROM tags WHERE id = ?", (current,)
            ).fetchone()
            current = (
                int(row["parent_id"]) if row is not None and row["parent_id"] is not None else None
            )
        return parent_value
