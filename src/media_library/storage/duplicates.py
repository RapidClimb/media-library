"""Read-only duplicate media discovery inside the managed storage roots.

The finder never scans the whole system: it consumes the shared
:class:`~media_library.storage.inventory.StorageInventory` (online library
roots plus the mixed-collections folder, deduplicated) and escalates evidence
in three stages:

1. **size** - files with a unique byte size cannot be duplicates;
2. **quick hash** - ``SHA-256(head bytes + tail bytes + size)`` for the
   same-size candidates only, using a fixed-size head/tail budget;
3. **full SHA-256** - streamed in chunks for files whose quick hash still
   collides.

Only groups confirmed by the full digest become :class:`DuplicateGroup`
entries.  Zero-byte files are not candidates (they are still counted in
``scanned_files``).  Files that cannot be read, or that change while being
hashed, are recorded in ``errors`` and excluded from every group; they are
never reported as duplicates.  Nothing is deleted, moved, or written.  A
cancelled scan returns no groups.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from ..path_identity import natural_key
from .inventory import (
    CancelCheck,
    InventorySource,
    MediaFileRecord,
    ProgressCallback,
    StorageError,
)

logger = logging.getLogger(__name__)

DEFAULT_QUICK_BYTES = 64 * 1024
DEFAULT_CHUNK_BYTES = 1024 * 1024

EVIDENCE_SIZE = "size"
EVIDENCE_QUICK_HASH = "quick_hash"
EVIDENCE_FULL_SHA256 = "full_sha256"
EVIDENCE_LEVELS = (EVIDENCE_SIZE, EVIDENCE_QUICK_HASH, EVIDENCE_FULL_SHA256)

STAGE_QUICK_HASH = "quick_hash"
STAGE_FULL_HASH = "full_hash"

__all__ = [
    "DEFAULT_CHUNK_BYTES",
    "DEFAULT_QUICK_BYTES",
    "EVIDENCE_FULL_SHA256",
    "EVIDENCE_LEVELS",
    "EVIDENCE_QUICK_HASH",
    "EVIDENCE_SIZE",
    "STAGE_FULL_HASH",
    "STAGE_QUICK_HASH",
    "DuplicateFinder",
    "DuplicateGroup",
    "DuplicateReport",
]


class _ScanCancelled(Exception):
    """Internal signal used to unwind a streaming hash after cancellation."""


class _FileChangedError(OSError):
    """The file's size or modification time changed while it was hashed."""


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    """Files proven identical by ``digest`` (full SHA-256 of the content).

    ``evidence`` is :data:`EVIDENCE_FULL_SHA256` for every returned group: a
    matching size and quick hash alone are never enough.  ``quick_digest`` is
    the shared stage-two digest, kept for transparency about the evidence.
    ``files`` are sorted naturally by relative path.
    """

    size_bytes: int
    digest: str
    evidence: str
    files: tuple[MediaFileRecord, ...]
    quick_digest: str = ""

    @property
    def count(self) -> int:
        return len(self.files)


@dataclass(frozen=True, slots=True)
class DuplicateReport:
    """Result of one duplicate scan.

    ``scanned_files`` is the number of media file records produced by the
    inventory (including zero-byte files); ``candidate_groups`` is the number
    of byte-size groups holding at least two files before content hashing.
    ``groups`` only contains fully confirmed duplicates.  ``quick_hashed_files``
    and ``full_hashed_files`` expose how much work each evidence stage did.
    A cancelled scan has ``cancelled=True`` and no groups/candidate groups.
    """

    scanned_files: int
    candidate_groups: int
    groups: tuple[DuplicateGroup, ...]
    errors: tuple[StorageError, ...]
    cancelled: bool
    quick_hashed_files: int = 0
    full_hashed_files: int = 0

    @property
    def duplicate_file_count(self) -> int:
        return sum(len(group.files) for group in self.groups)

    @property
    def duplicate_bytes(self) -> int:
        """Total bytes held by files in confirmed groups."""
        return sum(group.size_bytes * len(group.files) for group in self.groups)


def _open_binary(path: Path) -> BinaryIO:
    """Open one media file read-only (tests replace this to simulate failures)."""
    return open(path, "rb")


def _stat_signature(handle: BinaryIO) -> tuple[int, int]:
    info = os.fstat(handle.fileno())
    return int(info.st_size), int(info.st_mtime_ns)


