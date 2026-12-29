"""Read-only duplicate page detection for CBZ/ZIP comics and PDFs (N-15).

Pages are reduced to small RGB thumbnails and 64-bit dHash fingerprints, then
grouped by greedy representative matching.  Archives and PDFs are only opened
for reading; nothing is rewritten or deleted.  A failure in one file is
recorded as an issue and never aborts the remaining files.
"""

from __future__ import annotations

import hashlib
import io
import logging
import math
import os
import zipfile
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from PIL import Image, ImageStat, UnidentifiedImageError

from .image_decode import ImageTooLargeError, open_image_bounded
from .image_plugins import register_image_plugins
from .library import LibraryService
from .media_files import IMAGE_EXTENSIONS
from .path_identity import extension_key, natural_key
from .reader import COMIC_EXTENSIONS, PDF_EXTENSIONS, discover_readable_files

logger = logging.getLogger(__name__)

PAGE_FORMAT_CBZ = "cbz"
PAGE_FORMAT_PDF = "pdf"

ISSUE_CORRUPT = "corrupt"
ISSUE_EMPTY = "empty"
ISSUE_ENCRYPTED = "encrypted"
ISSUE_LIMIT = "limit"
ISSUE_TOO_LARGE = "too_large"
ISSUE_UNAVAILABLE = "unavailable"
ISSUE_UNREADABLE = "unreadable"

THUMB_SIZE = 16
HASH_SIZE = 8
_BAND_BITS = 8
_BAND_COUNT = 8
_PDF_RENDER_PX = 64
_BLANK_RANGE_THRESHOLD = 3


@dataclass(frozen=True, slots=True)
class PageScanLimits:
    """Upper bounds applied to every file read by the duplicate page scan."""

    max_file_bytes: int = 96 * 1024 * 1024
    max_pages_per_file: int = 120
    max_archive_entries: int = 800
    max_entry_bytes: int = 32 * 1024 * 1024
    max_total_uncompressed_bytes: int = 512 * 1024 * 1024
    max_image_pixels: int = 48_000_000


def _page_scan_limits_payload(limits: PageScanLimits) -> dict[str, int]:
    """Serialize scan limits for the W1 worker boundary."""
    return {
        "max_file_bytes": int(limits.max_file_bytes),
        "max_pages_per_file": int(limits.max_pages_per_file),
        "max_archive_entries": int(limits.max_archive_entries),
        "max_entry_bytes": int(limits.max_entry_bytes),
        "max_total_uncompressed_bytes": int(limits.max_total_uncompressed_bytes),
        "max_image_pixels": int(limits.max_image_pixels),
    }


