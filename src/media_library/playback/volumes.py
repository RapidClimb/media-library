"""Per-file playback volume memory kept outside the library database.

The store is a small JSON document under ``data/playback_volumes.json``. Keys
are canonical absolute media paths (case-normalized on Windows), values are
integers in ``0..100``. It is intentionally not part of the database or its
backup/export tables: volume is a local playback preference that can be
discarded without affecting the library catalog.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path

from ..json_store import preserve_unreadable_json, write_json_atomic
from ..path_identity import canonical_key

logger = logging.getLogger(__name__)

DEFAULT_VOLUME = 80
MIN_VOLUME = 0
MAX_VOLUME = 100
MAX_ENTRIES = 2000
STORE_VERSION = 1


class PlaybackVolumeStore:
    """Remember one volume level per media file with atomic persistence."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._volumes: dict[str, int] | None = None
        self.last_error: str | None = None
        self._unreadable = False
        self._unreadable_error = "invalid"

    def _load(self) -> dict[str, int]:
        if self._volumes is not None:
            return self._volumes
        self._unreadable = False
        volumes: dict[str, int] = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except OSError, UnicodeDecodeError, json.JSONDecodeError:
                self.last_error = "read"
                self._unreadable = True
                self._unreadable_error = "read"
                logger.warning("Could not read playback volume memory; using defaults")
                raw = None
            if isinstance(raw, Mapping):
                version = raw.get("version")
                if (
                    isinstance(version, bool)
                    or not isinstance(version, int)
                    or version != STORE_VERSION
                ):
                    self.last_error = "invalid"
                    self._unreadable = True
                    logger.warning("Ignoring playback volume memory with unsupported version")
                    raw = {}
                else:
                    entries = raw.get("volumes")
                    if isinstance(entries, Mapping):
                        for key, value in entries.items():
                            if not isinstance(key, str) or not key:
                                continue
                            if isinstance(value, bool) or not isinstance(value, int):
                                continue
                            if MIN_VOLUME <= value <= MAX_VOLUME:
                                try:
                                    volumes[canonical_key(key)] = value
                                except OSError, ValueError:
                                    continue
                    elif raw:
                        self.last_error = "invalid"
                        self._unreadable = True
                        logger.warning("Ignoring playback volume memory with an unexpected layout")
            elif raw is not None:
                self.last_error = "invalid"
                self._unreadable = True
                logger.warning("Ignoring playback volume memory with an unexpected root type")
        self._volumes = volumes
        return volumes

    def reload(self) -> None:
        """Forget the in-memory cache after the backing JSON file is replaced."""
        self._volumes = None
        self.last_error = None
        self._unreadable = False
        self._unreadable_error = "invalid"

    def get(self, media_path: Path | str) -> int | None:
        """Return the remembered volume for *media_path*, or None if unknown."""
        volumes = self._load()
        key = canonical_key(media_path)
        return volumes.get(key)

    def set(self, media_path: Path | str, volume: int) -> int:
        """Remember *volume* (clamped to 0–100) for *media_path* and persist it."""
        volumes = self._load()
        clamped = max(MIN_VOLUME, min(MAX_VOLUME, int(round(float(volume)))))
        key = canonical_key(media_path)
        if key in volumes:
            del volumes[key]
        volumes[key] = clamped
        while len(volumes) > MAX_ENTRIES:
            oldest = next(iter(volumes))
            del volumes[oldest]
        self._save(volumes)
        return clamped

    def clear(self, media_path: Path | str) -> bool:
        """Forget the remembered volume for *media_path*; return whether it existed."""
        volumes = self._load()
        key = canonical_key(media_path)
        if key not in volumes:
            return False
        del volumes[key]
        self._save(volumes)
        return True

    def _save(self, volumes: dict[str, int]) -> None:
        if self._unreadable:
            try:
                preserve_unreadable_json(self.path)
            except OSError as exc:
                self.last_error = self._unreadable_error
                logger.warning(
                    "Could not preserve unreadable volume memory; refusing to overwrite: %s",
                    exc,
                )
                return
            self._unreadable = False
            self._unreadable_error = "invalid"
        self.last_error = None
        payload = {"version": STORE_VERSION, "volumes": volumes}
        try:
            write_json_atomic(self.path, payload)
        except OSError as exc:
            self.last_error = str(exc)
            logger.warning("Could not write playback volume memory at %s: %s", self.path, exc)

    def __len__(self) -> int:
        return len(self._load())


__all__ = [
    "DEFAULT_VOLUME",
    "MAX_ENTRIES",
    "MAX_VOLUME",
    "MIN_VOLUME",
    "STORE_VERSION",
    "PlaybackVolumeStore",
]
