"""Tag constants, records, validation helpers and hierarchy utilities."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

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
