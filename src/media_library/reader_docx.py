"""DOCX parsing (word/document.xml headings, paragraphs, lists, tables)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .reader_models import (
    _MAX_DOCX_ENTRIES,
    _MAX_DOCX_TEXT_CHARS,
    _MAX_DOCX_TOTAL_UNCOMPRESSED,
    _MAX_DOCX_XML_BYTES,
    BookChapter,
    BookContent,
    ReaderError,
    TocEntry,
    _find_member,
    _local_name,
    _member_names,
    _read_archive_member,
)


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
