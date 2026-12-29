"""N-04: cover decoding never falls back to Qt decoding original media files."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtGui import QColor, QImage

from media_library.library import LibraryItem
from media_library.ui.branding import BRAND_MARK_FILE, BRANDING_DIR
from media_library.ui.cover_loader import CoverArtLoader, decode_cover_art
from media_library.ui.game_fullscreen_cards import GameFullscreenCard


def _save(path: Path, color: str, size: tuple[int, int] = (120, 90)) -> Path:
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


class MissingThumbnails:
    def get_or_create(self, path):
        del path
        return None


class BrokenThumbnails:
    def get_or_create(self, path):
        del path
        return Path("__missing_thumbnail__.jpg")


class FixedThumbnails:
    def __init__(self, thumbnail: Path) -> None:
        self.thumbnail = thumbnail

    def get_or_create(self, path):
        del path
        return self.thumbnail


def test_decode_cover_art_without_thumbnail_cache_does_not_decode_source(tmp_path: Path) -> None:
    source = _save(tmp_path / "cover.png", "#cc2222")
    assert (
        decode_cover_art(source, 40, 30, fit="cover", use_thumbnail=True, thumbnails=None) is None
    )


def test_decode_cover_art_missing_or_broken_thumbnail_has_no_source_fallback(
    tmp_path: Path,
) -> None:
    source = _save(tmp_path / "cover.png", "#cc2222")
    assert (
        decode_cover_art(
            source, 40, 30, fit="cover", use_thumbnail=True, thumbnails=MissingThumbnails()
        )
        is None
    )
    assert (
        decode_cover_art(
            source, 40, 30, fit="cover", use_thumbnail=True, thumbnails=BrokenThumbnails()
        )
        is None
    )


def test_decode_cover_art_decodes_only_bounded_thumbnail_when_present(
    tmp_path: Path,
) -> None:
    source = _save(tmp_path / "cover.png", "#cc2222")
    thumbnail = _save(tmp_path / "thumb.png", "#22cc22", (40, 30))
    image = decode_cover_art(
        source, 40, 30, fit="cover", use_thumbnail=True, thumbnails=FixedThumbnails(thumbnail)
    )
    assert image is not None and not image.isNull()
    assert image.pixelColor(10, 10) == QColor("#22cc22")


def test_decode_cover_art_use_thumbnail_false_rejects_untrusted_media(tmp_path: Path) -> None:
    source = _save(tmp_path / "arbitrary.png", "#cc2222")
    assert (
        decode_cover_art(source, 40, 30, fit="cover", use_thumbnail=False, thumbnails=None) is None
    )


def test_decode_cover_art_use_thumbnail_false_allows_bundled_brand_asset() -> None:
    if not BRAND_MARK_FILE.is_file():
        return
    brand = BRANDING_DIR / BRAND_MARK_FILE.name
    image = decode_cover_art(brand, 48, 48, fit="contain", use_thumbnail=False, thumbnails=None)
    assert image is not None and not image.isNull()


def test_cover_loader_without_thumbnails_never_decodes_original_media(qapp, tmp_path: Path) -> None:
    source = _save(tmp_path / "cover.png", "#cc2222")
    loader = CoverArtLoader()
    try:
        assert loader.lookup(source, 40, 30) is None
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert loader.lookup(source, 40, 30) is None
    finally:
        loader.shutdown()


def test_fullscreen_card_reads_local_cover_only_through_thumbnail_loader(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    raw_cover = _save(tmp_path / "raw-cover.png", "#cc2222", (120, 90))
    item = LibraryItem(
        id=1,
        root_id=1,
        category="games",
        relative_path="Game",
        name="Game",
        title="Game",
        kind="folder",
        size_bytes=None,
        modified_ns=None,
        indexed_at="",
        is_missing=False,
        availability="available",
        root_path=str(tmp_path),
        full_path=str(tmp_path / "Game"),
        cover_path=str(raw_cover),
    )
    calls: list[tuple[str, int, int, dict[str, object]]] = []

    def fake_lookup(
        self: CoverArtLoader,
        source: object,
        width: int,
        height: int,
        **kwargs: object,
    ) -> None:
        del self
        calls.append((str(source), int(width), int(height), dict(kwargs)))
        return None

    monkeypatch.setattr(CoverArtLoader, "lookup", fake_lookup)
    loader = CoverArtLoader()
    card = GameFullscreenCard(
        0,
        item,
        status_text="",
        last_started_text="",
        total_text="",
        unavailable_text="",
        accessible_text="tile",
        active=False,
        cover_loader=loader,
    )
    card.resize(300, 300)
    try:
        image = QImage(card.size(), QImage.Format.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        card.render(image)
        assert calls
        source, width, height, kwargs = calls[0]
        assert source == item.cover_path
        assert width > 0 and height > 0
        assert kwargs.get("use_thumbnail") is True
        # With no thumbnail decoded, the raw red original must not be painted.
        assert image.pixelColor(150, 50) != QColor("#cc2222")
    finally:
        card.close()
        card.deleteLater()
        loader.shutdown()
