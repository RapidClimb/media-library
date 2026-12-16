"""Deterministic local file names and JPEG storage for metadata covers."""

from __future__ import annotations

import logging
import os
import re
import threading
from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)
MAX_COVER_BYTES = 4 * 1024 * 1024
MAX_COVER_SIDE = 640

_SAFE_PART = re.compile(r"[^A-Za-z0-9_-]+")


def cover_filename(provider_id: str, provider_item_id: str) -> str:
    """Return a safe, stable filename for one provider work's cached cover."""
    provider = _SAFE_PART.sub("_", str(provider_id).strip())[:24].strip("_") or "metadata"
    item = _SAFE_PART.sub("_", str(provider_item_id).strip())[:64].strip("_") or "item"
    return f"{provider}_{item}.jpg"


def save_cover_jpeg(data: bytes, destination: Path) -> bool:
    """Validate image bytes, convert to RGB JPEG and atomically replace destination."""
    if not data or len(data) > MAX_COVER_BYTES:
        return False
    destination = Path(destination)
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        with Image.open(BytesIO(data)) as image:
            image.load()
            if image.width <= 0 or image.height <= 0:
                return False
            converted = image.convert("RGB")
            converted.thumbnail((MAX_COVER_SIDE, MAX_COVER_SIDE), Image.Resampling.LANCZOS)
            destination.parent.mkdir(parents=True, exist_ok=True)
            converted.save(temporary, format="JPEG", quality=88)
        os.replace(temporary, destination)
        return True
    except (UnidentifiedImageError, OSError, ValueError):
        logger.info("Could not decode or store cover image at %s", destination)
        return False
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
