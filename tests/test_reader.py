"""Tests for TXT/EPUB/CBZ parsing and reading-position persistence (schema v16)."""

from __future__ import annotations

import os
import zipfile
from contextlib import closing
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from comic_fixtures import COMIC_FIXTURE_SPECS, write_comic_fixture, write_invalid_archive
from PIL import Image, UnidentifiedImageError

from media_library.app import bootstrap
from media_library.comic_layout import (
    build_comic_spreads,
    comic_spread_index,
    fit_comic_size,
    spread_natural_size,
    visual_page_order,
)
from media_library.database import Database
from media_library.reader import (
    BookChapter,
    BookContent,
    ReadableFile,
    ReaderError,
    ReadingPosition,
    ReadingPositions,
    TocEntry,
    comic_locator,
    decode_text,
    discover_readable_files,
    find_reading_position,
    load_book,
    load_comic,
    load_epub,
    load_txt,
    locate_in_book,
    normalize_reading_path,
    pdf_locator,
    probe_comic_page_sizes,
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


def test_load_txt_rejects_files_over_the_safety_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("media_library.reader_models.MAX_TXT_BYTES", 8)
    path = tmp_path / "too-large.txt"
    path.write_bytes(b"123456789")
    with pytest.raises(ReaderError, match="安全读取上限"):
        load_txt(path)
    path.write_bytes(b"12345678")
    assert load_txt(path).text == "12345678"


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


def test_archive_reads_reject_oversized_members(tmp_path: Path, monkeypatch) -> None:
    import media_library.reader_comic as reader_comic_module
    import media_library.reader_epub as reader_epub_module

    epub = _write_epub(
        tmp_path / "oversized-chapter.epub",
        spine='<itemref idref="ch1"/>',
        chapters={
            "OEBPS/chapter1.xhtml": ("<html><body><p>" + ("word " * 200) + "</p></body></html>")
        },
    )
    monkeypatch.setattr(reader_epub_module, "_MAX_EPUB_CHAPTER_BYTES", 64)
    with pytest.raises(ReaderError):
        load_epub(epub)

    comic = _write_comic(tmp_path / "oversized-page.cbz", ["1.png"])
    monkeypatch.setattr(reader_comic_module, "_MAX_COMIC_PAGE_BYTES", 4)
    with pytest.raises(ReaderError):
        read_comic_page(comic, "1.png")


def test_epub_rejects_too_many_archive_entries(tmp_path: Path, monkeypatch) -> None:
    import media_library.reader_epub as reader_epub_module

    epub = _write_epub(tmp_path / "too-many-entries.epub")
    monkeypatch.setattr(reader_epub_module, "_MAX_EPUB_ENTRIES", 4)
    with pytest.raises(ReaderError, match="条目过多"):
        load_epub(epub)


def test_epub_rejects_encrypted_archive_members(tmp_path: Path) -> None:
    epub = _write_epub(tmp_path / "encrypted-member.epub")
    data = bytearray(epub.read_bytes())
    central_header = data.find(b"PK\x01\x02")
    assert central_header >= 0
    flags = int.from_bytes(data[central_header + 8 : central_header + 10], "little") | 0x1
    data[central_header + 8 : central_header + 10] = flags.to_bytes(2, "little")
    epub.write_bytes(data)
    with pytest.raises(ReaderError, match="已加密"):
        load_epub(epub)


def test_epub_rejects_total_chapter_bytes_limit(tmp_path: Path, monkeypatch) -> None:
    import media_library.reader_epub as reader_epub_module

    epub = _write_epub(tmp_path / "total-chapter-limit.epub")
    monkeypatch.setattr(reader_epub_module, "_MAX_EPUB_TOTAL_CHAPTER_BYTES", 100)
    with pytest.raises(ReaderError, match="正文总大小"):
        load_epub(epub)


def test_ncx_toc_parses_deep_nesting_without_recursion_errors(tmp_path: Path) -> None:
    depth = 1200
    opf = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Deep</dc:title></metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx"><itemref idref="c1"/></spine>
</package>
"""
    opened = "".join(
        f'<navPoint id="p{index}"><navLabel><text>L{index}</text></navLabel>'
        f'<content src="chapter1.xhtml"/>'
        for index in range(depth)
    )
    ncx = (
        '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">'
        f"<navMap>{opened}{'</navPoint>' * depth}</navMap></ncx>"
    )
    chapters = {
        "OEBPS/toc.ncx": ncx.encode(),
        "OEBPS/chapter1.xhtml": b"<html><body><p>Body</p></body></html>",
    }
    content = load_epub(_write_epub(tmp_path / "deep.epub", opf=opf, chapters=chapters))
    assert len(content.toc) == 65  # parser stops descending after 64 nested levels
    assert content.toc[0].title == "L0"
    assert content.toc[-1].title == "L64"
    assert content.toc[-1].level == 4


def test_load_book_rejects_unsupported_extensions(tmp_path: Path) -> None:
    with pytest.raises(ReaderError):
        load_book(tmp_path / "archive.cbr")
    with pytest.raises(ReaderError):
        load_book(tmp_path / "noextension")


# --------------------------------------------------------------------- DOCX


_DOCX_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _write_docx(path: Path, body: str, *, extra_entries: dict[str, bytes] | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_DOCX_NS}"><w:body>{body}</w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)
        for name, data in (extra_entries or {}).items():
            archive.writestr(name, data)
    return path


def test_load_docx_headings_paragraphs_lists_tables_and_chinese(tmp_path: Path) -> None:
    path = _write_docx(
        tmp_path / "示例文档.docx",
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>第一章 起点</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>你好，世界。</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>追加</w:t></w:r>"
        "<w:r><w:br/></w:r><w:r><w:t>第二行</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/></w:numPr></w:pPr>'
        "<w:r><w:t>第一项</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>名称</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>值</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>数量</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>三</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>第二节</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>结尾内容。</w:t></w:r></w:p>",
    )
    content = load_book(path)
    assert content.kind == "docx"
    assert content.title == "示例文档"
    assert [chapter.title for chapter in content.chapters] == ["第一章 起点", "第二节"]
    first = content.chapters[0].text
    assert "你好，世界。 追加" in first
    assert "第二行" in first
    assert "- 第一项" in first
    assert "名称 | 值" in first
    assert "数量 | 三" in first
    assert content.chapters[1].text == "结尾内容。"
    assert content.toc == (
        TocEntry(title="第一章 起点", chapter=0, level=0),
        TocEntry(title="第二节", chapter=1, level=1),
    )


def test_load_docx_without_headings_and_list_uses_single_chapter(tmp_path: Path) -> None:
    path = _write_docx(
        tmp_path / "无标题.docx",
        "<w:p><w:r><w:t>第一段</w:t></w:r></w:p>"
        "<w:p><w:pPr><w:numPr/></w:pPr><w:r><w:t>列表项</w:t></w:r></w:p>",
    )
    content = load_book(path)
    assert content.kind == "docx"
    assert len(content.chapters) == 1
    assert content.chapters[0].title == ""
    assert "第一段" in content.chapters[0].text
    assert "- 列表项" in content.chapters[0].text
    assert content.toc == ()


def test_load_docx_missing_main_document_and_bad_archives(tmp_path: Path) -> None:
    missing = tmp_path / "missing.docx"
    with zipfile.ZipFile(missing, "w") as archive:
        archive.writestr("word/other.xml", "<x/>")
    with pytest.raises(ReaderError, match=r"word/document\.xml"):
        load_book(missing)

    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip at all")
    with pytest.raises(ReaderError, match="DOCX"):
        load_book(broken)

    malformed = tmp_path / "malformed.docx"
    with zipfile.ZipFile(malformed, "w") as archive:
        archive.writestr("word/document.xml", "<w:document><w:body><w:p>")
    with pytest.raises(ReaderError, match="DOCX 主文档"):
        load_book(malformed)

    doctype = tmp_path / "doctype.docx"
    with zipfile.ZipFile(doctype, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<!DOCTYPE foo [<!ENTITY x "boom">]><w:document><w:body/></w:document>',
        )
    with pytest.raises(ReaderError, match="不支持的声明"):
        load_book(doctype)


def test_load_docx_rejects_archive_size_entry_count_and_text_limits(
    tmp_path: Path, monkeypatch
) -> None:
    from media_library import reader_docx as reader_module

    path = _write_docx(tmp_path / "bomb.docx", "<w:p><w:r><w:t>内容</w:t></w:r></w:p>")
    monkeypatch.setattr(reader_module, "_MAX_DOCX_TOTAL_UNCOMPRESSED", 64)
    with pytest.raises(ReaderError, match="解压后大小"):
        load_book(path)

    monkeypatch.setattr(reader_module, "_MAX_DOCX_TOTAL_UNCOMPRESSED", 1024 * 1024)
    monkeypatch.setattr(reader_module, "_MAX_DOCX_ENTRIES", 1)
    with pytest.raises(ReaderError, match="条目过多"):
        load_book(path)

    monkeypatch.setattr(reader_module, "_MAX_DOCX_ENTRIES", 2048)
    monkeypatch.setattr(reader_module, "_MAX_DOCX_TEXT_CHARS", 1)
    with pytest.raises(ReaderError, match="文本超过了安全读取上限"):
        load_book(path)


def test_docx_is_discoverable_as_a_readable_book(tmp_path: Path) -> None:
    from media_library.reader import READER_EXTENSIONS

    assert "docx" in READER_EXTENSIONS
    home = tmp_path / "docx-home"
    book = _write_docx(home / "音声" / "小说.docx", "<w:p><w:r><w:t>正文</w:t></w:r></w:p>")
    context = bootstrap(home, console_log=False)
    context.library.scan(["voice"])
    item = context.library.list_items("voice")[0]
    assert item.kind == "docx"
    assert discover_readable_files(item) == [ReadableFile(path=book, relative_path="小说.docx")]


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


@pytest.mark.parametrize("case", sorted(COMIC_FIXTURE_SPECS))
def test_synthetic_comic_fixture_loads_with_declared_pages(tmp_path: Path, case: str) -> None:
    fixture = write_comic_fixture(tmp_path, case)
    content = load_comic(fixture.path)
    assert content.kind == "comic"
    assert content.title == fixture.spec.name
    assert content.pages == fixture.page_names
    assert content.page_count == len(fixture.spec.pages)
    assert [index for group in fixture.spec.expected_spreads for index in group] == list(
        range(content.page_count)
    )
    assert all(group for group in fixture.spec.expected_spreads)


def test_synthetic_comic_fixture_pages_preserve_size_and_corruption(tmp_path: Path) -> None:
    for case, spec in COMIC_FIXTURE_SPECS.items():
        fixture = write_comic_fixture(tmp_path, case)
        for index, (page_name, page) in enumerate(zip(fixture.page_names, spec.pages, strict=True)):
            data = read_comic_page(fixture.path, page_name)
            if index in spec.corrupt_indices:
                assert page.corrupt
                with pytest.raises(UnidentifiedImageError):
                    Image.open(BytesIO(data)).verify()
            else:
                with Image.open(BytesIO(data)) as image:
                    assert image.size == (page.width, page.height)
                    assert image.format == "PNG"

    bad_archive = write_invalid_archive(tmp_path)
    with pytest.raises(ReaderError):
        load_comic(bad_archive)


# --------------------------------------------------------------------- positions


def _database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26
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
    assert reopened.initialize() == 26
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
    with pytest.raises(ValueError):
        store.save(book, text_locator(0, 1), 10**400)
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


# --------------------------------------------------------------------- EPUB TOC (v17)


_NAV_OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>导航之书</dc:title></metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="text/chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>
"""

_NAV_DOC = """<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<body>
<nav epub:type="landmarks"><ol><li><a href="chapter1.xhtml">Landmark</a></li></ol></nav>
<nav epub:type="toc"><ol>
  <li><a href="chapter1.xhtml">第一章</a>
    <ol><li><a href="chapter1.xhtml#s1">第一节</a></li></ol>
  </li>
  <li><a href="text/chapter2.xhtml">第二章</a></li>
  <li><a href="missing.xhtml">找不到的目标</a></li>
</ol></nav>
</body></html>
"""


def _nav_chapters() -> dict[str, bytes]:
    return {
        "OEBPS/chapter1.xhtml": (
            "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>第一章</h1><p>甲</p></body></html>"
        ).encode(),
        "OEBPS/text/chapter2.xhtml": (
            "<html xmlns='http://www.w3.org/1999/xhtml'><body><h2>第二章</h2><p>乙</p></body></html>"
        ).encode(),
        "OEBPS/nav.xhtml": _NAV_DOC.encode(),
    }


def test_load_epub_prefers_nav_document_toc_with_levels_and_fragments(tmp_path: Path) -> None:
    path = _write_epub(tmp_path / "nav.epub", opf=_NAV_OPF, chapters=_nav_chapters())
    content = load_epub(path)
    assert content.toc == (
        TocEntry(title="第一章", chapter=0, level=0),
        TocEntry(title="第一节", chapter=0, level=1),
        TocEntry(title="第二章", chapter=1, level=0),
    )


def test_load_epub_nav_falls_back_to_first_nav_with_entries(tmp_path: Path) -> None:
    nav = (
        "<html xmlns='http://www.w3.org/1999/xhtml'><body>"
        "<nav><ol><li><a href='chapter1.xhtml'>甲</a></li>"
        "<li><a href='text/chapter2.xhtml'>乙</a></li></ol></nav>"
        "</body></html>"
    )
    chapters = _nav_chapters()
    chapters["OEBPS/nav.xhtml"] = nav.encode()
    content = load_epub(_write_epub(tmp_path / "nav-plain.epub", opf=_NAV_OPF, chapters=chapters))
    assert [(entry.title, entry.chapter) for entry in content.toc] == [("甲", 0), ("乙", 1)]


def test_load_epub_reads_ncx_toc_when_no_nav_document_exists(tmp_path: Path) -> None:
    opf = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>旧书</dc:title></metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="text/chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx"><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>
"""
    ncx = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <navMap>
    <navPoint id="p1" playOrder="1"><navLabel><text>序章</text></navLabel>
      <content src="chapter1.xhtml"/>
      <navPoint id="p1a" playOrder="2"><navLabel><text>序章 一</text></navLabel>
        <content src="chapter1.xhtml#a"/></navPoint>
    </navPoint>
    <navPoint id="p2" playOrder="3"><navLabel><text>终章</text></navLabel>
      <content src="text/chapter2.xhtml"/></navPoint>
  </navMap>
</ncx>
"""
    chapters = _nav_chapters()
    del chapters["OEBPS/nav.xhtml"]
    chapters["OEBPS/toc.ncx"] = ncx.encode()
    content = load_epub(_write_epub(tmp_path / "ncx.epub", opf=opf, chapters=chapters))
    assert content.toc == (
        TocEntry(title="序章", chapter=0, level=0),
        TocEntry(title="序章 一", chapter=0, level=1),
        TocEntry(title="终章", chapter=1, level=0),
    )


def test_load_epub_toc_falls_back_to_chapter_titles_or_stays_empty(tmp_path: Path) -> None:
    multi = load_epub(_write_epub(tmp_path / "fallback.epub"))
    # Spine order is ch2 then ch1; both have non-empty headings.
    assert multi.toc == (
        TocEntry(title="Chapter Two", chapter=0, level=0),
        TocEntry(title="第一章", chapter=1, level=0),
    )

    single = load_epub(
        _write_epub(
            tmp_path / "single.epub",
            spine='<itemref idref="ch1"/>',
            chapters={
                "OEBPS/chapter1.xhtml": (
                    "<html><body><h1>唯一一章</h1><p>正文</p></body></html>"
                ).encode()
            },
        )
    )
    assert single.toc == ()

    txt = load_txt(_write_txt(tmp_path / "plain.txt", "一行"))
    assert txt.toc == ()


def _write_txt(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------- readable files


def _voice_context(tmp_path: Path):
    home = tmp_path / "home"
    root = home / "音声"
    files = {
        "合集/a.txt": "甲",
        "合集/第2卷.epub": "x",
        "合集/第10卷.epub": "x",
        "合集/子目录/附录.cbz": "x",
        "合集/子目录/插图.png": "x",
        "合集/.hidden/隐藏.txt": "x",
        "合集/__MACOSX/附带.txt": "x",
        "单本.txt": "乙",
    }
    for relative, data in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8")
    context = bootstrap(home, console_log=False)
    context.library.scan(["voice"])
    items = {item.name: item for item in context.library.list_items("voice")}
    return context, root, items


def test_discover_readable_files_for_file_and_folder_items(tmp_path: Path) -> None:
    context, root, items = _voice_context(tmp_path)
    single = items["单本.txt"]
    assert single.kind == "txt"
    assert discover_readable_files(single) == [
        ReadableFile(path=root / "单本.txt", relative_path="单本.txt")
    ]

    folder = items["合集"]
    assert folder.kind == "folder"
    found = discover_readable_files(folder)
    assert [entry.relative_path for entry in found] == [
        "a.txt",
        "子目录/附录.cbz",
        "第2卷.epub",
        "第10卷.epub",
    ]
    assert all(entry.path.is_file() for entry in found)
    assert discover_readable_files(folder, limit=1) == found[:1]
    assert discover_readable_files(folder, limit=2) == found[:2]
    assert discover_readable_files(folder, limit=3) == found[:3]

    missing = replace(single, availability="missing")
    assert discover_readable_files(missing) == []
    folder_path = root / "合集"
    (folder_path / "a.txt").unlink()
    (root / "单本.txt").unlink()
    assert [entry.relative_path for entry in discover_readable_files(items["合集"])] == [
        "子目录/附录.cbz",
        "第2卷.epub",
        "第10卷.epub",
    ]
    assert discover_readable_files(items["单本.txt"]) == []


def test_discover_readable_files_skips_games_folders(tmp_path: Path) -> None:
    home = tmp_path / "home"
    game = home / "游戏" / "某游戏"
    game.mkdir(parents=True)
    (game / "readme.txt").write_text("说明", encoding="utf-8")
    (game / "game.exe").write_text("x", encoding="utf-8")
    context = bootstrap(home, console_log=False)
    context.library.scan(["games"])
    items = {item.name: item for item in context.library.list_items("games")}
    assert discover_readable_files(items["某游戏"]) == []
    assert discover_readable_files(items["某游戏"], limit=1) == []


# --------------------------------------------------------------------- item-linked positions (v21)


def _item_positions_context(tmp_path: Path):
    context, root, items = _voice_context(tmp_path)
    store = ReadingPositions(context.database)
    return context, root, items, store


def _stamp(context, path_key: str, stamp: str) -> None:
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE reading_positions SET updated_at = ? WHERE path_key = ?", (stamp, path_key)
        )
        connection.commit()


def test_save_for_item_roundtrip_and_list_recent_joins_library_items(tmp_path: Path) -> None:
    context, root, items, store = _item_positions_context(tmp_path)
    folder = items["合集"]
    single = items["单本.txt"]
    book_in_folder = root / "合集" / "第2卷.epub"
    book_file = root / "单本.txt"
    standalone = tmp_path / "外面.txt"

    folder_pos = store.save_for_item(
        folder.id, "第2卷.epub", book_in_folder, text_locator(0, 10), 20.0
    )
    file_pos = store.save_for_item(single.id, "单本.txt", book_file, text_locator(0, 5), 60.0)
    outside_pos = store.save(standalone, text_locator(0, 1), 5.0)
    assert folder_pos.item_id == folder.id and folder_pos.relative_path == "第2卷.epub"
    assert file_pos.item_id == single.id and file_pos.relative_path == "单本.txt"
    assert outside_pos.item_id is None and outside_pos.relative_path == ""
    assert folder_pos.is_library_item is True
    assert outside_pos.is_library_item is False

    found = store.get_for_item(folder.id, "第2卷.epub")
    assert found is not None and found.path_key == _key(book_in_folder)
    assert found.locator == text_locator(0, 10) and found.percent == 20.0
    assert store.get(book_in_folder) == found
    assert store.get_for_item(folder.id, "别的.epub") is None
    assert store.get_for_item(folder.id, "") is None
    assert store.get_for_item(True, "第2卷.epub") is None  # type: ignore[arg-type]
    assert store.get_for_item("1", "第2卷.epub") is None  # type: ignore[arg-type]

    _stamp(context, folder_pos.path_key, "2026-12-18T10:00:00+00:00")
    _stamp(context, file_pos.path_key, "2026-12-18T11:00:00+00:00")
    _stamp(context, _key(standalone), "2026-12-18T12:00:00+00:00")

    recent = store.list_recent()
    assert [row.path_key for row in recent] == [
        _key(standalone),
        _key(book_file),
        _key(book_in_folder),
    ]
    outside, file_row, folder_row = recent
    assert outside.title is None and outside.category is None and outside.root_id is None
    assert outside.item_missing is False and outside.item_id is None

    assert file_row.item_id == single.id
    assert file_row.title == single.effective_title
    assert file_row.category == "voice" and file_row.root_id == single.root_id
    assert file_row.item_missing is False

    assert folder_row.item_id == folder.id
    assert folder_row.title == f"{folder.effective_title} / 第2卷"
    assert folder_row.category == "voice" and folder_row.root_id == folder.root_id
    assert folder_row.relative_path == "第2卷.epub"


def _key(path: Path) -> str:
    return normalize_reading_path(path)


def test_save_for_item_adopts_existing_path_row_and_replaces_moved_path(tmp_path: Path) -> None:
    context, root, items, store = _item_positions_context(tmp_path)
    folder = items["合集"]
    book = root / "合集" / "a.txt"
    legacy = store.save(book, text_locator(0, 3), 33.0)
    assert legacy.item_id is None

    adopted = store.save_for_item(folder.id, "a.txt", book, text_locator(0, 4), 44.0)
    assert adopted.item_id == folder.id and adopted.relative_path == "a.txt"
    assert len(store.list_recent()) == 1
    row = store.get(book)
    assert row is not None and row.item_id == folder.id and row.locator == text_locator(0, 4)

    # After the root moved, the same item + relative path saves at a new path
    # and the stale absolute-path row is replaced instead of duplicated.
    moved = tmp_path / "moved" / "合集" / "a.txt"
    moved.parent.mkdir(parents=True)
    moved.write_text("甲", encoding="utf-8")
    moved_pos = store.save_for_item(folder.id, "a.txt", moved, text_locator(1, 2), 55.0)
    assert moved_pos.path_key == normalize_reading_path(moved)
    rows = store.list_recent()
    assert [row.path_key for row in rows] == [normalize_reading_path(moved)]
    assert store.get(book) is None
    assert store.get_for_item(folder.id, "a.txt") is not None

    store.clear_for_item(folder.id, "a.txt")
    assert store.get_for_item(folder.id, "a.txt") is None
    assert store.get(moved) is None


def test_save_for_item_validates_arguments_and_cascades_on_item_delete(tmp_path: Path) -> None:
    context, root, items, store = _item_positions_context(tmp_path)
    single = items["单本.txt"]
    book = root / "单本.txt"
    with pytest.raises(ValueError):
        store.save_for_item(True, "单本.txt", book, text_locator(0, 1), 1.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        store.save_for_item(single.id, "  ", book, text_locator(0, 1), 1.0)
    with pytest.raises(ValueError):
        store.save_for_item(single.id, "单本.txt", book, "  ", 1.0)
    with pytest.raises(ValueError):
        store.save_for_item(single.id, "单本.txt", book, text_locator(0, 1), float("nan"))
    with pytest.raises(ValueError):
        store.save_for_item(single.id, "单本.txt", book, text_locator(0, 1), True)
    assert store.list_recent() == []

    store.save_for_item(single.id, "单本.txt", book, text_locator(0, 1), 10.0)
    with closing(context.database.connect()) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        connection.execute("DELETE FROM library_items WHERE id = ?", (single.id,))
        connection.commit()
        assert connection.execute("SELECT COUNT(*) FROM reading_positions").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_locate_in_book_maps_offsets_and_prefers_nearest_match() -> None:
    from media_library.text_sources import normalize_text

    first = "Alpha needle sits here."
    second_norm = normalize_text("intro line\n\nneedle first\n\nfiller needle second")
    second_raw = "intro line\n\nneedle first\n\nfiller needle second"
    content = BookContent(
        path=Path("book.epub"),
        kind="epub",
        title="Book",
        chapters=(BookChapter("One", first), BookChapter("Two", second_raw)),
    )
    combined = normalize_text(first) + "\n\n" + normalize_text(second_raw)
    assert combined.endswith(second_norm)
    target = combined.casefold().rfind("needle")
    located = locate_in_book(content, "NEEDLE", target)
    assert located is not None
    chapter, char = located
    assert chapter == 1
    assert second_raw.casefold().find("needle", char) == char
    assert char == second_raw.casefold().rfind("needle")
    assert locate_in_book(content, "needle") == (0, first.casefold().find("needle"))
    out_of_range = locate_in_book(content, "needle", 10_000)
    assert out_of_range is not None and out_of_range[0] == 1
    assert locate_in_book(content, "", 5) is not None
    assert locate_in_book(content, "", None) is None
    comic = BookContent(path=Path("c.cbz"), kind="comic", title="C", pages=("1.png",))
    assert locate_in_book(comic, "needle", 0) is None
    empty = BookContent(
        path=Path("e.epub"), kind="epub", title="E", chapters=(BookChapter("", "  "),)
    )
    assert locate_in_book(empty, "needle", 0) is None


# --------------------------------------------------------------------- N-02 comic layout


@pytest.mark.parametrize(
    ("case", "layout", "expected"),
    [
        ("two_page", "double", ((0, 1),)),
        ("cover_offset", "manga_double", ((0,), (1, 2), (3, 4))),
        ("odd_tail", "double", ((0, 1), (2, 3), (4,))),
        ("wide_spread", "double", ((0,), (1,), (2, 3))),
        ("rtl", "double", ((0, 1), (2, 3))),
        ("webtoon", "single", ((0,), (1,), (2,), (3,), (4,))),
    ],
)
def test_comic_layout_pairs_fixture_pages(
    tmp_path: Path, case: str, layout: str, expected: tuple[tuple[int, ...], ...]
) -> None:
    fixture = write_comic_fixture(tmp_path, case)
    sizes = probe_comic_page_sizes(fixture.path, fixture.page_names)
    assert len(sizes) == len(fixture.spec.pages)
    assert all(size is not None for size in sizes)
    for size, page in zip(sizes, fixture.spec.pages, strict=True):
        assert size == (page.width, page.height)
    spreads = build_comic_spreads(len(fixture.page_names), sizes, layout)
    assert spreads == expected
    if case in {"cover_offset", "odd_tail", "wide_spread", "rtl"}:
        assert expected == fixture.spec.expected_spreads
    assert comic_spread_index(spreads, len(fixture.page_names) - 1) == len(spreads) - 1


def test_comic_layout_visual_order_fit_and_unknown_sizes(tmp_path: Path) -> None:
    assert visual_page_order((0, 1), "ltr") == (0, 1)
    assert visual_page_order((0, 1), "rtl") == (1, 0)
    assert visual_page_order((2,), "rtl") == (2,)
    assert fit_comic_size(800, 1200, 1000, 600, "height") == (400, 600)
    assert fit_comic_size(800, 1200, 1000, 600, "width") == (1000, 1500)
    assert fit_comic_size(800, 1200, 1000, 600, "original") == (800, 1200)
    assert spread_natural_size([(600, 800), (600, 800)], (0, 1)) == (1200, 800)
    assert spread_natural_size([(600, 800), None], (0, 1)) is None
    assert build_comic_spreads(3, [None, None, None], "double") == ((0, 1), (2,))
    assert build_comic_spreads(0, [], "double") == ()

    broken = write_comic_fixture(tmp_path, "broken_page")
    sizes = probe_comic_page_sizes(broken.path, broken.page_names)
    assert sizes[0] == (600, 800)
    assert sizes[1] is None
    assert sizes[2] == (600, 800)
    assert build_comic_spreads(3, sizes, "double") == ((0, 1), (2,))
    assert build_comic_spreads(3, sizes, "manga_double") == ((0,), (1, 2))


def test_comic_locator_keeps_paged_shape_and_round_trips_scroll_ratio() -> None:
    import json

    assert json.loads(comic_locator(2)) == {"kind": "comic", "index": 2}
    payload = json.loads(comic_locator(3, 0.25))
    assert payload == {"kind": "comic", "index": 3, "scroll_ratio": 0.25}
    assert json.loads(comic_locator(1, 2.5))["scroll_ratio"] == 1.0
    assert json.loads(comic_locator(1, -3))["scroll_ratio"] == 0.0
    assert json.loads(comic_locator(1, float("nan")))["scroll_ratio"] == 0.0
    assert json.loads(comic_locator(1, float("inf")))["scroll_ratio"] == 0.0
    assert json.loads(comic_locator(1, 10**400))["scroll_ratio"] == 0.0
    assert json.loads(pdf_locator(1, float("nan")))["ratio"] == 0.0
    assert json.loads(pdf_locator(1, 10**400))["ratio"] == 0.0


def test_reader_coerce_ratio_clamps_and_rejects_non_finite_values() -> None:
    from media_library.ui.reader_view_base import coerce_ratio

    assert coerce_ratio(0.25) == 0.25
    assert coerce_ratio(-1) == 0.0
    assert coerce_ratio(2) == 1.0
    assert coerce_ratio(float("nan")) is None
    assert coerce_ratio(float("inf")) is None
    assert coerce_ratio(10**400) is None
    assert coerce_ratio(True) is None
    assert coerce_ratio("0.5") is None
    assert coerce_ratio(None) is None
