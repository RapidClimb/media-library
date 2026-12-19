"""Value objects for image root cards and album views."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AlbumRef:
    """Identifies what an album view is currently showing."""

    kind: str  # "collection" | "folder" | "image"
    collection_id: int | None = None
    path: str | None = None
    item_id: int | None = None


@dataclass(frozen=True, slots=True)
class AlbumImage:
    path: str
    name: str
    relative_path: str
    availability: str = "available"


@dataclass(frozen=True, slots=True)
class AlbumFolder:
    name: str
    path: str
    cover_path: str | None
    image_count: int
    folder_count: int
    availability: str = "available"


@dataclass(frozen=True, slots=True)
class AlbumView:
    ref: AlbumRef
    title: str
    images: tuple[AlbumImage, ...] = ()
    folders: tuple[AlbumFolder, ...] = ()

    @property
    def image_count(self) -> int:
        return len(self.images)

    @property
    def folder_count(self) -> int:
        return len(self.folders)


@dataclass(frozen=True, slots=True)
class ImageRootEntry:
    """One card in the image category root grid."""

    kind: str  # "image" | "image_folder" | "collection"
    title: str
    entry_id: str
    cover_path: str | None
    availability: str = "available"
    image_count: int = 0
    folder_count: int = 0
    item_id: int | None = None
    collection_id: int | None = None
    folder_path: str | None = None
    description: str = ""

    @property
    def is_folder(self) -> bool:
        return self.kind in ("image_folder", "collection")

    def ref(self) -> AlbumRef:
        if self.kind == "collection":
            return AlbumRef(kind="collection", collection_id=self.collection_id)
        if self.kind == "image_folder":
            return AlbumRef(kind="folder", path=self.folder_path, item_id=self.item_id)
        return AlbumRef(kind="image", path=self.folder_path, item_id=self.item_id)
