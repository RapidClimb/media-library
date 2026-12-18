"""Deterministic, read-only fingerprints for one file or one directory tree.

The module has no network, database, logging, or other side effects. Two
algorithm names are exposed as constants:

``file-v1`` (:func:`fingerprint_file`)
    BLAKE2b-256 over the file size and its content. Files of at most
    ``FULL_READ_LIMIT_BYTES`` are hashed in full; larger files contribute only
    their first, middle, and last ``SAMPLE_BYTES`` bytes. Modification times
    never take part in the value.

``tree-v1`` (:func:`fingerprint_directory`)
    BLAKE2b-256 over a canonical manifest of every regular file below the
    directory: its POSIX-style relative path and its size, sorted by path.
    File contents are never read.

The exact hash preimages are part of the algorithm definition (``||`` means
concatenation, ``u64le`` is an unsigned 64-bit little-endian integer)::

    file-v1: b"media-library/file-v1\\0" || ascii(size) || b"\\0" ||
             b"full\\0"   || content                    when size <= FULL_READ_LIMIT_BYTES
             b"sample\\0" || first || middle || last    otherwise

    tree-v1: b"media-library/tree-v1\\0" ||
             for each entry, sorted by relative path:
                 u64le(len(utf8(relative_path))) || utf8(relative_path) || u64le(size)

``first``, ``middle``, and ``last`` are ``SAMPLE_BYTES`` long; the middle window
starts at ``(size - SAMPLE_BYTES) // 2``. Relative paths use ``/`` as separator
and are encoded as UTF-8 with ``surrogatepass`` so every Windows file name is
representable. Values are lower-case hexadecimal strings.

Links and other reparse points are never followed: one passed as the path raises
:class:`FingerprintError`, and ones encountered while walking a directory are
skipped. Files are opened read-only and nothing is written to disk.
"""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from typing import BinaryIO

FILE_ALGO = "file-v1"
TREE_ALGO = "tree-v1"
SAMPLE_BYTES = 64 * 1024
#: Files of at most this many bytes are hashed in full; larger ones are sampled.
FULL_READ_LIMIT_BYTES = 3 * SAMPLE_BYTES

_DIGEST_SIZE = 32
_READ_CHUNK_BYTES = 1024 * 1024
_FILE_DOMAIN = b"media-library/file-v1\0"
_TREE_DOMAIN = b"media-library/tree-v1\0"
_REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

__all__ = [
    "FILE_ALGO",
    "FULL_READ_LIMIT_BYTES",
    "SAMPLE_BYTES",
    "TREE_ALGO",
    "Fingerprint",
    "FingerprintError",
    "fingerprint_directory",
    "fingerprint_file",
    "fingerprint_path",
]


class FingerprintError(RuntimeError):
    """A file or directory could not be fingerprinted."""


@dataclass(frozen=True, slots=True)
class Fingerprint:
    """Result of a file or directory fingerprint.

    ``file_count`` is 1 for a single file and the number of regular files for a
    directory; ``total_bytes`` is that file's size or the sum of file sizes.
    """

    algo: str
    value: str
    file_count: int
    total_bytes: int


def _path_text(path: str | os.PathLike[str]) -> str:
    raw = os.fspath(path)
    return raw if isinstance(raw, str) else os.fsdecode(raw)


def _io_path(path: str | os.PathLike[str]) -> str:
    """Return the path used for OS calls, with Windows' extended-length prefix.

    On Windows the ``\\\\?\\`` prefix lifts the legacy 260-character limit and
    keeps the OS from rewriting the name. The path is made absolute so a changed
    working directory cannot affect later calls, but it is never resolved, so
    link components are preserved.
    """
    text = _path_text(path)
    if os.name != "nt":
        return text
    if text.startswith("\\\\?\\"):
        return text
    absolute_with_root = os.path.isabs(text) and bool(os.path.splitdrive(text)[0])
    normalized = os.path.normpath(text) if absolute_with_root else os.path.abspath(text)
    if normalized.startswith("\\\\?\\"):
        return normalized
    if normalized.startswith("\\\\"):
        return "\\\\?\\UNC\\" + normalized[2:]
    return "\\\\?\\" + normalized


def _is_link_or_reparse(info: os.stat_result) -> bool:
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT_ATTRIBUTE)


def _lstat_without_links(io_path: str, display: str, noun: str) -> os.stat_result:
    try:
        info = os.lstat(io_path)
    except OSError as exc:
        raise FingerprintError(f"Cannot access {noun}: {display}") from exc
    if _is_link_or_reparse(info):
        raise FingerprintError(f"Refusing to follow a symlink or reparse point: {display}")
    return info


def _join_display(root: str, relative: str) -> str:
    if not relative:
        return root
    return os.path.join(root, *relative.split("/"))