def _changed(expected_size: int, actual_size: int) -> _FileChangedError:
    return _FileChangedError(
        f"file size changed from {expected_size} to {actual_size} bytes during scan"
    )


def _quick_digest(path: Path, expected_size: int, quick_bytes: int) -> str:
    """Hash the first and last ``quick_bytes`` plus the expected byte size."""
    head_size = min(quick_bytes, expected_size)
    hasher = hashlib.sha256()
    with _open_binary(path) as handle:
        before = _stat_signature(handle)
        if before[0] != expected_size:
            raise _changed(expected_size, before[0])
        head = handle.read(head_size)
        if len(head) != head_size:
            raise _FileChangedError("file became shorter while its head was read")
        hasher.update(head)
        hasher.update(b"\x00")
        if expected_size > quick_bytes:
            handle.seek(expected_size - quick_bytes)
            tail = handle.read(quick_bytes)
            if len(tail) != quick_bytes:
                raise _FileChangedError("file became shorter while its tail was read")
            hasher.update(tail)
        hasher.update(expected_size.to_bytes(8, "big"))
        after = _stat_signature(handle)
    if after != before:
        raise _FileChangedError("file changed while its quick hash was computed")
    return hasher.hexdigest()


def _full_digest(
    path: Path,
    expected_size: int,
    chunk_bytes: int,
    *,
    is_cancelled: CancelCheck | None = None,
    on_chunk: Callable[[int, int], None] | None = None,
) -> str:
    """Stream the file through SHA-256 in bounded chunks."""
    hasher = hashlib.sha256()
    with _open_binary(path) as handle:
        before = _stat_signature(handle)
        if before[0] != expected_size:
            raise _changed(expected_size, before[0])
        remaining = expected_size
        while remaining > 0:
            if is_cancelled is not None and is_cancelled():
                raise _ScanCancelled
            chunk = handle.read(min(chunk_bytes, remaining))
            if not chunk:
                raise _FileChangedError("file became shorter while its full hash was computed")
            hasher.update(chunk)
            remaining -= len(chunk)
            if on_chunk is not None:
                on_chunk(expected_size - remaining, expected_size)
        after = _stat_signature(handle)
    if after != before:
        raise _FileChangedError("file changed while its full hash was computed")
    return hasher.hexdigest()


def _hash_error(record: MediaFileRecord, exc: OSError, stage: str) -> StorageError:
    return StorageError(
        path=str(record.path),
        message=str(exc) or type(exc).__name__,
        root_id=record.root_id,
        stage=stage,
    )


