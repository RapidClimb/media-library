"""Service tests for N-15 read-only duplicate page detection."""

from __future__ import annotations

import random
import time
from pathlib import Path

from media_library import media_parse
from media_library.app import bootstrap
from media_library.duplicate_pages import (
    ISSUE_CORRUPT,
    ISSUE_EMPTY,
    ISSUE_ENCRYPTED,
    ISSUE_LIMIT,
    ISSUE_TOO_LARGE,
    ISSUE_UNREADABLE,
    PAGE_FORMAT_CBZ,
    PAGE_FORMAT_PDF,
    DuplicatePageScanner,
    PageScanLimits,
    collect_page_targets,
)
from tests.duplicate_page_fixtures import (
    blank_png,
    jpeg_page,
    png_page,
    write_cbz,
    write_pdf,
)


def _snapshot(paths: list[Path]) -> dict[Path, tuple[bytes, int]]:
    return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}


def _page_keys(report) -> list[tuple[str, int]]:
    return [(page.path.name, page.page_number) for group in report.groups for page in group.pages]


def test_cbz_duplicates_grouped_across_archives_and_blank_pages_skipped(tmp_path: Path) -> None:
    first = write_cbz(
        tmp_path / "alpha.cbz",
        [
            ("ch1/01.png", png_page(1)),
            ("ch1/02.png", png_page(2)),
            ("ch1/03.png", blank_png()),
            ("ch1/10.png", png_page(1)),
        ],
    )
    second = write_cbz(
        tmp_path / "beta.zip",
        [
            ("001.jpg", jpeg_page(1)),
            ("002.png", png_page(3)),
        ],
    )
    before = _snapshot([first, second])
    report = DuplicatePageScanner().scan(paths=[first, second])

    assert report.cancelled is False
    assert report.scanned_files == 2
    assert report.scanned_pages == 5
    assert report.blank_pages == 1
    assert report.issues == ()
    assert len(report.groups) == 1
    group = report.groups[0]
    assert [(page.path.name, page.page_number) for page in group.pages] == [
        ("alpha.cbz", 1),
        ("alpha.cbz", 4),
        ("beta.zip", 1),
    ]
    assert {page.format for page in group.pages} == {PAGE_FORMAT_CBZ}
    assert all(page.page_label for page in group.pages)
    assert _snapshot([first, second]) == before


def test_pdf_duplicate_pages_blank_page_and_read_only(tmp_path: Path, qapp) -> None:
    pdf = write_pdf(tmp_path / "volume.pdf", [2, 5, None, 2])
    before = _snapshot([pdf])
    report = DuplicatePageScanner().scan(paths=[pdf])

    assert report.cancelled is False
    assert report.scanned_files == 1
    assert report.scanned_pages == 3
    assert report.blank_pages == 1
    assert report.issues == ()
    assert len(report.groups) == 1
    pages = report.groups[0].pages
    assert [page.page_number for page in pages] == [1, 4]
    assert {page.format for page in pages} == {PAGE_FORMAT_PDF}
    assert all(page.page_label == "" for page in pages)
    assert all(page.width > 0 and page.height > 0 for page in pages)
    assert _snapshot([pdf]) == before


def test_encrypted_and_corrupt_pdf_are_reported_without_hiding_valid_pdf(
    tmp_path: Path, qapp
) -> None:
    encrypted = tmp_path / "locked.pdf"
    encrypted.write_bytes(
        b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Filter /Standard /V 2 >>\nendobj\n"
        b"trailer\n<< /Root 2 0 R /Encrypt 1 0 R >>\n%%EOF\n"
    )
    corrupt = tmp_path / "broken.pdf"
    corrupt.write_bytes(b"%PDF-1.4\nthis is not a real document\n%%EOF\n")
    valid = write_pdf(tmp_path / "valid.pdf", [1, 1])
    paths = [encrypted, corrupt, valid]
    before = _snapshot(paths)

    report = DuplicatePageScanner().scan(paths=paths)

    assert report.cancelled is False
    assert report.scanned_files == 3
    by_name = {issue.path.name: issue.kind for issue in report.issues}
    assert by_name == {"locked.pdf": ISSUE_ENCRYPTED, "broken.pdf": ISSUE_CORRUPT}
    assert _page_keys(report) == [("valid.pdf", 1), ("valid.pdf", 2)]
    assert _snapshot(paths) == before


