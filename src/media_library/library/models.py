"""Value objects and constants for the library catalog."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..path_identity import extension_key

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
    extension = extension_key(name)
    return bool(extension) and f".{extension}" in IGNORED_SIDECAR_EXTENSIONS


def item_is_missing(is_missing: object, missing_at: object) -> bool:
    """Return whether either persisted missing marker says an item is missing.

    Scans, relinks and undo keep ``library_items.is_missing`` and
    ``missing_at`` in sync, but a restored or hand-edited catalog can disagree.
    Every reader therefore treats an item as missing when *either* marker is
    set; writers must continue to update both columns together.
    """
    return bool(is_missing) or missing_at is not None


def missing_item_predicate(alias: str | None = None) -> str:
    """Return the SQL predicate matching :func:`item_is_missing`.

    ``alias`` is a trusted identifier chosen in source (for example ``"li"``),
    never a value supplied by a user or read from the catalog.
    """
    prefix = f"{alias}." if alias else ""
    return f"({prefix}is_missing = 1 OR {prefix}missing_at IS NOT NULL)"


@dataclass(frozen=True, slots=True)
class VolumeIdentity:
    serial: str
    label: str
    relative_path: str


#: Root state names shared with ``MaintenanceService.RootHealth`` and the
#: unavailable (N-14) view.  ``volume_offline`` means the recorded volume could
#: not be located at all; ``path_missing`` means the volume is mounted but the
#: registered folder is missing or is not a directory.
ROOT_STATE_ONLINE = "online"
ROOT_STATE_VOLUME_OFFLINE = "volume_offline"
ROOT_STATE_PATH_MISSING = "path_missing"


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
    volume_mounted: bool = True

    @property
    def state(self) -> str:
        """Distinguish a missing folder from an unmounted volume (N-14)."""
        if self.online:
            return ROOT_STATE_ONLINE
        if self.volume_serial and not self.volume_mounted:
            return ROOT_STATE_VOLUME_OFFLINE
        return ROOT_STATE_PATH_MISSING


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
    missing_at: str | None = None
    badges: tuple[str, ...] = ()
    game_status: str | None = None
    game_updated_at: str | None = None
    game_last_started_at: str | None = None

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
    added: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0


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

    @property
    def added_count(self) -> int:
        return sum(result.added for result in self.roots)

    @property
    def updated_count(self) -> int:
        return sum(result.updated for result in self.roots)

    @property
    def skipped_count(self) -> int:
        return sum(result.skipped for result in self.roots)

    @property
    def failed_count(self) -> int:
        return sum(result.failed for result in self.roots)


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
