"""Bounded text extraction for the full-text search cache.

Nothing in this module writes user files.  Each parser reads at most the
configured byte budget for one source, converts it to plain searchable text,
and reports explicit outcomes the indexer stores in ``text_sources``.
"""

from __future__ import annotations

import html
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .xml_budget import iter_xml_text_nodes, strip_angle_tags, strip_brace_tags

MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024
MAX_EPUB_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EPUB_XML_BYTES = 2 * 1024 * 1024
MAX_SOURCES_PER_ITEM = 300
MAX_SUBTITLE_LINE_CHARS = 8_192
MAX_SUBTITLE_CUE_CHARS = 32_768
CHUNK_CHARS = 1600
CHUNK_OVERLAP = 128

SOURCE_KINDS = ("txt", "epub", "subtitle", "lrc", "nfo")

BOOK_EXTENSIONS: dict[str, str] = {".txt": "txt", ".epub": "epub"}
SUBTITLE_EXTENSIONS: frozenset[str] = frozenset(
    {".srt", ".ass", ".ssa", ".vtt", ".sub", ".idx", ".sup"}
)
BINARY_SUBTITLE_EXTENSIONS: frozenset[str] = frozenset({".idx", ".sup"})
TEXT_SOURCE_EXTENSIONS: dict[str, str] = {
    **BOOK_EXTENSIONS,
    ".lrc": "lrc",
    ".nfo": "nfo",
    **{extension: "subtitle" for extension in SUBTITLE_EXTENSIONS},
}

_TIMESTAMP_LINE = re.compile(r"-->")
_LRC_TIME = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_LRC_HEADER = re.compile(r"^\[(ti|ar|al|by|offset|length|re|ve|au):(.*)\]$", re.IGNORECASE)


class SourceTooLarge(Exception):
    """The source exceeds the per-file byte budget and was not read."""


class SourceUnsupported(Exception):
    """The source is a known container/subtitle format with no text to index."""


def source_kind_for(relative_path: str) -> str | None:
    """Return the text source kind for a path suffix, or ``None`` when ignored."""
    suffix = Path(relative_path).suffix.casefold()
    return TEXT_SOURCE_EXTENSIONS.get(suffix)


def is_book_source(relative_path: str) -> bool:
    """True for TXT/EPUB bodies (skipped inside game folders)."""
    return Path(relative_path).suffix.casefold() in BOOK_EXTENSIONS


def decode_text(data: bytes) -> str:
    """Decode text with the same pragmatic encoding order as local probes."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "gb18030", "shift_jis"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _looks_binary(data: bytes) -> bool:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    return b"\x00" in data[:4096]


def normalize_text(text: str) -> str:
    """Collapse horizontal runs, keep meaningful paragraph breaks, cap NULs."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " ")
    lines: list[str] = []
    last_blank = True
    for raw_line in text.split("\n"):
        cleaned = " ".join(raw_line.split())
        if cleaned:
            lines.append(cleaned)
            last_blank = False
        elif lines and not last_blank:
            lines.append("")
            last_blank = True
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines).strip()


def chunk_text_with_offsets(text: str) -> list[tuple[str, int]]:
    """Split normalized text into chunks paired with their start offsets."""
    if not text:
        return []
    if len(text) <= CHUNK_CHARS:
        piece = text.strip()
        return [(piece, len(text) - len(text.lstrip()))] if piece else []
    step = max(1, CHUNK_CHARS - CHUNK_OVERLAP)
    chunks: list[tuple[str, int]] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(length, start + CHUNK_CHARS)
        raw = text[start:end]
        piece = raw.strip()
        if piece:
            leading = len(raw) - len(raw.lstrip())
            chunks.append((piece, start + leading))
        if end >= length:
            break
        start += step
    return chunks


def chunk_text(text: str) -> list[str]:
    """Split normalized text into overlapping fixed-size search chunks."""
    return [piece for piece, _offset in chunk_text_with_offsets(text)]


