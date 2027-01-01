"""Read-only local metadata and cover probes.

Everything in this module only *reads* sidecar files that already live next to
a library item.  Nothing here writes, renames, moves, or copies a user file;
callers receive candidate values and decide whether to confirm them.

Supported sources:

* ``*.nfo`` (Kodi-style XML, with a plain-text / regex fallback)
* ``ComicInfo.xml`` (loose file or inside ``.cbz`` / ``.zip``)
* EPUB OPF metadata (inside ``.epub``)
* Audio tags (MP3 ID3v2/v1, FLAC, Ogg Vorbis/Opus, MP4/M4A, WAV INFO)
* LRC header tags (``[ti:...]``, ``[ar:...]``, ``[au:...]``)
* Local cover images named ``cover`` / ``folder`` / ``poster``

The parsers are deliberately dependency-free apart from the standard library:
audio tags are read with small bounded readers instead of adding a new runtime
dependency.
"""

from __future__ import annotations

import html
import os
import re
import stat
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from xml.etree import ElementTree as ET

from ..filesystem import directory_stat, entry_stat, regular_file_stat
from ..path_identity import natural_key
from ..xml_budget import (
    XmlBudgetError,
    iter_xml_text_nodes,
    local_name,
    strip_angle_tags,
)
from .models import METADATA_FIELD_MAX_LENGTHS, METADATA_FIELDS

# Kept local to avoid importing ``media_files`` (which imports the library
# package); these mirror media_files.IMAGE_EXTENSIONS / AUDIO_EXTENSIONS.
IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "avif", "heic", "heif"}
)
AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {"mp3", "flac", "wav", "m4a", "aac", "ogg", "opus", "wma", "ape", "mka", "aiff", "aif"}
)
COVER_STEM_PRIORITY: tuple[str, ...] = ("cover", "folder", "poster")
COVER_EXTENSION_PRIORITY: tuple[str, ...] = (
    "jpg",
    "jpeg",
    "png",
    "webp",
    "bmp",
    "gif",
    "tif",
    "tiff",
    "avif",
    "heic",
    "heif",
)

MAX_TEXT_BYTES = 1_048_576
MAX_XML_BYTES = 2_097_152
MAX_LRC_BYTES = 65_536
MAX_AUDIO_TAG_BYTES = 2_097_152
MAX_ARCHIVE_MEMBER_BYTES = 2_097_152
MAX_NFO_PLAIN_CHARS = 6000
MAX_NFO_FALLBACK_TAGS = 4096
_FALLBACK_TAG_NAME = re.compile(r"[A-Za-z_][\w:.-]*")


def _local_name(tag: object) -> str:
    return local_name(tag)


@dataclass(frozen=True, slots=True)
class LocalMetadataCandidate:
    """A set of field values discovered from one local source.

    ``source_id`` is a stable machine key (``nfo``, ``comicinfo``,
    ``epub_opf``, ``audio_tags``, ``lrc``, ``regex``).  ``source_ref`` is the
    user-facing location: a relative file name, archive member, or rule name.
    """

    source_id: str
    source_ref: str
    fields: dict[str, str]

    def field_values(self) -> dict[str, str]:
        """Return the non-empty fields in canonical metadata field order."""
        return {name: self.fields[name] for name in METADATA_FIELDS if self.fields.get(name)}


def _clean_value(field_name: str, value: str) -> str:
    text = str(value).replace("\x00", " ").strip()
    if field_name == "description":
        lines = [" ".join(line.split()) for line in text.splitlines()]
        text = "\n".join(line for line in lines if line).strip()
    else:
        text = " ".join(text.split())
    maximum = METADATA_FIELD_MAX_LENGTHS[field_name]
    if len(text) > maximum:
        text = text[:maximum].rstrip()
    return text


def make_candidate(
    source_id: str, source_ref: str, raw_fields: Mapping[str, object]
) -> LocalMetadataCandidate | None:
    """Clean, truncate, and validate raw values into one candidate."""
    fields: dict[str, str] = {}
    for field_name in METADATA_FIELDS:
        raw = raw_fields.get(field_name)
        if raw is None:
            continue
        cleaned = _clean_value(field_name, str(raw))
        if cleaned:
            fields[field_name] = cleaned
    if not fields:
        return None
    return LocalMetadataCandidate(source_id=source_id, source_ref=source_ref, fields=fields)


