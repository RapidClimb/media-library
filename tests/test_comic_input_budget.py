"""Regression tests for bounded CBZ probing and normalized archive errors (F-11)."""

from __future__ import annotations

import time
import zipfile
import zlib
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

import media_library.reader_comic as reader_comic
from media_library.app import bootstrap
from media_library.reader import (
    ReaderError,
    load_comic,
    probe_comic_page_sizes,
    read_comic_page,
)
from media_library.ui import reader_comic_view
from media_library.ui.reader_dialog import ReaderDialog

_MIB = 1024 * 1024


def _png_bytes(size: tuple[int, int] = (60, 80)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (120, 40, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def _write_cbz(path: Path, entries: list[tuple[str, bytes]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries:
            archive.writestr(name, payload)
    return path


def _corrupt_first_member_deflate(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        info = archive.infolist()[0]
    raw = bytearray(path.read_bytes())
    header = raw[info.header_offset : info.header_offset + 30]
    name_len = int.from_bytes(header[26:28], "little")
    extra_len = int.from_bytes(header[28:30], "little")
    data_start = info.header_offset + 30 + name_len + extra_len
    for offset in range(data_start, min(len(raw), data_start + 16)):
        raw[offset] ^= 0xFF
    path.write_bytes(bytes(raw))


def _mark_entries_encrypted(path: Path) -> None:
    raw = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        start_dir = archive.start_dir
    for info in infos:
        flag_offset = info.header_offset + 6
        raw[flag_offset] |= 0x01
    position = start_dir
    while position + 46 <= len(raw) and raw[position : position + 4] == b"PK\x01\x02":
        flags = int.from_bytes(raw[position + 8 : position + 10], "little") | 0x01
        raw[position + 8 : position + 10] = flags.to_bytes(2, "little")
        name_len = int.from_bytes(raw[position + 28 : position + 30], "little")
        extra_len = int.from_bytes(raw[position + 30 : position + 32], "little")
        comment_len = int.from_bytes(raw[position + 32 : position + 34], "little")
        position += 46 + name_len + extra_len + comment_len
    path.write_bytes(bytes(raw))


def _probe_result_api():
    limits_class = getattr(reader_comic, "ComicArchiveLimits", None)
    bounded_probe = getattr(reader_comic, "probe_comic_page_sizes_bounded", None)
    assert limits_class is not None
    assert bounded_probe is not None
    return limits_class, bounded_probe


def test_probe_is_header_only_and_never_falls_back_to_full_page_reads(
    tmp_path: Path, monkeypatch
) -> None:
    pages = [f"{index:03d}.png" for index in range(4)]
    path = _write_cbz(
        tmp_path / "zero-pages.cbz",
        [(page, b"\x00" * _MIB) for page in pages],
    )

    def forbidden_full_read(*_args, **_kwargs):
        raise AssertionError("comic probing must not fall back to reading full archive members")

    monkeypatch.setattr(reader_comic, "_read_archive_member", forbidden_full_read)
    started = time.monotonic()
    sizes = probe_comic_page_sizes(path, pages)
    assert sizes == (None,) * len(pages)
    assert time.monotonic() - started < 5.0


def test_zero_byte_large_entries_consume_only_header_budget(tmp_path: Path) -> None:
    limits_class, bounded_probe = _probe_result_api()
    pages = [f"{index:03d}.png" for index in range(8)]
    path = _write_cbz(
        tmp_path / "zero-bomb.cbz",
        [(page, b"\x00" * (4 * _MIB)) for page in pages],
    )
    header_bytes = reader_comic._COMIC_HEADER_PROBE_BYTES

    full_default = bounded_probe(path, pages)
    assert full_default.sizes == (None,) * len(pages)
    assert full_default.pages_probed == len(pages)
    assert full_default.bytes_read == len(pages) * header_bytes
    assert full_default.bytes_read < 8 * 4 * _MIB
    assert full_default.budget_exhausted is False

    capped = bounded_probe(
        path,
        pages,
        limits=limits_class(max_probe_total_bytes=2 * header_bytes),
    )
    assert capped.sizes == (None,) * len(pages)
    assert capped.pages_probed == 2
    assert capped.bytes_read == 2 * header_bytes
    assert capped.budget_exhausted is True


def test_probe_budget_caps_pages_bytes_and_reports_usage(tmp_path: Path) -> None:
    limits_class, bounded_probe = _probe_result_api()
    pages = [f"{index:02d}.png" for index in range(5)]
    page_bytes = _png_bytes()
    path = _write_cbz(
        tmp_path / "page-budget.cbz",
        [(page, page_bytes) for page in pages],
    )

    page_limited = bounded_probe(
        path,
        pages,
        limits=limits_class(max_probe_pages=2),
    )
    assert page_limited.sizes == ((60, 80), (60, 80), None, None, None)
    assert page_limited.pages_probed == 2
    assert page_limited.bytes_read == 2 * len(page_bytes)
    assert page_limited.budget_exhausted is True

    exact_pages = bounded_probe(
        path,
        pages[:2],
        limits=limits_class(max_probe_pages=2),
    )
    assert exact_pages.sizes == ((60, 80), (60, 80))
    assert exact_pages.pages_probed == 2
    assert exact_pages.budget_exhausted is False

    byte_limit = len(page_bytes) + 8
    byte_limited = bounded_probe(
        path,
        pages,
        limits=limits_class(max_probe_total_bytes=byte_limit),
    )
    assert byte_limited.sizes == ((60, 80), None, None, None, None)
    assert byte_limited.pages_probed == 2
    assert byte_limited.bytes_read == byte_limit
    assert byte_limited.budget_exhausted is True


@pytest.mark.parametrize(
    "error",
    [
        zlib.error("invalid deflate stream"),
        EOFError("truncated member"),
        ValueError("invalid archive value"),
        NotImplementedError("unsupported compression"),
    ],
)
def test_probe_and_page_read_normalize_archive_failures(
    tmp_path: Path, monkeypatch, error: Exception
) -> None:
    path = _write_cbz(tmp_path / "failure.cbz", [("001.png", _png_bytes())])

    def broken_open(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(zipfile.ZipFile, "open", broken_open)
    assert probe_comic_page_sizes(path, ["001.png"]) == (None,)
    _, bounded_probe = _probe_result_api()
    result = bounded_probe(path, ["001.png"])
    assert result.sizes == (None,)
    assert result.pages_probed == 1
    assert 0 < result.bytes_read <= reader_comic._COMIC_HEADER_PROBE_BYTES
    with pytest.raises(ReaderError):
        read_comic_page(path, "001.png")


def test_corrupt_deflate_probe_and_page_read_normalize_errors(tmp_path: Path) -> None:
    path = _write_cbz(tmp_path / "corrupt-deflate.cbz", [("001.png", _png_bytes())])
    _corrupt_first_member_deflate(path)

    assert probe_comic_page_sizes(path, ["001.png"]) == (None,)
    _, bounded_probe = _probe_result_api()
    result = bounded_probe(path, ["001.png"])
    assert result.sizes == (None,)
    assert result.pages_probed == 1
    assert 0 < result.bytes_read <= reader_comic._COMIC_HEADER_PROBE_BYTES
    with pytest.raises(ReaderError):
        read_comic_page(path, "001.png")


def test_load_comic_rejects_entry_encryption_and_size_bounds(tmp_path: Path) -> None:
    limits_class, _ = _probe_result_api()
    first = _png_bytes()
    second = _png_bytes((40, 60))
    path = _write_cbz(tmp_path / "bounds.cbz", [("1.png", first), ("2.png", second)])
    assert load_comic(path).pages == ("1.png", "2.png")

    with pytest.raises(ReaderError, match="条目过多"):
        load_comic(path, limits=limits_class(max_entries=1))
    with pytest.raises(ReaderError, match="图片页过多"):
        load_comic(path, limits=limits_class(max_pages=1))
    with pytest.raises(ReaderError, match="总大小"):
        load_comic(path, limits=limits_class(max_total_uncompressed_bytes=len(first)))

    encrypted = _write_cbz(tmp_path / "encrypted.cbz", [("1.png", first)])
    _mark_entries_encrypted(encrypted)
    with zipfile.ZipFile(encrypted) as archive:
        assert archive.infolist()[0].flag_bits & 0x1
    with pytest.raises(ReaderError, match="加密"):
        load_comic(encrypted)


def test_corrupt_deflate_cbz_dialog_opens_and_shows_page_error_without_crashing(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "corrupt-home", console_log=False)
    path = _write_cbz(tmp_path / "corrupt.cbz", [("001.png", _png_bytes())])
    _corrupt_first_member_deflate(path)

    dialog = ReaderDialog(context, path)
    try:
        deadline = time.monotonic() + 20.0
        while dialog.is_loading and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.004)
        qapp.processEvents()
        assert dialog.is_loading is False
        assert dialog.is_comic is True
        assert dialog.error is None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            qapp.processEvents()
            if dialog._page_load_error is not None or dialog._message_kind == "error":
                break
            time.sleep(0.01)
        assert dialog._page_load_error is not None or dialog._message_kind == "error"
        assert "无法显示这一页：001.png" in dialog._page_label.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_reader_dialog_wraps_comic_setup_failures_into_error_state(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "setup-error-home", console_log=False)
    path = _write_cbz(tmp_path / "comic.cbz", [("001.png", _png_bytes())])

    def broken_probe(*_args, **_kwargs):
        raise zlib.error("invalid deflate stream")

    monkeypatch.setattr(reader_comic_view, "probe_comic_page_sizes", broken_probe)
    dialog = ReaderDialog(context, path)
    try:
        deadline = time.monotonic() + 20.0
        while dialog.is_loading and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.004)
        qapp.processEvents()
        assert dialog.error is not None
        assert dialog.content is None
        assert dialog.is_comic is False
        assert dialog._message_kind == "error"
        assert dialog._stack.currentWidget() is dialog._message_label
        assert dialog._comic_controls.isVisible() is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
