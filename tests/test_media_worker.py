"""W1 worker protocol, process lifecycle and parser parity tests."""

from __future__ import annotations

import io
import os
import struct
import sys
import threading
import time
from pathlib import Path

import pytest

from media_library.media_worker import (
    MAX_REQUEST_FRAME_BYTES,
    PROTOCOL_VERSION,
    FrameError,
    decode_frame,
    encode_frame,
    process_frame,
    serve,
)
from media_library.media_worker_client import MediaWorkerClient, MediaWorkerError
from media_library.reader import load_book
from media_library.reader_models import ReaderError
from media_library.text_sources import SourceTooLarge, extract_source


def test_w902_protocol_frames_validate_version_ops_and_limits() -> None:
    frame = encode_frame(
        {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": 7,
            "op": "ping",
            "params": {},
        }
    )
    assert decode_frame(io.BytesIO(frame))["request_id"] == 7
    with pytest.raises(FrameError):
        decode_frame(io.BytesIO(struct.pack(">I", MAX_REQUEST_FRAME_BYTES + 1)))
    with pytest.raises(FrameError):
        decode_frame(io.BytesIO(struct.pack(">I", 2) + b"[]"))
    bad_version = process_frame(
        {"protocol_version": 99, "request_id": 1, "op": "ping", "params": {}}
    )
    assert bad_version["ok"] is False
    assert bad_version["error"]["code"] == "unsupported_version"
    unknown = process_frame({"protocol_version": 1, "request_id": 2, "op": "eval", "params": {}})
    assert unknown["ok"] is False
    assert unknown["error"]["code"] == "unknown_op"
    invalid_id = process_frame({"protocol_version": 1, "request_id": True, "op": "ping"})
    assert invalid_id["error"]["code"] == "invalid_request"


def test_w902_worker_process_roundtrip_limits_and_parser_parity(tmp_path: Path) -> None:
    book = tmp_path / "notes.txt"
    book.write_text("First chapter\n\nhello worker\n", encoding="utf-8")
    subtitle = tmp_path / "captions.srt"
    subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nhello line\n", encoding="utf-8")
    client = MediaWorkerClient(timeout=10.0)
    try:
        assert client.ping() is True
        assert client.running is True
        assert client.pid is not None
        remote = client.load_book(book)
        local = load_book(book)
        assert remote == local
        assert client.extract_source(
            subtitle, "subtitle", relative_path="captions.srt"
        ) == extract_source(subtitle, "subtitle", relative_path="captions.srt")
        with pytest.raises(ValueError, match="absolute"):
            client.request("load_book", {"path": "relative.txt"})
        with pytest.raises(LookupError, match="unknown operation"):
            client.request("not_allowed", {})
        assert client.ping() is True
        with pytest.raises(FileNotFoundError):
            client.load_book(tmp_path / "missing.txt")
        oversized = tmp_path / "big.txt"
        oversized.write_bytes(b"a" * 128)
        with pytest.raises(SourceTooLarge):
            client.extract_source(oversized, "txt", max_bytes=16)
        assert client.ping() is True
    finally:
        client.close()
    assert client.running is False


def test_w902_worker_exit_kill_restarts_and_concurrent_requests(tmp_path: Path) -> None:
    book = tmp_path / "book.txt"
    book.write_text("alpha beta", encoding="utf-8")
    client = MediaWorkerClient(timeout=10.0)
    try:
        assert client.ping() is True
        first_pid = client.pid
        assert first_pid is not None
        os.kill(first_pid, 9)
        deadline = time.monotonic() + 3.0
        while client.running and time.monotonic() < deadline:
            time.sleep(0.02)
        assert client.load_book(book).text == "alpha beta"
        second_pid = client.pid
        assert second_pid is not None and second_pid != first_pid

        errors: list[BaseException] = []

        def worker() -> None:
            try:
                for _ in range(4):
                    assert client.ping() is True
            except BaseException as exc:  # pragma: no cover - asserted below
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5.0)
        assert errors == []
    finally:
        client.close()


def test_w902_timeout_kills_worker_and_leaves_no_running_process() -> None:
    stalled = [
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
    ]
    client = MediaWorkerClient(timeout=0.25, command=stalled, env=dict(os.environ))
    try:
        with pytest.raises(MediaWorkerError) as excinfo:
            client.ping()
        assert excinfo.value.code == "timeout"
        assert client.running is False
        assert client.pid is None
    finally:
        client.close()
    assert client.running is False


def test_w902_start_failure_is_bounded_and_worker_error_is_typed() -> None:
    client = MediaWorkerClient(
        timeout=1.0, command=[sys.executable, "-c", "import sys; sys.exit(3)"]
    )
    try:
        with pytest.raises(MediaWorkerError):
            client.ping()
    finally:
        client.close()


def test_w902_serve_returns_frames_for_valid_and_invalid_input() -> None:
    requests = io.BytesIO(
        encode_frame({"protocol_version": 1, "request_id": 1, "op": "ping", "params": {}})
        + encode_frame({"protocol_version": 1, "request_id": 2, "op": "unknown", "params": {}})
    )
    output = io.BytesIO()
    assert serve(requests, output) == 0
    output.seek(0)
    first = decode_frame(output)
    second = decode_frame(output)
    assert first is not None and first["ok"] is True
    assert second is not None and second["ok"] is False
    assert second["error"]["code"] == "unknown_op"
    assert decode_frame(output) is None

    bad = io.BytesIO(struct.pack(">I", MAX_REQUEST_FRAME_BYTES + 1))
    bad_output = io.BytesIO()
    assert serve(bad, bad_output) == 2
    bad_output.seek(0)
    response = decode_frame(bad_output)
    assert response is not None and response["error"]["code"] == "invalid_frame"


def test_w902_reader_error_keeps_public_exception_type(tmp_path: Path) -> None:
    unsupported = tmp_path / "unsupported.bin"
    unsupported.write_bytes(b"data")
    client = MediaWorkerClient(timeout=10.0)
    try:
        with pytest.raises(ReaderError):
            client.load_book(unsupported)
    finally:
        client.close()


def test_w902_thumbnail_and_frozen_entry_contract(tmp_path: Path) -> None:
    from PIL import Image

    from media_library.app import main as app_main
    from media_library.thumbnails import ThumbnailCache

    source = tmp_path / "cover.png"
    Image.new("RGB", (80, 40), (20, 120, 220)).save(source)
    cache = ThumbnailCache(tmp_path / "thumbs")
    try:
        target = cache.get_or_create(source, max_width=32, max_height=32)
        assert target is not None and target.is_file()
        with Image.open(target) as thumbnail:
            assert thumbnail.format == "JPEG"
            assert thumbnail.size <= (32, 32)
    finally:
        from media_library.media_parse import shutdown_media_worker

        shutdown_media_worker()
    spec = (Path(__file__).resolve().parents[1] / "packaging" / "media_library.spec").read_text(
        encoding="utf-8"
    )
    assert '"media_library.media_worker"' in spec
    assert '"media_library.media_parse"' in spec
    import media_library.media_worker as worker_module

    calls: list[object] = []
    original = worker_module.main
    worker_module.main = lambda argv=None: calls.append(argv) or 7
    try:
        assert app_main(["--media-worker"]) == 7
    finally:
        worker_module.main = original
    assert calls == [None]
