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
    unknown = process_frame(
        {"protocol_version": PROTOCOL_VERSION, "request_id": 2, "op": "eval", "params": {}}
    )
    assert unknown["ok"] is False
    assert unknown["error"]["code"] == "unknown_op"
    legacy = process_frame({"protocol_version": 1, "request_id": 3, "op": "ping", "params": {}})
    assert legacy["ok"] is False
    assert legacy["error"]["code"] == "unsupported_version"
    invalid_id = process_frame(
        {"protocol_version": PROTOCOL_VERSION, "request_id": True, "op": "ping"}
    )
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
        encode_frame(
            {"protocol_version": PROTOCOL_VERSION, "request_id": 1, "op": "ping", "params": {}}
        )
        + encode_frame(
            {"protocol_version": PROTOCOL_VERSION, "request_id": 2, "op": "unknown", "params": {}}
        )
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


def test_w1_worker_rejects_reparse_paths(tmp_path: Path, monkeypatch) -> None:
    import stat
    from types import SimpleNamespace

    from media_library import filesystem as filesystem_module

    nfo = tmp_path / "secret.nfo"
    nfo.write_text("<movie><title>Secret</title></movie>", encoding="utf-8")
    real_lstat = os.lstat
    real = real_lstat(nfo)
    fake_info = SimpleNamespace(
        st_mode=stat.S_IFREG | 0o666,
        st_size=real.st_size,
        st_mtime_ns=real.st_mtime_ns,
        st_file_attributes=0x400,
        st_reparse_tag=0xA000000C,
    )

    def fake_lstat(path, *args, **kwargs):
        if Path(path) == nfo:
            return fake_info
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(filesystem_module.os, "lstat", fake_lstat)
    response = process_frame(
        {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": 1,
            "op": "parse_local_media",
            "params": {"path": str(nfo), "kind": "nfo_file"},
        }
    )
    assert response["ok"] is False
    assert response["error"]["kind"] == "FileNotFoundError"


def test_w1_image_and_local_document_ops_roundtrip(tmp_path: Path) -> None:
    from PIL import Image

    from media_library.image_decode import ImageTooLargeError
    from media_library.media_parse import (
        bookmark_icon_isolated,
        decode_image_isolated,
        image_dhash_isolated,
        normalize_cover_isolated,
        parse_local_media_isolated,
    )
    from media_library.storage.similar_images import difference_hash_local

    source = tmp_path / "photo.png"
    Image.new("RGBA", (40, 24), (20, 120, 220, 255)).save(source)
    nfo = tmp_path / "work.nfo"
    nfo.write_text("<movie><title>Work</title><plot>Plot</plot></movie>", encoding="utf-8")
    comic_info = tmp_path / "ComicInfo.xml"
    comic_info.write_text(
        "<ComicInfo><Title>Issue</Title><Series>Series</Series></ComicInfo>", encoding="utf-8"
    )
    lrc = tmp_path / "track.lrc"
    lrc.write_text("[ti:Song]\n[00:01.00]line\n", encoding="utf-8")
    client = MediaWorkerClient(timeout=10.0)
    try:
        data, mime = client.decode_image(source, max_pixels=48_000_000)
        assert mime == "png"
        with Image.open(io.BytesIO(data)) as decoded:
            assert decoded.size == (40, 24)
            assert decoded.convert("RGBA").getpixel((0, 0)) == (20, 120, 220, 255)
        preview, _mime = client.decode_image(source, max_side=16, max_pixels=48_000_000)
        with Image.open(io.BytesIO(preview)) as small:
            assert max(small.size) <= 16
        with pytest.raises(ImageTooLargeError) as limited:
            client.decode_image(source, max_pixels=100)
        assert (limited.value.width, limited.value.height, limited.value.limit) == (40, 24, 100)
        remote_hash, size = client.image_dhash(source)
        assert size == (40, 24)
        assert remote_hash == difference_hash_local(source)[0]

        cover = client.normalize_cover(source, max_side=24, quality=85, max_pixels=48_000_000)
        with Image.open(io.BytesIO(cover)) as normalized:
            assert normalized.format == "JPEG"
            assert max(normalized.size) <= 24
        icon = client.bookmark_icon(source, size=16, max_pixels=48_000_000)
        with Image.open(io.BytesIO(icon)) as normalized_icon:
            assert normalized_icon.format == "PNG"
            assert max(normalized_icon.size) <= 16

        nfo_candidate = client.parse_local_media(nfo, "nfo_file")
        assert nfo_candidate is not None
        assert nfo_candidate["source_id"] == "nfo"
        assert "Work" in nfo_candidate["fields"].values()
        comic_candidate = client.parse_local_media(comic_info, "comicinfo_file")
        assert comic_candidate is not None
        assert comic_candidate["source_id"] == "comicinfo"
        assert "Issue" in comic_candidate["fields"].values()
        lrc_candidate = client.parse_local_media(lrc, "lrc_file")
        assert lrc_candidate is not None
        assert lrc_candidate["source_id"] == "lrc"
        assert "Song" in lrc_candidate["fields"].values()
    finally:
        client.close()

    isolated = decode_image_isolated(source, max_side=16)
    assert isolated.startswith(b"\x89PNG")
    assert isinstance(image_dhash_isolated(source)[0], int)
    assert normalize_cover_isolated(source, max_side=16).startswith(b"\xff\xd8")
    assert bookmark_icon_isolated(source, size=16).startswith(b"\x89PNG")
    parsed_nfo = parse_local_media_isolated(nfo, "nfo_file")
    assert parsed_nfo is not None and parsed_nfo[0] == "nfo"


