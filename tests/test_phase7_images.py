"""Phase 7 AVIF/HEIC image pipeline and resilient plugin registration."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from media_library import image_plugins
from media_library.app import bootstrap
from media_library.image_plugins import register_image_plugins
from media_library.media_files import (
    IMAGE_EXTENSIONS,
    discover_media_files,
    is_supported_media_filename,
)
from media_library.metadata.covers import save_cover_from_path
from media_library.thumbnails import ThumbnailCache
from media_library.ui.image_viewer import load_qimage


def _save_fixture(path: Path, fmt: str, size: tuple[int, int] = (64, 48)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    register_image_plugins()
    image = Image.new("RGB", size, (40, 120, 200))
    image.save(path, format=fmt, quality=70)


def test_image_extensions_include_avif_heic_heif() -> None:
    assert {"avif", "heic", "heif"} <= IMAGE_EXTENSIONS
    for name in ("photo.avif", "photo.heic", "photo.heif", "PHOTO.AVIF"):
        assert is_supported_media_filename("images", name) is True


def test_avif_heic_heif_decode_in_library_thumbnail_and_viewer(qapp, tmp_path: Path) -> None:
    status = register_image_plugins()
    assert status == {"avif": True, "heif": True}

    home = tmp_path / "home"
    album = home / "图片" / "Album"
    _save_fixture(album / "01-cover.avif", "AVIF")
    _save_fixture(album / "02-photo.heic", "HEIF")
    _save_fixture(album / "03-photo.heif", "HEIF")

    context = bootstrap(home, console_log=False)
    context.library.scan(categories=["images"])
    items = context.library.list_items("images")
    item = next(entry for entry in items if entry.name == "Album")
    files = discover_media_files(item)
    assert [media.relative_path for media in files] == [
        "01-cover.avif",
        "02-photo.heic",
        "03-photo.heif",
    ]

    for media in files:
        qimage = load_qimage(media.path)
        assert not qimage.isNull()
        assert (qimage.width(), qimage.height()) == (64, 48)
        cached = context.thumbnails.get_or_create(media.path)
        assert cached is not None and cached.is_file()
        with Image.open(cached) as thumbnail:
            assert thumbnail.format == "JPEG"
            assert thumbnail.size[0] <= 480 and thumbnail.size[1] <= 270

    # A manually selected AVIF cover is normalized to JPEG just like other formats.
    cover_target = tmp_path / "covers" / "manual_1.jpg"
    cover_target.parent.mkdir(parents=True, exist_ok=True)
    assert save_cover_from_path(album / "01-cover.avif", cover_target) is True
    with Image.open(cover_target) as saved:
        assert saved.format == "JPEG"
        assert saved.size == (64, 48)


def test_plugin_registration_survives_missing_plugin(monkeypatch) -> None:
    real_import = image_plugins.importlib.import_module

    def fake_import(name: str):
        if name == "pillow_heif":
            raise ImportError("simulated missing pillow-heif")
        return real_import(name)

    image_plugins._reset_image_plugin_state()
    try:
        with monkeypatch.context() as patched:
            patched.setattr(image_plugins.importlib, "import_module", fake_import)
            status = register_image_plugins()
        assert status == {"avif": True, "heif": False}
        assert image_plugins.image_plugin_status() == status
    finally:
        image_plugins._reset_image_plugin_state()
    assert register_image_plugins() == {"avif": True, "heif": True}


def test_failed_plugin_does_not_break_ordinary_thumbnail(qapp, tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "plain.png"
    Image.new("RGB", (80, 60), (10, 20, 30)).save(source, "PNG")
    cache = ThumbnailCache(tmp_path / "thumbs")

    real_import = image_plugins.importlib.import_module

    def broken_import(name: str):
        if name in {"pillow_avif", "pillow_heif"}:
            raise RuntimeError("simulated native load failure")
        return real_import(name)

    image_plugins._reset_image_plugin_state()
    try:
        with monkeypatch.context() as patched:
            patched.setattr(image_plugins.importlib, "import_module", broken_import)
            assert register_image_plugins() == {"avif": False, "heif": False}
            thumbnail = cache.get_or_create(source)
        assert thumbnail is not None and thumbnail.is_file()
    finally:
        image_plugins._reset_image_plugin_state()
    register_image_plugins()
