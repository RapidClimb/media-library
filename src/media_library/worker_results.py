"""Pure decoders for payloads returned by the isolated media worker."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .reader_models import BookChapter, BookContent, TocEntry


def deserialize_book(
    data: dict[str, Any], binary: bytes = b"", *, fallback_path: Path
) -> BookContent:
    if not isinstance(data, dict):
        raise ValueError("book result must be an object")
    path_value = data.get("path")
    path = Path(path_value) if isinstance(path_value, str) and path_value else fallback_path
    kind = data.get("kind")
    title = data.get("title")
    if (
        not isinstance(kind, str)
        or kind not in {"txt", "epub", "docx", "comic", "pdf"}
        or not isinstance(title, str)
    ):
        raise ValueError("book result fields are invalid")
    chapters_raw = data.get("chapters", [])
    pages_raw = data.get("pages", [])
    toc_raw = data.get("toc", [])
    if (
        not isinstance(chapters_raw, list)
        or not isinstance(pages_raw, list)
        or not isinstance(toc_raw, list)
    ):
        raise ValueError("book collections are invalid")
    chapters: list[BookChapter] = []
    offset = 0
    for item in chapters_raw:
        if not isinstance(item, dict) or "title" not in item or not isinstance(item["title"], str):
            raise ValueError("book chapter entry is invalid")
        length = item.get("text_length")
        if isinstance(length, bool) or not isinstance(length, int) or length < 0:
            raise ValueError("book chapter length is invalid")
        end = offset + length
        if end > len(binary):
            raise ValueError("book text payload is truncated")
        try:
            text = binary[offset:end].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("book text payload is not valid UTF-8") from exc
        chapters.append(BookChapter(title=item["title"], text=text))
        offset = end
    if offset != len(binary):
        raise ValueError("book text payload length mismatch")
    pages: list[str] = []
    for page in pages_raw:
        if not isinstance(page, str):
            raise ValueError("book page entry is invalid")
        pages.append(page)
    toc: list[TocEntry] = []
    for item in toc_raw:
        if (
            not isinstance(item, dict)
            or "title" not in item
            or "chapter" not in item
            or not isinstance(item["title"], str)
        ):
            raise ValueError("book toc entry is invalid")
        chapter = item["chapter"]
        level = item.get("level", 0)
        if isinstance(chapter, bool) or not isinstance(chapter, int):
            raise ValueError("book toc chapter is invalid")
        if isinstance(level, bool) or not isinstance(level, int) or level < 0:
            raise ValueError("book toc level is invalid")
        if chapter < 0 or chapter >= len(chapters):
            raise ValueError("book toc chapter is out of range")
        toc.append(TocEntry(title=item["title"], chapter=chapter, level=level))
    return BookContent(
        path=path,
        kind=kind,
        title=title,
        chapters=tuple(chapters),
        pages=tuple(pages),
        toc=tuple(toc),
    )
