"""Filter/view state encoding and persistent saved (smart) filters."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from .database import Database
from .search_index import remove_entity, sync_saved_filter

FILTER_NAME_MAX_LENGTH = 60
FILTER_TEXT_MAX_LENGTH = 100
FILTER_SORTS: tuple[str, ...] = (
    "default",
    "title",
    "title_desc",
    "recent",
    "modified",
    "modified_asc",
    "size",
    "size_asc",
    "favorite_first",
    "favorite_last",
    "rating_desc",
    "rating_asc",
    "category_desc",
    "status_asc",
    "status_desc",
)
FILTER_AVAILABILITY: tuple[str, ...] = ("all", "available", "offline", "missing")
FILTER_COMPLETION: tuple[str, ...] = ("all", "finished", "unfinished")
FILTER_CATEGORIES: tuple[str, ...] = (
    "all",
    "games",
    "anime",
    "videos",
    "images",
    "voice",
    "bookmarks",
    "inbox",
)


class FilterError(ValueError):
    """Invalid saved-filter name or payload."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


def validate_filter_name(name: str) -> str:
    cleaned = " ".join(str(name).split()) if isinstance(name, str) else ""
    if not cleaned:
        raise FilterError("筛选方案名称不能为空。", code="filter.error.name_empty")
    if len(cleaned) > FILTER_NAME_MAX_LENGTH:
        raise FilterError(
            f"筛选方案名称不能超过 {FILTER_NAME_MAX_LENGTH} 个字符。",
            code="filter.error.name_too_long",
        )
    if any(ord(character) < 32 for character in cleaned):
        raise FilterError("筛选方案名称不能包含控制字符。", code="filter.error.name_control")
    return cleaned


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:FILTER_TEXT_MAX_LENGTH]


def _clean_year(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1000 <= value <= 9999 else None


@dataclass(frozen=True, slots=True)
class LibraryFilterState:
    """Serializable filter and sort state for the library and bookmark views."""

    category: str = "all"
    tags: tuple[int, ...] = ()
    tag_match: str = "any"
    favorites_only: bool = False
    rating_min: int = 0
    year_from: int | None = None
    year_to: int | None = None
    creator: str = ""
    artists: str = ""
    voice_actors: str = ""
    availability: str = "all"
    sort: str = "default"
    completion: str = "all"

    @property
    def advanced_active(self) -> bool:
        return bool(
            self.rating_min > 0
            or self.year_from is not None
            or self.year_to is not None
            or self.creator
            or self.artists
            or self.voice_actors
            or self.availability != "all"
            or self.completion != "all"
        )

    @property
    def active(self) -> bool:
        return bool(self.tags or self.favorites_only or self.advanced_active)

    def to_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "tags": list(self.tags),
            "tag_match": self.tag_match,
            "favorites_only": self.favorites_only,
            "rating_min": self.rating_min,
            "year_from": self.year_from,
            "year_to": self.year_to,
            "creator": self.creator,
            "artists": self.artists,
            "voice_actors": self.voice_actors,
            "availability": self.availability,
            "sort": self.sort,
            "completion": self.completion,
        }

    @classmethod
    def from_dict(cls, raw: object) -> LibraryFilterState:
        """Build a valid state from untrusted JSON; unknown/invalid fields reset."""
        if not isinstance(raw, dict):
            return cls()
        tags_raw = raw.get("tags", ())
        tags: list[int] = []
        if isinstance(tags_raw, (list, tuple)):
            for value in tags_raw:
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value > 0
                    and value not in tags
                ):
                    tags.append(value)
        tag_match = raw.get("tag_match", "any")
        # Use a tuple here: malformed JSON can carry an unhashable value
        # (e.g. a list), and membership in a tuple cannot raise TypeError.
        if tag_match not in ("any", "all"):
            tag_match = "any"
        favorites_only = raw.get("favorites_only", False)
        if not isinstance(favorites_only, bool):
            favorites_only = False
        rating_raw = raw.get("rating_min", 0)
        rating_min = (
            rating_raw
            if isinstance(rating_raw, int)
            and not isinstance(rating_raw, bool)
            and 0 <= rating_raw <= 5
            else 0
        )
        year_from = _clean_year(raw.get("year_from"))
        year_to = _clean_year(raw.get("year_to"))
        if year_from is not None and year_to is not None and year_from > year_to:
            year_from, year_to = year_to, year_from
        availability = raw.get("availability", "all")
        if availability not in FILTER_AVAILABILITY:
            availability = "all"
        sort = raw.get("sort", "default")
        if sort not in FILTER_SORTS:
            sort = "default"
        completion = raw.get("completion", "all")
        if completion not in FILTER_COMPLETION:
            completion = "all"
        category = raw.get("category", "all")
        if category not in FILTER_CATEGORIES:
            category = "all"
        return cls(
            category=category,
            tags=tuple(tags),
            tag_match=tag_match,
            favorites_only=favorites_only,
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=_clean_text(raw.get("creator")),
            artists=_clean_text(raw.get("artists")),
            voice_actors=_clean_text(raw.get("voice_actors")),
            availability=availability,
            sort=sort,
            completion=completion,
        )


