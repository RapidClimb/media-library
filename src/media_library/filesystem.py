"""Filesystem entry helpers shared by the read-only media scanners."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterator
from pathlib import Path

_REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def is_link_or_reparse(info: os.stat_result) -> bool:
    """Return whether an lstat result denotes a symlink, junction, or reparse point."""
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & _REPARSE_POINT_ATTRIBUTE
    )


def entry_stat(entry: os.DirEntry[str]) -> os.stat_result | None:
    """Stat a directory entry without following links, or return None to skip it."""
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        return None
    return None if is_link_or_reparse(info) else info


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


__all__ = ["entry_stat", "is_link_or_reparse", "walk_without_links"]
