"""Parent-side client for the isolated media parsing worker (W1)."""

from __future__ import annotations

import atexit
import logging
import math
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .image_decode import ImageTooLargeError
from .media_worker import deserialize_book
from .reader_comic import ComicArchiveLimits, ComicProbeResult
from .reader_models import BookContent, ReaderError
from .text_sources import SourceTooLarge, SourceUnsupported
from .worker_lanes import LaneError, WorkerLanePool
from .worker_pdf import PdfProbeResult, PdfRenderResult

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
    "MEDIA_LIBRARY_HOME",
)


class MediaWorkerError(RuntimeError):
    """Worker startup, protocol, timeout or remote parse failure."""

    def __init__(self, message: str, *, code: str = "worker_error") -> None:
        super().__init__(message)
        self.code = code


def _protocol_int(value: object, *, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MediaWorkerError("invalid worker integer result", code="protocol_error")
    if value < minimum or (maximum is not None and value > maximum):
        raise MediaWorkerError("worker integer result out of range", code="protocol_error")
    return value


def _protocol_positive_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MediaWorkerError("invalid worker number result", code="protocol_error")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise MediaWorkerError("worker number result out of range", code="protocol_error")
    return number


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
    """Small pool of long-lived worker processes shared by requests."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        command: list[str] | None = None,
        env: Mapping[str, str] | None = None,
        pool_size: int = 2,
        cancel_grace_seconds: float = 3.0,
        close_budget_seconds: float = 2.0,
    ) -> None:
        self._timeout = max(0.05, float(timeout))
        self._command = list(command) if command is not None else _worker_command()
        self._env = dict(env) if env is not None else _worker_environment()
        self._pool = WorkerLanePool(
            command=self._command,
            env=self._env,
            pool_size=pool_size,
            cancel_grace_seconds=cancel_grace_seconds,
            close_budget_seconds=close_budget_seconds,
        )
        self._closed = False

    @property
    def running(self) -> bool:
        return self._pool.running

    @property
    def pid(self) -> int | None:
        return self._pool.pid

    @property
    def pids(self) -> tuple[int, ...]:
        return self._pool.pids

    @property
    def pool_size(self) -> int:
        return self._pool.pool_size

    @property
    def closed(self) -> bool:
        return self._closed

    def start(self) -> None:
        try:
            self._pool.start()
        except LaneError as exc:
            raise MediaWorkerError(str(exc), code=exc.code) from exc

    def cancel(self, request_id: int) -> bool:
        return self._pool.cancel(int(request_id))

    def _request_packet(
        self,
        op: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
        on_request_id: Any = None,
    ) -> tuple[Any, bytes]:
        effective = self._timeout if timeout is None else max(0.05, float(timeout))
        try:
            response, binary = self._pool.request(
                op,
                params,
                timeout=effective,
                on_request_id=on_request_id,
            )
        except LaneError as exc:
            raise MediaWorkerError(str(exc), code=exc.code) from exc
        if not response.get("ok"):
            _raise_remote_error(response.get("error"))
        return response.get("result"), binary

    def request(
        self,
        op: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
        on_request_id: Any = None,
    ) -> Any:
        result, _binary = self._request_packet(
            op, params, timeout=timeout, on_request_id=on_request_id
        )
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
        except (ValueError, TypeError, KeyError) as exc:
            raise MediaWorkerError("invalid book result", code="protocol_error") from exc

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
                width = _protocol_int(item[0], minimum=1)
                height = _protocol_int(item[1], minimum=1)
                sizes.append((width, height))
            else:
                raise MediaWorkerError("invalid comic probe size", code="protocol_error")
        if len(sizes) != len(pages):
            raise MediaWorkerError("comic probe size count mismatch", code="protocol_error")
        pages_probed = _protocol_int(result.get("pages_probed", 0), minimum=0)
        bytes_read = _protocol_int(result.get("bytes_read", 0), minimum=0)
        budget_exhausted = result.get("budget_exhausted", False)
        if not isinstance(budget_exhausted, bool):
            raise MediaWorkerError("invalid comic probe budget flag", code="protocol_error")
        return ComicProbeResult(
            sizes=tuple(sizes),
            pages_probed=pages_probed,
            bytes_read=bytes_read,
            budget_exhausted=budget_exhausted,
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
            timestamp = float(entry[0])
            if not math.isfinite(timestamp) or timestamp < 0:
                raise MediaWorkerError("invalid lyrics timestamp", code="protocol_error")
            lines.append((timestamp, entry[1]))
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
        hash_value = int(result["hash"])
        if hash_value < 0 or hash_value >= 1 << 64:
            raise MediaWorkerError("invalid image hash value", code="protocol_error")
        width = _protocol_int(result["width"], minimum=1)
        height = _protocol_int(result["height"], minimum=1)
        return hash_value, (width, height)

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

    def pdf_probe(self, path: Path | str, *, timeout: float | None = None) -> PdfProbeResult:
        result = self.request("pdf_probe", {"path": _path_arg(path)}, timeout=timeout)
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise MediaWorkerError("invalid pdf probe result", code="protocol_error")
        status = str(result["status"])
        error_code = str(result.get("error_code") or "")
        if status != "ok":
            raw_count = result.get("page_count")
            if raw_count is None:
                count = 0
            elif isinstance(raw_count, int) and not isinstance(raw_count, bool) and raw_count >= 0:
                count = raw_count
            else:
                raise MediaWorkerError("invalid pdf probe page count", code="protocol_error")
            return PdfProbeResult(status=status, page_count=count, error_code=error_code)
        raw_sizes = result.get("sizes")
        raw_count = result.get("page_count")
        if (
            not isinstance(raw_sizes, list)
            or not isinstance(raw_count, int)
            or isinstance(raw_count, bool)
            or raw_count <= 0
            or len(raw_sizes) != raw_count
        ):
            raise MediaWorkerError("invalid pdf probe sizes", code="protocol_error")
        sizes: list[tuple[float, float]] = []
        for raw in raw_sizes:
            if (
                not isinstance(raw, list)
                or len(raw) != 2
                or not all(
                    isinstance(value, (int, float)) and not isinstance(value, bool) for value in raw
                )
            ):
                raise MediaWorkerError("invalid pdf probe size entry", code="protocol_error")
            sizes.append((_protocol_positive_float(raw[0]), _protocol_positive_float(raw[1])))
        return PdfProbeResult(
            status="ok", page_count=int(raw_count), sizes=tuple(sizes), error_code=""
        )

    def pdf_render_page(
        self,
        path: Path | str,
        page: int,
        *,
        width: int,
        height: int,
        timeout: float | None = None,
    ) -> PdfRenderResult:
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
        status = str(result["status"])
        error_code = str(result.get("error_code") or "")
        if status != "ok":
            if binary:
                raise MediaWorkerError("unexpected pdf render payload", code="protocol_error")
            return PdfRenderResult(status=status, error_code=error_code)
        data, mime, image_width, image_height = _image_result(result, binary, "pdf_render_page")
        return PdfRenderResult(
            status="ok",
            data=data,
            mime=mime,
            width=image_width,
            height=image_height,
            error_code="",
        )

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
        self._closed = True
        self._pool.close()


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


_default_client: MediaWorkerClient | None = None
_default_lock = threading.Lock()


def default_worker_client() -> MediaWorkerClient:
    global _default_client
    with _default_lock:
        if _default_client is None or _default_client.closed:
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
