"""Read-only unified storage inventory for disk overview and duplicate discovery.

This module is the single filesystem entry point for the storage features.  It
merges the online ``library_roots`` with ``AppPaths.mixed_collections_dir``,
deduplicates them through :mod:`media_library.path_identity`, and walks the
result without ever following symbolic links, junctions, or other reparse
points.  Only file metadata (names, sizes, timestamps) is read here; media
bytes are never opened, hashed, moved, or deleted.

Offline library roots are skipped (the inventory reports what is online right
now).  Unreadable or vanished directories/files are recorded as
:class:`StorageError` entries and the walk continues with the next entry.
"""

from __future__ import annotations

import ctypes
import logging
import os
import stat
import string
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from ..categories import CATEGORY_MEDIA_EXTENSIONS, FOLDER_CATEGORIES, MEDIA_EXTENSION_CATEGORIES
from ..filesystem import is_link_or_reparse
from ..library import LibraryService, is_ignored_name
from ..path_identity import (
    canonical_key,
    display_path,
    extension_key,
    is_within,
    natural_key,
)
from ..paths import AppPaths

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, str], None]
CancelCheck = Callable[[], bool]

STAGE_INVENTORY = "inventory"
MIXED_ROOT_ID = "mixed"
MIXED_CATEGORY = "mixed"

# Media files that the duplicate finder may consider, by managed root category.
# ``games`` folders are large game installations: their bytes count towards the
# managed size of a volume, but their files are not duplicate candidates.
# Mixed collections may contain any playable/viewable media, so every media
# extension is accepted and the file's own extension decides its category.
_ROOT_MEDIA_EXTENSIONS: dict[str, frozenset[str]] = {
    **{
        category: CATEGORY_MEDIA_EXTENSIONS.get(category, frozenset())
        for category in FOLDER_CATEGORIES
    },
    "mixed": frozenset(MEDIA_EXTENSION_CATEGORIES),
}


@dataclass(frozen=True, slots=True)
class StorageError:
    """One non-fatal read problem encountered during a read-only scan.

    ``stage`` names the phase (``inventory``, ``quick_hash``, ``full_hash``)
    and ``root_id`` the managed root being walked, when known.
    """

    path: str
    message: str
    root_id: str | None = None
    stage: str = ""

    def __str__(self) -> str:
        prefix = f"{self.stage}: " if self.stage else ""
        return f"{prefix}{self.path}: {self.message}"


@dataclass(frozen=True, slots=True)
class VolumeRecord:
    """Capacity snapshot for one online volume reported by a provider."""

    volume_key: str
    label: str
    mount_path: str
    total_bytes: int = 0
    used_bytes: int = 0
    free_bytes: int = 0
    online: bool = True


class VolumeProvider(Protocol):
    """Source of currently online volumes and their capacities."""

    def list_volumes(self) -> Sequence[VolumeRecord]: ...


class InventorySource(Protocol):
    """Anything that can enumerate managed media roots (used by duplicate finding)."""

    def scan(
        self,
        *,
        is_cancelled: CancelCheck | None = None,
        progress: ProgressCallback | None = None,
    ) -> InventoryReport: ...


class StaticVolumeProvider:
    """Provider over a fixed sequence of :class:`VolumeRecord` values.

    Useful for tests and previews where real drives should not be inspected.
    """

    def __init__(self, volumes: Iterable[VolumeRecord]) -> None:
        self._volumes = tuple(volumes)

    def list_volumes(self) -> tuple[VolumeRecord, ...]:
        return self._volumes


@dataclass(frozen=True, slots=True)
class ManagedRoot:
    """One managed root known to the inventory.

    ``covered_by`` is the ``root_id`` of another root that already contains
    this folder (same canonical path, or a parent folder).  Covered roots are
    reported for transparency and never counted again in ``size_bytes``,
    ``file_count`` or the disk overview.  They are only walked for media
    files whose extension is not already covered by the accepted root (for
    example an ``images`` registration nested in a ``videos`` root, or the
    mixed folder inside a library root).
    ``size_bytes`` and ``file_count`` aggregate every regular file below an
    effective (non-covered) root, not only media files.
    """

    root_id: str
    category: str
    path: Path
    volume_key: str = ""
    label: str = ""
    online: bool = True
    covered_by: str | None = None
    size_bytes: int = 0
    file_count: int = 0
    error_count: int = 0


@dataclass(frozen=True, slots=True)
class MediaFileRecord:
    """A playable/viewable file discovered below a managed root.

    ``path`` is the display path, ``relative_path`` is POSIX-style relative to
    the root, and ``root_id`` is ``"library:<id>"`` or :data:`MIXED_ROOT_ID`.
    """

    path: Path
    relative_path: str
    size_bytes: int
    category: str
    root_id: str
    volume_key: str
    modified_ns: int = 0