def _new_hasher(domain: bytes):
    hasher = hashlib.blake2b(digest_size=_DIGEST_SIZE)
    hasher.update(domain)
    return hasher


def _open_binary(path: str) -> BinaryIO:
    """Open read-only and unbuffered, so reads map one-to-one to file offsets."""
    return open(path, "rb", buffering=0)


def _hash_count(handle: BinaryIO, count: int, hasher, display: str) -> None:
    remaining = count
    while remaining > 0:
        chunk = handle.read(min(remaining, _READ_CHUNK_BYTES))
        if not chunk:
            raise FingerprintError(f"File changed while reading: {display}")
        hasher.update(chunk)
        remaining -= len(chunk)


def fingerprint_file(path: str | os.PathLike[str]) -> Fingerprint:
    """Fingerprint one regular file without modifying it.

    Raises :class:`FingerprintError` when the path is missing, is not a regular
    file, is a symlink/reparse point, or cannot be read.
    """
    display = _path_text(path)
    io_path = _io_path(path)
    info = _lstat_without_links(io_path, display, "file")
    if not stat.S_ISREG(info.st_mode):
        raise FingerprintError(f"Not a regular file: {display}")
    size = info.st_size

    hasher = _new_hasher(_FILE_DOMAIN)
    hasher.update(str(size).encode("ascii"))
    hasher.update(b"\0")
    try:
        handle = _open_binary(io_path)
    except OSError as exc:
        raise FingerprintError(f"Cannot open file: {display}") from exc
    try:
        with handle:
            if size <= FULL_READ_LIMIT_BYTES:
                hasher.update(b"full\0")
                _hash_count(handle, size, hasher, display)
            else:
                hasher.update(b"sample\0")
                middle = (size - SAMPLE_BYTES) // 2
                for offset in (0, middle, size - SAMPLE_BYTES):
                    handle.seek(offset)
                    _hash_count(handle, SAMPLE_BYTES, hasher, display)
    except OSError as exc:
        raise FingerprintError(f"Cannot read file: {display}") from exc
    return Fingerprint(
        algo=FILE_ALGO,
        value=hasher.hexdigest(),
        file_count=1,
        total_bytes=size,
    )


def fingerprint_directory(path: str | os.PathLike[str]) -> Fingerprint:
    """Fingerprint all regular files below one directory by manifest.

    Only relative paths and sizes are hashed; file contents are not read. Links
    and other reparse points inside the tree are skipped. A symlink or reparse
    point passed as ``path`` raises :class:`FingerprintError`.
    """
    display = _path_text(path)
    io_root = _io_path(path)
    info = _lstat_without_links(io_root, display, "directory")
    if not stat.S_ISDIR(info.st_mode):
        raise FingerprintError(f"Not a directory: {display}")

    entries: list[tuple[str, int]] = []
    pending: list[tuple[str, str]] = [(io_root, "")]
    while pending:
        io_directory, relative_directory = pending.pop()
        location = _join_display(display, relative_directory)
        try:
            with os.scandir(io_directory) as iterator:
                for entry in iterator:
                    relative = (
                        f"{relative_directory}/{entry.name}" if relative_directory else entry.name
                    )
                    try:
                        child = entry.stat(follow_symlinks=False)
                    except OSError as exc:
                        raise FingerprintError(
                            f"Cannot inspect path: {_join_display(display, relative)}"
                        ) from exc
                    if _is_link_or_reparse(child):
                        continue
                    if stat.S_ISDIR(child.st_mode):
                        pending.append((entry.path, relative))
                    elif stat.S_ISREG(child.st_mode):
                        entries.append((relative, child.st_size))
        except OSError as exc:
            raise FingerprintError(f"Cannot read directory: {location}") from exc

    entries.sort(key=lambda item: item[0])
    hasher = _new_hasher(_TREE_DOMAIN)
    total_bytes = 0
    for relative, size in entries:
        encoded = relative.encode("utf-8", "surrogatepass")
        hasher.update(len(encoded).to_bytes(8, "little"))
        hasher.update(encoded)
        hasher.update(size.to_bytes(8, "little"))
        total_bytes += size
    return Fingerprint(
        algo=TREE_ALGO,
        value=hasher.hexdigest(),
        file_count=len(entries),
        total_bytes=total_bytes,
    )


def fingerprint_path(path: str | os.PathLike[str]) -> Fingerprint:
    """Fingerprint ``path``, dispatching on whether it is a file or directory."""
    display = _path_text(path)
    info = _lstat_without_links(_io_path(path), display, "path")
    if stat.S_ISDIR(info.st_mode):
        return fingerprint_directory(path)
    if stat.S_ISREG(info.st_mode):
        return fingerprint_file(path)
    raise FingerprintError(f"Unsupported path type (not a file or directory): {display}")