def test_corrupt_and_empty_archives_are_isolated(tmp_path: Path) -> None:
    corrupt = tmp_path / "broken.cbz"
    corrupt.write_bytes(b"not a zip archive")
    empty = write_cbz(tmp_path / "empty.cbz", [], extra={"readme.txt": b"no pages here"})
    valid = write_cbz(
        tmp_path / "valid.cbz",
        [("1.png", png_page(4)), ("2.png", png_page(4))],
    )
    paths = [corrupt, empty, valid]
    before = _snapshot(paths)

    report = DuplicatePageScanner().scan(paths=paths)

    by_name = {issue.path.name: issue.kind for issue in report.issues}
    assert by_name == {"broken.cbz": ISSUE_CORRUPT, "empty.cbz": ISSUE_EMPTY}
    assert _page_keys(report) == [("valid.cbz", 1), ("valid.cbz", 2)]
    assert _snapshot(paths) == before


def test_page_count_file_size_and_extraction_limits_limit_current_file_only(
    tmp_path: Path,
) -> None:
    many = write_cbz(
        tmp_path / "many.cbz",
        [(f"{index:02d}.png", png_page(index)) for index in range(1, 6)],
    )
    report = DuplicatePageScanner(limits=PageScanLimits(max_pages_per_file=2)).scan(paths=[many])
    assert report.scanned_pages == 2
    assert report.groups == ()
    assert [issue.kind for issue in report.issues] == [ISSUE_LIMIT]

    big = write_cbz(
        tmp_path / "big.cbz",
        [("1.png", png_page(1))],
        extra={"pad.bin": random.Random(15).randbytes(300_000)},
    )
    assert big.stat().st_size > 200_000
    limits = PageScanLimits(max_file_bytes=big.stat().st_size - 1)
    report = DuplicatePageScanner(limits=limits).scan(paths=[big])
    assert report.scanned_pages == 0
    assert [issue.kind for issue in report.issues] == [ISSUE_TOO_LARGE]

    first_size = len(png_page(7))
    small_budget = write_cbz(
        tmp_path / "budget.cbz",
        [("1.png", png_page(7)), ("2.png", png_page(8)), ("3.png", png_page(9))],
    )
    limits = PageScanLimits(max_total_uncompressed_bytes=first_size + 1)
    report = DuplicatePageScanner(limits=limits).scan(paths=[small_budget])
    assert report.scanned_pages == 1
    assert [issue.kind for issue in report.issues] == [ISSUE_LIMIT]

    healthy = write_cbz(
        tmp_path / "healthy.cbz",
        [("1.png", png_page(5)), ("2.png", png_page(5))],
    )
    combined = DuplicatePageScanner(
        limits=PageScanLimits(max_pages_per_file=2, max_file_bytes=200_000)
    ).scan(paths=[big, healthy])
    kinds = {issue.path.name: issue.kind for issue in combined.issues}
    assert kinds["big.cbz"] == ISSUE_TOO_LARGE
    assert "healthy.cbz" not in kinds
    assert _page_keys(combined) == [("healthy.cbz", 1), ("healthy.cbz", 2)]


