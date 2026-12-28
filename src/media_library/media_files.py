"""Discover playable or viewable media files inside one library item."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .categories import (
    ACTION_CATEGORIES,
    AUDIO_EXTENSIONS,
    CATEGORY_MEDIA_EXTENSIONS,
    DEFAULT_CATEGORY_REGISTRY,
    IMAGE_EXTENSIONS,
    MEDIA_EXTENSION_CATEGORIES,
    PLAYBACK_CATEGORIES,
    TRACKED_CATEGORIES,
    VIDEO_EXTENSIONS,
    VIEWABLE_CATEGORIES,
    CategoryRegistry,
)
from .filesystem import directory_stat, regular_file_stat, walk_without_links
from .library import LibraryItem
from .path_identity import natural_key

__all__ = [
    "ACTION_CATEGORIES",
    "AUDIO_EXTENSIONS",
    "CATEGORY_MEDIA_EXTENSIONS",
    "IMAGE_EXTENSIONS",
    "MEDIA_EXTENSION_CATEGORIES",
    "PLAYBACK_CATEGORIES",
    "TRACKED_CATEGORIES",
    "VIDEO_EXTENSIONS",
    "VIEWABLE_CATEGORIES",
    "MediaFile",
    "discover_media_files",
    "is_item_action_available",
    "is_supported_media_filename",
    "media_action",
    "natural_sort_key",
]

_IGNORED_DIRECTORIES = frozenset({"__macosx"})


@dataclass(frozen=True, slots=True)
class MediaFile:
    path: Path
    relative_path: str


def natural_sort_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Sort episode/track-like names naturally, e.g. 2 before 10."""
    return natural_key(text)


def media_action(
    category: str, *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> str | None:
    """Return ``play``, ``view``, or None for a category."""
    return registry.media_action(category)


def is_supported_media_filename(
    category: str,
    filename: str,
    *,
    registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY,
) -> bool:
    return registry.supports_media_filename(category, filename)


def is_item_action_available(
    item: LibraryItem, *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> bool:
    """Whether an enabled action button can be offered for this item."""
    if item.category not in registry.action_categories() or item.availability != "available":
        return False
    if item.kind == "folder":
        return True
    return registry.supports_media_filename(item.category, item.name)


def discover_media_files(
    item: LibraryItem, *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> list[MediaFile]:
    """Return ordered media files: the file itself, or all nested files in a folder."""
    extensions = registry.category_media_extensions().get(item.category)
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