def _iter_bounded_lines(text: str) -> list[str]:
    """Split lines while capping each pathological line length."""
    return [line[:MAX_SUBTITLE_LINE_CHARS] for line in text.splitlines()]


def _strip_cue_line(line: str) -> str:
    cleaned = strip_brace_tags(strip_angle_tags(line))
    return " ".join(cleaned.split())


def _parse_timed_blocks(text: str) -> str:
    """Extract dialogue from SRT and WebVTT cue blocks."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for raw_line in _iter_bounded_lines(text):
        if raw_line.strip():
            current.append(raw_line.strip())
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    lines: list[str] = []
    for block in blocks:
        timestamp_index = next(
            (index for index, line in enumerate(block) if _TIMESTAMP_LINE.search(line)),
            None,
        )
        if timestamp_index is None:
            continue
        cue_chars = 0
        for cue_line in block[timestamp_index + 1 :]:
            cleaned = _strip_cue_line(cue_line)
            if not cleaned:
                continue
            remaining = MAX_SUBTITLE_CUE_CHARS - cue_chars
            if remaining <= 0:
                break
            if len(cleaned) > remaining:
                cleaned = cleaned[:remaining]
            if cleaned:
                lines.append(cleaned)
                cue_chars += len(cleaned) + 1
    return "\n".join(lines)


def _parse_ass(text: str) -> str:
    in_events = False
    format_fields: list[str] = []
    lines: list[str] = []
    for raw_line in _iter_bounded_lines(text):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = line.casefold() == "[events]"
            continue
        if not in_events:
            continue
        if line.casefold().startswith("format:"):
            format_fields = [part.strip().casefold() for part in line.split(":", 1)[1].split(",")]
            continue
        if not line.casefold().startswith("dialogue:"):
            continue
        body = line.split(":", 1)[1].strip()
        if format_fields and "text" in format_fields:
            text_index = format_fields.index("text")
            parts = body.split(",", text_index)
            if len(parts) > text_index:
                body = parts[text_index]
        else:
            parts = body.split(",", 9)
            body = parts[9] if len(parts) > 9 else parts[-1]
        body = body.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
        body = strip_brace_tags(body)
        for segment in body.splitlines():
            cleaned = " ".join(segment.split())
            if cleaned:
                lines.append(cleaned)
    return "\n".join(lines)


def _parse_microdvd(text: str) -> str:
    lines: list[str] = []
    for raw_line in _iter_bounded_lines(text):
        cleaned = strip_brace_tags(raw_line).replace("|", " ")
        cleaned = " ".join(cleaned.split())
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _parse_lrc(text: str) -> str:
    headers: list[str] = []
    lyrics: list[str] = []
    for raw_line in _iter_bounded_lines(text):
        line = raw_line.strip()
        if not line:
            continue
        header = _LRC_HEADER.match(line)
        if header is not None:
            value = " ".join(header.group(2).split())
            if value:
                headers.append(f"{header.group(1)}: {value}")
            continue
        matches = list(_LRC_TIME.finditer(line))
        if matches:
            lyric = strip_angle_tags(_LRC_TIME.sub(" ", line))
            cleaned = " ".join(lyric.split())
            if cleaned:
                lyrics.append(cleaned)
        else:
            cleaned = " ".join(line.split())
            if cleaned:
                lyrics.append(cleaned)
    return "\n".join((*headers, *lyrics))


def _parse_nfo(data: bytes, text: str) -> str:
    root_text = ""
    try:
        for node in iter_xml_text_nodes(data):
            if node.depth == 0:
                root_text = node.flow_text
        return " ".join(root_text.split())
    except ET.ParseError, ValueError:
        plain = strip_angle_tags(text)
        return html.unescape(plain)


class _XhtmlTextExtractor(HTMLParser):
    _SKIP = frozenset({"head", "script", "style", "nav"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:  # HTMLParser hook
        del attrs
        name = tag.casefold()
        if name in self._SKIP:
            self._skip_depth += 1
        elif self._skip_depth == 0 and name in {
            "p",
            "div",
            "br",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        }:
            self._parts.append("\n")

    def handle_startendtag(self, tag: str, attrs) -> None:  # HTMLParser hook
        name = tag.casefold()
        if self._skip_depth == 0 and name in {"br", "hr"}:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        name = tag.casefold()
        if name in self._SKIP:
            if self._skip_depth:
                self._skip_depth -= 1
        elif self._skip_depth == 0 and name in {
            "p",
            "div",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        }:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def _find_member(names: dict[str, str], target: str) -> str | None:
    normalized = posixpath.normpath(target.replace("\\", "/")).lstrip("/")
    return names.get(normalized.casefold())


def _epub_member(
    archive: zipfile.ZipFile,
    infos: dict[str, zipfile.ZipInfo],
    names: dict[str, str],
    target: str,
    cap: int,
) -> tuple[str, bytes]:
    actual = _find_member(names, target)
    if actual is None:
        raise ValueError(f"EPUB member missing: {target}")
    info = infos[actual]
    if info.file_size > cap:
        raise SourceTooLarge("EPUB member exceeds the extraction budget")
    return actual, _read_zip_member(archive, actual, cap=cap, label=f"EPUB member {target}")


def _read_zip_member(archive: zipfile.ZipFile, member: str, *, cap: int, label: str) -> bytes:
    """Read one zip member with a hard decoded-size cap."""
    try:
        with archive.open(member) as handle:
            data = handle.read(cap + 1)
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError(f"Could not read {label}: {exc}") from exc
    if len(data) > cap:
        raise SourceTooLarge(f"{label} exceeds the extraction budget")
    return data


def extract_epub(path: Path, *, max_text_bytes: int = MAX_TEXT_FILE_BYTES) -> str:
    """Extract bounded spine text from one EPUB archive."""
    archive_size = path.stat().st_size
    if archive_size > MAX_EPUB_ARCHIVE_BYTES:
        raise SourceTooLarge("EPUB archive exceeds 64 MiB")
    try:
        with zipfile.ZipFile(path) as archive:
            infos: dict[str, zipfile.ZipInfo] = {}
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/")
                infos[name] = info
            names = {name.casefold(): name for name in infos}

            container_name = _find_member(names, "META-INF/container.xml")
            if container_name is None:
                raise ValueError("EPUB is missing META-INF/container.xml")
            _, container_data = _epub_member(
                archive, infos, names, container_name, MAX_EPUB_XML_BYTES
            )
            try:
                container_root = ET.fromstring(container_data)
            except ET.ParseError as exc:
                raise ValueError(f"Invalid EPUB container.xml: {exc}") from exc
            opf_path = ""
            for element in container_root.iter():
                local = str(element.tag).rsplit("}", 1)[-1].casefold()
                if local == "rootfile":
                    opf_path = (element.get("full-path") or "").strip().replace("\\", "/")
                    if opf_path:
                        break
            if not opf_path:
                candidates = sorted(name for name in infos if name.casefold().endswith(".opf"))
                if not candidates:
                    raise ValueError("EPUB has no package document")
                opf_path = candidates[0]
            actual_opf = _find_member(names, opf_path)
            if actual_opf is None:
                raise ValueError(f"EPUB package document missing: {opf_path}")
            _, opf_data = _epub_member(archive, infos, names, actual_opf, MAX_EPUB_XML_BYTES)
            try:
                opf_root = ET.fromstring(opf_data)
            except ET.ParseError as exc:
                raise ValueError(f"Invalid EPUB package document: {exc}") from exc

            manifest: dict[str, str] = {}
            spine: list[str] = []
            for element in opf_root.iter():
                local = str(element.tag).rsplit("}", 1)[-1].casefold()
                if local == "item":
                    item_id = (element.get("id") or "").strip()
                    href = (element.get("href") or "").strip()
                    if item_id and href:
                        manifest[item_id] = href
                elif local == "itemref":
                    idref = (element.get("idref") or "").strip()
                    if idref:
                        spine.append(idref)

            opf_dir = posixpath.dirname(actual_opf)
            targets: list[str] = []
            for idref in spine:
                chapter_href = manifest.get(idref)
                if not chapter_href:
                    continue
                clean_href = unquote(chapter_href.split("#", 1)[0])
                targets.append(posixpath.normpath(posixpath.join(opf_dir, clean_href)))
            if not targets:
                targets = sorted(
                    name
                    for name in infos
                    if Path(name).suffix.casefold() in {".xhtml", ".html", ".htm"}
                )

            total_bytes = 0
            chapters: list[str] = []
            for target in targets:
                actual = _find_member(names, target)
                if actual is None:
                    continue
                info = infos[actual]
                total_bytes += int(info.file_size)
                if total_bytes > max_text_bytes:
                    raise SourceTooLarge("EPUB text exceeds the per-file limit")
                if info.file_size > max_text_bytes:
                    raise SourceTooLarge("EPUB chapter exceeds the per-file limit")
                data = _read_zip_member(
                    archive, actual, cap=max_text_bytes, label=f"EPUB chapter {target}"
                )
                if _looks_binary(data):
                    continue
                extractor = _XhtmlTextExtractor()
                extractor.feed(decode_text(data))
                extractor.close()
                chapter_text = normalize_text(extractor.text())
                if chapter_text:
                    chapters.append(chapter_text)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ValueError(f"Could not open EPUB: {exc}") from exc
    return normalize_text("\n\n".join(chapters))


def extract_source(
    path: Path | str,
    kind: str,
    *,
    relative_path: str = "",
    max_bytes: int = MAX_TEXT_FILE_BYTES,
) -> str:
    """Return normalized searchable text or raise a typed extraction error."""
    target = Path(path)
    if kind not in SOURCE_KINDS:
        raise ValueError(f"Unknown text source kind: {kind}")
    suffix = Path(relative_path or target.name).suffix.casefold()
    if kind == "subtitle" and suffix in BINARY_SUBTITLE_EXTENSIONS:
        raise SourceUnsupported(f"{suffix} is a binary subtitle index")
    if kind == "epub":
        return extract_epub(target, max_text_bytes=max_bytes)
    size = target.stat().st_size
    if size > max_bytes:
        raise SourceTooLarge(f"file is {size} bytes; limit is {max_bytes} bytes")
    with target.open("rb") as handle:
        # Bound the actual read too: the size from stat() may change before open().
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise SourceTooLarge(f"file grew beyond the {max_bytes}-byte limit")
    if _looks_binary(data):
        if kind == "subtitle":
            raise SourceUnsupported("subtitle looks binary")
        raise SourceUnsupported("source contains NUL bytes")
    text = decode_text(data)

    if kind == "txt":
        return normalize_text(text)
    if kind == "subtitle":
        if suffix in {".ass", ".ssa"}:
            return normalize_text(_parse_ass(text))
        if suffix == ".sub":
            return normalize_text(_parse_microdvd(text))
        return normalize_text(_parse_timed_blocks(text))
    if kind == "lrc":
        return normalize_text(_parse_lrc(text))
    if kind == "nfo":
        return normalize_text(_parse_nfo(data, text))
    raise ValueError(f"Unknown text source kind: {kind}")


__all__ = [
    "BINARY_SUBTITLE_EXTENSIONS",
    "BOOK_EXTENSIONS",
    "CHUNK_CHARS",
    "CHUNK_OVERLAP",
    "MAX_EPUB_ARCHIVE_BYTES",
    "MAX_SOURCES_PER_ITEM",
    "MAX_SUBTITLE_CUE_CHARS",
    "MAX_SUBTITLE_LINE_CHARS",
    "MAX_TEXT_FILE_BYTES",
    "SOURCE_KINDS",
    "SUBTITLE_EXTENSIONS",
    "TEXT_SOURCE_EXTENSIONS",
    "SourceTooLarge",
    "SourceUnsupported",
    "chunk_text",
    "chunk_text_with_offsets",
    "decode_text",
    "extract_epub",
    "extract_source",
    "is_book_source",
    "normalize_text",
    "source_kind_for",
]
