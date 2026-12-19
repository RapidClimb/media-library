"""Value objects and errors for independent mixed collections."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..library import LibraryItem


class MixedCollectionError(RuntimeError):
    """Base error for mixed collection operations."""


class MixedCollectionNotFound(MixedCollectionError):
    """The requested mixed collection does not exist."""


class MixedValidationError(MixedCollectionError):
    """User supplied mixed collection data is invalid."""


class MixedMembershipError(MixedCollectionError):
    """A media item already belongs to another mixed collection."""

    def __init__(
        self, item_id: int, existing_collection_id: int, existing_collection_name: str
    ) -> None:
        self.item_id = int(item_id)
        self.existing_collection_id = int(existing_collection_id)
        self.existing_collection_name = existing_collection_name
        super().__init__(
            f"Item {item_id} already belongs to mixed collection "
            f"'{existing_collection_name}' ({existing_collection_id})."
        )


class MixedScanCancelled(MixedCollectionError):
    """A mixed-collection scan was cancelled; no partial scan result applies."""


@dataclass(frozen=True, slots=True)
class MixedMember:
    """One member node of a mixed collection.

    ``library_item`` is populated for nodes that point at an existing catalog
    item; managed filesystem nodes carry their own path and metadata instead.
    """

    id: int
    collection_id: int
    parent_id: int | None
    source_kind: str
    library_item_id: int | None
    relative_path: str
    path_key: str
    name: str
    title: str
    category: str
    kind: str
    size_bytes: int | None
    modified_ns: int | None
    sort_order: int
    added_at: str
    updated_at: str
    full_path: str
    availability: str
    library_item: LibraryItem | None = None

    @property
    def effective_title(self) -> str:
        if self.library_item is not None:
            return self.library_item.effective_title
        return self.title

    @property
    def is_folder(self) -> bool:
        return self.kind == "folder"


@dataclass(frozen=True, slots=True)
class MixedCollection:
    """A mixed collection row plus summary counts used by the directory page."""

    id: int
    name: str
    source_kind: str
    source_relpath: str
    source_key: str
    cover_node_id: int | None
    effective_cover_node_id: int | None
    ordering_mode: str
    created_at: str
    updated_at: str
    source_path: str
    root_count: int = 0
    member_count: int = 0
    type_counts: dict[str, int] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return self.root_count == 0

    @property
    def is_manual_order(self) -> bool:
        return self.ordering_mode == "manual"

    @property
    def is_folder_backed(self) -> bool:
        return self.source_kind == "folder"


@dataclass(frozen=True, slots=True)
class MixedIgnoredPath:
    path_key: str
    relative_path: str
    kind: str
    ignored_at: str


@dataclass(frozen=True, slots=True)
class MixedScanReport:
    root: str
    scanned: int = 0
    created: int = 0
    removed: int = 0
    updated: int = 0
    ignored: int = 0
    errors: tuple[str, ...] = ()
    changed_collection_ids: tuple[int, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.created or self.removed or self.updated)

    @property
    def ok(self) -> bool:
        return not self.errors