@dataclass(frozen=True, slots=True)
class InventoryReport:
    """Result of one inventory scan.

    ``cancelled`` is ``True`` when the scan stopped early; the partial ``files``
    and root sizes must then not be stored or presented as complete results.
    ``errors`` lists non-fatal read problems; the scan still walked everything
    it could.  Callers that need all-or-nothing totals (disk usage) decide
    whether errors are acceptable.
    """

    volumes: tuple[VolumeRecord, ...] = ()
    roots: tuple[ManagedRoot, ...] = ()
    files: tuple[MediaFileRecord, ...] = ()
    errors: tuple[StorageError, ...] = ()
    cancelled: bool = False

    @property
    def complete(self) -> bool:
        return not self.cancelled

    @property
    def effective_roots(self) -> tuple[ManagedRoot, ...]:
        return tuple(root for root in self.roots if root.covered_by is None)

    @property
    def scanned_files(self) -> int:
        return len(self.files)


def find_volume_for_path(
    volumes: Sequence[VolumeRecord], path: str | os.PathLike[str]
) -> VolumeRecord | None:
    """Return the volume whose mount path most specifically contains ``path``.

    Comparison uses :func:`media_library.path_identity.is_within` without
    resolving links, so a path on a different drive never matches.  Nested
    mount points win over their parent mount.
    """
    best: VolumeRecord | None = None
    best_length = -1
    for volume in volumes:
        if not volume.mount_path:
            continue
        if not is_within(path, volume.mount_path, resolve_links=False):
            continue
        mount_length = len(canonical_key(volume.mount_path))
        if mount_length > best_length:
            best = volume
            best_length = mount_length
    return best


def _win32_kernel32():
    """Load and configure the Win32 volume functions, or return ``None``."""
    if os.name != "nt":
        return None
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetDriveTypeW.restype = wintypes.UINT
    kernel32.GetDiskFreeSpaceExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
    ]
    kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL
    kernel32.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    kernel32.GetVolumeInformationW.restype = wintypes.BOOL
    return kernel32


def _windows_drive_roots() -> tuple[str, ...]:
    """Return mounted fixed and removable drive roots (``C:\\``-style)."""
    kernel32 = _win32_kernel32()
    if kernel32 is None:
        return ()
    roots: list[str] = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        try:
            drive_type = int(kernel32.GetDriveTypeW(root))
        except OSError:
            continue
        # 2 = removable, 3 = fixed.  Network, optical, and RAM drives are skipped.
        if drive_type in (2, 3):
            roots.append(root)
    return tuple(roots)


def _windows_read_volume(root: str) -> tuple[str, str, int, int, int] | None:
    """Read ``(serial, label, total, used, free)`` for one Windows drive root.

    Returns ``None`` when the volume is not ready or its capacity cannot be
    read (for example an empty removable-drive reader).
    """
    kernel32 = _win32_kernel32()
    if kernel32 is None:
        return None
    from ctypes import wintypes

    free_available = ctypes.c_ulonglong()
    total = ctypes.c_ulonglong()
    total_free = ctypes.c_ulonglong()
    try:
        ok = kernel32.GetDiskFreeSpaceExW(
            root,
            ctypes.byref(free_available),
            ctypes.byref(total),
            ctypes.byref(total_free),
        )
    except OSError:
        return None
    if not ok:
        return None
    label_buffer = ctypes.create_unicode_buffer(261)
    serial = wintypes.DWORD()
    try:
        named = bool(
            kernel32.GetVolumeInformationW(
                root, label_buffer, len(label_buffer), ctypes.byref(serial), None, None, None, 0
            )
        )
    except OSError:
        named = False
    serial_text = f"{serial.value:08X}" if named and serial.value else ""
    label = label_buffer.value if named else ""
    total_bytes = int(total.value)
    used_bytes = max(0, total_bytes - int(total_free.value))
    free_bytes = max(0, int(free_available.value))
    return serial_text, label, total_bytes, used_bytes, free_bytes


class WindowsVolumeProvider:
    """Enumerate local fixed/removable Windows volumes via kernel32 (no psutil).

    ``volume_key`` is the volume serial number in upper-case hex when Windows
    reports one, so a snapshot can still be matched after the drive letter
    changes.  Drives without a serial fall back to their canonical mount path.
    """

    def list_volumes(self) -> tuple[VolumeRecord, ...]:
        volumes: list[VolumeRecord] = []
        seen: set[str] = set()
        for root in _windows_drive_roots():
            data = _windows_read_volume(root)
            if data is None:
                continue
            serial, label, total_bytes, used_bytes, free_bytes = data
            key = serial or canonical_key(root)
            if key in seen:
                key = f"{key}@{canonical_key(root)}"
            seen.add(key)
            volumes.append(
                VolumeRecord(
                    volume_key=key,
                    label=label,
                    mount_path=display_path(root),
                    total_bytes=total_bytes,
                    used_bytes=used_bytes,
                    free_bytes=free_bytes,
                    online=True,
                )
            )
        return tuple(volumes)


