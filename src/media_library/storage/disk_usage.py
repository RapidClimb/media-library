"""Read-only disk usage overview and lightweight offline snapshots.

``DiskUsageService.scan`` walks the shared :class:`StorageInventory`, attributes
the managed bytes of each effective root to the volume that contains it, and
only after the whole scan has completed without cancellation or read errors
writes the per-volume rows to ``disk_usage_snapshots`` in one transaction.
Cancelled or failed scans never overwrite the previous snapshot; volumes that
are currently offline are reported with their last stored data flagged as
``from_previous_snapshot`` (``is_cached``).

``managed_bytes`` is the sum of all regular file bytes below the effective
(deduplicated, non-covered) managed roots on that volume, not only media
files.  ``media_percent`` is ``managed_bytes / total_bytes * 100`` when the
volume capacity is positive, otherwise ``0.0``.  Nothing is cleaned up.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from ..database import Database
from ..library import LibraryService
from ..path_identity import natural_key
from ..paths import AppPaths
from .inventory import (
    CancelCheck,
    InventoryReport,
    ProgressCallback,
    StorageError,
    StorageInventory,
    VolumeProvider,
    WindowsVolumeProvider,
)

logger = logging.getLogger(__name__)

__all__ = ["DiskUsageRecord", "DiskUsageReport", "DiskUsageService"]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class DiskUsageRecord:
    """Everything the disk overview shows for one volume.

    ``online`` tells whether the volume is currently mounted; data read from
    the database instead of a live scan is flagged ``from_previous_snapshot``
    (alias property :attr:`is_cached`) and is never presented as current.
    ``media_percent`` is ``managed_bytes / total_bytes * 100`` (0 when total is
    0), i.e. the share of the volume occupied by Media Library managed roots,
    not the ordinary used-space percentage (see :attr:`used_percent`).
    """

    volume_key: str
    label: str
    mount_path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    managed_bytes: int
    managed_root_count: int
    media_percent: float
    online: bool
    captured_at: str
    from_previous_snapshot: bool = False

    @property
    def is_cached(self) -> bool:
        """Alias for ``from_previous_snapshot``: data came from the saved snapshot."""
        return self.from_previous_snapshot

    @property
    def used_percent(self) -> float:
        """Ordinary used-space share of the whole volume (not the media share)."""
        if self.total_bytes <= 0:
            return 0.0
        return self.used_bytes / self.total_bytes * 100.0


@dataclass(frozen=True, slots=True)
class DiskUsageReport:
    """Result of a disk usage scan or a cached-snapshot read.

    ``records`` holds currently online volumes first, followed by offline
    volumes restored from the previous snapshot.  ``committed`` says whether
    this scan replaced the stored snapshot; it is ``False`` for cached reads,
    cancelled scans, and scans with read errors (whose previous snapshot is
    kept untouched).  ``errors`` comes from the inventory walk.
    """

    records: tuple[DiskUsageRecord, ...]
    captured_at: str
    cancelled: bool = False
    committed: bool = False
    errors: tuple[StorageError, ...] = ()
    unassigned_managed_bytes: int = 0
    unassigned_managed_root_count: int = 0

    @property
    def online_records(self) -> tuple[DiskUsageRecord, ...]:
        return tuple(
            record for record in self.records if record.online and not record.from_previous_snapshot
        )

    @property
    def previous_records(self) -> tuple[DiskUsageRecord, ...]:
        return tuple(record for record in self.records if record.from_previous_snapshot)

    @property
    def has_previous_data(self) -> bool:
        return any(record.from_previous_snapshot for record in self.records)


_SELECT_SNAPSHOTS = """
    SELECT volume_key, label, mount_path, total_bytes, used_bytes, free_bytes,
           managed_bytes, managed_root_count, media_percent, online, captured_at
    FROM disk_usage_snapshots
    ORDER BY mount_path COLLATE NOCASE, volume_key
