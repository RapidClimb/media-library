"""Comic archive (CBZ/ZIP) loading and image header probing."""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Sequence
from pathlib import Path

from .media_files import natural_sort_key
from .reader_models import (
    _MAX_COMIC_PAGE_BYTES,
    COMIC_IMAGE_EXTENSIONS,
    BookContent,
    ReaderError,
    _read_archive_member,
)


def _comic_page_names(archive: zipfile.ZipFile) -> list[str]:
    pages: list[str] = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/")
        parts = name.split("/")
        if any(part == "__MACOSX" or part.startswith(".") for part in parts if part):
            continue
        extension = posixpath.splitext(name)[1].lower().lstrip(".")
        if extension in COMIC_IMAGE_EXTENSIONS:
            pages.append(info.filename)
    pages.sort(key=natural_sort_key)
    return pages


def load_comic(path: Path | str) -> BookContent:
    """List the naturally sorted image pages of a CBZ/ZIP archive."""
    target = Path(path)
    try:
        with zipfile.ZipFile(target) as archive:
            pages = tuple(_comic_page_names(archive))
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ReaderError(f"无法打开漫画压缩包：{exc}") from exc
    if not pages:
        raise ReaderError("漫画压缩包中没有图片页")
    return BookContent(path=target, kind="comic", title=target.stem, pages=pages)


def read_comic_page(path: Path | str, page: str) -> bytes:
    """Read one comic page (an archive member name from ``BookContent.pages``)."""
    target = Path(path)
    try:
        with zipfile.ZipFile(target) as archive:
            return _read_archive_member(
                archive, page, limit=_MAX_COMIC_PAGE_BYTES, label=f"漫画页面 {page}"
            )
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ReaderError(f"无法读取漫画页面 {page}：{exc}") from exc


_COMIC_HEADER_PROBE_BYTES = 262_144


def _probe_image_size(data: bytes) -> tuple[int, int] | None:
    from io import BytesIO

    from .image_decode import open_image_bounded

    try:
        with open_image_bounded(BytesIO(data)) as image:
            width, height = image.size
    except Exception:  # corrupt/unsupported or oversized pages stay unknown
        return None
    if width <= 0 or height <= 0:
        return None
    return int(width), int(height)


def probe_comic_page_sizes(
    path: Path | str, pages: Sequence[str]
) -> tuple[tuple[int, int] | None, ...]:
    """Read image dimensions for spread planning without decoding every page.

    The first 256 KiB of each zip member are enough for PNG/GIF/WebP and most
    JPEG headers; unknown or corrupt members yield ``None`` and the reader
    falls back to treating them as regular portrait pages.
    """
    target = Path(path)
    result: list[tuple[int, int] | None] = []
    try:
        with zipfile.ZipFile(target) as archive:
            for page in pages:
                size: tuple[int, int] | None = None
                try:
                    info = archive.getinfo(page)
                    if info.file_size <= _MAX_COMIC_PAGE_BYTES:
                        with archive.open(info) as handle:
                            prefix = handle.read(_COMIC_HEADER_PROBE_BYTES)
                        size = _probe_image_size(prefix)
                        if size is None:
                            data = _read_archive_member(
                                archive,
                                page,
                                limit=_MAX_COMIC_PAGE_BYTES,
                                label=f"漫画页面 {page}",
                            )
                            size = _probe_image_size(data)
                except KeyError, zipfile.BadZipFile, OSError, RuntimeError, ReaderError:
                    size = None
                result.append(size)
    except zipfile.BadZipFile, OSError, RuntimeError:
        return tuple(None for _ in pages)
    return tuple(result)


# --------------------------------------------------------------------- dispatch
