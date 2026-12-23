"""Read local books and comics and remember per-book reading positions.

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
import json
import logging
import math
import os
import posixpath
import re
import sqlite3
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .database import Database
from .library import LibraryItem
from .media_files import natural_sort_key
from .text_sources import normalize_text

logger = logging.getLogger(__name__)

# ``utf-8-sig`` also accepts plain UTF-8 (and strips a BOM), so no separate
# ``utf-8`` entry is needed.
TEXT_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "gb18030", "utf-16")
TXT_EXTENSIONS = frozenset({"txt"})
EPUB_EXTENSIONS = frozenset({"epub"})
DOCX_EXTENSIONS = frozenset({"docx"})
COMIC_EXTENSIONS = frozenset({"cbz", "zip"})
PDF_EXTENSIONS = frozenset({"pdf"})
READER_EXTENSIONS = (
    TXT_EXTENSIONS | EPUB_EXTENSIONS | DOCX_EXTENSIONS | COMIC_EXTENSIONS | PDF_EXTENSIONS
)
COMIC_IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff"})

_SKIP_TAGS = frozenset({"script", "style"})
_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})


MAX_TXT_BYTES = 64 * 1024 * 1024
_MAX_EPUB_XML_BYTES = 2 * 1024 * 1024
_MAX_EPUB_CHAPTER_BYTES = 16 * 1024 * 1024
_MAX_DOCX_ENTRIES = 2048
_MAX_DOCX_TOTAL_UNCOMPRESSED = 128 * 1024 * 1024
_MAX_DOCX_XML_BYTES = 32 * 1024 * 1024
_MAX_DOCX_TEXT_CHARS = 2_000_000
_MAX_COMIC_PAGE_BYTES = 64 * 1024 * 1024


class ReaderError(Exception):
    """Raised when a book or comic archive cannot be opened or parsed."""


@dataclass(frozen=True, slots=True)
class BookChapter:
    """One readable chapter (a TXT file has a single untitled chapter)."""

    title: str
    text: str


@dataclass(frozen=True, slots=True)
class TocEntry:
    """One table-of-contents entry pointing at a spine chapter."""

    title: str
    chapter: int
    level: int = 0


@dataclass(frozen=True, slots=True)
class BookContent:
    """Parsed book metadata; ``chapters`` for text, ``pages`` for comics."""

    path: Path
    kind: str  # "txt" | "epub" | "docx" | "comic" | "pdf"
    title: str
    chapters: tuple[BookChapter, ...] = ()
    pages: tuple[str, ...] = ()
    toc: tuple[TocEntry, ...] = ()

    @property
    def text(self) -> str:
        """All chapters joined, mostly for previews and tests."""
        return "\n\n".join(chapter.text for chapter in self.chapters)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def is_comic(self) -> bool:
        return self.kind == "comic"

    @property
    def is_empty(self) -> bool:
        if self.kind == "comic":
            return not self.pages
        return not any(chapter.text.strip() for chapter in self.chapters)

    @property
    def total_chars(self) -> int:
        return sum(len(chapter.text) for chapter in self.chapters)


# --------------------------------------------------------------------- TXT


def decode_text(data: bytes, encodings: Sequence[str] = TEXT_ENCODINGS) -> str:
    """Decode text bytes, trying the configured encodings in order.

    A UTF-16 byte-order mark takes priority over the default order, because
    ``gb18030`` happily decodes almost any byte sequence into mojibake.  Line
    endings are normalised to ``\\n`` and a leading BOM is removed.
    """
    if not data:
        return ""
    candidates = list(encodings)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) and "utf-16" in candidates:
        candidates.remove("utf-16")
        candidates.insert(0, "utf-16")
    for encoding in candidates:
        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    tried = ", ".join(encodings)
    raise ReaderError(f"无法识别文本编码（已尝试 {tried}）")


def load_txt(path: Path | str) -> BookContent:
    """Load a plain-text book; an empty file yields an empty chapter."""
    target = Path(path)
    try:
        with target.open("rb") as handle:
            data = handle.read(MAX_TXT_BYTES + 1)
    except OSError as exc:
        raise ReaderError(f"无法读取文本文件：{exc}") from exc
    if len(data) > MAX_TXT_BYTES:
        raise ReaderError("文本文件超过了安全读取上限")
    text = decode_text(data)
    return BookContent(
        path=target,
        kind="txt",
        title=target.stem,
        chapters=(BookChapter(title="", text=text),),
    )


# --------------------------------------------------------------------- EPUB


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def _normalise_extracted_text(raw: str) -> str:
    raw = raw.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in raw.split("\n")]
    return "\n\n".join(line for line in lines if line)


class _HtmlTextExtractor(HTMLParser):
    """Fallback stripper for XHTML that is not well-formed XML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.heading = ""
        self.title = ""
        self._skip: list[str] = []
        self._heading: str | None = None
        self._heading_text: list[str] = []
        self._in_title = False
        self._title_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        name = tag.lower()
        if name == "title" and not self.title and not self._in_title:
            self._in_title = True
            self._title_text = []
        if name in _SKIP_TAGS:
            self._skip.append(name)
            return
        if self._skip:
            return
        if name in _BLOCK_TAGS:
            self.parts.append("\n")
        if name in _HEADING_TAGS and not self.heading and self._heading is None:
            self._heading = name
            self._heading_text = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        name = tag.lower()
        if name in _SKIP_TAGS or self._skip:
            return
        if name in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name == "title" and self._in_title:
            self.title = " ".join("".join(self._title_text).split())
            self._in_title = False
        if name in _SKIP_TAGS:
            if name in self._skip:
                while self._skip and self._skip.pop() != name:
                    continue
            return
        if self._skip:
            return
        if name in _BLOCK_TAGS:
            self.parts.append("\n")
        if self._heading == name:
            text = " ".join("".join(self._heading_text).split())
            if text and not self.heading:
                self.heading = text[:120]
            self._heading = None
            self._heading_text = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_text.append(data)
            return
        if self._skip:
            return
        self.parts.append(data)
        if self._heading is not None:
            self._heading_text.append(data)


