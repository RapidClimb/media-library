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


def shutdown_media_worker() -> None:
    shutdown_default_worker()


__all__ = [
    "ComicArchiveLimits",
    "MediaWorkerClient",
    "extract_source_isolated",
    "load_book_isolated",
    "parse_local_media_isolated",
    "probe_comic_pages_isolated",
    "read_comic_page_isolated",
    "render_thumbnail_isolated",
    "shutdown_media_worker",
]
