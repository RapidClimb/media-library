"""Bounded Pillow decoding shared by every image entry point (S1).

Pillow's default decompression-bomb guard only warns above ~89 MP and raises
above ~179 MP, while a tiny compressed image below that threshold can still
expand to gigabytes during ``load()``/``convert()``.  All image entry points
must open through :func:`open_image_bounded`, which checks the declared header
dimensions against :data:`MAX_IMAGE_PIXELS` (48 MP by default) *before* any
pixel decode and upgrades ``Image.DecompressionBombWarning`` to an error.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from PIL import Image

MAX_IMAGE_PIXELS = 48_000_000


class ImageTooLargeError(ValueError):
    """An image exceeds the shared pixel decode limit and was not loaded."""

    def __init__(self, width: int | None, height: int | None, limit: int) -> None:
        self.width = width
        self.height = height
        self.limit = int(limit)
        self.pixels = int(width) * int(height) if width is not None and height is not None else None
        if self.pixels is not None:
            message = (
                f"Image {width}x{height} ({self.pixels:,} pixels) exceeds the "
                f"{self.limit:,} pixel decode limit (48 MP default)."
            )
        else:
            message = f"Image exceeds the {self.limit:,} pixel decode limit (48 MP default)."
        super().__init__(message)


@contextmanager
def open_image_bounded(source: Any, *, max_pixels: int | None = None) -> Iterator[Image.Image]:
    """Open ``source`` without decoding pixels, enforcing a hard pixel limit.

    The declared image size is checked before yielding, so callers never call
    ``load()``/``convert()`` on an oversized bitmap.  Warnings and Pillow bomb
    errors are normalized to :class:`ImageTooLargeError`; corrupt or
    unsupported files still raise Pillow/``OSError`` errors for callers' existing
    fallbacks.  ``Image.MAX_IMAGE_PIXELS`` is never modified.
    """
    limit = MAX_IMAGE_PIXELS if max_pixels is None else int(max_pixels)
    if limit <= 0:
        raise ValueError("max_pixels must be positive")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        image: Image.Image | None = None
        try:
            try:
                image = Image.open(source)
            except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
                raise ImageTooLargeError(None, None, limit) from exc
            width, height = image.size
            try:
                width_int = int(width)
                height_int = int(height)
            except (TypeError, ValueError) as exc:
                raise ValueError("image has invalid dimensions") from exc
            if width_int <= 0 or height_int <= 0:
                raise ValueError("image has invalid dimensions")
            if width_int * height_int > limit:
                raise ImageTooLargeError(width_int, height_int, limit)
            try:
                yield image
            except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
                raise ImageTooLargeError(width_int, height_int, limit) from exc
        finally:
            if image is not None:
                image.close()


__all__ = ["MAX_IMAGE_PIXELS", "ImageTooLargeError", "open_image_bounded"]
