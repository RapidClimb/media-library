"""Pure layout rules for the comic reader (N-02).

Keeping spread pairing, reading-order mapping and fit arithmetic free of Qt
makes the rules directly testable with the synthetic comic fixtures.
"""

from __future__ import annotations

from collections.abc import Sequence

COMIC_DIRECTIONS: tuple[str, ...] = ("ltr", "rtl")
COMIC_LAYOUTS: tuple[str, ...] = ("single", "double", "manga_double")
COMIC_FITS: tuple[str, ...] = ("height", "width", "original")
DEFAULT_COMIC_DIRECTION = "ltr"
DEFAULT_COMIC_LAYOUT = "single"
DEFAULT_COMIC_FIT = "height"


def normalize_comic_choice(value: object, allowed: tuple[str, ...], default: str) -> str:
    """Return ``value`` when it is one of the supported reader options."""
    return value if isinstance(value, str) and value in allowed else default


def is_wide_page(size: tuple[int, int] | None) -> bool:
    """Whether a landscape image already spans two pages (shown alone)."""
    if size is None:
        return False
    width, height = size
    return width > 0 and height > 0 and width > height


def build_comic_spreads(
    page_count: int,
    sizes: Sequence[tuple[int, int] | None],
    layout: str,
) -> tuple[tuple[int, ...], ...]:
    """Group zero-based pages into displayed spreads.

    * ``single`` shows one page at a time.
    * ``double`` pairs pages from the start, except landscape pages which
      occupy a spread on their own and break the current pair.
    * ``manga_double`` keeps page 0 as a single cover before pairing.
    """
    if page_count <= 0:
        return ()
    if layout not in COMIC_LAYOUTS or layout == "single":
        return tuple((index,) for index in range(page_count))

    def size_at(index: int) -> tuple[int, int] | None:
        return sizes[index] if index < len(sizes) else None

    groups: list[tuple[int, ...]] = []
    index = 0
    if layout == "manga_double" and page_count > 1:
        groups.append((0,))
        index = 1
    while index < page_count:
        if is_wide_page(size_at(index)):
            groups.append((index,))
            index += 1
            continue
        if index + 1 < page_count and not is_wide_page(size_at(index + 1)):
            groups.append((index, index + 1))
            index += 2
        else:
            groups.append((index,))
            index += 1
    return tuple(groups)


def comic_spread_index(spreads: Sequence[tuple[int, ...]], page_index: int) -> int:
    """Find the spread containing ``page_index`` (clamped to valid bounds)."""
    if not spreads:
        return 0
    clamped = max(0, int(page_index))
    for index, group in enumerate(spreads):
        if clamped in group:
            return index
    return len(spreads) - 1 if clamped >= spreads[-1][-1] else 0


def visual_page_order(group: Sequence[int], direction: str) -> tuple[int, ...]:
    """Order pages left-to-right for display; RTL keeps the first page right."""
    pages = tuple(group)
    return tuple(reversed(pages)) if direction == "rtl" else pages


def fit_comic_size(
    natural_width: int,
    natural_height: int,
    viewport_width: int,
    viewport_height: int,
    fit: str,
) -> tuple[int, int]:
    """Return the displayed content size for the requested fit mode."""
    width = max(1, int(natural_width))
    height = max(1, int(natural_height))
    if fit == "original":
        return width, height
    if fit == "width":
        if viewport_width <= 1:
            return width, height
        return viewport_width, max(1, round(viewport_width * height / width))
    if fit == "height":
        if viewport_height <= 1:
            return width, height
        return max(1, round(viewport_height * width / height)), viewport_height
    return width, height


def spread_natural_size(
    sizes: Sequence[tuple[int, int] | None], group: Sequence[int]
) -> tuple[int, int] | None:
    """Natural pixel size of a single page or a side-by-side spread."""
    if not group:
        return None
    known: list[tuple[int, int]] = []
    for index in group:
        size = sizes[index] if 0 <= index < len(sizes) else None
        if size is None or size[0] <= 0 or size[1] <= 0:
            return None
        known.append(size)
    if len(known) == 1:
        return known[0]
    target_height = max(height for _width, height in known)
    total_width = sum(max(1, round(width * target_height / height)) for width, height in known)
    return total_width, target_height
