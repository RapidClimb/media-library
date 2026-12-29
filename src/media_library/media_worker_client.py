"""Parent-side client for the isolated media parsing worker (W1)."""

from __future__ import annotations

import atexit
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .image_decode import ImageTooLargeError
from .media_worker import PROTOCOL_VERSION, deserialize_book
from .reader_comic import ComicArchiveLimits, ComicProbeResult
from .reader_models import BookContent, ReaderError
from .text_sources import SourceTooLarge, SourceUnsupported
from .worker_protocol import (
    MAX_CONTROL_HEADER_BYTES,
    FrameError,
    binary_length_from_control,
    encode_packet,
    max_binary_bytes_for_op,
    parse_control_header,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30.0
_SAFE_ENV_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "PATH",
    "PATHEXT",
    "COMSPEC",
    "SYSTEMDRIVE",
    "TEMP",
    "TMP",
    "TMPDIR",
    "PYTHONPATH",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    "QT_QPA_PLATFORM",
    "QT_QPA_FONTDIR",
)


class MediaWorkerError(RuntimeError):
    """Worker startup, protocol, timeout or remote parse failure."""

    def __init__(self, message: str, *, code: str = "worker_error") -> None:
        super().__init__(message)
        self.code = code


def _worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--media-worker"]
    return [sys.executable, "-m", "media_library.media_worker"]


def _worker_environment() -> dict[str, str]:
    env = {key: value for key in _SAFE_ENV_KEYS if (value := os.environ.get(key))}
    env.setdefault("PYTHONUTF8", "1")
    # Keep the current interpreter import path so a source checkout launched
    # without PYTHONPATH can still import the worker module.
    import_path = os.pathsep.join(dict.fromkeys(item for item in sys.path if item))
    if import_path:
        env["PYTHONPATH"] = import_path
    return env


def _raise_remote_error(error: object) -> None:
    if not isinstance(error, Mapping):
        raise MediaWorkerError("worker returned an invalid error payload")
    code = str(error.get("code") or "worker_error")
    kind = str(error.get("kind") or "MediaWorkerError")
    detail = str(error.get("detail") or code)
    if kind == "ReaderError":
        raise ReaderError(detail)
    if kind == "SourceTooLarge":
        raise SourceTooLarge(detail)
    if kind == "SourceUnsupported":
        raise SourceUnsupported(detail)
    if kind == "ImageTooLargeError":
        raw_limit = error.get("image_limit")
        width: int | None = None
        height: int | None = None
        limit = 48_000_000
        if isinstance(raw_limit, Mapping):
            raw_width = raw_limit.get("width")
            raw_height = raw_limit.get("height")
            raw_pixels = raw_limit.get("limit")
            if isinstance(raw_width, int) and not isinstance(raw_width, bool):
                width = raw_width
            if isinstance(raw_height, int) and not isinstance(raw_height, bool):
                height = raw_height
            if isinstance(raw_pixels, int) and not isinstance(raw_pixels, bool) and raw_pixels > 0:
                limit = raw_pixels
        raise ImageTooLargeError(width, height, limit)
    if kind == "ValueError":
        raise ValueError(detail)
    if kind == "LookupError":
        raise LookupError(detail)
    if kind == "FileNotFoundError":
        raise FileNotFoundError(detail)
    raise MediaWorkerError(detail, code=code)


