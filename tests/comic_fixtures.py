"""Synthetic comic archives used by reader tests.

Each fixture is deterministic and small enough for offscreen Qt tests while
still carrying valid PNG pages with distinct sizes and colours.  The
``expected_spreads`` metadata mirrors the page-pairing rules N-02 needs to
implement (cover offset, odd tail, wide landscape spreads, RTL and Webtoon),
so tests can reuse the same cases without rebuilding archives by hand.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

Color = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class ComicPageSpec:
    width: int
    height: int
    color: Color
    corrupt: bool = False

    @property
    def is_wide(self) -> bool:
        return self.width > self.height


@dataclass(frozen=True, slots=True)
class ComicFixtureSpec:
    name: str
    pages: tuple[ComicPageSpec, ...]
    direction: str = "ltr"
    cover_single: bool = False
    expected_spreads: tuple[tuple[int, ...], ...] = ()
    webtoon: bool = False
    corrupt_indices: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ComicFixture:
    path: Path
    spec: ComicFixtureSpec
    page_names: tuple[str, ...]

    @property
    def corrupt_indices(self) -> tuple[int, ...]:
        return self.spec.corrupt_indices


def _normal(width: int = 600, height: int = 800, color: Color = (220, 120, 80)) -> ComicPageSpec:
    return ComicPageSpec(width, height, color)


def _make_specs() -> dict[str, ComicFixtureSpec]:
    return {
        "single_page": ComicFixtureSpec(
            name="single_page",
            pages=(_normal(600, 800, (220, 80, 60)),),
            expected_spreads=((0,),),
        ),
        "two_page": ComicFixtureSpec(
            name="two_page",
            pages=(
                _normal(600, 800, (60, 130, 220)),
                _normal(600, 800, (230, 170, 60)),
            ),
            expected_spreads=((0, 1),),
        ),
        "cover_offset": ComicFixtureSpec(
            name="cover_offset",
            pages=(
                _normal(600, 800, (240, 200, 60)),
                _normal(600, 800, (70, 170, 110)),
                _normal(600, 800, (180, 90, 160)),
                _normal(600, 800, (80, 160, 190)),
                _normal(600, 800, (200, 100, 70)),
            ),
            cover_single=True,
            expected_spreads=((0,), (1, 2), (3, 4)),
        ),
        "odd_tail": ComicFixtureSpec(
            name="odd_tail",
            pages=(
                _normal(600, 800, (110, 140, 210)),
                _normal(600, 800, (210, 120, 150)),
                _normal(600, 800, (120, 190, 140)),
                _normal(600, 800, (210, 180, 100)),
                _normal(600, 800, (150, 110, 200)),
            ),
            expected_spreads=((0, 1), (2, 3), (4,)),
        ),
        "wide_spread": ComicFixtureSpec(
            name="wide_spread",
            pages=(
                _normal(600, 800, (90, 150, 210)),
                _normal(1400, 800, (210, 90, 120)),
                _normal(600, 800, (100, 190, 130)),
                _normal(600, 800, (220, 170, 80)),
            ),
            expected_spreads=((0,), (1,), (2, 3)),
        ),
        "rtl": ComicFixtureSpec(
            name="rtl",
            pages=(
                _normal(600, 800, (200, 80, 90)),
                _normal(600, 800, (80, 160, 200)),
                _normal(600, 800, (100, 190, 110)),
                _normal(600, 800, (210, 150, 70)),
            ),
            direction="rtl",
            expected_spreads=((0, 1), (2, 3)),
        ),
        "webtoon": ComicFixtureSpec(
            name="webtoon",
            pages=tuple(
                _normal(360, 1600, color)
                for color in (
                    (230, 100, 90),
                    (90, 170, 230),
                    (100, 200, 130),
                    (220, 180, 80),
                    (160, 110, 210),
                )
            ),
            webtoon=True,
            expected_spreads=((0,), (1,), (2,), (3,), (4,)),
        ),
        "broken_page": ComicFixtureSpec(
            name="broken_page",
            pages=(
                _normal(600, 800, (90, 140, 200)),
                ComicPageSpec(600, 800, (200, 100, 100), corrupt=True),
                _normal(600, 800, (100, 190, 130)),
            ),
            corrupt_indices=(1,),
            expected_spreads=((0,), (1,), (2,)),
        ),
    }


COMIC_FIXTURE_SPECS = _make_specs()


def _png_bytes(page: ComicPageSpec, index: int) -> bytes:
    image = Image.new("RGB", (page.width, page.height), page.color)
    draw = ImageDraw.Draw(image)
    border = max(2, min(page.width, page.height) // 80)
    draw.rectangle(
        (border, border, page.width - border - 1, page.height - border - 1),
        outline=(245, 245, 245),
        width=border,
    )
    # A small page marker keeps pages visually distinguishable in screenshots
    # and gives future reader tests a stable centre feature to sample.
    marker = max(4, min(page.width, page.height) // 20)
    cx, cy = page.width // 2, page.height // 2
    draw.rectangle(
        (cx - marker, cy - marker, cx + marker, cy + marker),
        fill=(20, 20, 20),
    )
    draw.text((max(8, border * 3), max(8, border * 3)), str(index + 1), fill=(245, 245, 245))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def write_comic_fixture(directory: Path, case: str) -> ComicFixture:
    """Write one deterministic synthetic CBZ fixture into ``directory``."""
    try:
        spec = COMIC_FIXTURE_SPECS[case]
    except KeyError as exc:
        raise ValueError(f"unknown comic fixture: {case}") from exc
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{spec.name}.cbz"
    page_names = tuple(f"{index + 1:02d}.png" for index in range(len(spec.pages)))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index, (page, name) in enumerate(zip(spec.pages, page_names, strict=True)):
            if page.corrupt:
                archive.writestr(name, b"this is not a valid png image")
            else:
                archive.writestr(name, _png_bytes(page, index))
        if spec.direction == "rtl":
            archive.writestr(
                "ComicInfo.xml",
                "<?xml version='1.0' encoding='utf-8'?>"
                "<ComicInfo><Manga>YesAndRightToLeft</Manga></ComicInfo>",
            )
    return ComicFixture(path=path, spec=spec, page_names=page_names)


def write_invalid_archive(directory: Path) -> Path:
    """Write a file that looks like a CBZ but is not a zip archive."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "invalid_archive.cbz"
    path.write_bytes(b"not a zip archive")
    return path
