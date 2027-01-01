"""Filesystem entry helpers shared by the read-only media scanners."""

from __future__ import annotations

import logging
import os
import stat
from collections.abc import Callable, Iterator
from pathlib import Path

logger = logging.getLogger(__name__)

_REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
_IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
_IO_REPARSE_TAG_CLOUD = getattr(stat, "IO_REPARSE_TAG_CLOUD", 0x9000001A)
_IO_REPARSE_TAG_CLOUD_F = getattr(stat, "IO_REPARSE_TAG_CLOUD_F", 0x9000001F)
_IO_REPARSE_TAG_WOF = getattr(stat, "IO_REPARSE_TAG_WOF", 0x80000017)
_IO_REPARSE_TAG_DEDUP = getattr(stat, "IO_REPARSE_TAG_DEDUP", 0x80000013)
_NAME_SURROGATE_TAGS = frozenset({_IO_REPARSE_TAG_SYMLINK, _IO_REPARSE_TAG_MOUNT_POINT})
# Cloud placeholders (OneDrive et al.) use IO_REPARSE_TAG_CLOUD..CLOUD_F; WOF
# backs compacted files and DEDUP backs deduplicated files. These tags are
# transparent to path resolution and do not redirect to another location.
_TRANSPARENT_REPARSE_TAGS = frozenset({_IO_REPARSE_TAG_WOF, _IO_REPARSE_TAG_DEDUP}) | frozenset(
    range(_IO_REPARSE_TAG_CLOUD, _IO_REPARSE_TAG_CLOUD_F + 1)
)


def reparse_tag(info: os.stat_result) -> int:
    """Return the Windows reparse tag for an lstat result, or 0 when absent."""
    return int(getattr(info, "st_reparse_tag", 0) or 0)


def is_reparse_point(info: os.stat_result) -> bool:
    """Return whether an lstat result carries the reparse-point attribute."""
    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT_ATTRIBUTE)


def is_name_surrogate_link(info: os.stat_result) -> bool:
    """Return whether a reparse point is a symlink or junction (mount point)."""
    if stat.S_ISLNK(info.st_mode):
        return True
    if not is_reparse_point(info):
        return False
    return reparse_tag(info) in _NAME_SURROGATE_TAGS


def is_transparent_reparse(info: os.stat_result) -> bool:
    """Return whether a reparse point is transparent storage (Cloud/WOF/DEDUP).

    These points stay at the same path and may be followed like regular files
    or directories. Unknown reparse tags are deliberately not transparent.
    """
    if stat.S_ISLNK(info.st_mode) or not is_reparse_point(info):
        return False
    return reparse_tag(info) in _TRANSPARENT_REPARSE_TAGS


def is_link_or_reparse(info: os.stat_result) -> bool:
    """Return whether an lstat result must not be followed.

    Symlinks, junctions (mount points) and unknown reparse tags are rejected.
    Transparent storage reparse tags (Cloud placeholders, WOF, DEDUP) are
    allowed because they do not redirect path resolution.
    """
    if stat.S_ISLNK(info.st_mode):
        return True
    if not is_reparse_point(info):
        return False
    tag = reparse_tag(info)
    if tag in _TRANSPARENT_REPARSE_TAGS:
        return False
    if tag not in _NAME_SURROGATE_TAGS:
        logger.warning("Refusing reparse point with unknown tag 0x%08X", tag)
    return True


def entry_lstat(entry: os.DirEntry[str]) -> os.stat_result | None:
    """lstat a directory entry without following links; None on OSError."""
    try:
        return entry.stat(follow_symlinks=False)
    except OSError:
        return None


def entry_stat(entry: os.DirEntry[str]) -> os.stat_result | None:
    """Stat a directory entry without following links, or return None to skip it."""
    info = entry_lstat(entry)
    if info is None or is_link_or_reparse(info):
        return None
    return info


def lstat_path(path: str | os.PathLike[str]) -> os.stat_result | None:
    """lstat a path, returning None on OSError."""
    try:
        return os.lstat(path)
    except OSError:
        return None


def _safe_path_stat(
    path: str | os.PathLike[str], predicate: Callable[[int], bool]
) -> os.stat_result | None:
    info = lstat_path(path)
    if info is None or is_link_or_reparse(info) or not predicate(info.st_mode):
        return None
    return info


def regular_file_stat(path: str | os.PathLike[str]) -> os.stat_result | None:
    """Return lstat info for a regular, non-link file, else None."""
    return _safe_path_stat(path, stat.S_ISREG)


def directory_stat(path: str | os.PathLike[str]) -> os.stat_result | None:
    """Return lstat info for a real, non-link directory, else None."""
    return _safe_path_stat(path, stat.S_ISDIR)


def walk_without_links(
    root: str | os.PathLike[str],
    *,
    prune_dirs: Callable[[str], bool] | None = None,
    on_directory: Callable[[Path, os.stat_result], None] | None = None,
) -> Iterator[tuple[Path, list[str], list[str]]]:
    """Walk ``root`` without following symlinks, junctions, or other reparse points.

    Yields the same ``(directory, dirnames, filenames)`` shape as :func:`os.walk`,
    but only regular directories and regular files are returned. Unlike
    ``os.walk(followlinks=False)`` on Windows, directory junctions are skipped
    instead of being traversed. ``prune_dirs`` receives each safe directory
    name before it is returned and queued. ``on_directory`` (when provided)
    observes each directory and its lstat result before its entries are read.
    """
    try:
        root_info = os.lstat(root)
    except OSError:
        return
    if is_link_or_reparse(root_info) or not stat.S_ISDIR(root_info.st_mode):
        return
    pending: list[tuple[Path, os.stat_result]] = [(Path(root), root_info)]
    while pending:
        directory, directory_info = pending.pop()
        if on_directory is not None:
            on_directory(directory, directory_info)
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name.casefold())
        except OSError:
            continue
        dirnames: list[str] = []
        filenames: list[str] = []
        child_infos: dict[str, os.stat_result] = {}
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_link_or_reparse(info):
                continue
            if stat.S_ISDIR(info.st_mode):
                if prune_dirs is not None and prune_dirs(entry.name):
                    continue
                dirnames.append(entry.name)
                child_infos[entry.name] = info
            elif stat.S_ISREG(info.st_mode):
                filenames.append(entry.name)
        yield directory, dirnames, filenames
        for name in reversed(dirnames):
            pending.append((directory / name, child_infos[name]))


__all__ = [
    "directory_stat",
    "entry_lstat",
    "entry_stat",
    "is_link_or_reparse",
    "is_name_surrogate_link",
    "is_reparse_point",
    "is_transparent_reparse",
    "lstat_path",
    "regular_file_stat",
    "reparse_tag",
    "walk_without_links",
]
