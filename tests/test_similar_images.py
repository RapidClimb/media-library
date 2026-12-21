from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from media_library.storage import (
    STAGE_HASH,
    InventoryReport,
    MediaFileRecord,
    SimilarImageFinder,
)


@dataclass
class FakeInventory:
    files: tuple[MediaFileRecord, ...] = ()
    errors: tuple = ()
    cancelled: bool = False

    def scan(self, *, is_cancelled=None, progress=None) -> InventoryReport:
        if progress is not None:
            progress(0, max(1, len(self.files)), "inventory")
        return InventoryReport(files=self.files, errors=self.errors, cancelled=self.cancelled)


def _media(path: Path, *, root_id: str = "library:1") -> MediaFileRecord:
    return MediaFileRecord(
        path=path,
        relative_path=path.name,
        size_bytes=path.stat().st_size,
        category="images",
        root_id=root_id,
        volume_key="VOLA",
    )


def _horizontal_gradient(size: tuple[int, int] = (96, 64)) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size)
    pixels = image.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            tone = int(255 * x / max(1, width - 1))
            pixels[x, y] = (tone, (tone // 2 + y) % 256, 255 - tone)
    return image


def _vertical_gradient(size: tuple[int, int] = (96, 64)) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size)
    pixels = image.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            tone = int(255 * y / max(1, height - 1))
            pixels[x, y] = (255 - tone, tone, (x * 5 + tone) % 256)
    return image


def _checkerboard(size: tuple[int, int] = (96, 64)) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size)
    pixels = image.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            value = 245 if ((x // 6) + (y // 6)) % 2 else 12
            pixels[x, y] = (value, value, value)
    return image


def test_similar_image_finder_groups_resized_recompressed_copies(tmp_path: Path) -> None:
    original = tmp_path / "a.png"
    _horizontal_gradient().save(original)
    copy = tmp_path / "b.jpg"
    _horizontal_gradient((144, 96)).save(copy, quality=92)
    different = tmp_path / "c.png"
    _vertical_gradient().save(different)
    checker = tmp_path / "d.png"
    _checkerboard().save(checker)
    records = [_media(path) for path in (original, copy, different, checker)]

    report = SimilarImageFinder(FakeInventory(files=tuple(records))).find()

    assert report.cancelled is False
    assert report.scanned_files == 4
    assert report.image_files == 4
    assert report.hashed_images == 4
    assert report.errors == ()
    assert len(report.groups) == 1
    group = report.groups[0]
    assert {record.path.name for record in group.files} == {"a.png", "b.jpg"}
    assert group.max_distance <= 6
    assert group.same_root is True
    assert group.same_size is False
    assert report.similar_file_count == 2


def test_similar_image_finder_flags_same_size_and_same_root(tmp_path: Path) -> None:
    first = tmp_path / "one.png"
    second = tmp_path / "two.png"
    _checkerboard().save(first)
    _checkerboard().save(second)

    report = SimilarImageFinder(FakeInventory(files=(_media(first), _media(second)))).find()

    assert len(report.groups) == 1
    group = report.groups[0]
    assert group.same_size is True
    assert group.same_root is True
    assert group.max_distance == 0


def test_similar_image_finder_is_read_only_and_reports_broken_images(tmp_path: Path) -> None:
    good_a = tmp_path / "a.png"
    good_b = tmp_path / "b.png"
    _checkerboard().save(good_a)
    _checkerboard().save(good_b)
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"not an image")
    before = {
        path.name: (path.stat().st_size, path.read_bytes(), path.stat().st_mtime_ns)
        for path in (good_a, good_b, broken)
    }

    report = SimilarImageFinder(
        FakeInventory(files=(_media(good_a), _media(good_b), _media(broken)))
    ).find()

    assert report.hashed_images == 2
    assert len(report.groups) == 1
    assert len(report.errors) == 1
    assert report.errors[0].stage == STAGE_HASH
    assert report.errors[0].path.endswith("broken.jpg")
    after = {
        path.name: (path.stat().st_size, path.read_bytes(), path.stat().st_mtime_ns)
        for path in (good_a, good_b, broken)
    }
    assert after == before


def test_similar_image_finder_skips_zero_byte_files_and_honours_cancel(tmp_path: Path) -> None:
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    image = tmp_path / "real.png"
    _checkerboard().save(image)
    finder = SimilarImageFinder(FakeInventory(files=(_media(empty), _media(image))))

    report = finder.find()
    assert report.image_files == 1
    assert report.errors == ()

    cancelled = finder.find(is_cancelled=lambda: True)
    assert cancelled.cancelled is True
    assert cancelled.hashed_images == 0


def test_similar_image_finder_rejects_invalid_threshold() -> None:
    import pytest

    with pytest.raises(ValueError):
        SimilarImageFinder(FakeInventory(), max_distance=-1)
    with pytest.raises(ValueError):
        SimilarImageFinder(FakeInventory(), max_distance=65)
