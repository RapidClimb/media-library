"""Read-only snapshot of temporarily unavailable items (N-14).

The snapshot is built from existing states only; nothing is written to the
database, the filesystem, or any media file:

* roots whose recorded volume is not mounted (``volume_offline``);
* roots whose volume is mounted but registered folder is missing
  (``path_missing``);
* catalog items on online roots that a scan marked as missing
  (``item_missing``);
* inbox moves currently in flight inside this process (``moving``).

Ratings, tags, collections and history stay attached to the unchanged
``library_items`` rows, so entries return to their normal views as soon as a
root/volume is back and the rescan finishes.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .database import Database
from .library.models import (
    CATEGORY_ORDER,
    ROOT_STATE_ONLINE,
    ROOT_STATE_PATH_MISSING,
    ROOT_STATE_VOLUME_OFFLINE,
    RootRecord,
    missing_item_predicate,
)

if TYPE_CHECKING:
    from .library.service import LibraryService
    from .moving import MoveService

logger = logging.getLogger(__name__)

#: The recorded volume could not be located anywhere (drive unplugged / unmounted).
REASON_VOLUME_OFFLINE = ROOT_STATE_VOLUME_OFFLINE
#: The volume is mounted, but the registered root folder is missing.
REASON_ROOT_MISSING = ROOT_STATE_PATH_MISSING
#: The root is online, but a scan did not find the item on disk.
REASON_ITEM_MISSING = "item_missing"
#: An inbox move (or undo) is currently in flight inside this process.
REASON_MOVING = "moving"

#: Display order of the unavailable groups.
UNAVAILABLE_REASONS: tuple[str, ...] = (
    REASON_VOLUME_OFFLINE,
    REASON_ROOT_MISSING,
    REASON_ITEM_MISSING,
    REASON_MOVING,
)
ROOT_REASONS = frozenset({REASON_VOLUME_OFFLINE, REASON_ROOT_MISSING})
_METADATA_CHUNK = 400


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _int_or_none(value: object) -> int | None:
    if value is None or not isinstance(value, (int, str)):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _join_known_path(root_path: str, relative_path: str) -> str:
    if not relative_path:
        return root_path
    return str(Path(root_path) / relative_path)


@dataclass(frozen=True, slots=True)
class UnavailableRoot:
    """One configured root that is currently offline or path-missing."""

    root_id: int
    category: str
    state: str
    volume_label: str
    volume_serial: str
    relative_path: str
    known_path: str
    item_count: int = 0
    last_seen_at: str | None = None


@dataclass(frozen=True, slots=True)
class UnavailableEntry:
    """One unavailable catalog item or in-flight move shown in the view."""

    reason: str
    item_id: int | None
    root_id: int | None
    category: str
    name: str
    title: str
    relative_path: str
    full_path: str
    root_path: str
    volume_label: str
    volume_serial: str
    last_seen_at: str | None
    size_bytes: int | None = None
    rating: int = 0
    tags: tuple[str, ...] = ()
    collections: tuple[str, ...] = ()
    destination_path: str | None = None
    move_method: str = ""
    operation: str = ""

    @property
    def display_title(self) -> str:
        return self.title or self.name


@dataclass(frozen=True, slots=True)
class UnavailableSnapshot:
    """Read-only result of :meth:`UnavailableService.snapshot`."""

    roots: tuple[UnavailableRoot, ...] = ()
    entries: tuple[UnavailableEntry, ...] = ()
    generated_at: str = ""

    @property
    def total(self) -> int:
        """Number of unavailable entries (roots without items are not entries)."""
        return len(self.entries)

    @property
    def is_empty(self) -> bool:
        return not self.entries and not self.roots

    @property
    def counts(self) -> dict[str, int]:
        counts = dict.fromkeys(UNAVAILABLE_REASONS, 0)
        for entry in self.entries:
            if entry.reason in counts:
                counts[entry.reason] += 1
        return counts

    def entries_for(self, reason: str) -> tuple[UnavailableEntry, ...]:
        return tuple(entry for entry in self.entries if entry.reason == reason)

    def roots_for(self, state: str) -> tuple[UnavailableRoot, ...]:
        return tuple(root for root in self.roots if root.state == state)

    def root_by_id(self, root_id: int) -> UnavailableRoot | None:
        return next((root for root in self.roots if root.root_id == root_id), None)


@dataclass(frozen=True, slots=True)
class UnavailableCounts:
    """Cheap counters for sidebar badges without materialising every entry."""

    volume_offline_items: int = 0
    path_missing_items: int = 0
    missing_items: int = 0
    moving_items: int = 0

    @property
    def total(self) -> int:
        return (
            self.volume_offline_items
            + self.path_missing_items
            + self.missing_items
            + self.moving_items
        )


class UnavailableService:
    """Build unavailable snapshots from root states and catalog rows (read-only)."""

    def __init__(
        self,
        database: Database,
        library: LibraryService,
        mover: MoveService | None = None,
    ) -> None:
        self.database = database
        self.library = library
        self.mover = mover

    # ------------------------------------------------------------------ root states
    def root_states(self) -> dict[int, str]:
        """Map every active root id to online / volume_offline / path_missing."""
        return {root.id: root.state for root in self.library.list_roots()}

    def recovered_root_ids(self, previous_states: Mapping[int, str]) -> tuple[int, ...]:
        """Root ids that were unavailable in ``previous_states`` and are online now."""
        current = self.root_states()
        return tuple(
            root_id
            for root_id, state in sorted(previous_states.items())
            if state != ROOT_STATE_ONLINE and current.get(root_id) == ROOT_STATE_ONLINE
        )

    def counts(self) -> UnavailableCounts:
        """Count unavailable items by group using cached root states."""
        roots = self.library.list_roots()
        volume_ids = tuple(root.id for root in roots if root.state == REASON_VOLUME_OFFLINE)
        path_ids = tuple(root.id for root in roots if root.state == REASON_ROOT_MISSING)
        online_ids = tuple(root.id for root in roots if root.online)
        volume_items = path_items = missing_items = 0
        with self.database.connection() as connection:
            volume_items = self._count_root_items(connection, volume_ids)
            path_items = self._count_root_items(connection, path_ids)
            if online_ids:
                placeholders = ", ".join("?" for _ in online_ids)
                row = connection.execute(
                    f"""
                    SELECT COUNT(*) AS count FROM library_items
                    WHERE root_id IN ({placeholders})
                      AND is_ignored = 0
                      AND {missing_item_predicate()}
                    """,
                    online_ids,
                ).fetchone()
                missing_items = int(row["count"] or 0) if row is not None else 0
        moving = len(self.mover.active_moves()) if self.mover is not None else 0
        return UnavailableCounts(
            volume_offline_items=volume_items,
            path_missing_items=path_items,
            missing_items=missing_items,
            moving_items=moving,
        )

    @staticmethod
    def _count_root_items(connection: sqlite3.Connection, root_ids: Sequence[int]) -> int:
        if not root_ids:
            return 0
        placeholders = ", ".join("?" for _ in root_ids)
        row = connection.execute(
            f"SELECT COUNT(*) AS count FROM library_items WHERE root_id IN ({placeholders}) "
            "AND is_ignored = 0",
            tuple(root_ids),
        ).fetchone()
        return int(row["count"] or 0) if row is not None else 0

    # ------------------------------------------------------------------ snapshot
    def snapshot(self) -> UnavailableSnapshot:
        """Return every unavailable root and entry, ordered for display."""
        roots = self.library.list_roots()
        offline_roots = sorted(
            (root for root in roots if not root.online),
            key=lambda root: (CATEGORY_ORDER.get(root.category, 99), root.id),
        )
        online_roots = {root.id: root for root in roots if root.online}
        entries: list[UnavailableEntry] = []
        unavailable_roots: list[UnavailableRoot] = []

        with self.database.connection() as connection:
            offline_rows = self._offline_root_rows(connection, offline_roots)
            missing_rows = self._missing_rows(connection, tuple(online_roots))
            metadata = self._load_metadata(
                connection,
                [int(row["id"]) for row in offline_rows] + [int(row["id"]) for row in missing_rows],
            )

        rows_by_root: dict[int, list[sqlite3.Row]] = {}
        for row in offline_rows:
            rows_by_root.setdefault(int(row["root_id"]), []).append(row)
        for root in offline_roots:
            rows = rows_by_root.get(root.id, [])
            timestamps = [str(row["indexed_at"]) for row in rows if row["indexed_at"]]
            known_path = str(root.resolved_root or root.last_known_path)
            unavailable_roots.append(
                UnavailableRoot(
                    root_id=root.id,
                    category=root.category,
                    state=root.state,
                    volume_label=root.volume_label,
                    volume_serial=root.volume_serial,
                    relative_path=root.relative_path,
                    known_path=known_path,
                    item_count=len(rows),
                    last_seen_at=max(timestamps) if timestamps else None,
                )
            )
            for row in rows:
                entries.append(
                    self._entry_from_row(
                        row,
                        reason=root.state,
                        root_id=root.id,
                        root_path=known_path,
                        volume_label=root.volume_label,
                        volume_serial=root.volume_serial,
                        last_seen_at=_text(row["indexed_at"]) or None,
                        metadata=metadata,
                    )
                )

        for row in missing_rows:
            online_root = online_roots.get(int(row["root_id"]))
            if online_root is None:  # pragma: no cover - guarded by the SQL root filter
                continue
            root_path = str(online_root.resolved_root or online_root.last_known_path)
            entries.append(
                self._entry_from_row(
                    row,
                    reason=REASON_ITEM_MISSING,
                    root_id=online_root.id,
                    root_path=root_path,
                    volume_label=online_root.volume_label,
                    volume_serial=online_root.volume_serial,
                    last_seen_at=_text(row["missing_at"]) or _text(row["indexed_at"]) or None,
                    metadata=metadata,
                )
            )

        if self.mover is not None:
            for move in self.mover.active_moves():
                entries.append(
                    UnavailableEntry(
                        reason=REASON_MOVING,
                        item_id=None,
                        root_id=None,
                        category=move.category,
                        name=move.final_name,
                        title=move.original_name,
                        relative_path="",
                        full_path=str(move.source),
                        root_path=str(move.source.parent),
                        volume_label="",
                        volume_serial="",
                        last_seen_at=move.started_at,
                        destination_path=str(move.destination),
                        move_method=move.method,
                        operation=move.operation,
                    )
                )

        reason_order = {reason: index for index, reason in enumerate(UNAVAILABLE_REASONS)}
        entries.sort(
            key=lambda entry: (
                reason_order.get(entry.reason, 99),
                CATEGORY_ORDER.get(entry.category, 99),
                entry.root_path.casefold(),
                entry.relative_path.casefold(),
                entry.name.casefold(),
                entry.item_id or 0,
            )
        )
        return UnavailableSnapshot(
            roots=tuple(unavailable_roots),
            entries=tuple(entries),
            generated_at=_utc_now(),
        )

    def _offline_root_rows(
        self, connection: sqlite3.Connection, offline_roots: Sequence[RootRecord]
    ) -> list[sqlite3.Row]:
        root_ids = [root.id for root in offline_roots]
        if not root_ids:
            return []
        placeholders = ", ".join("?" for _ in root_ids)
        return list(
            connection.execute(
                f"""
                SELECT * FROM library_items
                WHERE root_id IN ({placeholders}) AND is_ignored = 0
                ORDER BY category, relative_path COLLATE NOCASE, id
                """,
                tuple(root_ids),
            ).fetchall()
        )

    def _missing_rows(
        self, connection: sqlite3.Connection, online_root_ids: Sequence[int]
    ) -> list[sqlite3.Row]:
        if not online_root_ids:
            return []
        placeholders = ", ".join("?" for _ in online_root_ids)
        return list(
            connection.execute(
                f"""
                SELECT * FROM library_items
                WHERE root_id IN ({placeholders})
                  AND is_ignored = 0
                  AND {missing_item_predicate()}
                ORDER BY category, relative_path COLLATE NOCASE, id
                """,
                tuple(online_root_ids),
            ).fetchall()
        )

    def _entry_from_row(
        self,
        row: sqlite3.Row,
        *,
        reason: str,
        root_id: int,
        root_path: str,
        volume_label: str,
        volume_serial: str,
        last_seen_at: str | None,
        metadata: Mapping[int, tuple[tuple[str, ...], tuple[str, ...]]],
    ) -> UnavailableEntry:
        item_id = int(row["id"])
        tags, collections = metadata.get(item_id, ((), ()))
        relative_path = _text(row["relative_path"])
        return UnavailableEntry(
            reason=reason,
            item_id=item_id,
            root_id=root_id,
            category=_text(row["category"]),
            name=_text(row["name"]),
            title=_text(row["title"]) or _text(row["name"]),
            relative_path=relative_path,
            full_path=_join_known_path(root_path, relative_path),
            root_path=root_path,
            volume_label=volume_label,
            volume_serial=volume_serial,
            last_seen_at=last_seen_at,
            size_bytes=_int_or_none(row["size_bytes"]),
            rating=_int_or_none(row["rating"]) or 0,
            tags=tags,
            collections=collections,
        )

    def _load_metadata(
        self, connection: sqlite3.Connection, item_ids: Sequence[int]
    ) -> dict[int, tuple[tuple[str, ...], tuple[str, ...]]]:
        """Return ``item_id -> (tag names, collection names)`` in display order."""
        unique_ids = list(dict.fromkeys(item_ids))
        tags: dict[int, list[str]] = {item_id: [] for item_id in unique_ids}
        collections: dict[int, list[str]] = {item_id: [] for item_id in unique_ids}
        for start in range(0, len(unique_ids), _METADATA_CHUNK):
            chunk = unique_ids[start : start + _METADATA_CHUNK]
            placeholders = ", ".join("?" for _ in chunk)
            for row in connection.execute(
                f"""
                SELECT it.item_id AS item_id, t.name AS name
                FROM item_tags AS it
                JOIN tags AS t ON t.id = it.tag_id
                WHERE it.item_id IN ({placeholders})
                ORDER BY t.name COLLATE NOCASE, t.name
                """,
                tuple(chunk),
            ):
                names = tags[int(row["item_id"])]
                name = _text(row["name"])
                if name and name not in names:
                    names.append(name)
            for row in connection.execute(
                f"""
                SELECT ci.item_id AS item_id, c.name AS name
                FROM collection_items AS ci
                JOIN collections AS c ON c.id = ci.collection_id
                WHERE ci.item_id IN ({placeholders})
                ORDER BY c.name COLLATE NOCASE, c.name
                """,
                tuple(chunk),
            ):
                names = collections[int(row["item_id"])]
                name = _text(row["name"])
                if name and name not in names:
                    names.append(name)
        return {
            item_id: (tuple(tags[item_id]), tuple(collections[item_id])) for item_id in unique_ids
        }


__all__ = [
    "REASON_ITEM_MISSING",
    "REASON_MOVING",
    "REASON_ROOT_MISSING",
    "REASON_VOLUME_OFFLINE",
    "ROOT_REASONS",
    "UNAVAILABLE_REASONS",
    "UnavailableCounts",
    "UnavailableEntry",
    "UnavailableRoot",
    "UnavailableService",
    "UnavailableSnapshot",
]