def _decode_markup(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def _extract_xhtml(data: bytes) -> tuple[str, str]:
    """Return ``(chapter_title, plain_text)`` for one XHTML content document."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        parser = _HtmlTextExtractor()
        try:
            parser.feed(_decode_markup(data))
            parser.close()
        except Exception as exc:  # the parser can trip over truly broken markup
            raise ReaderError(f"无法解析 EPUB 章节内容：{exc}") from exc
        heading = parser.heading or parser.title
        return heading, _normalise_extracted_text("".join(parser.parts))

    parts: list[str] = []
    heading = ""
    title = ""

    def walk(element: ET.Element) -> None:
        nonlocal heading, title
        name = _local_name(element.tag)
        if name == "title":
            if not title:
                title = " ".join("".join(element.itertext()).split())
            return
        if name in _SKIP_TAGS:
            return
        if name in _HEADING_TAGS and not heading:
            text = " ".join("".join(element.itertext()).split())
            if text:
                heading = text[:120]
        is_block = name in _BLOCK_TAGS
        if is_block:
            parts.append("\n")
        if element.text:
            parts.append(element.text)
        for child in element:
            walk(child)
            if child.tail:
                parts.append(child.tail)
        if is_block:
            parts.append("\n")

    walk(root)
    return heading or title, _normalise_extracted_text("".join(parts))


def _member_names(archive: zipfile.ZipFile) -> dict[str, str]:
    """Map normalised archive paths to the exact member names (files only)."""
    names: dict[str, str] = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        normalised = posixpath.normpath(info.filename.replace("\\", "/")).lstrip("/")
        names.setdefault(normalised, info.filename)
    return names


def _find_member(names: dict[str, str], wanted: str) -> str | None:
    key = posixpath.normpath(unquote(wanted).replace("\\", "/")).lstrip("/")
    if key in names:
        return names[key]
    folded = key.casefold()
    for candidate, actual in names.items():
        if candidate.casefold() == folded:
            return actual
    return None


def _read_archive_member(archive: zipfile.ZipFile, member: str, *, limit: int, label: str) -> bytes:
    """Read one archive member with a cap checked before and during decompression."""
    try:
        info = archive.getinfo(member)
    except KeyError as exc:
        raise ReaderError(f"无法读取 {label}：{exc}") from exc
    if info.file_size > limit:
        raise ReaderError(f"{label}超过了安全读取上限")
    try:
        with archive.open(member) as handle:
            data = handle.read(limit + 1)
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ReaderError(f"无法读取 {label}：{exc}") from exc
    if len(data) > limit:
        raise ReaderError(f"{label}超过了安全读取上限")
    return data


def _read_container_rootfile(archive: zipfile.ZipFile, names: dict[str, str]) -> str:
    container = _find_member(names, "META-INF/container.xml")
    if container is None:
        raise ReaderError("EPUB 缺少 META-INF/container.xml")
    data = _read_archive_member(
        archive, container, limit=_MAX_EPUB_XML_BYTES, label="EPUB 的 container.xml"
    )
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ReaderError(f"无法读取 EPUB 的 container.xml：{exc}") from exc
    rootfiles = [element for element in root.iter() if _local_name(element.tag) == "rootfile"]
    if not rootfiles:
        raise ReaderError("EPUB 的 container.xml 没有声明 rootfile")
    chosen = next(
        (
            element
            for element in rootfiles
            if (element.get("media-type") or "").strip().lower() == "application/oebps-package+xml"
        ),
        rootfiles[0],
    )
    full_path = (chosen.get("full-path") or "").strip()
    if not full_path:
        raise ReaderError("EPUB 的 rootfile 缺少 full-path")
    return full_path


MAX_TOC_ENTRIES = 500
_MAX_TOC_LEVEL = 4


def _clean_toc_title(raw: str) -> str:
    return " ".join(raw.split())[:200]


def _target_for_href(opf_dir: str, href: str) -> str:
    """Resolve a manifest/OPF href to a normalised archive path."""
    cleaned = unquote(href.split("#", 1)[0].split("?", 1)[0]).replace("\\", "/")
    return posixpath.normpath(posixpath.join(opf_dir, cleaned)).lstrip("/")


@dataclass
class _NavFrame:
    """Mutable state while HTMLParser walks one ``<nav>`` block."""

    toc: bool
    entries: list[tuple[str, str, int]] = field(default_factory=list)
    list_depth: int = 0
    link: str | None = None
    text: list[str] = field(default_factory=list)


class _NavTocParser(HTMLParser):
    """Collect anchor entries per ``<nav>`` block from an EPUB 3 nav document."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.navs: list[tuple[bool, list[tuple[str, str, int]]]] = []
        self._nav_stack: list[_NavFrame] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        attributes = {key.lower(): (value or "") for key, value in attrs}
        if name == "nav":
            nav_type = (attributes.get("epub:type") or attributes.get("type") or "").lower()
            self._nav_stack.append(_NavFrame(toc="toc" in nav_type.split()))
            return
        if not self._nav_stack:
            return
        current = self._nav_stack[-1]
        if name in {"ol", "ul"}:
            current.list_depth += 1
        elif name == "a":
            current.link = attributes.get("href", "")
            current.text = []
        elif name == "br" and current.link is not None:
            current.text.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "br":
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if not self._nav_stack:
            return
        name = tag.lower()
        current = self._nav_stack[-1]
        if name == "a":
            if current.link is not None:
                title = _clean_toc_title("".join(current.text))
                if title and current.link.strip():
                    level = max(0, current.list_depth - 1)
                    current.entries.append((current.link.strip(), title, level))
                current.link = None
                current.text = []
        elif name in {"ol", "ul"}:
            current.list_depth = max(0, current.list_depth - 1)
        elif name == "nav":
            finished = self._nav_stack.pop()
            self.navs.append((finished.toc, finished.entries))

    def handle_data(self, data: str) -> None:
        if self._nav_stack and self._nav_stack[-1].link is not None:
            self._nav_stack[-1].text.append(data)


def _resolve_toc_target(
    base_member: str, href: str, chapter_targets: Mapping[str, int]
) -> int | None:
    cleaned = (href or "").split("#", 1)[0].split("?", 1)[0].strip()
    if not cleaned:
        return None
    joined = posixpath.join(posixpath.dirname(base_member), unquote(cleaned).replace("\\", "/"))
    target = posixpath.normpath(joined).lstrip("/")
    if target.startswith(".."):
        return None
    return chapter_targets.get(target.casefold())


def _nav_toc_entries(
    data: bytes, base_member: str, chapter_targets: Mapping[str, int]
) -> list[TocEntry]:
    parser = _NavTocParser()
    try:
        parser.feed(_decode_markup(data))
        parser.close()
    except Exception:  # broken markup never breaks opening the book itself
        return []
    chosen = next((entries for is_toc, entries in parser.navs if is_toc and entries), None)
    if chosen is None:
        chosen = next((entries for _is_toc, entries in parser.navs if entries), [])
    result: list[TocEntry] = []
    for href, title, level in chosen:
        chapter = _resolve_toc_target(base_member, href, chapter_targets)
        if chapter is None:
            continue
        result.append(TocEntry(title=title, chapter=chapter, level=min(level, _MAX_TOC_LEVEL)))
        if len(result) >= MAX_TOC_ENTRIES:
            break
    return result


def _ncx_toc_entries(
    data: bytes, base_member: str, chapter_targets: Mapping[str, int]
) -> list[TocEntry]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    result: list[TocEntry] = []

    def navpoint_children(element: ET.Element) -> list[ET.Element]:
        return [child for child in element if _local_name(child.tag) == "navpoint"]

    # Iterative DFS keeps malformed deeply nested NCX files from hitting
    # Python's recursion limit.
    pending: list[tuple[ET.Element, int]] = []
    for root_child in reversed(list(root)):
        if _local_name(root_child.tag) == "navmap":
            pending.extend((child, 0) for child in reversed(navpoint_children(root_child)))
    max_depth = 64
    while pending and len(result) < MAX_TOC_ENTRIES:
        child, level = pending.pop()
        title = ""
        href = ""
        for part in child:
            local = _local_name(part.tag)
            if local == "navlabel" and not title:
                title = _clean_toc_title("".join(part.itertext()))
            elif local == "content" and not href:
                href = (part.get("src") or "").strip()
        if title and href:
            chapter = _resolve_toc_target(base_member, href, chapter_targets)
            if chapter is not None:
                result.append(
                    TocEntry(title=title, chapter=chapter, level=min(level, _MAX_TOC_LEVEL))
                )
        if level < max_depth:
            pending.extend((nested, level + 1) for nested in reversed(navpoint_children(child)))
    return result


def _read_toc_member(
    archive: zipfile.ZipFile, names: dict[str, str], opf_dir: str, href: str
) -> tuple[str, bytes] | None:
    target = _target_for_href(opf_dir, href)
    member = _find_member(names, target)
    if member is None:
        return None
    try:
        return target, _read_archive_member(
            archive, member, limit=_MAX_EPUB_XML_BYTES, label=f"EPUB 目录文件 {target}"
        )
    except ReaderError:
        return None


def _parse_epub_toc(
    archive: zipfile.ZipFile,
    names: dict[str, str],
    opf_dir: str,
    manifest: Mapping[str, tuple[str, str, str]],
    spine_toc: str,
    chapters: Sequence[BookChapter],
    chapter_targets: Mapping[str, int],
) -> list[TocEntry]:
    """EPUB 3 nav document first, then the EPUB 2 NCX, then chapter headings."""
    for href, _media_type, properties in manifest.values():
        if "nav" not in properties.split():
            continue
        loaded = _read_toc_member(archive, names, opf_dir, href)
        if loaded is None:
            continue
        member, data = loaded
        entries = _nav_toc_entries(data, member, chapter_targets)
        if entries:
            return entries
    ncx_candidates: list[str] = []
    if spine_toc and spine_toc in manifest:
        ncx_candidates.append(manifest[spine_toc][0])
    ncx_candidates.extend(
        href
        for href, media_type, _properties in manifest.values()
        if media_type == "application/x-dtbncx+xml" and href not in ncx_candidates
    )
    for href in ncx_candidates:
        loaded = _read_toc_member(archive, names, opf_dir, href)
        if loaded is None:
            continue
        member, data = loaded
        entries = _ncx_toc_entries(data, member, chapter_targets)
        if entries:
            return entries
    if len(chapters) > 1:
        fallback = [
            TocEntry(title=_clean_toc_title(chapter.title), chapter=index, level=0)
            for index, chapter in enumerate(chapters)
            if chapter.title.strip()
        ]
        if len(fallback) >= 2:
            return fallback[:MAX_TOC_ENTRIES]
    return []


def _parse_opf(
    archive: zipfile.ZipFile, names: dict[str, str], opf_path: str
) -> tuple[str, list[BookChapter], list[TocEntry]]:
    actual_opf = _find_member(names, opf_path)
    if actual_opf is None:
        raise ReaderError(f"EPUB 缺少包文档：{opf_path}")
    opf_data = _read_archive_member(
        archive, actual_opf, limit=_MAX_EPUB_XML_BYTES, label="EPUB 的 OPF"
    )
    try:
        root = ET.fromstring(opf_data)
    except ET.ParseError as exc:
        raise ReaderError(f"无法读取 EPUB 的 OPF：{exc}") from exc

    book_title = ""
    manifest: dict[str, tuple[str, str, str]] = {}
    spine: list[str] = []
    spine_toc = ""
    for element in root.iter():
        name = _local_name(element.tag)
        if name == "title" and not book_title:
            book_title = " ".join("".join(element.itertext()).split())
        elif name == "item":
            item_id = (element.get("id") or "").strip()
            item_href = (element.get("href") or "").strip()
            if item_id and item_href:
                manifest[item_id] = (
                    item_href,
                    (element.get("media-type") or "").strip().lower(),
                    (element.get("properties") or "").strip().lower(),
                )
        elif name == "itemref":
            idref = (element.get("idref") or "").strip()
            if idref:
                spine.append(idref)
        elif name == "spine":
            spine_toc = (element.get("toc") or "").strip()

    opf_dir = posixpath.dirname(actual_opf)
    chapters: list[BookChapter] = []
    chapter_targets: dict[str, int] = {}
    for idref in spine:
        entry = manifest.get(idref)
        if entry is None:
            raise ReaderError(f"EPUB 的 spine 引用了不存在的条目：{idref}")
        target = _target_for_href(opf_dir, entry[0])
        member = _find_member(names, target)
        if member is None:
            raise ReaderError(f"EPUB 缺少章节文件：{target}")
        data = _read_archive_member(
            archive, member, limit=_MAX_EPUB_CHAPTER_BYTES, label=f"EPUB 章节 {target}"
        )
        chapter_title, text = _extract_xhtml(data)
        if text.strip():
            chapter_targets[target.casefold()] = len(chapters)
            chapters.append(BookChapter(title=chapter_title, text=text))
    toc = _parse_epub_toc(archive, names, opf_dir, manifest, spine_toc, chapters, chapter_targets)
    return book_title, chapters, toc


def load_epub(path: Path | str) -> BookContent:
    """Load an EPUB's title, spine text and table of contents."""
    target = Path(path)
    try:
        with zipfile.ZipFile(target) as archive:
            names = _member_names(archive)
            opf_path = _read_container_rootfile(archive, names)
            book_title, chapters, toc = _parse_opf(archive, names, opf_path)
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError) as exc:
        raise ReaderError(f"无法打开 EPUB：{exc}") from exc
    return BookContent(
        path=target,
        kind="epub",
        title=book_title.strip() or target.stem,
        chapters=tuple(chapters),
        toc=tuple(toc),
    )


