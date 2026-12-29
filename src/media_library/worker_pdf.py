"""Worker-side PDF probing and bounded page rendering with a small LRU cache."""

from __future__ import annotations

import os
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_PAGE_COUNT = 10_000
MAX_RENDER_AREA = 12_000_000
MAX_RENDER_SIDE = 4096
MAX_CACHED_DOCUMENTS = 2
MAX_ENCRYPTION_KEYS = 8
MAX_IMAGE_OUTPUT_BYTES = 128 * 1024 * 1024

_QT_APP: Any = None


@dataclass(frozen=True, slots=True)
class PdfProbeResult:
    """Structured result of a PDF probe."""

    status: str
    page_count: int = 0
    sizes: tuple[tuple[float, float], ...] = ()
    error_code: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass(frozen=True, slots=True)
class PdfRenderResult:
    """Structured result of rendering one PDF page."""

    status: str
    data: bytes | None = None
    mime: str = ""
    width: int = 0
    height: int = 0
    error_code: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok" and self.data is not None

    @property
    def image_bytes(self) -> bytes | None:
        return self.data if self.ok else None


def _ensure_qt_app() -> None:
    global _QT_APP
    if _QT_APP is not None:
        return
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(["media-library-worker"])
    _QT_APP = app


def _file_key(path: Path) -> tuple[str, int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (os.path.abspath(os.fspath(path)), int(stat.st_size), int(stat.st_mtime_ns))


def _pdf_issue(path: Path) -> str | None:
    from .duplicate_pages import (
        ISSUE_ENCRYPTED,
        ISSUE_UNREADABLE,
        _FileIssue,
        _pdf_contains_encrypt_marker,
    )

    try:
        if _pdf_contains_encrypt_marker(path):
            return ISSUE_ENCRYPTED
    except _FileIssue as issue:
        return issue.kind
    except OSError:
        return ISSUE_UNREADABLE
    return None


class _PdfCache:
    def __init__(self) -> None:
        self._entries: OrderedDict[tuple[str, int, int], Any] = OrderedDict()
        self._encryption_keys: OrderedDict[tuple[str, int, int], bool] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def snapshot(self) -> dict[str, int]:
        return {
            "size": len(self._entries),
            "capacity": MAX_CACHED_DOCUMENTS,
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
        }

    def clear(self) -> None:
        for document in self._entries.values():
            self._close(document)
        self._entries.clear()
        self._encryption_keys.clear()

    @staticmethod
    def _close(document: Any) -> None:
        try:
            document.close()
        except Exception:
            pass

    def _is_encrypted(self, path: Path, key: tuple[str, int, int]) -> str | None:
        cached = self._encryption_keys.get(key)
        if cached is not None:
            self._encryption_keys.move_to_end(key)
            return "encrypted" if cached else None
        issue = _pdf_issue(path)
        self._encryption_keys[key] = issue == "encrypted"
        while len(self._encryption_keys) > MAX_ENCRYPTION_KEYS:
            self._encryption_keys.popitem(last=False)
        return issue

    def _evict_path(self, path_text: str, keep_key: tuple[str, int, int] | None = None) -> None:
        for key in list(self._entries):
            if key[0] == path_text and key != keep_key:
                document = self._entries.pop(key)
                self._close(document)
                self.evictions += 1

    def acquire(self, path: Path) -> tuple[Any | None, str, str]:
        """Return ``(document, status, error_code)`` for a valid document."""
        key = _file_key(path)
        if key is None:
            return None, "error", "not_found"
        issue = self._is_encrypted(path, key)
        if issue == "encrypted":
            return None, "password_required", "encrypted"
        if issue in ("missing", "reparse"):
            return None, "error", "not_found" if issue == "missing" else "unsupported"
        if issue is not None:
            return None, "error", "unreadable"
        cached = self._entries.get(key)
        if cached is not None:
            self._entries.move_to_end(key)
            self.hits += 1
            return cached, "ok", ""
        try:
            _ensure_qt_app()
            from PySide6.QtPdf import QPdfDocument
        except Exception:
            return None, "unsupported", "pdf_unavailable"
        self._evict_path(key[0])
        document = QPdfDocument()
        try:
            error = document.load(str(path))
            if document.status() != QPdfDocument.Status.Ready or error != QPdfDocument.Error.None_:
                self._close(document)
                return None, "corrupt", "load_failed"
        except Exception:
            self._close(document)
            return None, "corrupt", "load_failed"
        while len(self._entries) >= MAX_CACHED_DOCUMENTS:
            _old_key, old_document = self._entries.popitem(last=False)
            self._close(old_document)
            self.evictions += 1
        self._entries[key] = document
        self.misses += 1
        return document, "ok", ""


_CACHE = _PdfCache()


def clear_pdf_cache() -> None:
    _CACHE.clear()


def pdf_cache_snapshot() -> dict[str, int]:
    return _CACHE.snapshot()


def probe_pdf(path: Path) -> dict[str, Any]:
    """Probe a PDF using the cached worker-side document handle."""
    document, status, error_code = _CACHE.acquire(path)
    if document is None:
        return {"status": status, "error_code": error_code}
    try:
        from PySide6.QtPdf import QPdfDocument

        if document.status() != QPdfDocument.Status.Ready:
            return {"status": "corrupt", "error_code": "load_failed"}
        count = int(document.pageCount())
        if count <= 0:
            return {"status": "corrupt", "error_code": "empty"}
        if count > MAX_PAGE_COUNT:
            return {
                "status": "too_many_pages",
                "error_code": "page_count_exceeded",
                "page_count": count,
            }
        sizes: list[list[float]] = []
        for index in range(count):
            size = document.pagePointSize(index)
            sizes.append([float(size.width()), float(size.height())])
        return {
            "status": "ok",
            "error_code": "",
            "page_count": count,
            "sizes": sizes,
        }
    except Exception:
        return {"status": "error", "error_code": "probe_failed"}


def render_pdf_page(path: Path, page: int, width: int, height: int) -> tuple[dict[str, Any], bytes]:
    """Render one page to lossless PNG bytes inside the worker process."""
    if width < 8 or height < 8 or width > MAX_RENDER_SIDE or height > MAX_RENDER_SIDE:
        return {"status": "too_large", "error_code": "render_size_invalid"}, b""
    if width * height > MAX_RENDER_AREA:
        return {"status": "too_large", "error_code": "render_area_exceeded"}, b""
    document, status, error_code = _CACHE.acquire(path)
    if document is None:
        return {"status": status, "error_code": error_code}, b""
    try:
        from PIL import Image as PILImage
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage

        count = int(document.pageCount())
        if page < 0 or page >= count:
            return {"status": "error", "error_code": "invalid_page"}, b""
        image = document.render(page, QSize(width, height))
        if image.isNull() or image.width() <= 0 or image.height() <= 0:
            return {"status": "error", "error_code": "render_failed"}, b""
        rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
        image_width, image_height = rgba.width(), rgba.height()
        stride = rgba.bytesPerLine()
        raw = bytes(rgba.constBits())
        rgba_image = PILImage.frombytes(
            "RGBA", (image_width, image_height), raw, "raw", "RGBA", stride, 1
        )
        rgb = PILImage.new("RGB", (image_width, image_height), (255, 255, 255))
        rgb.paste(rgba_image.convert("RGB"), mask=rgba_image.getchannel("A"))
        import io

        buffer = io.BytesIO()
        rgb.convert("RGBA").save(buffer, "PNG", compress_level=1)
        data = buffer.getvalue()
        if len(data) > MAX_IMAGE_OUTPUT_BYTES:
            return {"status": "too_large", "error_code": "output_too_large"}, b""
        return {
            "status": "ok",
            "error_code": "",
            "mime": "png",
            "width": int(image_width),
            "height": int(image_height),
        }, data
    except Exception:
        return {"status": "error", "error_code": "render_failed"}, b""
