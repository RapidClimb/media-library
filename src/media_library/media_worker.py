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
ALLOWED_OPS = frozenset(
    {
        "ping",
        "load_book",
        "extract_source",
        "read_comic_page",
        "probe_comic_pages",
        "render_thumbnail",
        "parse_local_media",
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
    if not path.exists() or not path.is_file():
        raise FileNotFoundError("media path does not exist")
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
            parse_audio_file,
            parse_comic_archive,
            parse_epub_file,
        )

        path = _path_param(params)
        kind = params.get("kind")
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
    raise LookupError(f"unknown op: {op}")


def _error_payload(exc: BaseException) -> dict[str, Any]:
    kind = "ReaderError" if isinstance(exc, ReaderError) else type(exc).__name__
    if isinstance(exc, SourceTooLarge):
        kind = "SourceTooLarge"
    elif isinstance(exc, SourceUnsupported):
        kind = "SourceUnsupported"
    app_error = to_app_error(exc)
    return {
        "kind": kind,
        "code": app_error.code,
        "message_key": app_error.message_key,
        "detail": app_error.detail,
        "retryable": app_error.retryable,
    }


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
