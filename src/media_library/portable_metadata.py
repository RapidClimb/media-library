"""Read-only portable metadata export: XMP sidecars plus a manifest.

The package mirrors catalog item paths relative to each library root under a
deduplicated root-folder name. It only writes export copies; source media
files are never opened, moved, or modified, and fields that are empty in the
library are omitted instead of being guessed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .database import Database
from .json_store import write_json_atomic
from .metadata.models import METADATA_FIELDS

PORTABLE_EXPORT_FORMAT = "media-library-portable-metadata"
PORTABLE_EXPORT_VERSION = 1
XMP_SIDECAR_SUFFIX = ".xmp"

EXPORTED_FIELDS: tuple[str, ...] = (
    "title",
    "description",
    "creator",
    "original_title",
    "release_date",
    "artists",
    "voice_actors",
    "rating",
    "tags",
)

_ORIGIN_PRIORITY = ("manual", "local", "provider")
_OPTIONAL_METADATA_FIELDS = (
    "description",
    "creator",
    "original_title",
    "release_date",
    "artists",
    "voice_actors",
)
_FORBIDDEN_SEGMENT_CHARS = frozenset('<>:"/\\|?*')
_NS_X = "adobe:ns:meta/"
_NS_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_NS_DC = "http://purl.org/dc/elements/1.1/"
_NS_XMP = "http://ns.adobe.com/xap/1.0/"
_NS_ML = "https://media-library.app/ns/1.0/"
_NS_XML = "http://www.w3.org/XML/1998/namespace"
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

for _prefix, _namespace in (
    ("x", _NS_X),
    ("rdf", _NS_RDF),
    ("dc", _NS_DC),
    ("xmp", _NS_XMP),
    ("ml", _NS_ML),
):
    ET.register_namespace(_prefix, _namespace)


@dataclass(frozen=True, slots=True)
class PortableExportResult:
    package: Path
    archive: bool
    roots: int
    items: int
    sidecars: int
    skipped: int
    fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _RootInfo:
    root_id: int
    folder: str
    category: str
    volume_serial: str
    relative_path: str


@dataclass(frozen=True, slots=True)
class _PreparedItem:
    entry: dict[str, object]
    payload: bytes


def _safe_root_folder(
    root_id: int, category: str, relative_path: str, known_path: str, used: set[str]
) -> str:
    candidate = Path(known_path).name if known_path else ""
    if not candidate:
        normalized = str(relative_path or "").replace("\\", "/").rstrip("/")
        candidate = normalized.split("/")[-1] if normalized else ""
    if not candidate:
        candidate = str(category or "root")
    cleaned = (
        "".join(
            "_" if char in _FORBIDDEN_SEGMENT_CHARS or ord(char) < 32 else char
            for char in candidate
        )
        .strip()
        .rstrip(".")
    )
    if not cleaned or cleaned in (".", ".."):
        cleaned = f"root-{root_id}"
    base = cleaned
    counter = 2
    while cleaned.casefold() in used:
        cleaned = f"{base}-{counter}"
        counter += 1
    used.add(cleaned.casefold())
    return cleaned


def _safe_relative_path(value: object) -> str | None:
    raw = str(value or "")
    if not raw or "\x00" in raw:
        return None
    normalized = raw.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        return None
    normalized = normalized.rstrip("/")
    if not normalized:
        return None
    parts = normalized.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return None
        if _CONTROL_CHARS.search(part):
            return None
        if any(char in _FORBIDDEN_SEGMENT_CHARS for char in part):
            return None
        if part != part.rstrip(" ."):
            return None
    return "/".join(parts)


def _alt_value(description: ET.Element, tag: str, text: str) -> None:
    container = ET.SubElement(description, f"{{{_NS_DC}}}{tag}")
    alt = ET.SubElement(container, f"{{{_NS_RDF}}}Alt")
    item = ET.SubElement(alt, f"{{{_NS_RDF}}}li", {f"{{{_NS_XML}}}lang": "x-default"})
    item.text = text


def _seq_value(description: ET.Element, tag: str, values: Sequence[str]) -> None:
    container = ET.SubElement(description, f"{{{_NS_DC}}}{tag}")
    seq = ET.SubElement(container, f"{{{_NS_RDF}}}Seq")
    for value in values:
        item = ET.SubElement(seq, f"{{{_NS_RDF}}}li")
        item.text = value


def _bag_value(description: ET.Element, tag: str, values: Sequence[str]) -> None:
    container = ET.SubElement(description, f"{{{_NS_DC}}}{tag}")
    bag = ET.SubElement(container, f"{{{_NS_RDF}}}Bag")
    for value in values:
        item = ET.SubElement(bag, f"{{{_NS_RDF}}}li")
        item.text = value


def build_xmp_packet(
    *,
    title: str,
    description: str | None = None,
    creator: str | None = None,
    original_title: str | None = None,
    release_date: str | None = None,
    artists: str | None = None,
    voice_actors: str | None = None,
    rating: int | None = None,
    tags: Sequence[str] = (),
) -> bytes:
    """Serialize the confirmed fields of one item as an XMP RDF/XML packet."""
    root = ET.Element(f"{{{_NS_X}}}xmpmeta")
    rdf = ET.SubElement(root, f"{{{_NS_RDF}}}RDF")
    description_element = ET.SubElement(
        rdf, f"{{{_NS_RDF}}}Description", {f"{{{_NS_RDF}}}about": ""}
    )
    _alt_value(description_element, "title", title)
    if description:
        _alt_value(description_element, "description", description)
    if creator:
        _seq_value(description_element, "creator", [creator])
    if release_date:
        _seq_value(description_element, "date", [release_date])
    if tags:
        _bag_value(description_element, "subject", tags)
    if rating is not None:
        rating_element = ET.SubElement(description_element, f"{{{_NS_XMP}}}Rating")
        rating_element.text = str(rating)
    if original_title:
        ET.SubElement(description_element, f"{{{_NS_ML}}}originalTitle").text = original_title
    if artists:
        ET.SubElement(description_element, f"{{{_NS_ML}}}artists").text = artists
    if voice_actors:
        ET.SubElement(description_element, f"{{{_NS_ML}}}voiceActors").text = voice_actors
    xml_text = ET.tostring(root, encoding="unicode")
    packet = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        f"{xml_text}\n"
        '<?xpacket end="w"?>\n'
    )
    return packet.encode("utf-8")


def _read_tables(
    database: Database,
) -> tuple[list[sqlite3.Row], list[sqlite3.Row], list[sqlite3.Row], list[sqlite3.Row]]:
    connection = database.connect()
    try:
        connection.execute("BEGIN")
        roots = connection.execute(
            """
            SELECT id, category, volume_serial, relative_path, last_known_path
            FROM library_roots ORDER BY id
            """
        ).fetchall()
        items = connection.execute(
            """
            SELECT id, root_id, relative_path, name, title, category, kind, rating, is_missing
            FROM library_items WHERE is_ignored = 0
            ORDER BY root_id, relative_path, id
            """
        ).fetchall()
        field_rows = connection.execute(
            "SELECT item_id, field, origin, value FROM item_metadata_fields"
        ).fetchall()
        tag_rows = connection.execute(
            """
            SELECT item_tags.item_id AS item_id, tags.name AS name
            FROM item_tags JOIN tags ON tags.id = item_tags.tag_id
            ORDER BY tags.name COLLATE NOCASE, tags.name, tags.id
            """
        ).fetchall()
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return roots, items, field_rows, tag_rows


def _effective_fields(field_rows: Sequence[sqlite3.Row]) -> dict[int, dict[str, str]]:
    values: dict[int, dict[str, dict[str, str]]] = {}
    for row in field_rows:
        field_name = str(row["field"] or "")
        origin = str(row["origin"] or "")
        if field_name not in METADATA_FIELDS or origin not in _ORIGIN_PRIORITY:
            continue
        item_id = int(row["item_id"])
        text = str(row["value"] or "").strip()
        if not text:
            continue
        values.setdefault(item_id, {}).setdefault(field_name, {})[origin] = text
    effective: dict[int, dict[str, str]] = {}
    for item_id, by_field in values.items():
        chosen: dict[str, str] = {}
        for field_name, by_origin in by_field.items():
            for origin in _ORIGIN_PRIORITY:
                if origin in by_origin:
                    chosen[field_name] = by_origin[origin]
                    break
        effective[item_id] = chosen
    return effective


def _prepare_items(
    items: Sequence[sqlite3.Row],
    roots: Mapping[int, _RootInfo],
    effective: Mapping[int, Mapping[str, str]],
    tags: Mapping[int, Sequence[str]],
) -> tuple[list[_PreparedItem], list[dict[str, object]], dict[int, int]]:
    prepared: list[_PreparedItem] = []
    skipped: list[dict[str, object]] = []
    counts: dict[int, int] = {}
    used_sidecars: set[str] = set()
    for row in items:
        item_id = int(row["id"])
        root_id = int(row["root_id"])
        root = roots.get(root_id)
        relative = _safe_relative_path(row["relative_path"])
        if relative is None:
            skipped.append({"item_id": item_id, "reason": "unsafe relative path"})
            continue
        if root is None:
            skipped.append({"item_id": item_id, "reason": "missing library root"})
            continue
        sidecar = f"{root.folder}/{relative}{XMP_SIDECAR_SUFFIX}"
        if sidecar.casefold() in used_sidecars:
            skipped.append({"item_id": item_id, "reason": "duplicate sidecar path"})
            continue
        used_sidecars.add(sidecar.casefold())

        fields = effective.get(item_id, {})
        title = str(fields.get("title") or row["title"] or row["name"] or "").strip()
        if not title:
            skipped.append({"item_id": item_id, "reason": "missing title"})
            continue
        optional: dict[str, str] = {}
        included: list[str] = ["title"]
        for field_name in _OPTIONAL_METADATA_FIELDS:
            value = str(fields.get(field_name) or "").strip()
            if value:
                optional[field_name] = value
                included.append(field_name)
        rating = int(row["rating"] or 0)
        rating_value = rating if 1 <= rating <= 5 else None
        if rating_value is not None:
            included.append("rating")
        item_tags = list(tags.get(item_id, ()))
        if item_tags:
            included.append("tags")
        order = {name: index for index, name in enumerate(EXPORTED_FIELDS)}
        included.sort(key=lambda name: order[name])

        payload = build_xmp_packet(
            title=title,
            description=optional.get("description"),
            creator=optional.get("creator"),
            original_title=optional.get("original_title"),
            release_date=optional.get("release_date"),
            artists=optional.get("artists"),
            voice_actors=optional.get("voice_actors"),
            rating=rating_value,
            tags=item_tags,
        )
        entry: dict[str, object] = {
            "item_id": item_id,
            "root_folder": root.folder,
            "category": str(row["category"] or root.category),
            "relative_path": relative,
            "kind": str(row["kind"] or ""),
            "missing": bool(row["is_missing"]),
            "sidecar": sidecar,
            "fields": included,
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        prepared.append(_PreparedItem(entry=entry, payload=payload))
        counts[root_id] = counts.get(root_id, 0) + 1
    return prepared, skipped, counts


def _manifest_bytes(manifest: Mapping[str, object]) -> bytes:
    return (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _write_sidecars(directory: Path, prepared: Sequence[_PreparedItem]) -> None:
    for item in prepared:
        target = directory / str(item.entry["sidecar"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(item.payload)


def _write_directory_package(
    destination: Path,
    manifest: Mapping[str, object],
    prepared: Sequence[_PreparedItem],
) -> None:
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        if temporary.exists():
            if temporary.is_dir():
                raise OSError(f"temporary export path already exists: {temporary}")
            temporary.unlink()
        temporary.mkdir(parents=True)
        _write_sidecars(temporary, prepared)
        write_json_atomic(temporary / "manifest.json", manifest)
        os.replace(temporary, destination)
    except BaseException:
        if temporary.is_dir():
            for path in sorted(
                temporary.rglob("*"), key=lambda item: len(item.parts), reverse=True
            ):
                try:
                    path.unlink() if path.is_file() else path.rmdir()
                except OSError:
                    pass
            try:
                temporary.rmdir()
            except OSError:
                pass
        elif temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass
        raise


def _write_zip_package(
    destination: Path,
    manifest: Mapping[str, object],
    prepared: Sequence[_PreparedItem],
) -> None:
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", _manifest_bytes(manifest))
            for item in prepared:
                archive.writestr(str(item.entry["sidecar"]), item.payload)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_portable_package(
    database: Database,
    destination: Path,
    *,
    archive: bool = False,
) -> PortableExportResult:
    """Write a portable metadata package to a new directory or ZIP file."""
    from .errors import BackupError

    target = Path(destination)
    if target.exists():
        raise BackupError(f"Export destination already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        root_rows, item_rows, field_rows, tag_rows = _read_tables(database)
        used_folders: set[str] = set()
        roots = {
            int(row["id"]): _RootInfo(
                root_id=int(row["id"]),
                folder=_safe_root_folder(
                    int(row["id"]),
                    str(row["category"] or ""),
                    str(row["relative_path"] or ""),
                    str(row["last_known_path"] or ""),
                    used_folders,
                ),
                category=str(row["category"] or ""),
                volume_serial=str(row["volume_serial"] or "").upper(),
                relative_path=str(row["relative_path"] or ""),
            )
            for row in root_rows
        }
        tags: dict[int, list[str]] = {}
        for row in tag_rows:
            item_id = int(row["item_id"])
            name = str(row["name"] or "").strip()
            if name:
                tags.setdefault(item_id, []).append(name)
        for item_id, names in tags.items():
            tags[item_id] = sorted(set(names), key=lambda value: (value.casefold(), value))
        prepared, skipped, counts = _prepare_items(
            item_rows, roots, _effective_fields(field_rows), tags
        )
        root_entries: list[dict[str, object]] = [
            {
                "folder": root.folder,
                "category": root.category,
                "volume_serial": root.volume_serial,
                "relative_path": root.relative_path,
                "item_count": counts[root.root_id],
            }
            for root in roots.values()
            if counts.get(root.root_id, 0) > 0
        ]
        manifest: dict[str, object] = {
            "format": PORTABLE_EXPORT_FORMAT,
            "version": PORTABLE_EXPORT_VERSION,
            "app_version": __version__,
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "sidecar_suffix": XMP_SIDECAR_SUFFIX,
            "fields": list(EXPORTED_FIELDS),
            "roots": root_entries,
            "items": [item.entry for item in prepared],
            "skipped": skipped,
        }
        if archive:
            _write_zip_package(target, manifest, prepared)
        else:
            _write_directory_package(target, manifest, prepared)
        return PortableExportResult(
            package=target,
            archive=archive,
            roots=len(root_entries),
            items=len(item_rows),
            sidecars=len(prepared),
            skipped=len(skipped),
            fields=EXPORTED_FIELDS,
        )
    except Exception as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"Could not export portable metadata package: {exc}") from exc
