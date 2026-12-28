"""Item / bookmark tag links plus manual-tag snapshots for undo."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence

from .tag_base import TagServiceBase
from .tag_models import (
    TAG_ORIGINS,
    ItemTag,
    TagError,
    TagManualRow,
    TagMutationResult,
    _kind_rank,
    _utc_now,
)


class TagLinksMixin(TagServiceBase):
    # ------------------------------------------------------------------ item links
    def item_ids_with_any_tag(self) -> set[int]:
        """Return ids of items that currently have at least one tag link."""
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT it.item_id FROM item_tags AS it "
                "JOIN library_items AS li ON li.id = it.item_id AND li.is_ignored = 0"
            ).fetchall()
        return {int(row["item_id"]) for row in rows}

    def tags_for_item(self, item_id: int) -> list[ItemTag]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT tags.id, tags.name, tags.kind, tags.color, item_tags.origin
                FROM item_tags
                JOIN tags ON tags.id = item_tags.tag_id
                WHERE item_tags.item_id = ?
                ORDER BY tags.name_key, item_tags.origin
                """,
                (int(item_id),),
            ).fetchall()
        origins: dict[int, list[str]] = {}
        metadata: dict[int, tuple[int, str, str, str]] = {}
        for row in rows:
            tag_id = int(row["id"])
            metadata.setdefault(
                tag_id,
                (tag_id, str(row["name"]), str(row["kind"]), str(row["color"])),
            )
            if row["origin"] not in origins.setdefault(tag_id, []):
                origins[tag_id].append(str(row["origin"]))
        result = [
            ItemTag(
                id=tag_id,
                name=name,
                kind=kind,
                color=color,
                origins=tuple(sorted(origins.get(tag_id, ()))),
            )
            for tag_id, (_, name, kind, color) in metadata.items()
        ]
        result.sort(key=lambda tag: (_kind_rank(tag.kind), tag.name.casefold(), tag.id))
        return result

    def set_manual_tags(self, item_id: int, tag_ids: Iterable[int]) -> None:
        """Replace manual links only; metadata links are always preserved."""
        with self.database.connection() as connection:
            self._require_item(connection, item_id)
            ids = self._require_tags(connection, tag_ids)
            now = _utc_now()
            try:
                connection.execute(
                    "DELETE FROM item_tags WHERE item_id = ? AND origin = 'manual'",
                    (int(item_id),),
                )
                for tag_id in ids:
                    connection.execute(
                        """
                        INSERT INTO item_tags (item_id, tag_id, origin, created_at)
                        VALUES (?, ?, 'manual', ?)
                        """,
                        (int(item_id), tag_id, now),
                    )
                self._sync_tag_search(connection, [item_id])
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
        self._revision += 1

    def set_metadata_tags(self, item_id: int, tag_ids: Iterable[int]) -> None:
        """Model a future re-scrape: replace metadata links without manual loss."""
        with self.database.connection() as connection:
            self._require_item(connection, item_id)
            ids = self._require_tags(connection, tag_ids)
            now = _utc_now()
            try:
                connection.execute(
                    "DELETE FROM item_tags WHERE item_id = ? AND origin = 'metadata'",
                    (int(item_id),),
                )
                for tag_id in ids:
                    connection.execute(
                        """
                        INSERT INTO item_tags (item_id, tag_id, origin, created_at)
                        VALUES (?, ?, 'metadata', ?)
                        """,
                        (int(item_id), tag_id, now),
                    )
                self._sync_tag_search(connection, [item_id])
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
        self._revision += 1

    def tags_for_bookmark(self, bookmark_id: int) -> list[ItemTag]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT tags.id, tags.name, tags.kind, tags.color
                FROM bookmark_tags
                JOIN tags ON tags.id = bookmark_tags.tag_id
                WHERE bookmark_tags.bookmark_id = ?
                ORDER BY tags.name_key
                """,
                (int(bookmark_id),),
            ).fetchall()
        result = [
            ItemTag(
                id=int(row["id"]),
                name=str(row["name"]),
                kind=str(row["kind"]),
                color=str(row["color"]),
                origins=("manual",),
            )
            for row in rows
        ]
        result.sort(key=lambda tag: (_kind_rank(tag.kind), tag.name.casefold(), tag.id))
        return result

    def tags_for_bookmarks(self, bookmark_ids: Iterable[int]) -> dict[int, tuple[ItemTag, ...]]:
        """Batch-load bookmark tags in one query (avoids per-bookmark connections)."""
        ids = list(dict.fromkeys(int(bookmark_id) for bookmark_id in bookmark_ids))
        result: dict[int, list[ItemTag]] = {bookmark_id: [] for bookmark_id in ids}
        if not ids:
            return {}
        placeholders = ", ".join("?" for _ in ids)
        with self.database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT bookmark_tags.bookmark_id, tags.id, tags.name, tags.kind, tags.color
                FROM bookmark_tags
                JOIN tags ON tags.id = bookmark_tags.tag_id
                WHERE bookmark_tags.bookmark_id IN ({placeholders})
                """,
                ids,
            ).fetchall()
        for row in rows:
            result[int(row["bookmark_id"])].append(
                ItemTag(
                    id=int(row["id"]),
                    name=str(row["name"]),
                    kind=str(row["kind"]),
                    color=str(row["color"]),
                    origins=("manual",),
                )
            )
        for values in result.values():
            values.sort(key=lambda tag: (_kind_rank(tag.kind), tag.name.casefold(), tag.id))
        return {bookmark_id: tuple(values) for bookmark_id, values in result.items()}

    def set_bookmark_tags(self, bookmark_id: int, tag_ids: Iterable[int]) -> None:
        """Replace a bookmark's manual tags (bookmarks have no metadata origin)."""
        with self.database.connection() as connection:
            self._require_bookmark(connection, bookmark_id)
            ids = self._require_tags(connection, tag_ids)
            now = _utc_now()
            try:
                connection.execute(
                    "DELETE FROM bookmark_tags WHERE bookmark_id = ?",
                    (int(bookmark_id),),
                )
                for tag_id in ids:
                    connection.execute(
                        """
                        INSERT INTO bookmark_tags (bookmark_id, tag_id, created_at)
                        VALUES (?, ?, ?)
                        """,
                        (int(bookmark_id), tag_id, now),
                    )
                self._sync_tag_search(connection, bookmark_ids=[bookmark_id])
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
        self._revision += 1

    def add_tags_to_items(
        self,
        item_ids: Sequence[int],
        tag_ids: Sequence[int],
        *,
        origin: str = "manual",
    ) -> int:
        if origin not in TAG_ORIGINS:
            raise TagError("标签来源无效。", code="tag.error.origin")
        item_values = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        with self.database.connection() as connection:
            for item_id in item_values:
                self._require_item(connection, item_id)
            ids = self._require_tags(connection, tag_ids)
            if not item_values or not ids:
                return 0
            added = 0
            now = _utc_now()
            try:
                for item_id in item_values:
                    for tag_id in ids:
                        cursor = connection.execute(
                            """
                            INSERT OR IGNORE INTO item_tags
                                (item_id, tag_id, origin, created_at)
                            VALUES (?, ?, ?, ?)
                            """,
                            (item_id, tag_id, origin, now),
                        )
                        if cursor.rowcount > 0:
                            added += 1
                if added:
                    self._sync_tag_search(connection, item_values)
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
        if added:
            self._revision += 1
        return added

    def remove_tags_from_items(
        self,
        item_ids: Sequence[int],
        tag_ids: Sequence[int],
        *,
        origin: str = "manual",
    ) -> int:
        if origin not in TAG_ORIGINS:
            raise TagError("标签来源无效。", code="tag.error.origin")
        item_values = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        if not item_values or not ids:
            return 0
        item_placeholders = ", ".join("?" for _ in item_values)
        tag_placeholders = ", ".join("?" for _ in ids)
        with self.database.connection() as connection:
            cursor = connection.execute(
                f"""
                DELETE FROM item_tags
                WHERE origin = ? AND item_id IN ({item_placeholders})
                  AND tag_id IN ({tag_placeholders})
                """,
                [origin, *item_values, *ids],
            )
            if cursor.rowcount > 0:
                self._sync_tag_search(connection, item_values)
            connection.commit()
            removed = int(cursor.rowcount)
        if removed:
            self._revision += 1
        return removed

    # ------------------------------------------------------------------ snapshots / undo
    def _manual_rows(
        self, connection: sqlite3.Connection, item_ids: Sequence[int]
    ) -> tuple[TagManualRow, ...]:
        values = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not values:
            return ()
        placeholders = ", ".join("?" for _ in values)
        rows = connection.execute(
            f"""
            SELECT item_id, tag_id, created_at FROM item_tags
            WHERE origin = 'manual' AND item_id IN ({placeholders})
            ORDER BY item_id, tag_id
            """,
            values,
        ).fetchall()
        return tuple(
            TagManualRow(
                item_id=int(row["item_id"]),
                tag_id=int(row["tag_id"]),
                created_at=str(row["created_at"]),
            )
            for row in rows
        )

    def apply_manual_tag_change(
        self,
        item_ids: Sequence[int],
        tag_ids: Sequence[int],
        *,
        action: str,
    ) -> TagMutationResult:
        """Add or remove manual tag links transactionally with before/after snapshots."""
        if action not in ("add", "remove"):
            raise ValueError("action must be 'add' or 'remove'")
        item_values = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        with self.database.connection() as connection:
            for item_id in item_values:
                self._require_item(connection, item_id)
            ids = self._require_tags(connection, tag_ids)
            before = self._manual_rows(connection, item_values)
            if not item_values or not ids:
                return TagMutationResult(
                    action=action,
                    item_ids=tuple(item_values),
                    tag_ids=tuple(ids),
                    success_count=0,
                    skipped_count=0,
                    before=before,
                    after=before,
                    revision=self._revision,
                )
            item_placeholders = ", ".join("?" for _ in item_values)
            tag_placeholders = ", ".join("?" for _ in ids)
            pair_origins: dict[tuple[int, int], set[str]] = {}
            for row in connection.execute(
                f"""
                SELECT item_id, tag_id, origin FROM item_tags
                WHERE item_id IN ({item_placeholders}) AND tag_id IN ({tag_placeholders})
                """,
                [*item_values, *ids],
            ).fetchall():
                pair = (int(row["item_id"]), int(row["tag_id"]))
                pair_origins.setdefault(pair, set()).add(str(row["origin"]))
            try:
                success = 0
                if action == "add":
                    now = _utc_now()
                    for item_id in item_values:
                        for tag_id in ids:
                            cursor = connection.execute(
                                """
                                INSERT OR IGNORE INTO item_tags
                                    (item_id, tag_id, origin, created_at)
                                VALUES (?, ?, 'manual', ?)
                                """,
                                (item_id, tag_id, now),
                            )
                            if cursor.rowcount > 0:
                                success += 1
                else:
                    cursor = connection.execute(
                        f"""
                        DELETE FROM item_tags
                        WHERE origin = 'manual' AND item_id IN ({item_placeholders})
                          AND tag_id IN ({tag_placeholders})
                        """,
                        [*item_values, *ids],
                    )
                    success = max(0, int(cursor.rowcount))
                after = self._manual_rows(connection, item_values)
                if success or before != after:
                    self._sync_tag_search(connection, item_values)
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
            if success or before != after:
                self._revision += 1
            skipped = max(0, len(item_values) * len(ids) - success)
            reasons: dict[str, int] = {}
            if skipped:
                for item_id in item_values:
                    for tag_id in ids:
                        origins = pair_origins.get((item_id, tag_id), set())
                        if action == "add":
                            if "manual" not in origins:
                                continue
                            reason = "tag.batch.reason.already_tagged"
                        else:
                            if "manual" in origins:
                                continue
                            reason = (
                                "tag.batch.reason.metadata_readonly"
                                if "metadata" in origins
                                else "tag.batch.reason.not_tagged"
                            )
                        reasons[reason] = reasons.get(reason, 0) + 1
            return TagMutationResult(
                action=action,
                item_ids=tuple(item_values),
                tag_ids=tuple(ids),
                success_count=success,
                skipped_count=skipped,
                before=before,
                after=after,
                revision=self._revision,
                skipped_reasons=tuple(reasons.items()),
            )

    def replace_manual_tags_with_snapshot(
        self, item_id: int, tag_ids: Iterable[int]
    ) -> TagMutationResult:
        """Replace one item's manual tags, keeping unchanged link timestamps intact."""
        item_key = int(item_id)
        with self.database.connection() as connection:
            self._require_item(connection, item_key)
            ids = self._require_tags(connection, tag_ids)
            before = self._manual_rows(connection, [item_key])
            current = {row.tag_id: row.created_at for row in before}
            desired = list(dict.fromkeys(ids))
            to_remove = sorted(set(current) - set(desired))
            to_add = [tag_id for tag_id in desired if tag_id not in current]
            try:
                if to_remove:
                    placeholders = ", ".join("?" for _ in to_remove)
                    connection.execute(
                        f"""
                        DELETE FROM item_tags
                        WHERE origin = 'manual' AND item_id = ? AND tag_id IN ({placeholders})
                        """,
                        [item_key, *to_remove],
                    )
                now = _utc_now()
                for tag_id in to_add:
                    connection.execute(
                        """
                        INSERT INTO item_tags (item_id, tag_id, origin, created_at)
                        VALUES (?, ?, 'manual', ?)
                        """,
                        (item_key, tag_id, now),
                    )
                after = self._manual_rows(connection, [item_key])
                changed = before != after
                if changed:
                    self._sync_tag_search(connection, [item_key])
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
            if changed:
                self._revision += 1
            return TagMutationResult(
                action="replace",
                item_ids=(item_key,),
                tag_ids=tuple(desired),
                success_count=len(to_remove) + len(to_add),
                skipped_count=0,
                before=before,
                after=after,
                revision=self._revision,
            )

    def manual_tag_conflict(self, result: TagMutationResult) -> str:
        """Return an undo conflict key, or '' when the captured after-state still holds."""
        with self.database.connection() as connection:
            items = list(result.item_ids)
            if items:
                placeholders = ", ".join("?" for _ in items)
                found = {
                    int(row["id"])
                    for row in connection.execute(
                        f"SELECT id FROM library_items WHERE id IN ({placeholders})", items
                    ).fetchall()
                }
                if any(item_id not in found for item_id in items):
                    return "undo.error.item_missing"
            tag_ids = sorted(
                {row.tag_id for row in (*result.before, *result.after) if row.item_id in set(items)}
                | set(result.tag_ids)
            )
            if tag_ids:
                placeholders = ", ".join("?" for _ in tag_ids)
                found_tags = {
                    int(row["id"])
                    for row in connection.execute(
                        f"SELECT id FROM tags WHERE id IN ({placeholders})", tag_ids
                    ).fetchall()
                }
                if any(tag_id not in found_tags for tag_id in tag_ids):
                    return "undo.error.tag_missing"
            current = self._manual_rows(connection, items)
        if current != result.after or self._revision != result.revision:
            return "undo.error.changed"
        return ""

    def restore_manual_tag_snapshot(self, result: TagMutationResult) -> bool:
        """Restore the captured before-state if the manual rows are unchanged."""
        if self.manual_tag_conflict(result):
            return False
        items = list(result.item_ids)
        if not items:
            return False
        with self.database.connection() as connection:
            try:
                current = self._manual_rows(connection, items)
                if current != result.after or self._revision != result.revision:
                    return False
                tag_ids = sorted({row.tag_id for row in result.before})
                if tag_ids:
                    placeholders = ", ".join("?" for _ in tag_ids)
                    found = connection.execute(
                        f"SELECT id FROM tags WHERE id IN ({placeholders})", tag_ids
                    ).fetchall()
                    if len(found) != len(tag_ids):
                        return False
                placeholders = ", ".join("?" for _ in items)
                connection.execute(
                    "DELETE FROM item_tags WHERE origin = 'manual' "
                    f"AND item_id IN ({placeholders})",
                    items,
                )
                for row in result.before:
                    connection.execute(
                        """
                        INSERT INTO item_tags (item_id, tag_id, origin, created_at)
                        VALUES (?, ?, 'manual', ?)
                        """,
                        (row.item_id, row.tag_id, row.created_at),
                    )
                self._sync_tag_search(connection, items)
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                return False
        self._revision += 1
        return True
