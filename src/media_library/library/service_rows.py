"""Behavioural mixin extracted from LibraryService (service.py)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..metadata.covers import resolve_cover_source
from .models import (
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryItem,
    LibraryStats,
    RootRecord,
    item_is_missing,
    missing_item_predicate,
)
from .service_common import _ITEM_SELECT


class LibraryRowsMixin:
    """Methods of LibraryService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        database: Any
        list_roots: Any
        paths: Any

    @staticmethod
    def _effective_field_sql(field_name: str) -> str:
        """SQL expression for the effective metadata value (manual > local > provider)."""
        return (
            "COALESCE("
            "(SELECT value FROM item_metadata_fields "
            f"WHERE item_id = library_items.id AND field = '{field_name}' AND origin = 'manual'), "
            "(SELECT value FROM item_metadata_fields "
            f"WHERE item_id = library_items.id AND field = '{field_name}' AND origin = 'local'), "
            "(SELECT value FROM item_metadata_fields "
            f"WHERE item_id = library_items.id AND field = '{field_name}' AND origin = 'provider'))"
        )

    def _item_from_row(
        self,
        row: sqlite3.Row,
        roots: dict[int, RootRecord],
        *,
        covers_dir: Path | None = None,
    ) -> LibraryItem | None:
        """Build one display item from a catalog join row."""
        root_record = roots.get(int(row["root_id"]))
        if root_record is None:
            return None
        online = root_record.online
        missing = item_is_missing(row["is_missing"], row["missing_at"])
        item_availability = "offline" if not online else ("missing" if missing else "available")
        base_root = (
            root_record.resolved_root
            if online and root_record.resolved_root is not None
            else Path(root_record.last_known_path)
        )
        full_path = base_root / str(row["relative_path"])
        if (
            row["manual_cover_filename"] is None
            and row["metadata_provider_id"] is None
            and row["local_cover_relative"] is None
        ):
            cover_path = None
        else:
            cover_state = resolve_cover_source(
                covers_dir if covers_dir is not None else self.paths.covers_dir,
                manual_filename=row["manual_cover_filename"],
                provider_id=row["metadata_provider_id"],
                provider_item_id=row["metadata_provider_item_id"],
                local_relative=row["local_cover_relative"],
                item_path=full_path,
                is_folder=str(row["kind"]) == "folder",
                available=item_availability == "available",
            )
            cover_path = cover_state.path
        return LibraryItem(
            id=int(row["id"]),
            root_id=int(row["root_id"]),
            category=str(row["category"]),
            relative_path=str(row["relative_path"]),
            name=str(row["name"]),
            title=str(row["title"]),
            kind=str(row["kind"]),
            size_bytes=row["size_bytes"],
            modified_ns=row["modified_ns"],
            indexed_at=str(row["indexed_at"]),
            is_missing=missing,
            availability=item_availability,
            root_path=str(base_root),
            full_path=str(full_path),
            display_title=(str(row["metadata_title"]) if row["metadata_title"] else None),
            is_favorite=bool(row["favorite"]),
            cover_path=cover_path,
            rating=int(row["rating"]),
            missing_at=row["missing_at"],
            game_status=(str(row["game_status"]) if row["game_status"] else None),
            game_updated_at=(str(row["game_updated_at"]) if row["game_updated_at"] else None),
            game_last_started_at=(
                str(row["game_last_started_at"]) if row["game_last_started_at"] else None
            ),
        )

    def get_items_by_ids(self, item_ids: Sequence[int]) -> dict[int, LibraryItem]:
        """Return only the requested catalog items keyed by id.

        Search and display commands often need a handful of related items.  A
        targeted lookup avoids materializing the complete catalog for those
        callers while keeping the same path, availability and metadata-cover
        rules as :meth:`list_items`.
        """
        ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not ids:
            return {}
        roots = {root.id: root for root in self.list_roots()}
        result: dict[int, LibraryItem] = {}
        with self.database.connection() as connection:
            # Stay well below SQLite's variable limit across supported builds.
            for offset in range(0, len(ids), 500):
                chunk = ids[offset : offset + 500]
                placeholders = ", ".join("?" for _ in chunk)
                rows = connection.execute(
                    _ITEM_SELECT + f" WHERE library_items.id IN ({placeholders})",
                    chunk,
                ).fetchall()
                for row in rows:
                    item = self._item_from_row(row, roots)
                    if item is not None:
                        result[item.id] = item
        return result

    def set_rating(self, item_id: int, rating: int) -> int:
        """Set the 0-5 star personal rating for one media item."""
        if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= 5:
            raise LibraryError("Rating must be an integer from 0 to 5")
        with self.database.connection() as connection:
            cursor = connection.execute(
                "UPDATE library_items SET rating = ? WHERE id = ?",
                (rating, int(item_id)),
            )
            connection.commit()
            if cursor.rowcount == 0:
                raise LibraryError("Library item not found")
        return rating

    def set_favorite(self, item_id: int, favorite: bool) -> bool:
        with self.database.connection() as connection:
            cursor = connection.execute(
                "UPDATE library_items SET favorite = ? WHERE id = ?",
                (int(bool(favorite)), int(item_id)),
            )
            connection.commit()
            if cursor.rowcount == 0:
                raise LibraryError("Library item not found")
        return bool(favorite)

    def counts_by_category(self) -> dict[str, int]:
        counts: dict[str, int] = dict.fromkeys(FOLDER_CATEGORIES, 0)
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT library_items.category AS category, COUNT(*) AS count
                FROM library_items
                JOIN library_roots AS active_root
                    ON active_root.id = library_items.root_id
                    AND active_root.removed_at IS NULL
                WHERE library_items.is_ignored = 0
                  AND NOT EXISTS (
                    SELECT 1 FROM mixed_nodes AS mixed_hidden
                    WHERE mixed_hidden.library_item_id = library_items.id
                )
                GROUP BY library_items.category
                """
            ).fetchall()
            total_row = connection.execute(
                """
                SELECT COUNT(*) AS count FROM library_items
                JOIN library_roots AS active_root
                    ON active_root.id = library_items.root_id
                    AND active_root.removed_at IS NULL
                WHERE library_items.is_ignored = 0
                """
            ).fetchone()
        for row in rows:
            category = str(row["category"])
            if category in counts:
                counts[category] = int(row["count"])
        counts["all"] = int(total_row["count"]) if total_row is not None else 0
        return counts

    def hidden_counts_by_category(self) -> dict[str, int]:
        """Return how many library items each category hides due to mixed membership."""
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT li.category AS category, COUNT(*) AS count
                FROM mixed_nodes AS mn
                JOIN library_items AS li ON li.id = mn.library_item_id
                JOIN library_roots AS active_root
                    ON active_root.id = li.root_id
                    AND active_root.removed_at IS NULL
                WHERE li.is_ignored = 0
                GROUP BY li.category
                """
            ).fetchall()
        return {str(row["category"]): int(row["count"]) for row in rows}

    def hidden_library_item_ids(self) -> set[int]:
        """Return catalog item ids hidden from original categories by mixed membership."""
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT mn.library_item_id FROM mixed_nodes AS mn
                JOIN library_items AS li ON li.id = mn.library_item_id
                WHERE mn.library_item_id IS NOT NULL AND li.is_ignored = 0
                """
            ).fetchall()
        return {int(row["library_item_id"]) for row in rows}

    def catalog_stats(self) -> LibraryStats:
        """Aggregate whole-library totals without materialising every item.

        Availability mirrors :meth:`list_items`: an item is offline while its
        root volume is unavailable, otherwise it is missing when either missing
        marker says it was removed. Bookmark and inbox entries are not included.
        """
        roots = {root.id: root for root in self.list_roots()}
        with self.database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT root_id, favorite,
                       CASE WHEN {missing_item_predicate()} THEN 1 ELSE 0 END
                           AS effective_missing,
                       COUNT(*) AS count, COALESCE(SUM(size_bytes), 0) AS size
                FROM library_items
                WHERE is_ignored = 0
                GROUP BY root_id, effective_missing, favorite
                """
            ).fetchall()
        total = available = offline = missing = favorites = size_bytes = 0
        for row in rows:
            root = roots.get(int(row["root_id"]))
            if root is None:
                continue
            count = int(row["count"])
            total += count
            size_bytes += int(row["size"])
            if int(row["favorite"]):
                favorites += count
            if not root.online:
                offline += count
            elif row["effective_missing"]:
                missing += count
            else:
                available += count
        return LibraryStats(
            total=total,
            available=available,
            offline=offline,
            missing=missing,
            favorites=favorites,
            size_bytes=size_bytes,
        )