def test_worker_image_transforms_apply_exif_orientation(tmp_path: Path) -> None:
    from PIL import Image

    source = tmp_path / "rotated.jpg"
    base = Image.new("RGB", (40, 20), (230, 20, 20))
    for x in range(20, 40):
        for y in range(20):
            base.putpixel((x, y), (20, 20, 230))
    # Orientation: 3 = 180 degrees, 6 = 90 CW, 8 = 90 CCW.
    cases = {
        3: ((40, 20), (5, 5), (35, 5)),
        6: ((20, 40), (5, 5), (15, 35)),
        8: ((20, 40), (5, 5), (15, 35)),
    }
    red = (230, 20, 20)
    blue = (20, 20, 230)
    colors = {
        3: (blue, red),
        6: (red, blue),
        8: (blue, red),
    }
    client = MediaWorkerClient(timeout=10.0)
    try:
        for orientation, (expected_size, first_point, second_point) in cases.items():
            exif = Image.Exif()
            exif[274] = orientation
            base.save(source, "JPEG", quality=95, exif=exif)
            first_expected, second_expected = colors[orientation]
            for data in (
                client.normalize_cover(source, max_side=64, quality=95, max_pixels=48_000_000),
                client.bookmark_icon(source, size=64, max_pixels=48_000_000),
            ):
                with Image.open(io.BytesIO(data)) as result:
                    assert result.size == expected_size
                    rgb = result.convert("RGB")
                    first = rgb.getpixel(first_point)
                    second = rgb.getpixel(second_point)
                    for actual, expected in (
                        (first, first_expected),
                        (second, second_expected),
                    ):
                        assert (actual[0] > 180) == (expected[0] > 180), (orientation, actual)
                        assert (actual[2] > 180) == (expected[2] > 180), (orientation, actual)
    finally:
        client.close()