def _decode_text(data: bytes, *, limit: int | None = None) -> str:
    if limit is not None:
        data = data[:limit]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "gb18030", "shift_jis", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def _strip_markup(text: str) -> str:
    return html.unescape(strip_angle_tags(text)).strip()


def _fallback_nfo_values(text: str) -> tuple[dict[str, list[str]], list[str]]:
    """Scan malformed NFO markup once without backtracking regex pairs."""
    tag_values: dict[str, list[str]] = {}
    actor_names: list[str] = []
    # Each frame holds (tag, raw text pieces, direct child values).
    stack: list[tuple[str, list[str], dict[str, list[str]]]] = []
    position = 0
    length = len(text)
    tag_count = 0
    while position < length:
        start = text.find("<", position)
        if start < 0:
            if stack:
                stack[-1][1].append(text[position:])
            break
        if start > position and stack:
            stack[-1][1].append(text[position:start])
        end = text.find(">", start + 1)
        if end < 0:
            if stack:
                stack[-1][1].append(text[start:])
            break
        token = text[start + 1 : end].strip()
        position = end + 1
        if not token or token.startswith(("!", "?")):
            continue
        tag_count += 1
        if tag_count > MAX_NFO_FALLBACK_TAGS:
            break
        if token.startswith("/"):
            name = token[1:].strip().split(None, 1)[0] if token[1:].strip() else ""
            if not _FALLBACK_TAG_NAME.fullmatch(name):
                continue
            name = name.rsplit(":", 1)[-1].casefold()
            match_index = next(
                (index for index in range(len(stack) - 1, -1, -1) if stack[index][0] == name),
                None,
            )
            if match_index is None:
                continue
            while len(stack) - 1 > match_index:
                stack.pop()
            tag, parts, child_values = stack.pop()
            raw = "".join(parts)
            cleaned = " ".join(_strip_markup(raw).split())
            if cleaned:
                tag_values.setdefault(tag, []).append(cleaned)
            if tag == "actor":
                names = child_values.get("name")
                actor_name = names[0] if names else cleaned
                if actor_name:
                    actor_names.append(actor_name)
            if stack:
                stack[-1][1].append(raw)
                if cleaned:
                    stack[-1][2].setdefault(tag, []).append(cleaned)
            continue
        self_closing = token.endswith("/")
        if self_closing:
            token = token[:-1].rstrip()
        name = token.split(None, 1)[0]
        if not _FALLBACK_TAG_NAME.fullmatch(name):
            if stack:
                stack[-1][1].append(text[start : end + 1])
            continue
        if self_closing:
            continue
        local = name.rsplit(":", 1)[-1].casefold()
        stack.append((local, [], {}))
    return tag_values, actor_names


def _join_unique(values: list[str], separator: str = " / ") -> str:
    seen: list[str] = []
    keys: set[str] = set()
    for value in values:
        cleaned = " ".join(str(value).split())
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in keys:
            continue
        keys.add(key)
        seen.append(cleaned)
    return separator.join(seen)


# --------------------------------------------------------------------------- NFO


def parse_nfo(data: bytes, source_ref: str) -> LocalMetadataCandidate | None:
    """Parse a Kodi-style ``.nfo`` file, falling back to plain text/regex."""
    data = data[:MAX_TEXT_BYTES]
    if not data.strip():
        return None
    tag_values: dict[str, list[str]] = {}
    actor_names: list[str] = []
    parsed_xml = False
    try:
        for node in iter_xml_text_nodes(data):
            tag = node.tag
            text = " ".join(node.text.split())
            if tag == "actor":
                name_node = next(
                    (child_text for child_tag, child_text in node.children if child_tag == "name"),
                    None,
                )
                if name_node is not None:
                    actor_name = " ".join(name_node.split())
                    if actor_name:
                        actor_names.append(actor_name)
                    continue
                if text:
                    actor_names.append(text)
                continue
            if text:
                tag_values.setdefault(tag, []).append(text)
        parsed_xml = True
    except XmlBudgetError:
        return None
    except ET.ParseError, ValueError:
        parsed_xml = False
    if not parsed_xml:
        text = _decode_text(data)
        text = re.sub(r"<\?xml[^>]*\?>", " ", text, flags=re.IGNORECASE)
        tag_values, actor_names = _fallback_nfo_values(text)

    def first(*tags: str) -> str:
        for tag in tags:
            values = tag_values.get(tag)
            if values:
                return values[0]
        return ""

    def all_values(*tags: str) -> list[str]:
        values: list[str] = []
        for tag in tags:
            values.extend(tag_values.get(tag, ()))
        return values

    raw: dict[str, object] = {
        "title": first("title"),
        "original_title": first("originaltitle", "original_title"),
        "creator": _join_unique(
            all_values("studio", "developer", "publisher", "credits", "director")
        ),
        "release_date": first("releasedate", "premiered", "aired", "date", "year"),
        "description": first("plot", "outline", "review", "summary", "description"),
        "artists": _join_unique(all_values("artist", "illustrator"), ", "),
        "voice_actors": _join_unique(actor_names + all_values("voice_actor", "voiceactor"), ", "),
    }
    candidate = make_candidate("nfo", source_ref, raw)
    if candidate is not None or parsed_xml:
        return candidate
    plain = _strip_markup(_decode_text(data))
    plain = plain[:MAX_NFO_PLAIN_CHARS].strip()
    if not plain:
        return None
    return make_candidate("nfo", source_ref, {"description": plain})


