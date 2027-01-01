from __future__ import annotations

import time

from media_library.metadata.local_sources import (
    parse_comic_info,
    parse_epub_opf,
    parse_nfo,
)
from media_library.text_sources import extract_source


def test_parse_nfo_rejects_excessive_depth() -> None:
    depth = 200
    data = ("<title>" * depth + "Nested" + "</title>" * depth).encode("utf-8")
    started = time.perf_counter()
    candidate = parse_nfo(data, "deep.nfo")
    assert candidate is None
    assert time.perf_counter() - started < 0.5


def test_parse_epub_opf_rejects_excessive_depth() -> None:
    depth = 200
    data = (
        '<package xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>'
        + "<dc:title>" * depth
        + "Nested"
        + "</dc:title>" * depth
        + "</metadata></package>"
    ).encode("utf-8")
    started = time.perf_counter()
    candidate = parse_epub_opf(data, "book.epub")
    assert candidate is None
    assert time.perf_counter() - started < 0.5


def test_parse_comic_info_rejects_excessive_nodes() -> None:
    data = ("<ComicInfo>" + "<Title>Same</Title>" * 25_000 + "</ComicInfo>").encode("utf-8")
    started = time.perf_counter()
    candidate = parse_comic_info(data, "ComicInfo.xml")
    assert candidate is None
    assert time.perf_counter() - started < 1.0


def test_malformed_nfo_fallback_is_linear_and_bounded() -> None:
    data = b"<" * 60_000
    started = time.perf_counter()
    candidate = parse_nfo(data, "broken.nfo")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.25
    assert candidate is None or len(candidate.fields.get("description", "")) <= 6000


def test_malformed_nfo_fallback_preserves_fields_and_markup_stripping() -> None:
    data = (
        b"<movie><title>Fallback Title</title>"
        b"<plot>A <b>bold</b> &amp; quiet plot</plot>"
        b"<actor><name>Voice A</name><role>Lead</role></actor>"
        b"<artist>Illustrator A</artist>"
    )
    candidate = parse_nfo(data, "fallback.nfo")
    assert candidate is not None
    assert candidate.fields["title"] == "Fallback Title"
    assert candidate.fields["description"] == "A bold & quiet plot"
    assert candidate.fields["voice_actors"] == "Voice A"
    assert candidate.fields["artists"] == "Illustrator A"


def test_fulltext_nfo_parser_is_bounded_on_deep_and_malformed_input(tmp_path) -> None:
    deep = tmp_path / "deep.nfo"
    depth = 200
    deep.write_text("<title>" * depth + "Nested" + "</title>" * depth, encoding="utf-8")
    started = time.perf_counter()
    extracted = extract_source(deep, "nfo")
    assert time.perf_counter() - started < 0.5
    assert len(extracted) <= 65_536

    malformed = tmp_path / "malformed.nfo"
    malformed.write_text("<" * 60_000, encoding="utf-8")
    started = time.perf_counter()
    extracted = extract_source(malformed, "nfo")
    assert time.perf_counter() - started < 0.25
    assert len(extracted) <= 60_000

    spaced = tmp_path / "spaced.nfo"
    spaced.write_text("<movie><title>Alpha</title><plot>Beta &amp; Gamma</plot></movie>")
    assert extract_source(spaced, "nfo") == "Alpha Beta & Gamma"
