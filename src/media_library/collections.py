"""Virtual collections: many-to-many groups of existing library items.

Collections are purely virtual. They never move, rename, or copy media files.
Deleting a collection removes only its membership rows; deleting a library item
removes its memberships and clears it as a cover through foreign-key actions.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from .database import Database
from .library.models import item_is_missing
from .search_index import remove_entity, sync_collection

logger = logging.getLogger(__name__)

_UNSET = object()


class CollectionError(RuntimeError):
    """Invalid collection data or an operation that cannot be completed."""


@dataclass(frozen=True, slots=True)
class CollectionRecord:
    """A virtual collection with the number of items it currently contains."""

    id: int
    name: str
    description: str
    cover_item_id: int | None
    rating: int
    created_at: str
    updated_at: str
    item_count: int = 0


@dataclass(frozen=True, slots=True)
class CollectionMember:
    """A library item as shown inside a collection, with its membership data."""

    item_id: int
    name: str
    title: str
    category: str
    kind: str
    relative_path: str
    is_missing: bool
    added_at: str
    sort_order: int
    root_id: int = 0
    display_title: str | None = None
    is_favorite: bool = False
    rating: int = 0
    size_bytes: int | None = None
    indexed_at: str = ""

    @property
    def effective_title(self) -> str:
        return self.display_title or self.title


@dataclass(frozen=True, slots=True)
class CollectionStats:
    """Usage totals for the current members of one collection.

    Sessions are joined through ``collection_items``, so an item that belongs
    to several collections contributes to every collection it is a member of.
    ``last_activity`` is the newest known timestamp among member playback
    sessions, game sessions, and completion records (``None`` when none exist).
    """

    member_count: int = 0
    total_size_bytes: int = 0
    view_count: int = 0
    view_seconds: float = 0.0
    game_count: int = 0
    game_seconds: float = 0.0
    completed_count: int = 0
    last_activity: str | None = None

    @property
    def last_activity_at(self) -> str | None:
        """Alias for :attr:`last_activity`."""
        return self.last_activity


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _coerce_id(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CollectionError(f"{label} must be an integer.")
    return value


def _validate_name(name: object) -> str:
    if not isinstance(name, str):
        raise CollectionError("Collection name must be text.")
    cleaned = name.strip()
    if not cleaned:
        raise CollectionError("Collection name cannot be empty.")
    return cleaned


def _validate_description(description: object) -> str:
    if not isinstance(description, str):
        raise CollectionError("Collection description must be text.")
    return description


def _validate_rating(rating: object) -> int:
    if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= 5:
        raise CollectionError("Collection rating must be an integer from 0 to 5.")
    return rating


def _normalize_item_ids(item_ids: Iterable[int]) -> list[int]:
    """Validate and de-duplicate item ids while keeping their first-seen order."""
    if isinstance(item_ids, (str, bytes)):
        raise CollectionError("Item ids must be an iterable of integers.")
    try:
        raw_ids = list(item_ids)
    except TypeError as exc:
        raise CollectionError("Item ids must be an iterable of integers.") from exc
    normalized: list[int] = []
    seen: set[int] = set()
    for raw_id in raw_ids:
        item_id = _coerce_id(raw_id, "Item id")
        if item_id not in seen:
            seen.add(item_id)
            normalized.append(item_id)
    return normalized


_COLLECTION_SELECT = """
    SELECT c.id, c.name, c.description, c.cover_item_id, c.rating,
           c.created_at, c.updated_at,
           (SELECT COUNT(*) FROM collection_items AS counted
            JOIN library_items AS counted_item ON counted_item.id = counted.item_id
            JOIN library_roots AS counted_root ON counted_root.id = counted_item.root_id
            WHERE counted.collection_id = c.id AND counted_root.removed_at IS NULL) AS item_count
    FROM collections AS c
"""

_MEMBER_SELECT = """
    SELECT ci.item_id, ci.added_at, ci.sort_order,
           li.root_id, li.name, li.title, li.category, li.kind, li.relative_path,
           li.size_bytes, li.is_missing, li.missing_at, li.favorite, li.rating, li.indexed_at,
           COALESCE(
               (SELECT value FROM item_metadata_fields AS manual
                WHERE manual.item_id = li.id AND manual.field = 'title'
                  AND manual.origin = 'manual'),
               (SELECT value FROM item_metadata_fields AS provider
                WHERE provider.item_id = li.id AND provider.field = 'title'
                  AND provider.origin = 'provider')
           ) AS display_title
    FROM collection_items AS ci
    JOIN library_items AS li ON li.id = ci.item_id
    JOIN library_roots AS active_root
        ON active_root.id = li.root_id AND active_root.removed_at IS NULL
    WHERE ci.collection_id = ?
    ORDER BY ci.sort_order, ci.added_at, li.id
