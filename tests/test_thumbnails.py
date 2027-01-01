from __future__ import annotations

import os
import time
from pathlib import Path

from PIL import Image, ImageDraw

from media_library import media_parse
from media_library.app import bootstrap
from media_library.thumbnails import ThumbnailCache


def _cover(path: Path, size: tuple[int, int] = (1200, 800)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (40, 100, 150))
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 500, 300), fill=(200, 80, 60))
    image.save(path, "JPEG")


def test_thumbnail_is_small_jpeg_and_reused(tmp_path: Path) -> None:
    source = tmp_path / "cover.jpg"
    _cover(source)
    cache_dir = tmp_path / "data" / "thumbs"
    cache = ThumbnailCache(cache_dir)

    first = cache.get_or_create(source)
    assert first is not None and first.parent == cache_dir and first.is_file()
    with Image.open(first) as image:
        assert image.format == "JPEG"
        assert image.mode == "RGB"
        assert image.size[0] <= 480 and image.size[1] <= 270
    first_mtime = first.stat().st_mtime_ns
    assert cache.get_or_create(source) == first
    assert first.stat().st_mtime_ns == first_mtime

    # A changed source invalidates the cache key via mtime/size.
    time.sleep(0.01)
    _cover(source, (900, 900))
    os.utime(source, ns=(time.time_ns(), time.time_ns() + 1_000_000))
    second = cache.get_or_create(source)
    assert second is not None and second != first
    assert second.is_file()


def test_thumbnail_cache_handles_missing_or_bad_sources_and_clear(
    tmp_path: Path, monkeypatch
) -> None:
    cache = ThumbnailCache(tmp_path / "thumbs")
    assert cache.get_or_create(tmp_path / "missing.jpg") is None
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")
    assert cache.get_or_create(bad) is None
    huge = tmp_path / "huge.jpg"
    huge.write_bytes(b"placeholder")

    def _bomb(*_args, **_kwargs):
        raise Image.DecompressionBombError("too many pixels")

    with monkeypatch.context() as patched:
        patched.setattr(media_parse, "render_thumbnail_isolated", _bomb)
        assert cache.get_or_create(huge) is None

    good = tmp_path / "good.jpg"
    _cover(good, (640, 480))
    cached = cache.get_or_create(good)
    assert cached is not None
    keep = cache.directory / "note.txt"
    keep.write_text("keep", encoding="utf-8")
    assert cache.clear() == 1
    assert not cached.exists()
    assert keep.exists()


def test_bootstrap_wires_thumbnail_cache_and_directory(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    assert context.paths.thumbs_dir.is_dir()
    assert context.thumbnails.directory == context.paths.thumbs_dir


def test_task_center_no_longer_prefetches_thumbnails(qapp, tmp_path: Path) -> None:
    from media_library.tasks.center import TaskCenter

    center = TaskCenter()
    try:
        # Prefetching was removed by PF-1: covers decode only for visible cards
        # through the shared CoverArtLoader scheduler.
        assert hasattr(center, "prefetch_thumbnails") is False
    finally:
        center.shutdown()


def test_thumbnail_cache_single_flights_concurrent_requests(monkeypatch, tmp_path: Path) -> None:
    import threading

    source = tmp_path / "cover.jpg"
    _cover(source)
    cache = ThumbnailCache(tmp_path / "thumbs")
    opened = 0
    lock = threading.Lock()
    original_render = media_parse.render_thumbnail_isolated

    def counting_render(*args, **kwargs):
        nonlocal opened
        with lock:
            opened += 1
        time.sleep(0.05)
        return original_render(*args, **kwargs)

    monkeypatch.setattr(media_parse, "render_thumbnail_isolated", counting_render)
    results: list[Path | None] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(cache.get_or_create(source))
        except BaseException as exc:  # pragma: no cover - diagnostic
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)
    assert not errors
    assert len(results) == 4 and all(result is not None for result in results)
    assert len({str(result) for result in results}) == 1
    assert opened == 1
    assert len(list(cache.directory.glob("*.jpg"))) == 1