# --------------------------------------------------------------------- ComicInfo


def _comic_release_date(year: str, month: str, day: str) -> str:
    year_text = year.strip()
    if not re.fullmatch(r"\d{4}", year_text):
        return ""
    parts = [year_text]
    month_text = month.strip()
    if month_text.isdigit() and 1 <= int(month_text) <= 12:
        parts.append(f"{int(month_text):02d}")
        day_text = day.strip()
        if day_text.isdigit() and 1 <= int(day_text) <= 31:
            parts.append(f"{int(day_text):02d}")
    return "-".join(parts)


def parse_comic_info(data: bytes, source_ref: str) -> LocalMetadataCandidate | None:
    """Parse a ComicRack ``ComicInfo.xml`` document."""
    data = data[:MAX_XML_BYTES]
    values: dict[str, str] = {}
    try:
        for node in iter_xml_text_nodes(data):
            if node.children:
                continue
            text = " ".join(node.text.split())
            if text:
                values.setdefault(node.tag, text)
    except ET.ParseError, ValueError:
        return None
    title = values.get("title", "")
    series = values.get("series", "")
    original_title = series if title and series and series.casefold() != title.casefold() else ""
    if not title:
        title = series
    creator = _join_unique(
        [values.get("writer", ""), values.get("publisher", ""), values.get("editor", "")]
    )
    artists = _join_unique(
        [
            values.get("penciller", ""),
            values.get("inker", ""),
            values.get("colorist", ""),
            values.get("coverartist", ""),
            values.get("artist", ""),
        ],
        ", ",
    )
    raw: dict[str, object] = {
        "title": title,
        "original_title": original_title,
        "creator": creator,
        "release_date": _comic_release_date(
            values.get("year", ""), values.get("month", ""), values.get("day", "")
        ),
        "description": values.get("summary", ""),
        "artists": artists,
    }
    return make_candidate("comicinfo", source_ref, raw)


# ---------------------------------------------------------------------- EPUB OPF


def parse_epub_opf(data: bytes, source_ref: str) -> LocalMetadataCandidate | None:
    """Parse the Dublin Core metadata inside an EPUB content OPF."""
    data = data[:MAX_XML_BYTES]
    titles: list[str] = []
    creators: list[str] = []
    dates: list[str] = []
    descriptions: list[str] = []
    try:
        for node in iter_xml_text_nodes(data):
            name = node.tag
            text = " ".join(node.text.split())
            if not text:
                continue
            if name == "title" and not node.children:
                titles.append(text)
            elif name == "creator":
                creators.append(text)
            elif name == "date" and not node.children:
                dates.append(text)
            elif name == "description" and not node.children:
                descriptions.append(_strip_markup(text))
    except ET.ParseError, ValueError:
        return None
    raw: dict[str, object] = {
        "title": titles[0] if titles else "",
        "creator": _join_unique(creators, ", "),
        "release_date": dates[0] if dates else "",
        "description": descriptions[0] if descriptions else "",
    }
    return make_candidate("epub_opf", source_ref, raw)