# --------------------------------------------------------------------- DOCX


def _docx_attr(element: ET.Element, name: str) -> str:
    for key, value in element.attrib.items():
        if _local_name(key) == name:
            return value if isinstance(value, str) else ""
    return ""


def _docx_paragraph_text(paragraph: ET.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        name = _local_name(node.tag)
        if name == "t":
            if node.text:
                parts.append(node.text)
        elif name == "tab":
            parts.append("\t")
        elif name in ("br", "cr"):
            parts.append("\n")
    raw = "".join(parts).replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in raw.split("\n")]
    return "\n".join(line for line in lines if line)


def _docx_heading_level(paragraph: ET.Element) -> int | None:
    ppr = next((child for child in paragraph if _local_name(child.tag) == "ppr"), None)
    if ppr is None:
        return None
    for child in ppr:
        name = _local_name(child.tag)
        if name == "pstyle":
            style = _docx_attr(child, "val").strip().casefold()
            if style == "title":
                return 1
            match = re.match(r"^(?:heading|标题)\s*([1-6])$", style)
            if match:
                return int(match.group(1))
        elif name == "outlinelvl":
            raw = _docx_attr(child, "val").strip()
            try:
                value = int(raw)
            except ValueError:
                continue
            if 0 <= value <= 5:
                return value + 1
    return None


