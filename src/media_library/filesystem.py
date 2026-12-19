"""Filesystem entry helpers shared by the read-only media scanners."""

from __future__ import annotations

import os
import stat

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


__all__ = ["entry_stat", "is_link_or_reparse"]