def test_worker_protocol_payload_validation(tmp_path: Path) -> None:
    from media_library.media_worker import deserialize_book

    base = {
        "kind": "txt",
        "title": "Book",
        "chapters": [{"title": "Chapter", "text_length": 0}],
        "pages": [],
        "toc": [],
    }
    malformed = [
        {**base, "kind": "bogus"},
        {**base, "toc": [{"title": "x", "chapter": None}]},
        {**base, "toc": [{"title": "x", "chapter": 0, "level": "bad"}]},
        {**base, "toc": [{"title": "x", "chapter": 9}]},
        {**base, "toc": [{"chapter": 0}]},
        {**base, "toc": ["bad"]},
        {**base, "pages": [123]},
        {**base, "chapters": [{"title": 7, "text_length": 0}]},
    ]
    for payload in malformed:
        with pytest.raises(ValueError):
            deserialize_book(payload, b"", fallback_path=tmp_path / "book.txt")

    script = r"""
import json, struct, sys
while True:
    raw = sys.stdin.buffer.read(4)
    if len(raw) < 4:
        break
    length = struct.unpack('>I', raw)[0]
    data = sys.stdin.buffer.read(length)
    if len(data) != length:
        break
    message = json.loads(data.decode('utf-8'))
    op = message.get('op')
    rid = message.get('request_id')
    if op == 'load_book':
        result = {
            'kind': 'txt', 'title': 'x',
            'chapters': [{'title': 'c', 'text_length': 0}], 'pages': [],
            'toc': [{'title': 'x', 'chapter': None}],
        }
    elif op == 'pdf_probe':
        result = {'status': 'ok', 'page_count': 1, 'sizes': [[float('nan'), 100.0]]}
    elif op == 'read_lrc':
        result = {'lines': [[float('nan'), 'line']]}
    elif op == 'image_dhash':
        result = {'hash': 1, 'width': -1, 'height': 1}
    elif op == 'probe_comic_pages':
        result = {'sizes': [[0, 1]], 'pages_probed': -1, 'bytes_read': 0, 'budget_exhausted': 'yes'}
    else:
        result = {}
    response = {
        'request_id': rid, 'protocol_version': 2, 'ok': True,
        'result': result, 'binary_length': 0,
    }
    payload = json.dumps(response).encode('utf-8')
    sys.stdout.buffer.write(struct.pack('>I', len(payload)) + payload)
    sys.stdout.buffer.flush()
"""
    client = MediaWorkerClient(timeout=10.0, command=[sys.executable, "-c", script])
    try:
        book = tmp_path / "book.txt"
        book.write_text("", encoding="utf-8")
        with pytest.raises(MediaWorkerError) as bad_book:
            client.load_book(book)
        assert bad_book.value.code == "protocol_error"
        with pytest.raises(MediaWorkerError) as bad_probe:
            client.pdf_probe(tmp_path / "book.pdf")
        assert bad_probe.value.code == "protocol_error"
        with pytest.raises(MediaWorkerError) as bad_lrc:
            client.read_lrc(tmp_path / "song.lrc")
        assert bad_lrc.value.code == "protocol_error"
        with pytest.raises(MediaWorkerError) as bad_hash:
            client.image_dhash(tmp_path / "photo.png")
        assert bad_hash.value.code == "protocol_error"
        with pytest.raises(MediaWorkerError) as bad_comic:
            client.probe_comic_pages(tmp_path / "comic.cbz", ["page-1.png"])
        assert bad_comic.value.code == "protocol_error"
    finally:
        client.close()


def test_w902_thumbnail_and_frozen_entry_contract(tmp_path: Path) -> None:
    from PIL import Image

    from media_library.gui import main as gui_main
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
        assert gui_main(["--media-worker"]) == 7
    finally:
        worker_module.main = original
    assert calls == [None]


def test_frozen_self_check_entry_dispatches_before_qt(monkeypatch) -> None:
    from media_library import selfcheck
    from media_library.gui import main as gui_main

    calls: list[str] = []
    monkeypatch.setattr(selfcheck, "run_self_check", lambda: calls.append("self-check") or 5)
    assert gui_main(["--self-check"]) == 5
    assert calls == ["self-check"]


def test_public_client_rejects_terminal_reparse_path(tmp_path: Path) -> None:
    from junction_support import create_junction

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "book.txt").write_text("secret text", encoding="utf-8")
    junction = tmp_path / "junction"
    create_junction(outside, junction)
    client = MediaWorkerClient(timeout=10.0)
    try:
        with pytest.raises((FileNotFoundError, MediaWorkerError)):
            client.load_book(junction)
        with pytest.raises((FileNotFoundError, MediaWorkerError)):
            client.parse_local_media(junction, "nfo_file")
    finally:
        client.close()