def _docx_has_list(paragraph: ET.Element) -> bool:
    ppr = next((child for child in paragraph if _local_name(child.tag) == "ppr"), None)
    return ppr is not None and any(_local_name(child.tag) == "numpr" for child in ppr)


def _docx_table_text(table: ET.Element) -> str:
    rows: list[str] = []
    for row in table:
        if _local_name(row.tag) != "tr":
            continue
        cells: list[str] = []
        for cell in row:
            if _local_name(cell.tag) != "tc":
                continue
            pieces: list[str] = []
            for node in cell.iter():
                if _local_name(node.tag) == "p":
                    text = _docx_paragraph_text(node)
                    if text:
                        pieces.append(text.replace("\n", " "))
            if pieces:
                cells.append(" ".join(pieces))
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _docx_blocks(body: ET.Element) -> tuple[tuple[str, int, str], ...]:
    blocks: list[tuple[str, int, str]] = []
    state = {"chars": 0}

    def add(kind: str, text: str, level: int = 0) -> None:
        if not text.strip():
            return
        state["chars"] += len(text)
        if state["chars"] > _MAX_DOCX_TEXT_CHARS:
            raise ReaderError("DOCX 文本超过了安全读取上限")
        blocks.append((kind, level, text))

    def walk(container: ET.Element) -> None:
        for child in container:
            name = _local_name(child.tag)
            if name == "p":
                text = _docx_paragraph_text(child)
                level = _docx_heading_level(child)
                if level is not None:
                    add("heading", text, level)
                elif _docx_has_list(child):
                    add("list", text)
                else:
                    add("paragraph", text)
            elif name == "tbl":
                add("table", _docx_table_text(child))
            elif name in ("sdt", "sdtcontent", "customxml", "ins"):
                walk(child)

    walk(body)
    return tuple(blocks)


