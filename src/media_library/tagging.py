"""Tag management with DLsite-style kinds and separate manual / metadata links."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from .database import Database
from .search_index import rebuild as rebuild_search_index

TAG_KINDS: tuple[str, ...] = (
    "highlights",
    "situations",
    "play",
    "items",
    "characters",
    "appearance",
    "mania",
    "dlsite_genres",
)
TAG_KIND_SOURCE: dict[str, str] = {
    "highlights": "こだわり/アピール",
    "situations": "シチュエーション/系統",
    "play": "プレイ/えっち傾向",
    "items": "アイテム/道具",
    "characters": "キャラクター/衣装",
    "appearance": "外見/身体的特徴",
    "mania": "R-18G/マニア",
    "dlsite_genres": "DLsite ジャンル",
}
TAG_ORIGINS: tuple[str, ...] = ("manual", "metadata")
TAG_NAME_MAX_LENGTH = 40
DEFAULT_TAG_COLOR = "#5ad5c6"
TAG_COLOR_CHOICES: tuple[tuple[str, str], ...] = (
    ("teal", "#5ad5c6"),
    ("amber", "#f5c56b"),
    ("coral", "#ff9eaa"),
    ("violet", "#b8a1ff"),
    ("sky", "#7fc8ff"),
    ("mint", "#91dc9b"),
    ("rose", "#e3a7d8"),
    ("slate", "#a9bccb"),
)
_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")


class TagError(ValueError):
    """Invalid tag data or operation, with a message suitable for the UI."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Tag:
    id: int
    name: str
    kind: str
    color: str
    manual_count: int
    metadata_count: int
    total_count: int
    bookmark_count: int
    created_at: str
    updated_at: str
    parent_id: int | None = None
    aliases: tuple[str, ...] = ()

    @property
    def usage_count(self) -> int:
        return self.total_count + self.bookmark_count


@dataclass(frozen=True, slots=True)
class ItemTag:
    id: int
    name: str
    kind: str
    color: str
    origins: tuple[str, ...]

    @property
    def is_manual(self) -> bool:
        return "manual" in self.origins

    @property
    def is_metadata(self) -> bool:
        return "metadata" in self.origins


@dataclass(frozen=True, slots=True)
class TagMergeResult:
    source_id: int
    target_id: int
    moved_manual: int
    moved_metadata: int
    moved_bookmark_links: int = 0


@dataclass(frozen=True, slots=True)
class TagManualRow:
    """One manual item-tag link captured inside a reversible snapshot."""

    item_id: int
    tag_id: int
    created_at: str


@dataclass(frozen=True, slots=True)
class TagMutationResult:
    """Counts plus before/after manual snapshots for one tag command."""

    action: str
    item_ids: tuple[int, ...]
    tag_ids: tuple[int, ...]
    success_count: int
    skipped_count: int
    before: tuple[TagManualRow, ...]
    after: tuple[TagManualRow, ...]
    revision: int
    skipped_reasons: tuple[tuple[str, int], ...] = ()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def validate_tag_name(name: str) -> str:
    if not isinstance(name, str):
        raise TagError("标签名必须是文字。", code="tag.error.name_type")
    cleaned = " ".join(name.split())
    if not cleaned:
        raise TagError("标签名不能为空。", code="tag.error.name_empty")
    if len(cleaned) > TAG_NAME_MAX_LENGTH:
        raise TagError(
            f"标签名不能超过 {TAG_NAME_MAX_LENGTH} 个字符。",
            code="tag.error.name_too_long",
        )
    if any(ord(character) < 32 for character in cleaned):
        raise TagError("标签名不能包含控制字符。", code="tag.error.name_control")
    return cleaned


def validate_tag_kind(kind: str) -> str:
    if kind not in TAG_KINDS:
        raise TagError("请选择一个 DLsite 标签类型。", code="tag.error.kind")
    return kind


def validate_tag_color(color: str) -> str:
    if not isinstance(color, str) or not _COLOR_RE.fullmatch(color):
        raise TagError("标签颜色必须是 #RRGGBB 格式。", code="tag.error.color")
    return color.lower()


