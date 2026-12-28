"""Comic archive (CBZ/ZIP) loading and image header probing."""

from __future__ import annotations

import posixpath
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .media_files import natural_sort_key
from .reader_models import (
    _MAX_COMIC_PAGE_BYTES,
    COMIC_IMAGE_EXTENSIONS,
    BookContent,
    ReaderError,
    _read_archive_member,
)

MAX_COMIC_ENTRIES = 4_096
MAX_COMIC_PAGES = 4_096
MAX_COMIC_TOTAL_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_COMIC_PROBE_PAGES = 1_024
MAX_COMIC_PROBE_TOTAL_BYTES = 64 * 1024 * 1024
_COMIC_HEADER_PROBE_BYTES = 262_144


@dataclass(frozen=True, slots=True)
class ComicArchiveLimits:
    """Bounds for loading, probing, and reading CBZ/ZIP comic archives.

    The probe limits cap cumulative header reads across a whole archive so a
    compact archive full of large, unrecognizable entries cannot amplify into
    hundreds of megabytes of decompression.  Reaching a limit leaves the
    remaining pages with unknown dimensions instead of failing the reader.
    """

    max_entries: int = MAX_COMIC_ENTRIES
    max_pages: int = MAX_COMIC_PAGES
    max_page_bytes: int = _MAX_COMIC_PAGE_BYTES
    max_total_uncompressed_bytes: int = MAX_COMIC_TOTAL_UNCOMPRESSED_BYTES
    max_probe_pages: int = MAX_COMIC_PROBE_PAGES
    max_probe_total_bytes: int = MAX_COMIC_PROBE_TOTAL_BYTES
    max_probe_header_bytes: int = _COMIC_HEADER_PROBE_BYTES


@dataclass(frozen=True, slots=True)
class ComicProbeResult:
    """Header-probing outcome plus budget counters for callers and workers."""

    sizes: tuple[tuple[int, int] | None, ...]
    pages_probed: int = 0
    bytes_read: int = 0
    budget_exhausted: bool = False


