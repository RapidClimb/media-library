"""The inbox folder and local, non-destructive category suggestions."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .library import LibraryItem, is_ignored_name
from .media_files import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from .paths import AppPaths

logger = logging.getLogger(__name__)

INBOX_CATEGORY = "inbox"
INBOX_DIR_NAME = "待整理"
_ANIME_NAME_RE = re.compile(
    r"(?i)(?:\bS\d{1,2}\s*E\d{1,3}\b|\bEP(?:ISODE)?[\s._-]*\d{1,3}\b"
    r"|\bSEASON[\s._-]*\d+\b|第\s*\d+\s*[话話集]|番剧|新番|アニメ|anime|合集)"
)
_MAX_SUGGESTION_FILES = 2000


@dataclass(frozen=True, slots=True)
class InboxEntry:
    path: Path
    name: str
    title: str
    kind: str
    is_directory: bool
    size_bytes: int | None
    modified_ns: int


@dataclass(frozen=True, slots=True)
class CategorySuggestion:
    category: str
    confidence: int
    reasons: tuple[str, ...]


def _entry_from_stat(
    path: Path, name: str, *, is_directory: bool, stat: os.stat_result
) -> InboxEntry:
    if is_directory:
        kind = "folder"
        title = name
        size_bytes = None
    else:
        kind = path.suffix.lower().lstrip(".") or "file"
        title = path.stem or name
        size_bytes = int(stat.st_size)
    return InboxEntry(
        path=path,
        name=name,
        title=title,
        kind=kind,
        is_directory=is_directory,
        size_bytes=size_bytes,
        modified_ns=int(stat.st_mtime_ns),
    )


def _looks_like_anime(text: str) -> bool:
    return bool(_ANIME_NAME_RE.search(text))


def suggest_categories(entry: InboxEntry) -> list[CategorySuggestion]:
    """Return ranked category suggestions derived only from the item's own files/names."""
    if not entry.is_directory:
        suffix = entry.path.suffix.lower().lstrip(".")
        if suffix == "exe":
            return [CategorySuggestion("games", 95, ("executable",))]
        if suffix in VIDEO_EXTENSIONS:
            if _looks_like_anime(entry.name):
                return [
                    CategorySuggestion("anime", 85, ("video_files", "anime_naming")),
                    CategorySuggestion("videos", 55, ("video_files",)),
                ]
            return [
                CategorySuggestion("videos", 80, ("video_files",)),
                CategorySuggestion("anime", 55, ("video_files",)),
            ]
        if suffix in AUDIO_EXTENSIONS:
            return [CategorySuggestion("voice", 90, ("audio_files",))]
        if suffix in IMAGE_EXTENSIONS:
            return [CategorySuggestion("images", 90, ("image_files",))]
        return []

    executable_count = 0
    video_count = 0
    audio_count = 0
    image_count = 0
    anime_naming = _looks_like_anime(entry.name)
    inspected = 0
    try:
        for directory, subdirectories, filenames in os.walk(entry.path, followlinks=False):
            subdirectories[:] = [
                name
                for name in subdirectories
                if not name.startswith(".") and not is_ignored_name(name)
            ]
            if _looks_like_anime(Path(directory).name):
                anime_naming = True
            for filename in filenames:
                if is_ignored_name(filename):
                    continue
                inspected += 1
                suffix = Path(filename).suffix.lower().lstrip(".")
                if suffix == "exe":
                    executable_count += 1
                    return [CategorySuggestion("games", 90, ("executable_files",))]
                if suffix in VIDEO_EXTENSIONS:
                    video_count += 1
                elif suffix in AUDIO_EXTENSIONS:
                    audio_count += 1
                elif suffix in IMAGE_EXTENSIONS:
                    image_count += 1
                if _looks_like_anime(filename):
                    anime_naming = True
                if inspected >= _MAX_SUGGESTION_FILES:
                    break
            if inspected >= _MAX_SUGGESTION_FILES:
                break
    except OSError:
        logger.warning("Could not fully inspect inbox candidate %s", entry.path, exc_info=True)
    if executable_count:
        return [CategorySuggestion("games", 90, ("executable_files",))]
    if video_count:
        if anime_naming:
            return [
                CategorySuggestion("anime", 85, ("video_files", "anime_naming")),
                CategorySuggestion("videos", 55, ("video_files",)),
            ]
        return [
            CategorySuggestion("videos", 80, ("video_files",)),
            CategorySuggestion("anime", 55, ("video_files",)),
        ]
    if audio_count:
        return [CategorySuggestion("voice", 90, ("audio_files",))]
    if image_count:
        return [CategorySuggestion("images", 90, ("image_files",))]
    return []


class InboxService:
    """List the top-level contents of the inbox without indexing them into the catalog."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.directory = paths.inbox_dir

    def ensure_inbox(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        return self.directory

    def describe(self, path: Path | str) -> InboxEntry | None:
        candidate = Path(path)
        try:
            if candidate.parent.resolve() != self.directory.resolve():
                return None
            if candidate.is_symlink() or candidate.is_junction():
                return None
            stat = candidate.stat()
            is_directory = candidate.is_dir()
        except OSError:
            return None
        return _entry_from_stat(candidate, candidate.name, is_directory=is_directory, stat=stat)

    def entries(self, query: str = "") -> list[InboxEntry]:
        if not self.directory.is_dir():
            return []
        needle = query.strip().casefold()
        result: list[InboxEntry] = []
        try:
            with os.scandir(self.directory) as iterator:
                scanned = list(iterator)
        except OSError:
            logger.exception("Could not list inbox %s", self.directory)
            return []
        for entry in scanned:
            if is_ignored_name(entry.name):
                continue
            try:
                if entry.is_symlink():
                    continue
                path = Path(entry.path)
                if path.is_junction():
                    continue
                is_directory = entry.is_dir(follow_symlinks=False)
                stat = entry.stat(follow_symlinks=False)
                item = _entry_from_stat(path, entry.name, is_directory=is_directory, stat=stat)
            except OSError:
                logger.warning("Skipping unreadable inbox entry %s", entry.path, exc_info=True)
                continue
            if (
                needle
                and needle not in item.title.casefold()
                and needle not in item.name.casefold()
            ):
                continue
            result.append(item)
        result.sort(key=lambda entry: (entry.title.casefold(), entry.name.casefold()))
        return result

    def to_library_item(self, entry: InboxEntry, item_id: int) -> LibraryItem:
        modified = datetime.fromtimestamp(entry.modified_ns / 1_000_000_000, tz=UTC)
        return LibraryItem(
            id=item_id,
            root_id=0,
            category=INBOX_CATEGORY,
            relative_path=entry.name,
            name=entry.name,
            title=entry.title,
            kind=entry.kind,
            size_bytes=entry.size_bytes,
            modified_ns=entry.modified_ns,
            indexed_at=modified.isoformat(timespec="seconds"),
            is_missing=False,
            availability="available",
            root_path=str(self.directory),
            full_path=str(entry.path),
        )

    def library_items(self, query: str = "") -> list[LibraryItem]:
        return [
            self.to_library_item(entry, -(index + 1))
            for index, entry in enumerate(self.entries(query))
        ]

    def suggestions(self, entry: InboxEntry) -> list[CategorySuggestion]:
        return suggest_categories(entry)
