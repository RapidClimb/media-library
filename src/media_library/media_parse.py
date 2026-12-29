"""Narrow facade that runs untrusted media parsing in the W1 worker process."""

from __future__ import annotations

from pathlib import Path

from .media_worker_client import MediaWorkerClient, default_worker_client, shutdown_default_worker
from .reader_comic import ComicArchiveLimits, ComicProbeResult
from .reader_models import BookContent


def load_book_isolated(path: Path | str, *, timeout: float | None = None) -> BookContent:
    return default_worker_client().load_book(path, timeout=timeout)


def extract_source_isolated(
    path: Path | str,
    kind: str,
    *,
    relative_path: str = "",
    max_bytes: int | None = None,
    timeout: float | None = None,
) -> str:
    return default_worker_client().extract_source(
        path,
        kind,
        relative_path=relative_path,
        max_bytes=max_bytes,
        timeout=timeout,
    )


def read_comic_page_isolated(
    path: Path | str,
    page: str,
    *,
    limits: ComicArchiveLimits | None = None,
    timeout: float | None = None,
) -> bytes:
    return default_worker_client().read_comic_page(path, page, limits=limits, timeout=timeout)


def probe_comic_pages_isolated(
    path: Path | str,
    pages: list[str] | tuple[str, ...],
    *,
    limits: ComicArchiveLimits | None = None,
    timeout: float | None = None,
) -> ComicProbeResult:
    return default_worker_client().probe_comic_pages(path, pages, limits=limits, timeout=timeout)


def render_thumbnail_isolated(
    path: Path | str,
    *,
    max_width: int = 480,
    max_height: int = 270,
    timeout: float | None = None,
) -> bytes:
    return default_worker_client().render_thumbnail(
        path, max_width=max_width, max_height=max_height, timeout=timeout
    )


def parse_local_media_isolated(
    path: Path | str,
    kind: str,
    *,
    timeout: float | None = None,
) -> tuple[str, str, dict[str, str]] | None:
    payload = default_worker_client().parse_local_media(path, kind, timeout=timeout)
    if payload is None:
        return None
    return (
        str(payload["source_id"]),
        str(payload["source_ref"]),
        {str(key): str(value) for key, value in payload["fields"].items()},
    )


def decode_image_isolated(
    path: Path | str,
    *,
    max_side: int = 0,
    max_pixels: int | None = None,
    timeout: float | None = None,
) -> bytes:
    from . import image_decode

    pixels = image_decode.MAX_IMAGE_PIXELS if max_pixels is None else int(max_pixels)
    data, _mime = default_worker_client().decode_image(
        path, max_side=max_side, max_pixels=pixels, timeout=timeout
    )
    return data


def image_dhash_isolated(
    path: Path | str,
    *,
    max_pixels: int | None = None,
    timeout: float | None = None,
) -> tuple[int, tuple[int, int]]:
    from . import image_decode

    pixels = image_decode.MAX_IMAGE_PIXELS if max_pixels is None else int(max_pixels)
    return default_worker_client().image_dhash(path, max_pixels=pixels, timeout=timeout)


def scan_pages_isolated(
    path: Path | str,
    page_format: str,
    *,
    limits_payload: dict[str, int],
    timeout: float | None = None,
) -> dict[str, object]:
    return default_worker_client().scan_pages(
        path, page_format, limits=limits_payload, timeout=timeout
    )


def read_lrc_isolated(
    path: Path | str,
    *,
    timeout: float | None = None,
) -> list[tuple[float, str]]:
    return default_worker_client().read_lrc(path, timeout=timeout)


def probe_pdf_isolated(path: Path | str, *, timeout: float | None = None) -> dict[str, object]:
    return default_worker_client().pdf_probe(path, timeout=timeout)


def render_pdf_page_isolated(
    path: Path | str,
    page: int,
    *,
    width: int,
    height: int,
    timeout: float | None = None,
) -> bytes | None:
    result = default_worker_client().pdf_render_page(
        path, page, width=width, height=height, timeout=timeout
    )
    return None if result is None else result[0]


def normalize_cover_isolated(
    path: Path | str,
    *,
    max_side: int = 640,
    quality: int = 88,
    max_pixels: int | None = None,
    timeout: float | None = None,
) -> bytes:
    from . import image_decode

    pixels = image_decode.MAX_IMAGE_PIXELS if max_pixels is None else int(max_pixels)
    return default_worker_client().normalize_cover(
        path, max_side=max_side, quality=quality, max_pixels=pixels, timeout=timeout
    )


def bookmark_icon_isolated(
    path: Path | str,
    *,
    size: int = 64,
    max_pixels: int | None = None,
    timeout: float | None = None,
) -> bytes:
    from . import image_decode

    pixels = image_decode.MAX_IMAGE_PIXELS if max_pixels is None else int(max_pixels)
    return default_worker_client().bookmark_icon(
        path, size=size, max_pixels=pixels, timeout=timeout
    )


def shutdown_media_worker() -> None:
    shutdown_default_worker()


__all__ = [
    "ComicArchiveLimits",
    "MediaWorkerClient",
    "bookmark_icon_isolated",
    "decode_image_isolated",
    "extract_source_isolated",
    "image_dhash_isolated",
    "load_book_isolated",
    "normalize_cover_isolated",
    "parse_local_media_isolated",
    "probe_comic_pages_isolated",
    "probe_pdf_isolated",
    "read_comic_page_isolated",
    "read_lrc_isolated",
    "render_pdf_page_isolated",
    "render_thumbnail_isolated",
    "scan_pages_isolated",
    "shutdown_media_worker",
]