def test_cancel_stops_scan_and_returns_no_partial_groups(tmp_path: Path) -> None:
    first = write_cbz(
        tmp_path / "one.cbz",
        [("1.png", png_page(1)), ("2.png", png_page(1))],
    )
    second = write_cbz(
        tmp_path / "two.cbz",
        [("1.png", png_page(1))],
    )
    flag = {"cancelled": False}
    progress_calls: list[tuple[int, int, str]] = []

    def progress(done: int, total: int, message: str) -> None:
        progress_calls.append((done, total, message))
        flag["cancelled"] = True

    report = DuplicatePageScanner().scan(
        paths=[first, second],
        is_cancelled=lambda: flag["cancelled"],
        progress=progress,
    )

    assert report.cancelled is True
    assert report.groups == ()
    assert report.issues == ()
    assert progress_calls
    assert progress_calls[0][1] == 2
    assert progress_calls[0][0] == 0


def test_library_discovery_collects_only_comic_and_pdf_targets(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    library_dir = tmp_path / "library_root"
    library_dir.mkdir()
    cbz = write_cbz(library_dir / "book.cbz", [("1.png", png_page(1))])
    pdf = write_pdf(library_dir / "doc.pdf", [1])
    (library_dir / "notes.txt").write_text("not a page", encoding="utf-8")
    nested = library_dir / "nested"
    nested.mkdir()
    write_cbz(nested / "nested.cbz", [("1.png", png_page(2))])

    root = context.library.add_root("images", library_dir)
    context.library.scan(categories=["images"], root_ids=[root.id])
    targets = collect_page_targets(context.library)

    assert {target.path.name for target in targets} == {
        "book.cbz",
        "doc.pdf",
        "nested.cbz",
    }
    assert {target.path.name: target.format for target in targets} == {
        "book.cbz": PAGE_FORMAT_CBZ,
        "doc.pdf": PAGE_FORMAT_PDF,
        "nested.cbz": PAGE_FORMAT_CBZ,
    }
    assert {target.path.resolve() for target in targets} == {
        cbz.resolve(),
        pdf.resolve(),
        (nested / "nested.cbz").resolve(),
    }
    assert all(target.item_id is not None for target in targets)
    assert all(target.item_title for target in targets)
    assert all(target.item_relative for target in targets)


def test_performance_guard_many_pages_stays_bounded(tmp_path: Path) -> None:
    paths: list[Path] = []
    for archive_index in range(3):
        entries = [(f"{page:02d}.png", png_page(page + archive_index * 20)) for page in range(12)]
        paths.append(write_cbz(tmp_path / f"bulk{archive_index}.cbz", entries))
    before = _snapshot(paths)
    started = time.monotonic()
    report = DuplicatePageScanner().scan(paths=paths)
    elapsed = time.monotonic() - started

    assert report.scanned_pages == 36
    assert elapsed < 10.0
    assert _snapshot(paths) == before


def test_scanner_rejects_malformed_worker_page_payloads(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "malformed.cbz"
    target.write_bytes(b"placeholder")
    fingerprint = {
        "blank": False,
        "pixel_hash": "0123456789abcdef",
        "dhash": 1,
        "mean_rgb": [10, 20, 30],
        "aspect_ratio": 0.75,
    }
    page = {
        "page_number": 1,
        "page_label": "1",
        "width": 300,
        "height": 400,
        "fingerprint": fingerprint,
    }
    payloads = (
        {"blank_pages": "0", "pages": []},
        {
            "blank_pages": 0,
            "pages": [{**page, "fingerprint": {**fingerprint, "aspect_ratio": float("nan")}}],
        },
        {
            "blank_pages": 0,
            "pages": [{**page, "fingerprint": {**fingerprint, "aspect_ratio": 10**400}}],
        },
    )
    for payload in payloads:
        monkeypatch.setattr(
            media_parse,
            "scan_pages_isolated",
            lambda *_args, _payload=payload, **_kwargs: _payload,
        )
        report = DuplicatePageScanner().scan(paths=[target])

        assert report.scanned_files == 1
        assert report.scanned_pages == 0
        assert len(report.issues) == 1
        assert report.issues[0].kind == ISSUE_UNREADABLE
        assert report.issues[0].detail == ""
