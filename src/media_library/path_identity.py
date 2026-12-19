"""Shared path identity, natural ordering, and containment helpers.

The helpers in this module are deliberately independent of Qt and of any one
feature.  They separate the path shown to the user from the canonical key used
for uniqueness checks, and centralize the Windows rules for case, separators,
and directory containment.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

_WINDOWS_EXTENDED_PREFIX = "\\\\?\\"
_WINDOWS_UNC_EXTENDED_PREFIX = "\\\\?\\UNC\\"
_NATURAL_SPLIT = re.compile(r"(\d+)")
_NATURAL_CACHE_SIZE = 32768


class PathIdentityError(ValueError):
    """Raised when a path cannot be represented inside the supplied root."""


def _natural_part(part: str) -> tuple[int, int | str]:
    if part.isdigit():
        return (0, int(part))
    return (1, part.casefold())


@lru_cache(maxsize=_NATURAL_CACHE_SIZE)
def natural_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Sort names naturally while ignoring letter case.

    ``Episode 2`` comes before ``Episode 10`` and case-only differences do not
    change the ordering.  The return type is directly usable as a ``sort`` key.
    """
    return tuple(_natural_part(part) for part in _NATURAL_SPLIT.split(text) if part)


def extension_key(text: str) -> str:
    """Return the lower-case final extension without the dot.

    This mirrors ``Path(text).suffix.lower().lstrip(".")`` for leaf names while
    avoiding a ``Path`` allocation in directory walking and UI card rendering.
    Both Windows and POSIX separators are accepted because stored library
    names may arrive from either platform.
    """
    separator = max(text.rfind("/"), text.rfind("\\"))
    leaf = text[separator + 1 :]
    dot = leaf.rfind(".")
    if dot < 0 or dot == len(leaf) - 1:
        return ""
    prefix = leaf[:dot]
    # pathlib treats names made only of leading dots (".bashrc", "..foo") as
    # having no suffix; keep that behavior for hidden-file classification.
    if not prefix or not prefix.strip("."):
        return ""
    return leaf[dot + 1 :].lower()


def _strip_extended_prefix(text: str) -> str:
    if os.name != "nt":
        return text
    if text.startswith(_WINDOWS_UNC_EXTENDED_PREFIX):
        return "\\\\" + text[len(_WINDOWS_UNC_EXTENDED_PREFIX) :]
    if text.startswith(_WINDOWS_EXTENDED_PREFIX):
        return text[len(_WINDOWS_EXTENDED_PREFIX) :]
    return text


def _path_text(path: str | os.PathLike[str]) -> str:
    raw = os.fspath(path)
    text = raw if isinstance(raw, str) else os.fsdecode(raw)
    return _strip_extended_prefix(text)


def canonical_key(path: str | os.PathLike[str], *, case_insensitive: bool | None = None) -> str:
    """Return a normalized absolute key for comparison and uniqueness checks.

    The displayed path is never replaced with this value.  On Windows paths are
    compared case-insensitively by default; callers may override the behaviour
    explicitly (useful in cross-platform tests).  The function does not resolve
    symlinks: use :func:`is_within` when link escapes matter.
    """
    text = _path_text(path)
    absolute = os.path.abspath(text)
    normalized = os.path.normpath(absolute)
    if case_insensitive is None:
        case_insensitive = os.name == "nt"
    if case_insensitive:
        normalized = normalized.casefold()
    return normalized


def display_path(path: str | os.PathLike[str]) -> str:
    """Return a clean absolute display path without changing letter case."""
    return os.path.normpath(os.path.abspath(_path_text(path)))


def relative_key(parent: str | os.PathLike[str], child: str | os.PathLike[str]) -> str:
    """Return ``child`` as a POSIX-style relative path below ``parent``.

    Raises :class:`PathIdentityError` when ``child`` is not inside ``parent``.
    """
    parent_abs = os.path.abspath(_path_text(parent))
    child_abs = os.path.abspath(_path_text(child))
    try:
        relative = os.path.relpath(child_abs, parent_abs)
    except ValueError as exc:
        raise PathIdentityError(f"{child_abs!r} is outside {parent_abs!r}") from exc
    if relative == os.curdir:
        return ""
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        raise PathIdentityError(f"{child_abs!r} is outside {parent_abs!r}")
    return Path(relative).as_posix()


def normalize_relative_key(relative: str | os.PathLike[str]) -> str:
    """Normalize a stored relative path and reject parent traversal."""
    text = _path_text(relative).replace("\\", "/")
    parts: list[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise PathIdentityError("Relative paths must not contain '..'.")
        parts.append(part)
    return "/".join(parts)


def is_within(
    path: str | os.PathLike[str],
    root: str | os.PathLike[str],
    *,
    resolve_links: bool = True,
    case_insensitive: bool | None = None,
) -> bool:
    """Return whether ``path`` is equal to or below ``root``.

    With ``resolve_links`` enabled, symlinks and directory junctions are
    resolved first so a link cannot be used to escape the allowed root.  The
    comparison uses :func:`canonical_key`.
    """
    path_text = _path_text(path)
    root_text = _path_text(root)
    if resolve_links:
        try:
            path_text = os.path.realpath(path_text)
            root_text = os.path.realpath(root_text)
        except OSError:
            return False
    path_key = canonical_key(path_text, case_insensitive=case_insensitive)
    root_key = canonical_key(root_text, case_insensitive=case_insensitive)
    try:
        return os.path.commonpath((path_key, root_key)) == root_key
    except ValueError:
        # Different drives (or mixed absolute/relative paths) cannot contain
        # one another.
        return False


__all__ = [
    "PathIdentityError",
    "canonical_key",
    "display_path",
    "extension_key",
    "is_within",
    "natural_key",
    "normalize_relative_key",
    "relative_key",
]