def _validate_docx_archive(archive: zipfile.ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > _MAX_DOCX_ENTRIES:
        raise ReaderError("DOCX 归档条目过多，已拒绝读取")
    total = 0
    for info in infos:
        if info.flag_bits & 0x1:
            raise ReaderError("DOCX 已加密，无法打开")
        if info.file_size > _MAX_DOCX_TOTAL_UNCOMPRESSED:
            raise ReaderError("DOCX 归档解压后大小超过了安全读取上限")
        total += info.file_size
        if total > _MAX_DOCX_TOTAL_UNCOMPRESSED:
            raise ReaderError("DOCX 归档解压后大小超过了安全读取上限")


def load_docx(path: Path | str) -> BookContent:
    """Parse ``word/document.xml`` into chapters and a table of contents."""
    target = Path(path)
    try:
        with zipfile.ZipFile(target) as archive:
            _validate_docx_archive(archive)
            names = _member_names(archive)
            main = _find_member(names, "word/document.xml")
            if main is None:
                raise ReaderError("DOCX 缺少主文档 word/document.xml")
            data = _read_archive_member(
                archive, main, limit=_MAX_DOCX_XML_BYTES, label="DOCX 的主文档"
            )
    except ReaderError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, ValueError) as exc:
        raise ReaderError(f"无法打开 DOCX 文件（可能已加密或损坏）：{exc}") from exc
    lowered = data.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise ReaderError("DOCX 的主文档包含不支持的声明")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ReaderError(f"无法读取 DOCX 主文档：{exc}") from exc
    body = next((child for child in root if _local_name(child.tag) == "body"), None)
    if body is None:
        raise ReaderError("DOCX 主文档缺少正文")

    chapters: list[BookChapter] = []
    toc: list[TocEntry] = []
    current_title = ""
    current_level = 1
    current_blocks: list[str] = []

    def flush_chapter() -> None:
        nonlocal current_blocks
        if not current_blocks:
            return
        chapter_index = len(chapters)
        chapters.append(BookChapter(title=current_title, text="\n\n".join(current_blocks)))
        if current_title:
            toc.append(
                TocEntry(
                    title=current_title,
                    chapter=chapter_index,
                    level=max(0, min(current_level - 1, 2)),
                )
            )
        current_blocks = []

    for kind, level, text in _docx_blocks(body):
        if kind == "heading":
            flush_chapter()
            current_title = text
            current_level = level
        elif kind == "list":
            current_blocks.append(f"- {text.replace(chr(10), ' ')}")
        else:
            current_blocks.append(text)
    flush_chapter()
    return BookContent(
        path=target,
        kind="docx",
        title=target.stem,
        chapters=tuple(chapters),
        toc=tuple(toc),
    )


