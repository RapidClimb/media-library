"""Filesystem entry helpers shared by the read-only media scanners."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterator
from pathlib import Path

_REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
_IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
_NAME_SURROGATE_TAGS = frozenset({_IO_REPARSE_TAG_SYMLINK, _IO_REPARSE_TAG_MOUNT_POINT})


def reparse_tag(info: os.stat_result) -> int:
    """Return the Windows reparse tag for an lstat result, or 0 when absent."""
    return int(getattr(info, "st_reparse_tag", 0) or 0)


def is_name_surrogate_link(info: os.stat_result) -> bool:
    """Return whether a reparse point is a symlink or junction (mount point).

    Tag-aware seam for F-15: transparent storage reparse points (cloud
    placeholders, WOF, dedup) are not name-surrogate links. Callers that must
    stay conservative still use :func:`is_link_or_reparse`.
    """
    if stat.S_ISLNK(info.st_mode):
        return True
    if not (getattr(info, "st_file_attributes", 0) & _REPARSE_POINT_ATTRIBUTE):
        return False
    return reparse_tag(info) in _NAME_SURROGATE_TAGS


def is_link_or_reparse(info: os.stat_result) -> bool:
    """Return whether an lstat result must not be followed.

    Keeps the conservative pre-F-15 policy: a symlink, junction, or any other
    reparse point is rejected until transparent storage tags are validated in
    the reader-link-reparse task.
    """
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & _REPARSE_POINT_ATTRIBUTE
    )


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
) -> Iterator[tuple[Path, list[str], list[str]]]:
    """Walk ``root`` without following symlinks, junctions, or other reparse points.

    Yields the same ``(directory, dirnames, filenames)`` shape as :func:`os.walk`,
    but only regular directories and regular files are returned. Unlike
    ``os.walk(followlinks=False)`` on Windows, directory junctions are skipped
    instead of being traversed. ``prune_dirs`` receives each safe directory
    name before it is returned and queued.
    """
    try:
        root_info = os.lstat(root)
    except OSError:
        return
    if is_link_or_reparse(root_info) or not stat.S_ISDIR(root_info.st_mode):
        return
    pending = [Path(root)]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name.casefold())
        except OSError:
            continue
        dirnames: list[str] = []
        filenames: list[str] = []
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
            elif stat.S_ISREG(info.st_mode):
                filenames.append(entry.name)
        yield directory, dirnames, filenames
        for name in reversed(dirnames):
            pending.append(directory / name)


__all__ = [
    "directory_stat",
    "entry_lstat",
    "entry_stat",
    "is_link_or_reparse",
    "is_name_surrogate_link",
    "lstat_path",
    "regular_file_stat",
    "reparse_tag",
    "walk_without_links",
]
