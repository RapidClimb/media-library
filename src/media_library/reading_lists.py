"""Reading / watch queues (N-04): named lists over catalog items with order and progress.

Queues reference catalog items only: they never move files, never rewrite item
states, and never touch reading or playback progress. Membership changes
(append, remove, reorder) return before/after snapshots so the session undo
service can restore membership and order without rolling progress back.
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

logger = logging.getLogger(__name__)

FINISHED_PERCENT = 99.5


class ReadingListError(Exception):
    """Raised when a queue operation cannot be applied safely."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _coerce_id(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReadingListError(f"{label} must be an integer.")
    return value


def _validate_name(name: object) -> str:
    if not isinstance(name, str):
        raise ReadingListError("Queue name must be text.")
    cleaned = name.strip()
    if not cleaned:
        raise ReadingListError("Queue name cannot be empty.")
    return cleaned


def _name_key(name: str) -> str:
    return name.strip().casefold()


def _normalize_item_ids(item_ids: Iterable[int]) -> list[int]:
    if isinstance(item_ids, (str, bytes)):
        raise ReadingListError("Item ids must be an iterable of integers.")
    try:
        raw_ids = list(item_ids)
    except TypeError as exc:
        raise ReadingListError("Item ids must be an iterable of integers.") from exc
    normalized: list[int] = []
    seen: set[int] = set()
    for raw_id in raw_ids:
        item_id = _coerce_id(raw_id, "Item id")
        if item_id not in seen:
            seen.add(item_id)
            normalized.append(item_id)
    return normalized


@dataclass(frozen=True, slots=True)
class ReadingListRecord:
    id: int
    name: str
    item_count: int
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class ReadingListMember:
    list_id: int
    item_id: int
    name: str
    title: str
    category: str
    kind: str
    relative_path: str
    is_missing: bool
    added_at: str
    sort_order: int
    reading_percent: float | None = None
    reading_updated_at: str | None = None
    playback_percent: float | None = None
    playback_updated_at: str | None = None
    manual_completed: bool = False

    @property
    def effective_title(self) -> str:
        cleaned = self.title.strip()
        return cleaned if cleaned else self.name

    def _latest_percent(self) -> float | None:
        candidates: list[tuple[str, float]] = []
        if self.reading_percent is not None:
            candidates.append((self.reading_updated_at or "", float(self.reading_percent)))
        if self.playback_percent is not None:
            candidates.append((self.playback_updated_at or "", float(self.playback_percent)))
        if not candidates:
            return None
        return max(candidates)[1]

    @property
    def progress_kind(self) -> str:
        """One of ``missing`` / ``completed`` / ``in_progress`` / ``not_started``."""
        if self.is_missing:
            return "missing"
        if self.manual_completed:
            return "completed"
        if self.reading_percent is not None and self.reading_percent >= FINISHED_PERCENT:
            return "completed"
        if self.playback_percent is not None and self.playback_percent >= FINISHED_PERCENT:
            return "completed"
        latest = self._latest_percent()
        if latest is not None and latest > 0:
            return "in_progress"
        return "not_started"

    @property
    def progress_percent(self) -> float | None:
        if self.progress_kind == "missing":
            return None
        if self.progress_kind == "completed" and self.manual_completed:
            latest = self._latest_percent()
            return latest if latest is not None else 100.0
        return self._latest_percent()


@dataclass(frozen=True, slots=True)
class ReadingListMembershipRow:
    item_id: int
    added_at: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class ReadingListMutationResult:
    action: str
    list_id: int
    list_name: str
    item_ids: tuple[int, ...]
    success_count: int
    skipped_count: int
    before: tuple[ReadingListMembershipRow, ...]
    after: tuple[ReadingListMembershipRow, ...]
    before_updated_at: str
    after_updated_at: str
    revision: int


_LIST_SELECT = """
    SELECT q.id, q.name, q.created_at, q.updated_at,
           (SELECT COUNT(*) FROM reading_list_items AS member
            JOIN library_items AS item ON item.id = member.item_id
            WHERE member.list_id = q.id) AS item_count
    FROM reading_lists AS q
"""

