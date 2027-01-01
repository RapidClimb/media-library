"""Shared reader models, constants, archive and markup helpers."""

from __future__ import annotations

import logging
import posixpath
import re
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .errors import ReaderError as ReaderError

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
        except UnicodeDecodeError, LookupError:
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
