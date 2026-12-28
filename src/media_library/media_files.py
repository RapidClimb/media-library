"""Discover playable or viewable media files inside one library item."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .filesystem import directory_stat, regular_file_stat, walk_without_links
from .library import LibraryItem
from .path_identity import natural_key

VIDEO_EXTENSIONS = frozenset(
    {
        "mp4",
        "mkv",
        "webm",
        "avi",
        "mov",
        "m4v",
        "ts",
        "m2ts",
        "wmv",
        "flv",
        "mpg",
        "mpeg",
        "ogv",
        "3gp",
        "rmvb",
    }
)
AUDIO_EXTENSIONS = frozenset(
    {"mp3", "flac", "wav", "m4a", "aac", "ogg", "opus", "wma", "ape", "mka", "aiff", "aif"}
)
IMAGE_EXTENSIONS = frozenset(
    {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "avif", "heic", "heif"}
)

CATEGORY_MEDIA_EXTENSIONS: dict[str, frozenset[str]] = {
    "anime": VIDEO_EXTENSIONS,
    "videos": VIDEO_EXTENSIONS,
    "voice": AUDIO_EXTENSIONS,
    "images": IMAGE_EXTENSIONS,
}
MEDIA_EXTENSION_CATEGORIES: dict[str, str] = {
    extension: category
    for category, extensions in CATEGORY_MEDIA_EXTENSIONS.items()
    if category != "anime"
    for extension in extensions
}
PLAYBACK_CATEGORIES = frozenset({"anime", "videos", "voice"})
TRACKED_CATEGORIES = PLAYBACK_CATEGORIES
VIEWABLE_CATEGORIES = frozenset({"images"})
ACTION_CATEGORIES = PLAYBACK_CATEGORIES | VIEWABLE_CATEGORIES
_IGNORED_DIRECTORIES = frozenset({"__macosx"})


@dataclass(frozen=True, slots=True)
class MediaFile:
    path: Path
    relative_path: str


def natural_sort_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Sort episode/track-like names naturally, e.g. 2 before 10."""
    return natural_key(text)


def media_action(category: str) -> str | None:
    """Return ``play``, ``view``, or None for a category."""
    if category in PLAYBACK_CATEGORIES:
        return "play"
    if category in VIEWABLE_CATEGORIES:
        return "view"
    return None


def is_supported_media_filename(category: str, filename: str) -> bool:
    extensions = CATEGORY_MEDIA_EXTENSIONS.get(category)
    if extensions is None:
        return False
    return Path(filename).suffix.lower().lstrip(".") in extensions


def is_item_action_available(item: LibraryItem) -> bool:
    """Whether an enabled action button can be offered for this item."""
    if item.category not in ACTION_CATEGORIES or item.availability != "available":
        return False
    if item.kind == "folder":
        return True
    return is_supported_media_filename(item.category, item.name)


def discover_media_files(item: LibraryItem) -> list[MediaFile]:
    """Return ordered media files: the file itself, or all nested files in a folder."""
    extensions = CATEGORY_MEDIA_EXTENSIONS.get(item.category)
    if extensions is None or item.availability != "available":
        return []
    root = Path(item.full_path)
    if item.kind != "folder":
        if (
            Path(item.name).suffix.lower().lstrip(".") in extensions
            and regular_file_stat(root) is not None
        ):
            return [MediaFile(path=root, relative_path=item.name)]
        return []
    if directory_stat(root) is None:
        return []
    found: list[MediaFile] = []
    for directory, _subdirectories, filenames in walk_without_links(
        root,
        prune_dirs=lambda name: name.startswith(".") or name.casefold() in _IGNORED_DIRECTORIES,
    ):
        current = Path(directory)
        for filename in filenames:
            if filename.startswith("."):
                continue
            if Path(filename).suffix.lower().lstrip(".") not in extensions:
                continue
            path = current / filename
            try:
                relative = path.relative_to(root).as_posix()
            except ValueError:
                continue
            found.append(MediaFile(path=path, relative_path=relative))
    found.sort(key=lambda media: natural_sort_key(media.relative_path))
    return found
