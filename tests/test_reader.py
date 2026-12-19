"""Tests for TXT/EPUB/CBZ parsing and reading-position persistence (schema v16)."""

from __future__ import annotations

import os
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from media_library.database import Database
from media_library.reader import (
    BookChapter,
    BookContent,
    ReaderError,
    ReadingPosition,
    ReadingPositions,
    comic_locator,
    decode_text,
    find_reading_position,
    load_book,
    load_comic,
    load_epub,
    load_txt,
    normalize_reading_path,
    read_comic_page,
    save_reading_position,
    text_locator,
)

# --------------------------------------------------------------------- TXT


def test_decode_text_utf8_bom_and_line_endings() -> None:
    data = "\ufeff第一行\r\n第二行\r第三行".encode()
    assert decode_text(data) == "第一行\n第二行\n第三行"
    assert decode_text(b"") == ""


def test_decode_text_accepts_gb18030() -> None:
    text = "中文测试：编码回退"
    data = text.encode("gb18030")
    with pytest.raises(UnicodeDecodeError):
        data.decode("utf-8")
    assert decode_text(data) == text


def test_decode_text_accepts_utf16_with_bom_before_gb18030() -> None:
    text = "UTF-16 文本 with ascii"
    data = text.encode("utf-16")
    # gb18030 would "succeed" on this byte stream with mojibake; the BOM must win.
    assert decode_text(data) == text
    be_data = b"\xfe\xff" + text.encode("utf-16-be")
    assert decode_text(be_data) == text


def test_decode_text_raises_reader_error_when_all_encodings_fail() -> None:
    with pytest.raises(ReaderError):
        decode_text(b"\xff")
    with pytest.raises(ReaderError):
        decode_text("中文".encode("gb18030"), ("utf-8",))


def test_load_txt_reads_text_and_title(tmp_path: Path) -> None:
    path = tmp_path / "我的小说.txt"
    path.write_bytes("\ufeff第一章\r\n正文内容".encode())
    content = load_book(path)
    assert content.kind == "txt"
    assert content.title == "我的小说"
    assert content.path == path
    assert content.chapters == (BookChapter(title="", text="第一章\n正文内容"),)
    assert content.text == "第一章\n正文内容"
    assert content.is_empty is False
    assert content.is_comic is False


def test_load_txt_empty_file_is_empty_content(tmp_path: Path) -> None:
    path = tmp_path / "空书.txt"
    path.write_text("", encoding="utf-8")
    content = load_txt(path)
    assert content.is_empty is True
    assert content.chapters == (BookChapter(title="", text=""),)


def test_load_txt_missing_file_raises_reader_error(tmp_path: Path) -> None:
    with pytest.raises(ReaderError):
        load_txt(tmp_path / "missing.txt")


# --------------------------------------------------------------------- EPUB

_CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def _write_epub(
    path: Path,
    *,
    title: str = "合成之书",
    manifest_extra: str = "",
    spine: str = '<itemref idref="ch2"/><itemref idref="ch1"/>',
    chapters: dict[str, bytes] | None = None,
    container: str | None = _CONTAINER,
    opf: str | None = None,
) -> Path:
    chapter_files = (
        chapters
        if chapters is not None
        else {
            "OEBPS/chapter1.xhtml": (
                "<html xmlns='http://www.w3.org/1999/xhtml'><head><title>Head 1</title></head>"
                "<body><h1>第一章</h1><p>Hello <b>world</b>.</p><p>第二段&#160;保留</p>"
                "<p>第三段</p></body></html>"
            ).encode(),
            "OEBPS/text/chapter2.xhtml": (
                b"<html xmlns='http://www.w3.org/1999/xhtml'><body>"
                b"<h2>Chapter Two</h2><div>line one<br/>line two</div><p>A &amp; B</p>"
                b"</body></html>"
            ),
        }
    )
    package = (
        opf
        or f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{title}</dc:title>
  </metadata>
  <manifest>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="text/chapter2.xhtml" media-type="application/xhtml+xml"/>
    <item id="css" href="style.css" media-type="text/css"/>
    {manifest_extra}
  </manifest>
  <spine>{spine}</spine>
</package>
"""
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        if container is not None:
            archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", package)
        for name, data in chapter_files.items():
            archive.writestr(name, data)
    return path


def test_load_epub_reads_container_opf_spine_and_extracts_paragraphs(tmp_path: Path) -> None:
    path = _write_epub(tmp_path / "合成.epub")
    content = load_book(path)
    assert content.kind == "epub"
    assert content.title == "合成之书"
    assert [chapter.title for chapter in content.chapters] == ["Chapter Two", "第一章"]
    second, first = content.chapters
    assert "line one\n\nline two" in second.text
    assert "A & B" in second.text
    assert "Hello world." in first.text
    assert "第二段 保留" in first.text
    # Block elements become blank-line separated paragraphs, not one run-on line.
    assert "Hello world.\n\n第二段 保留\n\n第三段" in first.text
    assert "\xa0" not in first.text
    assert content.is_empty is False


def test_load_epub_falls_back_to_html_parser_for_malformed_xhtml(tmp_path: Path) -> None:
    path = _write_epub(
        tmp_path / "lenient.epub",
        spine='<itemref idref="ch1"/>',
        chapters={
            "OEBPS/chapter1.xhtml": (
                "<html><body><h1>容错标题</h1><p>容错段落&nbsp;继续<br>"
                "<b>加粗</b> 文本<p>第二个 &amp; 段落</body></html>"
            ).encode()
        },
    )
    content = load_epub(path)
    assert len(content.chapters) == 1
    chapter = content.chapters[0]
    assert chapter.title == "容错标题"
    assert "容错段落 继续" in chapter.text
    assert "加粗 文本" in chapter.text
    assert "第二个 & 段落" in chapter.text


def test_load_epub_uses_heading_or_document_title_and_skips_empty_chapters(
    tmp_path: Path,
) -> None:
    opf = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>  </dc:title></metadata>
  <manifest>
    <item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>
    <item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
    <item id="b" href="b.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="cover"/><itemref idref="a"/><itemref idref="b"/></spine>
</package>
"""
    path = _write_epub(
        tmp_path / "titles.epub",
        opf=opf,
        chapters={
            "OEBPS/cover.xhtml": b"<html><body><img src='cover.png'/></body></html>",
            "OEBPS/a.xhtml": b"<html><body><p>no heading</p></body></html>",
            "OEBPS/b.xhtml": (
                b"<html><head><title>Doc Title</title></head><body><p>x</p></body></html>"
            ),
        },
    )
    content = load_epub(path)
    # Blank dc:title falls back to the file stem; the image-only cover is skipped.
    assert content.title == "titles"
    assert [chapter.title for chapter in content.chapters] == ["", "Doc Title"]
    assert [chapter.text for chapter in content.chapters] == ["no heading", "x"]


def test_load_epub_without_spine_is_empty_content(tmp_path: Path) -> None:
    opf = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Only Title</dc:title></metadata>
  <manifest/>
  <spine/>
</package>
"""
    path = _write_epub(tmp_path / "empty.epub", opf=opf, chapters={})
    content = load_epub(path)
    assert content.title == "Only Title"
    assert content.chapters == ()
    assert content.is_empty is True


def test_load_epub_missing_container_raises_reader_error(tmp_path: Path) -> None:
    path = _write_epub(tmp_path / "no-container.epub", container=None)
    with pytest.raises(ReaderError):
        load_epub(path)


def test_load_epub_bad_zip_and_missing_parts_raise_reader_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"this is not a zip")
    with pytest.raises(ReaderError):
        load_epub(bad)

    missing_opf = _write_epub(
        tmp_path / "missing-opf.epub",
        container=_CONTAINER.replace("OEBPS/content.opf", "OEBPS/none.opf"),
    )
    with pytest.raises(ReaderError):
        load_epub(missing_opf)

    missing_spine_item = _write_epub(
        tmp_path / "missing-spine-ref.epub", spine='<itemref idref="ghost"/>'
    )
    with pytest.raises(ReaderError):
        load_epub(missing_spine_item)

    missing_chapter = _write_epub(
        tmp_path / "missing-chapter.epub", spine='<itemref idref="ch1"/>', chapters={}
    )
    with pytest.raises(ReaderError):
        load_epub(missing_chapter)

    broken_container = _write_epub(tmp_path / "broken-container.epub", container="<container")
    with pytest.raises(ReaderError):
        load_epub(broken_container)


def test_load_book_rejects_unsupported_extensions(tmp_path: Path) -> None:
    with pytest.raises(ReaderError):
        load_book(tmp_path / "archive.cbr")
    with pytest.raises(ReaderError):
        load_book(tmp_path / "noextension")


# --------------------------------------------------------------------- CBZ / ZIP


def _write_comic(path: Path, names: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, f"data:{name}".encode())
    return path


def test_load_comic_naturally_sorts_images_and_skips_other_entries(tmp_path: Path) -> None:
    path = _write_comic(
        tmp_path / "我的漫画.cbz",
        [
            "page10.png",
            "notes.txt",
            "__MACOSX/._page1.png",
            ".hidden.png",
            "page2.jpg",
            "page1.JPG",
            "folder/page3.webp",
            "folder/page20.WebP",
            "folder/readme.md",
            "folder/",
        ],
    )
    content = load_book(path)
    assert content.kind == "comic"
    assert content.title == "我的漫画"
    assert content.pages == (
        "folder/page3.webp",
        "folder/page20.WebP",
        "page1.JPG",
        "page2.jpg",
        "page10.png",
    )
    assert content.page_count == 5
    assert content.is_comic is True
    assert content.is_empty is False
    assert content.chapters == ()
    assert read_comic_page(path, "page2.jpg") == b"data:page2.jpg"


def test_load_comic_accepts_zip_extension_and_reports_missing_pages(tmp_path: Path) -> None:
    path = _write_comic(tmp_path / "comic.zip", ["1.png", "2.png"])
    content = load_comic(path)
    assert content.kind == "comic"
    assert content.pages == ("1.png", "2.png")
    with pytest.raises(ReaderError):
        read_comic_page(path, "missing.png")


def test_load_comic_rejects_empty_and_broken_archives(tmp_path: Path) -> None:
    empty = _write_comic(tmp_path / "empty.cbz", ["readme.txt"])
    with pytest.raises(ReaderError):
        load_comic(empty)

    nothing = tmp_path / "nothing.cbz"
    with zipfile.ZipFile(nothing, "w"):
        pass
    with pytest.raises(ReaderError):
        load_comic(nothing)

    broken = tmp_path / "broken.cbz"
    broken.write_bytes(b"not a zip archive")
    with pytest.raises(ReaderError):
        load_comic(broken)

    missing = tmp_path / "missing.cbz"
    with pytest.raises(ReaderError):
        load_comic(missing)
    with pytest.raises(ReaderError):
        read_comic_page(broken, "1.png")


# --------------------------------------------------------------------- positions


def _database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 19
    return database


def test_reading_positions_roundtrip_normalises_path_and_upserts(tmp_path: Path) -> None:
    database = _database(tmp_path)
    store = ReadingPositions(database)
    book = tmp_path / "books" / "novel.txt"
    book.parent.mkdir(parents=True)
    book.write_text("hello", encoding="utf-8")

    assert store.get(book) is None
    saved = store.save(book, text_locator(1, 42), 12.5)
    assert isinstance(saved, ReadingPosition)
    assert saved.path_key == normalize_reading_path(book)
    assert saved.locator == '{"kind":"text","chapter":1,"char":42}'
    assert saved.percent == 12.5
    assert saved.updated_at

    # A non-normalised equivalent path and a path string both find the same row.
    equivalent = tmp_path / "books" / ".." / "books" / "novel.txt"
    found = store.get(equivalent)
    assert found is not None
    assert (found.path_key, found.locator, found.percent) == (
        saved.path_key,
        saved.locator,
        12.5,
    )
    assert store.get(str(book)) == found
    assert find_reading_position(database, book) == found

    assert os.path.isabs(saved.path_key)
    assert normalize_reading_path(book) == normalize_reading_path(equivalent)

    updated = save_reading_position(database, book, comic_locator(7), 150.0)
    assert updated.percent == 100.0
    assert updated.locator == comic_locator(7)
    assert store.save(book, comic_locator(0), -5.0).percent == 0.0
    assert len(store.list_recent()) == 1
    assert store.get(book).locator == comic_locator(0)


def test_reading_positions_survive_a_new_database_instance(tmp_path: Path) -> None:
    database = _database(tmp_path)
    book = tmp_path / "book.epub"
    book.write_bytes(b"x")
    ReadingPositions(database).save(book, text_locator(0, 123), 50.0)

    reopened = Database(tmp_path / "library.db")
    assert reopened.initialize() == 19
    found = ReadingPositions(reopened).get(book)
    assert found is not None
    assert found.locator == text_locator(0, 123)
    assert found.percent == 50.0


def test_reading_positions_list_recent_orders_by_updated_at_and_clears(tmp_path: Path) -> None:
    database = _database(tmp_path)
    store = ReadingPositions(database)
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    store.save(first, text_locator(0, 1), 10.0)
    store.save(second, text_locator(0, 2), 20.0)
    with closing(database.connect()) as connection:
        connection.execute(
            "UPDATE reading_positions SET updated_at = ? WHERE path_key = ?",
            ("2026-12-17T10:00:00+00:00", normalize_reading_path(first)),
        )
        connection.execute(
            "UPDATE reading_positions SET updated_at = ? WHERE path_key = ?",
            ("2026-12-17T11:00:00+00:00", normalize_reading_path(second)),
        )
        connection.commit()
    assert [row.path_key for row in store.list_recent()] == [
        normalize_reading_path(second),
        normalize_reading_path(first),
    ]
    assert [row.path_key for row in store.list_recent(limit=1)] == [normalize_reading_path(second)]

    store.clear(second)
    assert store.get(second) is None
    assert [row.path_key for row in store.list_recent()] == [normalize_reading_path(first)]


def test_reading_positions_validate_locator_and_percent(tmp_path: Path) -> None:
    database = _database(tmp_path)
    store = ReadingPositions(database)
    book = tmp_path / "book.txt"
    with pytest.raises(ValueError):
        store.save(book, "   ", 10.0)
    with pytest.raises(ValueError):
        store.save(book, text_locator(0, 1), float("nan"))
    with pytest.raises(ValueError):
        store.save(book, text_locator(0, 1), float("inf"))
    with pytest.raises(ValueError):
        store.save(book, text_locator(0, 1), True)
    assert store.get(book) is None


def test_book_content_defaults_and_helpers() -> None:
    plain = BookContent(
        path=Path("book.txt"),
        kind="txt",
        title="Book",
        chapters=(BookChapter(title="", text="abc"), BookChapter(title="Two", text="defgh")),
    )
    assert plain.text == "abc\n\ndefgh"
    assert plain.total_chars == 8
    assert plain.page_count == 0
    assert plain.is_empty is False
    assert text_locator(-3, -1) == '{"kind":"text","chapter":0,"char":0}'
    assert comic_locator(-2) == '{"kind":"comic","index":0}'
