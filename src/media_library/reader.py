"""Read local books and comics and remember per-book reading positions.

Format loaders live in ``reader_models`` / ``reader_epub`` / ``reader_docx`` /
``reader_comic``; reading positions live in ``reader_positions``. Everything is
re-exported here so callers keep importing from ``media_library.reader``.

Supported formats (no third-party dependencies beyond the standard library):

* ``.txt`` - decoded with ``utf-8-sig`` / ``gb18030`` / ``utf-16``.
* ``.epub`` - ``META-INF/container.xml`` -> OPF manifest/spine -> XHTML text,
  plus a table of contents parsed from the EPUB 3 nav document or the EPUB 2
  NCX (falling back to chapter headings).
* ``.docx`` - ``word/document.xml`` parsed with the standard library into
  chapters / a table of contents (headings, paragraphs, lists and table text;
  no fonts, images, comments, revisions or macros).
* ``.cbz`` / ``.zip`` - image-only comic archives; pages are naturally sorted.
* ``.pdf`` - read-only display through QtPdf in the UI (no text extraction).

``.cbr`` / ``.rar`` / ``.doc`` / ``.odt`` are intentionally not supported.  The reading position
store lives in the ``reading_positions`` table (schema v21).  Every row keeps
a normalised absolute-path key so files opened outside the library still work;
rows saved from a library item also carry ``item_id`` and the book path
relative to that item, so a relocated library root keeps its positions.
"""

from __future__ import annotations

import heapq
import os
import posixpath
import stat
from dataclasses import dataclass
from pathlib import Path

from .filesystem import directory_stat, entry_stat, regular_file_stat
from .library import LibraryItem
from .media_files import natural_sort_key
from .reader_comic import _COMIC_HEADER_PROBE_BYTES as _COMIC_HEADER_PROBE_BYTES
from .reader_comic import MAX_COMIC_ENTRIES as MAX_COMIC_ENTRIES
from .reader_comic import MAX_COMIC_PAGES as MAX_COMIC_PAGES
from .reader_comic import MAX_COMIC_PROBE_PAGES as MAX_COMIC_PROBE_PAGES
from .reader_comic import MAX_COMIC_PROBE_TOTAL_BYTES as MAX_COMIC_PROBE_TOTAL_BYTES
from .reader_comic import MAX_COMIC_TOTAL_UNCOMPRESSED_BYTES as MAX_COMIC_TOTAL_UNCOMPRESSED_BYTES
from .reader_comic import ComicArchiveLimits as ComicArchiveLimits
from .reader_comic import ComicProbeResult as ComicProbeResult
from .reader_comic import _comic_page_names as _comic_page_names
from .reader_comic import _probe_image_size as _probe_image_size
from .reader_comic import (
    load_comic,
)
from .reader_comic import probe_comic_page_sizes as probe_comic_page_sizes
from .reader_comic import probe_comic_page_sizes_bounded as probe_comic_page_sizes_bounded
from .reader_comic import read_comic_page as read_comic_page
from .reader_docx import _docx_attr as _docx_attr
from .reader_docx import _docx_blocks as _docx_blocks
from .reader_docx import _docx_has_list as _docx_has_list
from .reader_docx import _docx_heading_level as _docx_heading_level
from .reader_docx import _docx_paragraph_text as _docx_paragraph_text
from .reader_docx import _docx_table_text as _docx_table_text
from .reader_docx import _validate_docx_archive as _validate_docx_archive
from .reader_docx import (
    load_docx,
)
from .reader_epub import _MAX_TOC_LEVEL as _MAX_TOC_LEVEL
from .reader_epub import MAX_TOC_ENTRIES as MAX_TOC_ENTRIES
from .reader_epub import _clean_toc_title as _clean_toc_title
from .reader_epub import _nav_toc_entries as _nav_toc_entries
from .reader_epub import _NavFrame as _NavFrame
from .reader_epub import _NavTocParser as _NavTocParser
from .reader_epub import _ncx_toc_entries as _ncx_toc_entries
from .reader_epub import _parse_epub_toc as _parse_epub_toc
from .reader_epub import _parse_opf as _parse_opf
from .reader_epub import _read_toc_member as _read_toc_member
from .reader_epub import _resolve_toc_target as _resolve_toc_target
from .reader_epub import _target_for_href as _target_for_href
from .reader_epub import (
    load_epub,
)
from .reader_models import _BLOCK_TAGS as _BLOCK_TAGS
from .reader_models import _HEADING_TAGS as _HEADING_TAGS
from .reader_models import _MAX_COMIC_PAGE_BYTES as _MAX_COMIC_PAGE_BYTES
from .reader_models import _MAX_DOCX_ENTRIES as _MAX_DOCX_ENTRIES
from .reader_models import _MAX_DOCX_TEXT_CHARS as _MAX_DOCX_TEXT_CHARS
from .reader_models import _MAX_DOCX_TOTAL_UNCOMPRESSED as _MAX_DOCX_TOTAL_UNCOMPRESSED
from .reader_models import _MAX_DOCX_XML_BYTES as _MAX_DOCX_XML_BYTES
from .reader_models import _MAX_EPUB_CHAPTER_BYTES as _MAX_EPUB_CHAPTER_BYTES
from .reader_models import _MAX_EPUB_XML_BYTES as _MAX_EPUB_XML_BYTES
from .reader_models import _SKIP_TAGS as _SKIP_TAGS
from .reader_models import (
    COMIC_EXTENSIONS,
    READER_EXTENSIONS,
    BookContent,
    ReaderError,
    load_txt,
)
from .reader_models import COMIC_IMAGE_EXTENSIONS as COMIC_IMAGE_EXTENSIONS
from .reader_models import DOCX_EXTENSIONS as DOCX_EXTENSIONS
from .reader_models import EPUB_EXTENSIONS as EPUB_EXTENSIONS
from .reader_models import MAX_TXT_BYTES as MAX_TXT_BYTES
from .reader_models import PDF_EXTENSIONS as PDF_EXTENSIONS
from .reader_models import TEXT_ENCODINGS as TEXT_ENCODINGS
from .reader_models import TXT_EXTENSIONS as TXT_EXTENSIONS
from .reader_models import BookChapter as BookChapter
from .reader_models import TocEntry as TocEntry
from .reader_models import _decode_markup as _decode_markup
from .reader_models import _extract_xhtml as _extract_xhtml
from .reader_models import _find_member as _find_member
from .reader_models import _HtmlTextExtractor as _HtmlTextExtractor
from .reader_models import _local_name as _local_name
from .reader_models import _member_names as _member_names
from .reader_models import _normalise_extracted_text as _normalise_extracted_text
from .reader_models import _read_archive_member as _read_archive_member
from .reader_models import _read_container_rootfile as _read_container_rootfile
from .reader_models import decode_text as decode_text
from .reader_models import logger as logger
from .reader_positions import ReadingPosition as ReadingPosition
from .reader_positions import ReadingPositions as ReadingPositions
from .reader_positions import _position_from_row as _position_from_row
from .reader_positions import _validate_position as _validate_position
from .reader_positions import comic_locator as comic_locator
from .reader_positions import find_reading_position as find_reading_position
from .reader_positions import locate_in_book as locate_in_book
from .reader_positions import normalize_reading_path as normalize_reading_path
from .reader_positions import pdf_locator as pdf_locator
from .reader_positions import save_reading_position as save_reading_position
from .reader_positions import text_locator as text_locator