class MediaWorkerClient:
    """One long-lived worker process shared by requests with restart on failure."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        command: list[str] | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._timeout = max(0.05, float(timeout))
        self._command = list(command) if command is not None else _worker_command()
        self._env = dict(env) if env is not None else _worker_environment()
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._next_request_id = 1
        self._closed = False

    @property
    def running(self) -> bool:
        process = self._process
        return process is not None and process.poll() is None

    @property
    def pid(self) -> int | None:
        process = self._process
        if process is None or process.poll() is not None:
            return None
        return process.pid

    def start(self) -> None:
        with self._lock:
            self._ensure_started_locked()

    def _ensure_started_locked(self) -> None:
        if self._closed:
            raise MediaWorkerError("worker client is closed", code="closed")
        if self._process is not None and self._process.poll() is None:
            return
        self._terminate_locked()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        last_error: OSError | None = None
        for attempt in range(2):
            try:
                self._process = subprocess.Popen(
                    self._command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env=self._env,
                    bufsize=0,
                    creationflags=creationflags,
                )
                return
            except OSError as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(0.05)
        raise MediaWorkerError(
            f"could not start media worker: {last_error}", code="start_failed"
        ) from last_error

    def _terminate_locked(self) -> None:
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=1.0)
        except OSError, subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
        finally:
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def _read_response_locked(
        self, process: subprocess.Popen[bytes], request_id: int, op: str
    ) -> tuple[dict[str, Any], bytes]:
        assert process.stdout is not None
        deadline = time.monotonic() + self._timeout

        def remaining_timeout(message: str, code: str) -> MediaWorkerError:
            timed_out = time.monotonic() >= deadline
            self._terminate_locked()
            if timed_out:
                return MediaWorkerError("media worker request timed out", code="timeout")
            return MediaWorkerError(message, code=code)

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise remaining_timeout("media worker request timed out", "timeout")
        header = _read_exact_with_deadline(process.stdout, 4, remaining)
        if header is None:
            raise remaining_timeout("media worker closed the connection", "worker_exited")
        (length,) = _unpack_length(header)
        if length <= 0 or length > MAX_CONTROL_HEADER_BYTES:
            self._terminate_locked()
            raise MediaWorkerError("invalid worker response frame", code="protocol_error")
        header_timeout = max(0.05, deadline - time.monotonic())
        payload = _read_exact_with_deadline(process.stdout, length, header_timeout)
        if payload is None:
            raise remaining_timeout("media worker response truncated", "worker_exited")
        try:
            response = parse_control_header(payload)
            binary_length = binary_length_from_control(
                response, max_binary_bytes=max_binary_bytes_for_op(op)
            )
        except FrameError as exc:
            self._terminate_locked()
            raise MediaWorkerError("invalid worker response header", code="protocol_error") from exc
        if not response.get("ok") and binary_length:
            self._terminate_locked()
            raise MediaWorkerError("error response has binary payload", code="protocol_error")
        binary = b""
        if binary_length:
            binary_timeout = max(0.05, deadline - time.monotonic())
            binary = _read_exact_with_deadline(process.stdout, binary_length, binary_timeout) or b""
            if len(binary) != binary_length:
                raise remaining_timeout("media worker response truncated", "worker_exited")
        if response.get("request_id") != request_id:
            self._terminate_locked()
            raise MediaWorkerError("worker response id mismatch", code="protocol_error")
        if response.get("protocol_version") != PROTOCOL_VERSION:
            self._terminate_locked()
            raise MediaWorkerError("worker protocol version mismatch", code="protocol_error")
        return response, binary

    def _request_packet(
        self,
        op: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> tuple[Any, bytes]:
        with self._lock:
            self._ensure_started_locked()
            process = self._process
            assert process is not None
            assert process.stdin is not None
            request_id = self._next_request_id
            self._next_request_id += 1
            message = {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": request_id,
                "op": op,
                "params": dict(params or {}),
            }
            try:
                frame = encode_packet(message)
            except FrameError as exc:
                self._terminate_locked()
                raise MediaWorkerError(str(exc), code="protocol_error") from exc
            previous_timeout = self._timeout
            if timeout is not None:
                self._timeout = max(0.05, float(timeout))
            try:
                try:
                    process.stdin.write(frame)
                    process.stdin.flush()
                except OSError as exc:
                    self._terminate_locked()
                    raise MediaWorkerError(
                        "media worker pipe closed", code="worker_exited"
                    ) from exc
                response, binary = self._read_response_locked(process, request_id, op)
            finally:
                self._timeout = previous_timeout
            if not response.get("ok"):
                _raise_remote_error(response.get("error"))
            return response.get("result"), binary

    def request(
        self, op: str, params: Mapping[str, Any] | None = None, *, timeout: float | None = None
    ) -> Any:
        result, _binary = self._request_packet(op, params, timeout=timeout)
        return result

    def ping(self, *, timeout: float | None = None) -> bool:
        result = self.request("ping", timeout=timeout)
        return isinstance(result, dict) and result.get("pong") is True

    def load_book(self, path: Path | str, *, timeout: float | None = None) -> BookContent:
        target = Path(path)
        result, binary = self._request_packet(
            "load_book", {"path": _path_arg(path)}, timeout=timeout
        )
        if not isinstance(result, dict):
            raise MediaWorkerError("invalid book result", code="protocol_error")
        try:
            return deserialize_book(result, binary, fallback_path=target)
        except ValueError as exc:
            raise MediaWorkerError(str(exc), code="protocol_error") from exc

    def extract_source(
        self,
        path: Path | str,
        kind: str,
        *,
        relative_path: str = "",
        max_bytes: int | None = None,
        timeout: float | None = None,
    ) -> str:
        params: dict[str, Any] = {
            "path": _path_arg(path),
            "kind": kind,
            "relative_path": relative_path,
        }
        if max_bytes is not None:
            params["max_bytes"] = int(max_bytes)
        result, binary = self._request_packet("extract_source", params, timeout=timeout)
        if not isinstance(result, dict) or result.get("text_length") != len(binary):
            raise MediaWorkerError("invalid text result", code="protocol_error")
        try:
            return binary.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MediaWorkerError("invalid text payload", code="protocol_error") from exc

    def read_comic_page(
        self,
        path: Path | str,
        page: str,
        *,
        limits: ComicArchiveLimits | None = None,
        timeout: float | None = None,
    ) -> bytes:
        params: dict[str, Any] = {"path": _path_arg(path), "page": page}
        if limits is not None:
            params["limits"] = _limits_payload(limits)
        result, binary = self._request_packet("read_comic_page", params, timeout=timeout)
        data, mime, _width, _height = _image_result(result, binary, "read_comic_page")
        if mime != "png":
            raise MediaWorkerError("invalid comic page mime", code="protocol_error")
        return data

    def probe_comic_pages(
        self,
        path: Path | str,
        pages: list[str] | tuple[str, ...],
        *,
        limits: ComicArchiveLimits | None = None,
        timeout: float | None = None,
    ) -> ComicProbeResult:
        params: dict[str, Any] = {"path": _path_arg(path), "pages": list(pages)}
        if limits is not None:
            params["limits"] = _limits_payload(limits)
        result = self.request("probe_comic_pages", params, timeout=timeout)
        if not isinstance(result, dict) or not isinstance(result.get("sizes"), list):
            raise MediaWorkerError("invalid comic probe result", code="protocol_error")
        sizes: list[tuple[int, int] | None] = []
        for item in result["sizes"]:
            if item is None:
                sizes.append(None)
            elif (
                isinstance(item, list)
                and len(item) == 2
                and all(isinstance(value, int) and not isinstance(value, bool) for value in item)
            ):
                sizes.append((item[0], item[1]))
            else:
                raise MediaWorkerError("invalid comic probe size", code="protocol_error")
        if len(sizes) != len(pages):
            raise MediaWorkerError("comic probe size count mismatch", code="protocol_error")
        return ComicProbeResult(
            sizes=tuple(sizes),
            pages_probed=int(result.get("pages_probed", 0)),
            bytes_read=int(result.get("bytes_read", 0)),
            budget_exhausted=bool(result.get("budget_exhausted", False)),
        )

    def render_thumbnail(
        self,
        path: Path | str,
        *,
        max_width: int = 480,
        max_height: int = 270,
        timeout: float | None = None,
    ) -> bytes:
        result, binary = self._request_packet(
            "render_thumbnail",
            {
                "path": _path_arg(path),
                "max_width": int(max_width),
                "max_height": int(max_height),
            },
            timeout=timeout,
        )
        if not isinstance(result, dict) or result.get("mime") != "jpeg" or not binary:
            raise MediaWorkerError("invalid thumbnail result", code="protocol_error")
        return binary

    def parse_local_media(
        self, path: Path | str, kind: str, *, timeout: float | None = None
    ) -> dict[str, Any] | None:
        result = self.request(
            "parse_local_media",
            {"path": _path_arg(path), "kind": kind},
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise MediaWorkerError("invalid local metadata result", code="protocol_error")
        candidate = result.get("candidate")
        if candidate is None:
            return None
        if (
            not isinstance(candidate, dict)
            or not isinstance(candidate.get("source_id"), str)
            or not isinstance(candidate.get("source_ref"), str)
            or not isinstance(candidate.get("fields"), dict)
        ):
            raise MediaWorkerError("invalid local metadata candidate", code="protocol_error")
        return candidate

    def read_lrc(
        self, path: Path | str, *, timeout: float | None = None
    ) -> list[tuple[float, str]]:
        result = self.request("read_lrc", {"path": _path_arg(path)}, timeout=timeout)
        if not isinstance(result, dict) or not isinstance(result.get("lines"), list):
            raise MediaWorkerError("invalid lyrics result", code="protocol_error")
        raw_lines = result["lines"]
        if len(raw_lines) > 100_000:
            raise MediaWorkerError("lyrics result too large", code="protocol_error")
        lines: list[tuple[float, str]] = []
        for entry in raw_lines:
            if (
                not isinstance(entry, list)
                or len(entry) != 2
                or isinstance(entry[0], bool)
                or not isinstance(entry[0], (int, float))
                or not isinstance(entry[1], str)
            ):
                raise MediaWorkerError("invalid lyrics entry", code="protocol_error")
            lines.append((float(entry[0]), entry[1]))
        return lines

    def decode_image(
        self,
        path: Path | str,
        *,
        max_side: int = 0,
        max_pixels: int = 48_000_000,
        timeout: float | None = None,
    ) -> tuple[bytes, str]:
        result, binary = self._request_packet(
            "decode_image",
            {
                "path": _path_arg(path),
                "max_side": int(max_side),
                "max_pixels": int(max_pixels),
            },
            timeout=timeout,
        )
        data, mime, _width, _height = _image_result(result, binary, "decode_image")
        return data, mime

    def image_dhash(
        self,
        path: Path | str,
        *,
        max_pixels: int = 48_000_000,
        timeout: float | None = None,
    ) -> tuple[int, tuple[int, int]]:
        result = self.request(
            "image_dhash",
            {"path": _path_arg(path), "max_pixels": int(max_pixels)},
            timeout=timeout,
        )
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("hash"), int)
            or isinstance(result.get("hash"), bool)
            or not isinstance(result.get("width"), int)
            or not isinstance(result.get("height"), int)
        ):
            raise MediaWorkerError("invalid image hash result", code="protocol_error")
        return int(result["hash"]), (int(result["width"]), int(result["height"]))

    def scan_pages(
        self,
        path: Path | str,
        page_format: str,
        *,
        limits: Mapping[str, int],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        result = self.request(
            "scan_pages",
            {
                "path": _path_arg(path),
                "format": page_format,
                "limits": dict(limits),
            },
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise MediaWorkerError("invalid page scan result", code="protocol_error")
        return result

    def pdf_probe(self, path: Path | str, *, timeout: float | None = None) -> dict[str, Any]:
        result = self.request("pdf_probe", {"path": _path_arg(path)}, timeout=timeout)
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise MediaWorkerError("invalid pdf probe result", code="protocol_error")
        return result

    def pdf_render_page(
        self,
        path: Path | str,
        page: int,
        *,
        width: int,
        height: int,
        timeout: float | None = None,
    ) -> tuple[bytes, str] | None:
        result, binary = self._request_packet(
            "pdf_render_page",
            {
                "path": _path_arg(path),
                "page": int(page),
                "width": int(width),
                "height": int(height),
            },
            timeout=timeout,
        )
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise MediaWorkerError("invalid pdf render result", code="protocol_error")
        if result["status"] != "ok":
            if binary:
                raise MediaWorkerError("unexpected pdf render payload", code="protocol_error")
            return None
        data, mime, _width, _height = _image_result(result, binary, "pdf_render_page")
        return data, mime

    def normalize_cover(
        self,
        path: Path | str,
        *,
        max_side: int = 640,
        quality: int = 88,
        max_pixels: int = 48_000_000,
        timeout: float | None = None,
    ) -> bytes:
        result, binary = self._request_packet(
            "normalize_cover",
            {
                "path": _path_arg(path),
                "max_side": int(max_side),
                "quality": int(quality),
                "max_pixels": int(max_pixels),
            },
            timeout=timeout,
        )
        if not isinstance(result, dict) or result.get("mime") != "jpeg" or not binary:
            raise MediaWorkerError("invalid cover result", code="protocol_error")
        return binary

    def bookmark_icon(
        self,
        path: Path | str,
        *,
        size: int = 64,
        max_pixels: int = 48_000_000,
        timeout: float | None = None,
    ) -> bytes:
        result, binary = self._request_packet(
            "bookmark_icon",
            {
                "path": _path_arg(path),
                "size": int(size),
                "max_pixels": int(max_pixels),
            },
            timeout=timeout,
        )
        if not isinstance(result, dict) or result.get("mime") != "png" or not binary:
            raise MediaWorkerError("invalid icon result", code="protocol_error")
        return binary

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._terminate_locked()


def _path_arg(path: Path | str) -> str:
    """Return an absolute path without resolving links/junctions.

    The worker rejects terminal reparse points with lstat; resolving here would
    turn a terminal symlink into the regular target file before that check.
    """
    return os.path.abspath(os.fspath(path))


def _image_result(result: object, binary: bytes, op: str) -> tuple[bytes, str, int, int]:
    if (
        not isinstance(result, dict)
        or result.get("mime") not in ("png", "jpeg")
        or not isinstance(result.get("width"), int)
        or isinstance(result.get("width"), bool)
        or not isinstance(result.get("height"), int)
        or isinstance(result.get("height"), bool)
        or result["width"] <= 0
        or result["height"] <= 0
        or not binary
    ):
        raise MediaWorkerError(f"invalid {op} result", code="protocol_error")
    return binary, str(result["mime"]), int(result["width"]), int(result["height"])


def _limits_payload(limits: ComicArchiveLimits) -> dict[str, int]:
    return {
        "max_entries": limits.max_entries,
        "max_pages": limits.max_pages,
        "max_page_bytes": limits.max_page_bytes,
        "max_total_uncompressed_bytes": limits.max_total_uncompressed_bytes,
        "max_probe_pages": limits.max_probe_pages,
        "max_probe_total_bytes": limits.max_probe_total_bytes,
        "max_probe_header_bytes": limits.max_probe_header_bytes,
    }


def _unpack_length(header: bytes) -> tuple[int]:
    import struct

    return struct.unpack(">I", header)


def _read_exact_with_deadline(stream: Any, size: int, timeout: float) -> bytes | None:
    """Read exactly size bytes from a pipe without blocking past deadline."""
    import selectors

    if timeout <= 0:
        return None
    if os.name == "nt":
        # Windows anonymous pipes are not supported by selectors; use a bounded
        # helper thread so a wedged worker can always be killed by the caller.
        result: list[bytes | None] = [None]

        def reader() -> None:
            chunks: list[bytes] = []
            remaining = size
            try:
                while remaining > 0:
                    chunk = stream.read(remaining)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
            except OSError:
                return
            data = b"".join(chunks)
            result[0] = data if len(data) == size else None

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        thread.join(timeout)
        if thread.is_alive():
            return None
        return result[0]
    selector = selectors.DefaultSelector()
    try:
        selector.register(stream, selectors.EVENT_READ)
        chunks = []
        remaining = size
        deadline = time.monotonic() + timeout
        while remaining > 0:
            wait = deadline - time.monotonic()
            if wait <= 0 or not selector.select(wait):
                return None
            chunk = os.read(stream.fileno(), remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        selector.close()


_default_client: MediaWorkerClient | None = None
_default_lock = threading.Lock()


def default_worker_client() -> MediaWorkerClient:
    global _default_client
    with _default_lock:
        if _default_client is None or _default_client._closed:
            _default_client = MediaWorkerClient()
        return _default_client


def shutdown_default_worker() -> None:
    global _default_client
    with _default_lock:
        client = _default_client
        _default_client = None
    if client is not None:
        client.close()


atexit.register(shutdown_default_worker)