def _payload_int(value: object, *, minimum: int = 0, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("expected an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError("integer is out of range")
    return value


@dataclass(frozen=True, slots=True)
class PageFileTarget:
    path: Path
    format: str
    item_id: int | None = None
    item_title: str = ""
    item_relative: str = ""


@dataclass(frozen=True, slots=True)
class DuplicatePage:
    path: Path
    item_id: int | None
    item_title: str
    relative_path: str
    format: str
    page_number: int
    page_label: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class DuplicatePageGroup:
    pages: tuple[DuplicatePage, ...]


@dataclass(frozen=True, slots=True)
class DuplicatePageIssue:
    path: Path
    kind: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class DuplicatePageReport:
    scanned_files: int
    scanned_pages: int
    blank_pages: int
    groups: tuple[DuplicatePageGroup, ...]
    issues: tuple[DuplicatePageIssue, ...]
    cancelled: bool = False

    @property
    def duplicate_page_count(self) -> int:
        return sum(len(group.pages) for group in self.groups)

    @property
    def group_count(self) -> int:
        return len(self.groups)


@dataclass(frozen=True, slots=True)
class _Fingerprint:
    blank: bool
    pixel_hash: str
    dhash: int
    mean_rgb: tuple[int, int, int]
    aspect_ratio: float


@dataclass(frozen=True, slots=True)
class _ScannedPage:
    page: DuplicatePage
    fingerprint: _Fingerprint


@dataclass(frozen=True, slots=True)
class _FileScan:
    pages: list[_ScannedPage]
    blank_pages: int
    issues: list[DuplicatePageIssue]


class _FileIssue(Exception):
    """A file-level problem that is reported instead of aborting the scan."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class _ScanCancelled(Exception):
    """Internal signal used to unwind a cancelled file scan."""


class _PageTooLarge(Exception):
    """Raised when a decoded page exceeds the configured pixel limit."""


def hamming_distance(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def _is_cancelled() -> bool:
    return False


def _ignored_progress(_done: int, _total: int, _message: str) -> None:
    return None


def _fingerprint_rgb(image: Image.Image) -> _Fingerprint:
    rgb = image.convert("RGB")
    if rgb.width <= 0 or rgb.height <= 0:
        raise ValueError("empty page image")
    aspect_ratio = rgb.width / rgb.height
    thumb = rgb.resize((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
    pixel_hash = hashlib.blake2b(thumb.tobytes(), digest_size=16).hexdigest()
    gray = thumb.convert("L")
    low, high = cast(tuple[int, int], gray.getextrema())
    blank = (high - low) <= _BLANK_RANGE_THRESHOLD
    mean_rgb = tuple(max(0, min(255, round(channel))) for channel in ImageStat.Stat(thumb).mean[:3])
    grid = rgb.convert("L").resize((HASH_SIZE + 1, HASH_SIZE), Image.Resampling.LANCZOS)
    pixels = grid.tobytes()
    dhash = 0
    stride = HASH_SIZE + 1
    for row in range(HASH_SIZE):
        offset = row * stride
        for column in range(HASH_SIZE):
            dhash = (dhash << 1) | int(pixels[offset + column] > pixels[offset + column + 1])
    return _Fingerprint(
        blank=blank,
        pixel_hash=pixel_hash,
        dhash=dhash,
        mean_rgb=(mean_rgb[0], mean_rgb[1], mean_rgb[2]),
        aspect_ratio=aspect_ratio,
    )


def _format_for_path(path: Path) -> str | None:
    suffix = extension_key(path.name)
    if suffix in COMIC_EXTENSIONS:
        return PAGE_FORMAT_CBZ
    if suffix in PDF_EXTENSIONS:
        return PAGE_FORMAT_PDF
    return None


def collect_page_targets(library: LibraryService) -> list[PageFileTarget]:
    """Return available comic archive / PDF targets in stable natural order."""
    targets: list[PageFileTarget] = []
    seen: set[str] = set()
    for item in library.list_items():
        if getattr(item, "availability", "available") != "available":
            continue
        if item.category == "games":
            continue
        try:
            readable_files = discover_readable_files(item)
        except OSError:
            continue
        for readable in readable_files:
            page_format = _format_for_path(readable.path)
            if page_format is None:
                continue
            key = os.path.normcase(os.path.abspath(str(readable.path)))
            if key in seen:
                continue
            seen.add(key)
            targets.append(
                PageFileTarget(
                    path=readable.path,
                    format=page_format,
                    item_id=item.id,
                    item_title=item.effective_title,
                    item_relative=readable.relative_path,
                )
            )
    targets.sort(key=lambda target: natural_key(str(target.path)))
    return targets


class DuplicatePageScanner:
    """Scan comic archives and PDFs for duplicate pages without writing files."""

    def __init__(
        self,
        library: LibraryService | None = None,
        *,
        limits: PageScanLimits | None = None,
        max_distance: int = 6,
        color_threshold: int = 12,
        aspect_threshold: float = 0.08,
    ) -> None:
        self.library = library
        self.limits = limits or PageScanLimits()
        self.max_distance = max_distance
        self.color_threshold = color_threshold
        self.aspect_threshold = aspect_threshold

    def scan(
        self,
        *,
        paths: Sequence[Path] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> DuplicatePageReport:
        cancel_check = is_cancelled or _is_cancelled
        report_progress = progress or _ignored_progress
        register_image_plugins()
        targets = self._resolve_targets(paths)
        total = len(targets)
        scanned_pages: list[_ScannedPage] = []
        issues: list[DuplicatePageIssue] = []
        scanned_files = 0
        blank_pages = 0
        report_progress(0, total, "")
        if cancel_check():
            return self._cancelled_report(0)
        for index, target in enumerate(targets):
            if cancel_check():
                return self._cancelled_report(scanned_files)
            report_progress(index, total, target.path.name)
            if cancel_check():
                return self._cancelled_report(scanned_files)
            scanned_files += 1
            try:
                file_scan = self._scan_target(target, cancel_check)
            except _ScanCancelled:
                return self._cancelled_report(scanned_files)
            except _FileIssue as issue:
                issues.append(DuplicatePageIssue(target.path, issue.kind))
                continue
            except Exception as error:  # one failed file must not stop the scan
                logger.exception("Duplicate page scan failed for %s", target.path)
                issues.append(DuplicatePageIssue(target.path, ISSUE_UNREADABLE, str(error)))
                continue
            scanned_pages.extend(file_scan.pages)
            blank_pages += file_scan.blank_pages
            issues.extend(file_scan.issues)
            if cancel_check():
                return self._cancelled_report(scanned_files)
        report_progress(total, total, "")
        groups = self._group_pages(scanned_pages)
        return DuplicatePageReport(
            scanned_files=scanned_files,
            scanned_pages=len(scanned_pages),
            blank_pages=blank_pages,
            groups=groups,
            issues=tuple(issues),
            cancelled=False,
        )

    def _cancelled_report(self, scanned_files: int) -> DuplicatePageReport:
        return DuplicatePageReport(
            scanned_files=scanned_files,
            scanned_pages=0,
            blank_pages=0,
            groups=(),
            issues=(),
            cancelled=True,
        )

    def _resolve_targets(self, paths: Sequence[Path] | None) -> list[PageFileTarget]:
        if paths is None:
            if self.library is None:
                raise ValueError("paths are required when no library is configured")
            return collect_page_targets(self.library)
        targets: list[PageFileTarget] = []
        seen: set[str] = set()
        for raw_path in paths:
            path = Path(raw_path)
            page_format = _format_for_path(path)
            if page_format is None:
                continue
            key = os.path.normcase(os.path.abspath(str(path)))
            if key in seen:
                continue
            seen.add(key)
            targets.append(PageFileTarget(path=path, format=page_format))
        targets.sort(key=lambda target: natural_key(str(target.path)))
        return targets

    def _scan_target(self, target: PageFileTarget, cancel_check: Callable[[], bool]) -> _FileScan:
        try:
            stat_result = target.path.stat()
        except OSError:
            raise _FileIssue(ISSUE_UNREADABLE) from None
        if not target.path.is_file():
            raise _FileIssue(ISSUE_UNREADABLE)
        if stat_result.st_size > self.limits.max_file_bytes:
            raise _FileIssue(ISSUE_TOO_LARGE)
        if target.format not in (PAGE_FORMAT_PDF, PAGE_FORMAT_CBZ):
            raise _FileIssue(ISSUE_UNREADABLE)
        if cancel_check():
            raise _ScanCancelled
        from .media_parse import scan_pages_isolated

        payload = scan_pages_isolated(
            target.path,
            target.format,
            limits_payload=_page_scan_limits_payload(self.limits),
        )
        return self._file_scan_from_payload(target, payload)

    def _file_scan_from_payload(self, target: PageFileTarget, payload: object) -> _FileScan:
        if not isinstance(payload, dict):
            raise _FileIssue(ISSUE_UNREADABLE)
        file_issue = payload.get("file_issue")
        if file_issue is not None:
            if not isinstance(file_issue, str):
                raise _FileIssue(ISSUE_UNREADABLE)
            raise _FileIssue(file_issue)
        try:
            raw_pages = payload.get("pages", [])
            if not isinstance(raw_pages, list):
                raise ValueError("pages must be a list")
            pages: list[_ScannedPage] = []
            for raw in raw_pages:
                if not isinstance(raw, dict):
                    raise ValueError("page must be an object")
                page_number = _payload_int(raw["page_number"], minimum=1)
                page_label = raw["page_label"]
                if not isinstance(page_label, str):
                    raise ValueError("page_label must be a string")
                width = _payload_int(raw["width"], minimum=1)
                height = _payload_int(raw["height"], minimum=1)
                fingerprint = raw["fingerprint"]
                if not isinstance(fingerprint, dict):
                    raise ValueError("fingerprint must be an object")
                mean_rgb = fingerprint["mean_rgb"]
                if not isinstance(mean_rgb, (list, tuple)) or len(mean_rgb) != 3:
                    raise ValueError("mean_rgb must have three channels")
                blank = fingerprint["blank"]
                pixel_hash = fingerprint["pixel_hash"]
                dhash = fingerprint["dhash"]
                if not isinstance(blank, bool) or not isinstance(pixel_hash, str):
                    raise ValueError("invalid fingerprint fields")
                if isinstance(dhash, bool) or not isinstance(dhash, int):
                    raise ValueError("dhash must be an integer")
                channels = (
                    _payload_int(mean_rgb[0], maximum=255),
                    _payload_int(mean_rgb[1], maximum=255),
                    _payload_int(mean_rgb[2], maximum=255),
                )
                aspect_ratio = fingerprint["aspect_ratio"]
                if isinstance(aspect_ratio, bool) or not isinstance(aspect_ratio, (int, float)):
                    raise ValueError("aspect_ratio must be a number")
                try:
                    aspect_ratio_value = float(aspect_ratio)
                except OverflowError:
                    raise ValueError("aspect_ratio is out of range") from None
                if not math.isfinite(aspect_ratio_value) or aspect_ratio_value <= 0:
                    raise ValueError("aspect_ratio must be finite and positive")
                pages.append(
                    _ScannedPage(
                        page=self._make_page(target, page_number, page_label, width, height),
                        fingerprint=_Fingerprint(
                            blank=blank,
                            pixel_hash=pixel_hash,
                            dhash=dhash,
                            mean_rgb=channels,
                            aspect_ratio=aspect_ratio_value,
                        ),
                    )
                )
            raw_issues = payload.get("issues", [])
            if not isinstance(raw_issues, list):
                raise ValueError("issues must be a list")
            issues: list[DuplicatePageIssue] = []
            for raw_issue in raw_issues:
                if not isinstance(raw_issue, (list, tuple)) or len(raw_issue) != 2:
                    raise ValueError("issue must be a pair")
                kind, detail = raw_issue
                if not isinstance(kind, str) or not isinstance(detail, str):
                    raise ValueError("issue fields must be strings")
                issues.append(DuplicatePageIssue(target.path, kind, detail))
            blank_pages = payload.get("blank_pages", 0)
            if isinstance(blank_pages, bool) or not isinstance(blank_pages, int) or blank_pages < 0:
                raise ValueError("blank_pages must be a non-negative integer")
        except KeyError, IndexError, TypeError, ValueError, OverflowError:
            raise _FileIssue(ISSUE_UNREADABLE) from None
        return _FileScan(pages, blank_pages, _dedupe_issues(issues))

    def _scan_cbz(self, target: PageFileTarget, cancel_check: Callable[[], bool]) -> _FileScan:
        limits = self.limits
        try:
            archive = zipfile.ZipFile(target.path, "r")
        except zipfile.BadZipFile, OSError:
            raise _FileIssue(ISSUE_CORRUPT) from None
        with archive:
            infos: list[zipfile.ZipInfo] = []
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if "__MACOSX" in Path(info.filename).parts:
                    continue
                leaf = Path(info.filename).name
                if leaf.startswith(".") or extension_key(leaf) not in IMAGE_EXTENSIONS:
                    continue
                infos.append(info)
            infos.sort(key=lambda info: natural_key(info.filename))
            if not infos:
                raise _FileIssue(ISSUE_EMPTY)
            issues: list[DuplicatePageIssue] = []
            cap = min(limits.max_pages_per_file, max(1, limits.max_archive_entries))
            if len(infos) > cap:
                issues.append(DuplicatePageIssue(target.path, ISSUE_LIMIT))
            pages: list[_ScannedPage] = []
            blank_pages = 0
            total_bytes = 0
            for page_number, info in enumerate(infos[:cap], start=1):
                if cancel_check():
                    raise _ScanCancelled
                if info.flag_bits & 0x1:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_ENCRYPTED))
                    continue
                if info.file_size > limits.max_entry_bytes:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_LIMIT))
                    continue
                if total_bytes + info.file_size > limits.max_total_uncompressed_bytes:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_LIMIT))
                    break
                try:
                    with archive.open(info, "r") as handle:
                        data = handle.read(limits.max_entry_bytes + 1)
                except RuntimeError, OSError, zipfile.BadZipFile, zlib.error:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_CORRUPT))
                    continue
                if len(data) > limits.max_entry_bytes:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_LIMIT))
                    continue
                total_bytes += len(data)
                try:
                    with open_image_bounded(
                        io.BytesIO(data), max_pixels=limits.max_image_pixels
                    ) as image:
                        width, height = image.size
                        rgb = image.convert("RGB")
                except ImageTooLargeError, _PageTooLarge:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_LIMIT))
                    continue
                except OSError, ValueError, UnidentifiedImageError:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_UNREADABLE))
                    continue
                try:
                    fingerprint = _fingerprint_rgb(rgb)
                except OSError, ValueError:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_UNREADABLE))
                    continue
                if fingerprint.blank:
                    blank_pages += 1
                    continue
                pages.append(
                    _ScannedPage(
                        page=self._make_page(target, page_number, info.filename, width, height),
                        fingerprint=fingerprint,
                    )
                )
        return _FileScan(pages, blank_pages, _dedupe_issues(issues))

    def _scan_pdf(self, target: PageFileTarget, cancel_check: Callable[[], bool]) -> _FileScan:
        if _pdf_contains_encrypt_marker(target.path):
            raise _FileIssue(ISSUE_ENCRYPTED)
        try:
            from PySide6.QtCore import QSize
            from PySide6.QtGui import QGuiApplication, QImage
            from PySide6.QtPdf import QPdfDocument
        except ImportError:
            raise _FileIssue(ISSUE_UNAVAILABLE) from None
        if QGuiApplication.instance() is None:
            raise _FileIssue(ISSUE_UNAVAILABLE)
        document = QPdfDocument()
        issues: list[DuplicatePageIssue] = []
        pages: list[_ScannedPage] = []
        blank_pages = 0
        try:
            error = document.load(str(target.path))
            if document.status() != QPdfDocument.Status.Ready or error != QPdfDocument.Error.None_:
                raise _FileIssue(ISSUE_CORRUPT)
            page_count = int(document.pageCount())
            if page_count <= 0:
                raise _FileIssue(ISSUE_EMPTY)
            page_cap = min(page_count, self.limits.max_pages_per_file)
            if page_count > page_cap:
                issues.append(DuplicatePageIssue(target.path, ISSUE_LIMIT))
            for index in range(page_cap):
                if cancel_check():
                    raise _ScanCancelled
                page_number = index + 1
                point_size = document.pagePointSize(index)
                width_pt = float(point_size.width())
                height_pt = float(point_size.height())
                render_width, render_height = _pdf_render_size(width_pt, height_pt)
                image = document.render(index, QSize(render_width, render_height))
                if image.isNull() or image.width() <= 0 or image.height() <= 0:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_UNREADABLE))
                    continue
                try:
                    rgb = _qimage_to_rgb(image, QImage)
                    fingerprint = _fingerprint_rgb(rgb)
                except OSError, ValueError:
                    issues.append(DuplicatePageIssue(target.path, ISSUE_UNREADABLE))
                    continue
                if fingerprint.blank:
                    blank_pages += 1
                    continue
                page_width = round(width_pt) if width_pt > 0 else image.width()
                page_height = round(height_pt) if height_pt > 0 else image.height()
                pages.append(
                    _ScannedPage(
                        page=self._make_page(target, page_number, "", page_width, page_height),
                        fingerprint=fingerprint,
                    )
                )
        finally:
            document.close()
        return _FileScan(pages, blank_pages, _dedupe_issues(issues))

    def _make_page(
        self,
        target: PageFileTarget,
        page_number: int,
        page_label: str,
        width: int,
        height: int,
    ) -> DuplicatePage:
        return DuplicatePage(
            path=target.path,
            item_id=target.item_id,
            item_title=target.item_title,
            relative_path=target.item_relative or target.path.name,
            format=target.format,
            page_number=page_number,
            page_label=page_label,
            width=int(width),
            height=int(height),
        )

    def _group_pages(self, scanned_pages: list[_ScannedPage]) -> tuple[DuplicatePageGroup, ...]:
        groups: list[list[_ScannedPage]] = []
        representatives: list[_Fingerprint] = []
        bands: dict[tuple[int, int], list[int]] = {}
        pixel_groups: dict[str, int] = {}
        for scanned in scanned_pages:
            fingerprint = scanned.fingerprint
            candidates: set[int] = set()
            exact_group = pixel_groups.get(fingerprint.pixel_hash)
            if exact_group is not None:
                candidates.add(exact_group)
            for band in range(_BAND_COUNT):
                key = (band, (fingerprint.dhash >> (band * _BAND_BITS)) & 0xFF)
                candidates.update(bands.get(key, ()))
            matched: int | None = None
            for candidate in sorted(candidates):
                if self._is_duplicate(representatives[candidate], fingerprint):
                    matched = candidate
                    break
            if matched is not None:
                groups[matched].append(scanned)
                continue
            group_index = len(groups)
            groups.append([scanned])
            representatives.append(fingerprint)
            pixel_groups.setdefault(fingerprint.pixel_hash, group_index)
            for band in range(_BAND_COUNT):
                key = (band, (fingerprint.dhash >> (band * _BAND_BITS)) & 0xFF)
                bands.setdefault(key, []).append(group_index)
        duplicate_groups: list[DuplicatePageGroup] = []
        for members in groups:
            if len(members) < 2:
                continue
            pages = sorted(
                (member.page for member in members),
                key=lambda page: (natural_key(str(page.path)), page.page_number),
            )
            duplicate_groups.append(DuplicatePageGroup(pages=tuple(pages)))
        duplicate_groups.sort(
            key=lambda group: (
                -len(group.pages),
                natural_key(str(group.pages[0].path)),
                group.pages[0].page_number,
                natural_key(str(group.pages[-1].path)),
                group.pages[-1].page_number,
            )
        )
        return tuple(duplicate_groups)

    def _is_duplicate(self, representative: _Fingerprint, candidate: _Fingerprint) -> bool:
        if representative.aspect_ratio > 0 and candidate.aspect_ratio > 0:
            delta = abs(representative.aspect_ratio - candidate.aspect_ratio) / max(
                representative.aspect_ratio, candidate.aspect_ratio
            )
            if delta > self.aspect_threshold:
                return False
        if representative.pixel_hash == candidate.pixel_hash:
            return True
        if hamming_distance(representative.dhash, candidate.dhash) > self.max_distance:
            return False
        return (
            max(
                abs(left - right)
                for left, right in zip(representative.mean_rgb, candidate.mean_rgb, strict=True)
            )
            <= self.color_threshold
        )


def _dedupe_issues(issues: list[DuplicatePageIssue]) -> list[DuplicatePageIssue]:
    seen: set[tuple[Path, str]] = set()
    result: list[DuplicatePageIssue] = []
    for issue in issues:
        key = (issue.path, issue.kind)
        if key in seen:
            continue
        seen.add(key)
        result.append(issue)
    return result


def _pdf_contains_encrypt_marker(path: Path) -> bool:
    overlap = b""
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    return False
                data = overlap + chunk
                if b"/Encrypt" in data:
                    return True
                overlap = data[-16:]
    except OSError:
        raise _FileIssue(ISSUE_UNREADABLE) from None


def _pdf_render_size(width_pt: float, height_pt: float) -> tuple[int, int]:
    if width_pt <= 0 or height_pt <= 0:
        return _PDF_RENDER_PX, _PDF_RENDER_PX
    scale = _PDF_RENDER_PX / max(width_pt, height_pt)
    return (
        max(8, round(width_pt * scale)),
        max(8, round(height_pt * scale)),
    )


def _qimage_to_rgb(image, qimage_class) -> Image.Image:
    rgba = image.convertToFormat(qimage_class.Format.Format_RGBA8888)
    width, height = rgba.width(), rgba.height()
    stride = rgba.bytesPerLine()
    raw = bytes(rgba.constBits())
    if len(raw) < stride * height:
        raise ValueError("incomplete PDF page render")
    rgba_image = Image.frombytes("RGBA", (width, height), raw, "raw", "RGBA", stride, 1)
    rgb = Image.new("RGB", (width, height), (255, 255, 255))
    rgb.paste(rgba_image.convert("RGB"), mask=rgba_image.getchannel("A"))
    return rgb


def scan_page_file_payload(
    path: Path, page_format: str, limits: PageScanLimits
) -> dict[str, object]:
    """Scan one CBZ/PDF file inside the W1 worker and return a JSON-safe payload."""
    scanner = DuplicatePageScanner(limits=limits)
    target = PageFileTarget(path=Path(path), format=page_format)
    try:
        try:
            stat_result = target.path.stat()
        except OSError:
            raise _FileIssue(ISSUE_UNREADABLE) from None
        if not target.path.is_file():
            raise _FileIssue(ISSUE_UNREADABLE)
        if stat_result.st_size > limits.max_file_bytes:
            raise _FileIssue(ISSUE_TOO_LARGE)
        if page_format == PAGE_FORMAT_PDF:
            scan = scanner._scan_pdf(target, _is_cancelled)
        elif page_format == PAGE_FORMAT_CBZ:
            scan = scanner._scan_cbz(target, _is_cancelled)
        else:
            raise _FileIssue(ISSUE_UNREADABLE)
    except _FileIssue as issue:
        return {"file_issue": issue.kind}
    return {
        "blank_pages": scan.blank_pages,
        "issues": [[issue.kind, issue.detail] for issue in scan.issues],
        "pages": [
            {
                "page_number": item.page.page_number,
                "page_label": item.page.page_label,
                "width": item.page.width,
                "height": item.page.height,
                "fingerprint": {
                    "blank": item.fingerprint.blank,
                    "pixel_hash": item.fingerprint.pixel_hash,
                    "dhash": item.fingerprint.dhash,
                    "mean_rgb": list(item.fingerprint.mean_rgb),
                    "aspect_ratio": item.fingerprint.aspect_ratio,
                },
            }
            for item in scan.pages
        ],
    }
