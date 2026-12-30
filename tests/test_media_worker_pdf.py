"""PDF worker cache, structured errors, virtualized view and worker in-process tests."""

from __future__ import annotations

import io
import os
import threading
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QPushButton

from media_library.media_worker import BinaryResult, handle_request, process_request
from media_library.media_worker_client import MediaWorkerClient
from media_library.ui import pdf_reader_view
from media_library.ui.pdf_reader_view import PdfReaderView
from media_library.worker_pdf import (
    MAX_CACHED_DOCUMENTS,
    PdfProbeResult,
    PdfRenderResult,
    clear_pdf_cache,
    pdf_cache_snapshot,
    probe_pdf,
    render_pdf_page,
)


def _write_pdf(path: Path, pages: int = 3, text: str = "PDF page") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(72)
    painter = QPainter(writer)
    for index in range(pages):
        if index:
            writer.newPage()
        painter.drawText(40, 60, f"{text} {index + 1}")
    painter.end()
    return path


def _write_encrypted_pdf(path: Path) -> Path:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [5 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length 0 >>\nstream\n\nendstream",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Filter /Standard /V 1 /R 2 /Length 40 /O <"
        + b"00" * 32
        + b"> /U <"
        + b"00" * 32
        + b"> /P -44 >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode())
        out.write(body)
        out.write(b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Encrypt 6 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode()
    )
    path.write_bytes(out.getvalue())
    return path


def _png_bytes(
    size: tuple[int, int] = (8, 8), color: tuple[int, int, int, int] = (20, 90, 160, 255)
) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def _write_comic(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("page-1.png", _png_bytes((24, 32)))
        archive.writestr("page-2.png", _png_bytes((24, 32), (200, 30, 40, 255)))
    return path


def _tr(key: str, **kwargs: object) -> str:
    if kwargs:
        return f"{key}:{kwargs}"
    return key


def _wait(qapp, predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate()


def test_pdf_probe_render_and_cache_hit_consistency(qapp, tmp_path: Path) -> None:
    pdf = _write_pdf(tmp_path / "manual.pdf", pages=3)
    client = MediaWorkerClient(timeout=20.0, pool_size=2)
    try:
        probe = client.pdf_probe(pdf)
        assert probe.status == "ok" and probe.page_count == 3 and len(probe.sizes) == 3
        first = client.pdf_render_page(pdf, 0, width=160, height=220)
        assert first.ok and first.data and first.mime == "png"
        second = client.pdf_render_page(pdf, 0, width=160, height=220)
        assert second.ok and second.data == first.data
        other = client.pdf_render_page(pdf, 1, width=160, height=220)
        assert other.ok and other.data and other.data != first.data
    finally:
        client.close()

    clear_pdf_cache()
    before = pdf_cache_snapshot()
    first_probe = probe_pdf(pdf)
    second_probe = probe_pdf(pdf)
    after = pdf_cache_snapshot()
    assert first_probe["status"] == "ok" and second_probe["page_count"] == 3
    assert after["misses"] == before["misses"] + 1
    assert after["hits"] >= before["hits"] + 1
    assert after["size"] == 1
    meta_a, bytes_a = render_pdf_page(pdf, 0, 160, 220)
    meta_b, bytes_b = render_pdf_page(pdf, 0, 160, 220)
    assert meta_a["status"] == "ok" and meta_b["status"] == "ok"
    assert bytes_a == bytes_b
    assert pdf_cache_snapshot()["size"] <= MAX_CACHED_DOCUMENTS


def test_pdf_cache_evicts_lru_and_reloads_changed_file(qapp, tmp_path: Path) -> None:
    clear_pdf_cache()
    first = _write_pdf(tmp_path / "first.pdf", pages=1, text="first")
    second = _write_pdf(tmp_path / "second.pdf", pages=1, text="second")
    third = _write_pdf(tmp_path / "third.pdf", pages=1, text="third")
    assert probe_pdf(first)["status"] == "ok"
    assert probe_pdf(second)["status"] == "ok"
    # Touch `first` so `second` becomes the least-recently used document.
    assert probe_pdf(first)["status"] == "ok"
    assert probe_pdf(third)["status"] == "ok"
    snapshot = pdf_cache_snapshot()
    assert snapshot["size"] == MAX_CACHED_DOCUMENTS
    assert snapshot["evictions"] >= 1
    assert probe_pdf(second)["status"] == "ok"
    assert pdf_cache_snapshot()["size"] == MAX_CACHED_DOCUMENTS

    target = tmp_path / "changing.pdf"
    _write_pdf(target, pages=1, text="one")
    old = probe_pdf(target)
    assert old["page_count"] == 1
    time.sleep(0.02)
    _write_pdf(target, pages=2, text="changed")
    os.utime(target, None)
    new = probe_pdf(target)
    assert new["status"] == "ok" and new["page_count"] == 2


def test_pdf_render_area_budget_and_page_count_budget(qapp, tmp_path: Path, monkeypatch) -> None:
    pdf = _write_pdf(tmp_path / "big.pdf", pages=2)
    client = MediaWorkerClient(timeout=20.0, pool_size=2)
    try:
        too_large = client.pdf_render_page(pdf, 0, width=4000, height=4000)
        assert too_large.status == "too_large"
        assert too_large.error_code == "render_area_exceeded"
        assert too_large.data is None
    finally:
        client.close()

    import media_library.worker_pdf as worker_pdf_module

    monkeypatch.setattr(worker_pdf_module, "MAX_PAGE_COUNT", 1)
    clear_pdf_cache()
    limited = probe_pdf(pdf)
    assert limited["status"] == "too_many_pages"
    assert limited["error_code"] == "page_count_exceeded"
    meta, data = render_pdf_page(pdf, 5, 64, 64)
    assert meta["status"] == "error" and meta["error_code"] == "invalid_page" and data == b""


def test_encrypted_pdf_returns_structured_password_required(tmp_path: Path) -> None:
    encrypted = _write_encrypted_pdf(tmp_path / "encrypted.pdf")
    client = MediaWorkerClient(timeout=20.0, pool_size=2)
    try:
        probe = client.pdf_probe(encrypted)
        assert probe.status == "password_required"
        assert probe.error_code == "encrypted"
        assert not probe.ok
        rendered = client.pdf_render_page(encrypted, 0, width=100, height=100)
        assert rendered.status == "password_required"
        assert rendered.error_code == "encrypted"
        assert rendered.data is None and not rendered.ok
        assert rendered.image_bytes is None
    finally:
        client.close()


def test_pdf_view_virtualizes_500_pages_with_prefix_lookup(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import media_library.media_parse as media_parse_module

    png = _png_bytes((16, 16))
    render_calls: list[int] = []

    def fake_probe(path: Path) -> PdfProbeResult:
        return PdfProbeResult(
            status="ok",
            page_count=500,
            sizes=tuple((100.0, 140.0) for _ in range(500)),
        )

    def fake_render(path: Path, page: int, *, width: int, height: int) -> PdfRenderResult:
        render_calls.append(page)
        return PdfRenderResult(status="ok", data=png, mime="png", width=width, height=height)

    monkeypatch.setattr(media_parse_module, "probe_pdf_isolated", fake_probe)
    monkeypatch.setattr(media_parse_module, "render_pdf_page_isolated", fake_render)
    view = PdfReaderView(_tr)
    view.resize(900, 700)
    view.show()
    try:
        view.open_path(tmp_path / "virtual.pdf")
        _wait(qapp, lambda: view.page_count == 500)
        _wait(qapp, lambda: view.rendered_pages >= 1)
        assert view.active_page_widget_count < 30
        assert len(render_calls) < 30
        view.go_to_page(437)
        qapp.processEvents()
        assert view.current_page == 437
        assert view.scroll_area.verticalScrollBar().value() == view.page_top(437)
        assert view.active_page_widget_count < 30
        _wait(qapp, lambda: 437 in render_calls)
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_pdf_view_retry_placeholder_and_ordinary_scroll_no_resend(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import media_library.media_parse as media_parse_module

    png = _png_bytes((16, 16))
    calls: list[int] = []
    fail_first = {0: True}

    def fake_probe(path: Path) -> PdfProbeResult:
        return PdfProbeResult(status="ok", page_count=3, sizes=((100.0, 140.0),) * 3)

    def fake_render(path: Path, page: int, *, width: int, height: int) -> PdfRenderResult:
        calls.append(page)
        if page == 0 and fail_first[0]:
            fail_first[0] = False
            return PdfRenderResult(status="error", error_code="render_failed")
        return PdfRenderResult(status="ok", data=png, mime="png", width=width, height=height)

    monkeypatch.setattr(media_parse_module, "probe_pdf_isolated", fake_probe)
    monkeypatch.setattr(media_parse_module, "render_pdf_page_isolated", fake_render)
    view = PdfReaderView(_tr)
    view.resize(900, 700)
    view.show()
    try:
        view.open_path(tmp_path / "retry.pdf")
        _wait(qapp, lambda: view.page_error(0) == "render_failed")
        assert calls.count(0) == 1
        buttons = [b.text() for b in view.findChildren(QPushButton)]
        assert "reader.pdf.retry" in buttons
        view.go_to_page(1)
        view.go_to_page(0)
        view.go_to_page(1)
        qapp.processEvents()
        assert calls.count(0) == 1
        view.retry_page(0)
        _wait(qapp, lambda: view.page_error(0) is None and calls.count(0) >= 2)
        _wait(qapp, lambda: view.rendered_pages >= 1)
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_cancelled_queued_pdf_render_task_skips_worker_call(qapp, monkeypatch) -> None:
    from media_library.ui.pdf_reader_view import _PdfBridge, _PdfRenderTask

    called: list[object] = []
    finished: list[object] = []
    bridge = _PdfBridge()
    bridge.finished.connect(finished.append)
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr(
        "media_library.media_parse.render_pdf_page_isolated",
        lambda *args, **kwargs: called.append((args, kwargs)),
    )
    task = _PdfRenderTask(
        generation=1,
        path=Path("ignored.pdf"),
        page=0,
        width=16,
        height=16,
        bridge=bridge,
        cancel=cancel,
    )
    task.run()

    assert called == []
    assert finished == []


def test_pdf_view_cache_snapshot_stays_bounded(qapp, tmp_path: Path, monkeypatch) -> None:
    import media_library.media_parse as media_parse_module

    png = _png_bytes((16, 16))

    def fake_probe(path: Path) -> PdfProbeResult:
        return PdfProbeResult(status="ok", page_count=60, sizes=((100.0, 140.0),) * 60)

    def fake_render(path: Path, page: int, *, width: int, height: int) -> PdfRenderResult:
        return PdfRenderResult(status="ok", data=png, mime="png", width=width, height=height)

    monkeypatch.setattr(media_parse_module, "probe_pdf_isolated", fake_probe)
    monkeypatch.setattr(media_parse_module, "render_pdf_page_isolated", fake_render)
    view = PdfReaderView(_tr)
    view.resize(640, 480)
    view.show()
    try:
        view.open_path(tmp_path / "cache.pdf")
        _wait(qapp, lambda: view.rendered_pages >= 1)
        _wait(qapp, lambda: view.cache_snapshot()["count"] >= 1)
        first_bytes = view.cache_snapshot()["bytes"]
        assert first_bytes > 0
        monkeypatch.setattr(pdf_reader_view, "CACHE_BYTE_LIMIT", first_bytes * 2 + first_bytes // 2)
        for page in (10, 20, 30, 40, 50, 5):
            view.go_to_page(page)
            qapp.processEvents()
            snapshot = view.cache_snapshot()
            assert snapshot["bytes"] <= pdf_reader_view.CACHE_BYTE_LIMIT
            assert snapshot["count"] >= 1
        assert view.cached_pages()
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_pdf_probe_caches_non_encrypted_issue_classification(qapp, tmp_path: Path) -> None:
    clear_pdf_cache()
    try:
        directory = tmp_path / "not-a-file"
        directory.mkdir()
        first = probe_pdf(directory)
        second = probe_pdf(directory)
        assert first == {"status": "error", "error_code": "unreadable"}
        assert second == first
        missing = tmp_path / "missing.pdf"
        first_missing = probe_pdf(missing)
        second_missing = probe_pdf(missing)
        assert first_missing == {"status": "error", "error_code": "not_found"}
        assert second_missing == first_missing
    finally:
        clear_pdf_cache()


def test_worker_pdf_pages_cover_in_process_handlers(qapp, tmp_path: Path) -> None:
    pdf = _write_pdf(tmp_path / "handlers.pdf", pages=2)
    png = tmp_path / "image.png"
    Image.new("RGB", (32, 24), (30, 80, 150)).save(png)
    text_file = tmp_path / "book.txt"
    text_file.write_text("Chapter one\n\nhello in process\n", encoding="utf-8")
    nfo = tmp_path / "movie.nfo"
    nfo.write_text("<movie><title>In Process</title><plot>Plot</plot></movie>", encoding="utf-8")
    comic_info = tmp_path / "ComicInfo.xml"
    comic_info.write_text(
        "<ComicInfo><Title>Issue</Title><Series>Series</Series></ComicInfo>", encoding="utf-8"
    )
    lrc = tmp_path / "song.lrc"
    lrc.write_text("[ti:Song]\n[00:01.00]line\n", encoding="utf-8")
    comic = _write_comic(tmp_path / "book.cbz")

    assert handle_request("ping", {})["pong"] is True
    assert handle_request("cancel", {})["cancelled"] is True
    assert isinstance(handle_request("load_book", {"path": str(text_file)}), BinaryResult)
    extracted = handle_request("extract_source", {"path": str(text_file), "kind": "txt"})
    assert isinstance(extracted, BinaryResult) and b"in process" in extracted.binary
    comic_result = handle_request("read_comic_page", {"path": str(comic), "page": "page-1.png"})
    assert isinstance(comic_result, BinaryResult) and comic_result.binary.startswith(b"\x89PNG")
    thumb = handle_request("render_thumbnail", {"path": str(png)})
    assert isinstance(thumb, BinaryResult) and thumb.result["mime"] == "jpeg"
    decoded = handle_request("decode_image", {"path": str(png), "max_side": 16})
    assert isinstance(decoded, BinaryResult) and decoded.result["mime"] == "png"
    hashed = handle_request("image_dhash", {"path": str(png)})
    assert isinstance(hashed, dict) and hashed["width"] == 32 and hashed["height"] == 24
    cover = handle_request("normalize_cover", {"path": str(png), "max_side": 16})
    assert isinstance(cover, BinaryResult) and cover.result["mime"] == "jpeg"
    icon = handle_request("bookmark_icon", {"path": str(png), "size": 16})
    assert isinstance(icon, BinaryResult) and icon.result["mime"] == "png"
    for kind, path in (("nfo_file", nfo), ("comicinfo_file", comic_info), ("lrc_file", lrc)):
        parsed = handle_request("parse_local_media", {"path": str(path), "kind": kind})
        assert isinstance(parsed, dict) and parsed["candidate"] is not None
    lrc_rows = handle_request("read_lrc", {"path": str(lrc)})
    assert isinstance(lrc_rows, dict) and lrc_rows["lines"][0][1] == "line"
    probed = handle_request(
        "probe_comic_pages", {"path": str(comic), "pages": ["page-1.png", "page-2.png"]}
    )
    assert isinstance(probed, dict) and len(probed["sizes"]) == 2
    scanned = handle_request("scan_pages", {"path": str(comic), "format": "cbz", "limits": {}})
    assert isinstance(scanned, dict)
    probe = handle_request("pdf_probe", {"path": str(pdf)})
    assert isinstance(probe, dict) and probe["status"] == "ok"
    rendered = handle_request(
        "pdf_render_page", {"path": str(pdf), "page": 0, "width": 100, "height": 140}
    )
    assert isinstance(rendered, BinaryResult) and rendered.result["status"] == "ok"
    too_large = handle_request(
        "pdf_render_page", {"path": str(pdf), "page": 0, "width": 4000, "height": 4000}
    )
    assert isinstance(too_large, dict) and too_large["status"] == "too_large"
    with pytest.raises(ValueError):
        handle_request("load_book", {"path": "relative.txt"})
    with pytest.raises(ValueError):
        handle_request("extract_source", {"path": str(text_file), "kind": "unknown"})
    with pytest.raises(LookupError):
        handle_request("unknown", {})

    ok_response = process_request(
        {
            "protocol_version": 2,
            "request_id": 1,
            "op": "pdf_probe",
            "params": {"path": str(pdf)},
        }
    )
    assert ok_response[0]["ok"] is True
    error_response = process_request(
        {
            "protocol_version": 2,
            "request_id": 2,
            "op": "load_book",
            "params": {"path": str(tmp_path / "missing.txt")},
        }
    )
    assert error_response[0]["ok"] is False
    bad_request = process_request({"protocol_version": 2, "request_id": True, "op": "ping"})
    assert bad_request[0]["error"]["code"] == "invalid_request"
    bad_params = process_request(
        {"protocol_version": 2, "request_id": 4, "op": "ping", "params": []}
    )
    assert bad_params[0]["error"]["code"] == "invalid_request"
    bad_op = process_request({"protocol_version": 2, "request_id": 5, "op": "nope", "params": {}})
    assert bad_op[0]["error"]["code"] == "unknown_op"
