"""B6 cache contract regressions: versions, corruption, capacity and cleanup."""

from __future__ import annotations

import time
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from PySide6.QtGui import QColor, QImage

from media_library import cache_contract, search_index
from media_library import online_cache as online_cache_module
from media_library import text_index as text_index_module
from media_library import thumbnails as thumbnails_module
from media_library.app import bootstrap
from media_library.database import Database
from media_library.metadata import DlsiteMetadataCache
from media_library.metadata import cache as metadata_cache_module
from media_library.metadata.covers import CoverService, cover_filename, save_cover_jpeg
from media_library.metadata.dlsite_online import DlsiteWork
from media_library.metadata.models import MetadataCandidate
from media_library.online_cache import OnlineSearchCache
from media_library.paths import AppPaths
from media_library.thumbnails import ThumbnailCache
from media_library.ui import cover_loader as cover_loader_module
from media_library.ui.cover_loader import CoverArtLoader


def _write_cover(path: Path, size: tuple[int, int] = (320, 240)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (40, 100, 150))
    ImageDraw.Draw(image).rectangle((10, 10, 100, 80), fill=(200, 80, 60))
    image.save(path, "JPEG")


def _cover_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (80, 60), (30, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def _write_qimage(path: Path, color: str) -> None:
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))


def _assert_color_close(actual: QColor, expected: QColor, *, tolerance: int = 12) -> None:
    assert abs(actual.red() - expected.red()) <= tolerance
    assert abs(actual.green() - expected.green()) <= tolerance
    assert abs(actual.blue() - expected.blue()) <= tolerance