_MEMBER_SELECT = """
    SELECT m.list_id, m.item_id, m.added_at, m.sort_order,
           li.name, li.title, li.category, li.kind, li.relative_path,
           li.is_missing, li.missing_at,
           (SELECT MAX(rp.percent) FROM reading_positions AS rp
            WHERE rp.item_id = m.item_id) AS reading_percent,
           (SELECT MAX(rp.updated_at) FROM reading_positions AS rp
            WHERE rp.item_id = m.item_id) AS reading_updated_at,
           (SELECT CASE WHEN pp.duration_seconds > 0
                        THEN MIN(100.0, pp.position_seconds * 100.0 / pp.duration_seconds)
                        ELSE 0.0 END
            FROM playback_positions AS pp WHERE pp.item_id = m.item_id) AS playback_percent,
           (SELECT pp.updated_at FROM playback_positions AS pp
            WHERE pp.item_id = m.item_id) AS playback_updated_at,
           (SELECT 1 FROM playback_completion AS pc
            WHERE pc.item_id = m.item_id) AS manual_completed
    FROM reading_list_items AS m
    JOIN library_items AS li ON li.id = m.item_id
"""


class ReadingListsService:
    """Named ordered queues with sparse membership snapshots for session undo."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._revision = 0

    @property
    def revision(self) -> int:
        return self._revision

    @contextmanager
    def _transaction(self):
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
                self._revision += 1
            except ReadingListError:
                connection.rollback()
                raise
            except sqlite3.Error as exc:
                connection.rollback()
                raise ReadingListError(f"The queue operation failed: {exc}") from exc
            except Exception:
                connection.rollback()
                raise
        finally:
            connection.close()

    @staticmethod
    def _list_from_row(row: sqlite3.Row) -> ReadingListRecord:
        return ReadingListRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            item_count=int(row["item_count"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _member_from_row(row: sqlite3.Row) -> ReadingListMember:
        reading = row["reading_percent"]
        playback = row["playback_percent"]
        return ReadingListMember(
            list_id=int(row["list_id"]),
            item_id=int(row["item_id"]),
            name=str(row["name"]),
            title=str(row["title"]),
            category=str(row["category"]),
            kind=str(row["kind"]),
            relative_path=str(row["relative_path"]),
            is_missing=item_is_missing(row["is_missing"], row["missing_at"]),
            added_at=str(row["added_at"]),
            sort_order=int(row["sort_order"]),
            reading_percent=float(reading) if reading is not None else None,
            reading_updated_at=(
                str(row["reading_updated_at"]) if row["reading_updated_at"] is not None else None
            ),
            playback_percent=float(playback) if playback is not None else None,
            playback_updated_at=(
                str(row["playback_updated_at"]) if row["playback_updated_at"] is not None else None
            ),
            manual_completed=bool(row["manual_completed"]),
        )

    @staticmethod
    def _require_list(connection: sqlite3.Connection, list_id: int) -> sqlite3.Row:
        row = connection.execute(_LIST_SELECT + " WHERE q.id = ?", (list_id,)).fetchone()
        if row is None:
            raise ReadingListError(f"Queue {list_id} does not exist.")
        return row

    @staticmethod
    def _require_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
        if not item_ids:
            return
        placeholders = ", ".join("?" for _ in item_ids)
        found = {
            int(row["id"])
            for row in connection.execute(
                f"SELECT id FROM library_items WHERE id IN ({placeholders})", item_ids
            ).fetchall()
        }
        missing = [item_id for item_id in item_ids if item_id not in found]
        if missing:
            raise ReadingListError(f"Library items do not exist: {missing}")

    @staticmethod
    def _membership_rows(
        connection: sqlite3.Connection, list_id: int
    ) -> tuple[ReadingListMembershipRow, ...]:
        rows = connection.execute(
            """
            SELECT item_id, added_at, sort_order FROM reading_list_items
            WHERE list_id = ? ORDER BY sort_order, added_at, item_id
            """,
            (int(list_id),),
        ).fetchall()
        return tuple(
            ReadingListMembershipRow(
                item_id=int(row["item_id"]),
                added_at=str(row["added_at"]),
                sort_order=int(row["sort_order"]),
            )
            for row in rows
        )

    # ------------------------------------------------------------------ queues CRUD
    def list_lists(self) -> list[ReadingListRecord]:
        with self.database.connection() as connection:
            rows = connection.execute(_LIST_SELECT + " ORDER BY q.created_at, q.id").fetchall()
        return [self._list_from_row(row) for row in rows]

    def get_list(self, list_id: int) -> ReadingListRecord:
        key = _coerce_id(list_id, "Queue id")
        with self.database.connection() as connection:
            return self._list_from_row(self._require_list(connection, key))

    def create_list(self, name: str) -> ReadingListRecord:
        cleaned = _validate_name(name)
        key = _name_key(cleaned)
        now = _utc_now()
        with self._transaction() as connection:
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO reading_lists (name, name_key, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (cleaned, key, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ReadingListError("A queue with this name already exists.") from exc
            record = self._list_from_row(self._require_list(connection, int(cursor.lastrowid)))
        logger.info("Created reading queue id=%s name=%s", record.id, record.name)
        return record

    def rename_list(self, list_id: int, name: str) -> ReadingListRecord:
        key = _coerce_id(list_id, "Queue id")
        cleaned = _validate_name(name)
        name_key = _name_key(cleaned)
        with self._transaction() as connection:
            self._require_list(connection, key)
            try:
                connection.execute(
                    "UPDATE reading_lists SET name = ?, name_key = ?, updated_at = ? WHERE id = ?",
                    (cleaned, name_key, _utc_now(), key),
                )
            except sqlite3.IntegrityError as exc:
                raise ReadingListError("A queue with this name already exists.") from exc
            record = self._list_from_row(self._require_list(connection, key))
        return record

    def delete_list(self, list_id: int) -> None:
        key = _coerce_id(list_id, "Queue id")
        with self._transaction() as connection:
            self._require_list(connection, key)
            connection.execute("DELETE FROM reading_lists WHERE id = ?", (key,))
        logger.info("Deleted reading queue id=%s (library items untouched)", key)

    # ------------------------------------------------------------------ membership
    def list_members(self, list_id: int) -> list[ReadingListMember]:
        key = _coerce_id(list_id, "Queue id")
        with self.database.connection() as connection:
            self._require_list(connection, key)
            rows = connection.execute(
                _MEMBER_SELECT
                + " WHERE m.list_id = ? ORDER BY m.sort_order, m.added_at, m.item_id",
                (key,),
            ).fetchall()
        return [self._member_from_row(row) for row in rows]

    def next_member(self, list_id: int) -> ReadingListMember | None:
        """First unfinished, present member in queue order; never auto-plays anything."""
        for member in self.list_members(list_id):
            if member.progress_kind not in {"completed", "missing"}:
                return member
        return None

    def add_items_with_snapshot(
        self, list_id: int, item_ids: Iterable[int]
    ) -> ReadingListMutationResult:
        key = _coerce_id(list_id, "Queue id")
        normalized_ids = _normalize_item_ids(item_ids)
        with self._transaction() as connection:
            row = self._require_list(connection, key)
            list_name = str(row["name"])
            before_updated_at = str(row["updated_at"])
            self._require_items(connection, normalized_ids)
            before = self._membership_rows(connection, key)
            existing = {member.item_id for member in before}
            pending = [item_id for item_id in normalized_ids if item_id not in existing]
            if pending:
                next_order = max((member.sort_order for member in before), default=-1) + 1
                now = _utc_now()
                for item_id in pending:
                    connection.execute(
                        """
                        INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
                        VALUES (?, ?, ?, ?)
                        """,
                        (key, item_id, now, next_order),
                    )
                    next_order += 1
                connection.execute(
                    "UPDATE reading_lists SET updated_at = ? WHERE id = ?", (now, key)
                )
                after_updated_at = str(self._require_list(connection, key)["updated_at"])
            else:
                after_updated_at = before_updated_at
            after = self._membership_rows(connection, key)
        return ReadingListMutationResult(
            action="add",
            list_id=key,
            list_name=list_name,
            item_ids=tuple(normalized_ids),
            success_count=len(pending),
            skipped_count=max(0, len(normalized_ids) - len(pending)),
            before=before,
            after=after,
            before_updated_at=before_updated_at,
            after_updated_at=after_updated_at,
            revision=self._revision,
        )

    def add_items(self, list_id: int, item_ids: Iterable[int]) -> int:
        return self.add_items_with_snapshot(list_id, item_ids).success_count

    def remove_items_with_snapshot(
        self, list_id: int, item_ids: Iterable[int]
    ) -> ReadingListMutationResult:
        key = _coerce_id(list_id, "Queue id")
        normalized_ids = _normalize_item_ids(item_ids)
        with self._transaction() as connection:
            row = self._require_list(connection, key)
            list_name = str(row["name"])
            before_updated_at = str(row["updated_at"])
            before = self._membership_rows(connection, key)
            existing = {member.item_id for member in before}
            chosen = [item_id for item_id in normalized_ids if item_id in existing]
            if chosen:
                placeholders = ", ".join("?" for _ in chosen)
                connection.execute(
                    "DELETE FROM reading_list_items "
                    f"WHERE list_id = ? AND item_id IN ({placeholders})",
                    (key, *chosen),
                )
                now = _utc_now()
                connection.execute(
                    "UPDATE reading_lists SET updated_at = ? WHERE id = ?", (now, key)
                )
                after_updated_at = now
            else:
                after_updated_at = before_updated_at
            after = self._membership_rows(connection, key)
        return ReadingListMutationResult(
            action="remove",
            list_id=key,
            list_name=list_name,
            item_ids=tuple(normalized_ids),
            success_count=len(chosen),
            skipped_count=max(0, len(normalized_ids) - len(chosen)),
            before=before,
            after=after,
            before_updated_at=before_updated_at,
            after_updated_at=after_updated_at,
            revision=self._revision,
        )

    def remove_items(self, list_id: int, item_ids: Iterable[int]) -> int:
        return self.remove_items_with_snapshot(list_id, item_ids).success_count

    def reorder_items_with_snapshot(
        self, list_id: int, ordered_item_ids: Iterable[int]
    ) -> ReadingListMutationResult:
        key = _coerce_id(list_id, "Queue id")
        if isinstance(ordered_item_ids, (str, bytes)):
            raise ReadingListError("Item ids must be an iterable of integers.")
        raw = [_coerce_id(value, "Item id") for value in list(ordered_item_ids)]
        if len(set(raw)) != len(raw):
            raise ReadingListError("Queue order cannot contain duplicate items.")
        with self._transaction() as connection:
            row = self._require_list(connection, key)
            list_name = str(row["name"])
            before_updated_at = str(row["updated_at"])
            before = self._membership_rows(connection, key)
            if set(raw) != {member.item_id for member in before}:
                raise ReadingListError("Queue order must list every current member exactly once.")
            current_order = [member.item_id for member in before]
            changed = raw != current_order
            if changed:
                now = _utc_now()
                for index, item_id in enumerate(raw):
                    connection.execute(
                        "UPDATE reading_list_items SET sort_order = ? "
                        "WHERE list_id = ? AND item_id = ?",
                        (index, key, item_id),
                    )
                connection.execute(
                    "UPDATE reading_lists SET updated_at = ? WHERE id = ?", (now, key)
                )
                after_updated_at = now
            else:
                after_updated_at = before_updated_at
            after = self._membership_rows(connection, key)
        return ReadingListMutationResult(
            action="reorder",
            list_id=key,
            list_name=list_name,
            item_ids=tuple(raw),
            success_count=len(raw) if changed else 0,
            skipped_count=0 if changed else len(raw),
            before=before,
            after=after,
            before_updated_at=before_updated_at,
            after_updated_at=after_updated_at,
            revision=self._revision,
        )

    # ------------------------------------------------------------------ undo support
    def list_mutation_conflict(self, result: ReadingListMutationResult) -> str:
        """Return an undo conflict key, or '' when the captured after-state still holds."""
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT id, updated_at FROM reading_lists WHERE id = ?", (int(result.list_id),)
            ).fetchone()
            if row is None:
                return "undo.error.list_missing"
            items = list(result.item_ids)
            if items:
                placeholders = ", ".join("?" for _ in items)
                found = {
                    int(found_row["id"])
                    for found_row in connection.execute(
                        f"SELECT id FROM library_items WHERE id IN ({placeholders})", items
                    ).fetchall()
                }
                if any(item_id not in found for item_id in items):
                    return "undo.error.item_missing"
            current = self._membership_rows(connection, result.list_id)
            current_updated = str(row["updated_at"])
        if (
            current != result.after
            or current_updated != result.after_updated_at
            or self._revision != result.revision
        ):
            return "undo.error.changed"
        return ""

    def restore_list_membership(self, result: ReadingListMutationResult) -> bool:
        """Restore membership rows/order and queue updated_at; never touches progress."""
        if self.list_mutation_conflict(result):
            return False
        try:
            with self._transaction() as connection:
                row = connection.execute(
                    "SELECT updated_at FROM reading_lists WHERE id = ?", (int(result.list_id),)
                ).fetchone()
                if row is None:
                    raise ReadingListError("queue removed")
                current = self._membership_rows(connection, result.list_id)
                if (
                    current != result.after
                    or str(row["updated_at"]) != result.after_updated_at
                    or self._revision != result.revision
                ):
                    raise ReadingListError("queue changed")
                items = list(result.item_ids)
                if items:
                    placeholders = ", ".join("?" for _ in items)
                    count_row = connection.execute(
                        f"SELECT COUNT(*) AS count FROM library_items WHERE id IN ({placeholders})",
                        items,
                    ).fetchone()
                    if int(count_row["count"]) != len(set(items)):
                        raise ReadingListError("item removed")
                connection.execute(
                    "DELETE FROM reading_list_items WHERE list_id = ?", (int(result.list_id),)
                )
                for member in result.before:
                    connection.execute(
                        """
                        INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
                        VALUES (?, ?, ?, ?)
                        """,
                        (int(result.list_id), member.item_id, member.added_at, member.sort_order),
                    )
                connection.execute(
                    "UPDATE reading_lists SET updated_at = ? WHERE id = ?",
                    (result.before_updated_at, int(result.list_id)),
                )
        except ReadingListError:
            return False
        return True