def validate_tag_alias(alias: str) -> str:
    if not isinstance(alias, str):
        raise TagError("标签别名必须是文字。", code="tag.error.alias_type")
    cleaned = " ".join(alias.split())
    if not cleaned:
        raise TagError("标签别名不能为空。", code="tag.error.alias_empty")
    if len(cleaned) > TAG_NAME_MAX_LENGTH:
        raise TagError(
            f"标签别名不能超过 {TAG_NAME_MAX_LENGTH} 个字符。",
            code="tag.error.alias_too_long",
        )
    if any(ord(character) < 32 for character in cleaned):
        raise TagError("标签别名不能包含控制字符。", code="tag.error.alias_control")
    return cleaned


class _Unset:
    """Type of the sentinel used for omitted keyword arguments."""

    __slots__ = ()


_UNSET = _Unset()


def _kind_rank(kind: str) -> int:
    return TAG_KINDS.index(kind) if kind in TAG_KINDS else len(TAG_KINDS)


def descendant_tag_sets(
    connection: sqlite3.Connection, tag_ids: Iterable[int]
) -> dict[int, set[int]]:
    """Map each selected tag id to itself plus all of its descendants."""
    children: dict[int, list[int]] = {}
    for row in connection.execute("SELECT id, parent_id FROM tags").fetchall():
        parent = row["parent_id"]
        if parent is not None:
            children.setdefault(int(parent), []).append(int(row["id"]))
    result: dict[int, set[int]] = {}
    for root in tag_ids:
        seen: set[int] = set()
        stack = [int(root)]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(children.get(current, ()))
        result[int(root)] = seen
    return result


def order_tag_tree(tags: Sequence[Tag]) -> list[tuple[Tag, int]]:
    """Order tags of one kind as a tree; return ``(tag, depth)`` pairs."""
    by_id = {tag.id: tag for tag in tags}
    children: dict[int, list[Tag]] = {}
    roots: list[Tag] = []
    for tag in tags:
        if tag.parent_id is not None and tag.parent_id in by_id:
            children.setdefault(tag.parent_id, []).append(tag)
        else:
            roots.append(tag)
    ordered: list[tuple[Tag, int]] = []
    visited: set[int] = set()

    def walk(tag: Tag, depth: int) -> None:
        if tag.id in visited:
            return
        visited.add(tag.id)
        ordered.append((tag, depth))
        for child in sorted(children.get(tag.id, []), key=lambda item: item.name.casefold()):
            walk(child, depth + 1)

    for root in sorted(roots, key=lambda item: item.name.casefold()):
        walk(root, 0)
    for tag in sorted(tags, key=lambda item: item.name.casefold()):
        walk(tag, 0)
    return ordered


class TagService:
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
                  WHERE tag_id = tags.id AND origin = 'manual') AS manual_count,
               (SELECT COUNT(DISTINCT item_id) FROM item_tags
                  WHERE tag_id = tags.id AND origin = 'metadata') AS metadata_count,
               (SELECT COUNT(DISTINCT item_id) FROM item_tags
                  WHERE tag_id = tags.id) AS total_count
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
                if (
                    cleaned_name != current.name
                    or cleaned_kind != current.kind
                    or parent_value != current.parent_id
                ):
                    rebuild_search_index(connection)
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
                    changed = True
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
                    changed = (
                        cleaned_name != current.name
                        or cleaned_kind != current.kind
                        or parent_value != current.parent_id
                        or requested != {alias.casefold(): alias for alias in current.aliases}
                    )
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
                if changed or requested:
                    rebuild_search_index(connection)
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
                rebuild_search_index(connection)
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
            connection.execute("DELETE FROM tags WHERE id = ?", (int(tag_id),))
            rebuild_search_index(connection)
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
                rebuild_search_index(connection)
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

    # ------------------------------------------------------------------ item links
    def item_ids_with_any_tag(self) -> set[int]:
        """Return ids of items that currently have at least one tag link."""
        with self.database.connection() as connection:
            rows = connection.execute("SELECT DISTINCT item_id FROM item_tags").fetchall()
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
                rebuild_search_index(connection)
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
                rebuild_search_index(connection)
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
                rebuild_search_index(connection)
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
                    rebuild_search_index(connection)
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
                rebuild_search_index(connection)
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
                    rebuild_search_index(connection)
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
                    rebuild_search_index(connection)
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
                rebuild_search_index(connection)
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                return False
        self._revision += 1
        return True
