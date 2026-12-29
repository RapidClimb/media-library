"""Isolated worker process for untrusted media parsing (W1).

The worker is deliberately transport-only: it accepts a narrow allow-list of
bounded parsing operations over length-prefixed JSON frames on stdin/stdout.
It never reads credentials, configuration, network resources, or writes files.
This process boundary protects the GUI from crashes, hangs and memory growth;
it is *not* an OS permission sandbox.
"""

from __future__ import annotations

import json
import struct
import sys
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

PROTOCOL_VERSION = 1
MAX_REQUEST_FRAME_BYTES = 1 * 1024 * 1024
MAX_RESPONSE_FRAME_BYTES = 16 * 1024 * 1024
MAX_PATH_CHARS = 4096
# Leave headroom for base64 (4/3) and JSON framing inside the 16 MiB response frame.
_IMAGE_PAYLOAD_BYTES = 9 * 1024 * 1024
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
    }
)


class FrameError(ValueError):
    """Malformed or oversized protocol frame."""


def encode_frame(message: dict[str, Any]) -> bytes:
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_RESPONSE_FRAME_BYTES:
        raise FrameError("response frame exceeds protocol limit")
    return struct.pack(">I", len(payload)) + payload


def decode_frame(
    stream: BinaryIO, *, max_bytes: int = MAX_REQUEST_FRAME_BYTES
) -> dict[str, Any] | None:
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise FrameError("truncated frame header")
    (length,) = struct.unpack(">I", header)
    if length <= 0 or length > max_bytes:
        raise FrameError("invalid frame length")
    payload = stream.read(length)
    if len(payload) != length:
        raise FrameError("truncated frame payload")
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FrameError("frame is not valid UTF-8 JSON") from exc
    if not isinstance(message, dict):
        raise FrameError("frame message must be an object")
    return message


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


def serialize_book(content: BookContent) -> dict[str, Any]:
    return {
        "path": str(content.path),
        "kind": content.kind,
        "title": content.title,
        "chapters": [
            {"title": chapter.title, "text": chapter.text} for chapter in content.chapters
        ],
        "pages": list(content.pages),
        "toc": [
            {"title": entry.title, "chapter": entry.chapter, "level": entry.level}
            for entry in content.toc
        ],
    }


