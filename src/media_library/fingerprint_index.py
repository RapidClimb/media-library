"""Persistent per-item fingerprints for the maintenance and relocation services.

``library_item_fingerprints`` stores the latest result of
:func:`media_library.identity.fingerprint_path` for one catalog item. This
module owns reading, upserting, clearing, and computing those rows, plus the
batch refresh used to build missing fingerprints. Media files are only ever
opened read-only by the fingerprint algorithm.

Paths are resolved from the catalog with one database lookup per item (and one
volume lookup per root), never by listing every catalog item. An item whose
row is marked missing, or whose root is offline / cannot be resolved, has no
current path: it is refused instead of falling back to ``last_known_path``,
which could point at an unrelated location on a reconnected or renamed drive.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .database import Database
from .identity import FILE_ALGO, TREE_ALGO, Fingerprint, FingerprintError, fingerprint_path
from .library.models import item_is_missing
from .library.volumes import VolumeResolver, WindowsVolumeResolver, resolve_root_folder

if TYPE_CHECKING:
    from .library.service import LibraryService

logger = logging.getLogger(__name__)

__all__ = [
    "FingerprintIndex",
    "FingerprintIndexError",
    "FingerprintRefreshFailure",
    "FingerprintRefreshReport",
    "FingerprintStatus",
    "StoredFingerprint",
]


class FingerprintIndexError(RuntimeError):
    """A persisted fingerprint could not be read, written, or resolved."""


@dataclass(frozen=True, slots=True)
class StoredFingerprint:
    """One row of ``library_item_fingerprints`` joined with its item id.

    ``source_size_bytes`` and ``source_modified_ns`` are the catalog
    ``size_bytes`` / ``modified_ns`` values captured when the fingerprint was
    stored. They are used to decide whether the fingerprint is still current;
    rows written before schema v18 have ``None`` and count as stale. They are
    excluded from equality so callers comparing the fingerprint identity do
    not have to repeat the freshness snapshot.
    """

    item_id: int
    algo: str
    value: str
    file_count: int | None
    total_bytes: int | None
    computed_at: str
    source_size_bytes: int | None = field(default=None, compare=False)
    source_modified_ns: int | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class FingerprintRefreshFailure:
    """One item whose fingerprint could not be computed during a batch refresh."""

    item_id: int
    error: str


@dataclass(frozen=True, slots=True)
class FingerprintRefreshReport:
    """Outcome of :meth:`FingerprintIndex.refresh_missing_fingerprints`.

    ``total`` is the number of catalog items examined. ``candidates`` is how
    many of them needed a new fingerprint: non-missing items on an available
    root with either no stored row, a row whose algorithm is not the item's
    current v1 algorithm (``tree-v1`` for folders, ``file-v1`` otherwise), or
    a row whose freshness snapshot no longer matches the item's catalog
    ``size_bytes`` and ``modified_ns``. The snapshot is captured by
    :meth:`FingerprintIndex.store_fingerprint` from the item row at the time
    the fingerprint is stored, so a regular scan that changes an item's size
    or modification time makes its previous fingerprint a candidate again.
    ``succeeded`` and ``failed`` count attempted candidates. ``skipped`` is
    everything else: items that were already current, items on a missing or
    offline root, and candidates that were not attempted because ``cancel``
    stopped the loop. It always holds that
    ``succeeded + failed + skipped == total``.
    """

    total: int
    candidates: int
    succeeded: int
    failed: int
    skipped: int
    cancelled: bool = False
    failures: tuple[FingerprintRefreshFailure, ...] = ()


@dataclass(frozen=True, slots=True)
class FingerprintStatus:
    """How many catalog items have stored or current fingerprints.

    ``stored`` counts items with a fingerprint row. ``pending`` is exactly the
    number of candidates :meth:`FingerprintIndex.refresh_missing_fingerprints`
    would attempt right now: non-missing items on a resolvable root whose
    fingerprint is absent, uses a different algorithm, or has a stale
    freshness snapshot.
    """

    stored: int
    total: int
    pending: int


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_STATUS_ROWS_SQL = """
    SELECT li.id AS item_id,
           li.root_id AS root_id,
           li.relative_path AS item_relative_path,
           li.kind AS item_kind,
           li.is_missing AS item_is_missing,
           li.missing_at AS item_missing_at,
           lr.volume_serial AS root_volume_serial,
           lr.relative_path AS root_relative_path,
           lr.last_known_path AS root_last_known_path,
           f.item_id AS fingerprint_item_id,
           f.algo AS fingerprint_algo,
           f.source_size_bytes AS fp_source_size_bytes,
           f.source_modified_ns AS fp_source_modified_ns,
           li.size_bytes AS item_size_bytes,
           li.modified_ns AS item_modified_ns
    FROM library_items AS li
    JOIN library_roots AS lr
        ON lr.id = li.root_id AND lr.removed_at IS NULL AND li.is_ignored = 0
    LEFT JOIN library_item_fingerprints AS f ON f.item_id = li.id