# --------------------------------------------------------------------- comics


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

    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
    except Exception:  # noqa: BLE001 - corrupt/unsupported pages stay unknown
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
                except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, ReaderError):
                    size = None
                result.append(size)
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return tuple(None for _ in pages)
    return tuple(result)


# --------------------------------------------------------------------- dispatch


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
        if item.category == "games":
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
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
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
    if item.kind in READER_EXTENSIONS and root.is_file():
        return [ReadableFile(path=root, relative_path=item.name)]
    return []


# --------------------------------------------------------------------- positions


@dataclass(frozen=True, slots=True)
class ReadingPosition:
    """One saved reading position.

    ``path_key`` is the normalised absolute path of the opened file and keeps
    working for books opened outside the library. Rows saved from a library
    item also carry ``item_id`` and ``relative_path`` (the book's path inside
    the item). The remaining fields are joined library data filled in by
    :meth:`ReadingPositions.list_recent` only.
    """

    path_key: str
    locator: str
    percent: float
    updated_at: str
    item_id: int | None = None
    relative_path: str = ""
    title: str | None = None
    category: str | None = None
    root_id: int | None = None
    item_missing: bool = False

    @property
    def is_library_item(self) -> bool:
        return self.item_id is not None


def normalize_reading_path(path: str | Path) -> str:
    """Return the stable key for a file path: absolute, resolved, case-normalised."""
    expanded = Path(os.path.abspath(os.path.expanduser(os.fspath(path))))
    try:
        resolved = expanded.resolve(strict=False)
    except OSError:
        resolved = expanded
    return os.path.normcase(os.path.normpath(str(resolved)))


def locate_in_book(
    content: BookContent | None,
    query: str,
    absolute_offset: int | None = None,
) -> tuple[int, int] | None:
    """Map a full-text index offset to a reader ``(chapter_index, char_index)``.

    The full-text index stores offsets into ``normalize_text`` of the extracted
    source; the reader renders the raw chapter text.  The offset selects the
    chapter (and an approximate character position), then the nearest literal
    match of ``query`` in the raw chapter text wins.  When ``absolute_offset``
    is ``None`` the first query occurrence is located.  Returns ``None`` for
    comics, empty books, or a blank query with no offset.
    """
    if content is None or content.is_comic or not content.chapters:
        return None
    if content.is_empty:
        return None
    needle = query.strip()
    if not needle and absolute_offset is None:
        return None
    chapters = content.chapters
    normalized = [normalize_text(chapter.text) for chapter in chapters]
    starts: list[int] = []
    cursor = 0
    for index, text in enumerate(normalized):
        if index > 0:
            cursor += 2
        starts.append(cursor)
        cursor += len(text)
    total = cursor

    target: int | None = None
    if absolute_offset is not None:
        try:
            target = int(absolute_offset)
        except (TypeError, ValueError):
            target = None
        if target is not None:
            target = max(0, min(target, total))
    if target is None and needle:
        combined = "\n\n".join(normalized)
        found = combined.casefold().find(needle.casefold())
        if found >= 0:
            target = found
    if target is None and absolute_offset is not None:
        target = 0

    if target is None:
        chapter_index = 0
        norm_position = 0
    else:
        chapter_index = len(chapters) - 1
        for index, start in enumerate(starts):
            end = start + len(normalized[index])
            if target <= end:
                chapter_index = index
                break
        norm_length = len(normalized[chapter_index])
        norm_position = max(0, min(target - starts[chapter_index], norm_length))

    raw = chapters[chapter_index].text
    norm_length = len(normalized[chapter_index])
    ratio = norm_position / norm_length if norm_length else 0.0
    approximate = max(0, min(len(raw), int(round(ratio * len(raw)))))
    folded_query = needle.casefold()
    if not folded_query:
        return chapter_index, approximate
    folded_raw = raw.casefold()
    matches: list[int] = []
    search_from = 0
    while len(matches) < 5000:
        found_at = folded_raw.find(folded_query, search_from)
        if found_at < 0:
            break
        matches.append(found_at)
        search_from = found_at + 1
    if matches:
        nearest = min(matches, key=lambda position: abs(position - approximate))
        return chapter_index, nearest
    return chapter_index, approximate