def load_book(path: Path | str) -> BookContent:
    """Parse a book or comic chosen by file extension."""
    target = Path(path)
    extension = target.suffix.lower().lstrip(".")
    if extension == "txt":
        return load_txt(target)
    if extension == "epub":
        return load_epub(target)
    if extension == "docx":
        return load_docx(target)
    if extension in COMIC_EXTENSIONS:
        return load_comic(target)
    raise ReaderError(f"不支持的阅读格式：{target.suffix or '（无扩展名）'}")


# --------------------------------------------------------------------- library items


@dataclass(frozen=True, slots=True)
class ReadableFile:
    """One book/comic file reachable from a library item.

    ``relative_path`` is the book's path relative to the item: the file name
    for a book file item, or the path inside the folder for a folder item.
    """

    path: Path
    relative_path: str


def discover_readable_files(item: LibraryItem, *, limit: int | None = None) -> list[ReadableFile]:
    """List the readable book files of one library item in natural order.

    A book file item yields itself. A folder item yields its nested readable
    files; games folders are skipped so a stray ``readme.txt`` inside a game
    is not treated as a book. Missing or offline items yield nothing.

    ``limit`` stops the walk as soon as that many files were found, which
    lets the detail panel answer "can this item be read?" without indexing a
    large folder.
    """
    if item.availability != "available":
        return []
    root = Path(item.full_path)
    if item.kind == "folder":
        if item.category == "games" or directory_stat(root) is None:
            return []
        cap = None if limit is None else max(1, int(limit))
        found: list[ReadableFile] = []
        heap: list[tuple[tuple[tuple[int, int | str], ...], int, int, str, Path, bool]] = []
        sequence = 0

        def add_directory(directory: Path, prefix: str) -> None:
            nonlocal sequence
            try:
                with os.scandir(directory) as iterator:
                    entries = list(iterator)
            except OSError:
                return
            for entry in entries:
                name = entry.name
                if name.startswith(".") or name == "__MACOSX":
                    continue
                relative = f"{prefix}/{name}" if prefix else name
                info = entry_stat(entry)
                if info is None:
                    continue
                is_dir = stat.S_ISDIR(info.st_mode)
                if not is_dir and not stat.S_ISREG(info.st_mode):
                    continue
                extension = posixpath.splitext(name)[1].lower().lstrip(".")
                if not is_dir and extension not in READER_EXTENSIONS:
                    continue
                sequence += 1
                # Directories pop before files on an exact key tie so their
                # children are queued before the natural-order frontier moves on.
                heapq.heappush(
                    heap,
                    (
                        natural_sort_key(relative),
                        0 if is_dir else 1,
                        sequence,
                        relative,
                        Path(directory) / name,
                        is_dir,
                    ),
                )

        add_directory(root, "")
        while heap and (cap is None or len(found) < cap):
            _key, _kind, _order, relative, path, is_dir = heapq.heappop(heap)
            if is_dir:
                add_directory(path, relative)
            else:
                found.append(ReadableFile(path=path, relative_path=relative))
        return found
    if item.kind in READER_EXTENSIONS and regular_file_stat(root) is not None:
        return [ReadableFile(path=root, relative_path=item.name)]
    return []


# --------------------------------------------------------------------- positions