def deserialize_book(data: dict[str, Any], *, fallback_path: Path) -> BookContent:
    if not isinstance(data, dict):
        raise ValueError("book result must be an object")
    path_value = data.get("path")
    path = Path(path_value) if isinstance(path_value, str) and path_value else fallback_path
    kind = data.get("kind")
    title = data.get("title")
    if not isinstance(kind, str) or not isinstance(title, str):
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
    chapters = tuple(
        BookChapter(title=str(item["title"]), text=str(item["text"]))
        for item in chapters_raw
        if isinstance(item, dict) and "title" in item and "text" in item
    )
    toc = tuple(
        TocEntry(
            title=str(item["title"]), chapter=int(item["chapter"]), level=int(item.get("level", 0))
        )
        for item in toc_raw
        if isinstance(item, dict) and "title" in item and "chapter" in item
    )
    return BookContent(
        path=path,
        kind=kind,
        title=title,
        chapters=chapters,
        pages=tuple(str(page) for page in pages_raw),
        toc=toc,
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


def _encode_image_payload(image: Any) -> dict[str, Any]:
    """Encode a Pillow image as lossless PNG, falling back to bounded JPEG."""
    import base64
    import io

    from PIL import Image

    rgba = image.convert("RGBA")
    width, height = rgba.size
    buffer = io.BytesIO()
    rgba.save(buffer, "PNG", compress_level=1)
    data = buffer.getvalue()
    mime = "png"
    if len(data) > _IMAGE_PAYLOAD_BYTES:
        rgb = Image.new("RGB", (width, height), (255, 255, 255))
        rgb.paste(rgba.convert("RGB"), mask=rgba.getchannel("A"))
        for quality in (92, 82):
            buffer = io.BytesIO()
            rgb.save(buffer, "JPEG", quality=quality, subsampling=0)
            data = buffer.getvalue()
            mime = "jpeg"
            if len(data) <= _IMAGE_PAYLOAD_BYTES:
                break
        if len(data) > _IMAGE_PAYLOAD_BYTES:
            raise ValueError("image payload exceeds response limit")
    return {
        "data": base64.b64encode(data).decode("ascii"),
        "mime": mime,
        "width": int(width),
        "height": int(height),
    }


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


def _pdf_probe(path: Path) -> dict[str, Any]:
    issue = _pdf_issue(path)
    if issue == "encrypted":
        return {"status": "encrypted"}
    if issue is not None:
        return {"status": "unreadable"}
    try:
        _ensure_offscreen_qt_app()
        from PySide6.QtPdf import QPdfDocument
    except Exception:
        return {"status": "unavailable"}
    document = QPdfDocument()
    try:
        error = document.load(str(path))
        if document.status() != QPdfDocument.Status.Ready or error != QPdfDocument.Error.None_:
            return {"status": "corrupt"}
        count = int(document.pageCount())
        if count <= 0:
            return {"status": "empty"}
        sizes: list[list[float]] = []
        for index in range(count):
            size = document.pagePointSize(index)
            sizes.append([float(size.width()), float(size.height())])
        return {"status": "ok", "page_count": count, "sizes": sizes}
    finally:
        document.close()


def _pdf_render_page(path: Path, page: int, width: int, height: int) -> dict[str, Any]:
    try:
        _ensure_offscreen_qt_app()
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage
        from PySide6.QtPdf import QPdfDocument
    except Exception:
        return {"status": "unavailable"}
    try:
        if not path.is_file():
            return {"status": "unreadable"}
    except OSError:
        return {"status": "unreadable"}
    document = QPdfDocument()
    try:
        error = document.load(str(path))
        if document.status() != QPdfDocument.Status.Ready or error != QPdfDocument.Error.None_:
            return {"status": "corrupt"}
        if page < 0 or page >= int(document.pageCount()):
            return {"status": "invalid_page"}
        image = document.render(page, QSize(width, height))
        if image.isNull() or image.width() <= 0 or image.height() <= 0:
            return {"status": "unreadable"}
        rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
        image_width, image_height = rgba.width(), rgba.height()
        stride = rgba.bytesPerLine()
        raw = bytes(rgba.constBits())
        from PIL import Image as PILImage

        rgba_image = PILImage.frombytes(
            "RGBA", (image_width, image_height), raw, "raw", "RGBA", stride, 1
        )
        rgb = PILImage.new("RGB", (image_width, image_height), (255, 255, 255))
        rgb.paste(rgba_image.convert("RGB"), mask=rgba_image.getchannel("A"))
        payload = _encode_image_payload(rgb.convert("RGBA"))
        payload["status"] = "ok"
        return payload
    finally:
        document.close()


def handle_request(op: str, params: dict[str, Any]) -> dict[str, Any]:
    if op == "ping":
        return {"pong": True}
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
        return {
            "text": extract_source(path, kind, relative_path=relative_path, max_bytes=max_bytes)
        }
    if op == "read_comic_page":
        path = _path_param(params)
        page = params.get("page")
        if not isinstance(page, str) or not page or len(page) > 1024:
            raise ValueError("invalid comic page")
        data = read_comic_page(path, page, limits=_comic_limits(params))
        import base64

        return {"data": base64.b64encode(data).decode("ascii")}
    if op == "render_thumbnail":
        import base64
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
        if len(data) > 4 * 1024 * 1024:
            raise ValueError("thumbnail output exceeds size limit")
        return {"data": base64.b64encode(data).decode("ascii")}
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
            image = ImageOps.exif_transpose(source_image)
            if max_side > 0:
                image.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
            image.load()
            rgba = image.convert("RGBA")
            return _encode_image_payload(rgba)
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
        return _pdf_probe(_path_param(params))
    if op == "pdf_render_page":
        path = _path_param(params)
        page = _int_param(params, "page", 0, 0, 200_000)
        width = _int_param(params, "width", 64, 8, 4096)
        height = _int_param(params, "height", 64, 8, 4096)
        if width * height > 12_000_000:
            raise ValueError("pdf render area exceeds limit")
        return _pdf_render_page(path, page, width, height)
    if op == "normalize_cover":
        import base64
        import io

        from PIL import Image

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
            converted = image.convert("RGB")
            converted.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            converted.save(buffer, "JPEG", quality=quality)
        data = buffer.getvalue()
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("cover output exceeds response limit")
        return {"data": base64.b64encode(data).decode("ascii")}
    if op == "bookmark_icon":
        import base64
        import io

        from PIL import Image

        from .image_decode import open_image_bounded
        from .image_plugins import register_image_plugins

        path = _path_param(params)
        size = _int_param(params, "size", 64, 16, 1024)
        max_pixels = _max_pixels_param(params)
        register_image_plugins()
        with open_image_bounded(path, max_pixels=max_pixels) as image:
            image.verify()
        with open_image_bounded(path, max_pixels=max_pixels) as source_image:
            converted = source_image.convert("RGBA")
            converted.thumbnail((size, size), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            converted.save(buffer, "PNG")
        data = buffer.getvalue()
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("icon output exceeds response limit")
        return {"data": base64.b64encode(data).decode("ascii")}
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


def process_frame(message: dict[str, Any]) -> dict[str, Any]:
    request_id = message.get("request_id")
    if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id < 0:
        return {
            "request_id": None,
            "protocol_version": PROTOCOL_VERSION,
            "ok": False,
            "error": {
                "code": "invalid_request",
                "kind": "ValueError",
                "detail": "invalid request_id",
            },
        }
    response: dict[str, Any] = {
        "request_id": request_id,
        "protocol_version": PROTOCOL_VERSION,
        "ok": False,
    }
    if message.get("protocol_version") != PROTOCOL_VERSION:
        response["error"] = {
            "code": "unsupported_version",
            "kind": "ValueError",
            "detail": "unsupported protocol version",
        }
        return response
    op = message.get("op")
    params = message.get("params", {})
    if not isinstance(op, str) or not isinstance(params, dict):
        response["error"] = {
            "code": "invalid_request",
            "kind": "ValueError",
            "detail": "op and params are required",
        }
        return response
    if op not in ALLOWED_OPS:
        response["error"] = {
            "code": "unknown_op",
            "kind": "LookupError",
            "detail": "unknown operation",
        }
        return response
    try:
        result = handle_request(op, params)
    except Exception as exc:  # error boundary: return typed failure, never crash
        response["error"] = _error_payload(exc)
        return response
    response["ok"] = True
    response["result"] = result
    return response


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    input_stream = stdin if stdin is not None else sys.stdin.buffer
    output_stream = stdout if stdout is not None else sys.stdout.buffer
    while True:
        try:
            message = decode_frame(input_stream)
        except FrameError:
            try:
                output_stream.write(
                    encode_frame(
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
        if message is None:
            return 0
        response = process_frame(message)
        try:
            frame = encode_frame(response)
        except FrameError:
            response = {
                "request_id": response.get("request_id"),
                "protocol_version": PROTOCOL_VERSION,
                "ok": False,
                "error": {
                    "code": "response_too_large",
                    "kind": "ValueError",
                    "detail": "response exceeds frame limit",
                },
            }
            frame = encode_frame(response)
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
