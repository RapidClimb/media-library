"""Binary-envelope wire protocol for the isolated media worker (v2).

Layout of one packet on stdin/stdout::

    [4-byte big-endian control_len][control JSON (UTF-8)][binary payload]

The control header is a JSON object carrying the request/response fields plus
``binary_length`` (an integer >= 0).  Requests carry no binary payload; large
operation results (decoded images, comic pages, book/extracted text and other
byte payloads) travel in the raw binary tail instead of base64 inside JSON.
Both sides validate the 4-byte header length against
:data:`MAX_CONTROL_HEADER_BYTES` *before* reading, parse the control object,
validate ``binary_length`` against the per-operation budget and the absolute
hard cap *before* allocating/reading the tail, and treat any truncated read as
a protocol error.  Protocol version 2 rejects v1 peers instead of silently
misaligning old JSON-only frames with binary tails.
"""

from __future__ import annotations

import json
import struct
from types import MappingProxyType
from typing import Any, BinaryIO

PROTOCOL_VERSION = 2
MAX_CONTROL_HEADER_BYTES = 1 * 1024 * 1024
MAX_BINARY_PAYLOAD_BYTES = 128 * 1024 * 1024
# Per-operation business output budgets (separate from the transport hard cap).
MAX_IMAGE_OUTPUT_BYTES = 128 * 1024 * 1024
MAX_TXT_RESULT_BYTES = 128 * 1024 * 1024
MAX_COMIC_PAGE_OUTPUT_BYTES = 64 * 1024 * 1024
MAX_THUMBNAIL_OUTPUT_BYTES = 4 * 1024 * 1024
MAX_SMALL_IMAGE_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_TEXT_OUTPUT_BYTES = 2 * 1024 * 1024 + 64 * 1024

MAX_BINARY_BYTES_BY_OP: MappingProxyType[str, int] = MappingProxyType(
    {
        "load_book": MAX_TXT_RESULT_BYTES,
        "extract_source": MAX_TEXT_OUTPUT_BYTES,
        "read_comic_page": MAX_COMIC_PAGE_OUTPUT_BYTES,
        "decode_image": MAX_IMAGE_OUTPUT_BYTES,
        "pdf_render_page": MAX_IMAGE_OUTPUT_BYTES,
        "render_thumbnail": MAX_THUMBNAIL_OUTPUT_BYTES,
        "normalize_cover": MAX_SMALL_IMAGE_OUTPUT_BYTES,
        "bookmark_icon": MAX_SMALL_IMAGE_OUTPUT_BYTES,
    }
)


class FrameError(ValueError):
    """Malformed, truncated or oversized protocol packet."""


def max_binary_bytes_for_op(op: str) -> int:
    """Return the binary-tail budget for a response to ``op`` (0 if none)."""
    return MAX_BINARY_BYTES_BY_OP.get(op, 0)


def encode_packet(message: dict[str, Any], binary: bytes = b"") -> bytes:
    """Serialize a control object plus optional raw binary tail."""
    if len(binary) > MAX_BINARY_PAYLOAD_BYTES:
        raise FrameError("binary payload exceeds protocol limit")
    control = dict(message)
    control["binary_length"] = len(binary)
    payload = json.dumps(control, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if not payload or len(payload) > MAX_CONTROL_HEADER_BYTES:
        raise FrameError("control header exceeds protocol limit")
    return struct.pack(">I", len(payload)) + payload + bytes(binary)


def parse_control_header(payload: bytes) -> dict[str, Any]:
    """Parse and validate one UTF-8 JSON control header."""
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FrameError("control header is not valid UTF-8 JSON") from exc
    if not isinstance(message, dict):
        raise FrameError("control header must be a JSON object")
    return message


def binary_length_from_control(control: dict[str, Any], *, max_binary_bytes: int) -> int:
    """Validate ``binary_length`` before any binary bytes are read/allocated."""
    raw = control.get("binary_length", 0)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise FrameError("invalid binary length")
    if raw > MAX_BINARY_PAYLOAD_BYTES or raw > max_binary_bytes:
        raise FrameError("binary payload exceeds protocol limit")
    return raw


def decode_packet(
    stream: BinaryIO,
    *,
    max_control_bytes: int = MAX_CONTROL_HEADER_BYTES,
    max_binary_bytes: int = MAX_BINARY_PAYLOAD_BYTES,
) -> tuple[dict[str, Any], bytes] | None:
    """Read one packet from a blocking binary stream; None on clean EOF."""
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise FrameError("truncated frame header")
    (length,) = struct.unpack(">I", header)
    if length <= 0 or length > max_control_bytes or length > MAX_CONTROL_HEADER_BYTES:
        raise FrameError("invalid control header length")
    payload = _read_exact(stream, length)
    if payload is None:
        raise FrameError("truncated control header")
    control = parse_control_header(payload)
    binary_length = binary_length_from_control(control, max_binary_bytes=max_binary_bytes)
    binary = b""
    if binary_length:
        binary_bytes = _read_exact(stream, binary_length)
        if binary_bytes is None:
            raise FrameError("truncated binary payload")
        binary = binary_bytes
    return control, binary


def _read_exact(stream: BinaryIO, size: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


__all__ = [
    "FrameError",
    "MAX_BINARY_BYTES_BY_OP",
    "MAX_BINARY_PAYLOAD_BYTES",
    "MAX_COMIC_PAGE_OUTPUT_BYTES",
    "MAX_CONTROL_HEADER_BYTES",
    "MAX_IMAGE_OUTPUT_BYTES",
    "MAX_SMALL_IMAGE_OUTPUT_BYTES",
    "MAX_TEXT_OUTPUT_BYTES",
    "MAX_THUMBNAIL_OUTPUT_BYTES",
    "MAX_TXT_RESULT_BYTES",
    "PROTOCOL_VERSION",
    "binary_length_from_control",
    "decode_packet",
    "encode_packet",
    "max_binary_bytes_for_op",
    "parse_control_header",
]
