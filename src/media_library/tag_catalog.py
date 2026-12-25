"""Tag catalog mutations: create, edit, aliases, delete and merge."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from typing import cast

from .tag_base import TagServiceBase
from .tag_models import (
    _UNSET,
    DEFAULT_TAG_COLOR,
    Tag,
    TagError,
    TagMergeResult,
    _Unset,
    _utc_now,
    validate_tag_alias,
    validate_tag_color,
    validate_tag_kind,
    validate_tag_name,
)


class TagCatalogMixin(TagServiceBase):
    # ------------------------------------------------------------------ catalog
    def create_tag(
        self,
        name: str,
        kind: str,
        color: str = DEFAULT_TAG_COLOR,
        parent_id: int | None = None,
    ) -> Tag:
        cleaned_name = validate_tag_name(name)
        cleaned_kind = validate_tag_kind(kind)
        cleaned_color = validate_tag_color(color)
        now = _utc_now()
        try:
            with self.database.connection() as connection:
                if connection.execute(
                    "SELECT 1 FROM tag_aliases WHERE alias_key = ?",
                    (cleaned_name.casefold(),),
                ).fetchone():
                    raise TagError("已经有同名标签别名；请换一个名称。", code="tag.error.duplicate")
                parent_value = self._validate_parent(connection, None, parent_id, cleaned_kind)
                cursor = connection.execute(
                    """
                    INSERT INTO tags
                        (name, name_key, kind, color, parent_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cleaned_name,
                        cleaned_name.casefold(),
                        cleaned_kind,
                        cleaned_color,
                        parent_value,
                        now,
                        now,
                    ),
                )
                connection.commit()
                tag_id = int(cast(int, cursor.lastrowid))
        except sqlite3.IntegrityError as exc:
            raise TagError(
                "已经有同名标签；如果它们相同，可以使用“合并”。",
                code="tag.error.duplicate",
            ) from exc
        self._revision += 1
        return self.get_tag(tag_id)

    def update_tag(
        self,
        tag_id: int,
        *,
        name: str | None = None,
        kind: str | None = None,
        color: str | None = None,
        parent_id: int | _Unset | None = _UNSET,
    ) -> Tag:
        current = self.get_tag(tag_id)
        cleaned_name = validate_tag_name(name) if name is not None else current.name
        cleaned_kind = validate_tag_kind(kind) if kind is not None else current.kind
        cleaned_color = validate_tag_color(color) if color is not None else current.color
        try:
            with self.database.connection() as connection:
                if (
                    cleaned_name.casefold() != current.name.casefold()
                    and connection.execute(
                        "SELECT 1 FROM tag_aliases WHERE alias_key = ?",
                        (cleaned_name.casefold(),),
                    ).fetchone()
                ):
                    raise TagError(
                        "已经有同名标签别名；请换一个名称。",
                        code="tag.error.duplicate",
                    )
                if cleaned_kind != current.kind:
                    if current.parent_id is not None:
                        parent_row = connection.execute(
                            "SELECT kind FROM tags WHERE id = ?", (current.parent_id,)
                        ).fetchone()
                        if parent_row is None or str(parent_row["kind"]) != cleaned_kind:
                            raise TagError(
                                "标签类型变更会与父标签类型冲突。",
                                code="tag.error.kind_in_use",
                            )
                    child_kinds = {
                        str(row["kind"])
                        for row in connection.execute(
                            "SELECT DISTINCT kind FROM tags WHERE parent_id = ?",
                            (current.id,),
                        ).fetchall()
                    }
                    if child_kinds - {cleaned_kind}:
                        raise TagError(
                            "标签类型变更会与子标签类型冲突。",
                            code="tag.error.kind_in_use",
                        )
                parent_value = current.parent_id
                if not isinstance(parent_id, _Unset):
                    parent_value = self._validate_parent(
                        connection,
                        current.id,
                        int(parent_id) if parent_id is not None else None,
                        cleaned_kind,
                    )
                connection.execute(
                    """
                    UPDATE tags
                    SET name = ?, name_key = ?, kind = ?, color = ?, parent_id = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        cleaned_name,
                        cleaned_name.casefold(),
                        cleaned_kind,
                        cleaned_color,
                        parent_value,
                        _utc_now(),
                        current.id,
                    ),
                )
                if cleaned_name != current.name:
                    item_ids, bookmark_ids = self._tag_search_targets(connection, [current.id])
                    self._sync_tag_search(connection, item_ids, bookmark_ids)
                connection.commit()
        except sqlite3.IntegrityError as exc:
            raise TagError(
                "已经有同名标签；如果它们相同，可以使用“合并”。",
                code="tag.error.duplicate",
            ) from exc
        self._revision += 1
        return self.get_tag(current.id)

    def save_tag(
        self,
        tag_id: int | None,
        *,
        name: str,
        kind: str,
        color: str = DEFAULT_TAG_COLOR,
        parent_id: int | None = None,
        aliases: Iterable[str] = (),
    ) -> Tag:
        """Create or update a tag and replace its aliases atomically."""
        current = self.get_tag(tag_id) if tag_id is not None else None
        cleaned_name = validate_tag_name(name)
        cleaned_kind = validate_tag_kind(kind)
        cleaned_color = validate_tag_color(color)
        requested: dict[str, str] = {}
        for raw in aliases:
            alias = validate_tag_alias(raw)
            requested.setdefault(alias.casefold(), alias)
        name_key = cleaned_name.casefold()
        if name_key in requested:
            raise TagError("这个别名已被标签名或其它别名占用。", code="tag.error.alias_duplicate")
        try:
            with self.database.connection() as connection:
                search_changed = False
                if (current is None or name_key != current.name.casefold()) and connection.execute(
                    "SELECT 1 FROM tag_aliases WHERE alias_key = ?", (name_key,)
                ).fetchone():
                    raise TagError("已经有同名标签别名；请换一个名称。", code="tag.error.duplicate")
                if requested:
                    keys = tuple(requested)
                    marks = ",".join("?" for _ in keys)
                    if connection.execute(
                        f"SELECT 1 FROM tags WHERE name_key IN ({marks}) LIMIT 1", keys
                    ).fetchone():
                        raise TagError(
                            "这个别名已被标签名或其它别名占用。",
                            code="tag.error.alias_duplicate",
                        )
                    other_tag = -1 if current is None else current.id
                    if connection.execute(
                        f"SELECT 1 FROM tag_aliases WHERE alias_key IN ({marks}) "
                        "AND tag_id != ? LIMIT 1",
                        (*keys, other_tag),
                    ).fetchone():
                        raise TagError(
                            "这个别名已被标签名或其它别名占用。",
                            code="tag.error.alias_duplicate",
                        )
                if current is None:
                    parent_value = self._validate_parent(connection, None, parent_id, cleaned_kind)
                    now = _utc_now()
                    cursor = connection.execute(
                        """
                        INSERT INTO tags
                            (name, name_key, kind, color, parent_id, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cleaned_name,
                            name_key,
                            cleaned_kind,
                            cleaned_color,
                            parent_value,
                            now,
                            now,
                        ),
                    )
                    saved_id = int(cast(int, cursor.lastrowid))
                else:
                    if cleaned_kind != current.kind:
                        if current.parent_id is not None:
                            parent_row = connection.execute(
                                "SELECT kind FROM tags WHERE id = ?", (current.parent_id,)
                            ).fetchone()
                            if parent_row is None or str(parent_row["kind"]) != cleaned_kind:
                                raise TagError(
                                    "标签类型变更会与父标签类型冲突。",
                                    code="tag.error.kind_in_use",
                                )
                        child_kinds = {
                            str(row["kind"])
                            for row in connection.execute(
                                "SELECT DISTINCT kind FROM tags WHERE parent_id = ?",
                                (current.id,),
                            ).fetchall()
                        }
                        if child_kinds - {cleaned_kind}:
                            raise TagError(
                                "标签类型变更会与子标签类型冲突。",
                                code="tag.error.kind_in_use",
                            )
                    parent_value = self._validate_parent(
                        connection, current.id, parent_id, cleaned_kind
                    )
                    connection.execute(
                        """
                        UPDATE tags
                        SET name = ?, name_key = ?, kind = ?, color = ?, parent_id = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            cleaned_name,
                            name_key,
                            cleaned_kind,
                            cleaned_color,
                            parent_value,
                            _utc_now(),
                            current.id,
                        ),
                    )
                    saved_id = current.id
                    search_changed = cleaned_name != current.name or requested != {
                        alias.casefold(): alias for alias in current.aliases
                    }
                connection.execute("DELETE FROM tag_aliases WHERE tag_id = ?", (saved_id,))
                now = _utc_now()
                for alias_key, alias in requested.items():
                    connection.execute(
                        """
                        INSERT INTO tag_aliases (tag_id, alias, alias_key, created_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (saved_id, alias, alias_key, now),
                    )
                if current is not None and search_changed:
                    item_ids, bookmark_ids = self._tag_search_targets(connection, [saved_id])
                    self._sync_tag_search(connection, item_ids, bookmark_ids)
                connection.commit()
        except sqlite3.IntegrityError as exc:
            raise TagError(
                "已经有同名标签；如果它们相同，可以使用“合并”。",
                code="tag.error.duplicate",
            ) from exc
        self._revision += 1
        return self.get_tag(saved_id)

    def add_tag_alias(self, tag_id: int, alias: str) -> Tag:
        """Add an alternate name; aliases are unique across names and aliases."""
        current = self.get_tag(tag_id)
        cleaned_alias = validate_tag_alias(alias)
        alias_key = cleaned_alias.casefold()
        with self.database.connection() as connection:
            if (
                connection.execute("SELECT 1 FROM tags WHERE name_key = ?", (alias_key,)).fetchone()
                or connection.execute(
                    "SELECT 1 FROM tag_aliases WHERE alias_key = ?", (alias_key,)
                ).fetchone()
            ):
                raise TagError(
                    "这个别名已被标签名或其它别名占用。", code="tag.error.alias_duplicate"
                )
            try:
                connection.execute(
                    """
                    INSERT INTO tag_aliases (tag_id, alias, alias_key, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (current.id, cleaned_alias, alias_key, _utc_now()),
                )
                item_ids, bookmark_ids = self._tag_search_targets(connection, [current.id])
                self._sync_tag_search(connection, item_ids, bookmark_ids)
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise TagError(
                    "这个别名已被标签名或其它别名占用。", code="tag.error.alias_duplicate"
                ) from exc
        self._revision += 1
        return self.get_tag(current.id)

    @staticmethod
    def _rewrite_saved_filter_tag_refs(
        connection: sqlite3.Connection, source_id: int, target_id: int
    ) -> None:
        """Keep saved filters and smart collections pointing at the merged tag."""
        rows = connection.execute("SELECT id, payload_json FROM saved_filters").fetchall()
        now = _utc_now()
        for row in rows:
            try:
                payload = json.loads(str(row["payload_json"]))
            except (TypeError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            changed = False
            for key in ("tags", "excluded_tags"):
                raw = payload.get(key)
                if not isinstance(raw, list):
                    continue
                if not any(
                    isinstance(value, int) and not isinstance(value, bool) and value == source_id
                    for value in raw
                ):
                    continue
                rewritten: list[object] = []
                for value in raw:
                    replaced = (
                        target_id
                        if isinstance(value, int)
                        and not isinstance(value, bool)
                        and value == source_id
                        else value
                    )
                    if replaced not in rewritten:
                        rewritten.append(replaced)
                payload[key] = rewritten
                changed = True
            if changed:
                connection.execute(
                    "UPDATE saved_filters SET payload_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(payload, ensure_ascii=False, sort_keys=True), now, int(row["id"])),
                )

    def delete_tag(self, tag_id: int) -> None:
        self.get_tag(tag_id)
        with self.database.connection() as connection:
            tag_key = int(tag_id)
            item_ids, bookmark_ids = self._tag_search_targets(connection, [tag_key])
            connection.execute("DELETE FROM tags WHERE id = ?", (tag_key,))
            self._sync_tag_search(connection, item_ids, bookmark_ids)
            connection.commit()
        self._revision += 1

    def merge_tags(self, source_id: int, target_id: int) -> TagMergeResult:
        source_id = int(source_id)
        target_id = int(target_id)
        if source_id == target_id:
            raise TagError("不能把标签合并到它自己。", code="tag.error.same_merge")
        self.get_tag(source_id)
        target = self.get_tag(target_id)
        moved_manual = 0
        moved_metadata = 0
        moved_bookmark_links = 0
        with self.database.connection() as connection:
            try:
                affected_items, affected_bookmarks = self._tag_search_targets(
                    connection, [source_id, target_id]
                )
                rows = connection.execute(
                    """
                    SELECT item_id, origin, created_at FROM item_tags
                    WHERE tag_id = ? ORDER BY item_id, origin
                    """,
                    (source_id,),
                ).fetchall()
                for row in rows:
                    cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO item_tags
                            (item_id, tag_id, origin, created_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (row["item_id"], target_id, row["origin"], row["created_at"]),
                    )
                    if cursor.rowcount > 0:
                        if row["origin"] == "manual":
                            moved_manual += 1
                        else:
                            moved_metadata += 1
                bookmark_rows = connection.execute(
                    "SELECT bookmark_id, created_at FROM bookmark_tags WHERE tag_id = ?",
                    (source_id,),
                ).fetchall()
                for row in bookmark_rows:
                    cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO bookmark_tags
                            (bookmark_id, tag_id, created_at)
                        VALUES (?, ?, ?)
                        """,
                        (row["bookmark_id"], target_id, row["created_at"]),
                    )
                    if cursor.rowcount > 0:
                        moved_bookmark_links += 1
                # Move aliases and children. Children keep their hierarchy only
                # when their kind matches the target and no cycle is introduced.
                # Reassign (not copy) aliases: alias_key is globally unique and
                # the source rows still hold their keys until the source is gone.
                connection.execute(
                    "UPDATE OR IGNORE tag_aliases SET tag_id = ? WHERE tag_id = ?",
                    (target_id, source_id),
                )
                self._rewrite_saved_filter_tag_refs(connection, source_id, target_id)
                target_ancestors: set[int] = set()
                ancestor = target.parent_id
                while ancestor is not None and ancestor not in target_ancestors:
                    target_ancestors.add(int(ancestor))
                    ancestor_row = connection.execute(
                        "SELECT parent_id FROM tags WHERE id = ?", (int(ancestor),)
                    ).fetchone()
                    ancestor = (
                        int(ancestor_row["parent_id"])
                        if ancestor_row is not None and ancestor_row["parent_id"] is not None
                        else None
                    )
                children = connection.execute(
                    "SELECT id, kind FROM tags WHERE parent_id = ?", (source_id,)
                ).fetchall()
                for child in children:
                    child_id = int(child["id"])
                    keep_parent = (
                        str(child["kind"]) == target.kind
                        and child_id != target_id
                        and child_id not in target_ancestors
                    )
                    connection.execute(
                        "UPDATE tags SET parent_id = ? WHERE id = ?",
                        (target_id if keep_parent else None, child_id),
                    )
                connection.execute("DELETE FROM tags WHERE id = ?", (source_id,))
                self._sync_tag_search(connection, affected_items, affected_bookmarks)
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise
        self._revision += 1
        return TagMergeResult(
            source_id=source_id,
            target_id=target_id,
            moved_manual=moved_manual,
            moved_metadata=moved_metadata,
            moved_bookmark_links=moved_bookmark_links,
        )
