from __future__ import annotations

import time
import zipfile
from pathlib import Path

from media_library import reader_epub
from media_library.reader import load_epub

_CONTAINER = (
    '<?xml version="1.0"?><container><rootfiles>'
    '<rootfile full-path="OEBPS/content.opf"/></rootfiles></container>'
)


def _write_epub(
    path: Path,
    *,
    manifest_items: str,
    files: dict[str, str | bytes] | None = None,
    spine_toc: str = "",
) -> Path:
    package = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Budget Book</dc:title>
  </metadata>
  <manifest>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
    {manifest_items}
  </manifest>
  <spine{f' toc="{spine_toc}"' if spine_toc else ""}>
    <itemref idref="ch1"/><itemref idref="ch2"/>
  </spine>
</package>
"""
    extra = files or {}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", _CONTAINER)
        archive.writestr("OEBPS/content.opf", package)
        archive.writestr("OEBPS/ch1.xhtml", "<html><body><h1>One</h1><p>A</p></body></html>")
        archive.writestr("OEBPS/ch2.xhtml", "<html><body><h1>Two</h1><p>B</p></body></html>")
        for name, data in extra.items():
            archive.writestr(name, data)
    return path


def test_duplicate_nav_manifest_items_read_and_parse_once(tmp_path: Path, monkeypatch) -> None:
    manifest = "\n".join(
        f'<item id="nav{index}" href="nav.xhtml" '
        'media-type="application/xhtml+xml" properties="nav"/>'
        for index in range(8)
    )
    manifest += '\n<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    nav_entries = "".join(
        f'<li><a href="missing.xhtml#s{index}">Missing {index}</a></li>' for index in range(30_000)
    )
    nav = f'<html><body><nav epub:type="toc"><ol>{nav_entries}</ol></nav></body></html>'
    ncx = (
        '<?xml version="1.0"?><ncx><navMap>'
        '<navPoint id="p1"><navLabel><text>NCX Chapter</text></navLabel>'
        '<content src="ch1.xhtml"/></navPoint>'
        "</navMap></ncx>"
    )
    path = _write_epub(
        tmp_path / "duplicate-nav.epub",
        manifest_items=manifest,
        spine_toc="ncx",
        files={"OEBPS/nav.xhtml": nav, "OEBPS/toc.ncx": ncx},
    )
    read_calls: list[str] = []
    parse_calls: list[str] = []
    original_read = reader_epub._read_toc_member
    original_parse = reader_epub._nav_toc_entries

    def counting_read(*args, **kwargs):
        read_calls.append(str(args[-1]))
        return original_read(*args, **kwargs)

    def counting_parse(*args, **kwargs):
        parse_calls.append(str(args[1]))
        return original_parse(*args, **kwargs)

    monkeypatch.setattr(reader_epub, "_read_toc_member", counting_read)
    monkeypatch.setattr(reader_epub, "_nav_toc_entries", counting_parse)
    started = time.perf_counter()
    content = load_epub(path)
    assert time.perf_counter() - started < 2.0
    assert [entry.title for entry in content.toc] == ["NCX Chapter"]
    assert len(read_calls) == 2
    assert len(parse_calls) == 1


def test_nav_candidate_document_budget(tmp_path: Path, monkeypatch) -> None:
    assert reader_epub.MAX_TOC_DOCUMENTS >= 1
    monkeypatch.setattr(reader_epub, "MAX_TOC_DOCUMENTS", 4)
    manifest = "\n".join(
        f'<item id="nav{index}" href="nav{index}.xhtml" '
        'media-type="application/xhtml+xml" properties="nav"/>'
        for index in range(10)
    )
    files = {
        f"OEBPS/nav{index}.xhtml": "<html><body><nav epub:type='toc'></nav></body></html>"
        for index in range(10)
    }
    path = _write_epub(tmp_path / "nav-budget.epub", manifest_items=manifest, files=files)
    read_calls: list[str] = []
    original_read = reader_epub._read_toc_member

    def counting_read(*args, **kwargs):
        read_calls.append(str(args[-1]))
        return original_read(*args, **kwargs)

    monkeypatch.setattr(reader_epub, "_read_toc_member", counting_read)
    content = load_epub(path)
    assert content.kind == "epub"
    assert len(read_calls) <= 4
    assert len(content.toc) == 2


def test_cumulative_toc_bytes_budget(tmp_path: Path, monkeypatch) -> None:
    assert reader_epub.MAX_TOC_TOTAL_BYTES > 0
    monkeypatch.setattr(reader_epub, "MAX_TOC_TOTAL_BYTES", 70)
    manifest = "\n".join(
        f'<item id="nav{index}" href="nav{index}.xhtml" '
        'media-type="application/xhtml+xml" properties="nav"/>'
        for index in range(3)
    )
    files = {
        f"OEBPS/nav{index}.xhtml": "<html><body><nav epub:type='toc'></nav></body></html>"
        for index in range(3)
    }
    path = _write_epub(tmp_path / "bytes-budget.epub", manifest_items=manifest, files=files)
    returned_sizes: list[int] = []
    original_read = reader_epub._read_toc_member

    def counting_read(*args, **kwargs):
        loaded = original_read(*args, **kwargs)
        if loaded is not None:
            returned_sizes.append(len(loaded[1]))
        return loaded

    monkeypatch.setattr(reader_epub, "_read_toc_member", counting_read)
    content = load_epub(path)
    assert content.kind == "epub"
    assert len(returned_sizes) == 1
    assert sum(returned_sizes) <= 70


def test_nav_anchor_candidate_budget(tmp_path: Path, monkeypatch) -> None:
    assert reader_epub.MAX_TOC_CANDIDATES >= reader_epub.MAX_TOC_ENTRIES
    monkeypatch.setattr(reader_epub, "MAX_TOC_CANDIDATES", 5)
    anchors = "".join(
        f'<li><a href="ch1.xhtml#s{index}">Chapter {index}</a></li>' for index in range(20)
    )
    path = _write_epub(
        tmp_path / "anchor-budget.epub",
        manifest_items=(
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        ),
        files={
            "OEBPS/nav.xhtml": (
                f'<html><body><nav epub:type="toc"><ol>{anchors}</ol></nav></body></html>'
            )
        },
    )
    content = load_epub(path)
    assert len(content.toc) <= 5
    assert all(entry.title.startswith("Chapter ") for entry in content.toc)


def test_normal_nav_toc_order_and_levels_preserved(tmp_path: Path) -> None:
    path = _write_epub(
        tmp_path / "normal-nav.epub",
        manifest_items=(
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        ),
        files={
            "OEBPS/nav.xhtml": (
                '<html><body><nav epub:type="toc"><ol>'
                '<li><a href="ch2.xhtml">Second Book Chapter</a></li>'
                '<li><a href="ch1.xhtml">First Book Chapter</a></li>'
                '<li><a href="missing.xhtml">Missing</a></li>'
                "</ol></nav></body></html>"
            )
        },
    )
    content = load_epub(path)
    assert [(entry.title, entry.chapter, entry.level) for entry in content.toc] == [
        ("Second Book Chapter", 1, 0),
        ("First Book Chapter", 0, 0),
    ]