"""

_COLLECTION_STATS_SELECT = """
    WITH members AS (
        SELECT li.id AS item_id, li.size_bytes AS size_bytes
        FROM collection_items AS ci
        JOIN library_items AS li ON li.id = ci.item_id
        JOIN library_roots AS active_root
            ON active_root.id = li.root_id AND active_root.removed_at IS NULL
        WHERE ci.collection_id = ?
    ),
    playback AS (
        SELECT COUNT(*) AS view_count,
               COALESCE(SUM(ps.duration_seconds), 0.0) AS view_seconds,
               MAX(ps.started_at) AS last_playback_at
        FROM playback_sessions AS ps
        JOIN members AS m ON m.item_id = ps.item_id
    ),
    games AS (
        SELECT COUNT(*) AS game_count,
               COALESCE(SUM(gs.duration_seconds), 0.0) AS game_seconds,
               MAX(gs.started_at) AS last_game_at
        FROM game_sessions AS gs
        JOIN members AS m ON m.item_id = gs.item_id
    ),
    completion AS (
        SELECT COUNT(*) AS completed_count,
               MAX(pc.updated_at) AS last_completed_at
        FROM playback_completion AS pc
        JOIN members AS m ON m.item_id = pc.item_id
    )
    SELECT
        (SELECT COUNT(*) FROM members) AS member_count,
        (SELECT COALESCE(SUM(size_bytes), 0) FROM members) AS total_size_bytes,
        playback.view_count, playback.view_seconds, playback.last_playback_at,
        games.game_count, games.game_seconds, games.last_game_at,
        completion.completed_count, completion.last_completed_at
    FROM playback
    CROSS JOIN games
    CROSS JOIN completion
