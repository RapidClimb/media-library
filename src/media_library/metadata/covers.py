"""Cover storage, manual cover overrides, and deterministic cover resolution.

Cover priority is always:

1. manual cover chosen in the metadata dialog (stored as a normalized JPEG)
2. bound metadata-provider cover (existing ``provider_itemId.jpg``)
3. read-only local cover found beside the item (never copied or renamed)
4. placeholder (no path)

Provider and manual covers live under the app data directory; local covers are
returned as their original path so the UI can read them without modifying the
user's library.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from ..filesystem import regular_file_stat
from ..image_decode import ImageTooLargeError, open_image_bounded
from ..image_plugins import register_image_plugins
from .local_sources import resolve_local_cover_path

logger = logging.getLogger(__name__)
MAX_COVER_BYTES = 4 * 1024 * 1024
MAX_MANUAL_COVER_BYTES = 64 * 1024 * 1024
MAX_COVER_SIDE = 640
COVER_SOURCES: tuple[str, ...] = ("manual", "provider", "local", "none")

_SAFE_PART = re.compile(r"[^A-Za-z0-9_-]+")


class CoverError(RuntimeError):
    """A user-chosen image could not be stored as a cover."""


@dataclass(frozen=True, slots=True)
class ManualCoverRecord:
    item_id: int
    stored_filename: str
    source_path: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class CoverState:
    """Which cover source is active for one item and where it lives."""

    source: str
    path: str | None = None
    detail: str = ""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def cover_filename(provider_id: str, provider_item_id: str) -> str:
    """Return a safe, stable filename for one provider work's cached cover."""
    provider = _SAFE_PART.sub("_", str(provider_id).strip())[:24].strip("_") or "metadata"
    item = _SAFE_PART.sub("_", str(provider_item_id).strip())[:64].strip("_") or "item"
    return f"{provider}_{item}.jpg"


def manual_cover_filename(item_id: int) -> str:
    """Return the deterministic filename for an item's manual cover."""
    return f"manual_{int(item_id)}.jpg"


def _safe_stored_filename(filename: object) -> str | None:
    """Accept only a plain cover file name stored by earlier versions."""
    if not isinstance(filename, str):
        return None
    if (
        not filename
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
        or ":" in filename
        or Path(filename).name != filename
    ):
        return None
    return filename


def _store_cover_image(image: Image.Image, destination: Path) -> bool:
    destination = Path(destination)
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        converted = image.convert("RGB")
        converted.thumbnail((MAX_COVER_SIDE, MAX_COVER_SIDE), Image.Resampling.LANCZOS)
        destination.parent.mkdir(parents=True, exist_ok=True)
        converted.save(temporary, format="JPEG", quality=88)
        os.replace(temporary, destination)
        return True
    except UnidentifiedImageError, OSError, ValueError:
        logger.info("Could not decode or store cover image at %s", destination)
        return False
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def save_cover_jpeg(data: bytes, destination: Path) -> bool:
    """Validate image bytes, convert to RGB JPEG and atomically replace destination."""
    if not data or len(data) > MAX_COVER_BYTES:
        return False
    try:
        register_image_plugins()
        with open_image_bounded(BytesIO(data)) as image:
            image.load()
            if image.width <= 0 or image.height <= 0:
                return False
            return _store_cover_image(image, Path(destination))
    except (
        ImageTooLargeError,
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ):
        logger.info("Could not decode cover image bytes for %s", destination)
        return False


def _write_atomic_bytes(destination: Path, data: bytes) -> bool:
    destination = Path(destination)
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(data)
        os.replace(temporary, destination)
        return True
    except OSError:
        logger.info("Could not store cover image at %s", destination)
        return False
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def save_cover_from_path(source: Path, destination: Path) -> bool:
    """Read a user-selected image file and atomically write a normalized JPEG.

    The untrusted image decode and normalization run inside the W1 worker.
    """
    source = Path(source)
    try:
        if not source.is_file() or source.stat().st_size > MAX_MANUAL_COVER_BYTES:
            return False
        from ..media_parse import normalize_cover_isolated
        from ..media_worker_client import MediaWorkerError

        data = normalize_cover_isolated(source, max_side=MAX_COVER_SIDE, quality=88)
        return _write_atomic_bytes(Path(destination), data)
    except (
        ImageTooLargeError,
        UnidentifiedImageError,
        MediaWorkerError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ):
        logger.info("Could not decode manual cover image %s", source)
        return False


def resolve_cover_source(
    covers_dir: Path,
    *,
    manual_filename: str | None,
    provider_id: str | None,
    provider_item_id: str | None,
    local_relative: str | None,
    item_path: Path,
    is_folder: bool,
    available: bool,
) -> CoverState:
    """Resolve one item's active cover using the documented priority order."""
    if manual_filename:
        safe_manual = _safe_stored_filename(manual_filename)
        if safe_manual is not None:
            candidate = Path(covers_dir) / safe_manual
            if candidate.is_file():
                return CoverState(source="manual", path=str(candidate), detail=str(safe_manual))
    if provider_id and provider_item_id:
        candidate = Path(covers_dir) / cover_filename(str(provider_id), str(provider_item_id))
        if candidate.is_file():
            return CoverState(
                source="provider", path=str(candidate), detail=f"{provider_id}:{provider_item_id}"
            )
    if local_relative and available:
        local_candidate: Path | None = None
        try:
            local_candidate = resolve_local_cover_path(
                item_path, is_folder=is_folder, relative=str(local_relative)
            )
        except ValueError:
            pass
        if local_candidate is not None and regular_file_stat(local_candidate) is not None:
            return CoverState(source="local", path=str(local_candidate), detail=str(local_relative))
    return CoverState(source="none")


