"""Constants and pure helpers shared by the library service and its mixins."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from ..game_progress import GAME_PROGRESS_SORT_RANK
from .models import LibraryError, LibraryItem, missing_item_predicate

SEED_META_KEY = "default_library_seeded"

LIBRARY_SORTS = (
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

_ITEM_FROM = """
    FROM library_items
    JOIN library_roots AS active_root
        ON active_root.id = library_items.root_id
        AND active_root.removed_at IS NULL
    LEFT JOIN item_metadata_fields AS manual_title
        ON manual_title.item_id = library_items.id
        AND manual_title.field = 'title' AND manual_title.origin = 'manual'
    LEFT JOIN item_metadata_fields AS local_title
        ON local_title.item_id = library_items.id
        AND local_title.field = 'title' AND local_title.origin = 'local'
    LEFT JOIN item_metadata_fields AS provider_title
        ON provider_title.item_id = library_items.id
        AND provider_title.field = 'title' AND provider_title.origin = 'provider'
    LEFT JOIN item_metadata_links AS metadata_link
        ON metadata_link.item_id = library_items.id
    LEFT JOIN item_manual_covers AS manual_cover
        ON manual_cover.item_id = library_items.id
    LEFT JOIN item_local_covers AS local_cover
        ON local_cover.item_id = library_items.id
    LEFT JOIN game_progress AS game_progress
        ON game_progress.item_id = library_items.id
"""

_COUNT_FROM = """
    FROM library_items
    JOIN library_roots AS active_root
        ON active_root.id = library_items.root_id
        AND active_root.removed_at IS NULL
"""

_ITEM_SELECT = (
    """
    SELECT library_items.*,
           COALESCE(manual_title.value, local_title.value, provider_title.value)
               AS metadata_title,
           metadata_link.provider_id AS metadata_provider_id,
           metadata_link.provider_item_id AS metadata_provider_item_id,
           manual_cover.stored_filename AS manual_cover_filename,
           local_cover.relative_path AS local_cover_relative,
           game_progress.status AS game_status,
           game_progress.updated_at AS game_updated_at,
           (
               SELECT MAX(game_sessions.started_at)
               FROM game_sessions
               WHERE game_sessions.item_id = library_items.id
           ) AS game_last_started_at
"""
    + _ITEM_FROM
)


def _casefold_value(value: object) -> str:
    return str(value if value is not None else "").casefold()


def order_by_sql(sort: str, offline_root_ids: Sequence[int] = ()) -> str:
    """SQL ORDER BY equivalent to the catalog's in-memory sort rules.

    ``CASEFOLD(expr)`` maps to a deterministic SQLite scalar function evaluated
    once per row, so the B-tree sorts native strings instead of calling back
    into Python for every comparison (``COLLATE`` with a Python collation was
    an order of magnitude slower on 50k rows).

    ``offline_root_ids`` lets the table view's status column sort the same
    way the UI displays availability (offline roots before missing files).
    """
    category = (
        "CASE library_items.category WHEN 'games' THEN 0 WHEN 'anime' THEN 1 "
        "WHEN 'videos' THEN 2 WHEN 'images' THEN 3 WHEN 'voice' THEN 4 ELSE 99 END"
    )
    title = "CASEFOLD(COALESCE(metadata_title, library_items.title))"
    name = "CASEFOLD(library_items.name)"
    default = f"{category}, {title}, {name}, library_items.id"
    if sort == "title":
        return f"{title}, {name}, library_items.id"
    if sort == "title_desc":
        return f"{title} DESC, {name} DESC, library_items.id DESC"
    if sort == "category_desc":
        return f"{category} DESC, {title}, {name}, library_items.id"
    if sort == "recent":
        return f"library_items.indexed_at DESC, {default}"
    if sort == "modified":
        return f"COALESCE(library_items.modified_ns, 0) DESC, {default}"
    if sort == "modified_asc":
        return (
            "CASE WHEN library_items.modified_ns IS NULL THEN 1 ELSE 0 END, "
            f"COALESCE(library_items.modified_ns, 0) ASC, {default}"
        )
    if sort == "size":
        return f"COALESCE(library_items.size_bytes, -1) DESC, {default}"
    if sort == "size_asc":
        return (
            "CASE WHEN library_items.size_bytes IS NULL THEN 1 ELSE 0 END, "
            f"COALESCE(library_items.size_bytes, 0) ASC, {default}"
        )
    if sort == "favorite_first":
        return f"library_items.favorite DESC, {default}"
    if sort == "favorite_last":
        return f"library_items.favorite ASC, {default}"
    if sort == "rating_desc":
        return f"library_items.rating DESC, {default}"
    if sort == "rating_asc":
        return (
            "CASE WHEN library_items.rating = 0 THEN 1 ELSE 0 END, "
            f"library_items.rating ASC, {default}"
        )
    if sort in ("status_asc", "status_desc"):
        missing = missing_item_predicate("library_items")
        offline = ", ".join(str(int(root_id)) for root_id in offline_root_ids)
        if offline:
            status = (
                f"CASE WHEN library_items.root_id IN ({offline}) THEN 1 "
                f"WHEN {missing} THEN 2 ELSE 0 END"
            )
        else:
            status = f"CASE WHEN {missing} THEN 2 ELSE 0 END"
        direction = "ASC" if sort == "status_asc" else "DESC"
        return f"{status} {direction}, {default}"
    if sort == "game_recent":
        return (
            "CASE WHEN game_last_started_at IS NULL THEN 1 ELSE 0 END, "
            f"game_last_started_at DESC, {default}"
        )
    if sort == "game_status":
        ranks = " ".join(
            f"WHEN '{status}' THEN {rank}" for status, rank in GAME_PROGRESS_SORT_RANK.items()
        )
        return (
            "CASE WHEN game_progress.status IS NULL THEN 1 ELSE 0 END, "
            f"CASE game_progress.status {ranks} ELSE 99 END ASC, {default}"
        )
    return default


@dataclass(frozen=True, slots=True)
class CatalogPage:
    """One bounded page of catalog results plus the full matching total."""

    items: list[LibraryItem]
    total: int


def _require_lastrowid(cursor: sqlite3.Cursor, message: str) -> int:
    """Return the id of a freshly inserted row (INSERT always sets it on success)."""
    if cursor.lastrowid is None:  # pragma: no cover - defensive
        raise LibraryError(message)
    return int(cursor.lastrowid)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
