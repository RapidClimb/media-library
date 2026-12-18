"""Read local books and comics and remember per-file reading positions.

Supported formats (no third-party dependencies beyond the standard library):

* ``.txt`` - decoded with ``utf-8-sig`` / ``gb18030`` / ``utf-16``.
* ``.epub`` - ``META-INF/container.xml`` -> OPF manifest/spine -> XHTML text.
* ``.cbz`` / ``.zip`` - image-only comic archives; pages are naturally sorted.

``.cbr`` / ``.rar`` are intentionally not supported.  The reading position
store lives in the ``reading_positions`` table (schema v16) and is keyed by a
normalised absolute path, so it works for files that are not library items.
"""

from __future__ import annotations

import json
import logging
import math
import os
import posixpath
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .database import Database
from .media_files import natural_sort_key

logger = logging.getLogger(__name__)

# ``utf-8-sig`` also accepts plain UTF-8 (and strips a BOM), so no separate
# ``utf-8`` entry is needed.
TEXT_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "gb18030", "utf-16")
TXT_EXTENSIONS = frozenset({"txt"})
EPUB_EXTENSIONS = frozenset({"epub"})
COMIC_EXTENSIONS = frozenset({"cbz", "zip"})
READER_EXTENSIONS = TXT_EXTENSIONS | EPUB_EXTENSIONS | COMIC_EXTENSIONS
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


class ReaderError(Exception):
    """Raised when a book or comic archive cannot be opened or parsed."""


@dataclass(frozen=True, slots=True)
class BookChapter:
    """One readable chapter (a TXT file has a single untitled chapter)."""

    title: str
    text: str


@dataclass(frozen=True, slots=True)
class BookContent:
    """Parsed book metadata; ``chapters`` for text, ``pages`` for comics."""

    path: Path
    kind: str  # "txt" | "epub" | "comic"
    title: str
    chapters: tuple[BookChapter, ...] = ()
    pages: tuple[str, ...] = ()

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
        data = target.read_bytes()
    except OSError as exc:
        raise ReaderError(f"无法读取文本文件：{exc}") from exc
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


def _read_container_rootfile(archive: zipfile.ZipFile, names: dict[str, str]) -> str:
    container = _find_member(names, "META-INF/container.xml")
    if container is None:
        raise ReaderError("EPUB 缺少 META-INF/container.xml")
    try:
        root = ET.fromstring(archive.read(container))
    except (ET.ParseError, KeyError, zipfile.BadZipFile, OSError) as exc:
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


def _parse_opf(
    archive: zipfile.ZipFile, names: dict[str, str], opf_path: str
) -> tuple[str, list[BookChapter]]:
    actual_opf = _find_member(names, opf_path)
    if actual_opf is None:
        raise ReaderError(f"EPUB 缺少包文档：{opf_path}")
    try:
        root = ET.fromstring(archive.read(actual_opf))
    except (ET.ParseError, KeyError, zipfile.BadZipFile, OSError) as exc:
        raise ReaderError(f"无法读取 EPUB 的 OPF：{exc}") from exc

    book_title = ""
    manifest: dict[str, str] = {}
    spine: list[str] = []
    for element in root.iter():
        name = _local_name(element.tag)
        if name == "title" and not book_title:
            book_title = " ".join("".join(element.itertext()).split())
        elif name == "item":
            item_id = (element.get("id") or "").strip()
            item_href = (element.get("href") or "").strip()
            if item_id and item_href:
                manifest[item_id] = item_href
        elif name == "itemref":
            idref = (element.get("idref") or "").strip()
            if idref:
                spine.append(idref)

    opf_dir = posixpath.dirname(actual_opf)
    chapters: list[BookChapter] = []
    for idref in spine:
        href = manifest.get(idref)
        if href is None:
            raise ReaderError(f"EPUB 的 spine 引用了不存在的条目：{idref}")
        cleaned = href.split("#", 1)[0].split("?", 1)[0]
        target = posixpath.normpath(posixpath.join(opf_dir, unquote(cleaned))).lstrip("/")
        member = _find_member(names, target)
        if member is None:
            raise ReaderError(f"EPUB 缺少章节文件：{target}")
        try:
            data = archive.read(member)
        except (KeyError, zipfile.BadZipFile, OSError) as exc:
            raise ReaderError(f"无法读取 EPUB 章节 {target}：{exc}") from exc
        chapter_title, text = _extract_xhtml(data)
        if text.strip():
            chapters.append(BookChapter(title=chapter_title, text=text))
    return book_title, chapters


