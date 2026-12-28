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
class CollectionMembershipRow:
    """One membership row captured inside a reversible snapshot."""

    item_id: int
    added_at: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class CollectionMutationResult:
    """Counts plus before/after snapshots for one collection membership command."""

    action: str
    collection_id: int
    collection_name: str
    item_ids: tuple[int, ...]
    success_count: int
    skipped_count: int
    before: tuple[CollectionMembershipRow, ...]
    after: tuple[CollectionMembershipRow, ...]
    before_updated_at: str
    after_updated_at: str
    before_cover_item_id: int | None
    after_cover_item_id: int | None
    revision: int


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
    #: Members currently excluded from the aggregate because they are missing
    #: or on an offline root (N-14).  They stay in the collection and return
    #: automatically once the file / root is available again.
    unavailable_count: int = 0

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
            WHERE counted.collection_id = c.id AND counted_root.removed_at IS NULL
              AND counted_item.is_ignored = 0) AS item_count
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
    JOIN library_items AS li ON li.id = ci.item_id AND li.is_ignored = 0
    JOIN library_roots AS active_root
        ON active_root.id = li.root_id AND active_root.removed_at IS NULL
    WHERE ci.collection_id = ?
    ORDER BY ci.sort_order, ci.added_at, li.id
"""


def _collection_stats_select(offline_root_count: int) -> str:
    """Statistics SQL; N-14 excludes missing items and offline-root members.

    ``offline_root_count`` trusted ``?`` placeholders follow the collection id
    parameter.  Unavailable members stay in ``collection_items`` and are only
    left out of this read-only aggregate, so they return after recovery.
    """
    offline_case = ""
    if offline_root_count > 0:
        placeholders = ", ".join("?" for _ in range(offline_root_count))
        offline_case = f"WHEN li.root_id IN ({placeholders}) THEN 0"
    return f"""
    WITH collection_members AS (
        SELECT li.id AS item_id, li.size_bytes AS size_bytes,
               CASE
                   WHEN li.is_missing = 1 OR li.missing_at IS NOT NULL THEN 0
                   {offline_case}
                   ELSE 1
               END AS available
        FROM collection_items AS ci
        JOIN library_items AS li ON li.id = ci.item_id AND li.is_ignored = 0
        JOIN library_roots AS active_root
            ON active_root.id = li.root_id AND active_root.removed_at IS NULL
        WHERE ci.collection_id = ?
    ),
    members AS (
        SELECT item_id, size_bytes FROM collection_members WHERE available = 1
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
        (SELECT COUNT(*) FROM collection_members WHERE available = 0) AS unavailable_count,
        (SELECT COALESCE(SUM(size_bytes), 0) FROM members) AS total_size_bytes,
        playback.view_count, playback.view_seconds, playback.last_playback_at,
        games.game_count, games.game_seconds, games.last_game_at,
        completion.completed_count, completion.last_completed_at
    FROM playback
    CROSS JOIN games
    CROSS JOIN completion
    """


_COLLECTION_STATS_SELECT = _collection_stats_select(0)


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
                WHERE item.category = 'images' AND item.is_ignored = 0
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
    @staticmethod
    def _membership_rows(
        connection: sqlite3.Connection, collection_id: int
    ) -> tuple[CollectionMembershipRow, ...]:
        rows = connection.execute(
            """
            SELECT item_id, added_at, sort_order FROM collection_items
            WHERE collection_id = ? ORDER BY sort_order, added_at, item_id
            """,
            (int(collection_id),),
        ).fetchall()
        return tuple(
            CollectionMembershipRow(
                item_id=int(row["item_id"]),
                added_at=str(row["added_at"]),
                sort_order=int(row["sort_order"]),
            )
            for row in rows
        )

    def add_items_with_snapshot(
        self, collection_id: int, item_ids: Iterable[int]
    ) -> CollectionMutationResult:
        """Append items and return counts plus before/after membership snapshots."""
        collection_key = _coerce_id(collection_id, "Collection id")
        normalized_ids = _normalize_item_ids(item_ids)
        with self._transaction() as connection:
            row = self._require_collection(connection, collection_key)
            collection_name = str(row["name"])
            before_updated_at = str(row["updated_at"])
            cover_value = row["cover_item_id"]
            before_cover = int(cover_value) if cover_value is not None else None
            self._require_items(connection, normalized_ids)
            before = self._membership_rows(connection, collection_key)
            existing = {member.item_id for member in before}
            pending = [item_id for item_id in normalized_ids if item_id not in existing]
            if pending:
                next_order = max((member.sort_order for member in before), default=-1) + 1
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
                after_row = self._require_collection(connection, collection_key)
                after_updated_at = str(after_row["updated_at"])
            else:
                after_row = row
                after_updated_at = before_updated_at
            after = self._membership_rows(connection, collection_key)
            after_cover_raw = after_row["cover_item_id"]
            after_cover = int(after_cover_raw) if after_cover_raw is not None else None
        return CollectionMutationResult(
            action="add",
            collection_id=collection_key,
            collection_name=collection_name,
            item_ids=tuple(normalized_ids),
            success_count=len(pending),
            skipped_count=max(0, len(normalized_ids) - len(pending)),
            before=before,
            after=after,
            before_updated_at=before_updated_at,
            after_updated_at=after_updated_at,
            before_cover_item_id=before_cover,
            after_cover_item_id=after_cover,
            revision=self._revision,
        )

    def remove_items_with_snapshot(
        self,
        collection_id: int,
        item_ids: Iterable[int],
        *,
        clear_cover_if_removed: bool = False,
    ) -> CollectionMutationResult:
        """Remove memberships (optionally clearing their cover) with snapshots."""
        collection_key = _coerce_id(collection_id, "Collection id")
        normalized_ids = _normalize_item_ids(item_ids)
        with self._transaction() as connection:
            row = self._require_collection(connection, collection_key)
            collection_name = str(row["name"])
            before_updated_at = str(row["updated_at"])
            cover_value = row["cover_item_id"]
            before_cover = int(cover_value) if cover_value is not None else None
            self._require_items(connection, normalized_ids)
            before = self._membership_rows(connection, collection_key)
            existing = {member.item_id for member in before}
            chosen = [item_id for item_id in normalized_ids if item_id in existing]
            if chosen:
                placeholders = ", ".join("?" for _ in chosen)
                connection.execute(
                    f"""
                    DELETE FROM collection_items
                    WHERE collection_id = ? AND item_id IN ({placeholders})
                    """,
                    [collection_key, *chosen],
                )
                after_cover = (
                    None if clear_cover_if_removed and before_cover in set(chosen) else before_cover
                )
                now = _utc_now()
                connection.execute(
                    "UPDATE collections SET updated_at = ?, cover_item_id = ? WHERE id = ?",
                    (now, after_cover, collection_key),
                )
                after_row = self._require_collection(connection, collection_key)
                after_updated_at = str(after_row["updated_at"])
            else:
                after_cover = before_cover
                after_row = row
                after_updated_at = before_updated_at
            after = self._membership_rows(connection, collection_key)
            after_cover_raw = after_row["cover_item_id"]
            after_cover = int(after_cover_raw) if after_cover_raw is not None else None
            removed = len(chosen)
        return CollectionMutationResult(
            action="remove",
            collection_id=collection_key,
            collection_name=collection_name,
            item_ids=tuple(normalized_ids),
            success_count=removed,
            skipped_count=max(0, len(normalized_ids) - removed),
            before=before,
            after=after,
            before_updated_at=before_updated_at,
            after_updated_at=after_updated_at,
            before_cover_item_id=before_cover,
            after_cover_item_id=after_cover,
            revision=self._revision,
        )

    def add_items(self, collection_id: int, item_ids: Iterable[int]) -> int:
        """Append existing items to a collection and return how many were added.

        Duplicate ids (within the call and already in the collection) are
        ignored, so repeating the call is safe. New members are appended in the
        given order with strictly increasing ``sort_order`` values starting at 0.
        """
        return self.add_items_with_snapshot(collection_id, item_ids).success_count

    def remove_items(self, collection_id: int, item_ids: Iterable[int]) -> int:
        """Remove memberships from one collection and return how many were removed."""
        return self.remove_items_with_snapshot(collection_id, item_ids).success_count

    def collection_mutation_conflict(self, result: CollectionMutationResult) -> str:
        """Return an undo conflict key, or '' when the captured after-state still holds."""
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT id, updated_at, cover_item_id FROM collections WHERE id = ?",
                (int(result.collection_id),),
            ).fetchone()
            if row is None:
                return "undo.error.collection_missing"
            items = list(result.item_ids)
            if items:
                placeholders = ", ".join("?" for _ in items)
                found = {
                    int(item["id"])
                    for item in connection.execute(
                        f"SELECT id FROM library_items WHERE id IN ({placeholders})", items
                    ).fetchall()
                }
                if any(item_id not in found for item_id in items):
                    return "undo.error.item_missing"
            current = self._membership_rows(connection, result.collection_id)
            current_updated = str(row["updated_at"])
            cover_value = row["cover_item_id"]
            current_cover = int(cover_value) if cover_value is not None else None
        if (
            current != result.after
            or current_updated != result.after_updated_at
            or current_cover != result.after_cover_item_id
            or self._revision != result.revision
        ):
            return "undo.error.changed"
        return ""

    def restore_collection_membership(self, result: CollectionMutationResult) -> bool:
        """Restore membership order/timestamps and collection cover/updated_at."""
        if self.collection_mutation_conflict(result):
            return False
        try:
            with self._transaction() as connection:
                row = connection.execute(
                    "SELECT updated_at, cover_item_id FROM collections WHERE id = ?",
                    (int(result.collection_id),),
                ).fetchone()
                if row is None:
                    raise CollectionError("collection removed")
                current = self._membership_rows(connection, result.collection_id)
                cover_value = row["cover_item_id"]
                current_cover = int(cover_value) if cover_value is not None else None
                if (
                    current != result.after
                    or str(row["updated_at"]) != result.after_updated_at
                    or current_cover != result.after_cover_item_id
                    or self._revision != result.revision
                ):
                    raise CollectionError("collection changed")
                items = list(result.item_ids)
                if items:
                    placeholders = ", ".join("?" for _ in items)
                    found = connection.execute(
                        f"SELECT COUNT(*) AS count FROM library_items WHERE id IN ({placeholders})",
                        items,
                    ).fetchone()
                    if int(found["count"]) != len(set(items)):
                        raise CollectionError("item removed")
                connection.execute(
                    "DELETE FROM collection_items WHERE collection_id = ?",
                    (int(result.collection_id),),
                )
                for member in result.before:
                    connection.execute(
                        """
                        INSERT INTO collection_items
                            (collection_id, item_id, added_at, sort_order)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            int(result.collection_id),
                            member.item_id,
                            member.added_at,
                            member.sort_order,
                        ),
                    )
                connection.execute(
                    "UPDATE collections SET updated_at = ?, cover_item_id = ? WHERE id = ?",
                    (
                        result.before_updated_at,
                        result.before_cover_item_id,
                        int(result.collection_id),
                    ),
                )
                sync_collection(connection, int(result.collection_id))
        except CollectionError:
            return False
        return True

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
    def get_collection_stats(
        self,
        collection_id: int,
        *,
        offline_root_ids: Iterable[int] = (),
    ) -> CollectionStats:
        """Aggregate member sizes, playback/game history, and completion state.

        Only records whose ``item_id`` is a current accessible member are
        counted.  Missing items and members on roots listed in
        ``offline_root_ids`` are excluded from the aggregate and reported once
        in ``unavailable_count``; they stay in the collection and return after
        the root/file is available again (N-14).  An item that belongs to
        several collections is counted independently in each one.  Reading
        statistics never changes memberships, their order, any library data,
        or the collection timestamps.

        Raises :class:`CollectionError` when ``collection_id`` is not a valid
        existing collection id.
        """
        collection_key = _coerce_id(collection_id, "Collection id")
        offline_ids: list[int] = []
        for raw_id in offline_root_ids:
            root_id = _coerce_id(raw_id, "Root id")
            if root_id not in offline_ids:
                offline_ids.append(root_id)
        select_sql = (
            _collection_stats_select(len(offline_ids)) if offline_ids else _COLLECTION_STATS_SELECT
        )
        params: list[object] = [*offline_ids, collection_key]
        with self.database.connection() as connection:
            self._require_collection(connection, collection_key)
            row = connection.execute(select_sql, tuple(params)).fetchone()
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
            unavailable_count=int(row["unavailable_count"] or 0),
        )
