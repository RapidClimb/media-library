"""N-04: cover decoding never falls back to Qt decoding original media files."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtGui import QColor, QImage

from media_library.ui.branding import BRAND_MARK_FILE, BRANDING_DIR
from media_library.ui.cover_loader import CoverArtLoader, decode_cover_art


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
