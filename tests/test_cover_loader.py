"""Async cover-art loader: paint-safe lookups, refresh and queue invalidation."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from media_library.ui.cover_loader import CoverArtLoader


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
