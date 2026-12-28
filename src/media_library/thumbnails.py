"""Lazy, content-aware thumbnail cache for cover images."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .cache_contract import THUMBNAIL_CACHE_VERSION
from .image_decode import ImageTooLargeError, open_image_bounded
from .image_plugins import register_image_plugins

logger = logging.getLogger(__name__)

DEFAULT_THUMBNAIL_WIDTH = 480
DEFAULT_THUMBNAIL_HEIGHT = 270
_THUMBNAIL_VERSION = THUMBNAIL_CACHE_VERSION


class ThumbnailCache:
    """Create small JPEG thumbnails next to the library database and reuse them."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self._inflight_lock = threading.Lock()
        self._inflight: dict[str, threading.Event] = {}

    def get_or_create(
        self,
        source_path: str | Path,
        *,
        max_width: int = DEFAULT_THUMBNAIL_WIDTH,
        max_height: int = DEFAULT_THUMBNAIL_HEIGHT,
    ) -> Path | None:
        source = Path(source_path)
        try:
            stat = source.stat()
        except OSError:
            return None
        if not source.is_file():
            return None
        resolved = source.resolve()
        key = (
            f"{resolved}|{stat.st_mtime_ns}|{stat.st_size}|"
            f"{max(1, max_width)}x{max(1, max_height)}|v{_THUMBNAIL_VERSION}"
        )
        name = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32] + ".jpg"
        target = self.directory / name
        if target.is_file():
            if self._is_valid_thumbnail(target):
                return target
            logger.warning("Discarding corrupt thumbnail cache entry %s", target)
            try:
                target.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove corrupt thumbnail %s", target)
        target_key = str(target)
        with self._inflight_lock:
            inflight = self._inflight.get(target_key)
            if inflight is None:
                inflight = threading.Event()
                self._inflight[target_key] = inflight
                owner = True
            else:
                owner = False
        if not owner:
            # Single-flight: concurrent cover/paint workers wait for the one
            # decoder instead of racing to produce the same thumbnail.
            inflight.wait(timeout=30.0)
            return target if target.is_file() else None
        temporary = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            register_image_plugins()
            with open_image_bounded(source) as source_image:
                image = ImageOps.exif_transpose(source_image).convert("RGB")
                image.thumbnail(
                    (max(1, max_width), max(1, max_height)),
                    Image.Resampling.LANCZOS,
                )
                self.directory.mkdir(parents=True, exist_ok=True)
                image.save(temporary, "JPEG", quality=84, optimize=True)
            os.replace(temporary, target)
        except (
            ImageTooLargeError,
            Image.DecompressionBombError,
            UnidentifiedImageError,
            OSError,
            ValueError,
        ):
            logger.warning("Could not create a thumbnail for %s", source, exc_info=True)
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        finally:
            with self._inflight_lock:
                self._inflight.pop(target_key, None)
            inflight.set()
        return target

    @staticmethod
    def _is_valid_thumbnail(path: Path) -> bool:
        try:
            with open_image_bounded(path) as cached:
                cached.load()
                return cached.format == "JPEG"
        except (
            ImageTooLargeError,
            Image.DecompressionBombError,
            UnidentifiedImageError,
            OSError,
            ValueError,
        ):
            return False

    def clear(self) -> int:
        """Delete generated thumbnails only; source covers remain untouched."""
        if not self.directory.is_dir():
            return 0
        count = 0
        for child in self.directory.iterdir():
            if child.is_file() and child.suffix.lower() in {".jpg", ".jpeg"}:
                try:
                    child.unlink()
                    count += 1
                except OSError:
                    logger.warning("Could not delete thumbnail %s", child)
        return count