def load_epub(path: Path | str) -> BookContent:
    """Load an EPUB's title and spine text; malformed archives raise ReaderError."""
    target = Path(path)
    try:
        with zipfile.ZipFile(target) as archive:
            names = _member_names(archive)
            opf_path = _read_container_rootfile(archive, names)
            book_title, chapters = _parse_opf(archive, names, opf_path)
    except ReaderError:
        raise
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError) as exc:
        raise ReaderError(f"无法打开 EPUB：{exc}") from exc
    return BookContent(
        path=target,
        kind="epub",
        title=book_title.strip() or target.stem,
        chapters=tuple(chapters),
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
            return archive.read(page)
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ReaderError(f"无法读取漫画页面 {page}：{exc}") from exc


# --------------------------------------------------------------------- dispatch


def load_book(path: Path | str) -> BookContent:
    """Parse a book or comic chosen by file extension."""
    target = Path(path)
    extension = target.suffix.lower().lstrip(".")
    if extension == "txt":
        return load_txt(target)
    if extension == "epub":
        return load_epub(target)
    if extension in COMIC_EXTENSIONS:
        return load_comic(target)
    raise ReaderError(f"不支持的阅读格式：{target.suffix or '（无扩展名）'}")


# --------------------------------------------------------------------- positions


@dataclass(frozen=True, slots=True)
class ReadingPosition:
    path_key: str
    locator: str
    percent: float
    updated_at: str


def normalize_reading_path(path: str | Path) -> str:
    """Return the stable key for a file path: absolute, resolved, case-normalised."""
    expanded = Path(os.path.abspath(os.path.expanduser(os.fspath(path))))
    try:
        resolved = expanded.resolve(strict=False)
    except OSError:
        resolved = expanded
    return os.path.normcase(os.path.normpath(str(resolved)))


def text_locator(chapter: int, char: int) -> str:
    """Encode a chapter index and character offset as a locator string."""
    return json.dumps(
        {"kind": "text", "chapter": max(0, int(chapter)), "char": max(0, int(char))},
        separators=(",", ":"),
    )


def comic_locator(index: int) -> str:
    """Encode a zero-based comic page index as a locator string."""
    return json.dumps({"kind": "comic", "index": max(0, int(index))}, separators=(",", ":"))


class ReadingPositions:
    """One saved reading position per normalised absolute file path."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self, path: str | Path) -> ReadingPosition | None:
        key = normalize_reading_path(path)
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT path_key, locator, percent, updated_at
                FROM reading_positions WHERE path_key = ?
                """,
                (key,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return ReadingPosition(
            path_key=str(row["path_key"]),
            locator=str(row["locator"]),
            percent=float(row["percent"]),
            updated_at=str(row["updated_at"]),
        )

    def save(self, path: str | Path, locator: str, percent: float = 0.0) -> ReadingPosition:
        key = normalize_reading_path(path)
        if not isinstance(locator, str) or not locator.strip():
            raise ValueError("Reading position needs a non-empty locator")
        if isinstance(percent, bool) or not isinstance(percent, (int, float)):
            raise ValueError("Reading position percent must be a finite number")
        if not math.isfinite(percent):
            raise ValueError("Reading position percent must be a finite number")
        value = max(0.0, min(100.0, float(percent)))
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
        finally:
            connection.close()
        return ReadingPosition(path_key=key, locator=locator, percent=value, updated_at=now)

    def clear(self, path: str | Path) -> None:
        key = normalize_reading_path(path)
        connection = self.database.connect()
        try:
            with connection:
                connection.execute("DELETE FROM reading_positions WHERE path_key = ?", (key,))
        finally:
            connection.close()

    def list_recent(self, limit: int = 20) -> list[ReadingPosition]:
        """Most recently updated positions first (for future "continue reading" UI)."""
        safe_limit = max(1, int(limit))
        connection = self.database.connect()
        try:
            rows = connection.execute(
                """
                SELECT path_key, locator, percent, updated_at
                FROM reading_positions
                ORDER BY updated_at DESC, path_key ASC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        finally:
            connection.close()
        return [
            ReadingPosition(
                path_key=str(row["path_key"]),
                locator=str(row["locator"]),
                percent=float(row["percent"]),
                updated_at=str(row["updated_at"]),
            )
            for row in rows
        ]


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
