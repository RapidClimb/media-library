"""EPUB parsing (container, OPF, nav/NCX table of contents)."""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .reader_models import (
    _MAX_EPUB_CHAPTER_BYTES,
    _MAX_EPUB_XML_BYTES,
    BookChapter,
    BookContent,
    ReaderError,
    TocEntry,
    _decode_markup,
    _extract_xhtml,
    _find_member,
    _local_name,
    _member_names,
    _read_archive_member,
    _read_container_rootfile,
)

MAX_TOC_ENTRIES = 500
MAX_TOC_CANDIDATES = 4_000
MAX_TOC_DOCUMENTS = 16
MAX_TOC_TOTAL_BYTES = 4 * 1024 * 1024
_MAX_TOC_LEVEL = 4
_MAX_EPUB_ENTRIES = 4096
_MAX_EPUB_CHAPTERS = 4096
_MAX_EPUB_TOTAL_CHAPTER_BYTES = 128 * 1024 * 1024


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

    def __init__(self, max_candidates: int = MAX_TOC_CANDIDATES) -> None:
        super().__init__(convert_charrefs=True)
        self.navs: list[tuple[bool, list[tuple[str, str, int]]]] = []
        self._nav_stack: list[_NavFrame] = []
        self._max_candidates = max_candidates
        self._candidate_count = 0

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
                if title and current.link.strip() and self._candidate_count < self._max_candidates:
                    level = max(0, current.list_depth - 1)
                    current.entries.append((current.link.strip(), title, level))
                    self._candidate_count += 1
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
    data: bytes,
    base_member: str,
    chapter_targets: Mapping[str, int],
    *,
    max_candidates: int | None = None,
) -> list[TocEntry]:
    limit = MAX_TOC_CANDIDATES if max_candidates is None else max_candidates
    parser = _NavTocParser(max_candidates=max(0, limit))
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
    archive: zipfile.ZipFile,
    names: dict[str, str],
    opf_dir: str,
    href: str,
    *,
    limit: int = _MAX_EPUB_XML_BYTES,
) -> tuple[str, bytes] | None:
    target = _target_for_href(opf_dir, href)
    member = _find_member(names, target)
    if member is None:
        return None
    try:
        return target, _read_archive_member(
            archive, member, limit=limit, label=f"EPUB 目录文件 {target}"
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
    read_cache: dict[str, tuple[str, bytes] | None] = {}
    parse_cache: dict[tuple[str, str], list[TocEntry]] = {}
    documents = 0
    total_bytes = 0
    candidate_items = 0

    def load(href: str) -> tuple[str, bytes] | None:
        nonlocal documents, total_bytes
        target = _target_for_href(opf_dir, href)
        key = target.casefold()
        if key in read_cache:
            return read_cache[key]
        if documents >= MAX_TOC_DOCUMENTS:
            return None
        remaining = MAX_TOC_TOTAL_BYTES - total_bytes
        if remaining <= 0:
            return None
        documents += 1
        loaded = _read_toc_member(
            archive,
            names,
            opf_dir,
            href,
            limit=min(_MAX_EPUB_XML_BYTES, remaining),
        )
        read_cache[key] = loaded
        if loaded is not None:
            total_bytes += len(loaded[1])
        return loaded

    for href, _media_type, properties in manifest.values():
        if candidate_items >= MAX_TOC_CANDIDATES:
            break
        if "nav" not in properties.split():
            continue
        candidate_items += 1
        loaded = load(href)
        if loaded is None:
            continue
        member, data = loaded
        parse_key = (member.casefold(), "nav")
        if parse_key not in parse_cache:
            parse_cache[parse_key] = _nav_toc_entries(data, member, chapter_targets)
        entries = parse_cache[parse_key]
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
    for href in ncx_candidates[:MAX_TOC_CANDIDATES]:
        if candidate_items >= MAX_TOC_CANDIDATES:
            break
        candidate_items += 1
        loaded = load(href)
        if loaded is None:
            continue
        member, data = loaded
        parse_key = (member.casefold(), "ncx")
        if parse_key not in parse_cache:
            parse_cache[parse_key] = _ncx_toc_entries(data, member, chapter_targets)
        entries = parse_cache[parse_key]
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

    if len(spine) > _MAX_EPUB_CHAPTERS:
        raise ReaderError("EPUB 章节数量超过了安全读取上限")
    opf_dir = posixpath.dirname(actual_opf)
    chapters: list[BookChapter] = []
    chapter_targets: dict[str, int] = {}
    total_chapter_bytes = 0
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
        total_chapter_bytes += len(data)
        if total_chapter_bytes > _MAX_EPUB_TOTAL_CHAPTER_BYTES:
            raise ReaderError("EPUB 正文总大小超过了安全读取上限")
        chapter_title, text = _extract_xhtml(data)
        if text.strip():
            chapter_targets[target.casefold()] = len(chapters)
            chapters.append(BookChapter(title=chapter_title, text=text))
    toc = _parse_epub_toc(archive, names, opf_dir, manifest, spine_toc, chapters, chapter_targets)
    return book_title, chapters, toc


def _validate_epub_archive(archive: zipfile.ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > _MAX_EPUB_ENTRIES:
        raise ReaderError("EPUB 归档条目过多，已拒绝读取")
    for info in infos:
        if info.flag_bits & 0x1:
            raise ReaderError("EPUB 已加密，无法打开")


def load_epub(path: Path | str) -> BookContent:
    """Load an EPUB's title, spine text and table of contents."""
    target = Path(path)
    try:
        with zipfile.ZipFile(target) as archive:
            _validate_epub_archive(archive)
            names = _member_names(archive)
            opf_path = _read_container_rootfile(archive, names)
            book_title, chapters, toc = _parse_opf(archive, names, opf_path)
    except (
        zipfile.BadZipFile,
        OSError,
        KeyError,
        RuntimeError,
        NotImplementedError,
        ValueError,
    ) as exc:
        raise ReaderError(f"无法打开 EPUB：{exc}") from exc
    return BookContent(
        path=target,
        kind="epub",
        title=book_title.strip() or target.stem,
        chapters=tuple(chapters),
        toc=tuple(toc),
    )


# --------------------------------------------------------------------- DOCX