@dataclass(frozen=True, slots=True)
class SavedFilter:
    id: int
    name: str
    state: LibraryFilterState
    created_at: str
    updated_at: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class SavedFilterService:
    """CRUD for named filter presets stored in ``saved_filters``."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def _connection(self) -> sqlite3.Connection:
        return self.database.connect()

    @staticmethod
    def _row_to_filter(row: sqlite3.Row) -> SavedFilter:
        try:
            payload = json.loads(str(row["payload_json"]))
        except (TypeError, ValueError):
            payload = {}
        return SavedFilter(
            id=int(row["id"]),
            name=str(row["name"]),
            state=LibraryFilterState.from_dict(payload),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def list_filters(self) -> list[SavedFilter]:
        connection = self._connection()
        try:
            rows = connection.execute("SELECT * FROM saved_filters").fetchall()
        finally:
            connection.close()
        filters = [self._row_to_filter(row) for row in rows]
        filters.sort(key=lambda item: (item.name.casefold(), item.id))
        return filters

    def get_filter(self, filter_id: int) -> SavedFilter:
        connection = self._connection()
        try:
            row = connection.execute(
                "SELECT * FROM saved_filters WHERE id = ?", (int(filter_id),)
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise FilterError("这个筛选方案已经不存在。", code="filter.error.missing")
        return self._row_to_filter(row)

    def save_filter(
        self, name: str, state: LibraryFilterState, *, filter_id: int | None = None
    ) -> SavedFilter:
        cleaned = validate_filter_name(name)
        payload = json.dumps(state.to_dict(), ensure_ascii=False, sort_keys=True)
        now = _utc_now()
        connection = self._connection()
        try:
            if filter_id is None:
                cursor = connection.execute(
                    """
                    INSERT INTO saved_filters (name, name_key, payload_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (cleaned, cleaned.casefold(), payload, now, now),
                )
                lastrowid = cursor.lastrowid
                if lastrowid is None:  # pragma: no cover - SQLite sets it after INSERT
                    raise FilterError("无法读取新筛选方案的编号。", code="filter.error.save_failed")
                saved_id = int(lastrowid)
            else:
                saved_id = int(filter_id)
                cursor = connection.execute(
                    """
                    UPDATE saved_filters
                    SET name = ?, name_key = ?, payload_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (cleaned, cleaned.casefold(), payload, now, saved_id),
                )
                if cursor.rowcount == 0:
                    raise FilterError("这个筛选方案已经不存在。", code="filter.error.missing")
            sync_saved_filter(connection, saved_id)
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise FilterError(
                "已经有同名的筛选方案，请换一个名字。", code="filter.error.duplicate"
            ) from exc
        finally:
            connection.close()
        return self.get_filter(saved_id)

    def delete_filter(self, filter_id: int) -> bool:
        connection = self._connection()
        try:
            cursor = connection.execute("DELETE FROM saved_filters WHERE id = ?", (int(filter_id),))
            if cursor.rowcount > 0:
                remove_entity(connection, "saved_filter", int(filter_id))
            connection.commit()
            return cursor.rowcount > 0
        finally:
            connection.close()