class DuplicateFinder:
    """Find byte-identical media files within the managed roots (read-only)."""

    def __init__(
        self,
        inventory: InventorySource,
        *,
        quick_bytes: int = DEFAULT_QUICK_BYTES,
        chunk_bytes: int = DEFAULT_CHUNK_BYTES,
    ) -> None:
        if int(quick_bytes) <= 0:
            raise ValueError("quick_bytes must be positive.")
        if int(chunk_bytes) <= 0:
            raise ValueError("chunk_bytes must be positive.")
        self.inventory = inventory
        self.quick_bytes = int(quick_bytes)
        self.chunk_bytes = int(chunk_bytes)

    def find(
        self,
        *,
        is_cancelled: CancelCheck | None = None,
        progress: ProgressCallback | None = None,
    ) -> DuplicateReport:
        """Scan managed media roots and return only fully confirmed duplicates."""

        def cancelled() -> bool:
            return is_cancelled is not None and is_cancelled()

        def report_progress(done: int, total: int, message: str) -> None:
            if progress is not None:
                progress(done, total, message)

        if cancelled():
            return self._cancelled_report(0, [])

        inventory_report = self.inventory.scan(is_cancelled=is_cancelled, progress=progress)
        errors: list[StorageError] = list(inventory_report.errors)
        files = list(inventory_report.files)
        scanned_files = len(files)
        if inventory_report.cancelled or cancelled():
            return self._cancelled_report(scanned_files, errors)

        # Stage 1 - byte size.  Unique sizes cannot be duplicates.
        size_groups: dict[int, list[MediaFileRecord]] = {}
        for record in files:
            if record.size_bytes <= 0:
                continue
            size_groups.setdefault(record.size_bytes, []).append(record)
        candidates = {size: group for size, group in size_groups.items() if len(group) >= 2}
        candidate_groups = len(candidates)

        # Stage 2 - head/tail quick hash for same-size candidates only.
        quick_total = sum(len(group) for group in candidates.values())
        quick_done = 0
        quick_hashed = 0
        quick_buckets: dict[tuple[int, str], list[MediaFileRecord]] = {}
        for size in sorted(candidates):
            for record in candidates[size]:
                if cancelled():
                    return self._cancelled_report(scanned_files, errors, quick_hashed=quick_hashed)
                report_progress(quick_done, quick_total, STAGE_QUICK_HASH)
                try:
                    quick_digest = _quick_digest(record.path, size, self.quick_bytes)
                except OSError as exc:
                    errors.append(_hash_error(record, exc, STAGE_QUICK_HASH))
                else:
                    quick_buckets.setdefault((size, quick_digest), []).append(record)
                    quick_hashed += 1
                finally:
                    quick_done += 1
        if cancelled():
            return self._cancelled_report(scanned_files, errors, quick_hashed=quick_hashed)

        # Stage 3 - full SHA-256 for quick-hash collisions only.
        full_buckets = {key: group for key, group in quick_buckets.items() if len(group) >= 2}
        full_total_bytes = sum(
            record.size_bytes for group in full_buckets.values() for record in group
        )
        full_bytes_done = 0
        full_hashed = 0
        confirmed: list[DuplicateGroup] = []
        for (size, quick_digest), group in full_buckets.items():
            full_groups: dict[str, list[MediaFileRecord]] = {}
            for record in group:
                if cancelled():
                    return self._cancelled_report(
                        scanned_files,
                        errors,
                        quick_hashed=quick_hashed,
                        full_hashed=full_hashed,
                    )
                base = full_bytes_done

                def on_chunk(done: int, _total: int, base: int = base) -> None:
                    report_progress(base + done, full_total_bytes, STAGE_FULL_HASH)

                try:
                    digest = _full_digest(
                        record.path,
                        size,
                        self.chunk_bytes,
                        is_cancelled=is_cancelled,
                        on_chunk=on_chunk,
                    )
                except _ScanCancelled:
                    return self._cancelled_report(
                        scanned_files,
                        errors,
                        quick_hashed=quick_hashed,
                        full_hashed=full_hashed,
                    )
                except OSError as exc:
                    errors.append(_hash_error(record, exc, STAGE_FULL_HASH))
                else:
                    full_groups.setdefault(digest, []).append(record)
                    full_hashed += 1
                finally:
                    full_bytes_done = base + size
            for digest, matched in full_groups.items():
                if len(matched) < 2:
                    continue
                matched.sort(
                    key=lambda record: (
                        natural_key(record.relative_path),
                        record.root_id,
                        str(record.path),
                    )
                )
                confirmed.append(
                    DuplicateGroup(
                        size_bytes=size,
                        digest=digest,
                        evidence=EVIDENCE_FULL_SHA256,
                        files=tuple(matched),
                        quick_digest=quick_digest,
                    )
                )
        if cancelled():
            return self._cancelled_report(
                scanned_files,
                errors,
                quick_hashed=quick_hashed,
                full_hashed=full_hashed,
            )
        if full_total_bytes:
            report_progress(full_total_bytes, full_total_bytes, STAGE_FULL_HASH)
        confirmed.sort(
            key=lambda group: (
                -group.size_bytes,
                natural_key(group.files[0].relative_path),
                str(group.files[0].path),
                group.digest,
            )
        )
        logger.info(
            "Duplicate scan finished: %s files, %s size candidates, %s groups, %s errors",
            scanned_files,
            candidate_groups,
            len(confirmed),
            len(errors),
        )
        return DuplicateReport(
            scanned_files=scanned_files,
            candidate_groups=candidate_groups,
            groups=tuple(confirmed),
            errors=tuple(errors),
            cancelled=False,
            quick_hashed_files=quick_hashed,
            full_hashed_files=full_hashed,
        )

    @staticmethod
    def _cancelled_report(
        scanned_files: int,
        errors: list[StorageError],
        *,
        quick_hashed: int = 0,
        full_hashed: int = 0,
    ) -> DuplicateReport:
        return DuplicateReport(
            scanned_files=scanned_files,
            candidate_groups=0,
            groups=(),
            errors=tuple(errors),
            cancelled=True,
            quick_hashed_files=quick_hashed,
            full_hashed_files=full_hashed,
        )
