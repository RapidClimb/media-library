"""Read-only metadata health checks for the library health panel."""

from __future__ import annotations

from dataclasses import dataclass

from .library import LibraryItem, LibraryService
from .metadata import EffectiveMetadata, MetadataService
from .tagging import TagService

HEALTH_ISSUES: tuple[str, ...] = (
    "cover",
    "creator",
    "description",
    "tags",
    "link",
    "release_date",
)


@dataclass(frozen=True, slots=True)
class MetadataHealthRecord:
    item: LibraryItem
    missing: tuple[str, ...]

    @property
    def healthy(self) -> bool:
        return not self.missing


def collect_metadata_health(
    library: LibraryService, metadata: MetadataService, tags: TagService
) -> list[MetadataHealthRecord]:
    """Report missing cover/creator/description/tags/source/release date per media item."""
    items = library.list_items()
    effective = metadata.effective_many(item.id for item in items)
    records: list[MetadataHealthRecord] = []
    for item in items:
        fields = effective.get(item.id, EffectiveMetadata())
        missing: list[str] = []
        if not item.cover_path:
            missing.append("cover")
        if not str(fields.fields.get("creator", "")).strip():
            missing.append("creator")
        if not str(fields.fields.get("description", "")).strip():
            missing.append("description")
        if not tags.tags_for_item(item.id):
            missing.append("tags")
        if fields.link is None:
            missing.append("link")
        if not str(fields.fields.get("release_date", "")).strip():
            missing.append("release_date")
        records.append(MetadataHealthRecord(item=item, missing=tuple(missing)))
    return records
