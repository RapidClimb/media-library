"""Batch A worker channels: lossless alpha, large frames, comic decode and protocol guards."""

from __future__ import annotations

import io
import os
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import pytest
from junction_support import create_junction
from PIL import Image

from media_library.image_decode import ImageTooLargeError
from media_library.media_worker_client import MediaWorkerClient, MediaWorkerError
from media_library.reader_models import ReaderError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _noise_png(path: Path, size: tuple[int, int]) -> bytes:
    width, height = size
    payload = bytearray(os.urandom(width * height * 4))
    payload[3] = 0  # first pixel fully transparent
    payload[7] = 128
    payload[11] = 255
    image = Image.frombytes("RGBA", size, bytes(payload))
    image.save(path, "PNG", compress_level=1)
    return payload


def _oversized_png_bytes(width: int = 8000, height: int = 8000) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr
    chunk += struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    idat = zlib.compress(b"")
    idat_chunk = struct.pack(">I", len(idat)) + b"IDAT" + idat
    idat_chunk += struct.pack(">I", zlib.crc32(b"IDAT" + idat) & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    return PNG_SIGNATURE + chunk + idat_chunk + iend


def test_n01_full_size_and_preview_payloads_preserve_alpha_losslessly(tmp_path: Path) -> None:
    source = tmp_path / "large-alpha.png"
    original = _noise_png(source, (1800, 1800))
    assert source.stat().st_size > 12 * 1024 * 1024
    client = MediaWorkerClient(timeout=30.0)
    try:
        full_data, full_mime = client.decode_image(source, max_pixels=48_000_000)
        assert full_mime == "png"
        full = Image.open(io.BytesIO(full_data)).convert("RGBA")
        assert full.size == (1800, 1800)
        assert full.tobytes() == original

        preview_data, preview_mime = client.decode_image(
            source, max_side=512, max_pixels=48_000_000
        )
        assert preview_mime == "png"
        preview = Image.open(io.BytesIO(preview_data)).convert("RGBA")
        assert preview.mode == "RGBA"
        assert max(preview.size) <= 512
        assert preview.getchannel("A").getextrema()[0] < 255
    finally:
        client.close()


def test_n02_large_txt_and_utf16_book_survive_binary_envelope(tmp_path: Path) -> None:
    ascii_book = tmp_path / "large.txt"
    ascii_bytes = b"A" * (20 * 1024 * 1024)
    ascii_book.write_bytes(ascii_bytes)
    utf16_book = tmp_path / "large-utf16.txt"
    characters = 16_000_000
    utf16_book.write_bytes(b"\xff\xfe" + ("中" * characters).encode("utf-16-le"))
    assert utf16_book.stat().st_size == 32_000_002
    client = MediaWorkerClient(timeout=60.0)
    try:
        ascii_result = client.load_book(ascii_book)
        assert ascii_result.kind == "txt"
        assert len(ascii_result.chapters[0].text) == len(ascii_bytes)
        utf16_result = client.load_book(utf16_book)
        assert utf16_result.kind == "txt"
        text = utf16_result.chapters[0].text
        assert len(text) == characters
        assert text.startswith("中中")
        assert text.endswith("中")
    finally:
        client.close()


def test_n02_n05_large_comic_pages_decode_in_worker_and_return_clean_png(
    tmp_path: Path,
) -> None:
    large_png = tmp_path / "page.png"
    png_bytes = _noise_png(large_png, (1800, 1800))
    assert large_png.stat().st_size > 12 * 1024 * 1024
    big_bmp = tmp_path / "page.bmp"
    rgb_bytes = os.urandom(2700 * 2700 * 3)
    Image.frombytes("RGB", (2700, 2700), rgb_bytes).save(big_bmp, "BMP")
    assert big_bmp.stat().st_size > 20 * 1024 * 1024

    archive = tmp_path / "big.cbz"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.write(large_png, "001.png")
        bundle.write(big_bmp, "002.bmp")

    client = MediaWorkerClient(timeout=60.0)
    try:
        first = client.read_comic_page(archive, "001.png")
        assert first.startswith(PNG_SIGNATURE)
        assert Image.open(io.BytesIO(first)).convert("RGBA").tobytes() == png_bytes

        second = client.read_comic_page(archive, "002.bmp")
        assert second.startswith(PNG_SIGNATURE)
        decoded = Image.open(io.BytesIO(second)).convert("RGB")
        assert (decoded.width, decoded.height) == (2700, 2700)
        assert decoded.tobytes() == rgb_bytes
    finally:
        client.close()


def test_n05_broken_or_oversized_comic_page_returns_structured_errors(tmp_path: Path) -> None:
    archive = tmp_path / "pages.cbz"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr("broken.png", b"not an image")
        bundle.writestr("huge.png", _oversized_png_bytes())
    client = MediaWorkerClient(timeout=30.0)
    try:
        with pytest.raises(ReaderError):
            client.read_comic_page(archive, "broken.png")
        with pytest.raises(ImageTooLargeError):
            client.read_comic_page(archive, "huge.png")
        assert client.ping() is True
    finally:
        client.close()


def _malformed_response_script(body: str) -> list[str]:
    return [sys.executable, "-c", body]


def test_n02_client_rejects_malformed_envelopes_and_recovers_after_restart(
    tmp_path: Path,
) -> None:
    cases = {
        "huge_header": (
            "import struct,sys,time\n"
            "sys.stdout.buffer.write(struct.pack('>I', 2**31))\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(5)\n"
        ),
        "oversized_binary": (
            "import json,struct,sys,time\n"
            "header=json.dumps({'request_id':1,'protocol_version':2,'ok':True,"
            "'result':{},'binary_length':1000000000}).encode('utf-8')\n"
            "sys.stdout.buffer.write(struct.pack('>I', len(header))+header)\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(5)\n"
        ),
    }
    for name, script in cases.items():
        client = MediaWorkerClient(timeout=2.0, command=_malformed_response_script(script))
        try:
            with pytest.raises(MediaWorkerError) as caught:
                client.decode_image(tmp_path / f"{name}.png")
            assert caught.value.code == "protocol_error"
            assert client.running is False
        finally:
            client.close()

    truncated = (
        "import json,struct,sys\n"
        "header=json.dumps({'request_id':1,'protocol_version':2,'ok':True,"
        "'result':{'mime':'png','width':1,'height':1},'binary_length':1048576}).encode('utf-8')\n"
        "sys.stdout.buffer.write(struct.pack('>I', len(header))+header+b'0123456789')\n"
        "sys.stdout.buffer.flush()\n"
    )
    client = MediaWorkerClient(timeout=2.0, command=_malformed_response_script(truncated))
    try:
        with pytest.raises(MediaWorkerError) as caught:
            client.decode_image(tmp_path / "truncated.png")
        assert caught.value.code in {"worker_exited", "timeout"}
        assert client.running is False
    finally:
        client.close()

    state = tmp_path / "state.txt"
    restarting = (
        "import json,pathlib,struct,sys\n"
        "state=pathlib.Path(sys.argv[1])\n"
        "raw=sys.stdin.buffer.read(4)\n"
        "if not raw:\n"
        "    raise SystemExit(0)\n"
        "length=struct.unpack('>I', raw)[0]\n"
        "message=json.loads(sys.stdin.buffer.read(length).decode('utf-8'))\n"
        "if not state.exists():\n"
        "    state.write_text('seen')\n"
        "    sys.stdout.buffer.write(struct.pack('>I', 2)+b'[]')\n"
        "    sys.stdout.buffer.flush()\n"
        "    raise SystemExit(0)\n"
        "response={'request_id':message['request_id'],'protocol_version':2,'ok':True,"
        "'result':{'pong':True},'binary_length':0}\n"
        "payload=json.dumps(response).encode('utf-8')\n"
        "sys.stdout.buffer.write(struct.pack('>I', len(payload))+payload)\n"
        "sys.stdout.buffer.flush()\n"
    )
    restarted = MediaWorkerClient(
        timeout=2.0, command=[sys.executable, "-c", restarting, str(state)]
    )
    try:
        with pytest.raises(MediaWorkerError) as caught:
            restarted.ping()
        assert caught.value.code == "protocol_error"
        assert restarted.ping() is True
    finally:
        restarted.close()


def test_n09_client_keeps_abspath_without_resolving_directory_junction(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    book = outside / "book.txt"
    book.write_text("junction book text", encoding="utf-8")
    linked = tmp_path / "linked"
    create_junction(outside, linked)
    client = MediaWorkerClient(timeout=20.0)
    try:
        result = client.load_book(linked / "book.txt")
        expected = os.path.abspath(os.fspath(linked / "book.txt"))
        assert Path(result.path) == Path(expected)
        assert result.chapters[0].text == "junction book text"
    finally:
        client.close()
