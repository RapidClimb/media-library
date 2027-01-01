"""Offscreen UI tests for the reader dialog, saved positions, and toolbar entry."""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from comic_fixtures import write_comic_fixture
from PIL import Image
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog

from media_library.app import bootstrap
from media_library.i18n import load_catalogs
from media_library.reader import (
    ReadingPositions,
    load_book,
    locate_in_book,
    normalize_reading_path,
    text_locator,
)
from media_library.ui import reader_dialog
from media_library.ui.endfield import token_color
from media_library.ui.main_window import MainWindow
from media_library.ui.reader_dialog import ReaderDialog
from media_library.ui.theme import apply_app_style

# --------------------------------------------------------------------- helpers


def _context(tmp_path: Path, name: str = "home"):
    return bootstrap(tmp_path / name, console_log=False)


def _write_pdf(path: Path, pages: int = 3) -> Path:
    from PySide6.QtGui import QPageSize, QPainter, QPdfWriter

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(72)
    painter = QPainter(writer)
    for index in range(pages):
        if index:
            writer.newPage()
        painter.drawText(40, 60, f"PDF page {index + 1}")
    painter.end()
    return path


def _write_encrypted_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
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
    out = BytesIO()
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


def _wait_pdf_ready(dialog: ReaderDialog, qapp, *, timeout: float = 5.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._pdf_ready or dialog._message_kind == "error":
            break
        time.sleep(0.01)
    for _ in range(5):
        qapp.processEvents()


def test_pdf_dialog_navigation_zoom_and_position_roundtrip(qapp, tmp_path: Path) -> None:
    from media_library.ui.pdf_reader_view import PDF_ZOOM_PRESETS

    context = _context(tmp_path, "pdf-dialog-home")
    path = _write_pdf(tmp_path / "manual.pdf", pages=3)
    dialog = _show(ReaderDialog(context, path), qapp)
    _wait_pdf_ready(dialog, qapp)
    try:
        assert dialog.is_pdf is True
        assert dialog.is_comic is False
        assert dialog._stack.currentWidget() is dialog._pdf_view
        assert dialog._text_settings.isVisible() is False
        assert dialog._font_preset_combo.isVisible() is False
        assert dialog._comic_controls.isVisible() is False
        pdf_view = dialog._pdf_view
        assert pdf_view is not None
        assert pdf_view.page_count == 3
        assert pdf_view.current_page == 0
        assert pdf_view._page_label.text() == "1 / 3"
        assert pdf_view.zoom_key == "fit_page"
        assert pdf_view.fit_mode == "fit_page"
        assert [
            pdf_view._zoom_combo.itemData(i) for i in range(pdf_view._zoom_combo.count())
        ] == list(PDF_ZOOM_PRESETS)
        assert pdf_view._zoom_combo.itemText(0) == "适合整页"
        assert pdf_view._prev_button.isEnabled() is False
        assert pdf_view._next_button.isEnabled() is True
        import time

        deadline = time.monotonic() + 10.0
        while pdf_view.rendered_pages < 1 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert pdf_view.rendered_pages >= 1

        pdf_view._next_button.click()
        qapp.processEvents()
        assert pdf_view.current_page == 1
        assert pdf_view._page_label.text() == "2 / 3"
        assert round(dialog.progress_percent) == 67

        QTest.keyClick(dialog, Qt.Key.Key_End)
        qapp.processEvents()
        assert pdf_view.current_page == 2
        assert pdf_view._next_button.isEnabled() is False
        QTest.keyClick(dialog, Qt.Key.Key_Home)
        qapp.processEvents()
        assert pdf_view.current_page == 0

        index = pdf_view._zoom_combo.findData("125")
        pdf_view._zoom_combo.setCurrentIndex(index)
        qapp.processEvents()
        assert pdf_view.zoom_key == "125"
        assert pdf_view.fit_mode is None
        assert abs(pdf_view.zoom_factor - 1.25) < 0.01
        pdf_view.set_zoom_preset("fit_width")
        qapp.processEvents()
        assert pdf_view.fit_mode == "fit_width"

        pdf_view.go_to_page(1)
        qapp.processEvents()
        scrollbar = pdf_view.scroll_area.verticalScrollBar()
        if scrollbar.maximum() > 0:
            scrollbar.setValue(scrollbar.maximum() // 2)
            qapp.processEvents()
        saved_page = pdf_view.current_page
        saved_ratio = pdf_view.scroll_ratio
    finally:
        _dispose(dialog, qapp)

    locator = _saved_locator(context, path)
    assert locator["kind"] == "pdf"
    assert locator["page"] == saved_page
    assert locator["ratio"] == saved_ratio

    reopened = _show(ReaderDialog(context, path), qapp)
    _wait_pdf_ready(reopened, qapp)
    try:
        assert reopened._pdf_ready is True
        assert reopened._pdf_view is not None
        assert reopened._pdf_view.current_page == saved_page
        if saved_ratio > 0:
            assert abs(reopened._pdf_view.scroll_ratio - saved_ratio) < 0.15
    finally:
        _dispose(reopened, qapp)


def test_pdf_dialog_corrupt_and_encrypted_error_states(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "pdf-error-home")
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 this is not a real document")
    dialog = _show(ReaderDialog(context, broken), qapp)
    _wait_pdf_ready(dialog, qapp)
    try:
        assert dialog._message_kind == "error"
        assert dialog._stack.currentWidget() is dialog._message_label
        assert "损坏" in dialog._message_label.text()
        assert _saved(context, broken) is None
    finally:
        _dispose(dialog, qapp)

    encrypted = _write_encrypted_pdf(tmp_path / "encrypted.pdf")
    dialog = _show(ReaderDialog(context, encrypted), qapp)
    _wait_pdf_ready(dialog, qapp)
    try:
        pdf_view = dialog._pdf_view
        assert pdf_view is not None
        assert dialog._message_kind == "error"
        assert "已加密" in dialog._message_label.text()
        assert pdf_view.error_text == "PDF 已加密，无法打开"
    finally:
        _dispose(dialog, qapp)


def test_reader_open_is_async_and_discards_late_result_after_close(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import threading
    import time

    import media_library.media_parse as media_parse_module
    from media_library.ui.features.common.decode_runtime import active_decode_threads

    gate = threading.Event()
    entered = threading.Event()
    threads: list[bool] = []
    main_thread = threading.current_thread()
    real_load = media_parse_module.load_book_isolated

    def blocked_load(path: Path):
        entered.set()
        threads.append(threading.current_thread() is main_thread)
        gate.wait(5.0)
        return real_load(path)

    monkeypatch.setattr(media_parse_module, "load_book_isolated", blocked_load)
    context = _context(tmp_path, "reader-load-async-home")
    path = _write_txt(tmp_path / "异步载入.txt")

    started = time.monotonic()
    dialog = ReaderDialog(context, path)
    dialog.resize(1000, 760)
    dialog.show()
    qapp.processEvents()
    try:
        assert time.monotonic() - started < 2.0
        assert dialog.is_loading is True
        assert dialog.view_state().state == "loading"
        deadline = time.monotonic() + 3.0
        while not entered.is_set() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert entered.is_set()
        assert threads == [False]
        assert dialog.is_loading is True
        assert dialog.content is None

        # Closing while the worker load is still running must not block.
        close_started = time.monotonic()
        dialog.close()
        qapp.processEvents()
        assert time.monotonic() - close_started < 0.5
        assert dialog.cleanup_done is True
        gate.set()
        deadline = time.monotonic() + 5.0
        while active_decode_threads("reader-load") and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        # The late result is discarded: the closed dialog stays empty.
        assert dialog.content is None
        assert dialog.error is None
    finally:
        gate.set()
        dialog.deleteLater()
        qapp.processEvents()


def test_reader_open_completes_in_worker_thread_and_shows_ready_state(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import threading

    import media_library.media_parse as media_parse_module

    threads: list[bool] = []
    main_thread = threading.current_thread()
    real_load = media_parse_module.load_book_isolated

    def checked_load(path: Path):
        threads.append(threading.current_thread() is main_thread)
        return real_load(path)

    monkeypatch.setattr(media_parse_module, "load_book_isolated", checked_load)
    context = _context(tmp_path, "reader-load-ready-home")
    path = _write_txt(tmp_path / "后台载入.txt")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert threads == [False]
        assert dialog.is_loading is False
        assert dialog.error is None
        assert dialog.content is not None
        state = dialog.view_state()
        assert state.state == "ready"
        assert "后台载入" in state.title
    finally:
        _dispose(dialog, qapp)


def _write_txt(path: Path, lines: int = 300, *, encoding: str = "utf-8-sig") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(f"第 {index:03d} 行：这是一段用于滚动测试的正文。" for index in range(lines))
    path.write_bytes(text.encode(encoding))
    return path


def _image_bytes(color: tuple[int, int, int], size: tuple[int, int] = (800, 1200)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _write_cbz(path: Path, pages: dict[str, bytes] | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = pages or {
        "page1.png": _image_bytes((200, 30, 30)),
        "page2.png": _image_bytes((30, 200, 30)),
        "page10.png": _image_bytes((30, 30, 200)),
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in data.items():
            archive.writestr(name, payload)
    return path


def _library_comic(
    context,
    home: Path,
    folder: str,
    filename: str = "book.cbz",
    pages: dict[str, bytes] | None = None,
):
    """Write a CBZ inside a library folder item and return (item, path, relative)."""
    path = _write_cbz(home / "图片" / folder / filename, pages)
    context.library.scan(["images"])
    item = next(entry for entry in context.library.list_items("images") if entry.name == folder)
    return item, path, filename


_EPUB_PARAGRAPHS = 40

_CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def _write_docx(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>第一章</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>第一段正文。</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>第二章</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>第二段正文。</w:t></w:r></w:p>"
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)
    return path


def test_docx_dialog_shows_chapters_toc_and_restores_position(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "docx-dialog-home")
    path = _write_docx(tmp_path / "docx-book.docx")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.windowTitle() == "docx-book / 阅读器"
        assert dialog._stack.currentWidget() is dialog._text_page
        assert dialog._text_settings.isVisible() is True
        assert dialog._font_preset_combo.isVisible() is True
        assert dialog._chapter_counter_label.text() == "第 1 / 2 章"
        assert dialog._chapter_title_label.text() == "第一章"
        assert "第一段正文。" in dialog._text_edit.toPlainText()
        assert dialog._toc_button.isVisible() is True
        dialog._chapter_next_button.click()
        qapp.processEvents()
        assert dialog.chapter_index == 1
        assert dialog._chapter_title_label.text() == "第二章"
        assert "第二段正文。" in dialog._text_edit.toPlainText()
    finally:
        _dispose(dialog, qapp)
    assert _saved_locator(context, path) == {"kind": "text", "chapter": 1, "char": 0}

    reopened = _show(ReaderDialog(context, path), qapp)
    try:
        assert reopened.chapter_index == 1
        assert reopened._chapter_title_label.text() == "第二章"
    finally:
        _dispose(reopened, qapp)


def _write_epub(path: Path, *, title: str = "合成之书") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{title}</dc:title>
  </metadata>
  <manifest>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="ch1"/><itemref idref="ch2"/></spine>
</package>
"""
    chapter1 = (
        "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>第一章</h1>"
        + "".join(f"<p>第一章第 {n} 段内容。</p>" for n in range(1, _EPUB_PARAGRAPHS))
        + "</body></html>"
    )
    chapter2 = (
        "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>第二章</h1>"
        + "".join(f"<p>第二章第 {n} 段内容。</p>" for n in range(1, _EPUB_PARAGRAPHS))
        + "</body></html>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", _CONTAINER)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/chapter1.xhtml", chapter1)
        archive.writestr("OEBPS/chapter2.xhtml", chapter2)
    return path


def _write_epub_with_toc(path: Path, *, title: str = "目录之书") -> Path:
    """EPUB 3 with an explicit nav document (two top-level entries)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{title}</dc:title>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="ch1"/><itemref idref="ch2"/></spine>
</package>
"""
    nav = (
        "<html xmlns='http://www.w3.org/1999/xhtml' xmlns:epub='http://www.idpf.org/2007/ops'>"
        "<body><nav epub:type='toc'><ol>"
        "<li><a href='chapter1.xhtml'>第一章 起点</a></li>"
        "<li><a href='chapter2.xhtml'>第二章 终点</a></li>"
        "</ol></nav></body></html>"
    )
    chapter1 = (
        "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>第一章</h1>"
        + "".join(f"<p>第一章第 {n} 段内容。</p>" for n in range(1, _EPUB_PARAGRAPHS))
        + "</body></html>"
    )
    chapter2 = (
        "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>第二章</h1>"
        + "".join(f"<p>第二章第 {n} 段内容。</p>" for n in range(1, _EPUB_PARAGRAPHS))
        + "</body></html>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", _CONTAINER)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/nav.xhtml", nav)
        archive.writestr("OEBPS/chapter1.xhtml", chapter1)
        archive.writestr("OEBPS/chapter2.xhtml", chapter2)
    return path


def _wait_reader_loaded(dialog: ReaderDialog, qapp, *, timeout: float = 20.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while dialog.is_loading and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.004)
    qapp.processEvents()
    assert dialog.is_loading is False, "reader dialog did not finish loading"


def _show(dialog: ReaderDialog, qapp, *, width: int = 1040, height: int = 780) -> ReaderDialog:
    dialog.resize(width, height)
    dialog.show()
    qapp.processEvents()
    _wait_reader_loaded(dialog, qapp)
    qapp.processEvents()
    return dialog


def _dispose(dialog: ReaderDialog, qapp) -> None:
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def _wait_comic_loaded(dialog: ReaderDialog, qapp, *, timeout: float = 20.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    last_size: tuple[int, int] | None = None
    stable = 0
    while time.monotonic() < deadline:
        qapp.processEvents()
        ready = (
            dialog._comic_page_token is None
            and dialog._comic_scale_token is None
            and dialog._comic_scale_target is None
            and (
                dialog._page_pixmap is not None
                or dialog._page_load_error is not None
                or dialog._message_kind == "error"
            )
        )
        if ready and dialog.is_comic:
            size = (dialog._page_label.width(), dialog._page_label.height())
            if size == last_size:
                stable += 1
                if stable >= 3:
                    return
            else:
                last_size = size
                stable = 0
        elif ready:
            for _ in range(4):
                qapp.processEvents()
            if dialog._comic_page_token is None and dialog._comic_scale_token is None:
                return
        time.sleep(0.004)
    raise AssertionError("comic page did not finish decoding")


def _wait_webtoon_page(dialog: ReaderDialog, qapp, index: int, *, timeout: float = 20.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if (
            dialog._comic_webtoon_layout_ready
            and index in dialog._comic_webtoon_view.loaded_indices()
            and index not in dialog._comic_webtoon_pending
        ):
            for _ in range(3):
                qapp.processEvents()
            return
        time.sleep(0.004)
    raise AssertionError(f"webtoon page {index} did not finish decoding")


def _wait_webtoon_ready(dialog: ReaderDialog, qapp, *, timeout: float = 20.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._comic_webtoon_layout_ready and dialog._comic_webtoon_page_sizes:
            for _ in range(3):
                qapp.processEvents()
            return
        time.sleep(0.004)
    raise AssertionError("webtoon layout did not become ready")


def _saved(context, path: Path):
    return ReadingPositions(context.database).get(path)


def _saved_locator(context, path: Path) -> dict:
    position = _saved(context, path)
    assert position is not None
    data = json.loads(position.locator)
    assert isinstance(data, dict)
    return data


def _profiles(context) -> list[tuple[int | None, str | None, dict]]:
    """Sparse reader profile rows (N-03) in insertion order."""
    with context.database.connection() as connection:
        rows = connection.execute(
            "SELECT item_id, series_key, profile_json FROM reader_profiles ORDER BY id"
        ).fetchall()
    return [(row["item_id"], row["series_key"], json.loads(row["profile_json"])) for row in rows]


# --------------------------------------------------------------------- TXT


def test_txt_dialog_shows_title_text_and_restores_scroll_position(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_txt(tmp_path / "长篇.txt")
    expected_text = path.read_text(encoding="utf-8-sig")

    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._title_label.text() == "长篇"
        assert dialog.windowTitle() == "长篇 / 阅读器"
        assert dialog._stack.currentWidget() is dialog._text_page
        assert dialog._text_edit.isReadOnly() is True
        assert dialog._text_edit.toPlainText() == expected_text
        assert dialog._text_controls.isVisible() is True
        # A single-chapter TXT hides chapter navigation but keeps font controls.
        assert dialog._chapter_prev_button.isVisible() is False
        assert dialog._chapter_counter_label.isVisible() is False
        assert dialog._chapter_next_button.isVisible() is False
        assert dialog._font_smaller_button.isVisible() is True
        assert dialog._font_larger_button.isVisible() is True
        assert dialog._comic_controls.isVisible() is False
        assert dialog.error is None

        bar = dialog._text_edit.verticalScrollBar()
        assert bar.maximum() > 120
        bar.setValue(120)
        qapp.processEvents()
        top_char = dialog._text_edit.cursorForPosition(QPoint(0, 0)).position()
        assert top_char > 0

        dialog.close()
        qapp.processEvents()
        saved = _saved(context, path)
        assert saved is not None
        locator = json.loads(saved.locator)
        assert locator == {"kind": "text", "chapter": 0, "char": top_char}
        assert saved.percent == pytest.approx(top_char / len(expected_text) * 100.0, abs=0.01)
    finally:
        dialog.deleteLater()
        qapp.processEvents()

    restored = _show(ReaderDialog(context, path), qapp)
    try:
        bar = restored._text_edit.verticalScrollBar()
        assert bar.value() > 0
        assert bar.value() == restored._text_edit.document().findBlock(top_char).blockNumber()
        assert restored._text_edit.toPlainText() == expected_text
        assert restored._pending_text_char is None
    finally:
        _dispose(restored, qapp)


def test_text_dialog_ignores_malformed_locator_and_clamps_values(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_txt(tmp_path / "书.txt", lines=120)
    store = ReadingPositions(context.database)

    store.save(path, "not json at all", 10.0)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.error is None
        assert dialog._text_edit.toPlainText().startswith("第 000 行")
        assert dialog._text_edit.verticalScrollBar().value() == 0
    finally:
        _dispose(dialog, qapp)

    store.save(path, text_locator(9, 999999), 99.0)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.error is None
        assert dialog.chapter_index == 0
        # Offsets past the end are clamped to the document end.
        text = dialog._text_edit.toPlainText()
        last_block = dialog._text_edit.document().findBlock(len(text)).blockNumber()
        bar = dialog._text_edit.verticalScrollBar()
        assert bar.maximum() > 0
        assert bar.value() == min(last_block, bar.maximum())
        assert bar.value() > 0
    finally:
        _dispose(dialog, qapp)


def test_font_size_buttons_change_font_and_clamp(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_txt(tmp_path / "字体.txt", lines=30)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        edit = dialog._text_edit
        assert edit.font().pixelSize() == ReaderDialog.DEFAULT_FONT_SIZE
        assert dialog._font_smaller_button.isEnabled() is True
        assert dialog._font_larger_button.isEnabled() is True
        assert dialog._font_smaller_button.toolTip() == "缩小字号"
        assert dialog._font_larger_button.toolTip() == "增大字号"

        dialog._font_larger_button.click()
        qapp.processEvents()
        assert edit.font().pixelSize() == ReaderDialog.DEFAULT_FONT_SIZE + ReaderDialog.FONT_STEP
        dialog._font_smaller_button.click()
        qapp.processEvents()
        assert edit.font().pixelSize() == ReaderDialog.DEFAULT_FONT_SIZE

        while dialog._font_larger_button.isEnabled():
            dialog._font_larger_button.click()
            qapp.processEvents()
        assert edit.font().pixelSize() == ReaderDialog.MAX_FONT_SIZE
        assert dialog._font_larger_button.isEnabled() is False
        dialog._change_font(10)
        assert edit.font().pixelSize() == ReaderDialog.MAX_FONT_SIZE

        while dialog._font_smaller_button.isEnabled():
            dialog._font_smaller_button.click()
            qapp.processEvents()
        assert edit.font().pixelSize() == ReaderDialog.MIN_FONT_SIZE
        assert dialog._font_smaller_button.isEnabled() is False
        dialog._change_font(-10)
        assert edit.font().pixelSize() == ReaderDialog.MIN_FONT_SIZE
        # The dialog text stays intact after resizing fonts.
        assert edit.toPlainText().startswith("第 000 行")
    finally:
        _dispose(dialog, qapp)


# --------------------------------------------------------------------- EPUB


def test_font_size_preset_combo_syncs_with_buttons_and_persists(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "font-preset-home")
    path = _write_txt(tmp_path / "font-preset.txt", lines=180)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        combo = dialog._font_preset_combo
        assert dialog._text_settings.isVisible() is True
        assert combo.isVisible() is True
        assert [combo.itemData(i) for i in range(combo.count())] == list(ReaderDialog.FONT_PRESETS)
        assert combo.currentData() == ReaderDialog.DEFAULT_FONT_SIZE == 17
        assert combo.itemText(combo.currentIndex()) == "17 px"
        assert combo.accessibleName() == "正文字号 17 px"

        scrollbar = dialog._text_edit.verticalScrollBar()
        scrollbar.setValue(min(20, scrollbar.maximum()))
        qapp.processEvents()
        character_before = dialog._current_text_char()

        combo.setCurrentIndex(combo.findData(24))
        qapp.processEvents()
        assert dialog.font_size == 24
        assert dialog._text_edit.font().pixelSize() == 24
        assert context.settings.reader_font_size == 24
        assert dialog.line_height_percent == 185
        assert dialog.measure_width == 640
        assert dialog._current_text_char() == character_before
        expected_measure = round(ReaderDialog.MEASURE_WIDTH * 24 / ReaderDialog.DEFAULT_FONT_SIZE)
        assert (
            dialog._text_column.maximumWidth()
            == expected_measure + 2 * ReaderDialog.MEASURE_PADDING
        )

        dialog._font_larger_button.click()
        qapp.processEvents()
        assert dialog.font_size == 26
        assert combo.currentData() == 26
        assert combo.itemText(combo.currentIndex()) == "26 px"
        assert combo.accessibleName() == "正文字号 26 px"
        assert 26 not in ReaderDialog.FONT_PRESETS

        for _ in range(10):
            if not dialog._font_larger_button.isEnabled():
                break
            dialog._font_larger_button.click()
            qapp.processEvents()
        assert dialog.font_size == ReaderDialog.MAX_FONT_SIZE == 36
        assert dialog._font_larger_button.isEnabled() is False
        assert combo.currentData() == 36
        for _ in range(20):
            if not dialog._font_smaller_button.isEnabled():
                break
            dialog._font_smaller_button.click()
            qapp.processEvents()
        assert dialog.font_size == ReaderDialog.MIN_FONT_SIZE == 11
        assert dialog._font_smaller_button.isEnabled() is False
        assert combo.currentData() == 11

        combo.setCurrentIndex(combo.findData(20))
        qapp.processEvents()
        assert dialog.font_size == 20
        assert context.settings.reader_font_size == 20
    finally:
        _dispose(dialog, qapp)

    reopened = _show(ReaderDialog(context, path), qapp)
    try:
        combo = reopened._font_preset_combo
        assert reopened.font_size == 20
        assert combo.currentData() == 20
        assert combo.accessibleName() == "正文字号 20 px"
    finally:
        _dispose(reopened, qapp)


def test_font_preset_header_fits_at_minimum_size_in_three_languages(qapp, tmp_path: Path) -> None:
    from ui_layout_audit import audit_layout, format_findings

    for language in ("zh_CN", "en", "ja"):
        context = _context(tmp_path, f"font-preset-audit-{language}")
        context.translator.set_language(language)
        path = _write_txt(tmp_path / f"font-preset-{language}.txt", lines=20)
        dialog = _show(ReaderDialog(context, path), qapp, width=880, height=620)
        try:
            findings = audit_layout(dialog)
            assert findings == [], format_findings(f"Reader header [{language}]", findings)
            assert dialog._font_preset_combo.isVisible() is True
            assert dialog._font_preset_combo.currentData() == 17
        finally:
            _dispose(dialog, qapp)


def test_font_preset_combo_is_hidden_for_comics(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "font-preset-comic-home")
    path = _write_cbz(tmp_path / "comic.cbz")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._text_settings.isVisible() is False
        assert dialog._font_preset_combo.isVisible() is False
    finally:
        _dispose(dialog, qapp)


def test_epub_dialog_shows_chapters_switches_and_remembers_position(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_epub(tmp_path / "合成之书.epub")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._title_label.text() == "合成之书"
        assert dialog.windowTitle() == "合成之书 / 阅读器"
        assert dialog.chapter_index == 0
        assert dialog._stack.currentWidget() is dialog._text_page
        assert dialog._chapter_prev_button.isVisible() is True
        assert dialog._chapter_next_button.isVisible() is True
        assert dialog._chapter_counter_label.text() == "第 1 / 2 章"
        assert dialog._chapter_title_label.text() == "第一章"
        assert dialog._chapter_title_label.isVisible() is True
        assert "第一章第 1 段内容。" in dialog._text_edit.toPlainText()
        assert "第二章" not in dialog._text_edit.toPlainText()
        assert dialog._chapter_prev_button.isEnabled() is False
        assert dialog._chapter_next_button.isEnabled() is True

        dialog._chapter_next_button.click()
        qapp.processEvents()
        assert dialog.chapter_index == 1
        assert dialog._chapter_counter_label.text() == "第 2 / 2 章"
        assert dialog._chapter_title_label.text() == "第二章"
        assert "第二章第 1 段内容。" in dialog._text_edit.toPlainText()
        assert "第一章" not in dialog._text_edit.toPlainText()
        assert dialog._chapter_prev_button.isEnabled() is True
        assert dialog._chapter_next_button.isEnabled() is False
        assert dialog._text_edit.verticalScrollBar().value() == 0

        # At the last chapter, next is a no-op.
        dialog._chapter_next_button.click()
        qapp.processEvents()
        assert dialog.chapter_index == 1
        locator = _saved_locator(context, path)
        assert locator == {"kind": "text", "chapter": 1, "char": 0}

        # Scroll inside the second chapter; closing must save that chapter and offset.
        bar = dialog._text_edit.verticalScrollBar()
        assert bar.maximum() > 3
        bar.setValue(3)
        qapp.processEvents()
        top_char = dialog._text_edit.cursorForPosition(QPoint(0, 0)).position()
        dialog.close()
        qapp.processEvents()
        saved = _saved(context, path)
        assert saved is not None
        assert json.loads(saved.locator) == {"kind": "text", "chapter": 1, "char": top_char}
        first_len = len(
            "第一章"
            + "\n\n"
            + "\n\n".join(f"第一章第 {n} 段内容。" for n in range(1, _EPUB_PARAGRAPHS))
        )
        second_len = len(
            "第二章"
            + "\n\n"
            + "\n\n".join(f"第二章第 {n} 段内容。" for n in range(1, _EPUB_PARAGRAPHS))
        )
        assert saved.percent == pytest.approx(
            (first_len + top_char) / (first_len + second_len) * 100
        )
    finally:
        dialog.deleteLater()
        qapp.processEvents()

    restored = _show(ReaderDialog(context, path), qapp)
    try:
        assert restored.chapter_index == 1
        assert restored._chapter_title_label.text() == "第二章"
        assert restored._chapter_counter_label.text() == "第 2 / 2 章"
        bar = restored._text_edit.verticalScrollBar()
        assert bar.value() == restored._text_edit.document().findBlock(top_char).blockNumber()
        assert bar.value() > 0

        restored._chapter_prev_button.click()
        qapp.processEvents()
        assert restored.chapter_index == 0
        assert restored._chapter_prev_button.isEnabled() is False
        assert _saved_locator(context, restored.path) == {"kind": "text", "chapter": 0, "char": 0}
        restored._chapter_prev_button.click()
        qapp.processEvents()
        assert restored.chapter_index == 0
        assert restored._text_edit.toPlainText().startswith("第一章")
        assert restored._text_edit.verticalScrollBar().value() == 0
    finally:
        _dispose(restored, qapp)


def test_epub_dialog_clamps_out_of_range_saved_chapter(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_epub(tmp_path / "range.epub")
    ReadingPositions(context.database).save(path, text_locator(99, 10), 100.0)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.error is None
        assert dialog.chapter_index == 1
        assert dialog._chapter_title_label.text() == "第二章"
        assert dialog._chapter_next_button.isEnabled() is False
    finally:
        _dispose(dialog, qapp)


# --------------------------------------------------------------------- CBZ


def test_comic_dialog_navigation_keyboard_fit_and_restore(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_cbz(tmp_path / "漫画.cbz")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        _wait_comic_loaded(dialog, qapp)
        assert dialog._title_label.text() == "漫画"
        assert dialog.windowTitle() == "漫画 / 阅读器"
        assert dialog._stack.currentWidget() is dialog._comic_page
        assert dialog._comic_controls.isVisible() is True
        assert dialog._comic_hint_label.text() == "← / → 翻页 / Esc 关闭"
        assert dialog._text_controls.isVisible() is False
        # Natural sorting: page1, page2, page10.
        assert list(dialog.content.pages) == ["page1.png", "page2.png", "page10.png"]
        assert dialog.page_index == 0
        assert dialog._page_counter_label.text() == "1 / 3"
        assert dialog._prev_page_button.isEnabled() is False
        assert dialog._next_page_button.isEnabled() is True
        assert dialog._page_load_error is None
        pixmap = dialog._page_label.pixmap()
        assert pixmap is not None and not pixmap.isNull()
        # The page is scaled to fit the view while keeping its 2:3 aspect ratio.
        assert pixmap.width() <= dialog._page_label.width()
        assert pixmap.height() <= dialog._page_label.height()
        assert pixmap.width() / pixmap.height() == pytest.approx(800 / 1200, abs=0.01)
        assert dialog._page_pixmap.width() == 800

        # Right arrow / PageDown go forward and persist after each turn.
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 1
        assert dialog._page_counter_label.text() == "2 / 3"
        assert dialog._prev_page_button.isEnabled() is True
        assert _saved_locator(context, path) == {"kind": "comic", "index": 1}
        assert _saved(context, path).percent == pytest.approx(200 / 3)

        dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 2
        assert dialog._page_counter_label.text() == "3 / 3"
        assert dialog._next_page_button.isEnabled() is False
        assert _saved_locator(context, path) == {"kind": "comic", "index": 2}
        assert _saved(context, path).percent == pytest.approx(100.0)

        # Past the final page nothing changes.
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        dialog._go_page(1)
        assert dialog.page_index == 2
        assert dialog._page_counter_label.text() == "3 / 3"

        QTest.keyClick(dialog, Qt.Key.Key_Left)
        qapp.processEvents()
        assert dialog.page_index == 1
        assert dialog._page_counter_label.text() == "2 / 3"
        QTest.keyClick(dialog, Qt.Key.Key_Home)
        qapp.processEvents()
        assert dialog.page_index == 0
        QTest.keyClick(dialog, Qt.Key.Key_Left)
        qapp.processEvents()
        assert dialog.page_index == 0
        assert dialog._prev_page_button.isEnabled() is False
        QTest.keyClick(dialog, Qt.Key.Key_End)
        qapp.processEvents()
        assert dialog.page_index == 2

        # Resizing rescales from the original pixmap to the new view.
        before = dialog._page_label.pixmap().size()
        dialog.resize(1280, 960)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        after = dialog._page_label.pixmap().size()
        assert after.width() >= before.width()
        assert after.width() <= dialog._page_label.width()
        assert after.height() <= dialog._page_label.height()

        dialog._go_page_to(1)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        dialog.close()
        qapp.processEvents()
        assert _saved_locator(context, path) == {"kind": "comic", "index": 1}
    finally:
        dialog.deleteLater()
        qapp.processEvents()

    restored = _show(ReaderDialog(context, path), qapp)
    try:
        _wait_comic_loaded(restored, qapp)
        assert restored.page_index == 1
        assert restored._page_counter_label.text() == "2 / 3"
        assert restored._page_label.pixmap() is not None
        assert restored._page_load_error is None
    finally:
        _dispose(restored, qapp)


def test_comic_bad_page_shows_error_state_but_navigation_continues(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_cbz(
        tmp_path / "坏页.cbz",
        {
            "1.png": _image_bytes((200, 30, 30)),
            "2.png": b"this is not an image",
            "3.png": _image_bytes((30, 30, 200)),
        },
    )
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 0
        assert dialog._page_load_error is None
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 1
        assert dialog._page_load_error is not None
        assert dialog._page_pixmap is None
        assert dialog._page_label.text() == "无法显示这一页：2.png"
        assert dialog._page_label.pixmap().isNull()
        assert dialog._next_page_button.isEnabled() is True
        assert dialog._prev_page_button.isEnabled() is True
        assert _saved_locator(context, path) == {"kind": "comic", "index": 1}

        dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 2
        assert dialog._page_load_error is None
        assert dialog._page_label.text() == ""
        assert dialog._page_label.pixmap().isNull() is False

        dialog._prev_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 1
        assert dialog._page_label.text() == "无法显示这一页：2.png"
    finally:
        _dispose(dialog, qapp)


# --------------------------------------------------------------------- G4 comic immersive


def test_comic_immersive_and_standard_layout_ratios_toggle_and_persist(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path, "comic-immersive-home")
    home = tmp_path / "comic-immersive-home"
    item, path, relative = _library_comic(context, home, "沉浸漫画", "沉浸漫画.cbz")
    dialog = ReaderDialog(context, path, item_id=item.id, relative_path=relative)
    dialog.resize(1100, 800)
    dialog.show()
    qapp.processEvents()
    _wait_comic_loaded(dialog, qapp)
    try:
        assert dialog.is_comic is True
        assert dialog._comic_immersive is True
        assert dialog._immersive_button.isChecked() is True
        assert dialog._comic_controls.isVisible() is True
        assert dialog._header_widget.isVisible() is True
        assert dialog._header_widget.overlay is True
        assert dialog._comic_controls.overlay is True
        assert dialog._root_layout.contentsMargins().left() == 8
        assert dialog._root_layout.indexOf(dialog._header_widget) == -1
        assert dialog._root_layout.indexOf(dialog._comic_controls) == -1
        immersive_ratio = dialog._page_label.height() / dialog.height()
        assert immersive_ratio >= 0.95
        pixmap = dialog._page_label.pixmap()
        assert pixmap.width() <= dialog._page_label.width()
        assert pixmap.height() <= dialog._page_label.height()
        assert pixmap.width() / pixmap.height() == pytest.approx(800 / 1200, abs=0.01)

        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 1
        progress_before = dialog._comic_progress_label.text()

        dialog._immersive_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_immersive is False
        assert dialog._immersive_button.isChecked() is False
        assert dialog._root_layout.indexOf(dialog._header_widget) != -1
        assert dialog._root_layout.indexOf(dialog._comic_controls) != -1
        assert dialog._header_widget.overlay is False
        assert dialog._comic_hint_label.isVisible() is True
        assert dialog.page_index == 1
        assert dialog._comic_progress_label.text() == progress_before
        standard_ratio = dialog._page_label.height() / dialog.height()
        assert standard_ratio >= 0.85
        assert standard_ratio < immersive_ratio
        pixmap = dialog._page_label.pixmap()
        assert pixmap.width() <= dialog._page_label.width()
        assert pixmap.height() <= dialog._page_label.height()
        assert pixmap.width() / pixmap.height() == pytest.approx(800 / 1200, abs=0.01)
        # N-03: a library item remembers the change in the series layer only.
        assert context.settings_store.load().reader_comic_immersive is True
        assert _profiles(context) == [(None, "沉浸漫画", {"immersive": False})]
    finally:
        _dispose(dialog, qapp)

    reopened = ReaderDialog(context, path, item_id=item.id, relative_path=relative)
    reopened.resize(1100, 800)
    reopened.show()
    qapp.processEvents()
    _wait_comic_loaded(reopened, qapp)
    try:
        assert reopened._comic_immersive is False
        assert reopened._immersive_button.isChecked() is False
        assert reopened._root_layout.indexOf(reopened._header_widget) != -1
        assert reopened.page_index == 1
        reopened._immersive_button.click()
        qapp.processEvents()
        _wait_comic_loaded(reopened, qapp)
        assert reopened._comic_immersive is True
        assert context.settings_store.load().reader_comic_immersive is True
        assert _profiles(context) == [(None, "沉浸漫画", {"immersive": True})]
    finally:
        _dispose(reopened, qapp)


def test_comic_immersive_overlays_autohide_reshow_and_controls_focus(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-overlay-home")
    path = _write_cbz(tmp_path / "覆盖层漫画.cbz")
    dialog = ReaderDialog(context, path)
    dialog.resize(1100, 800)
    dialog.show()
    qapp.processEvents()
    _wait_comic_loaded(dialog, qapp)
    try:
        assert dialog._header_widget.isVisible() is True
        assert dialog._comic_controls.isVisible() is True
        pixmap_before = dialog._page_label.pixmap().size()
        dialog._comic_overlay_timer.setInterval(25)
        dialog._show_comic_overlays()
        QTest.qWait(70)
        qapp.processEvents()
        assert dialog._header_widget.isVisible() is False
        assert dialog._comic_controls.isVisible() is False
        assert dialog._page_label.isVisible() is True
        assert dialog._page_label.pixmap().size() == pixmap_before

        # Hidden overlays do not block clicks on the canvas; a click re-shows them.
        QTest.mouseClick(
            dialog._page_label,
            Qt.MouseButton.LeftButton,
            pos=dialog._page_label.rect().center(),
        )
        qapp.processEvents()
        assert dialog._header_widget.isVisible() is True
        assert dialog._comic_controls.isVisible() is True
        assert dialog.page_index == 0
        assert dialog._page_label.pixmap().size() == pixmap_before

        dialog._comic_overlay_timer.setInterval(5000)
        dialog._show_comic_overlays()
        dialog._immersive_button.setFocus()
        qapp.processEvents()
        assert dialog.focusWidget() is dialog._immersive_button
        assert dialog._immersive_button.isEnabled() is True
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 1
        assert dialog._header_widget.isVisible() is True
        assert dialog._comic_controls.isVisible() is True

        dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog.page_index == 2

        dialog._hide_comic_overlays()
        qapp.processEvents()
        assert dialog._comic_controls.isVisible() is False
        QTest.mouseClick(
            dialog._page_label,
            Qt.MouseButton.LeftButton,
            pos=dialog._page_label.rect().center(),
        )
        qapp.processEvents()
        assert dialog.page_index == 2
        assert dialog._comic_controls.isVisible() is True
    finally:
        _dispose(dialog, qapp)


def test_comic_modes_fit_minimum_size_and_localize_without_overflow(qapp, tmp_path: Path) -> None:
    from ui_layout_audit import audit_layout, format_findings

    for language in ("zh_CN", "en", "ja"):
        context = _context(tmp_path, f"comic-layout-audit-{language}")
        context.translator.set_language(language)
        path = _write_cbz(tmp_path / f"漫画-{language}.cbz")
        dialog = ReaderDialog(context, path)
        dialog.resize(880, 620)
        dialog.show()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        try:
            for immersive in (True, False):
                dialog._immersive_button.setChecked(immersive)
                qapp.processEvents()
                _wait_comic_loaded(dialog, qapp)
                ratio = dialog._page_label.height() / dialog.height()
                assert ratio >= (0.95 if immersive else 0.85), (language, immersive, ratio)
                pixmap = dialog._page_label.pixmap()
                assert pixmap.width() <= dialog._page_label.width()
                assert pixmap.height() <= dialog._page_label.height()
                root = dialog._root
                for bar in (dialog._header_widget, dialog._comic_controls):
                    assert bar.isVisible() is True
                    geom = bar.geometry()
                    assert geom.left() >= 0 and geom.top() >= 0
                    assert geom.right() <= root.width()
                    assert geom.bottom() <= root.height()
                    layout = bar.layout()
                    required = 0
                    spacing = layout.spacing() if layout is not None else 0
                    visible_children = []
                    if layout is not None:
                        for index in range(layout.count()):
                            item = layout.itemAt(index)
                            widget = item.widget() if item is not None else None
                            if widget is not None and widget.isVisible():
                                visible_children.append(widget)
                                child_geom = widget.geometry()
                                assert child_geom.left() >= 0
                                assert child_geom.right() <= bar.width()
                                assert child_geom.top() >= 0
                                assert child_geom.bottom() <= bar.height()
                                required += widget.minimumSizeHint().width()
                        required += max(0, len(visible_children) - 1) * spacing
                    assert required <= bar.width() + 1, (
                        language,
                        immersive,
                        bar.objectName(),
                        required,
                        bar.width(),
                    )
                if not immersive:
                    findings = audit_layout(dialog)
                    assert findings == [], format_findings(f"Comic reader [{language}]", findings)
        finally:
            _dispose(dialog, qapp)


def test_comic_decode_is_async_threaded_and_discards_stale_pages(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import threading
    import time

    import media_library.ui.reader_comic_view as reader_comic_module

    gate = threading.Event()
    calls: list[tuple[str, bool]] = []
    main_thread = threading.current_thread()
    real_read = reader_comic_module.read_comic_page

    def slow_read(path: Path, name: str) -> bytes:
        calls.append((name, threading.current_thread() is main_thread))
        if name == "page1.png" and not gate.is_set():
            gate.wait(2.0)
        return real_read(path, name)

    monkeypatch.setattr(reader_comic_module, "read_comic_page", slow_read)
    context = _context(tmp_path, "comic-async-home")
    path = _write_cbz(
        tmp_path / "异步.cbz",
        {
            "page1.png": _image_bytes((200, 30, 30)),
            "page2.png": _image_bytes((30, 30, 200)),
        },
    )
    dialog = ReaderDialog(context, path)
    dialog.resize(1100, 800)
    started = time.monotonic()
    dialog.show()
    qapp.processEvents()
    try:
        assert time.monotonic() - started < 1.0
        deadline = time.monotonic() + 2.0
        while not calls and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert calls and calls[0][0] == "page1.png"
        assert calls[0][1] is False
        assert dialog._page_label.text() == "正在载入页面…"

        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        deadline = time.monotonic() + 3.0
        while (
            dialog._page_pixmap is None or dialog._comic_page_token is not None
        ) and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert dialog.page_index == 1
        assert dialog._page_pixmap is not None
        gate.set()
        for _ in range(30):
            qapp.processEvents()
            time.sleep(0.005)
        assert dialog.page_index == 1
        current = dialog._page_label.pixmap().toImage()
        color = current.pixelColor(current.width() // 2, current.height() // 2)
        assert color.blue() > 140 and color.red() < 90
    finally:
        gate.set()
        _dispose(dialog, qapp)


def test_comic_close_cancels_pending_decode(qapp, tmp_path: Path, monkeypatch) -> None:
    import threading
    import time

    import media_library.ui.reader_comic_view as reader_comic_module

    gate = threading.Event()
    entered = threading.Event()
    real_read = reader_comic_module.read_comic_page

    def blocked_read(path: Path, name: str) -> bytes:
        entered.set()
        gate.wait(2.0)
        return real_read(path, name)

    monkeypatch.setattr(reader_comic_module, "read_comic_page", blocked_read)
    context = _context(tmp_path, "comic-cancel-home")
    path = _write_cbz(tmp_path / "取消.cbz")
    dialog = ReaderDialog(context, path)
    dialog.resize(1100, 800)
    dialog.show()
    qapp.processEvents()
    deadline = time.monotonic() + 3.0
    while not entered.is_set() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert entered.is_set()
    dialog.close()
    qapp.processEvents()
    assert dialog._shut_down is True
    gate.set()
    deadline = time.monotonic() + 1.0
    while dialog._comic_pool.activeThreadCount() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    qapp.processEvents()
    assert dialog._page_pixmap is None
    dialog.deleteLater()
    qapp.processEvents()


# --------------------------------------------------------------------- N-02 comic modes


def test_comic_spread_layouts_pair_cover_tail_and_wide_pages(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-spread-home")
    cover = write_comic_fixture(tmp_path, "cover_offset")
    dialog = _show(ReaderDialog(context, cover.path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_layout("manga_double")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_spreads == ((0,), (1, 2), (3, 4))
        assert dialog._page_index == 0
        assert dialog._page_counter_label.text() == "1 / 5"
        assert dialog._page_image is not None and dialog._page_image.size() == QSize(600, 800)

        dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_group == (1, 2)
        assert dialog._page_index == 1
        assert dialog._page_counter_label.text() == "2-3 / 5"
        assert dialog._page_image is not None
        assert dialog._page_image.size() == QSize(1200, 800)
        left = dialog._page_image.pixelColor(300, 200)
        right = dialog._page_image.pixelColor(900, 200)
        assert left.green() > left.red() and right.red() > right.green()

        dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_group == (3, 4)
        assert dialog._page_counter_label.text() == "4-5 / 5"
        assert dialog._next_page_button.isEnabled() is False
    finally:
        _dispose(dialog, qapp)

    odd = write_comic_fixture(tmp_path, "odd_tail")
    odd_dialog = _show(ReaderDialog(context, odd.path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(odd_dialog, qapp)
        odd_dialog._set_comic_layout("double")
        qapp.processEvents()
        _wait_comic_loaded(odd_dialog, qapp)
        assert odd_dialog._comic_spreads == ((0, 1), (2, 3), (4,))
        seen: list[int] = []
        while True:
            seen.extend(odd_dialog._comic_group)
            if not odd_dialog._next_page_button.isEnabled():
                break
            odd_dialog._next_page_button.click()
            qapp.processEvents()
            _wait_comic_loaded(odd_dialog, qapp)
        assert sorted(seen) == [0, 1, 2, 3, 4]
        assert odd_dialog._page_counter_label.text() == "5 / 5"
    finally:
        _dispose(odd_dialog, qapp)

    wide = write_comic_fixture(tmp_path, "wide_spread")
    wide_dialog = _show(ReaderDialog(context, wide.path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(wide_dialog, qapp)
        wide_dialog._set_comic_layout("double")
        qapp.processEvents()
        _wait_comic_loaded(wide_dialog, qapp)
        assert wide_dialog._comic_spreads == ((0,), (1,), (2, 3))
        wide_dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(wide_dialog, qapp)
        assert wide_dialog._page_index == 1
        assert wide_dialog._page_counter_label.text() == "2 / 4"
        assert wide_dialog._page_image is not None
        assert wide_dialog._page_image.size() == QSize(1400, 800)
        wide_dialog._next_page_button.click()
        qapp.processEvents()
        _wait_comic_loaded(wide_dialog, qapp)
        assert wide_dialog._comic_group == (2, 3)
        assert wide_dialog._page_counter_label.text() == "3-4 / 4"
    finally:
        _dispose(wide_dialog, qapp)


def test_comic_rtl_reverses_spread_and_arrow_keys(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-rtl-home")
    fixture = write_comic_fixture(tmp_path, "rtl")
    dialog = _show(ReaderDialog(context, fixture.path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_layout("double")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_direction("rtl")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_direction == "rtl"
        assert dialog._comic_hint_label.text() == "← / → 翻页（右 → 左）/ Esc 关闭"
        assert dialog._comic_group == (0, 1)
        assert dialog._page_counter_label.text() == "1-2 / 4"
        assert dialog._page_image is not None
        assert dialog._page_image.size() == QSize(1200, 800)
        # RTL puts page 0 on the right and page 1 on the left.
        left = dialog._page_image.pixelColor(300, 200)
        right = dialog._page_image.pixelColor(900, 200)
        assert left.blue() > left.red()
        assert right.red() > right.blue()

        # Right arrow goes back (stays on the first spread); left goes forward.
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert dialog._page_index == 0
        assert dialog._comic_spread_index == 0
        QTest.keyClick(dialog, Qt.Key.Key_Left)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_group == (2, 3)
        assert dialog._page_index == 2
        assert dialog._page_counter_label.text() == "3-4 / 4"
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_group == (0, 1)
        # PageDown/PageUp keep their previous/next semantics in RTL.
        QTest.keyClick(dialog, Qt.Key.Key_PageDown)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_group == (2, 3)
        QTest.keyClick(dialog, Qt.Key.Key_PageUp)
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_group == (0, 1)
        # N-03: a standalone path (no library item) is session-only; the global default stays.
        assert context.settings_store.load().reader_comic_direction == "ltr"
    finally:
        _dispose(dialog, qapp)


def test_comic_lr_rl_single_double_manga_double_visit_every_page(qapp, tmp_path: Path) -> None:
    fixture = write_comic_fixture(tmp_path, "cover_offset")
    for layout in ("single", "double", "manga_double"):
        for direction in ("ltr", "rtl"):
            context = _context(tmp_path, f"comic-pages-{layout}-{direction}")
            dialog = _show(ReaderDialog(context, fixture.path), qapp, width=1000, height=760)
            try:
                _wait_comic_loaded(dialog, qapp)
                dialog._set_comic_layout(layout)
                qapp.processEvents()
                _wait_comic_loaded(dialog, qapp)
                dialog._set_comic_direction(direction)
                qapp.processEvents()
                _wait_comic_loaded(dialog, qapp)
                seen: list[int] = []
                while True:
                    seen.extend(dialog._comic_group)
                    if not dialog._next_page_button.isEnabled():
                        break
                    dialog._next_page_button.click()
                    qapp.processEvents()
                    _wait_comic_loaded(dialog, qapp)
                assert sorted(seen) == [0, 1, 2, 3, 4], (layout, direction, seen)
                assert len(seen) == len(set(seen))
            finally:
                _dispose(dialog, qapp)


def test_comic_fit_width_original_and_wide_height_scroll(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-fit-home")
    path = _write_cbz(tmp_path / "fit.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit("width")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        scroll = dialog._comic_scroll
        assert dialog._page_label.width() == scroll.viewport().width()
        pixmap = dialog._page_label.pixmap()
        assert pixmap.width() == dialog._page_label.width()
        assert pixmap.height() == dialog._page_label.height()
        assert pixmap.width() / pixmap.height() == pytest.approx(800 / 1200, abs=0.01)
        assert scroll.verticalScrollBar().maximum() > 0
        assert scroll.horizontalScrollBar().maximum() == 0

        dialog._set_comic_fit("original")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._page_image is not None and dialog._page_image.size() == QSize(800, 1200)
        assert dialog._page_label.pixmap().size() == QSize(800, 1200)
        assert dialog._page_label.size() == QSize(800, 1200)
        # N-03: a standalone path (no library item) is session-only; the global default stays.
        assert context.settings_store.load().reader_comic_fit == "height"
    finally:
        _dispose(dialog, qapp)

    wide_path = _write_cbz(
        tmp_path / "wide-page.cbz", {"01.png": _image_bytes((120, 90, 200), size=(1400, 800))}
    )
    wide_dialog = _show(ReaderDialog(context, wide_path), qapp, width=1100, height=800)
    try:
        wide_dialog._set_comic_fit("height")
        qapp.processEvents()
        _wait_comic_loaded(wide_dialog, qapp)
        scroll = wide_dialog._comic_scroll
        assert wide_dialog._page_label.width() > scroll.viewport().width()
        assert scroll.horizontalScrollBar().maximum() > 0
        assert wide_dialog._page_label.height() == scroll.viewport().height()
    finally:
        _dispose(wide_dialog, qapp)


def test_comic_options_menu_localizes_and_persists(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-options-home")
    home = tmp_path / "comic-options-home"
    item, path, relative = _library_comic(context, home, "options 第1卷", "options.cbz")
    dialog = _show(
        ReaderDialog(context, path, item_id=item.id, relative_path=relative),
        qapp,
        width=1100,
        height=800,
    )
    try:
        _wait_comic_loaded(dialog, qapp)
        for language in ("zh_CN", "en", "ja"):
            context.translator.set_language(language)
            dialog._t = context.translator.tr
            menu = dialog._build_comic_options_menu()
            labels = [action.text() for action in menu.actions()]
            assert context.translator.tr("reader.comic.section_direction") in labels
            assert context.translator.tr("reader.comic.section_layout") in labels
            assert context.translator.tr("reader.comic.section_fit") in labels
            assert context.translator.tr("reader.comic.section_mode") in labels
            data = [action.data() for action in menu.actions() if action.data() is not None]
            assert ("direction", "ltr") in data and ("direction", "rtl") in data
            assert ("layout", "single") in data and ("layout", "manga_double") in data
            assert ("fit", "height") in data and ("fit", "original") in data
            assert ("webtoon", False) in data
            assert dialog._comic_options_button.text() == "选项"
            menu.deleteLater()
            qapp.processEvents()
        context.translator.set_language("zh_CN")
        dialog._t = context.translator.tr
        menu = dialog._build_comic_options_menu()
        actions = {action.data(): action for action in menu.actions() if action.data() is not None}
        actions[("direction", "rtl")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_direction == "rtl"
        # N-03: the library item writes the series layer, never the global default.
        assert context.settings_store.load().reader_comic_direction == "ltr"
        assert _profiles(context) == [(None, "options", {"direction": "rtl"})]
        assert dialog._comic_hint_label.text() == "← / → 翻页（右 → 左）/ Esc 关闭"

        menu = dialog._build_comic_options_menu()
        actions = {action.data(): action for action in menu.actions() if action.data() is not None}
        actions[("layout", "double")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_layout == "double"
        assert context.settings_store.load().reader_comic_layout == "single"
        assert _profiles(context) == [(None, "options", {"direction": "rtl", "layout": "double"})]
        assert dialog._comic_spreads == ((0, 1), (2,))
        assert dialog._page_counter_label.text() == "1-2 / 3"

        menu = dialog._build_comic_options_menu()
        actions = {action.data(): action for action in menu.actions() if action.data() is not None}
        actions[("webtoon", False)].trigger()
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        assert dialog._comic_webtoon is True
        assert dialog._stack.currentWidget() is dialog._comic_webtoon_view
        assert context.settings_store.load().reader_comic_webtoon is False
        assert _profiles(context) == [
            (None, "options", {"direction": "rtl", "layout": "double", "webtoon": True})
        ]
        assert dialog._comic_hint_label.text() == "滚轮上下滚动 / ← → 跳页 / Esc 关闭"

        menu = dialog._build_comic_options_menu()
        actions = {action.data(): action for action in menu.actions() if action.data() is not None}
        actions[("webtoon", True)].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_webtoon is False
        assert dialog._stack.currentWidget() is dialog._comic_page
        assert context.settings_store.load().reader_comic_webtoon is False
        assert _profiles(context) == [
            (None, "options", {"direction": "rtl", "layout": "double", "webtoon": False})
        ]
        assert dialog._page_counter_label.text() == "1-2 / 3"
    finally:
        _dispose(dialog, qapp)


def test_comic_webtoon_broken_page_keeps_scrolling(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-webtoon-broken-home")
    fixture = write_comic_fixture(tmp_path, "broken_page")
    dialog = _show(ReaderDialog(context, fixture.path), qapp, width=1000, height=760)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit("width")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        view = dialog._comic_webtoon_view
        view.scroll_to_page(1)
        qapp.processEvents()
        import time

        deadline = time.monotonic() + 5.0
        while 1 not in view.error_indices() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.004)
        assert 1 in view.error_indices()
        assert dialog._comic_webtoon_failed == {1}
        view.scroll_to_page(2)
        qapp.processEvents()
        _wait_webtoon_page(dialog, qapp, 2)
        assert 2 in view.loaded_indices()
        assert dialog._comic_webtoon_anchor == 2
    finally:
        _dispose(dialog, qapp)


def test_comic_webtoon_lazy_scroll_cache_and_position_restore(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-webtoon-home")
    home = tmp_path / "comic-webtoon-home"
    pages = {
        f"{index:02d}.png": _image_bytes((40 + index * 15, 120, 200 - index * 8), size=(360, 1600))
        for index in range(12)
    }
    item, path, relative = _library_comic(
        context, home, "long-strip 第1卷", "long-strip.cbz", pages
    )
    dialog = _show(
        ReaderDialog(context, path, item_id=item.id, relative_path=relative),
        qapp,
        width=1100,
        height=800,
    )
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit("width")
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        view = dialog._comic_webtoon_view
        assert dialog._stack.currentWidget() is view
        assert len(dialog._comic_webtoon_page_sizes) == 12
        assert all(
            size.width() == view.viewport().width() for size in dialog._comic_webtoon_page_sizes
        )
        assert len(view.loaded_indices()) < 12
        assert 0 in view.loaded_indices()
        assert len(dialog._comic_webtoon_cache) <= dialog.WEBTOON_CACHE_LIMIT
        # N-03: a standalone path (no library item) is session-only; the global default stays.
        assert context.settings_store.load().reader_comic_webtoon is False
        assert dialog._comic_hint_label.text() == "滚轮上下滚动 / ← → 跳页 / Esc 关闭"

        for index in range(1, 12):
            view.scroll_to_page(index)
            qapp.processEvents()
            _wait_webtoon_page(dialog, qapp, index)
            assert len(dialog._comic_webtoon_cache) <= dialog.WEBTOON_CACHE_LIMIT
            assert len(dialog._comic_webtoon_cache) == len(
                dialog._comic_webtoon_view.loaded_indices()
            )
        assert 11 in view.loaded_indices()
        assert 0 not in dialog._comic_webtoon_cache
        assert dialog._page_index == 11
        assert dialog._page_counter_label.text() == "12 / 12"
        assert dialog._next_page_button.isEnabled() is False
        assert len(dialog._comic_webtoon_cache) <= dialog.WEBTOON_CACHE_LIMIT
        # N-03: fit and webtoon landed on the series row, leaving the global defaults alone.
        assert _profiles(context) == [(None, "long-strip", {"fit": "width", "webtoon": True})]

        view.scroll_to_page(6)
        qapp.processEvents()
        _wait_webtoon_page(dialog, qapp, 6)
        saved_ratio = view.scroll_ratio()
        dialog.close()
        qapp.processEvents()
        saved = _saved_locator(context, path)
        assert saved["kind"] == "comic"
        assert saved["index"] == 6
        assert saved["scroll_ratio"] == pytest.approx(saved_ratio, abs=0.01)
    finally:
        dialog.deleteLater()
        qapp.processEvents()

    restored = _show(
        ReaderDialog(context, path, item_id=item.id, relative_path=relative),
        qapp,
        width=1100,
        height=800,
    )
    try:
        _wait_webtoon_ready(restored, qapp)
        assert restored._comic_webtoon is True
        assert restored._stack.currentWidget() is restored._comic_webtoon_view
        _wait_webtoon_page(restored, qapp, 6)
        assert restored._comic_webtoon_view.scroll_ratio() == pytest.approx(saved_ratio, abs=0.05)
        assert abs(restored._page_index - 6) <= 1
    finally:
        _dispose(restored, qapp)


def test_comic_webtoon_close_cancels_pending_decode(qapp, tmp_path: Path, monkeypatch) -> None:
    import threading
    import time

    import media_library.ui.reader_comic_view as reader_comic_module

    context = _context(tmp_path, "comic-webtoon-cancel-home")
    path = _write_cbz(tmp_path / "cancel-strip.cbz")
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        gate = threading.Event()
        entered = threading.Event()
        real_read = reader_comic_module.read_comic_page

        def blocked_read(read_path: Path, name: str) -> bytes:
            entered.set()
            gate.wait(2.0)
            return real_read(read_path, name)

        monkeypatch.setattr(reader_comic_module, "read_comic_page", blocked_read)
        dialog._set_comic_webtoon(True)
        deadline = time.monotonic() + 2.0
        while not entered.is_set() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert entered.is_set()
        assert dialog._comic_webtoon_pending
        dialog.close()
        qapp.processEvents()
        assert dialog._shut_down is True
        assert dialog._comic_webtoon_pending == {}
        gate.set()
        deadline = time.monotonic() + 1.5
        while dialog._comic_pool.activeThreadCount() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        assert dialog._comic_webtoon_view.loaded_indices() == set()
        assert dialog._comic_webtoon_cache == {}
    finally:
        gate.set()
        dialog.deleteLater()
        qapp.processEvents()


def test_comic_menu_modes_fit_minimum_size_without_overflow(qapp, tmp_path: Path) -> None:
    from ui_layout_audit import audit_layout, format_findings

    for language in ("zh_CN", "en", "ja"):
        context = _context(tmp_path, f"comic-options-layout-{language}")
        context.translator.set_language(language)
        path = _write_cbz(tmp_path / f"漫画选项-{language}.cbz")
        dialog = _show(ReaderDialog(context, path), qapp, width=880, height=620)
        try:
            _wait_comic_loaded(dialog, qapp)
            for mode in ("rtl", "webtoon"):
                if mode == "rtl":
                    dialog._set_comic_direction("rtl")
                    qapp.processEvents()
                    _wait_comic_loaded(dialog, qapp)
                else:
                    dialog._set_comic_webtoon(True)
                    qapp.processEvents()
                    _wait_webtoon_ready(dialog, qapp)
                    _wait_webtoon_page(dialog, qapp, 0)
                for immersive in (True, False):
                    dialog._immersive_button.setChecked(immersive)
                    qapp.processEvents()
                    if mode == "webtoon":
                        _wait_webtoon_ready(dialog, qapp)
                    else:
                        _wait_comic_loaded(dialog, qapp)
                    root = dialog._root
                    for bar in (dialog._header_widget, dialog._comic_controls):
                        assert bar.isVisible() is True
                        geom = bar.geometry()
                        assert geom.left() >= 0 and geom.top() >= 0
                        assert geom.right() <= root.width()
                        assert geom.bottom() <= root.height()
                        layout = bar.layout()
                        required = 0
                        spacing = layout.spacing() if layout is not None else 0
                        visible_children = 0
                        if layout is not None:
                            for index in range(layout.count()):
                                item = layout.itemAt(index)
                                widget = item.widget() if item is not None else None
                                if widget is not None and widget.isVisible():
                                    visible_children += 1
                                    required += widget.minimumSizeHint().width()
                            required += max(0, visible_children - 1) * spacing
                        assert required <= bar.width() + 1, (
                            language,
                            mode,
                            immersive,
                            required,
                            bar.width(),
                        )
                    if not immersive:
                        findings = audit_layout(dialog)
                        assert findings == [], format_findings(
                            f"Comic options reader [{language}/{mode}]", findings
                        )
        finally:
            _dispose(dialog, qapp)


# --------------------------------------------------------------------- errors / empty


def test_bad_files_and_empty_text_show_friendly_state_without_crashing(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path)

    empty_txt = _write_txt(tmp_path / "空书.txt", lines=0)
    dialog = _show(ReaderDialog(context, empty_txt), qapp)
    try:
        assert dialog.error is None
        assert dialog.content is not None and dialog.content.is_empty is True
        assert dialog._stack.currentWidget() is dialog._message_label
        assert dialog._message_label.text() == "这本书没有可显示的内容。"
        assert dialog._text_controls.isVisible() is False
        assert dialog._comic_controls.isVisible() is False
        assert dialog._title_label.text() == "空书"
        dialog.close()
        qapp.processEvents()
        assert _saved(context, empty_txt) is None
    finally:
        dialog.deleteLater()
        qapp.processEvents()

    bad_epub = tmp_path / "坏书.epub"
    bad_epub.write_bytes(b"this is not a zip archive")
    dialog = _show(ReaderDialog(context, bad_epub), qapp)
    try:
        assert dialog.error is not None
        assert dialog.content is None
        assert dialog._stack.currentWidget() is dialog._message_label
        assert dialog._message_label.text().startswith("无法打开这本书：")
        assert dialog._text_controls.isVisible() is False
        assert dialog._comic_controls.isVisible() is False
        assert dialog._title_label.text() == "坏书"
        dialog.close()
        qapp.processEvents()
        assert _saved(context, bad_epub) is None
    finally:
        dialog.deleteLater()
        qapp.processEvents()

    bad_cbz = tmp_path / "坏漫画.cbz"
    bad_cbz.write_bytes(b"not a zip")
    dialog = _show(ReaderDialog(context, bad_cbz), qapp)
    try:
        assert dialog.error is not None
        assert dialog._message_label.text().startswith("无法打开这本书：")
        assert dialog._stack.currentWidget() is dialog._message_label
    finally:
        _dispose(dialog, qapp)

    missing = tmp_path / "不存在.txt"
    dialog = _show(ReaderDialog(context, missing), qapp)
    try:
        assert dialog.error is not None
        assert "无法打开这本书" in dialog._message_label.text()
    finally:
        _dispose(dialog, qapp)

    unsupported = tmp_path / "document.pdf"
    unsupported.write_bytes(b"%PDF-1.4")
    dialog = _show(ReaderDialog(context, unsupported), qapp)
    try:
        assert dialog.error is not None
        assert dialog._message_label.text().startswith("无法打开这本书：")
    finally:
        _dispose(dialog, qapp)


def test_dialog_still_works_when_reading_position_storage_fails(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = _context(tmp_path)
    path = _write_txt(tmp_path / "故障.txt", lines=120)

    def broken_get(*_args, **_kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(reader_dialog.ReadingPositions, "get", broken_get)
    dialog = _show(ReaderDialog(context, path), qapp)
    assert dialog.error is None
    assert dialog._text_edit.toPlainText().startswith("第 000 行")

    def broken_save(*_args, **_kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(dialog._positions, "save", broken_save)
    # Scrolling and closing must not raise even though saving always fails.
    dialog._text_edit.verticalScrollBar().setValue(20)
    dialog.close()
    qapp.processEvents()
    assert dialog.isVisible() is False
    dialog.deleteLater()
    qapp.processEvents()

    # The same tolerance applies while turning comic pages.
    cbz = _write_cbz(tmp_path / "故障漫画.cbz")
    comic = _show(ReaderDialog(context, cbz), qapp)
    try:
        monkeypatch.setattr(comic._positions, "save", broken_save)
        comic._next_page_button.click()
        qapp.processEvents()
        assert comic.page_index == 1
        comic.close()
        qapp.processEvents()
        assert comic.isVisible() is False
    finally:
        comic.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------- i18n


def test_reader_dialog_and_toolbar_strings_are_localized(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "en-home")
    context.translator.set_language("en")
    path = _write_cbz(tmp_path / "comic.cbz")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.windowTitle() == "comic / Reader"
        assert dialog._title_label.text() == "comic"
        assert dialog._close_button.text() == "Close"
        assert dialog._prev_page_button.text() == "Previous page"
        assert dialog._next_page_button.text() == "Next page"
        assert dialog._comic_hint_label.text() == "← / → turn pages / Esc closes"
        assert dialog._page_counter_label.text() == "1 / 3"

        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert dialog.page_index == 2
        assert dialog._page_counter_label.text() == "3 / 3"
    finally:
        _dispose(dialog, qapp)

    en_txt = _write_txt(tmp_path / "en.txt", lines=10)
    dialog = _show(ReaderDialog(context, en_txt), qapp)
    try:
        assert dialog._font_smaller_button.toolTip() == "Smaller text"
        assert dialog._font_larger_button.toolTip() == "Larger text"
        assert dialog._font_smaller_button.accessibleName() == "Smaller text"
        assert dialog.windowTitle() == "en / Reader"
    finally:
        _dispose(dialog, qapp)

    empty = _write_txt(tmp_path / "empty.txt", lines=0)
    dialog = _show(ReaderDialog(context, empty), qapp)
    try:
        assert dialog._message_label.text() == "This book has no readable content."
        assert dialog._close_button.text() == "Close"
    finally:
        _dispose(dialog, qapp)

    bad = tmp_path / "bad.en.epub"
    bad.write_bytes(b"not an epub")
    dialog = _show(ReaderDialog(context, bad), qapp)
    try:
        assert dialog._message_label.text().startswith("Could not open this book:")
    finally:
        _dispose(dialog, qapp)

    zh_context = _context(tmp_path, "zh-home")
    zh_path = _write_cbz(tmp_path / "zh.cbz")
    dialog = _show(ReaderDialog(zh_context, zh_path), qapp)
    try:
        assert dialog.windowTitle() == "zh / 阅读器"
        assert dialog._prev_page_button.text() == "上一页"
        assert dialog._next_page_button.text() == "下一页"
    finally:
        _dispose(dialog, qapp)


def test_reader_translation_keys_exist_in_both_catalogs() -> None:
    catalogs = load_catalogs()
    zh = catalogs["zh_CN"]
    en = catalogs["en"]
    reader_keys = {key for key in zh if key.startswith("reader.")}
    expected = {
        "reader.button",
        "reader.button_tooltip",
        "reader.dialog_title",
        "reader.filter.books",
        "reader.filter.all",
        "reader.badge",
        "reader.window_title",
        "reader.close",
        "reader.prev_page",
        "reader.next_page",
        "reader.page_counter",
        "reader.page_error",
        "reader.chapter_prev",
        "reader.chapter_next",
        "reader.chapter_counter",
        "reader.font_smaller",
        "reader.font_larger",
        "reader.text_accessible",
        "reader.page_accessible",
        "reader.hint",
        "reader.error_title",
        "reader.error_message",
        "reader.empty",
        "reader.open_button",
        "reader.open_tooltip",
        "reader.toc",
        "reader.toc_accessible",
        "reader.toc_toggle_tooltip",
        "reader.toc_badge",
        "reader.line_spacing",
        "reader.line_spacing.tight",
        "reader.line_spacing.normal",
        "reader.line_spacing.loose",
        "reader.line_spacing_tooltip",
        "reader.measure",
        "reader.measure.narrow",
        "reader.measure.normal",
        "reader.measure.wide",
        "reader.measure_tooltip",
        "reader.progress",
        "reader.progress_accessible",
    }
    assert expected <= reader_keys
    assert reader_keys == {key for key in en if key.startswith("reader.")}
    assert all(zh[key].strip() and en[key].strip() for key in expected)


# ------------------------------------------- contents, settings, progress, keys (phase 4)


def test_epub_toc_toggle_jump_and_current_row_highlight(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "toc-home")
    path = _write_epub_with_toc(tmp_path / "目录之书.epub")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._toc_button.isVisible() is True
        assert dialog._toc_button.text() == "目录"
        assert dialog._toc_button.accessibleName() == "目录"
        assert dialog._toc_panel.isVisible() is False
        assert dialog.toc_visible is False
        assert dialog._toc_badge.text() == "// CONTENTS"
        assert dialog._toc_title.text() == "目录"
        assert dialog._toc_list.accessibleName() == "章节目录"
        assert dialog._toc_list.count() == 2
        first, second = dialog._toc_list.item(0), dialog._toc_list.item(1)
        assert first.text() == "01  第一章 起点"
        assert second.text() == "02  第二章 终点"
        assert first.data(Qt.ItemDataRole.UserRole) == 0
        assert second.data(Qt.ItemDataRole.UserRole) == 1
        assert dialog._toc_list.currentRow() == 0
        assert int(first.font().weight()) == 700
        assert int(second.font().weight()) == 400

        dialog._toc_button.click()
        qapp.processEvents()
        assert dialog.toc_visible is True
        assert dialog._toc_button.isChecked() is True
        assert dialog._toc_panel.isVisible() is True

        dialog._toc_list.itemClicked.emit(second)
        qapp.processEvents()
        assert dialog.chapter_index == 1
        assert dialog._chapter_title_label.text() == "第二章"
        assert dialog._chapter_counter_label.text() == "第 2 / 2 章"
        assert dialog._toc_list.currentRow() == 1
        assert int(dialog._toc_list.item(0).font().weight()) == 400
        assert int(dialog._toc_list.item(1).font().weight()) == 700
        # Chapter two starts halfway through the book.
        assert dialog.progress_percent == pytest.approx(50.0, abs=2.0)
        assert dialog._text_progress_label.text() == f"已读 {dialog.progress_percent:.0f}%"

        dialog._toc_button.click()
        qapp.processEvents()
        assert dialog.toc_visible is False
        assert dialog._toc_panel.isVisible() is False
        assert dialog._toc_button.isChecked() is False
    finally:
        _dispose(dialog, qapp)


def test_toc_button_stays_hidden_without_two_entries(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "notoc-home")
    txt = _write_txt(tmp_path / "单文件.txt", lines=30)
    dialog = _show(ReaderDialog(context, txt), qapp)
    try:
        assert dialog._toc_button.isVisible() is False
        assert dialog._toc_panel.isVisible() is False
        assert dialog._toc_list.count() == 0
        assert dialog.toc_visible is False
    finally:
        _dispose(dialog, qapp)

    # EPUB without a nav/NCX still falls back to chapter headings: the same
    # two-chapter book shows the TOC button, indented sub-entries stay at level 1.
    epub = _write_epub(tmp_path / "合成之书.epub")
    dialog = _show(ReaderDialog(context, epub), qapp)
    try:
        assert dialog._toc_button.isVisible() is True
        assert dialog._toc_list.count() == 2
        assert dialog._toc_list.item(0).text() == "01  第一章"
    finally:
        _dispose(dialog, qapp)


def test_reading_settings_cycle_line_spacing_and_measure(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "settings-home")
    path = _write_txt(tmp_path / "设置.txt", lines=200)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._line_spacing_button.text() == "行距：标准"
        assert dialog._line_spacing_button.accessibleName() == "行距：标准"
        assert dialog._line_spacing_button.toolTip() == "切换正文行距（紧凑 / 标准 / 宽松）"
        assert dialog._measure_button.text() == "版心：标准"
        assert dialog._measure_button.accessibleName() == "版心：标准"
        assert dialog._measure_button.toolTip() == "切换正文版心宽度（窄 / 标准 / 宽）"
        assert dialog.line_height_percent == ReaderDialog.LINE_HEIGHT_PERCENT == 185
        assert dialog.measure_width == 640
        assert dialog._text_column.maximumWidth() == 640 + 2 * ReaderDialog.MEASURE_PADDING

        def first_block_line_height() -> int:
            block = dialog._text_edit.document().firstBlock()
            return int(round(block.blockFormat().lineHeight()))

        assert first_block_line_height() == 185
        dialog._line_spacing_button.click()
        assert dialog.line_height_percent == 210
        assert dialog._line_spacing_button.text() == "行距：宽松"
        assert first_block_line_height() == 210
        dialog._line_spacing_button.click()
        assert dialog.line_height_percent == 160
        assert dialog._line_spacing_button.text() == "行距：紧凑"
        assert first_block_line_height() == 160
        dialog._line_spacing_button.click()
        assert dialog.line_height_percent == 185
        assert dialog._line_spacing_button.text() == "行距：标准"
        assert first_block_line_height() == 185

        dialog._measure_button.click()
        assert dialog.measure_width == 760
        assert dialog._measure_button.text() == "版心：宽"
        assert dialog._text_column.maximumWidth() == 760 + 2 * ReaderDialog.MEASURE_PADDING
        dialog._measure_button.click()
        assert dialog.measure_width == 520
        assert dialog._measure_button.text() == "版心：窄"
        assert dialog._text_column.maximumWidth() == 520 + 2 * ReaderDialog.MEASURE_PADDING
        dialog._measure_button.click()
        assert dialog.measure_width == 640
        assert dialog._measure_button.text() == "版心：标准"

        # The chosen measure still scales with the font size.
        dialog._measure_button.click()  # wide: 760
        dialog._font_larger_button.click()
        larger = ReaderDialog.DEFAULT_FONT_SIZE + ReaderDialog.FONT_STEP
        expected = int(round(760 * larger / ReaderDialog.DEFAULT_FONT_SIZE))
        assert dialog._text_column.maximumWidth() == expected + 2 * ReaderDialog.MEASURE_PADDING
    finally:
        _dispose(dialog, qapp)


def test_reading_preferences_are_saved_and_restored(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "prefs-home")
    path = _write_txt(tmp_path / "偏好.txt", lines=120)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.font_size == ReaderDialog.DEFAULT_FONT_SIZE == 17
        dialog._font_larger_button.click()
        dialog._line_spacing_button.click()
        dialog._measure_button.click()
        assert (
            context.settings.reader_font_size,
            context.settings.reader_line_height,
            context.settings.reader_measure,
        ) == (19, 210, 760)
        assert dialog.font_size == 19
        assert dialog.line_height_percent == 210
        assert dialog.measure_width == 760
    finally:
        _dispose(dialog, qapp)

    reloaded = context.settings_store.load()
    assert (reloaded.reader_font_size, reloaded.reader_line_height, reloaded.reader_measure) == (
        19,
        210,
        760,
    )

    reopened = _show(ReaderDialog(context, path), qapp)
    try:
        assert reopened.font_size == 19
        assert reopened.line_height_percent == 210
        assert reopened.measure_width == 760
        assert reopened._line_spacing_button.text() == "行距：宽松"
        assert reopened._measure_button.text() == "版心：宽"
    finally:
        _dispose(reopened, qapp)


def test_reading_preferences_fall_back_when_values_are_invalid(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "prefs-invalid-home")
    store = context.settings_store
    store.save(context.settings)
    raw = json.loads(store.path.read_text(encoding="utf-8"))
    raw["reader_font_size"] = 999
    raw["reader_line_height"] = 123
    raw["reader_measure"] = 1
    store.path.write_text(json.dumps(raw), encoding="utf-8")
    context.settings = store.load()
    assert (
        context.settings.reader_font_size,
        context.settings.reader_line_height,
        context.settings.reader_measure,
    ) == (17, 185, 640)
    path = _write_txt(tmp_path / "非法偏好.txt", lines=20)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog.font_size == 17
        assert dialog.line_height_percent == 185
        assert dialog.measure_width == 640
    finally:
        _dispose(dialog, qapp)


def test_reader_text_colors_follow_the_app_theme(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "theme-home")
    path = _write_txt(tmp_path / "主题.txt", lines=20)
    try:
        for theme in ("default", "dark"):
            apply_app_style(qapp, theme)
            dialog = _show(ReaderDialog(context, path), qapp)
            try:
                palette = dialog._text_edit.palette()
                assert palette.color(QPalette.ColorRole.Base) == QColor(token_color("panel", theme))
                assert palette.color(QPalette.ColorRole.Text) == QColor(token_color("ink", theme))
                paper = dialog._text_column
                assert paper.objectName() == "readerPaper"
            finally:
                _dispose(dialog, qapp)
    finally:
        apply_app_style(qapp, "default")


def test_text_progress_label_tracks_scrolling_and_reopen(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "progress-home")
    path = _write_txt(tmp_path / "进度.txt", lines=400)
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._text_progress_label.text() == "已读 0%"
        assert dialog._text_progress_label.accessibleName() == "阅读进度"
        assert dialog.progress_percent == 0.0
        bar = dialog._text_edit.verticalScrollBar()
        assert bar.maximum() > bar.pageStep() > 0
        bar.setValue(bar.maximum())
        qapp.processEvents()
        percent = dialog.progress_percent
        assert 0.0 < percent < 100.0
        assert dialog._text_progress_label.text() == f"已读 {percent:.0f}%"
        bar.setValue(0)
        qapp.processEvents()
        assert dialog._text_progress_label.text() == "已读 0%"
        bar.setValue(bar.maximum())
        qapp.processEvents()
    finally:
        _dispose(dialog, qapp)

    restored = _show(ReaderDialog(context, path), qapp)
    try:
        assert restored.progress_percent == pytest.approx(percent, abs=1.5)
        assert restored._text_progress_label.text() == f"已读 {restored.progress_percent:.0f}%"
    finally:
        _dispose(restored, qapp)


def test_comic_progress_label_follows_pages(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "comic-progress-home")
    path = _write_cbz(tmp_path / "漫画.cbz")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        assert dialog._comic_progress_label.text() == "已读 33%"
        assert dialog._comic_progress_label.accessibleName() == "阅读进度"
        dialog._next_page_button.click()
        qapp.processEvents()
        assert dialog._comic_progress_label.text() == "已读 67%"
        QTest.keyClick(dialog, Qt.Key.Key_End)
        qapp.processEvents()
        assert dialog._comic_progress_label.text() == "已读 100%"
        assert dialog._text_progress_label.text() == "已读 100%"
    finally:
        _dispose(dialog, qapp)


def test_text_keyboard_paging_crosses_chapter_edges(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "keys-home")
    path = _write_epub_with_toc(tmp_path / "翻页.epub")
    dialog = _show(ReaderDialog(context, path), qapp)
    try:
        bar = dialog._text_edit.verticalScrollBar()
        assert bar.maximum() > bar.pageStep() > 0
        step = bar.pageStep()

        QTest.keyClick(dialog._text_edit, Qt.Key.Key_PageDown)
        assert dialog.chapter_index == 0
        assert bar.value() == min(bar.maximum(), step)

        QTest.keyClick(dialog._text_edit, Qt.Key.Key_PageUp)
        assert bar.value() == 0
        assert dialog.chapter_index == 0

        # Paging down at the very bottom continues into the next chapter.
        bar.setValue(bar.maximum())
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_PageDown)
        qapp.processEvents()
        assert dialog.chapter_index == 1
        assert dialog._chapter_title_label.text() == "第二章"
        assert bar.value() == 0

        # Paging up at the very top returns to the end of the previous chapter.
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_PageUp)
        qapp.processEvents()
        assert dialog.chapter_index == 0
        assert bar.value() == bar.maximum() > 0

        # Home / End jump inside the chapter; Space and arrows page as well.
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_Home)
        assert bar.value() == 0
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_End)
        assert bar.value() == bar.maximum()
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_Home)
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_Space)
        assert bar.value() == min(bar.maximum(), step)
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_Home)
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_Right)
        assert bar.value() == min(bar.maximum(), step)
        QTest.keyClick(dialog._text_edit, Qt.Key.Key_Left)
        assert bar.value() == 0

        # With focus on the dialog itself the same keys still page.
        bar.setValue(bar.maximum())
        QTest.keyClick(dialog, Qt.Key.Key_PageDown)
        qapp.processEvents()
        assert dialog.chapter_index == 1
    finally:
        _dispose(dialog, qapp)


def test_item_linked_position_survives_a_moved_path(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "item-pos-home")
    home = tmp_path / "item-pos-home"
    folder = home / "音声" / "合集"
    book = _write_txt(folder / "卷一.txt", lines=300)
    context.library.scan(["voice"])
    item = next(entry for entry in context.library.list_items("voice") if entry.name == "合集")
    store = ReadingPositions(context.database)

    dialog = _show(ReaderDialog(context, book, item_id=item.id, relative_path="卷一.txt"), qapp)
    try:
        assert dialog.item_id == item.id and dialog.relative_path == "卷一.txt"
        bar = dialog._text_edit.verticalScrollBar()
        bar.setValue(bar.maximum())
        qapp.processEvents()
        saved_char = dialog._current_text_char()
        assert saved_char > 0
    finally:
        _dispose(dialog, qapp)

    saved = store.get_for_item(item.id, "卷一.txt")
    assert saved is not None
    assert saved.item_id == item.id and saved.relative_path == "卷一.txt"
    assert saved.path_key == normalize_reading_path(book)
    assert json.loads(saved.locator)["char"] == saved_char
    assert store.get(book) == saved
    recent = store.list_recent()
    assert len(recent) == 1
    assert recent[0].title == f"{item.effective_title} / 卷一"
    assert recent[0].category == "voice" and recent[0].root_id == item.root_id

    # The same book at a new absolute path (root moved) still restores from the
    # item + relative path pair, and saving there replaces the stale row.
    moved = _write_txt(tmp_path / "moved" / "合集" / "卷一.txt", lines=300)
    restored = _show(ReaderDialog(context, moved, item_id=item.id, relative_path="卷一.txt"), qapp)
    try:
        restored_bar = restored._text_edit.verticalScrollBar()
        assert restored_bar.maximum() > 0
        assert restored_bar.value() == restored_bar.maximum()
        assert restored._current_text_char() == saved_char
        assert restored.progress_percent > 50.0
        restored_bar.setValue(0)
        qapp.processEvents()
    finally:
        _dispose(restored, qapp)

    after = store.list_recent()
    assert [row.path_key for row in after] == [normalize_reading_path(moved)]
    assert store.get_for_item(item.id, "卷一.txt") is not None
    assert store.get_for_item(item.id, "卷一.txt").path_key == normalize_reading_path(moved)
    assert store.get(book) is None


# --------------------------------------------------------------------- main window entry


@pytest.fixture
def reader_window(qapp, tmp_path: Path, wait_for_scan):
    context = bootstrap(tmp_path / "window-home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    yield window, context
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_main_window_reader_button_picks_file_and_opens_reader_dialog(
    qapp, tmp_path: Path, monkeypatch, reader_window
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    window, context = reader_window
    book = _write_txt(tmp_path / "书架" / "入口.txt", lines=5)
    calls: list[object] = []

    class FakeReaderDialog:
        def __init__(self, context_arg, path_arg, parent_arg) -> None:
            calls.append((context_arg is context, Path(path_arg), parent_arg is window))

        def exec(self) -> int:
            calls.append("exec")
            return int(QDialog.DialogCode.Accepted)

    picker_calls: list[tuple] = []

    def fake_picker(*args, **kwargs):
        picker_calls.append((args, kwargs))
        return (str(book), "")

    monkeypatch.setattr(main_window_module, "ReaderDialog", FakeReaderDialog)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_picker)

    assert window._reader_action.text() == "阅读器…"
    assert "TXT" in window._reader_action.toolTip()
    assert "CBR/RAR" in window._reader_action.toolTip()
    assert window._reader_action.isEnabled() is True

    window._reader_action.trigger()
    qapp.processEvents()
    assert calls == [(True, book, True), "exec"]
    assert len(picker_calls) == 1
    args, _kwargs = picker_calls[0]
    assert args[0] is window
    assert args[1] == "打开电子书或漫画"
    assert args[2] == str(context.paths.home)
    assert args[3] == "电子书与漫画 (*.txt *.epub *.docx *.pdf *.cbz *.zip);;所有文件 (*)"
    assert window._reader_last_dir == str(book.parent)

    # Cancelling the file dialog must not construct a reader dialog.
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    window._reader_action.trigger()
    qapp.processEvents()
    assert calls == [(True, book, True), "exec"]

    # The next open starts in the directory of the last chosen book.
    second_picker_calls: list[tuple] = []

    def fake_picker_second(*args, **kwargs):
        second_picker_calls.append((args, kwargs))
        return ("", "")

    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_picker_second)
    window._reader_action.trigger()
    qapp.processEvents()
    assert second_picker_calls[0][0][2] == str(book.parent)


def test_main_window_reader_button_retranslates_with_language(
    qapp, monkeypatch, reader_window
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    window, _context = reader_window
    picks: list[tuple] = []

    def fake_picker(*args, **kwargs):
        picks.append(args)
        return ("", "")

    class UnusedReaderDialog:
        def __init__(self, *args, **kwargs) -> None:
            raise AssertionError("must not be constructed when the picker is cancelled")

    monkeypatch.setattr(main_window_module, "ReaderDialog", UnusedReaderDialog)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_picker)

    assert window.set_language("en") is True
    qapp.processEvents()
    assert window._reader_action.text() == "Reader…"
    assert window._reader_action.toolTip().startswith(
        "Open TXT, EPUB, DOCX, PDF, or CBZ/ZIP comics"
    )

    window._reader_action.trigger()
    qapp.processEvents()
    assert picks[-1][1] == "Open a book or comic"
    assert picks[-1][3] == ("Books & comics (*.txt *.epub *.docx *.pdf *.cbz *.zip);;All files (*)")

    assert window.set_language("zh_CN") is True
    qapp.processEvents()
    assert window._reader_action.text() == "阅读器…"
    window._reader_action.trigger()
    qapp.processEvents()
    assert picks[-1][1] == "打开电子书或漫画"


def test_reader_jump_locates_query_and_highlights_then_clears_on_chapter_change(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path, "jump-home")
    path = _write_epub_with_toc(tmp_path / "跳转.epub")
    content = load_book(path)
    query = "第二章第 20 段内容"
    expected = locate_in_book(content, query)
    assert expected is not None and expected[0] == 1
    dialog = _show(ReaderDialog(context, path, jump_query=query, jump_char=None), qapp)
    try:
        assert dialog.chapter_index == 1
        selections = dialog._text_edit.extraSelections()
        assert len(selections) == 1
        assert selections[0].format.background().color() == QColor(token_color("signal"))
        assert selections[0].cursor.selectedText()
        assert dialog._text_edit.verticalScrollBar().value() > 0
        # Jumping in does not write a position before the user scrolls or closes.
        assert _saved(context, path) is None
        dialog._go_chapter_to(0)
        qapp.processEvents()
        assert dialog.chapter_index == 0
        assert dialog._text_edit.extraSelections() == []
    finally:
        _dispose(dialog, qapp)


def test_reader_jump_highlights_every_match_up_to_cap(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path, "jump-many-home")
    path = tmp_path / "多命中.txt"
    path.write_text("marker line\n" * 220, encoding="utf-8")
    dialog = _show(ReaderDialog(context, path, jump_query="marker", jump_char=1200), qapp)
    try:
        selections = dialog._text_edit.extraSelections()
        assert len(selections) == 220
        assert dialog._text_edit.verticalScrollBar().value() > 0
    finally:
        _dispose(dialog, qapp)
