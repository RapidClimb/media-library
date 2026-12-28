"""S1 image-limits: shared bounded decode helper and entry-point coverage."""

from __future__ import annotations

import io
import struct
import warnings
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from media_library import image_decode, selfcheck
from media_library.app import bootstrap
from media_library.bookmarks import BookmarkError
from media_library.duplicate_pages import ISSUE_LIMIT, DuplicatePageScanner, PageScanLimits
from media_library.image_decode import (
    MAX_IMAGE_PIXELS,
    ImageTooLargeError,
    open_image_bounded,
)
from media_library.metadata.covers import save_cover_from_path, save_cover_jpeg
from media_library.metadata.dlsite_sync import DlsiteMetadataSync
from media_library.reader_comic import _probe_image_size
from media_library.storage.similar_images import _difference_hash
from media_library.thumbnails import ThumbnailCache
from media_library.ui.image_viewer import load_qimage, load_qimage_preview


def _png_bytes(width: int = 32, height: int = 32, color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _huge_png_header(width: int = 9000, height: int = 9000) -> bytes:
    """Build a tiny valid PNG header declaring huge dimensions (no pixel payload)."""
    base = _png_bytes(1, 1)
    ihdr = bytearray(base[16:29])
    ihdr[0:8] = struct.pack(">II", width, height)
    chunk = struct.pack(">I", 13) + b"IHDR" + bytes(ihdr)
    chunk += struct.pack(">I", zlib.crc32(b"IHDR" + bytes(ihdr)) & 0xFFFFFFFF)
    return base[:8] + chunk + base[33:]


def test_constant_and_default_limit_rejects_huge_header_without_decoding() -> None:
    assert MAX_IMAGE_PIXELS == 48_000_000
    before_limit = Image.MAX_IMAGE_PIXELS
    header = _huge_png_header(9000, 9000)  # 81,000,000 pixels > 48 MP
    entered = False
    with pytest.raises(ImageTooLargeError) as excinfo:
        with open_image_bounded(io.BytesIO(header)):
            entered = True
    assert entered is False
    assert excinfo.value.width == 9000
    assert excinfo.value.height == 9000
    assert "48,000,000" in str(excinfo.value)
    assert "pixel" in str(excinfo.value).lower()
    assert Image.MAX_IMAGE_PIXELS == before_limit

    # A normal tiny image still opens and loads exactly as before.
    with open_image_bounded(io.BytesIO(_png_bytes(8, 6))) as image:
        image.load()
        assert image.size == (8, 6)
        assert image.format == "PNG"
    assert Image.MAX_IMAGE_PIXELS == before_limit


def test_custom_limit_boundary_and_pillow_warning_upgrade(monkeypatch) -> None:
    data = io.BytesIO(_png_bytes(64, 64))  # 4096 pixels
    with pytest.raises(ImageTooLargeError):
        with open_image_bounded(data, max_pixels=4095):
            pass
    with open_image_bounded(io.BytesIO(_png_bytes(64, 64)), max_pixels=4096) as image:
        assert image.size == (64, 64)

    real_open = Image.open

    def warn_then_open(source, *args, **kwargs):
        warnings.warn("bomb", Image.DecompressionBombWarning, stacklevel=2)
        return real_open(source, *args, **kwargs)

    monkeypatch.setattr(Image, "open", warn_then_open)
    with pytest.raises(ImageTooLargeError) as excinfo:
        with open_image_bounded(io.BytesIO(_png_bytes(8, 8))):
            pass
    assert "pixel" in str(excinfo.value).lower()


def test_all_image_entry_points_reject_oversized_and_leave_no_droppings(
    tmp_path: Path, monkeypatch, qapp
) -> None:
    # Lower the shared threshold so a tiny 64x64 image is "oversized" without
    # allocating any real multi-megapixel bitmap.
    monkeypatch.setattr(image_decode, "MAX_IMAGE_PIXELS", 1000)
    header = _huge_png_header(9000, 9000)
    normal = _png_bytes(64, 64)
    png_path = tmp_path / "oversized.png"
    png_path.write_bytes(header)

    # Thumbnails (source decode and cached JPEG validation).
    cache = ThumbnailCache(tmp_path / "thumbs")
    assert cache.get_or_create(png_path) is None
    assert not cache.directory.exists() or list(cache.directory.iterdir()) == []

    # Cover bytes and user-selected file path.
    cover_dest = tmp_path / "covers" / "cover.jpg"
    assert save_cover_jpeg(header, cover_dest) is False
    assert save_cover_from_path(png_path, cover_dest) is False
    assert not cover_dest.exists()
    assert not list(cover_dest.parent.glob("*.tmp")) if cover_dest.parent.exists() else True

    # Bookmark icon import raises user-facing BookmarkError and writes nothing.
    context = bootstrap(tmp_path / "home", console_log=False)
    with pytest.raises(BookmarkError):
        context.bookmarks.import_icon(png_path)
    icon_dir = tmp_path / "home" / "data" / "bookmark_icons"
    assert not icon_dir.exists() or list(icon_dir.iterdir()) == []

    # DLsite cover download path re-raises after cleaning its temp file.
    service = object.__new__(DlsiteMetadataSync)
    service.paths = SimpleNamespace(covers_dir=tmp_path / "dlsite_covers")
    service.client = SimpleNamespace(download_cover=lambda url, cancel_event=None: header)
    work = SimpleNamespace(
        cover_url="https://img.dlsite.jp/RJ00000001.jpg", product_id="RJ00000001"
    )
    with pytest.raises(ImageTooLargeError):
        service._save_cover(work, cancel_event=None)
    assert not service.paths.covers_dir.exists() or list(service.paths.covers_dir.iterdir()) == []

    # Comic header probe treats oversized pages as unknown; real huge header zip
    # is reported as limit issue without decoding.
    assert _probe_image_size(header) is None
    assert _probe_image_size(normal) is None  # > 1000 pixel threshold
    cbz = tmp_path / "huge.cbz"
    with zipfile.ZipFile(cbz, "w") as archive:
        archive.writestr("01.png", header)
    report = DuplicatePageScanner(limits=PageScanLimits(max_image_pixels=1000)).scan(paths=[cbz])
    assert report.groups == ()
    assert [issue.kind for issue in report.issues] == [ISSUE_LIMIT]
    default_report = DuplicatePageScanner().scan(paths=[cbz])
    assert default_report.groups == ()
    assert [issue.kind for issue in default_report.issues] == [ISSUE_LIMIT]

    # Similar-image hash refuses the header before decoding.
    with pytest.raises(ImageTooLargeError):
        _difference_hash(png_path)

    # Image viewer full and preview decoders raise the shared user-visible error.
    for loader in (load_qimage, load_qimage_preview):
        with pytest.raises(ImageTooLargeError) as excinfo:
            loader(png_path)
        assert "48,000,000" in str(excinfo.value) or "1,000" in str(excinfo.value)

    # Self-check round trip fails cleanly when its own tiny image exceeds a
    # lowered threshold (proves it uses the shared helper).
    monkeypatch.setattr(image_decode, "MAX_IMAGE_PIXELS", 100)
    assert selfcheck._image_format_round_trip("PNG") is False


def test_normal_images_keep_expected_outputs(tmp_path: Path, qapp) -> None:
    source = tmp_path / "normal.png"
    source.write_bytes(_png_bytes(40, 24, (20, 120, 220)))

    cache = ThumbnailCache(tmp_path / "thumbs")
    thumb = cache.get_or_create(source)
    assert thumb is not None and thumb.is_file()
    with Image.open(thumb) as image:
        assert image.format == "JPEG"
        assert image.size == (40, 24)

    cover = tmp_path / "covers" / "cover.jpg"
    assert save_cover_jpeg(source.read_bytes(), cover) is True
    assert save_cover_from_path(source, tmp_path / "covers" / "manual.jpg") is True
    with Image.open(cover) as image:
        assert image.format == "JPEG" and image.size == (40, 24)

    assert _probe_image_size(source.read_bytes()) == (40, 24)
    hash_one, dimensions = _difference_hash(source)
    assert isinstance(hash_one, int) and dimensions == (40, 24)
    assert load_qimage(source).size().width() == 40
    assert load_qimage_preview(source).size().width() == 40
    assert selfcheck._image_format_round_trip("PNG") is True


def test_readmes_document_48mp_limit() -> None:
    root = Path(__file__).resolve().parents[1]
    zh = (root / "README.md").read_text(encoding="utf-8")
    en = (root / "README.en.md").read_text(encoding="utf-8")
    assert "48 MP" in zh and "像素" in zh
    assert "48 MP" in en and "pixel" in en.lower()