def _wait_until(qapp, predicate, *, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate()


def test_corrupt_thumbs_cache_entry_is_rebuilt(tmp_path: Path) -> None:
    source = tmp_path / "cover.jpg"
    _write_cover(source)
    cache = ThumbnailCache(tmp_path / "thumbs")
    target = cache.get_or_create(source)
    assert target is not None and target.is_file()
    target.write_bytes(b"corrupt thumbnail bytes")

    rebuilt = cache.get_or_create(source)
    assert rebuilt == target
    assert rebuilt is not None
    with Image.open(rebuilt) as image:
        image.load()
        assert image.format == "JPEG"
        assert image.width <= 480 and image.height <= 270


def test_thumbnail_version_change_invalidates_old_cache_file(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "cover.jpg"
    _write_cover(source)
    cache = ThumbnailCache(tmp_path / "thumbs")
    first = cache.get_or_create(source)
    assert first is not None
    monkeypatch.setattr(thumbnails_module, "_THUMBNAIL_VERSION", "2")
    second = cache.get_or_create(source)
    assert second is not None and second != first
    assert first.is_file() and second.is_file()


def test_online_search_cache_key_version_invalidates_old_entry(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()
    cache = OnlineSearchCache(database)
    candidate = MetadataCandidate("steam", "10", 90, "name_match", title="Portal 2")
    old_key = cache.make_key("steam", "Portal 2", "games", "zh_CN")
    cache.put(
        old_key,
        provider_id="steam",
        query_text="Portal 2",
        category="games",
        language="zh_CN",
        candidates=[candidate],
    )
    assert cache.get(old_key) == [candidate]

    monkeypatch.setattr(online_cache_module, "ONLINE_CACHE_VERSION", "2")
    new_key = cache.make_key("steam", "Portal 2", "games", "zh_CN")
    assert new_key != old_key
    assert cache.get(new_key) is None


def test_dlsite_metadata_cache_version_change_ignores_old_payload(
    tmp_path: Path, monkeypatch
) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()
    cache = DlsiteMetadataCache(database)
    work = DlsiteWork(
        product_id="RJ12345678",
        title="缓存作品",
        creator="社团",
        release_date="2026-01-01",
        description="desc",
        genres=("ASMR",),
        cover_url=None,
        source_url=None,
    )
    cache.put_success(work)
    assert cache.get("RJ12345678").work is not None
    monkeypatch.setattr(metadata_cache_module, "DLSITE_METADATA_CACHE_VERSION", "2")
    assert cache.get("RJ12345678").work is None


def test_fulltext_refresh_rebuilds_when_index_cache_version_changes(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    source = home / "视频" / "剧集" / "story.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("versioned lantern passage", encoding="utf-8")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1
    assert index.stats().indexed == 1
    assert len(index.search_hits("lantern")) == 1

    monkeypatch.setattr(text_index_module, "INDEX_CACHE_VERSION", "2")
    rebuilt = index.refresh()
    assert (rebuilt.discovered, rebuilt.indexed, rebuilt.unchanged) == (1, 1, 0)
    assert len(index.search_hits("lantern")) == 1


def test_cover_art_memory_version_change_invalidates_cached_pixmap(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "cover.png"
    _write_qimage(source, "#336699")
    loader = CoverArtLoader(ThumbnailCache(tmp_path / "thumbs"))
    try:
        assert loader.lookup(source, 40, 30) is None
        _wait_until(qapp, lambda: loader.lookup(source, 40, 30) is not None)
        assert loader.lookup(source, 40, 30) is not None

        monkeypatch.setattr(cover_loader_module, "COVER_ART_MEMORY_CACHE_VERSION", "2")
        assert loader.lookup(source, 40, 30) is None
        _wait_until(qapp, lambda: loader.lookup(source, 40, 30) is not None)
    finally:
        loader.shutdown()


def test_cover_service_clear_provider_covers_preserves_manual_covers(tmp_path: Path) -> None:
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    database.initialize()
    data = _cover_bytes()
    manual = paths.covers_dir / "manual_1.jpg"
    provider = paths.covers_dir / cover_filename("steam", "10")
    keep = paths.covers_dir / "notes.txt"
    assert save_cover_jpeg(data, manual)
    assert save_cover_jpeg(data, provider)
    keep.write_text("keep", encoding="utf-8")

    service = CoverService(database, paths)
    assert service.clear_provider_covers() == 1
    assert manual.is_file()
    assert not provider.exists()
    assert keep.is_file()


def test_cover_loader_capacity_eviction_keeps_correct_results(qapp, tmp_path: Path) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    _write_qimage(first, "#cc3333")
    _write_qimage(second, "#3366cc")
    loader = CoverArtLoader(ThumbnailCache(tmp_path / "thumbs"), cache_limit=1)
    try:
        assert loader.lookup(first, 20, 15) is None
        _wait_until(qapp, lambda: loader.lookup(first, 20, 15) is not None)
        first_pixmap = loader.lookup(first, 20, 15)
        assert first_pixmap is not None
        assert loader.lookup(second, 20, 15) is None
        _wait_until(qapp, lambda: loader.lookup(second, 20, 15) is not None)
        second_pixmap = loader.lookup(second, 20, 15)
        assert second_pixmap is not None
        _assert_color_close(second_pixmap.toImage().pixelColor(5, 5), QColor("#3366cc"))
        # The LRU entry was evicted; asking for it again reloads the correct image.
        assert loader.lookup(first, 20, 15) is None
        _wait_until(qapp, lambda: loader.lookup(first, 20, 15) is not None)
        reloaded = loader.lookup(first, 20, 15)
        assert reloaded is not None
        _assert_color_close(reloaded.toImage().pixelColor(5, 5), QColor("#cc3333"))
    finally:
        loader.shutdown()


def test_online_session_cache_and_dlsite_cache_survive_corrupt_payloads(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()
    cache = OnlineSearchCache(database)
    key = cache.make_key("steam", "Portal 2", "games", "zh_CN")
    cache.put(
        key,
        provider_id="steam",
        query_text="Portal 2",
        category="games",
        language="zh_CN",
        candidates=[],
    )
    connection = database.connect()
    try:
        connection.execute(
            "UPDATE online_metadata_cache SET fetched_at = 'not-a-timestamp', "
            "candidates_json = '{broken' WHERE cache_key = ?",
            (key,),
        )
        connection.commit()
    finally:
        connection.close()
    assert cache.get(key) is None
    assert cache.stats().fresh == 0

    nonfinite_key = cache.make_key("steam", "Portal 2 Infinity", "games", "zh_CN")
    cache.put(
        nonfinite_key,
        provider_id="steam",
        query_text="Portal 2 Infinity",
        category="games",
        language="zh_CN",
        candidates=[],
    )
    connection = database.connect()
    try:
        connection.execute(
            "UPDATE online_metadata_cache SET candidates_json = ? WHERE cache_key = ?",
            (
                '[{"provider_id": "steam", "provider_item_id": "1", "confidence": Infinity}]',
                nonfinite_key,
            ),
        )
        connection.commit()
    finally:
        connection.close()
    assert cache.get(nonfinite_key) is None

    dlsite = DlsiteMetadataCache(database)
    work = DlsiteWork(
        product_id="RJ12345678",
        title="作品",
        creator=None,
        release_date=None,
        description=None,
        genres=(),
        cover_url=None,
        source_url=None,
    )
    dlsite.put_success(work)
    connection = database.connect()
    try:
        connection.execute("UPDATE metadata_cache SET payload_json = '{broken'")
        connection.commit()
    finally:
        connection.close()
    entry = dlsite.get("RJ12345678")
    assert entry is not None and entry.work is None


def test_cache_specs_are_complete_unique_and_match_runtime_versions() -> None:
    specs = cache_contract.CACHE_SPECS
    ids = [spec.id for spec in specs]
    namespaces = [spec.namespace for spec in specs]
    assert len(ids) == len(set(ids))
    assert len(namespaces) == len(set(namespaces))
    assert len(specs) >= 8
    for spec in specs:
        assert spec.id and spec.namespace and spec.version
        assert spec.key_inputs and spec.invalidated_by and spec.cleanup_entry
        assert spec.capacity and spec.persistence and spec.cleanup_owner
        assert spec.concurrency and spec.failure_semantics
        assert isinstance(spec.rebuildable, bool)
    assert thumbnails_module._THUMBNAIL_VERSION == cache_contract.cache_spec("thumbnails").version
    assert (
        online_cache_module.ONLINE_CACHE_VERSION
        == cache_contract.cache_spec("online-search").version
    )
    assert (
        metadata_cache_module.DLSITE_METADATA_CACHE_VERSION
        == cache_contract.cache_spec("dlsite-metadata").version
    )
    assert (
        text_index_module.INDEX_CACHE_VERSION == cache_contract.cache_spec("fulltext-index").version
    )
    assert (
        cover_loader_module.COVER_ART_MEMORY_CACHE_VERSION
        == cache_contract.cache_spec("cover-art-memory").version
    )
    assert search_index.INDEX_VERSION == cache_contract.cache_spec("metadata-search-index").version
    assert search_index.TEXT_SHORT_VERSION == cache_contract.METADATA_SEARCH_SHORT_CACHE_VERSION


def test_cache_key_rejects_invalid_inputs_and_changes_with_version() -> None:
    base = cache_contract.cache_spec("online-search")
    bumped = replace(base, version="999")
    assert base.make_key("steam", "portal 2") != bumped.make_key("steam", "portal 2")
    assert base.make_key("steam", "portal 2").startswith("online.search|v1|")
    with pytest.raises(ValueError):
        cache_contract.cache_key("", "1", "a")
    with pytest.raises(ValueError):
        cache_contract.cache_key("ns", "", "a")
    with pytest.raises(ValueError):
        cache_contract.cache_key("ns", "1")
    with pytest.raises(ValueError):
        cache_contract.cache_key("ns", "1", "")
    with pytest.raises(ValueError):
        cache_contract.cache_key("ns", "1", "a|b")
    with pytest.raises(KeyError):
        cache_contract.cache_spec("missing")


def test_caching_doc_registers_every_spec_and_cleanup_methods() -> None:
    doc = (Path(__file__).resolve().parents[1] / "docs" / "architecture" / "CACHING.md").read_text(
        encoding="utf-8"
    )
    for spec in cache_contract.CACHE_SPECS:
        assert f"`{spec.id}`" in doc
        assert f"`{spec.namespace}`" in doc
        assert spec.cleanup_owner in doc
        for entry in spec.cleanup_entry:
            if "." in entry and "(" in entry:
                assert entry.split("(", 1)[0] in doc, f"{spec.id}: {entry} missing from CACHING.md"
    fulltext = cache_contract.cache_spec("fulltext-index")
    assert any(
        "re-walks" in item and "root directory mtime is not a validity signal" in item
        for item in fulltext.invalidated_by
    )


def test_fulltext_directory_mtime_is_not_a_validity_signal(tmp_path: Path) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    nested = folder / "Season 1"
    nested.mkdir(parents=True, exist_ok=True)
    (nested / "episode.txt").write_text("anchor lantern passage", encoding="utf-8")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1
    root_mtime = folder.stat().st_mtime_ns

    (nested / "added.txt").write_text("nested cometmarker passage", encoding="utf-8")
    report = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (report.discovered, report.indexed, report.unchanged) == (2, 1, 1)
    assert [hit.relative_path for hit in index.search_hits("cometmarker")] == ["Season 1/added.txt"]
