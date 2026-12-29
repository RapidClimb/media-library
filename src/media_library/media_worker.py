"""Isolated worker process for untrusted media parsing (W1).

The worker is deliberately transport-only: it accepts a narrow allow-list of
bounded parsing operations over length-prefixed JSON frames on stdin/stdout.
It never reads credentials, configuration, network resources, or writes files.
This process boundary protects the GUI from crashes, hangs and memory growth;
it is *not* an OS permission sandbox.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from .errors import to_app_error
from .filesystem import regular_file_stat
from .image_decode import ImageTooLargeError
from .reader import load_book
from .reader_comic import ComicArchiveLimits, probe_comic_page_sizes_bounded, read_comic_page
from .reader_models import (
    BookChapter,
    BookContent,
    ReaderError,
    TocEntry,
)
from .text_sources import (
    MAX_TEXT_FILE_BYTES,
    SOURCE_KINDS,
    SourceTooLarge,
    SourceUnsupported,
    extract_source,
)
from .worker_protocol import (
    MAX_COMIC_PAGE_OUTPUT_BYTES,
    MAX_CONTROL_HEADER_BYTES,
    MAX_IMAGE_OUTPUT_BYTES,
    MAX_SMALL_IMAGE_OUTPUT_BYTES,
    MAX_TEXT_OUTPUT_BYTES,
    MAX_THUMBNAIL_OUTPUT_BYTES,
    MAX_TXT_RESULT_BYTES,
    PROTOCOL_VERSION,
    FrameError,
    decode_packet,
    encode_packet,
    max_binary_bytes_for_op,
)

MAX_REQUEST_FRAME_BYTES = MAX_CONTROL_HEADER_BYTES
MAX_RESPONSE_FRAME_BYTES = MAX_CONTROL_HEADER_BYTES
MAX_PATH_CHARS = 4096
_QT_APP: Any = None
ALLOWED_OPS = frozenset(
    {
        "ping",
        "load_book",
        "extract_source",
        "read_comic_page",
        "probe_comic_pages",
        "render_thumbnail",
        "parse_local_media",
        "decode_image",
        "image_dhash",
        "scan_pages",
        "pdf_probe",
        "pdf_render_page",
        "normalize_cover",
        "bookmark_icon",
        "read_lrc",
        "cancel",
    }
)


@dataclass(frozen=True, slots=True)
class BinaryResult:
    """Operation result split into JSON metadata and a raw binary tail."""

    result: dict[str, Any]
    binary: bytes = b""


def encode_frame(message: dict[str, Any]) -> bytes:
    return encode_packet(message)


def decode_frame(
    stream: BinaryIO, *, max_bytes: int = MAX_REQUEST_FRAME_BYTES
) -> dict[str, Any] | None:
    packet = decode_packet(stream, max_control_bytes=max_bytes, max_binary_bytes=0)
    return None if packet is None else packet[0]


def _path_param(params: dict[str, Any], key: str = "path") -> Path:
    value = params.get(key)
    if not isinstance(value, str) or not value or len(value) > MAX_PATH_CHARS:
        raise ValueError("invalid path parameter")
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("path must be absolute")
    if regular_file_stat(path) is None:
        raise FileNotFoundError("media path does not exist or is not a regular file")
    return path


def _int_param(params: dict[str, Any], key: str, default: int, minimum: int, maximum: int) -> int:
    value = params.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{key} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{key} is out of range")
    return value


def serialize_book(content: BookContent) -> BinaryResult:
    chapters: list[dict[str, Any]] = []
    chunks: list[bytes] = []
    total = 0
    for chapter in content.chapters:
        encoded = chapter.text.encode("utf-8")
        total += len(encoded)
        if total > MAX_TXT_RESULT_BYTES:
            raise ReaderError("文本结果超过了安全传输上限")
        chapters.append({"title": chapter.title, "text_length": len(encoded)})
        chunks.append(encoded)
    result = {
        "path": str(content.path),
        "kind": content.kind,
        "title": content.title,
        "chapters": chapters,
        "pages": list(content.pages),
        "toc": [
            {"title": entry.title, "chapter": entry.chapter, "level": entry.level}
            for entry in content.toc
        ],
    }
    return BinaryResult(result, b"".join(chunks))


def deserialize_book(
    data: dict[str, Any], binary: bytes = b"", *, fallback_path: Path
) -> BookContent:
    if not isinstance(data, dict):
        raise ValueError("book result must be an object")
    path_value = data.get("path")
    path = Path(path_value) if isinstance(path_value, str) and path_value else fallback_path
    kind = data.get("kind")
    title = data.get("title")
    if (
        not isinstance(kind, str)
        or kind not in {"txt", "epub", "docx", "comic", "pdf"}
        or not isinstance(title, str)
    ):
        raise ValueError("book result fields are invalid")
    chapters_raw = data.get("chapters", [])
    pages_raw = data.get("pages", [])
    toc_raw = data.get("toc", [])
    if (
        not isinstance(chapters_raw, list)
        or not isinstance(pages_raw, list)
        or not isinstance(toc_raw, list)
    ):
        raise ValueError("book collections are invalid")
    chapters: list[BookChapter] = []
    offset = 0
    for item in chapters_raw:
        if not isinstance(item, dict) or "title" not in item or not isinstance(item["title"], str):
            raise ValueError("book chapter entry is invalid")
        length = item.get("text_length")
        if isinstance(length, bool) or not isinstance(length, int) or length < 0:
            raise ValueError("book chapter length is invalid")
        end = offset + length
        if end > len(binary):
            raise ValueError("book text payload is truncated")
        try:
            text = binary[offset:end].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("book text payload is not valid UTF-8") from exc
        chapters.append(BookChapter(title=item["title"], text=text))
        offset = end
    if offset != len(binary):
        raise ValueError("book text payload length mismatch")
    pages: list[str] = []
    for page in pages_raw:
        if not isinstance(page, str):
            raise ValueError("book page entry is invalid")
        pages.append(page)
    toc: list[TocEntry] = []
    for item in toc_raw:
        if (
            not isinstance(item, dict)
            or "title" not in item
            or "chapter" not in item
            or not isinstance(item["title"], str)
        ):
            raise ValueError("book toc entry is invalid")
        chapter = item["chapter"]
        level = item.get("level", 0)
        if isinstance(chapter, bool) or not isinstance(chapter, int):
            raise ValueError("book toc chapter is invalid")
        if isinstance(level, bool) or not isinstance(level, int) or level < 0:
            raise ValueError("book toc level is invalid")
        if chapter < 0 or chapter >= len(chapters):
            raise ValueError("book toc chapter is out of range")
        toc.append(TocEntry(title=item["title"], chapter=chapter, level=level))
    return BookContent(
        path=path,
        kind=kind,
        title=title,
        chapters=tuple(chapters),
        pages=tuple(pages),
        toc=tuple(toc),
    )


def _comic_limits(params: dict[str, Any], key: str = "limits") -> ComicArchiveLimits | None:
    raw = params.get(key)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("limits must be an object")
    base = ComicArchiveLimits()
    return ComicArchiveLimits(
        max_entries=_int_param(raw, "max_entries", base.max_entries, 1, 100_000),
        max_pages=_int_param(raw, "max_pages", base.max_pages, 1, 100_000),
        max_page_bytes=_int_param(raw, "max_page_bytes", base.max_page_bytes, 1, 256 * 1024 * 1024),
        max_total_uncompressed_bytes=_int_param(
            raw,
            "max_total_uncompressed_bytes",
            base.max_total_uncompressed_bytes,
            1,
            4 * 1024 * 1024 * 1024,
        ),
        max_probe_pages=_int_param(raw, "max_probe_pages", base.max_probe_pages, 1, 100_000),
        max_probe_total_bytes=_int_param(
            raw,
            "max_probe_total_bytes",
            base.max_probe_total_bytes,
            1,
            1024 * 1024 * 1024,
        ),
        max_probe_header_bytes=_int_param(
            raw,
            "max_probe_header_bytes",
            base.max_probe_header_bytes,
            1,
            1024 * 1024,
        ),
    )


def _read_bounded_file(path: Path, limit: int) -> bytes | None:
    try:
        if path.stat().st_size > limit:
            return None
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    return data if len(data) <= limit else None


def _max_pixels_param(params: dict[str, Any]) -> int:
    return _int_param(params, "max_pixels", 48_000_000, 1, 192_000_000)


def _ensure_offscreen_qt_app() -> None:
    global _QT_APP
    if _QT_APP is not None:
        return
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(["media-library-worker"])
    _QT_APP = app


class _PngOutputTooLarge(Exception):
    """Internal signal that an encoded PNG exceeded its operation budget."""


class _PngOutputSink:
    """Bounded in-memory PNG sink used without temporary files."""

    def __init__(self, limit: int, *, collect: bool) -> None:
        self._limit = int(limit)
        self._collect = collect
        self._size = 0
        self._buffer = bytearray() if collect else None

    @property
    def size(self) -> int:
        return self._size

    def write(self, data: bytes) -> int:
        next_size = self._size + len(data)
        if next_size > self._limit:
            raise _PngOutputTooLarge
        self._size = next_size
        if self._buffer is not None:
            self._buffer.extend(data)
        return len(data)

    def tell(self) -> int:
        return self._size

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0 and offset == 0:
            self._size = 0
            if self._buffer is not None:
                self._buffer.clear()
            return 0
        raise OSError("unsupported seek")

    def flush(self) -> None:
        return None

    def to_bytes(self) -> bytes:
        if self._buffer is None:
            raise ValueError("sink is not collecting output")
        return bytes(self._buffer)


def _encode_image_payload(
    image: Any,
    *,
    max_bytes: int = MAX_IMAGE_OUTPUT_BYTES,
    error_message: str = "图片解码结果超过安全上限",
) -> BinaryResult:
    """Encode a decoded image as lossless PNG with a bounded memory-first pass.

    The first pass discards bytes and aborts as soon as the encoded size would
    exceed the operation budget; only a size that fits is encoded a second time
    into the returned binary payload. This keeps oversized high-entropy images
    from materializing a full output buffer next to the decoded bitmap.
    """
    width, height = image.size
    counting = _PngOutputSink(max_bytes, collect=False)
    try:
        image.save(counting, "PNG", compress_level=1)
    except _PngOutputTooLarge:
        raise ReaderError(error_message) from None
    if counting.size > max_bytes:
        raise ReaderError(error_message)
    collecting = _PngOutputSink(counting.size, collect=True)
    try:
        image.save(collecting, "PNG", compress_level=1)
    except _PngOutputTooLarge:
        raise ReaderError(error_message) from None
    data = collecting.to_bytes()
    return BinaryResult(
        {"mime": "png", "width": int(width), "height": int(height)},
        data,
    )


def _decode_comic_page_result(
    path: Path, page: str, limits: ComicArchiveLimits | None, max_pixels: int
) -> BinaryResult:
    """Decode one archive page safely in the worker; return lossless PNG bytes."""
    import io

    from PIL import ImageOps

    from .image_decode import open_image_bounded
    from .image_plugins import register_image_plugins

    raw = read_comic_page(path, page, limits=limits)
    try:
        register_image_plugins()
        with open_image_bounded(io.BytesIO(raw), max_pixels=max_pixels) as source_image:
            ImageOps.exif_transpose(source_image, in_place=True)
            source_image.load()
            encoded = source_image
            owns_encoded = False
            if source_image.mode not in ("RGB", "RGBA", "L", "LA"):
                encoded = source_image.convert("RGBA")
                owns_encoded = True
                source_image.close()
            try:
                return _encode_image_payload(
                    encoded,
                    max_bytes=MAX_COMIC_PAGE_OUTPUT_BYTES,
                    error_message="漫画页面解码结果超过安全上限",
                )
            finally:
                if owns_encoded:
                    encoded.close()
    except ReaderError:
        raise
    except ImageTooLargeError:
        raise
    except Exception as exc:
        raise ReaderError("漫画页面图像数据损坏或格式不受支持") from exc


def handle_request(op: str, params: dict[str, Any]) -> dict[str, Any] | BinaryResult:
    if op == "ping":
        return {"pong": True, "protocol_version": PROTOCOL_VERSION}
    if op == "cancel":
        return {"cancelled": True}
    if op == "load_book":
        return serialize_book(load_book(_path_param(params)))
    if op == "extract_source":
        path = _path_param(params)
        kind = params.get("kind")
        if not isinstance(kind, str) or kind not in SOURCE_KINDS:
            raise ValueError("invalid source kind")
        relative_path = params.get("relative_path", "")
        if not isinstance(relative_path, str) or len(relative_path) > 1024:
            raise ValueError("invalid relative_path")
        max_bytes = _int_param(params, "max_bytes", MAX_TEXT_FILE_BYTES, 1, MAX_TEXT_FILE_BYTES)
        text = extract_source(path, kind, relative_path=relative_path, max_bytes=max_bytes)
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_TEXT_OUTPUT_BYTES:
            raise ReaderError("文本结果超过了安全传输上限")
        return BinaryResult({"text_length": len(encoded)}, encoded)
    if op == "read_comic_page":
        path = _path_param(params)
        page = params.get("page")
        if not isinstance(page, str) or not page or len(page) > 1024:
            raise ValueError("invalid comic page")
        return _decode_comic_page_result(
            path, page, _comic_limits(params), _max_pixels_param(params)
        )
    if op == "render_thumbnail":
        import io

        from PIL import Image, ImageOps

        from .image_decode import open_image_bounded
        from .image_plugins import register_image_plugins

        path = _path_param(params)
        max_width = _int_param(params, "max_width", 480, 1, 2048)
        max_height = _int_param(params, "max_height", 270, 1, 2048)
        register_image_plugins()
        with open_image_bounded(path) as source_image:
            image = ImageOps.exif_transpose(source_image).convert("RGB")
            image.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=84, optimize=True)
        data = buffer.getvalue()
        if len(data) > MAX_THUMBNAIL_OUTPUT_BYTES:
            raise ValueError("thumbnail output exceeds size limit")
        return BinaryResult({"mime": "jpeg"}, data)
    if op == "parse_local_media":
        from .metadata.local_sources import (
            MAX_LRC_BYTES,
            MAX_TEXT_BYTES,
            MAX_XML_BYTES,
            parse_audio_file,
            parse_comic_archive,
            parse_comic_info,
            parse_epub_file,
            parse_lrc,
            parse_nfo,
        )

        path = _path_param(params)
        kind = params.get("kind")
        if kind in ("nfo_file", "comicinfo_file", "lrc_file"):
            limit = {
                "nfo_file": MAX_TEXT_BYTES,
                "comicinfo_file": MAX_XML_BYTES,
                "lrc_file": MAX_LRC_BYTES,
            }[kind]
            payload_bytes = _read_bounded_file(path, limit)
            if payload_bytes is None:
                return {"candidate": None}
            if kind == "nfo_file":
                candidate = parse_nfo(payload_bytes, path.name)
            elif kind == "comicinfo_file":
                candidate = parse_comic_info(payload_bytes, path.name)
            else:
                candidate = parse_lrc(payload_bytes, path.name)
        else:
            parsers = {
                "comic_archive": parse_comic_archive,
                "epub_file": parse_epub_file,
                "audio_file": parse_audio_file,
            }
            if not isinstance(kind, str) or kind not in parsers:
                raise ValueError("invalid local metadata kind")
            candidate = parsers[kind](path)
        if candidate is None:
            return {"candidate": None}
        return {
            "candidate": {
                "source_id": candidate.source_id,
                "source_ref": candidate.source_ref,
                "fields": dict(candidate.fields),
            }
        }
    if op == "read_lrc":
        from .metadata.local_sources import MAX_LRC_BYTES
        from .playback.lrc import parse_lrc_bytes

        path = _path_param(params)
        payload = _read_bounded_file(path, MAX_LRC_BYTES)
        if payload is None:
            return {"lines": []}
        return {"lines": [[float(seconds), text] for seconds, text in parse_lrc_bytes(payload)]}
    if op == "probe_comic_pages":
        path = _path_param(params)
        pages = params.get("pages")
        if not isinstance(pages, list) or len(pages) > 10_000:
            raise ValueError("invalid comic pages")
        if not all(isinstance(page, str) and len(page) <= 1024 for page in pages):
            raise ValueError("invalid comic page name")
        result = probe_comic_page_sizes_bounded(path, pages, limits=_comic_limits(params))
        return {
            "sizes": [
                None if size is None else [int(size[0]), int(size[1])] for size in result.sizes
            ],
            "pages_probed": result.pages_probed,
            "bytes_read": result.bytes_read,
            "budget_exhausted": result.budget_exhausted,
        }
    if op == "decode_image":
        from PIL import Image, ImageOps

        from .image_decode import open_image_bounded
        from .image_plugins import register_image_plugins

        path = _path_param(params)
        max_side = _int_param(params, "max_side", 0, 0, 16384)
        max_pixels = _max_pixels_param(params)
        register_image_plugins()
        with open_image_bounded(path, max_pixels=max_pixels) as source_image:
            ImageOps.exif_transpose(source_image, in_place=True)
            if max_side > 0:
                source_image.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
            source_image.load()
            encoded_image = source_image
            owns_image = False
            if source_image.mode not in ("RGB", "RGBA", "L", "LA"):
                encoded_image = source_image.convert("RGBA")
                owns_image = True
                source_image.close()
            try:
                return _encode_image_payload(encoded_image)
            finally:
                if owns_image:
                    encoded_image.close()
    if op == "image_dhash":
        from .storage.similar_images import difference_hash_local

        path = _path_param(params)
        max_pixels = _max_pixels_param(params)
        value, (width, height) = difference_hash_local(path, max_pixels=max_pixels)
        return {"hash": int(value), "width": int(width), "height": int(height)}
    if op == "scan_pages":
        from .duplicate_pages import PageScanLimits, scan_page_file_payload

        path = _path_param(params)
        page_format = params.get("format")
        if page_format not in ("cbz", "pdf"):
            raise ValueError("invalid page format")
        raw_limits = params.get("limits")
        if not isinstance(raw_limits, dict):
            raise ValueError("limits must be an object")
        base = PageScanLimits()
        limits = PageScanLimits(
            max_file_bytes=_int_param(
                raw_limits, "max_file_bytes", base.max_file_bytes, 1, 4 * 1024 * 1024 * 1024
            ),
            max_pages_per_file=_int_param(
                raw_limits, "max_pages_per_file", base.max_pages_per_file, 1, 100_000
            ),
            max_archive_entries=_int_param(
                raw_limits, "max_archive_entries", base.max_archive_entries, 1, 100_000
            ),
            max_entry_bytes=_int_param(
                raw_limits, "max_entry_bytes", base.max_entry_bytes, 1, 256 * 1024 * 1024
            ),
            max_total_uncompressed_bytes=_int_param(
                raw_limits,
                "max_total_uncompressed_bytes",
                base.max_total_uncompressed_bytes,
                1,
                4 * 1024 * 1024 * 1024,
            ),
            max_image_pixels=_int_param(
                raw_limits, "max_image_pixels", base.max_image_pixels, 1, 192_000_000
            ),
        )
        if page_format == "pdf":
            try:
                _ensure_offscreen_qt_app()
            except Exception:
                return {"file_issue": "unavailable"}
        return scan_page_file_payload(path, page_format, limits)
    if op == "pdf_probe":
        from .worker_pdf import probe_pdf

        return probe_pdf(_path_param(params))
    if op == "pdf_render_page":
        from .worker_pdf import render_pdf_page

        path = _path_param(params)
        page = _int_param(params, "page", 0, 0, 200_000)
        width = _int_param(params, "width", 64, 8, 4096)
        height = _int_param(params, "height", 64, 8, 4096)
        pdf_result, binary = render_pdf_page(path, page, width, height)
        if binary:
            return BinaryResult(pdf_result, binary)
        return pdf_result
    if op == "normalize_cover":
        import io

        from PIL import Image, ImageOps

        from .image_decode import open_image_bounded
        from .image_plugins import register_image_plugins

        path = _path_param(params)
        max_side = _int_param(params, "max_side", 640, 1, 4096)
        quality = _int_param(params, "quality", 88, 1, 95)
        max_pixels = _max_pixels_param(params)
        register_image_plugins()
        with open_image_bounded(path, max_pixels=max_pixels) as image:
            image.load()
            if image.width <= 0 or image.height <= 0:
                raise ValueError("image has invalid dimensions")
            ImageOps.exif_transpose(image, in_place=True)
            converted = image.convert("RGB")
            converted.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            converted.save(buffer, "JPEG", quality=quality)
        data = buffer.getvalue()
        if len(data) > MAX_SMALL_IMAGE_OUTPUT_BYTES:
            raise ValueError("cover output exceeds response limit")
        return BinaryResult({"mime": "jpeg"}, data)
    if op == "bookmark_icon":
        import io

        from PIL import Image, ImageOps

        from .image_decode import open_image_bounded
        from .image_plugins import register_image_plugins

        path = _path_param(params)
        size = _int_param(params, "size", 64, 16, 1024)
        max_pixels = _max_pixels_param(params)
        register_image_plugins()
        with open_image_bounded(path, max_pixels=max_pixels) as image:
            image.verify()
        with open_image_bounded(path, max_pixels=max_pixels) as source_image:
            ImageOps.exif_transpose(source_image, in_place=True)
            converted = source_image.convert("RGBA")
            converted.thumbnail((size, size), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            converted.save(buffer, "PNG")
        data = buffer.getvalue()
        if len(data) > MAX_SMALL_IMAGE_OUTPUT_BYTES:
            raise ValueError("icon output exceeds response limit")
        return BinaryResult({"mime": "png"}, data)
    raise LookupError(f"unknown op: {op}")


def _error_payload(exc: BaseException) -> dict[str, Any]:
    kind = "ReaderError" if isinstance(exc, ReaderError) else type(exc).__name__
    if isinstance(exc, SourceTooLarge):
        kind = "SourceTooLarge"
    elif isinstance(exc, SourceUnsupported):
        kind = "SourceUnsupported"
    app_error = to_app_error(exc)
    payload: dict[str, Any] = {
        "kind": kind,
        "code": app_error.code,
        "message_key": app_error.message_key,
        "detail": app_error.detail,
        "retryable": app_error.retryable,
    }
    if isinstance(exc, ImageTooLargeError):
        payload["image_limit"] = {
            "width": exc.width,
            "height": exc.height,
            "limit": exc.limit,
        }
    return payload


def _error_response(
    request_id: int | None, code: str, kind: str, detail: str
) -> tuple[dict[str, Any], bytes]:
    return (
        {
            "request_id": request_id,
            "protocol_version": PROTOCOL_VERSION,
            "ok": False,
            "error": {"code": code, "kind": kind, "detail": detail},
        },
        b"",
    )


def process_request(message: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
    request_id = message.get("request_id")
    if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id < 0:
        return _error_response(None, "invalid_request", "ValueError", "invalid request_id")
    if message.get("protocol_version") != PROTOCOL_VERSION:
        return _error_response(
            request_id, "unsupported_version", "ValueError", "unsupported protocol version"
        )
    op = message.get("op")
    params = message.get("params", {})
    if not isinstance(op, str) or not isinstance(params, dict):
        return _error_response(
            request_id, "invalid_request", "ValueError", "op and params are required"
        )
    if op not in ALLOWED_OPS:
        return _error_response(request_id, "unknown_op", "LookupError", "unknown operation")
    response: dict[str, Any] = {
        "request_id": request_id,
        "protocol_version": PROTOCOL_VERSION,
        "ok": False,
    }
    try:
        raw = handle_request(op, params)
    except Exception as exc:  # error boundary: return typed failure, never crash
        response["error"] = _error_payload(exc)
        return response, b""
    if isinstance(raw, BinaryResult):
        result, binary = raw.result, raw.binary
        if len(binary) > max_binary_bytes_for_op(op):
            response["error"] = _error_payload(ReaderError("结果超过安全传输上限"))
            return response, b""
    else:
        result, binary = raw, b""
    response["ok"] = True
    response["result"] = result
    response["binary_length"] = len(binary)
    return response, binary


def process_frame(message: dict[str, Any]) -> dict[str, Any]:
    return process_request(message)[0]


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    input_stream = stdin if stdin is not None else sys.stdin.buffer
    output_stream = stdout if stdout is not None else sys.stdout.buffer
    while True:
        try:
            packet = decode_packet(
                input_stream,
                max_control_bytes=MAX_CONTROL_HEADER_BYTES,
                max_binary_bytes=0,
            )
        except FrameError:
            try:
                output_stream.write(
                    encode_packet(
                        {
                            "request_id": None,
                            "protocol_version": PROTOCOL_VERSION,
                            "ok": False,
                            "error": {
                                "code": "invalid_frame",
                                "kind": "ValueError",
                                "detail": "invalid frame",
                            },
                        }
                    )
                )
                output_stream.flush()
            except OSError, FrameError:
                pass
            return 2
        if packet is None:
            return 0
        message, _request_binary = packet
        response, binary = process_request(message)
        try:
            frame = encode_packet(response, binary)
        except FrameError:
            response, binary = _error_response(
                response.get("request_id"),
                "response_too_large",
                "ValueError",
                "response exceeds frame limit",
            )
            frame = encode_packet(response, binary)
        try:
            output_stream.write(frame)
            output_stream.flush()
        except OSError:
            return 1


def main(argv: list[str] | None = None) -> int:
    del argv
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