def text_locator(chapter: int, char: int) -> str:
    """Encode a chapter index and character offset as a locator string."""
    return json.dumps(
        {"kind": "text", "chapter": max(0, int(chapter)), "char": max(0, int(char))},
        separators=(",", ":"),
    )


def comic_locator(index: int, scroll_ratio: float | None = None) -> str:
    """Encode a zero-based comic page index as a locator string.

    Webtoon positions also store a clamped vertical scroll ratio; paged
    positions keep the original two-key payload for compatibility.
    """
    payload: dict[str, object] = {"kind": "comic", "index": max(0, int(index))}
    if scroll_ratio is not None:
        try:
            ratio = float(scroll_ratio)
        except (TypeError, ValueError):
            ratio = 0.0
        if not math.isfinite(ratio):
            ratio = 0.0
        payload["scroll_ratio"] = max(0.0, min(1.0, ratio))
    return json.dumps(payload, separators=(",", ":"))


def pdf_locator(page: int, scroll_ratio: float = 0.0) -> str:
    """Encode a zero-based PDF page index and vertical scroll ratio."""
    try:
        ratio = float(scroll_ratio)
    except (TypeError, ValueError):
        ratio = 0.0
    if not math.isfinite(ratio):
        ratio = 0.0
    return json.dumps(
        {
            "kind": "pdf",
            "page": max(0, int(page)),
            "ratio": max(0.0, min(1.0, ratio)),
        },
        separators=(",", ":"),
    )


def _validate_position(locator: str, percent: float) -> float:
    if not isinstance(locator, str) or not locator.strip():
        raise ValueError("Reading position needs a non-empty locator")
    if isinstance(percent, bool) or not isinstance(percent, (int, float)):
        raise ValueError("Reading position percent must be a finite number")
    if not math.isfinite(percent):
        raise ValueError("Reading position percent must be a finite number")
    return max(0.0, min(100.0, float(percent)))


def _position_from_row(row: sqlite3.Row) -> ReadingPosition:
    item_id = row["item_id"]
    return ReadingPosition(
        path_key=str(row["path_key"]),
        locator=str(row["locator"]),
        percent=float(row["percent"]),
        updated_at=str(row["updated_at"]),
        item_id=int(item_id) if item_id is not None else None,
        relative_path=str(row["relative_path"] or ""),
    )


