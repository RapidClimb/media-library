"""Filter/view state encoding and persistent saved (smart) filters."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from .database import Database
from .game_progress import FILTER_GAME_STATUSES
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
    "game_status",
    "game_recent",
)
FILTER_AVAILABILITY: tuple[str, ...] = ("all", "available", "offline", "missing")
FILTER_COMPLETION: tuple[str, ...] = ("all", "finished", "unfinished")
FILTER_GAME_STATUS: tuple[str, ...] = FILTER_GAME_STATUSES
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
    excluded_tags: tuple[int, ...] = ()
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
    game_status: str = "all"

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
            or self.game_status != "all"
        )

    @property
    def active(self) -> bool:
        return bool(self.tags or self.excluded_tags or self.favorites_only or self.advanced_active)

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "category": self.category,
            "tags": list(self.tags),
            "excluded_tags": list(self.excluded_tags),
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
        # Omit the default so existing view-state JSON stays byte-compatible
        # with settings schema v13 and its exact-dict assertions.
        if self.game_status != "all":
            data["game_status"] = self.game_status
        return data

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
        excluded_raw = raw.get("excluded_tags", ())
        excluded_tags: list[int] = []
        if isinstance(excluded_raw, (list, tuple)):
            for value in excluded_raw:
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value > 0
                    and value not in excluded_tags
                ):
                    excluded_tags.append(value)
        # An explicit exclusion wins when the same tag appears in both lists.
        if excluded_tags:
            excluded_set = set(excluded_tags)
            tags = [tag_id for tag_id in tags if tag_id not in excluded_set]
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
        game_status = raw.get("game_status", "all")
        if game_status not in FILTER_GAME_STATUS:
            game_status = "all"
        category = raw.get("category", "all")
        if category not in FILTER_CATEGORIES:
            category = "all"
        return cls(
            category=category,
            tags=tuple(tags),
            excluded_tags=tuple(excluded_tags),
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
            game_status=game_status,
        )


@dataclass(frozen=True, slots=True)
class SavedFilter:
    id: int
    name: str
    state: LibraryFilterState
    created_at: str
    updated_at: str
    query: str = ""
    is_smart: bool = False
    sort_order: int = 0
    icon: str = ""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class SavedFilterService:
    """CRUD for named filter presets stored in ``saved_filters``."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def _connection(self) -> sqlite3.Connection:
        return self.database.connect()

    @staticmethod
    def _payload(raw: sqlite3.Row) -> tuple[object, object]:
        try:
            payload = json.loads(str(raw["payload_json"]))
        except (TypeError, ValueError):
            payload = {}
        return payload, raw["payload_json"]

    @classmethod
    def _row_to_filter(cls, row: sqlite3.Row) -> SavedFilter:
        payload, _raw = cls._payload(row)
        data = payload if isinstance(payload, dict) else {}
        keys = row.keys()

        def _column(name: str, default: object) -> object:
            return row[name] if name in keys else default

        sort_raw = _column("sort_order", 0)
        sort_order = (
            int(sort_raw) if isinstance(sort_raw, int) and not isinstance(sort_raw, bool) else 0
        )
        return SavedFilter(
            id=int(row["id"]),
            name=str(row["name"]),
            state=LibraryFilterState.from_dict(payload),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            query=_clean_text(data.get("query", "")),
            is_smart=bool(_column("is_smart", 0)),
            sort_order=sort_order,
            icon=str(_column("icon", "") or ""),
        )

    def list_filters(self) -> list[SavedFilter]:
        connection = self._connection()
        try:
            rows = connection.execute("SELECT * FROM saved_filters WHERE is_smart = 0").fetchall()
        finally:
            connection.close()
        filters = [self._row_to_filter(row) for row in rows]
        filters.sort(key=lambda item: (item.name.casefold(), item.id))
        return filters

    def list_smart_collections(self) -> list[SavedFilter]:
        connection = self._connection()
        try:
            rows = connection.execute(
                "SELECT * FROM saved_filters WHERE is_smart = 1 ORDER BY sort_order, id"
            ).fetchall()
        finally:
            connection.close()
        return [self._row_to_filter(row) for row in rows]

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
                    WHERE id = ? AND is_smart = 0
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

    def save_smart_collection(
        self,
        name: str,
        state: LibraryFilterState,
        *,
        query: str = "",
        icon: str | None = None,
        collection_id: int | None = None,
    ) -> SavedFilter:
        """Create or update an ``is_smart = 1`` collection in ``saved_filters``."""
        cleaned = validate_filter_name(name)
        payload = state.to_dict()
        payload["query"] = _clean_text(query)
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        now = _utc_now()
        icon_value = "" if icon is None else str(icon)[:60]
        connection = self._connection()
        try:
            if collection_id is None:
                row = connection.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) AS top FROM saved_filters "
                    "WHERE is_smart = 1"
                ).fetchone()
                next_order = int(row["top"]) + 1 if row is not None else 0
                cursor = connection.execute(
                    """
                    INSERT INTO saved_filters
                        (name, name_key, payload_json, created_at, updated_at,
                         is_smart, sort_order, icon)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (cleaned, cleaned.casefold(), payload_json, now, now, next_order, icon_value),
                )
                lastrowid = cursor.lastrowid
                if lastrowid is None:  # pragma: no cover - SQLite sets it after INSERT
                    raise FilterError("无法读取新智能合集的编号。", code="filter.error.save_failed")
                saved_id = int(lastrowid)
            else:
                saved_id = int(collection_id)
                if icon is None:
                    cursor = connection.execute(
                        """
                        UPDATE saved_filters
                        SET name = ?, name_key = ?, payload_json = ?, updated_at = ?
                        WHERE id = ? AND is_smart = 1
                        """,
                        (cleaned, cleaned.casefold(), payload_json, now, saved_id),
                    )
                else:
                    cursor = connection.execute(
                        """
                        UPDATE saved_filters
                        SET name = ?, name_key = ?, payload_json = ?, updated_at = ?, icon = ?
                        WHERE id = ? AND is_smart = 1
                        """,
                        (cleaned, cleaned.casefold(), payload_json, now, icon_value, saved_id),
                    )
                if cursor.rowcount == 0:
                    raise FilterError("这个智能合集已经不存在。", code="filter.error.missing")
            sync_saved_filter(connection, saved_id)
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise FilterError(
                "已经有同名的已保存方案，请换一个名字。", code="filter.error.duplicate"
            ) from exc
        finally:
            connection.close()
        return self.get_filter(saved_id)

    def reorder_smart_collections(self, ordered_ids: list[int]) -> list[SavedFilter]:
        connection = self._connection()
        try:
            for position, filter_id in enumerate(ordered_ids):
                connection.execute(
                    "UPDATE saved_filters SET sort_order = ? WHERE id = ? AND is_smart = 1",
                    (position, int(filter_id)),
                )
            connection.commit()
        finally:
            connection.close()
        return self.list_smart_collections()

    def smart_collection_warnings(self, filter_id: int) -> tuple[str, ...]:
        """Return stable warning codes for stale conditions in a smart collection."""
        connection = self._connection()
        try:
            row = connection.execute(
                "SELECT payload_json FROM saved_filters WHERE id = ? AND is_smart = 1",
                (int(filter_id),),
            ).fetchone()
            if row is None:
                return ("corrupt",)
            try:
                payload = json.loads(str(row["payload_json"]))
            except (TypeError, ValueError):
                return ("corrupt",)
            if not isinstance(payload, dict):
                return ("corrupt",)
            warnings: list[str] = []
            invalid = False
            missing_tag = False
            for key in ("tags", "excluded_tags"):
                raw_ids = payload.get(key, ())
                if not isinstance(raw_ids, (list, tuple)):
                    invalid = True
                    continue
                tag_ids: list[int] = []
                for value in raw_ids:
                    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                        tag_ids.append(value)
                    else:
                        invalid = True
                if tag_ids:
                    placeholders = ", ".join("?" for _ in tag_ids)
                    existing = {
                        int(tag_row["id"])
                        for tag_row in connection.execute(
                            f"SELECT id FROM tags WHERE id IN ({placeholders})", tag_ids
                        ).fetchall()
                    }
                    if any(tag_id not in existing for tag_id in tag_ids):
                        missing_tag = True
            if missing_tag:
                warnings.append("missing_tag")
        finally:
            connection.close()
        if payload.get("category", "all") not in FILTER_CATEGORIES:
            invalid = True
        if payload.get("tag_match", "any") not in ("any", "all"):
            invalid = True
        if "favorites_only" in payload and not isinstance(payload.get("favorites_only"), bool):
            invalid = True
        if "rating_min" in payload:
            rating = payload.get("rating_min")
            if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= 5:
                invalid = True
        for year_key in ("year_from", "year_to"):
            if payload.get(year_key) is not None and _clean_year(payload.get(year_key)) is None:
                invalid = True
        if payload.get("availability", "all") not in FILTER_AVAILABILITY:
            invalid = True
        if payload.get("completion", "all") not in FILTER_COMPLETION:
            invalid = True
        if payload.get("game_status", "all") not in FILTER_GAME_STATUS:
            invalid = True
        if payload.get("sort", "default") not in FILTER_SORTS:
            invalid = True
        for text_key in ("creator", "artists", "voice_actors", "query"):
            if text_key in payload and not isinstance(payload.get(text_key), str):
                invalid = True
        if invalid:
            warnings.append("invalid_condition")
        return tuple(warnings)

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