def _read_zip_member(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int = MAX_ARCHIVE_MEMBER_BYTES
) -> bytes | None:
    if info.is_dir() or info.file_size > limit:
        return None
    try:
        with archive.open(info) as handle:
            data = handle.read(limit + 1)
    except OSError, RuntimeError, ValueError, zipfile.BadZipFile, EOFError:
        return None
    if len(data) > limit:
        return None
    return data


def _epub_rootfile_name(archive: zipfile.ZipFile) -> str | None:
    names = {name.casefold(): name for name in archive.namelist()}
    container_name = names.get("meta-inf/container.xml")
    if container_name is not None:
        try:
            data = _read_zip_member(archive, archive.getinfo(container_name), MAX_XML_BYTES)
            if data:
                root = ET.fromstring(data)
                for node in root.iter():
                    if _local_name(node.tag) == "rootfile":
                        for key, value in node.attrib.items():
                            if _local_name(key) == "full-path" and value:
                                return str(value)
        except ET.ParseError, KeyError, ValueError, zipfile.BadZipFile:
            pass
    for name in archive.namelist():
        if name.casefold().endswith(".opf"):
            return name
    return None


def parse_epub_file(path: Path) -> LocalMetadataCandidate | None:
    """Read Dublin Core metadata from an EPUB archive without extracting it."""
    try:
        with zipfile.ZipFile(path) as archive:
            opf_name = _epub_rootfile_name(archive)
            if not opf_name:
                return None
            names = {name.casefold(): name for name in archive.namelist()}
            actual_name = names.get(opf_name.casefold(), opf_name)
            try:
                info = archive.getinfo(actual_name)
            except KeyError:
                return None
            data = _read_zip_member(archive, info, MAX_XML_BYTES)
            if not data:
                return None
            return parse_epub_opf(data, path.name)
    except OSError, zipfile.BadZipFile, ValueError:
        return None


def parse_comic_archive(path: Path) -> LocalMetadataCandidate | None:
    """Read ``ComicInfo.xml`` from a CBZ/ZIP archive without extracting it."""
    try:
        with zipfile.ZipFile(path) as archive:
            candidates = [
                info
                for info in archive.infolist()
                if not info.is_dir()
                and info.filename.rsplit("/", 1)[-1].casefold() == "comicinfo.xml"
            ]
            if not candidates:
                return None
            # Prefer the shallowest member (normally the archive root).
            candidates.sort(key=lambda info: (info.filename.count("/"), info.filename.casefold()))
            info = candidates[0]
            data = _read_zip_member(archive, info, MAX_XML_BYTES)
            if not data:
                return None
            source_ref = f"{path.name}!/{info.filename}"
            return parse_comic_info(data, source_ref)
    except OSError, zipfile.BadZipFile, ValueError:
        return None


# ---------------------------------------------------------------------- audio tags


def _u32le(data: bytes, offset: int) -> int | None:
    if offset < 0 or offset + 4 > len(data):
        return None
    return int.from_bytes(data[offset : offset + 4], "little")


def _parse_vorbis_comment_block(data: bytes) -> dict[str, list[str]]:
    """Parse a Vorbis comment block (vendor length + comments)."""
    offset = 0
    vendor_len = _u32le(data, offset)
    if vendor_len is None:
        return {}
    offset += 4
    if vendor_len > len(data) - offset:
        return {}
    offset += vendor_len
    count = _u32le(data, offset)
    if count is None or count > 4096:
        return {}
    offset += 4
    comments: dict[str, list[str]] = {}
    for _ in range(count):
        length = _u32le(data, offset)
        if length is None:
            break
        offset += 4
        if length > len(data) - offset:
            break
        raw = data[offset : offset + length]
        offset += length
        text = raw.decode("utf-8", errors="replace")
        if "=" not in text:
            continue
        key, value = text.split("=", 1)
        key = key.strip().upper()
        value = value.strip()
        if key and value:
            comments.setdefault(key, []).append(value)
    return comments


