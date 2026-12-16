"""Value objects and constants for the library catalog."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

FOLDER_CATEGORIES: tuple[str, ...] = ("games", "anime", "videos", "images", "voice")
CATEGORY_ORDER: dict[str, int] = {
    category: index for index, category in enumerate(FOLDER_CATEGORIES)
}
CATEGORY_FOLDER_NAMES: dict[str, str] = {
    "games": "游戏",
    "anime": "番剧",
    "videos": "视频",
    "images": "图片",
    "voice": "音声",
}
IGNORED_NAMES = frozenset({"thumbs.db", "desktop.ini", "system volume information", "$recycle.bin"})
IGNORED_SIDECAR_EXTENSIONS = frozenset(
    {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup", ".lrc"}
)


class LibraryError(RuntimeError):
    """A user-facing library configuration or scanning problem."""


def is_ignored_name(name: str) -> bool:
    """Hide dotfiles, folder metadata, and sidecar subtitles/lyrics from the catalog."""
    if name.startswith(".") or name.casefold() in IGNORED_NAMES:
        return True
    return Path(name).suffix.casefold() in IGNORED_SIDECAR_EXTENSIONS


@dataclass(frozen=True, slots=True)
class VolumeIdentity:
    serial: str
    label: str
    relative_path: str


@dataclass(frozen=True, slots=True)
class RootRecord:
    id: int
    category: str
    volume_serial: str
    volume_label: str
    relative_path: str
    last_known_path: str
    is_default: bool
    last_scan_at: str | None
    last_scan_error: str | None
    resolved_root: Path | None
    online: bool


@dataclass(frozen=True, slots=True)
class LibraryItem:
    id: int
    root_id: int
    category: str
    relative_path: str
    name: str
    title: str
    kind: str
    size_bytes: int | None
    modified_ns: int | None
    indexed_at: str
    is_missing: bool
    availability: str
    root_path: str
    full_path: str
    display_title: str | None = None
    is_favorite: bool = False
    icon_path: str | None = None
    cover_path: str | None = None
    rating: int = 0

    @property
    def effective_title(self) -> str:
        return self.display_title or self.title


@dataclass(frozen=True, slots=True)
class RootScanResult:
    root_id: int
    category: str
    status: str
    path: str | None
    indexed: int
    missing: int
    error: str | None = None
    new_item_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ScanReport:
    roots: tuple[RootScanResult, ...]

    @property
    def new_item_ids(self) -> tuple[int, ...]:
        """Ids inserted for the first time by this scan (existing rows are not included)."""
        return tuple(item_id for result in self.roots for item_id in result.new_item_ids)

    @property
    def indexed_count(self) -> int:
        return sum(result.indexed for result in self.roots)

    @property
    def offline_count(self) -> int:
        return sum(result.status == "offline" for result in self.roots)

    @property
    def error_count(self) -> int:
        return sum(result.status == "error" for result in self.roots)


@dataclass(frozen=True, slots=True)
class LibraryStats:
    """Whole-library totals for the sidebar and telemetry strip.

    ``offline`` counts items whose root volume is currently unavailable;
    ``missing`` counts indexed files that disappeared while the volume was
    online. ``size_bytes`` is the last indexed size (``None`` entries add 0).
    """

    total: int
    available: int
    offline: int
    missing: int
    favorites: int
    size_bytes: int
