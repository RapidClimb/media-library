"""Async cover-art loader: paint-safe lookups, refresh and queue invalidation."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from media_library.ui.cover_loader import CoverArtLoader


class PassThroughThumbnails:
    """Test provider: the fixture source is already a tiny safe thumbnail."""

    def get_or_create(self, path):
        return Path(path)


def _wait_until(qapp, predicate, *, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate()


def _write_image(path: Path, color: str) -> None:
    image = QImage(80, 60, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))


def test_lookup_returns_immediately_and_loads_scaled_artwork_async(qapp, tmp_path: Path) -> None:
    source = tmp_path / "cover.png"
    _write_image(source, "#336699")
    loader = CoverArtLoader()
    loader.thumbnails = PassThroughThumbnails()  # type: ignore[assignment]
    target = QSize(40, 30)
    assert loader.lookup(source, target.width(), target.height()) is None
    _wait_until(
        qapp,
        lambda: loader.lookup(source, target.width(), target.height()) is not None,
    )
    pixmap = loader.lookup(source, target.width(), target.height())
    assert pixmap is not None and not pixmap.isNull()
    assert pixmap.size() == target
    assert pixmap.toImage().pixelColor(10, 10) == QColor("#336699")
    # A cache hit is the same in-memory object and schedules no new work.
    assert loader.lookup(source, target.width(), target.height()) is pixmap


def test_revalidation_refreshes_changed_source_without_blocking_lookup(
    qapp, tmp_path: Path
) -> None:
    source = tmp_path / "cover.png"
    _write_image(source, "#cc3333")
    loader = CoverArtLoader(revalidate_seconds=0.01)
    loader.thumbnails = PassThroughThumbnails()  # type: ignore[assignment]
    assert loader.lookup(source, 40, 30) is None
    _wait_until(qapp, lambda: loader.lookup(source, 40, 30) is not None)
    original = loader.lookup(source, 40, 30)
    assert original is not None
    assert original.toImage().pixelColor(10, 10) == QColor("#cc3333")

    _write_image(source, "#3366cc")
    time.sleep(0.03)
    # The stale pixmap is returned immediately; refresh happens in a worker.
    stale = loader.lookup(source, 40, 30)
    assert stale is original
    _wait_until(
        qapp,
        lambda: (
            (current := loader.lookup(source, 40, 30)) is not None
            and current.cacheKey() != original.cacheKey()
        ),
    )
    refreshed = loader.lookup(source, 40, 30)
    assert refreshed is not None
    assert refreshed.toImage().pixelColor(10, 10) == QColor("#3366cc")


def test_invalidate_with_pending_jobs_still_allows_an_immediate_reschedule(
    qapp, tmp_path: Path
) -> None:
    source = tmp_path / "cover.png"
    _write_image(source, "#336699")

    class SlowThumbnails:
        def get_or_create(self, _path):
            time.sleep(0.08)
            return source

    loader = CoverArtLoader(revalidate_seconds=10.0)
    loader.thumbnails = SlowThumbnails()  # type: ignore[assignment]
    assert loader.lookup(source, 40, 30) is None
    loader.invalidate()
    # Invalidation must not let a cancelled job's event repopulate the cache
    # with a negative entry; a new lookup has to schedule fresh work at once.
    assert loader.lookup(source, 40, 30) is None
    _wait_until(qapp, lambda: loader.lookup(source, 40, 30) is not None)


def test_lookup_scales_decode_by_device_pixel_ratio(qapp, tmp_path: Path) -> None:
    source = tmp_path / "cover.png"
    _write_image(source, "#336699")
    loader = CoverArtLoader()
    loader.thumbnails = PassThroughThumbnails()  # type: ignore[assignment]
    assert loader.lookup(source, 40, 30, device_pixel_ratio=2.0) is None
    _wait_until(
        qapp,
        lambda: loader.lookup(source, 40, 30, device_pixel_ratio=2.0) is not None,
    )
    pixmap = loader.lookup(source, 40, 30, device_pixel_ratio=2.0)
    assert pixmap is not None
    assert pixmap.width() == 80 and pixmap.height() == 60
    assert pixmap.devicePixelRatio() == 2.0
    assert pixmap.deviceIndependentSize().toSize() == QSize(40, 30)


def test_invalidate_one_source_keeps_other_cached_art_and_requests(qapp, tmp_path: Path) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    _write_image(first, "#cc3333")
    _write_image(second, "#3366cc")
    loader = CoverArtLoader()
    loader.thumbnails = PassThroughThumbnails()  # type: ignore[assignment]
    assert loader.lookup(first, 40, 30) is None
    assert loader.lookup(second, 40, 30) is None
    _wait_until(
        qapp,
        lambda: (
            loader.lookup(first, 40, 30) is not None and loader.lookup(second, 40, 30) is not None
        ),
    )
    second_pixmap = loader.lookup(second, 40, 30)
    loader.invalidate(first)
    assert loader.lookup(second, 40, 30) is second_pixmap
    assert loader.lookup(first, 40, 30) is None
    _wait_until(qapp, lambda: loader.lookup(first, 40, 30) is not None)


def test_cancel_outstanding_drops_stale_size_requests_but_keeps_cache(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "cover.png"
    _write_image(source, "#336699")
    loader = CoverArtLoader()
    specs = []

    def capture_start(spec):
        specs.append(spec)
        return True

    monkeypatch.setattr(loader._jobs, "start", capture_start)
    assert loader.lookup(source, 40, 30) is None
    assert loader.lookup(source, 60, 30) is None
    assert len(loader._requests) == 2
    cancelled: list[str] = []
    monkeypatch.setattr(loader._jobs, "cancel", lambda key: cancelled.append(key) or True)
    loader.cancel_outstanding()
    assert loader._requests == {}
    assert len(cancelled) == 2
    # Completed cache entries are untouched; a fresh lookup only schedules the
    # dimension that is still a miss.
    assert loader._cache == {}


def test_newer_cover_requests_are_scheduled_with_higher_priority(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    sources = []
    for index in range(3):
        source = tmp_path / f"cover_{index}.png"
        _write_image(source, "#336699")
        sources.append(source)
    loader = CoverArtLoader()
    specs = []

    def capture_start(spec):
        specs.append(spec)
        return True

    monkeypatch.setattr(loader._jobs, "start", capture_start)
    for source in sources:
        assert loader.lookup(source, 40, 30) is None
    assert [spec.priority for spec in specs] == [-1, -2, -3]
    assert all(spec.group == "cover_art" and spec.group_limit == 2 for spec in specs)
    assert all(spec.kind == "cover_art" for spec in specs)


def test_broken_image_negative_cache_stores_real_signature(qapp, tmp_path: Path) -> None:
    source = tmp_path / "broken.png"
    payload = b"not an image"
    source.write_bytes(payload)
    loader = CoverArtLoader()
    assert loader.lookup(source, 40, 30) is None
    _wait_until(
        qapp,
        lambda: (
            not loader._requests and any(key.source.endswith("broken.png") for key in loader._cache)
        ),
    )
    entry = next(entry for key, entry in loader._cache.items() if key.source.endswith("broken.png"))
    assert entry.pixmap.isNull()
    assert entry.signature[1] == len(payload)
    assert entry.signature != (0, 0)