def _read_directory(directory: Path) -> list[os.DirEntry[str]]:
    with os.scandir(directory) as iterator:
        return list(iterator)


def _entry_stat(entry: os.DirEntry[str]) -> os.stat_result:
    return entry.stat(follow_symlinks=False)


def _os_error_text(exc: OSError) -> str:
    return str(exc) or type(exc).__name__


def _media_category(root_category: str, name: str) -> str | None:
    extensions = _ROOT_MEDIA_EXTENSIONS.get(root_category)
    if not extensions:
        return None
    extension = extension_key(name)
    if extension not in extensions:
        return None
    if root_category != MIXED_CATEGORY:
        return root_category
    return MEDIA_EXTENSION_CATEGORIES.get(extension)


class StorageInventory:
    """Unified read-only inventory over online library roots and mixed collections."""

    def __init__(
        self,
        library: LibraryService,
        paths: AppPaths,
        provider: VolumeProvider | None = None,
    ) -> None:
        self.library = library
        self.paths = paths
        self.provider: VolumeProvider = (
            provider if provider is not None else WindowsVolumeProvider()
        )

    # ------------------------------------------------------------------ roots
    def _candidate_roots(self, volumes: Sequence[VolumeRecord]) -> list[ManagedRoot]:
        candidates: list[ManagedRoot] = []
        for record in self.library.list_roots():
            resolved = record.resolved_root
            if resolved is None or not record.online:
                continue
            path = Path(resolved)
            volume = find_volume_for_path(volumes, path)
            candidates.append(
                ManagedRoot(
                    root_id=f"library:{record.id}",
                    category=record.category,
                    path=path,
                    volume_key=volume.volume_key if volume is not None else "",
                    label=volume.label if volume is not None else record.volume_label,
                )
            )
        mixed_dir = Path(self.paths.mixed_collections_dir)
        try:
            mixed_online = mixed_dir.is_dir()
        except OSError:
            mixed_online = False
        if mixed_online:
            volume = find_volume_for_path(volumes, mixed_dir)
            candidates.append(
                ManagedRoot(
                    root_id=MIXED_ROOT_ID,
                    category=MIXED_CATEGORY,
                    path=mixed_dir,
                    volume_key=volume.volume_key if volume is not None else "",
                    label=volume.label if volume is not None else "",
                )
            )
        return candidates

    @staticmethod
    def _deduplicate_roots(candidates: list[ManagedRoot]) -> tuple[ManagedRoot, ...]:
        """Drop roots already covered by another root (same path or nested).

        Outer roots are considered before inner ones, so a child registration
        never hides its parent.  Among equal paths the earlier registration
        (category order, then root id; mixed collections last) wins.
        """
        ordered = sorted(
            range(len(candidates)),
            key=lambda index: len(canonical_key(candidates[index].path)),
        )
        accepted_indices: list[int] = []
        covered: dict[int, str] = {}
        for index in ordered:
            root = candidates[index]
            root_key = canonical_key(root.path)
            owner: str | None = None
            for other_index in accepted_indices:
                other = candidates[other_index]
                if canonical_key(other.path) == root_key or is_within(
                    root.path, other.path, resolve_links=False
                ):
                    owner = other.root_id
                    break
            if owner is None:
                accepted_indices.append(index)
            else:
                covered[index] = owner
        result: list[ManagedRoot] = []
        for index, root in enumerate(candidates):
            owner_id = covered.get(index)
            result.append(replace(root, covered_by=owner_id) if owner_id is not None else root)
        return tuple(result)

    # ------------------------------------------------------------------ scan
    def scan(
        self,
        *,
        is_cancelled: CancelCheck | None = None,
        progress: ProgressCallback | None = None,
    ) -> InventoryReport:
        """Walk the managed roots and return volumes + media files.

        Every effective root is walked and counted.  A covered root is walked
        only when it adds a media extension that its covering root does not
        accept; its media records are added once per canonical file path and
        never contribute to the counted size or file totals.

        Progress is reported as ``(walk_index, walk_count, "inventory:<root_id>")``
        before each root is walked.  Never raises for per-entry or
        per-directory OS errors; those become :class:`StorageError` entries.
        """
        volumes = tuple(self.provider.list_volumes())
        roots = self._deduplicate_roots(self._candidate_roots(volumes))
        effective = [root for root in roots if root.covered_by is None]
        walk_plan: list[tuple[ManagedRoot, bool]] = [(root, True) for root in effective]
        for root in roots:
            if root.covered_by is None:
                continue
            own_extensions = _ROOT_MEDIA_EXTENSIONS.get(root.category, frozenset())
            if not own_extensions:
                continue
            already_covered: set[str] = set()
            for other in effective:
                if is_within(root.path, other.path, resolve_links=False):
                    already_covered.update(_ROOT_MEDIA_EXTENSIONS.get(other.category, frozenset()))
            if own_extensions - already_covered:
                walk_plan.append((root, False))

        def cancelled_now() -> bool:
            return is_cancelled is not None and is_cancelled()

        if cancelled_now():
            return InventoryReport(volumes=volumes, roots=roots, cancelled=True)

        files: list[MediaFileRecord] = []
        seen_media: set[str] = set()
        errors: list[StorageError] = []
        stats: dict[str, tuple[int, int, int]] = {}
        cancelled = False

        for index, (root, counted) in enumerate(walk_plan):
            if cancelled_now():
                cancelled = True
                break
            if progress is not None:
                progress(index, len(walk_plan), f"{STAGE_INVENTORY}:{root.root_id}")
            root_size = 0
            root_files = 0
            root_errors = 0
            pending: list[tuple[Path, str]] = [(root.path, "")]
            while pending:
                if cancelled_now():
                    cancelled = True
                    break
                directory, relative_dir = pending.pop()
                if directory == root.path:
                    try:
                        root_info = os.lstat(directory)
                    except OSError as exc:
                        errors.append(
                            StorageError(
                                str(directory), _os_error_text(exc), root.root_id, STAGE_INVENTORY
                            )
                        )
                        root_errors += 1
                        continue
                    if is_link_or_reparse(root_info):
                        errors.append(
                            StorageError(
                                str(directory),
                                "Root is a symbolic link or junction and was not followed.",
                                root.root_id,
                                STAGE_INVENTORY,
                            )
                        )
                        root_errors += 1
                        continue
                try:
                    entries = _read_directory(directory)
                except OSError as exc:
                    errors.append(
                        StorageError(
                            str(directory), _os_error_text(exc), root.root_id, STAGE_INVENTORY
                        )
                    )
                    root_errors += 1
                    continue
                entries.sort(key=lambda entry: natural_key(entry.name))
                for entry in entries:
                    if cancelled_now():
                        cancelled = True
                        break
                    name = entry.name
                    if is_ignored_name(name):
                        continue
                    try:
                        info = _entry_stat(entry)
                    except OSError as exc:
                        errors.append(
                            StorageError(
                                str(entry.path),
                                _os_error_text(exc),
                                root.root_id,
                                STAGE_INVENTORY,
                            )
                        )
                        root_errors += 1
                        continue
                    if is_link_or_reparse(info):
                        # Symbolic links, junctions, and other reparse points are
                        # never followed or counted.
                        continue
                    mode = info.st_mode
                    if stat.S_ISDIR(mode):
                        child_relative = f"{relative_dir}/{name}" if relative_dir else name
                        pending.append((Path(entry.path), child_relative))
                        continue
                    if not stat.S_ISREG(mode):
                        continue
                    size_bytes = max(0, int(info.st_size))
                    if counted:
                        root_size += size_bytes
                        root_files += 1
                    category = _media_category(root.category, name)
                    if category is None:
                        continue
                    file_key = canonical_key(entry.path)
                    if file_key in seen_media:
                        continue
                    seen_media.add(file_key)
                    relative_path = f"{relative_dir}/{name}" if relative_dir else name
                    files.append(
                        MediaFileRecord(
                            path=Path(entry.path),
                            relative_path=relative_path,
                            size_bytes=size_bytes,
                            category=category,
                            root_id=root.root_id,
                            volume_key=root.volume_key,
                            modified_ns=int(info.st_mtime_ns),
                        )
                    )
                if cancelled:
                    break
            if counted:
                stats[root.root_id] = (root_size, root_files, root_errors)
            if cancelled:
                break

        final_roots = tuple(
            replace(
                root,
                size_bytes=stats[root.root_id][0],
                file_count=stats[root.root_id][1],
                error_count=stats[root.root_id][2],
            )
            if root.root_id in stats
            else root
            for root in roots
        )
        files.sort(key=lambda record: (natural_key(record.relative_path), record.root_id))
        return InventoryReport(
            volumes=volumes,
            roots=final_roots,
            files=tuple(files),
            errors=tuple(errors),
            cancelled=cancelled,
        )


__all__ = [
    "MIXED_CATEGORY",
    "MIXED_ROOT_ID",
    "STAGE_INVENTORY",
    "CancelCheck",
    "InventoryReport",
    "InventorySource",
    "ManagedRoot",
    "MediaFileRecord",
    "ProgressCallback",
    "StaticVolumeProvider",
    "StorageError",
    "StorageInventory",
    "VolumeProvider",
    "VolumeRecord",
    "WindowsVolumeProvider",
    "find_volume_for_path",
]