"""


class CollectionService:
    """Persists virtual collections and their item memberships; media stays untouched."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._revision = 0

    @property
    def revision(self) -> int:
        """Monotonic write revision used to cache membership lookups in the UI."""
        return self._revision

    @contextmanager
    def _transaction(self):
        """Run one write transaction; validation errors also roll back."""
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
                self._revision += 1
            except CollectionError:
                connection.rollback()
                raise
            except sqlite3.Error as exc:
                connection.rollback()
                raise CollectionError(f"The collection operation failed: {exc}") from exc
            except Exception:
                connection.rollback()
                raise
        finally:
            connection.close()

    @staticmethod
    def _collection_from_row(row: sqlite3.Row) -> CollectionRecord:
        cover_value = row["cover_item_id"]
        return CollectionRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            description=str(row["description"]),
            cover_item_id=int(cover_value) if cover_value is not None else None,
            rating=int(row["rating"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            item_count=int(row["item_count"]),
        )

    @staticmethod
    def _member_from_row(row: sqlite3.Row) -> CollectionMember:
        display_title = row["display_title"]
        size_bytes = row["size_bytes"]
        return CollectionMember(
            item_id=int(row["item_id"]),
            name=str(row["name"]),
            title=str(row["title"]),
            category=str(row["category"]),
            kind=str(row["kind"]),
            relative_path=str(row["relative_path"]),
            is_missing=item_is_missing(row["is_missing"], row["missing_at"]),
            added_at=str(row["added_at"]),
            sort_order=int(row["sort_order"]),
            root_id=int(row["root_id"]),
            display_title=str(display_title) if display_title is not None else None,
            is_favorite=bool(row["favorite"]),
            rating=int(row["rating"] or 0),
            size_bytes=int(size_bytes) if size_bytes is not None else None,
            indexed_at=str(row["indexed_at"]),
        )

    @staticmethod
    def _require_collection(connection: sqlite3.Connection, collection_id: int) -> sqlite3.Row:
        row = connection.execute(
            _COLLECTION_SELECT + " WHERE c.id = ?", (collection_id,)
        ).fetchone()
        if row is None:
            raise CollectionError(f"Collection {collection_id} does not exist.")
        return row

    @staticmethod
    def _require_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
        if not item_ids:
            return
        placeholders = ", ".join("?" for _ in item_ids)
        rows = connection.execute(
            f"SELECT id FROM library_items WHERE id IN ({placeholders})", item_ids
        ).fetchall()
        found = {int(row["id"]) for row in rows}
        missing = [str(item_id) for item_id in item_ids if item_id not in found]
        if missing:
            raise CollectionError("One or more library items do not exist: " + ", ".join(missing))

    # ------------------------------------------------------------------ collections
    def list_collections(self) -> list[CollectionRecord]:
        """Return every collection ordered by name (case-insensitive), then id."""
        with self.database.connection() as connection:
            rows = connection.execute(_COLLECTION_SELECT).fetchall()
        records = [self._collection_from_row(row) for row in rows]
        records.sort(key=lambda record: (record.name.casefold(), record.id))
        return records

    def image_member_ids(self) -> set[int]:
        """Return catalog ids of image items assigned to any collection.

        The badge pass only needs membership ids, not every collection's full
        member rows (which include metadata joins).  A single set query keeps
        that pass proportional to its actual output.
        """
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT DISTINCT membership.item_id
                FROM collection_items AS membership
                JOIN library_items AS item ON item.id = membership.item_id
                JOIN library_roots AS active_root
                    ON active_root.id = item.root_id AND active_root.removed_at IS NULL
                WHERE item.category = 'images'
                """
            ).fetchall()
        return {int(row["item_id"]) for row in rows}

    def get_collection(self, collection_id: int) -> CollectionRecord:
        collection_key = _coerce_id(collection_id, "Collection id")
        with self.database.connection() as connection:
            row = self._require_collection(connection, collection_key)
        return self._collection_from_row(row)

    def create_collection(
        self,
        name: str,
        description: str = "",
        cover_item_id: int | None = None,
        rating: int = 0,
    ) -> CollectionRecord:
        """Create a collection; ``cover_item_id`` is optional and must exist."""
        cleaned_name = _validate_name(name)
        cleaned_description = _validate_description(description)
        cleaned_rating = _validate_rating(rating)
        cover_key = None if cover_item_id is None else _coerce_id(cover_item_id, "Cover item id")
        with self._transaction() as connection:
            if cover_key is not None:
                self._require_items(connection, [cover_key])
            now = _utc_now()
            cursor = connection.execute(
                """
                INSERT INTO collections
                    (name, description, cover_item_id, rating, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cleaned_name, cleaned_description, cover_key, cleaned_rating, now, now),
            )
            row = self._require_collection(connection, int(cursor.lastrowid))
            sync_collection(connection, int(cursor.lastrowid))
        record = self._collection_from_row(row)
        logger.info("Created collection id=%s (%s)", record.id, record.name)
        return record

    def update_collection(
        self,
        collection_id: int,
        name: str | None = None,
        description: str | None = None,
        cover_item_id: object = _UNSET,
        rating: int | None = None,
    ) -> CollectionRecord:
        """Update the supplied fields and bump ``updated_at``.

        ``None`` leaves ``name``, ``description``, and ``rating`` unchanged.
        Pass ``cover_item_id=None`` explicitly to clear the cover.
        """
        collection_key = _coerce_id(collection_id, "Collection id")
        new_name = _validate_name(name) if name is not None else None
        new_description = _validate_description(description) if description is not None else None
        new_rating = _validate_rating(rating) if rating is not None else None
        with self._transaction() as connection:
            current = self._require_collection(connection, collection_key)
            cover_value = current["cover_item_id"]
            if cover_item_id is not _UNSET:
                cover_value = (
                    None if cover_item_id is None else _coerce_id(cover_item_id, "Cover item id")
                )
                if cover_value is not None:
                    self._require_items(connection, [cover_value])
            connection.execute(
                """
                UPDATE collections
                SET name = ?, description = ?, cover_item_id = ?, rating = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    current["name"] if new_name is None else new_name,
                    current["description"] if new_description is None else new_description,
                    cover_value,
                    current["rating"] if new_rating is None else new_rating,
                    _utc_now(),
                    collection_key,
                ),
            )
            row = self._require_collection(connection, collection_key)
            sync_collection(connection, collection_key)
        return self._collection_from_row(row)

    def delete_collection(self, collection_id: int) -> None:
        """Delete a collection and its memberships; library items are untouched."""
        collection_key = _coerce_id(collection_id, "Collection id")
        with self._transaction() as connection:
            self._require_collection(connection, collection_key)
            connection.execute("DELETE FROM collections WHERE id = ?", (collection_key,))
            remove_entity(connection, "collection", collection_key)
        logger.info("Deleted collection id=%s (library items untouched)", collection_key)

    # ------------------------------------------------------------------ membership
    def add_items(self, collection_id: int, item_ids: Iterable[int]) -> int:
        """Append existing items to a collection and return how many were added.

        Duplicate ids (within the call and already in the collection) are
        ignored, so repeating the call is safe. New members are appended in the
        given order with strictly increasing ``sort_order`` values starting at 0.
        """
        collection_key = _coerce_id(collection_id, "Collection id")
        normalized_ids = _normalize_item_ids(item_ids)
        with self._transaction() as connection:
            self._require_collection(connection, collection_key)
            self._require_items(connection, normalized_ids)
            existing = {
                int(row["item_id"])
                for row in connection.execute(
                    "SELECT item_id FROM collection_items WHERE collection_id = ?",
                    (collection_key,),
                ).fetchall()
            }
            pending = [item_id for item_id in normalized_ids if item_id not in existing]
            if not pending:
                return 0
            last_order = connection.execute(
                "SELECT COALESCE(MAX(sort_order), -1) AS last_order "
                "FROM collection_items WHERE collection_id = ?",
                (collection_key,),
            ).fetchone()["last_order"]
            next_order = int(last_order) + 1
            now = _utc_now()
            for item_id in pending:
                connection.execute(
                    """
                    INSERT INTO collection_items
                        (collection_id, item_id, added_at, sort_order)
                    VALUES (?, ?, ?, ?)
                    """,
                    (collection_key, item_id, now, next_order),
                )
                next_order += 1
            connection.execute(
                "UPDATE collections SET updated_at = ? WHERE id = ?",
                (now, collection_key),
            )
        return len(pending)

    def remove_items(self, collection_id: int, item_ids: Iterable[int]) -> int:
        """Remove memberships from one collection and return how many were removed."""
        collection_key = _coerce_id(collection_id, "Collection id")
        normalized_ids = _normalize_item_ids(item_ids)
        with self._transaction() as connection:
            self._require_collection(connection, collection_key)
            self._require_items(connection, normalized_ids)
            if not normalized_ids:
                return 0
            placeholders = ", ".join("?" for _ in normalized_ids)
            cursor = connection.execute(
                f"""
                DELETE FROM collection_items
                WHERE collection_id = ? AND item_id IN ({placeholders})
                """,
                [collection_key, *normalized_ids],
            )
            removed = int(cursor.rowcount)
            if removed:
                connection.execute(
                    "UPDATE collections SET updated_at = ? WHERE id = ?",
                    (_utc_now(), collection_key),
                )
        return removed

    def list_members(self, collection_id: int) -> list[CollectionMember]:
        """Return UI-ready members ordered by ``sort_order``, then ``added_at``."""
        collection_key = _coerce_id(collection_id, "Collection id")
        with self.database.connection() as connection:
            self._require_collection(connection, collection_key)
            rows = connection.execute(_MEMBER_SELECT, (collection_key,)).fetchall()
        return [self._member_from_row(row) for row in rows]

    def list_collections_for_item(self, item_id: int) -> list[CollectionRecord]:
        """Return the collections that contain one existing library item."""
        item_key = _coerce_id(item_id, "Item id")
        with self.database.connection() as connection:
            self._require_items(connection, [item_key])
            rows = connection.execute(
                _COLLECTION_SELECT
                + """
                JOIN collection_items AS membership ON membership.collection_id = c.id
                WHERE membership.item_id = ?
                """,
                (item_key,),
            ).fetchall()
        records = [self._collection_from_row(row) for row in rows]
        records.sort(key=lambda record: (record.name.casefold(), record.id))
        return records

    def list_item_collections(self, item_id: int) -> list[CollectionRecord]:
        """Alias for :meth:`list_collections_for_item` used by item-detail UIs."""
        return self.list_collections_for_item(item_id)

    # ------------------------------------------------------------------ statistics
    def get_collection_stats(self, collection_id: int) -> CollectionStats:
        """Aggregate member sizes, playback/game history, and completion state.

        Only records whose ``item_id`` is a current member are counted. An item
        that belongs to several collections is counted independently in each
        one. Reading statistics never changes memberships, their order, any
        library data, or the collection timestamps.

        Raises :class:`CollectionError` when ``collection_id`` is not a valid
        existing collection id.
        """
        collection_key = _coerce_id(collection_id, "Collection id")
        with self.database.connection() as connection:
            self._require_collection(connection, collection_key)
            row = connection.execute(_COLLECTION_STATS_SELECT, (collection_key,)).fetchone()
        if row is None:  # pragma: no cover - the aggregate always returns one row
            raise CollectionError(f"Collection {collection_key} does not exist.")
        activity = [
            value
            for value in (
                row["last_playback_at"],
                row["last_game_at"],
                row["last_completed_at"],
            )
            if value is not None
        ]
        return CollectionStats(
            member_count=int(row["member_count"] or 0),
            total_size_bytes=int(row["total_size_bytes"] or 0),
            view_count=int(row["view_count"] or 0),
            view_seconds=float(row["view_seconds"] or 0.0),
            game_count=int(row["game_count"] or 0),
            game_seconds=float(row["game_seconds"] or 0.0),
            completed_count=int(row["completed_count"] or 0),
            last_activity=max(activity) if activity else None,
        )