def _vorbis_fields(comments: dict[str, list[str]]) -> dict[str, object]:
    def first(*keys: str) -> str:
        for key in keys:
            values = comments.get(key)
            if values:
                return values[0]
        return ""

    def joined(*keys: str) -> str:
        values: list[str] = []
        for key in keys:
            values.extend(comments.get(key, ()))
        return _join_unique(values, ", ")

    album_artist = first("ALBUMARTIST", "ALBUM_ARTIST")
    artist = first("ARTIST")
    return {
        "title": first("TITLE"),
        "original_title": first("ORIGINALTITLE", "ORIGINAL_TITLE"),
        "creator": album_artist or artist,
        "release_date": first("DATE", "YEAR"),
        "description": first("DESCRIPTION", "COMMENT", "SUMMARY"),
        "artists": joined("ILLUSTRATOR", "COMPOSER", "ARRANGER", "ARTIST_ILLUSTRATOR"),
        "voice_actors": joined("VOICE_ACTOR", "VOICEACTOR", "CV", "PERFORMER", "ACTOR"),
    }


def _parse_id3_text(payload: bytes) -> str:
    if not payload:
        return ""
    encoding = payload[0]
    body = payload[1:]
    codec = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(encoding, "utf-8")
    try:
        text = body.decode(codec, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    return " ".join(text.replace("\x00", " ").split())


def _parse_id3_comment(payload: bytes) -> str:
    if len(payload) < 4:
        return ""
    encoding = payload[0]
    body = payload[4:]
    codec = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(encoding, "utf-8")
    try:
        text = body.decode(codec, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    return " ".join(text.replace("\x00", " ").split())


def _parse_mp3_tags(path: Path) -> dict[str, object] | None:
    frames: dict[str, list[str]] = {}
    found_tag = False
    try:
        with path.open("rb") as handle:
            header = handle.read(10)
            if len(header) == 10 and header.startswith(b"ID3"):
                found_tag = True
                version = header[3]
                flags = header[5]
                size = (
                    ((header[6] & 0x7F) << 21)
                    | ((header[7] & 0x7F) << 14)
                    | ((header[8] & 0x7F) << 7)
                    | (header[9] & 0x7F)
                )
                body = handle.read(min(size, MAX_AUDIO_TAG_BYTES))
                offset = 0
                if flags & 0x40 and len(body) >= 4:
                    if version >= 4:
                        ext_size = (
                            ((body[0] & 0x7F) << 21)
                            | ((body[1] & 0x7F) << 14)
                            | ((body[2] & 0x7F) << 7)
                            | (body[3] & 0x7F)
                        )
                        # ID3v2.4 extended header size includes its four-byte size field.
                        offset += max(0, ext_size)
                    elif version == 3:
                        # ID3v2.3 extended header size excludes its four-byte size field.
                        ext_size = int.from_bytes(body[:4], "big")
                        offset += 4 + max(0, ext_size)
                while offset + 10 <= len(body):
                    frame_id = body[offset : offset + 4]
                    if not frame_id.strip(b"\x00") or not re.fullmatch(rb"[A-Z0-9]{4}", frame_id):
                        break
                    if version >= 4:
                        frame_size = (
                            ((body[offset + 4] & 0x7F) << 21)
                            | ((body[offset + 5] & 0x7F) << 14)
                            | ((body[offset + 6] & 0x7F) << 7)
                            | (body[offset + 7] & 0x7F)
                        )
                    else:
                        frame_size = int.from_bytes(body[offset + 4 : offset + 8], "big")
                    if frame_size <= 0 or offset + 10 + frame_size > len(body):
                        break
                    frame_body = body[offset + 10 : offset + 10 + frame_size]
                    key = frame_id.decode("ascii")
                    if key in {"COMM", "USLT"}:
                        value = _parse_id3_comment(frame_body)
                    else:
                        value = _parse_id3_text(frame_body)
                    if value:
                        frames.setdefault(key, []).append(value)
                    offset += 10 + frame_size
            else:
                handle.seek(0, os.SEEK_END)
                length = handle.tell()
                if length >= 128:
                    handle.seek(-128, os.SEEK_END)
                    tail = handle.read(128)
                    if tail.startswith(b"TAG"):
                        found_tag = True
                        title_text = _decode_text(tail[3:33].rstrip(b"\x00 ")).strip()
                        artist_text = _decode_text(tail[33:63].rstrip(b"\x00 ")).strip()
                        year_text = _decode_text(tail[93:97].rstrip(b"\x00 ")).strip()
                        if title_text:
                            frames.setdefault("TIT2", []).append(title_text)
                        if artist_text:
                            frames.setdefault("TPE1", []).append(artist_text)
                        if year_text:
                            frames.setdefault("TYER", []).append(year_text)
    except OSError:
        return None
    if not found_tag:
        return None

    def first(*keys: str) -> str:
        for key in keys:
            values = frames.get(key)
            if values:
                return values[0]
        return ""

    def joined(*keys: str) -> str:
        values: list[str] = []
        for key in keys:
            values.extend(frames.get(key, ()))
        return _join_unique(values, ", ")

    album_artist = first("TPE2")
    artist = first("TPE1")
    return {
        "title": first("TIT2", "TT2"),
        "original_title": first("TOAL", "TOT", "TOTT"),
        "creator": album_artist or artist,
        "release_date": first("TDRC", "TDRL", "TYER"),
        "description": first("COMM", "USLT"),
        "artists": joined("TCOM", "TEXT"),
        "voice_actors": artist if album_artist and artist and album_artist != artist else "",
    }


def _parse_flac_tags(path: Path) -> dict[str, object] | None:
    try:
        with path.open("rb") as handle:
            if handle.read(4) != b"fLaC":
                return None
            for _ in range(64):
                header = handle.read(4)
                if len(header) < 4:
                    break
                is_last = bool(header[0] & 0x80)
                block_type = header[0] & 0x7F
                length = int.from_bytes(header[1:4], "big")
                if length < 0 or length > MAX_AUDIO_TAG_BYTES:
                    return None
                if block_type == 4:
                    payload = handle.read(length)
                    comments = _parse_vorbis_comment_block(payload)
                    return _vorbis_fields(comments) if comments else None
                handle.seek(length, os.SEEK_CUR)
                if is_last:
                    break
    except OSError:
        return None
    return None


def _parse_ogg_tags(path: Path) -> dict[str, object] | None:
    packets: list[bytes] = []
    current = bytearray()
    pages = 0
    try:
        with path.open("rb") as handle:
            while len(packets) < 2 and pages < 512:
                pages += 1
                header = handle.read(27)
                if len(header) < 27 or header[:4] != b"OggS":
                    break
                segments_count = header[26]
                table = handle.read(segments_count)
                if len(table) < segments_count:
                    break
                payload_size = sum(table)
                payload_bytes = handle.read(payload_size)
                if len(payload_bytes) < payload_size:
                    break
                offset = 0
                for lace in table:
                    if len(current) + lace > MAX_AUDIO_TAG_BYTES:
                        return None
                    current.extend(payload_bytes[offset : offset + lace])
                    offset += lace
                    if lace < 255:
                        packets.append(bytes(current))
                        current.clear()
                        if len(packets) >= 2:
                            break
    except OSError:
        return None
    if len(packets) < 2:
        return None
    comment_packet = packets[1]
    if comment_packet.startswith(b"\x03vorbis"):
        comment_packet = comment_packet[7:]
    elif comment_packet.startswith(b"OpusTags"):
        comment_packet = comment_packet[8:]
    elif comment_packet.startswith(b"vorbis"):
        comment_packet = comment_packet[6:]
    comments = _parse_vorbis_comment_block(comment_packet)
    return _vorbis_fields(comments) if comments else None


def _mp4_atom_text(field_name: str, data: bytes) -> str:
    del field_name
    text = data.decode("utf-8", errors="replace")
    return " ".join(text.replace("\x00", " ").split())


_MP4_FIELD_MAP = {
    b"\xa9nam": "title",
    b"\xa9ART": "artist",
    b"aART": "album_artist",
    b"\xa9day": "date",
    b"\xa9cmt": "comment",
    b"desc": "description",
    b"\xa9wrt": "composer",
}


def _parse_mp4_ilst(
    handle: BinaryIO, start: int, end: int, values: dict[str, str], depth: int
) -> None:
    if depth > 8:
        return
    position = start
    while position + 8 <= end:
        handle.seek(position)
        header = handle.read(8)
        if len(header) < 8:
            break
        size = int.from_bytes(header[:4], "big")
        atom_type = header[4:8]
        header_size = 8
        if size == 1:
            extended = handle.read(8)
            if len(extended) < 8:
                break
            size = int.from_bytes(extended, "big")
            header_size = 16
        elif size == 0:
            size = end - position
        if size < header_size or position + size > end:
            break
        data_start = position + header_size
        data_end = position + size
        if atom_type in {b"moov", b"udta", b"ilst"}:
            _parse_mp4_ilst(handle, data_start, data_end, values, depth + 1)
        elif atom_type == b"meta":
            _parse_mp4_ilst(handle, data_start + 4, data_end, values, depth + 1)
        elif atom_type in _MP4_FIELD_MAP:
            field_name = _MP4_FIELD_MAP[atom_type]
            child = data_start
            while child + 8 <= data_end:
                handle.seek(child)
                child_header = handle.read(8)
                if len(child_header) < 8:
                    break
                child_size = int.from_bytes(child_header[:4], "big")
                child_type = child_header[4:8]
                if child_size < 8 or child + child_size > data_end:
                    break
                if child_type == b"data" and child_size >= 16 and child_size <= MAX_TEXT_BYTES:
                    if child_size > 16:
                        # Skip the 4-byte type indicator and 4-byte locale.
                        handle.seek(8, os.SEEK_CUR)
                        payload = handle.read(child_size - 16)
                    else:
                        payload = b""
                    text = _mp4_atom_text(field_name, payload)
                    if text:
                        values.setdefault(field_name, text)
                child += child_size
        position += size


def _parse_mp4_tags(path: Path) -> dict[str, object] | None:
    raw_values: dict[str, str] = {}
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            file_end = handle.tell()
            _parse_mp4_ilst(handle, 0, file_end, raw_values, 0)
    except OSError:
        return None
    if not raw_values:
        return None
    album_artist = raw_values.get("album_artist", "")
    artist = raw_values.get("artist", "")
    return {
        "title": raw_values.get("title", ""),
        "creator": album_artist or artist,
        "release_date": raw_values.get("date", ""),
        "description": raw_values.get("comment", "") or raw_values.get("description", ""),
        "artists": raw_values.get("composer", ""),
        "voice_actors": artist if album_artist and artist and album_artist != artist else "",
    }


def _parse_wav_tags(path: Path) -> dict[str, object] | None:
    values: dict[str, str] = {}
    try:
        with path.open("rb") as handle:
            header = handle.read(12)
            if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                return None
            while True:
                chunk_header = handle.read(8)
                if len(chunk_header) < 8:
                    break
                chunk_id = chunk_header[:4]
                chunk_size = int.from_bytes(chunk_header[4:8], "little")
                if chunk_id == b"LIST" and chunk_size >= 4:
                    list_type = handle.read(4)
                    remaining = min(chunk_size - 4, MAX_AUDIO_TAG_BYTES)
                    if list_type == b"INFO":
                        payload = handle.read(remaining)
                        inner = 0
                        while inner + 8 <= len(payload):
                            sub_id = payload[inner : inner + 4]
                            sub_size = int.from_bytes(payload[inner + 4 : inner + 8], "little")
                            inner += 8
                            if sub_size > len(payload) - inner:
                                break
                            text = _decode_text(payload[inner : inner + sub_size].rstrip(b"\x00 "))
                            text = " ".join(text.split())
                            if text:
                                values.setdefault(sub_id.decode("ascii", errors="ignore"), text)
                            inner += sub_size + (sub_size % 2)
                    else:
                        handle.seek(remaining, os.SEEK_CUR)
                    # Skip any capped tail plus the RIFF word-alignment pad byte.
                    handle.seek(
                        (chunk_size - 4 - remaining) + (chunk_size % 2),
                        os.SEEK_CUR,
                    )
                else:
                    if chunk_size > MAX_AUDIO_TAG_BYTES:
                        break
                    handle.seek(chunk_size + (chunk_size % 2), os.SEEK_CUR)
    except OSError:
        return None
    if not values:
        return None
    return {
        "title": values.get("INAM", ""),
        "creator": values.get("IART", ""),
        "release_date": values.get("ICRD", ""),
        "description": values.get("ICMT", ""),
        "artists": values.get("IWRI", ""),
    }


def parse_audio_file(path: Path) -> LocalMetadataCandidate | None:
    """Read common audio tag formats without third-party tag libraries."""
    suffix = path.suffix.lower().lstrip(".")
    raw: dict[str, object] | None
    if suffix == "mp3":
        raw = _parse_mp3_tags(path)
    elif suffix == "flac":
        raw = _parse_flac_tags(path)
    elif suffix in {"ogg", "opus"}:
        raw = _parse_ogg_tags(path)
    elif suffix in {"m4a", "mp4", "m4b"}:
        raw = _parse_mp4_tags(path)
    elif suffix == "wav":
        raw = _parse_wav_tags(path)
    else:
        return None
    if not raw:
        return None
    return make_candidate("audio_tags", path.name, raw)


# ----------------------------------------------------------------------------- LRC


_LRC_HEADER = re.compile(r"^\s*\[(ti|ar|au|al|by|offset|re|ve):([^\]]*)\]\s*$", re.IGNORECASE)
_LRC_TIMED_LINE = re.compile(r"^\s*\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")


def parse_lrc(data: bytes, source_ref: str) -> LocalMetadataCandidate | None:
    """Read ``[ti:]`` / ``[ar:]`` / ``[au:]`` header tags from an LRC lyric file."""
    text = _decode_text(data[:MAX_LRC_BYTES])
    headers: dict[str, str] = {}
    for line in text.splitlines()[:60]:
        if _LRC_TIMED_LINE.match(line):
            break
        match = _LRC_HEADER.match(line)
        if match:
            key = match.group(1).casefold()
            value = " ".join(match.group(2).split())
            if value and key not in headers:
                headers[key] = value
    raw = {
        "title": headers.get("ti", ""),
        "creator": headers.get("ar", ""),
        "artists": headers.get("au", ""),
    }
    return make_candidate("lrc", source_ref, raw)


# --------------------------------------------------------------------------- cover


def _extension(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


def _scandir_files(directory: Path) -> dict[str, str]:
    """Return a casefolded-name -> actual-name map for top-level regular files."""
    files: dict[str, str] = {}
    try:
        with os.scandir(directory) as iterator:
            for entry in iterator:
                info = entry_stat(entry)
                if info is not None and stat.S_ISREG(info.st_mode):
                    files.setdefault(entry.name.casefold(), entry.name)
    except OSError:
        return {}
    return files


def discover_local_cover(
    item_path: Path,
    *,
    is_folder: bool,
    category: str = "",
    listing_cache: dict[Path, dict[str, str]] | None = None,
) -> str | None:
    """Return the local cover's relative path, without copying or changing it.

    Folder items look for top-level ``cover.*`` > ``folder.*`` > ``poster.*``;
    image albums fall back to their first top-level image in natural order.
    Single image items use their own image file as the cover.
    Other single-file items look for a same-stem sidecar image first
    (``Game.jpg``, ``Game-poster.png``).

    ``listing_cache`` lets one scan reuse a directory listing across many
    sibling items instead of rescanning the same folder per item.
    """

    def files_in(directory: Path) -> dict[str, str]:
        if listing_cache is not None and directory in listing_cache:
            return listing_cache[directory]
        files = _scandir_files(directory)
        if listing_cache is not None:
            listing_cache[directory] = files
        return files

    path = Path(item_path)
    if is_folder:
        if directory_stat(path) is None:
            return None
        files = files_in(path)
        for stem in COVER_STEM_PRIORITY:
            for extension in COVER_EXTENSION_PRIORITY:
                hit = files.get(f"{stem}.{extension}")
                if hit is not None:
                    return hit
        if category == "images":
            images = sorted(
                (name for name in files.values() if _extension(name) in IMAGE_EXTENSIONS),
                key=natural_key,
            )
            if images:
                return images[0]
        return None
    if regular_file_stat(path) is None:
        return None
    extension = _extension(path.name)
    if category == "images" and extension in IMAGE_EXTENSIONS:
        return path.name
    files = files_in(path.parent)
    stem = path.stem
    for suffix in ("", "-poster", "_poster", "-cover", "_cover"):
        for cover_extension in COVER_EXTENSION_PRIORITY:
            lookup = f"{stem}{suffix}.{cover_extension}".casefold()
            hit = files.get(lookup)
            if hit is not None:
                return hit
    return None


def resolve_local_cover_path(item_path: Path, *, is_folder: bool, relative: str) -> Path:
    """Resolve a stored relative local cover path back to a read-only path.

    Only a plain file name produced by :func:`discover_local_cover` is accepted,
    so a damaged or tampered database cannot point outside the item folder.
    """
    if (
        not isinstance(relative, str)
        or not relative
        or relative in {".", ".."}
        or "/" in relative
        or "\\" in relative
        or ":" in relative
        or Path(relative).name != relative
    ):
        raise ValueError("Local cover path must be a plain file name.")
    if is_folder:
        return item_path / relative
    return item_path.parent / relative