class ReadingPositions:
    """Reading positions: one per absolute path, optionally tied to a library item.

    A row is identified by ``path_key`` (the normalised absolute file path).
    When the book was opened from a library item the row additionally stores
    ``item_id`` and ``relative_path``; lookups by that pair survive a library
    root moving to another drive or folder.
    """

    def __init__(self, database: Database) -> None:
        self.database = database

    # ------------------------------------------------------------------ reads
    def get(self, path: str | Path) -> ReadingPosition | None:
        key = normalize_reading_path(path)
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT path_key, locator, percent, updated_at, item_id, relative_path
                FROM reading_positions WHERE path_key = ?
                """,
                (key,),
            ).fetchone()
        finally:
            connection.close()
        return _position_from_row(row) if row is not None else None

    def get_for_item(self, item_id: int, relative_path: str) -> ReadingPosition | None:
        """Return the position saved for a library item's book, if any."""
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return None
        if not isinstance(relative_path, str) or not relative_path:
            return None
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT path_key, locator, percent, updated_at, item_id, relative_path
                FROM reading_positions WHERE item_id = ? AND relative_path = ?
                """,
                (item_id, relative_path),
            ).fetchone()
        finally:
            connection.close()
        return _position_from_row(row) if row is not None else None

    # ------------------------------------------------------------------ writes
    def save(self, path: str | Path, locator: str, percent: float = 0.0) -> ReadingPosition:
        """Save a position keyed by absolute path (books opened outside the library)."""
        key = normalize_reading_path(path)
        value = _validate_position(locator, percent)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO reading_positions (path_key, locator, percent, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        locator = excluded.locator,
                        percent = excluded.percent,
                        updated_at = excluded.updated_at
                    """,
                    (key, locator, value, now),
                )
            row = connection.execute(
                "SELECT item_id, relative_path FROM reading_positions WHERE path_key = ?",
                (key,),
            ).fetchone()
        finally:
            connection.close()
        item_id = row["item_id"] if row is not None else None
        return ReadingPosition(
            path_key=key,
            locator=locator,
            percent=value,
            updated_at=now,
            item_id=int(item_id) if item_id is not None else None,
            relative_path=str(row["relative_path"] or "") if row is not None else "",
        )

    def save_for_item(
        self,
        item_id: int,
        relative_path: str,
        path: str | Path,
        locator: str,
        percent: float = 0.0,
    ) -> ReadingPosition:
        """Save a position tied to a library item and its book path.

        A legacy standalone row for the same absolute path is adopted in
        place; when the root moved since the last save, the stale absolute
        path row for this ``(item_id, relative_path)`` pair is replaced.
        """
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            raise ValueError("Reading position needs a library item id")
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise ValueError("Reading position needs a non-empty relative path")
        key = normalize_reading_path(path)
        value = _validate_position(locator, percent)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    DELETE FROM reading_positions
                    WHERE item_id = ? AND relative_path = ? AND path_key <> ?
                    """,
                    (item_id, relative_path, key),
                )
                connection.execute(
                    """
                    INSERT INTO reading_positions
                        (path_key, item_id, relative_path, locator, percent, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        item_id = excluded.item_id,
                        relative_path = excluded.relative_path,
                        locator = excluded.locator,
                        percent = excluded.percent,
                        updated_at = excluded.updated_at
                    """,
                    (key, item_id, relative_path, locator, value, now),
                )
        finally:
            connection.close()
        return ReadingPosition(
            path_key=key,
            locator=locator,
            percent=value,
            updated_at=now,
            item_id=item_id,
            relative_path=relative_path,
        )

    def clear(self, path: str | Path) -> None:
        key = normalize_reading_path(path)
        connection = self.database.connect()
        try:
            with connection:
                connection.execute("DELETE FROM reading_positions WHERE path_key = ?", (key,))
        finally:
            connection.close()

    def clear_for_item(self, item_id: int, relative_path: str) -> None:
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    "DELETE FROM reading_positions WHERE item_id = ? AND relative_path = ?",
                    (item_id, relative_path),
                )
        finally:
            connection.close()

    # ------------------------------------------------------------------ listing
    def list_recent(self, limit: int | None = 20) -> list[ReadingPosition]:
        """Most recently updated positions first, joined with their library item.

        Item-linked rows get ``title`` (the item's effective title, plus the
        book file name for folder items), ``category``, ``root_id`` and
        ``item_missing`` so the "continue reading" UI can list them without
        another lookup. Standalone rows keep ``item_id`` ``None``. Passing
        ``limit=None`` returns every saved position (the full continue-reading
        list); the default keeps the historical 20-row window.
        """
        connection = self.database.connect()
        try:
            query = """
                SELECT p.path_key, p.locator, p.percent, p.updated_at,
                       p.item_id, p.relative_path,
                       i.kind AS item_kind,
                       i.name AS item_name,
                       i.category AS item_category,
                       i.root_id AS item_root_id,
                       (i.id IS NOT NULL) AS has_item,
                       (i.is_missing = 1 OR i.missing_at IS NOT NULL) AS item_missing,
                       COALESCE(
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'manual'),
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'local'),
                           (SELECT value FROM item_metadata_fields
                            WHERE item_id = i.id AND field = 'title' AND origin = 'provider'),
                           i.title
                       ) AS display_title
                FROM reading_positions AS p
                LEFT JOIN library_items AS i ON i.id = p.item_id
                LEFT JOIN library_roots AS item_root
                    ON item_root.id = i.root_id AND item_root.removed_at IS NULL
                WHERE p.item_id IS NULL OR item_root.id IS NOT NULL
                ORDER BY p.updated_at DESC, p.path_key ASC
            """
            params: tuple[object, ...] = ()
            if limit is not None:
                query += " LIMIT ?"
                params = (max(1, int(limit)),)
            rows = connection.execute(query, params).fetchall()
        finally:
            connection.close()
        positions: list[ReadingPosition] = []
        for row in rows:
            position = _position_from_row(row)
            if not row["has_item"]:
                positions.append(position)
                continue
            item_title = str(row["display_title"] or row["item_name"] or "")
            if row["item_kind"] == "folder":
                book_stem = posixpath.splitext(str(row["relative_path"]))[0]
                if book_stem:
                    item_title = f"{item_title} / {book_stem}" if item_title else book_stem
            positions.append(
                ReadingPosition(
                    path_key=position.path_key,
                    locator=position.locator,
                    percent=position.percent,
                    updated_at=position.updated_at,
                    item_id=position.item_id,
                    relative_path=position.relative_path,
                    title=item_title or None,
                    category=str(row["item_category"]) if row["item_category"] else None,
                    root_id=int(row["item_root_id"]) if row["item_root_id"] is not None else None,
                    item_missing=bool(row["item_missing"]),
                )
            )
        return positions


def find_reading_position(database: Database, path: str | Path) -> ReadingPosition | None:
    """Convenience wrapper around :meth:`ReadingPositions.get`."""
    return ReadingPositions(database).get(path)


def save_reading_position(
    database: Database,
    path: str | Path,
    locator: str,
    percent: float = 0.0,
) -> ReadingPosition:
    """Convenience wrapper around :meth:`ReadingPositions.save`."""
    return ReadingPositions(database).save(path, locator, percent)