"""


def _row_to_stored(row: sqlite3.Row) -> StoredFingerprint:
    return StoredFingerprint(
        item_id=int(row["item_id"]),
        algo=str(row["algo"]),
        value=str(row["value"]),
        file_count=int(row["file_count"]) if row["file_count"] is not None else None,
        total_bytes=int(row["total_bytes"]) if row["total_bytes"] is not None else None,
        computed_at=str(row["computed_at"]),
        source_size_bytes=(
            int(row["source_size_bytes"]) if row["source_size_bytes"] is not None else None
        ),
        source_modified_ns=(
            int(row["source_modified_ns"]) if row["source_modified_ns"] is not None else None
        ),
    )


class FingerprintIndex:
    """Read/write access to the persisted fingerprint of each library item."""

    def __init__(
        self,
        database: Database,
        library: LibraryService | None = None,
        resolver: VolumeResolver | None = None,
    ) -> None:
        self.database = database
        self._library = library
        self._resolver = resolver

    @staticmethod
    def _coerce_item_id(item_id: Any) -> int:
        if isinstance(item_id, bool):
            raise FingerprintIndexError("The library item does not exist.")
        try:
            return int(item_id)
        except (TypeError, ValueError) as exc:
            raise FingerprintIndexError("The library item does not exist.") from exc

    def _resolver_for_paths(self) -> VolumeResolver:
        """Return the injected resolver, the library's resolver, or the Windows one."""
        if self._resolver is None:
            library_resolver = getattr(self._library, "resolver", None)
            self._resolver = (
                library_resolver if library_resolver is not None else WindowsVolumeResolver()
            )
        return self._resolver

    @staticmethod
    def _root_base_path(
        resolver: VolumeResolver,
        *,
        serial: str,
        relative_path: str,
        last_known_path: str,
    ) -> Path | None:
        """Return the shared root-folder resolution for ``FingerprintIndex``.

        A root with a stored serial is only usable when that serial is mounted
        and its registered relative folder exists; roots without a serial use
        the legacy last-known-path rule. ``None`` means unavailable.
        """
        return resolve_root_folder(
            resolver,
            volume_serial=serial,
            relative_path=relative_path,
            last_known_path=last_known_path,
        ).path

    @staticmethod
    def _load_item_location(connection: sqlite3.Connection, item_id: int) -> sqlite3.Row:
        row = connection.execute(
            """
            SELECT li.id AS item_id,
                   li.root_id AS root_id,
                   li.relative_path AS item_relative_path,
                   li.kind AS item_kind,
                   li.is_missing AS item_is_missing,
                   li.missing_at AS item_missing_at,
                   lr.volume_serial AS root_volume_serial,
                   lr.relative_path AS root_relative_path,
                   lr.last_known_path AS root_last_known_path
            FROM library_items AS li
            JOIN library_roots AS lr ON lr.id = li.root_id
            WHERE li.id = ? AND li.is_ignored = 0
            """,
            (item_id,),
        ).fetchone()
        if row is None:
            raise FingerprintIndexError("The library item does not exist.")
        return row

    # ------------------------------------------------------------------ storage
    def get_fingerprint(self, item_id: int) -> StoredFingerprint | None:
        """Return the stored fingerprint for one item, or ``None`` when it has none."""
        normalized = self._coerce_item_id(item_id)
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM library_item_fingerprints WHERE item_id = ?", (normalized,)
            ).fetchone()
        return _row_to_stored(row) if row is not None else None

    def store_fingerprint(
        self,
        item_id: int,
        fingerprint: Fingerprint,
        *,
        computed_at: str | None = None,
    ) -> StoredFingerprint:
        """Insert or replace the fingerprint row of ``item_id`` and return it.

        The item's current catalog ``size_bytes`` and ``modified_ns`` are
        stored alongside the fingerprint as its freshness snapshot, meaning
        "this fingerprint corresponds to the item's catalog state now".
        """
        normalized = self._coerce_item_id(item_id)
        if not isinstance(fingerprint, Fingerprint):
            raise FingerprintIndexError("A media_library.identity.Fingerprint is required.")
        algo = str(fingerprint.algo or "").strip()
        value = str(fingerprint.value or "").strip()
        if not algo or not value:
            raise FingerprintIndexError("The fingerprint needs both an algorithm and a value.")
        file_count = None if fingerprint.file_count is None else int(fingerprint.file_count)
        total_bytes = None if fingerprint.total_bytes is None else int(fingerprint.total_bytes)
        timestamp = computed_at or _utc_now()
        with self.database.connection() as connection:
            item_row = connection.execute(
                "SELECT size_bytes, modified_ns FROM library_items WHERE id = ?",
                (normalized,),
            ).fetchone()
            if item_row is None:
                raise FingerprintIndexError("The library item does not exist.")
            source_size = (
                int(item_row["size_bytes"]) if item_row["size_bytes"] is not None else None
            )
            source_modified = (
                int(item_row["modified_ns"]) if item_row["modified_ns"] is not None else None
            )
            try:
                connection.execute(
                    """
                    INSERT INTO library_item_fingerprints (
                        item_id, algo, value, file_count, total_bytes, computed_at,
                        source_size_bytes, source_modified_ns
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(item_id) DO UPDATE SET
                        algo = excluded.algo,
                        value = excluded.value,
                        file_count = excluded.file_count,
                        total_bytes = excluded.total_bytes,
                        computed_at = excluded.computed_at,
                        source_size_bytes = excluded.source_size_bytes,
                        source_modified_ns = excluded.source_modified_ns
                    """,
                    (
                        normalized,
                        algo,
                        value,
                        file_count,
                        total_bytes,
                        timestamp,
                        source_size,
                        source_modified,
                    ),
                )
                connection.commit()
            except sqlite3.Error as exc:
                connection.rollback()
                raise FingerprintIndexError(f"Could not store the fingerprint: {exc}") from exc
            row = connection.execute(
                "SELECT * FROM library_item_fingerprints WHERE item_id = ?", (normalized,)
            ).fetchone()
        if row is None:  # pragma: no cover - defensive
            raise FingerprintIndexError("The fingerprint could not be stored.")
        return _row_to_stored(row)

    def clear_fingerprint(self, item_id: int) -> bool:
        """Delete the stored fingerprint of one item; return whether a row existed."""
        normalized = self._coerce_item_id(item_id)
        with self.database.connection() as connection:
            try:
                cursor = connection.execute(
                    "DELETE FROM library_item_fingerprints WHERE item_id = ?", (normalized,)
                )
                connection.commit()
            except sqlite3.Error as exc:
                connection.rollback()
                raise FingerprintIndexError(f"Could not clear the fingerprint: {exc}") from exc
        return cursor.rowcount > 0

    # ------------------------------------------------------------------ computing
    def compute_fingerprint(self, item_id: int) -> StoredFingerprint:
        """Fingerprint the item's current path with ``identity.fingerprint_path`` and save it.

        :class:`FingerprintIndexError` is raised when the item does not exist,
        is marked missing, or belongs to an offline / unresolvable root; no
        row is written then. ``identity.FingerprintError`` propagates when the
        resolved current path cannot be read; no row is written in that case
        either.
        """
        normalized = self._coerce_item_id(item_id)
        fingerprint = fingerprint_path(self.item_full_path(normalized))
        return self.store_fingerprint(normalized, fingerprint)

    def item_full_path(self, item_id: int) -> Path:
        """Return the current full path of one item using a single catalog lookup.

        The path is derived from the item's root row and the injected volume
        ``resolver``; the catalog is never listed item by item. Raises
        :class:`FingerprintIndexError` when the item does not exist, is marked
        missing, or its root is offline / cannot be resolved. An unavailable
        root never falls back to ``last_known_path``, because hashing that
        path could fingerprint an unrelated location.
        """
        normalized = self._coerce_item_id(item_id)
        with self.database.connection() as connection:
            try:
                row = self._load_item_location(connection, normalized)
            except sqlite3.Error as exc:
                raise FingerprintIndexError(f"Could not read the library item: {exc}") from exc
        if item_is_missing(row["item_is_missing"], row["item_missing_at"]):
            raise FingerprintIndexError(
                "The library item is marked as missing and has no current path."
            )
        base = self._root_base_path(
            self._resolver_for_paths(),
            serial=str(row["root_volume_serial"] or ""),
            relative_path=str(row["root_relative_path"] or ""),
            last_known_path=str(row["root_last_known_path"]),
        )
        if base is None:
            raise FingerprintIndexError(
                "The library root is offline or its folder cannot be found; "
                "the item has no current path."
            )
        return base / str(row["item_relative_path"])

    # ------------------------------------------------------------------ status / batch refresh
    def _load_status_rows(self, *, item_ids: Sequence[int] | None = None) -> list[sqlite3.Row]:
        """Read the catalog rows used to classify fingerprints, ordered by item id."""
        rows: list[sqlite3.Row] = []
        with self.database.connection() as connection:
            try:
                if item_ids is None:
                    return list(connection.execute(_STATUS_ROWS_SQL + " ORDER BY li.id").fetchall())
                for offset in range(0, len(item_ids), 500):
                    chunk = item_ids[offset : offset + 500]
                    placeholders = ", ".join("?" for _ in chunk)
                    rows.extend(
                        connection.execute(
                            _STATUS_ROWS_SQL + f" WHERE li.id IN ({placeholders}) ORDER BY li.id",
                            chunk,
                        ).fetchall()
                    )
            except sqlite3.Error as exc:
                raise FingerprintIndexError(f"Could not read the library items: {exc}") from exc
        rows.sort(key=lambda row: int(row["item_id"]))
        return rows

    def _plan_candidates(self, rows: Sequence[sqlite3.Row]) -> list[tuple[int, Path]]:
        """Return ``(item_id, path)`` for every row a refresh would attempt."""
        candidates: list[tuple[int, Path]] = []
        root_bases: dict[int, Path | None] = {}
        resolver: VolumeResolver | None = None
        for row in rows:
            if item_is_missing(row["item_is_missing"], row["item_missing_at"]):
                continue
            expected_algo = TREE_ALGO if str(row["item_kind"]) == "folder" else FILE_ALGO
            algo_current = str(row["fingerprint_algo"] or "") == expected_algo
            snapshot_current = (
                row["fp_source_size_bytes"] == row["item_size_bytes"]
                and row["fp_source_modified_ns"] == row["item_modified_ns"]
            )
            if algo_current and snapshot_current:
                continue
            root_id = int(row["root_id"])
            if root_id not in root_bases:
                if resolver is None:
                    resolver = self._resolver_for_paths()
                root_bases[root_id] = self._root_base_path(
                    resolver,
                    serial=str(row["root_volume_serial"] or ""),
                    relative_path=str(row["root_relative_path"] or ""),
                    last_known_path=str(row["root_last_known_path"]),
                )
            base = root_bases[root_id]
            if base is None:
                continue
            candidates.append((int(row["item_id"]), base / str(row["item_relative_path"])))
        return candidates

    def count_status(self) -> FingerprintStatus:
        """Return stored / total / pending fingerprint counts for the whole catalog.

        Uses the same catalog rows and candidate rule as
        :meth:`refresh_missing_fingerprints`, so ``pending`` is the exact number
        of items a refresh would attempt now (including the offline-root and
        missing-item exclusions).
        """
        rows = self._load_status_rows()
        stored = sum(1 for row in rows if row["fingerprint_item_id"] is not None)
        pending = len(self._plan_candidates(rows))
        return FingerprintStatus(stored=stored, total=len(rows), pending=pending)

    def refresh_missing_fingerprints(
        self,
        *,
        item_ids: Sequence[int] | None = None,
        progress: Callable[[int, int], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> FingerprintRefreshReport:
        """Compute and store fingerprints for items without a current v1 fingerprint.

        Only non-missing items on an available root are hashed, and only when
        they have no stored row, their stored ``algo`` differs from the v1
        algorithm for their kind (``tree-v1`` for ``kind == "folder"``, else
        ``file-v1``), or their stored freshness snapshot
        (``source_size_bytes`` / ``source_modified_ns``) does not equal the
        item's current catalog ``size_bytes`` / ``modified_ns``. Rows written
        before schema v18 have no snapshot and are therefore refreshed once.
        Items on an offline / unresolvable root and items marked missing are
        skipped without touching the filesystem. ``item_ids`` optionally
        narrows the scope to those catalog ids.

        ``progress``, when given, is called as ``progress(done, total)``:
        first with ``(0, candidates)`` and then once per attempted candidate,
        including failed ones. ``cancel`` is polled before each candidate; a
        truthy result stops the loop and sets ``cancelled`` in the report.
        A per-item failure (unreadable path, fingerprint or storage error) is
        recorded in ``failures`` and the loop continues with the next item.
        """
        selected_ids: list[int] | None = None
        if item_ids is not None:
            selected_ids = list(dict.fromkeys(self._coerce_item_id(value) for value in item_ids))
        rows: list[sqlite3.Row] = []
        if selected_ids is None or selected_ids:
            rows = self._load_status_rows(item_ids=selected_ids)

        total = len(rows)
        candidates = self._plan_candidates(rows)

        if progress is not None:
            progress(0, len(candidates))
        succeeded = 0
        failed = 0
        attempted = 0
        cancelled = False
        failures: list[FingerprintRefreshFailure] = []
        for item_id, path in candidates:
            if cancel is not None and cancel():
                cancelled = True
                break
            try:
                fingerprint = fingerprint_path(path)
                self.store_fingerprint(item_id, fingerprint)
            except (FingerprintError, FingerprintIndexError, OSError) as exc:
                failed += 1
                failures.append(
                    FingerprintRefreshFailure(
                        item_id=item_id,
                        error=str(exc) or type(exc).__name__,
                    )
                )
            else:
                succeeded += 1
            attempted += 1
            if progress is not None:
                progress(attempted, len(candidates))
        report = FingerprintRefreshReport(
            total=total,
            candidates=len(candidates),
            succeeded=succeeded,
            failed=failed,
            skipped=total - succeeded - failed,
            cancelled=cancelled,
            failures=tuple(failures),
        )
        logger.info(
            "Fingerprint refresh finished: %s considered, %s succeeded, %s failed, %s skipped%s",
            report.total,
            report.succeeded,
            report.failed,
            report.skipped,
            " (cancelled)" if report.cancelled else "",
        )
        return report
