"""Synthetic comic archives and PDFs for duplicate page tests (N-15)."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageDraw

PAGE_COLORS = (
    (214, 74, 62),
    (58, 132, 208),
    (64, 168, 112),
    (222, 178, 62),
    (152, 96, 204),
    (64, 168, 180),
    (196, 108, 56),
    (110, 124, 136),
)


def page_image(seed: int, size: tuple[int, int] = (160, 220)) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size, PAGE_COLORS[seed % len(PAGE_COLORS)])
    draw = ImageDraw.Draw(image)
    x = 8 + (seed * 37) % max(1, width // 2)
    y = 10 + (seed * 53) % max(1, height // 2)
    draw.rectangle((x, y, x + width // 3, y + height // 4), fill=(22, 22, 24))
    draw.ellipse(
        (width - x - width // 3, height - y - height // 4, width - x, height - y),
        fill=(246, 244, 240),
    )
    ink = ((seed * 61) % 190 + 25, (seed * 83) % 190 + 25, (seed * 97) % 190 + 25)
    for index in range(seed % 4 + 2):
        draw.line(
            (0, height // 5 * index, width, height // 3 + index * 7),
            fill=ink,
            width=3,
        )
    return image


def blank_image(size: tuple[int, int] = (160, 220)) -> Image.Image:
    return Image.new("RGB", size, (250, 250, 250))


def image_bytes(image: Image.Image, image_format: str = "PNG", **save_kwargs: object) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **save_kwargs)
    return buffer.getvalue()


def png_page(seed: int) -> bytes:
    return image_bytes(page_image(seed), "PNG")


def jpeg_page(seed: int) -> bytes:
    return image_bytes(page_image(seed), "JPEG", quality=95)


def blank_png() -> bytes:
    return image_bytes(blank_image(), "PNG")


def write_cbz(
    path: Path,
    entries: Sequence[tuple[str, bytes]],
    *,
    extra: dict[str, bytes] | None = None,
) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return path


def write_pdf(path: Path, pages: Sequence[int | None]) -> Path:
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPageSize, QPainter, QPdfWriter, QPen

    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(72)
    painter = QPainter(writer)
    try:
        for index, seed in enumerate(pages):
            if index:
                writer.newPage()
            if seed is None:
                continue
            painter.fillRect(QRectF(0, 0, 595, 842), QColor(*PAGE_COLORS[seed % len(PAGE_COLORS)]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(22, 22, 24))
            x = 40 + (seed * 37) % 200
            y = 60 + (seed * 53) % 380
            painter.drawRect(QRectF(x, y, 220, 150))
            painter.setBrush(QColor(246, 244, 240))
            painter.drawEllipse(QRectF(360 - x * 0.4, 560 - y * 0.2, 150, 150))
            ink = QColor(
                (seed * 61) % 190 + 25,
                (seed * 83) % 190 + 25,
                (seed * 97) % 190 + 25,
            )
            painter.setPen(QPen(ink, 7))
            for stripe in range(seed % 4 + 2):
                painter.drawLine(
                    QPointF(30, 80 + stripe * 100),
                    QPointF(560, 140 + stripe * 70 + seed * 3),
                )
    finally:
        painter.end()
    return path
