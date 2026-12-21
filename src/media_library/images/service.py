"""Read-only grouping of images, real folders and existing collections."""

from __future__ import annotations

import logging
import os
import stat
from collections.abc import Iterable
from pathlib import Path

from ..collections import CollectionMember, CollectionRecord, CollectionService
from ..filesystem import entry_stat
from ..library import LibraryItem, LibraryService, is_ignored_name
from ..media_files import IMAGE_EXTENSIONS
from ..path_identity import extension_key, natural_key
from .models import AlbumFolder, AlbumImage, AlbumRef, AlbumView, ImageRootEntry

logger = logging.getLogger(__name__)

_IGNORED_DIRECTORIES = frozenset({"__macosx", "$recycle.bin", "system volume information"})


def _is_image_filename(name: str) -> bool:
    return extension_key(name) in IMAGE_EXTENSIONS


def _skip_directory_name(name: str) -> bool:
    return is_ignored_name(name) or name.casefold() in _IGNORED_DIRECTORIES


class ImageCatalogService:
    """Composes the image root grid and album views from existing read models."""

    def __init__(
        self,
        library: LibraryService,
        collections: CollectionService,
    ) -> None:
        self.library = library
        self.collections = collections

    # ------------------------------------------------------------------ filesystem
    def _folder_summary(
        self,
        folder: Path,
        cache: dict[str, tuple[int, int, str | None]] | None = None,
    ) -> tuple[int, int, str | None]:
        """Return image count, folder count, and first image in one walk.

        Callers that render a grid pass a per-render cache, so the root card,
        collection cover and album folder entries share one filesystem scan
        instead of each walking the same subtree again.
        """
        cache_key = os.path.normcase(os.path.normpath(str(folder)))
        if cache is not None and cache_key in cache:
            return cache[cache_key]
        root = Path(folder)
        if not root.is_dir():
            summary: tuple[int, int, str | None] = (0, 0, None)
            if cache is not None:
                cache[cache_key] = summary
            return summary
        images = 0
        folders = 0
        first_key: tuple[tuple[int, int | str], ...] | None = None
        first_path: str | None = None
        pending: list[tuple[Path, str]] = [(root, "")]
        while pending:
            directory, relative_dir = pending.pop()
            try:
                with os.scandir(directory) as iterator:
                    entries = list(iterator)
            except OSError:
                continue
            for entry in entries:
                info = entry_stat(entry)
                if info is None:
                    continue
                name = entry.name
                if is_ignored_name(name):
                    continue
                relative = f"{relative_dir}/{name}" if relative_dir else name
                if stat.S_ISDIR(info.st_mode):
                    if _skip_directory_name(name):
                        continue
                    folders += 1
                    pending.append((Path(entry.path), relative))
                elif stat.S_ISREG(info.st_mode) and _is_image_filename(name):
                    images += 1
                    candidate_key = natural_key(relative)
                    if first_key is None or candidate_key < first_key:
                        first_key = candidate_key
                        first_path = str(Path(entry.path))
        summary = (images, folders, first_path)
        if cache is not None:
            cache[cache_key] = summary
        return summary

    def first_image(self, folder: Path | str) -> str | None:
        return self._folder_summary(Path(folder))[2]

    def folder_counts(self, folder: Path | str) -> tuple[int, int]:
        """Return (recursive image count, recursive subfolder count)."""
        images, folders, _ = self._folder_summary(Path(folder))
        return images, folders

    def _folder_album_nodes(
        self,
        folder: Path,
        cache: dict[str, tuple[int, int, str | None]] | None = None,
    ) -> tuple[list[AlbumImage], list[AlbumFolder], str]:
        images: list[AlbumImage] = []
        folders: list[AlbumFolder] = []
        if not folder.is_dir():
            return images, folders, "available"
        try:
            with os.scandir(folder) as iterator:
                entries = list(iterator)
        except OSError:
            return images, folders, "missing"
        for entry in entries:
            info = entry_stat(entry)
            if info is None:
                continue
            name = entry.name
            if is_ignored_name(name):
                continue
            if stat.S_ISDIR(info.st_mode):
                if _skip_directory_name(name):
                    continue
                child = Path(entry.path)
                image_count, folder_count, cover_path = self._folder_summary(child, cache)
                if image_count == 0:
                    continue
                folders.append(
                    AlbumFolder(
                        name=name,
                        path=str(child),
                        cover_path=cover_path,
                        image_count=image_count,
                        folder_count=folder_count,
                    )
                )
            elif stat.S_ISREG(info.st_mode) and _is_image_filename(name):
                images.append(
                    AlbumImage(
                        path=entry.path,
                        name=name,
                        relative_path=name,
                    )
                )
        folders.sort(key=lambda node: natural_key(node.name))
        images.sort(key=lambda node: natural_key(node.name))
        return images, folders, "available"

    # ------------------------------------------------------------------ library/collection data
    def _all_items(self) -> dict[int, LibraryItem]:
        # Root visibility is applied below, after built-in collection membership
        # is known.  Keep mixed-hidden image items available to collection cards.
        return {
            item.id: item for item in self.library.list_items("images", include_mixed_hidden=True)
        }

    def _collection_data(
        self,
    ) -> list[tuple[CollectionRecord, list[CollectionMember]]]:
        data: list[tuple[CollectionRecord, list[CollectionMember]]] = []
        for record in self.collections.list_collections():
            try:
                members = list(self.collections.list_members(record.id))
            except Exception:
                logger.exception("Could not list members for collection %s", record.id)
                members = []
            data.append((record, members))
        return data

    def _image_members(
        self, members: Iterable[CollectionMember], items: dict[int, LibraryItem]
    ) -> list[LibraryItem]:
        result: list[LibraryItem] = []
        for member in members:
            item = items.get(member.item_id)
            if item is None or item.category != "images":
                continue
            if item.kind == "folder" or _is_image_filename(item.name):
                result.append(item)
        result.sort(key=lambda item: (natural_key(item.name), item.id))
        return result

    def _item_cover(
        self,
        item: LibraryItem,
        cache: dict[str, tuple[int, int, str | None]] | None = None,
    ) -> str | None:
        if item.cover_path:
            return item.cover_path
        if item.availability != "available":
            return None
        if item.kind == "folder":
            return self._folder_summary(Path(item.full_path), cache)[2]
        if _is_image_filename(item.name) and Path(item.full_path).is_file():
            return item.full_path
        return None

    def _collection_album(
        self,
        collection_id: int,
        members: list[CollectionMember],
        items: dict[int, LibraryItem],
        cache: dict[str, tuple[int, int, str | None]] | None = None,
    ) -> AlbumView:
        image_items = self._image_members(members, items)
        images: list[AlbumImage] = []
        folders: list[AlbumFolder] = []
        for item in image_items:
            if item.kind == "folder":
                child = Path(item.full_path)
                if item.availability == "available" and child.is_dir():
                    count, folder_count, cover = self._folder_summary(child, cache)
                else:
                    cover = None
                    count, folder_count = 0, 0
                folders.append(
                    AlbumFolder(
                        name=item.name,
                        path=str(child),
                        cover_path=cover,
                        image_count=count,
                        folder_count=folder_count,
                        availability=item.availability,
                    )
                )
            else:
                images.append(
                    AlbumImage(
                        path=item.full_path,
                        name=item.name,
                        relative_path=item.name,
                        availability=item.availability,
                    )
                )
        folders.sort(key=lambda node: (natural_key(node.name), node.path.casefold()))
        images.sort(key=lambda node: (natural_key(node.name), node.path.casefold()))
        return AlbumView(
            ref=AlbumRef(kind="collection", collection_id=collection_id),
            title="",
            images=tuple(images),
            folders=tuple(folders),
        )

    def _collection_cover(
        self,
        cover_item_id: int | None,
        image_items: list[LibraryItem],
        items: dict[int, LibraryItem],
        cache: dict[str, tuple[int, int, str | None]] | None = None,
    ) -> str | None:
        if cover_item_id is not None:
            cover_item = items.get(cover_item_id)
            if cover_item is not None:
                cover = self._item_cover(cover_item, cache)
                if cover:
                    return cover
        for item in image_items:
            cover = self._item_cover(item, cache)
            if cover:
                return cover
        return None

    # ------------------------------------------------------------------ public queries
    def root_entries(self) -> list[ImageRootEntry]:
        items = self._all_items()
        collection_data = self._collection_data()
        folder_cache: dict[str, tuple[int, int, str | None]] = {}
        collected_ids: set[int] = set()
        for _, members in collection_data:
            collected_ids.update(member.item_id for member in members)
        # Mixed-assigned items are hidden from original category views.
        hidden_by_mixed = self.library.hidden_library_item_ids()
        entries: list[ImageRootEntry] = []
        for item in items.values():
            if item.category != "images":
                continue
            if item.id in collected_ids or item.id in hidden_by_mixed:
                continue
            if item.kind == "folder":
                if item.availability == "available":
                    count, folder_count, folder_cover = self._folder_summary(
                        Path(item.full_path), folder_cache
                    )
                else:
                    count, folder_count, folder_cover = 0, 0, None
                entries.append(
                    ImageRootEntry(
                        kind="image_folder",
                        title=item.effective_title,
                        entry_id=f"item:{item.id}",
                        cover_path=item.cover_path or folder_cover,
                        availability=item.availability,
                        image_count=count,
                        folder_count=folder_count,
                        item_id=item.id,
                        folder_path=item.full_path,
                        description=item.name,
                    )
                )
            elif _is_image_filename(item.name):
                if item.availability == "available" and not Path(item.full_path).is_file():
                    continue
                cover_path = item.cover_path or (
                    item.full_path if item.availability == "available" else None
                )
                entries.append(
                    ImageRootEntry(
                        kind="image",
                        title=item.effective_title,
                        entry_id=f"item:{item.id}",
                        cover_path=cover_path,
                        availability=item.availability,
                        image_count=1,
                        item_id=item.id,
                        folder_path=item.full_path,
                        description=item.name,
                    )
                )
        for record, members in collection_data:
            image_items = self._image_members(members, items)
            if not image_items:
                continue
            image_count = 0
            folder_count = 0
            for item in image_items:
                if item.kind == "folder":
                    if item.availability == "available":
                        child_images, child_folders, _ = self._folder_summary(
                            Path(item.full_path), folder_cache
                        )
                        image_count += child_images
                        folder_count += child_folders
                    else:
                        folder_count += 1
                else:
                    image_count += 1
            entries.append(
                ImageRootEntry(
                    kind="collection",
                    title=record.name,
                    entry_id=f"collection:{record.id}",
                    cover_path=self._collection_cover(
                        record.cover_item_id, image_items, items, folder_cache
                    ),
                    availability="available",
                    image_count=image_count,
                    folder_count=folder_count,
                    collection_id=record.id,
                    description=record.description,
                )
            )
        entries.sort(
            key=lambda entry: (
                0 if entry.kind == "collection" else 1,
                natural_key(entry.title),
                entry.entry_id,
            )
        )
        return entries

    def open_entry(self, entry: ImageRootEntry) -> AlbumView:
        if entry.kind == "collection":
            if entry.collection_id is None:
                raise ValueError("Collection entry is missing its collection id.")
            return self.open_collection(entry.collection_id)
        if entry.kind == "image_folder":
            if entry.folder_path is None:
                raise ValueError("Image folder entry is missing its folder path.")
            return self.open_folder(entry.folder_path, title=entry.title, item_id=entry.item_id)
        if entry.kind == "image":
            if entry.folder_path is None:
                raise ValueError("Image entry is missing its folder path.")
            name = Path(entry.folder_path).name
            return AlbumView(
                ref=AlbumRef(kind="image", path=entry.folder_path, item_id=entry.item_id),
                title=entry.title,
                images=(
                    AlbumImage(
                        path=entry.folder_path,
                        name=name,
                        relative_path=name,
                        availability=entry.availability,
                    ),
                ),
            )
        raise ValueError(f"Unknown image entry kind: {entry.kind}")

    def open_collection(self, collection_id: int) -> AlbumView:
        items = self._all_items()
        folder_cache: dict[str, tuple[int, int, str | None]] = {}
        for record, members in self._collection_data():
            if record.id == collection_id:
                view = self._collection_album(record.id, members, items, folder_cache)
                return AlbumView(
                    ref=view.ref,
                    title=record.name,
                    images=view.images,
                    folders=view.folders,
                )
        raise ValueError(f"Collection {collection_id} does not exist")

    def open_folder(
        self,
        folder_path: str | Path,
        *,
        title: str | None = None,
        item_id: int | None = None,
    ) -> AlbumView:
        folder = Path(folder_path)
        images, folders, availability = self._folder_album_nodes(folder, {})
        if title is None:
            title = folder.name
        ref = AlbumRef(kind="folder", path=str(folder), item_id=item_id)
        if availability != "available":
            ref = AlbumRef(kind="folder", path=str(folder), item_id=item_id)
        return AlbumView(ref=ref, title=title, images=tuple(images), folders=tuple(folders))

    def nested_folder(self, view: AlbumView, folder_name: str) -> AlbumFolder | None:
        for folder in view.folders:
            if folder.name == folder_name:
                return folder
        return None