"""

_UPSERT_SNAPSHOT = """
    INSERT INTO disk_usage_snapshots (
        volume_key, label, mount_path, total_bytes, used_bytes, free_bytes,
        managed_bytes, managed_root_count, media_percent, online, captured_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(volume_key) DO UPDATE SET
        label = excluded.label,
        mount_path = excluded.mount_path,
        total_bytes = excluded.total_bytes,
        used_bytes = excluded.used_bytes,
        free_bytes = excluded.free_bytes,
        managed_bytes = excluded.managed_bytes,
        managed_root_count = excluded.managed_root_count,
        media_percent = excluded.media_percent,
        online = excluded.online,
        captured_at = excluded.captured_at
"""


class DiskUsageService:
    """Read-only per-volume capacity and managed-media usage statistics."""

    def __init__(
        self,
        database: Database,
        paths: AppPaths,
        library: LibraryService,
        provider: VolumeProvider | None = None,
        *,
        inventory: StorageInventory | None = None,
    ) -> None:
        self.database = database
        self.paths = paths
        self.library = library
        self.provider: VolumeProvider = (
            provider if provider is not None else WindowsVolumeProvider()
        )
        self.inventory = (
            inventory if inventory is not None else StorageInventory(library, paths, self.provider)
        )

    # ------------------------------------------------------------------ snapshots
    def _read_snapshots(self) -> tuple[DiskUsageRecord, ...]:
        connection = self.database.connect()
        try:
            rows = connection.execute(_SELECT_SNAPSHOTS).fetchall()
        finally:
            connection.close()
        return tuple(
            DiskUsageRecord(
                volume_key=str(row["volume_key"]),
                label=str(row["label"]),
                mount_path=str(row["mount_path"]),
                total_bytes=int(row["total_bytes"]),
                used_bytes=int(row["used_bytes"]),
                free_bytes=int(row["free_bytes"]),
                managed_bytes=int(row["managed_bytes"]),
                managed_root_count=int(row["managed_root_count"]),
                media_percent=float(row["media_percent"]),
                online=False,
                captured_at=str(row["captured_at"]),
                from_previous_snapshot=True,
            )
            for row in rows
        )

    def load_cached_report(self) -> DiskUsageReport:
        """Return the stored snapshot only, with every record flagged as cached.

        Nothing is scanned and nothing is written.  This is what an offline
        volume's "last known data" comes from.
        """
        return DiskUsageReport(records=self._read_snapshots(), captured_at=_utc_now())

    def _write_snapshots(self, records: tuple[DiskUsageRecord, ...]) -> None:
        """Upsert all current online records in one short transaction."""
        if not records:
            return
        rows = [
            (
                record.volume_key,
                record.label,
                record.mount_path,
                int(record.total_bytes),
                int(record.used_bytes),
                int(record.free_bytes),
                int(record.managed_bytes),
                int(record.managed_root_count),
                float(record.media_percent),
                1 if record.online else 0,
                record.captured_at,
            )
            for record in records
        ]
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany(_UPSERT_SNAPSHOT, rows)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    # ------------------------------------------------------------------ scan
    @staticmethod
    def _online_records(
        inventory_report: InventoryReport, captured_at: str
    ) -> tuple[tuple[DiskUsageRecord, ...], int, int]:
        by_volume: dict[str, list[int]] = {}
        unassigned_bytes = 0
        unassigned_roots = 0
        for root in inventory_report.roots:
            if root.covered_by is not None:
                continue
            if not root.volume_key:
                unassigned_bytes += root.size_bytes
                unassigned_roots += 1
                continue
            accumulator = by_volume.setdefault(root.volume_key, [0, 0])
            accumulator[0] += root.size_bytes
            accumulator[1] += 1

        known_keys = {volume.volume_key for volume in inventory_report.volumes}
        for key in [key for key in by_volume if key not in known_keys]:
            unassigned_bytes += by_volume[key][0]
            unassigned_roots += by_volume[key][1]
            del by_volume[key]

        records: list[DiskUsageRecord] = []
        for volume in inventory_report.volumes:
            managed_bytes, managed_root_count = by_volume.get(volume.volume_key, [0, 0])
            total_bytes = max(0, int(volume.total_bytes))
            percent = managed_bytes / total_bytes * 100.0 if total_bytes > 0 else 0.0
            records.append(
                DiskUsageRecord(
                    volume_key=volume.volume_key,
                    label=volume.label,
                    mount_path=volume.mount_path,
                    total_bytes=total_bytes,
                    used_bytes=max(0, int(volume.used_bytes)),
                    free_bytes=max(0, int(volume.free_bytes)),
                    managed_bytes=managed_bytes,
                    managed_root_count=managed_root_count,
                    media_percent=percent,
                    online=bool(volume.online),
                    captured_at=captured_at,
                    from_previous_snapshot=False,
                )
            )
        return tuple(records), unassigned_bytes, unassigned_roots

    def scan(
        self,
        *,
        is_cancelled: CancelCheck | None = None,
        progress: ProgressCallback | None = None,
    ) -> DiskUsageReport:
        """Scan online volumes and roots, then transactionally store the snapshot.

        - Cancelled: no database write; stored snapshot stays untouched and is
          returned as cached/offline records with ``cancelled=True``.
        - Read errors during the inventory walk: no database write; the previous
          snapshot is kept and ``committed=False`` with ``errors`` populated.
        - Otherwise: every currently online volume row is upserted in one
          transaction; offline volumes keep their previous rows and are merged
          into ``records`` as ``from_previous_snapshot`` entries.
        """
        inventory_report = self.inventory.scan(is_cancelled=is_cancelled, progress=progress)
        captured_at = _utc_now()
        if inventory_report.cancelled:
            return DiskUsageReport(
                records=self._read_snapshots(),
                captured_at=captured_at,
                cancelled=True,
                committed=False,
                errors=inventory_report.errors,
            )

        online_records, unassigned_bytes, unassigned_roots = self._online_records(
            inventory_report, captured_at
        )
        previous = self._read_snapshots()
        online_keys = {record.volume_key for record in online_records}
        offline_records = tuple(
            record for record in previous if record.volume_key not in online_keys
        )
        offline_records = tuple(
            sorted(
                offline_records,
                key=lambda record: (natural_key(record.mount_path), record.volume_key),
            )
        )
        committed = False
        if not inventory_report.errors:
            self._write_snapshots(online_records)
            committed = True
            logger.info(
                "Disk usage snapshot stored: %s online volumes, %s managed roots",
                len(online_records),
                sum(record.managed_root_count for record in online_records),
            )
        else:
            logger.warning(
                "Disk usage scan had %s read errors; previous snapshot kept untouched",
                len(inventory_report.errors),
            )
        return DiskUsageReport(
            records=online_records + offline_records,
            captured_at=captured_at,
            cancelled=False,
            committed=committed,
            errors=inventory_report.errors,
            unassigned_managed_bytes=unassigned_bytes,
            unassigned_managed_root_count=unassigned_roots,
        )
