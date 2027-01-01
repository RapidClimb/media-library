"""Non-blocking cover/icon artwork loading for painted library cards.

The delegate's paint path must never touch the filesystem or decode images:
on a cache miss it paints its placeholder, asks this loader for the target
size, and repaints when a queued worker delivers the scaled QImage.  Workers
only return small images; QPixmap conversion and cache mutation stay on the
GUI thread.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from ..cache_contract import COVER_ART_MEMORY_CACHE_VERSION
from ..tasks.jobs import JobContext, JobEvent, JobManager, JobSpec

if TYPE_CHECKING:
    from ..thumbnails import ThumbnailCache

logger = logging.getLogger(__name__)

COVER_CACHE_LIMIT = 64
COVER_REVALIDATE_SECONDS = 2.0
COVER_JOB_GROUP = "cover_art"
COVER_JOB_LIMIT = 2


@dataclass(frozen=True, slots=True)
class _CoverKey:
    source: str
    width: int
    height: int
    fit: str
    use_thumbnail: bool
    device_pixel_ratio: float = 1.0
    cache_version: str = ""


@dataclass(slots=True)
class _CacheEntry:
    pixmap: QPixmap
    signature: tuple[int, int]
    checked_at: float


@dataclass(frozen=True, slots=True)
class _Request:
    key: _CoverKey
    known_signature: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class _DecodeResult:
    key: _CoverKey
    signature: tuple[int, int]
    image: QImage | None
    unchanged: bool = False


def _normalise_source(source: str | Path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(source)))


def _fit_image(image: QImage, width: int, height: int, fit: str) -> QImage | None:
    target = QSize(max(1, int(width)), max(1, int(height)))
    if fit == "cover":
        scaled = image.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        if scaled.isNull():
            return None
        left = max(0, (scaled.width() - target.width()) // 2)
        top = max(0, (scaled.height() - target.height()) // 2)
        if scaled.width() != target.width() or scaled.height() != target.height():
            return scaled.copy(left, top, target.width(), target.height())
        return scaled
    if fit == "contain":
        return image.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    raise ValueError(f"Unknown cover fit mode: {fit!r}")


_TRUSTED_ICON_MAX_BYTES = 4 * 1024 * 1024


def _is_trusted_icon_source(source: Path) -> bool:
    """True only for bundled brand assets or app-normalised bookmark icons."""
    from .branding import BRANDING_DIR

    try:
        candidate = source.resolve()
        if candidate.parent == BRANDING_DIR.resolve():
            if candidate.suffix.lower() not in {".png", ".ico"}:
                return False
        elif candidate.parent.name == "bookmark_icons" and candidate.suffix.lower() == ".png":
            pass
        else:
            return False
        return candidate.stat().st_size <= _TRUSTED_ICON_MAX_BYTES
    except OSError:
        return False


def decode_cover_art(
    source: Path,
    width: int,
    height: int,
    *,
    fit: str,
    use_thumbnail: bool,
    thumbnails: ThumbnailCache | None,
) -> QImage | None:
    """Decode and resize one cover/icon; safe to call from a worker thread.

    Collection covers always decode the bounded thumbnail produced by the
    worker; a missing/failed thumbnail never falls back to Qt decoding the
    original media.  ``use_thumbnail=False`` is reserved for small trusted
    bundled/bookmark icons.
    """
    if use_thumbnail:
        if thumbnails is None:
            return None
        try:
            thumbnail = thumbnails.get_or_create(source)
        except Exception:
            logger.debug("Could not prepare cover thumbnail for %s", source, exc_info=True)
            return None
        if thumbnail is None:
            return None
        image = QImage(str(Path(thumbnail)))
    else:
        if not _is_trusted_icon_source(source):
            return None
        image = QImage(str(source))
    if image.isNull():
        return None
    return _fit_image(image, width, height, fit)


class CoverArtLoader(QObject):
    """Queue artwork decoding off the GUI thread and cache scaled QPixmaps.

    ``lookup`` is a synchronous memory-cache read (plus a non-blocking request
    on a miss).  Source signatures are validated at most once per
    ``revalidate_seconds`` in a worker, so a changed/missing cover still
    refreshes without any filesystem call during paint.
    """

    changed = Signal()

    def __init__(
        self,
        thumbnails: ThumbnailCache | None = None,
        parent: QObject | None = None,
        *,
        cache_limit: int = COVER_CACHE_LIMIT,
        revalidate_seconds: float = COVER_REVALIDATE_SECONDS,
        group_limit: int = COVER_JOB_LIMIT,
    ) -> None:
        super().__init__(parent)
        self._thumbnails = thumbnails
        self._cache_limit = max(1, int(cache_limit))
        self._revalidate_seconds = max(0.0, float(revalidate_seconds))
        self._group_limit = max(1, int(group_limit))
        self._cache: OrderedDict[_CoverKey, _CacheEntry] = OrderedDict()
        self._requests: dict[str, _Request] = {}
        self._generation = 0
        self._job_seq = 0
        self._jobs = JobManager(self)
        self._jobs.event.connect(self._on_job_event)

    @property
    def thumbnails(self) -> ThumbnailCache | None:
        return self._thumbnails

    @thumbnails.setter
    def thumbnails(self, value: ThumbnailCache | None) -> None:
        if value is self._thumbnails:
            return
        self._thumbnails = value
        self.invalidate()

    def lookup(
        self,
        source: str | Path,
        width: int,
        height: int,
        *,
        fit: str = "cover",
        use_thumbnail: bool = True,
        device_pixel_ratio: float = 1.0,
    ) -> QPixmap | None:
        """Return cached artwork immediately; never wait for I/O or decoding.

        ``width`` / ``height`` are logical device-independent pixels; decode
        dimensions are multiplied by ``device_pixel_ratio`` so high-DPI
        screens get a crisp source image instead of an upscaled blur.
        """
        if fit not in {"cover", "contain"}:
            raise ValueError(f"Unknown cover fit mode: {fit!r}")
        dpr = max(0.5, min(4.0, float(device_pixel_ratio or 1.0)))
        physical_width = max(1, int(round(max(1, int(width)) * dpr)))
        physical_height = max(1, int(round(max(1, int(height)) * dpr)))
        key = _CoverKey(
            source=_normalise_source(source),
            width=physical_width,
            height=physical_height,
            fit=fit,
            use_thumbnail=bool(use_thumbnail),
            device_pixel_ratio=round(dpr, 4),
            cache_version=COVER_ART_MEMORY_CACHE_VERSION,
        )
        now = time.monotonic()
        entry = self._cache.get(key)
        if entry is None:
            self._schedule(key, known_signature=None)
            return None
        self._cache.move_to_end(key)
        if self._revalidate_seconds > 0.0 and now - entry.checked_at >= self._revalidate_seconds:
            self._schedule(key, known_signature=entry.signature)
        return entry.pixmap if not entry.pixmap.isNull() else None

    def invalidate(self, source: str | Path | None = None) -> None:
        """Drop cached results and cancel queued work (optionally one source)."""
        changed = False
        if source is None:
            self._generation += 1
            changed = bool(self._cache or self._requests)
            job_keys = list(self._requests)
            self._requests.clear()
            self._cache.clear()
        else:
            normalized = _normalise_source(source)
            for key in [key for key in self._cache if key.source == normalized]:
                self._cache.pop(key, None)
                changed = True
            job_keys = [
                job_key
                for job_key, request in self._requests.items()
                if request.key.source == normalized
            ]
            for job_key in job_keys:
                self._requests.pop(job_key, None)
        for job_key in job_keys:
            self._jobs.cancel(job_key)
        if changed:
            self.changed.emit()

    def cancel_outstanding(self) -> None:
        """Cancel queued/running work but keep completed cache entries.

        Used when the card cell width changes mid-resize: old-size requests no
        longer match the next paint and would otherwise occupy the shared
        cover slot gate until they complete.  The LRU cache keeps previously
        decoded sizes bounded and reusable if the user returns to that width.
        """
        job_keys = list(self._requests)
        self._requests.clear()
        for job_key in job_keys:
            self._jobs.cancel(job_key)

    def shutdown(self) -> None:
        """Cancel outstanding cover work when the owning view is being torn down."""
        self._generation += 1
        job_keys = list(self._requests)
        self._requests.clear()
        for job_key in job_keys:
            self._jobs.cancel(job_key)
        self._cache.clear()

    def _schedule(self, key: _CoverKey, *, known_signature: tuple[int, int] | None) -> None:
        encoded = (
            f"{key.source}|{key.width}|{key.height}|{key.fit}|{key.use_thumbnail}"
            f"|{key.device_pixel_ratio}|v{key.cache_version}"
        ).encode()
        digest = hashlib.blake2s(encoded, digest_size=12).hexdigest()
        self._job_seq += 1
        sequence = self._job_seq
        job_key = f"cover:{self._generation}:{sequence}:{digest}"
        if any(request.key == key for request in self._requests.values()):
            return
        request = _Request(key=key, known_signature=known_signature)
        self._requests[job_key] = request
        started = self._jobs.start(
            JobSpec(
                job_key,
                "cover_art",
                partial(self._decode, request=request),
                group=COVER_JOB_GROUP,
                group_limit=self._group_limit,
                priority=-sequence,
            )
        )
        if not started:
            self._requests.pop(job_key, None)

    def _decode(self, context: JobContext, request: _Request) -> _DecodeResult:
        key = request.key
        source = Path(key.source)
        try:
            info = source.stat()
            signature = (int(info.st_mtime_ns), int(info.st_size))
        except OSError:
            signature = (0, 0)
        if request.known_signature is not None and signature == request.known_signature:
            return _DecodeResult(key, signature, None, unchanged=True)
        if context.is_cancelled():
            return _DecodeResult(key, signature, None, unchanged=True)
        if signature == (0, 0) or not source.is_file():
            return _DecodeResult(key, signature, None)
        try:
            image = decode_cover_art(
                source,
                key.width,
                key.height,
                fit=key.fit,
                use_thumbnail=key.use_thumbnail,
                thumbnails=self._thumbnails,
            )
        except Exception:
            logger.exception("Could not decode cover artwork %s", source)
            return _DecodeResult(key, signature, None)
        return _DecodeResult(key, signature, image)

    def _store(self, key: _CoverKey, entry: _CacheEntry) -> None:
        self._cache.pop(key, None)
        self._cache[key] = entry
        while len(self._cache) > self._cache_limit:
            self._cache.popitem(last=False)

    def _on_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.kind != "cover_art":
            return
        if event.event not in {"finished", "failed", "cancelled"}:
            return
        request = self._requests.pop(event.key, None)
        if request is None:
            return
        key = request.key
        now = time.monotonic()
        entry = self._cache.get(key)
        if event.event == "finished" and isinstance(event.result, _DecodeResult):
            result = event.result
            if result.unchanged:
                if entry is not None:
                    entry.checked_at = now
                return
            if result.image is None or result.image.isNull():
                self._store(key, _CacheEntry(QPixmap(), result.signature, now))
            else:
                pixmap = QPixmap.fromImage(result.image)
                if not pixmap.isNull():
                    pixmap.setDevicePixelRatio(key.device_pixel_ratio)
                if pixmap.isNull():
                    self._store(key, _CacheEntry(QPixmap(), result.signature, now))
                else:
                    self._store(key, _CacheEntry(pixmap, result.signature, now))
            self.changed.emit()
            return
        # Failed/cancelled requests never invent a (0, 0) signature: keep the
        # known valid entry, and simply drop the request if there is none, so
        # the next paint can retry with a freshly measured signature.
        if entry is not None:
            entry.checked_at = now


__all__ = [
    "COVER_CACHE_LIMIT",
    "COVER_JOB_GROUP",
    "COVER_JOB_LIMIT",
    "COVER_REVALIDATE_SECONDS",
    "CoverArtLoader",
    "decode_cover_art",
]