class CoverService:
    """Store manual covers and describe which cover source an item uses."""

    def __init__(self, database, paths) -> None:  # shared app services
        self.database = database
        self.paths = paths

    def manual_cover_record(self, item_id: int) -> ManualCoverRecord | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM item_manual_covers WHERE item_id = ?", (int(item_id),)
            ).fetchone()
        if row is None:
            return None
        return ManualCoverRecord(
            item_id=int(row["item_id"]),
            stored_filename=str(row["stored_filename"]),
            source_path=str(row["source_path"] or ""),
            updated_at=str(row["updated_at"]),
        )

    def manual_cover_path(self, item_id: int) -> Path | None:
        record = self.manual_cover_record(item_id)
        if record is None:
            return None
        filename = _safe_stored_filename(record.stored_filename)
        if filename is None:
            return None
        candidate = self.paths.covers_dir / filename
        return candidate if candidate.is_file() else None

    def set_manual_cover(self, item_id: int, source_path: str | Path) -> Path:
        """Copy/normalize a chosen image into the app's covers directory."""
        source = Path(source_path)
        if not source.is_file():
            raise CoverError("封面图片不存在或无法读取。")
        destination = self.paths.covers_dir / manual_cover_filename(item_id)
        if not save_cover_from_path(source, destination):
            raise CoverError("无法读取这张图片，请选择 PNG、JPEG、WebP、BMP 或 GIF 图片。")
        now = _utc_now()
        with self.database.connection() as connection:
            connection.execute(
                """
                INSERT INTO item_manual_covers (
                    item_id, stored_filename, source_path, updated_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    stored_filename = excluded.stored_filename,
                    source_path = excluded.source_path,
                    updated_at = excluded.updated_at
                """,
                (int(item_id), destination.name, str(source), now),
            )
            connection.commit()
        logger.info("Manual cover set for item %s", item_id)
        return destination

    def clear_manual_cover(self, item_id: int) -> bool:
        """Clear the manual override and remove its generated cover copy."""
        record = self.manual_cover_record(item_id)
        if record is None:
            return False
        with self.database.connection() as connection:
            connection.execute("DELETE FROM item_manual_covers WHERE item_id = ?", (int(item_id),))
            connection.commit()
        filename = _safe_stored_filename(record.stored_filename)
        generated = self.paths.covers_dir / filename if filename is not None else None
        try:
            if generated is not None and generated.parent == self.paths.covers_dir:
                generated.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove manual cover copy %s", generated)
        logger.info("Manual cover cleared for item %s", item_id)
        return True

    def clear_provider_covers(self) -> int:
        """Delete generated provider cover files, preserving manual covers and other files."""
        covers_dir = self.paths.covers_dir
        if not covers_dir.is_dir():
            return 0
        removed = 0
        for child in covers_dir.iterdir():
            if (
                child.is_file()
                and child.suffix.lower() == ".jpg"
                and not child.name.startswith("manual_")
            ):
                try:
                    child.unlink()
                    removed += 1
                except OSError:
                    logger.warning("Could not remove provider cover %s", child)
        return removed

    def describe(self, item) -> CoverState:  # LibraryItem-like object
        """Describe the active cover for ``item`` without modifying anything."""
        manual = self.manual_cover_record(int(item.id))
        local_row = None
        with self.database.connection() as connection:
            local_row = connection.execute(
                "SELECT relative_path FROM item_local_covers WHERE item_id = ?",
                (int(item.id),),
            ).fetchone()
            link_row = connection.execute(
                "SELECT provider_id, provider_item_id FROM item_metadata_links WHERE item_id = ?",
                (int(item.id),),
            ).fetchone()
        available = (
            getattr(item, "availability", "available") == "available"
            and Path(str(item.full_path)).exists()
        )
        return resolve_cover_source(
            self.paths.covers_dir,
            manual_filename=manual.stored_filename if manual is not None else None,
            provider_id=str(link_row["provider_id"]) if link_row is not None else None,
            provider_item_id=str(link_row["provider_item_id"]) if link_row is not None else None,
            local_relative=str(local_row["relative_path"]) if local_row is not None else None,
            item_path=Path(str(item.full_path)),
            is_folder=str(getattr(item, "kind", "")) == "folder",
            available=available,
        )


__all__ = [
    "COVER_SOURCES",
    "CoverError",
    "CoverService",
    "CoverState",
    "ManualCoverRecord",
    "cover_filename",
    "manual_cover_filename",
    "resolve_cover_source",
    "save_cover_from_path",
    "save_cover_jpeg",
]
