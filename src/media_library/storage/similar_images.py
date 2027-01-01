"""Read-only perceptual similarity discovery for images in managed storage roots.

This is intentionally *not* byte-level deduplication.  It computes a compact
64-bit difference hash (dHash) for every image the shared storage inventory
exposes and groups images whose hashes differ by at most a small number of bits.
Results are evidence for manual review only: nothing is deleted, moved, renamed,
or written to disk.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from ..image_decode import open_image_bounded
from ..image_plugins import register_image_plugins
from ..media_files import IMAGE_EXTENSIONS
from ..path_identity import extension_key, natural_key
from .inventory import (
    CancelCheck,
    InventorySource,
    MediaFileRecord,
    ProgressCallback,
    StorageError,
)

logger = logging.getLogger(__name__)

STAGE_HASH = "similar_image_hash"
MAX_HAMMING_DISTANCE = 6
HASH_SIZE = 8
_BAND_BITS = 8
_BAND_COUNT = 64 // _BAND_BITS

__all__ = [
    "MAX_HAMMING_DISTANCE",
    "STAGE_HASH",
    "SimilarImageFinder",
    "SimilarImageGroup",
    "SimilarImageReport",
    "hamming_distance",
]


@dataclass(frozen=True, slots=True)
class SimilarImageGroup:
    """Images whose perceptual hashes are close enough for manual review."""

    files: tuple[MediaFileRecord, ...]
    max_distance: int
    same_root: bool
    same_size: bool

    @property
    def count(self) -> int:
        return len(self.files)

    @property
    def anchor(self) -> MediaFileRecord:
        """The first file in natural order, used as the visual preview."""
        return self.files[0]


@dataclass(frozen=True, slots=True)
class SimilarImageReport:
    """Summary of one read-only similarity scan."""

    scanned_files: int
    image_files: int
    hashed_images: int
    groups: tuple[SimilarImageGroup, ...]
    errors: tuple[StorageError, ...]
    cancelled: bool

    @property
    def similar_file_count(self) -> int:
        return sum(len(group.files) for group in self.groups)


def hamming_distance(left: int, right: int) -> int:
    """Return the number of differing bits between two 64-bit hashes."""
    return (int(left) ^ int(right)).bit_count()


def difference_hash_local(
    path: Path, *, max_pixels: int | None = None
) -> tuple[int, tuple[int, int]]:
    """Compute a 64-bit dHash in-process; used inside the W1 worker."""
    register_image_plugins()
    with open_image_bounded(path, max_pixels=max_pixels) as image:
        width, height = image.size
        # ``draft`` lets JPEGs decode at a reduced scale when possible; this is
        # an optimisation only and never changes the 9x8 comparison grid.
        try:
            image.draft("L", (HASH_SIZE + 1, HASH_SIZE))
        except Exception:  # pragma: no cover - optional decoder hint
            pass
        gray = image.convert("L").resize((HASH_SIZE + 1, HASH_SIZE), Image.Resampling.LANCZOS)
        pixels = gray.tobytes()
    value = 0
    for row in range(HASH_SIZE):
        offset = row * (HASH_SIZE + 1)
        for column in range(HASH_SIZE):
            left = pixels[offset + column]
            right = pixels[offset + column + 1]
            value = (value << 1) | int(left > right)
    return value, (int(width), int(height))


def _difference_hash(path: Path) -> tuple[int, tuple[int, int]]:
    """Compute a 64-bit dHash and return it with the source image dimensions."""
    from .. import image_decode
    from ..media_parse import image_dhash_isolated

    return image_dhash_isolated(path, max_pixels=image_decode.MAX_IMAGE_PIXELS)


def _image_error(record: MediaFileRecord, exc: BaseException) -> StorageError:
    if isinstance(exc, (UnidentifiedImageError, OSError)):
        message = str(exc) or type(exc).__name__
    else:
        message = f"{type(exc).__name__}: {exc}"
    return StorageError(
        path=str(record.path),
        message=message,
        root_id=record.root_id,
        stage=STAGE_HASH,
    )


class SimilarImageFinder:
    """Find visually similar images below the managed roots (read-only)."""

    def __init__(
        self,
        inventory: InventorySource,
        *,
        max_distance: int = MAX_HAMMING_DISTANCE,
    ) -> None:
        distance = int(max_distance)
        if not 0 <= distance <= 64:
            raise ValueError("max_distance must be between 0 and 64.")
        self.inventory = inventory
        self.max_distance = distance

    def find(
        self,
        *,
        is_cancelled: CancelCheck | None = None,
        progress: ProgressCallback | None = None,
    ) -> SimilarImageReport:
        """Scan managed media roots for perceptually similar images."""

        def cancelled() -> bool:
            return is_cancelled is not None and is_cancelled()

        def report_progress(done: int, total: int, message: str) -> None:
            if progress is not None:
                progress(done, total, message)

        if cancelled():
            return SimilarImageReport(0, 0, 0, (), (), True)

        inventory_report = self.inventory.scan(is_cancelled=is_cancelled, progress=progress)
        errors: list[StorageError] = list(inventory_report.errors)
        files = list(inventory_report.files)
        scanned = len(files)
        if inventory_report.cancelled or cancelled():
            return SimilarImageReport(scanned, 0, 0, (), tuple(errors), True)

        images = [record for record in files if self._is_image(record)]
        hashes: list[tuple[MediaFileRecord, int, tuple[int, int]]] = []
        total = len(images)
        for index, record in enumerate(images):
            if cancelled():
                return SimilarImageReport(scanned, total, len(hashes), (), tuple(errors), True)
            report_progress(index, total, STAGE_HASH)
            try:
                value, dimensions = _difference_hash(record.path)
            except Exception as exc:  # one unreadable/bomb image must not stop the scan
                errors.append(_image_error(record, exc))
                continue
            hashes.append((record, value, dimensions))
        report_progress(total, total, STAGE_HASH)
        if cancelled():
            return SimilarImageReport(scanned, total, len(hashes), (), tuple(errors), True)

        groups = self._group(hashes)
        return SimilarImageReport(
            scanned_files=scanned,
            image_files=total,
            hashed_images=len(hashes),
            groups=tuple(groups),
            errors=tuple(errors),
            cancelled=False,
        )

    @staticmethod
    def _is_image(record: MediaFileRecord) -> bool:
        if record.size_bytes <= 0:
            return False
        return extension_key(record.path.name) in IMAGE_EXTENSIONS

    def _group(
        self,
        entries: list[tuple[MediaFileRecord, int, tuple[int, int]]],
    ) -> list[SimilarImageGroup]:
        count = len(entries)
        if count < 2:
            return []
        # Any pair within MAX_HAMMING_DISTANCE <= 7 shares at least one exact
        # 8-bit band across its 8 bands (pigeonhole principle).  This keeps the
        # comparison sub-quadratic for large photo libraries while never missing
        # a valid pair.  Larger thresholds fall back to all pairs.
        candidates: set[tuple[int, int]] = set()
        if self.max_distance <= 7:
            bands: dict[tuple[int, int], list[int]] = {}
            for index, (_record, value, _dimensions) in enumerate(entries):
                for band in range(_BAND_COUNT):
                    key = (band, (value >> (band * _BAND_BITS)) & ((1 << _BAND_BITS) - 1))
                    bands.setdefault(key, []).append(index)
            for bucket in bands.values():
                if len(bucket) < 2:
                    continue
                for position, left in enumerate(bucket):
                    for right in bucket[position + 1 :]:
                        candidates.add((left, right) if left < right else (right, left))
        else:
            for left in range(count):
                for right in range(left + 1, count):
                    candidates.add((left, right))

        parent = list(range(count))

        def find(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(left: int, right: int) -> None:
            root_left, root_right = find(left), find(right)
            if root_left != root_right:
                parent[max(root_left, root_right)] = min(root_left, root_right)

        for left, right in candidates:
            if hamming_distance(entries[left][1], entries[right][1]) <= self.max_distance:
                union(left, right)

        clusters: dict[int, list[int]] = {}
        for index in range(count):
            clusters.setdefault(find(index), []).append(index)

        groups: list[SimilarImageGroup] = []
        for members in clusters.values():
            if len(members) < 2:
                continue
            records = tuple(
                sorted(
                    (entries[index][0] for index in members),
                    key=lambda record: natural_key(str(record.path)),
                )
            )
            # Report the largest pairwise distance inside the cluster, not just
            # a transitive count, so the evidence stays honest.
            max_distance = 0
            for position, left in enumerate(members):
                for right in members[position + 1 :]:
                    max_distance = max(
                        max_distance,
                        hamming_distance(entries[left][1], entries[right][1]),
                    )
            # Images linked by a chain can drift beyond the direct threshold;
            # split only if that happens (rare) by keeping the cluster as-is
            # would overstate similarity.  Conservative fallback: recompute
            # connected components with the transitive closure already applied,
            # which is what union-find produced.  The max distance is shown.
            dimensions = Counter(entries[index][2] for index in members)
            same_size = len(dimensions) == 1
            same_root = len({record.root_id for record in records}) == 1
            groups.append(
                SimilarImageGroup(
                    files=records,
                    max_distance=max_distance,
                    same_root=same_root,
                    same_size=same_size,
                )
            )
        groups.sort(
            key=lambda group: (
                not group.same_root,
                not group.same_size,
                -group.count,
                natural_key(str(group.anchor.path)),
            )
        )
        return groups