def _resolved_limits(limits: ComicArchiveLimits | None) -> ComicArchiveLimits:
    if limits is not None:
        return limits
    return ComicArchiveLimits(
        max_entries=MAX_COMIC_ENTRIES,
        max_pages=MAX_COMIC_PAGES,
        max_page_bytes=_MAX_COMIC_PAGE_BYTES,
        max_total_uncompressed_bytes=MAX_COMIC_TOTAL_UNCOMPRESSED_BYTES,
        max_probe_pages=MAX_COMIC_PROBE_PAGES,
        max_probe_total_bytes=MAX_COMIC_PROBE_TOTAL_BYTES,
        max_probe_header_bytes=_COMIC_HEADER_PROBE_BYTES,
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


def _validate_comic_archive(archive: zipfile.ZipFile, limits: ComicArchiveLimits) -> None:
    infos = archive.infolist()
    if len(infos) > max(0, limits.max_entries):
        raise ReaderError("漫画压缩包条目过多，已拒绝读取")
    total = 0
    for info in infos:
        if info.flag_bits & 0x1:
            raise ReaderError("漫画压缩包已加密，无法打开")
        if info.file_size > limits.max_total_uncompressed_bytes:
            raise ReaderError("漫画压缩包解压后总大小超过了安全读取上限")
        total += info.file_size
        if total > limits.max_total_uncompressed_bytes:
            raise ReaderError("漫画压缩包解压后总大小超过了安全读取上限")


def load_comic(path: Path | str, *, limits: ComicArchiveLimits | None = None) -> BookContent:
    """List the naturally sorted image pages of a CBZ/ZIP archive."""
    target = Path(path)
    resolved_limits = _resolved_limits(limits)
    try:
        with zipfile.ZipFile(target) as archive:
            _validate_comic_archive(archive, resolved_limits)
            pages = tuple(_comic_page_names(archive))
    except (
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
        ValueError,
        EOFError,
        zlib.error,
    ) as exc:
        raise ReaderError(f"无法打开漫画压缩包：{exc}") from exc
    if not pages:
        raise ReaderError("漫画压缩包中没有图片页")
    if len(pages) > max(0, resolved_limits.max_pages):
        raise ReaderError("漫画压缩包图片页过多，已拒绝读取")
    return BookContent(path=target, kind="comic", title=target.stem, pages=pages)


def read_comic_page(
    path: Path | str, page: str, *, limits: ComicArchiveLimits | None = None
) -> bytes:
    """Read one comic page (an archive member name from ``BookContent.pages``)."""
    target = Path(path)
    resolved_limits = _resolved_limits(limits)
    try:
        with zipfile.ZipFile(target) as archive:
            return _read_archive_member(
                archive,
                page,
                limit=resolved_limits.max_page_bytes,
                label=f"漫画页面 {page}",
            )
    except ReaderError:
        raise
    except (
        KeyError,
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
        ValueError,
        EOFError,
        zlib.error,
    ) as exc:
        raise ReaderError(f"无法读取漫画页面 {page}：{exc}") from exc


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


def probe_comic_page_sizes_bounded(
    path: Path | str,
    pages: Sequence[str],
    *,
    limits: ComicArchiveLimits | None = None,
) -> ComicProbeResult:
    """Probe page headers under cumulative page and byte budgets.

    Only the first 256 KiB of each zip member are read; a failed prefix probe
    is reported as unknown instead of falling back to a full member read.
    Malformed members and decoding errors fail that page only, while hitting
    either budget marks all remaining pages unknown without aborting the book.
    """
    target = Path(path)
    resolved_limits = _resolved_limits(limits)
    page_list = tuple(pages)
    result: list[tuple[int, int] | None] = [None] * len(page_list)
    pages_probed = 0
    bytes_read = 0
    budget_exhausted = False
    max_pages = max(0, resolved_limits.max_probe_pages)
    max_bytes = max(0, resolved_limits.max_probe_total_bytes)
    max_header = max(0, resolved_limits.max_probe_header_bytes)
    try:
        with zipfile.ZipFile(target) as archive:
            for index, page in enumerate(page_list):
                if pages_probed >= max_pages or bytes_read >= max_bytes:
                    budget_exhausted = True
                    continue
                try:
                    info = archive.getinfo(page)
                except KeyError:
                    continue
                pages_probed += 1
                if info.file_size > resolved_limits.max_page_bytes:
                    continue
                remaining = max_bytes - bytes_read
                requested = min(max_header, remaining, info.file_size)
                if requested <= 0:
                    continue
                truncated = requested < min(max_header, info.file_size)
                try:
                    with archive.open(info) as handle:
                        prefix = handle.read(requested)
                except (
                    KeyError,
                    zipfile.BadZipFile,
                    OSError,
                    RuntimeError,
                    NotImplementedError,
                    ValueError,
                    EOFError,
                    zlib.error,
                    ReaderError,
                ):
                    bytes_read += requested
                    if truncated:
                        budget_exhausted = True
                    continue
                bytes_read += len(prefix)
                if truncated:
                    budget_exhausted = True
                if not prefix:
                    continue
                result[index] = _probe_image_size(prefix)
    except (
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
        ValueError,
        EOFError,
        zlib.error,
    ):
        return ComicProbeResult(
            sizes=tuple(None for _ in page_list),
            pages_probed=pages_probed,
            bytes_read=bytes_read,
            budget_exhausted=budget_exhausted,
        )
    return ComicProbeResult(
        sizes=tuple(result),
        pages_probed=pages_probed,
        bytes_read=bytes_read,
        budget_exhausted=budget_exhausted,
    )


def probe_comic_page_sizes(
    path: Path | str,
    pages: Sequence[str],
    *,
    limits: ComicArchiveLimits | None = None,
) -> tuple[tuple[int, int] | None, ...]:
    """Read image dimensions for spread planning without decoding every page.

    The first 256 KiB of each zip member are enough for PNG/GIF/WebP and most
    JPEG headers; unknown or corrupt members yield ``None`` and the reader
    falls back to treating them as regular portrait pages.  Cumulative probe
    page and byte budgets are enforced by :func:`probe_comic_page_sizes_bounded`.
    """
    return probe_comic_page_sizes_bounded(path, pages, limits=limits).sizes


# --------------------------------------------------------------------- dispatch
