"""Read-only, category-aware metadata health checks for the health panel.

Different media kinds have different useful metadata.  A voice work is
incomplete without its circle, artists, and voice actors; a personal video does
not need an online source link.  The rules below keep the check actionable
instead of flagging every item for the same generic checklist.
"""

from __future__ import annotations

from dataclasses import dataclass

from .library import LibraryItem, LibraryService
from .metadata import EffectiveMetadata, MetadataService
from .tagging import TagService

# Canonical display/filter order.  Category rules below reference these keys.
HEALTH_ISSUES: tuple[str, ...] = (
    "cover",
    "creator",
    "artists",
    "voice_actors",
    "description",
    "tags",
    "link",
    "release_date",
)

CATEGORY_HEALTH_ISSUES: dict[str, tuple[str, ...]] = {
    "games": ("cover", "creator", "description", "tags", "link", "release_date"),
    "anime": (
        "cover",
        "creator",
        "voice_actors",
        "description",
        "tags",
        "link",
        "release_date",
    ),
    "videos": ("cover", "creator", "description", "tags", "release_date"),
    "images": ("cover", "description", "tags"),
    "voice": (
        "cover",
        "creator",
        "artists",
        "voice_actors",
        "description",
        "tags",
        "link",
        "release_date",
    ),
}
DEFAULT_HEALTH_ISSUES: tuple[str, ...] = (
    "cover",
    "creator",
    "description",
    "tags",
    "link",
    "release_date",
)


def required_issues_for(category: str) -> tuple[str, ...]:
    """Return the required health issues for one category in canonical order."""
    return CATEGORY_HEALTH_ISSUES.get(str(category), DEFAULT_HEALTH_ISSUES)


@dataclass(frozen=True, slots=True)
class MetadataHealthRecord:
    item: LibraryItem
    missing: tuple[str, ...]

    @property
    def healthy(self) -> bool:
        return not self.missing


def _is_missing_issue(
    issue: str,
    item: LibraryItem,
    fields: EffectiveMetadata,
    tags: TagService,
    *,
    tagged_item_ids: set[int] | None = None,
) -> bool:
    values = fields.fields
    if issue == "cover":
        return not item.cover_path
    if issue == "creator":
        return not str(values.get("creator", "")).strip()
    if issue == "artists":
        return not str(values.get("artists", "")).strip()
    if issue == "voice_actors":
        return not str(values.get("voice_actors", "")).strip()
    if issue == "description":
        return not str(values.get("description", "")).strip()
    if issue == "tags":
        if tagged_item_ids is not None:
            return item.id not in tagged_item_ids
        return not tags.tags_for_item(item.id)
    if issue == "link":
        return fields.link is None
    if issue == "release_date":
        return not str(values.get("release_date", "")).strip()
    return False


def collect_metadata_health(
    library: LibraryService, metadata: MetadataService, tags: TagService
) -> list[MetadataHealthRecord]:
    """Report category-specific missing metadata per media item."""
    items = library.list_items()
    effective = metadata.effective_many(item.id for item in items)
    tagged_item_ids: set[int] | None = None
    loader = getattr(tags, "item_ids_with_any_tag", None)
    if callable(loader):
        tagged_item_ids = loader()
    records: list[MetadataHealthRecord] = []
    for item in items:
        fields = effective.get(item.id, EffectiveMetadata())
        required = set(required_issues_for(item.category))
        missing = tuple(
            issue
            for issue in HEALTH_ISSUES
            if issue in required
            and _is_missing_issue(issue, item, fields, tags, tagged_item_ids=tagged_item_ids)
        )
        records.append(MetadataHealthRecord(item=item, missing=missing))
    return records
