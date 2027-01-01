"""Catalog presentation rules extracted from the main window.

Badges, hidden counts and membership links need data from built-in collections
and mixed collections. Keeping that composition here makes the main window a
shell and lets the rules be tested without Qt.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ...categories import FOLDER_CATEGORIES
from ...game_progress import GAME_PROGRESS_STATUSES

if TYPE_CHECKING:
    from ..service_contracts import CatalogReadContext

logger = logging.getLogger(__name__)
_GAME_STATUSES = frozenset(GAME_PROGRESS_STATUSES)


@dataclass(frozen=True, slots=True)
class CatalogPageQuery:
    """Immutable snapshot of the catalog filters, safe to run off the UI thread."""

    category: str | None
    query: str = ""
    tag_ids: tuple[int, ...] = ()
    excluded_tag_ids: tuple[int, ...] = ()
    tag_match: str = "any"
    favorites_only: bool = False
    sort: str = "default"
    rating_min: int = 0
    year_from: int | None = None
    year_to: int | None = None
    creator: str = ""
    artists: str = ""
    voice_actors: str = ""
    availability: str = "all"
    completion: str = "all"
    game_status: str = "all"
    include_text: bool = True
    limit: int = 300
    offset: int = 0
    generation: int = 0
    preserve_selection: bool = False
    selected_id: int | None = None
    scroll_value: int = 0
    append: bool = False


class CatalogController:
    def __init__(self, context: CatalogReadContext) -> None:
        self._context = context
        self._badge_cache_key: tuple[int | None, int | None] | None = None
        self._badge_cache_value: tuple[set[int], dict[int, int]] | None = None

    def _badge_sets(self) -> tuple[set[int], dict[int, int]]:
        collections = self._context.collections
        mixed = self._context.mixed
        col_rev = getattr(collections, "revision", None)
        mix_rev = getattr(mixed, "revision", None)
        key = (col_rev, mix_rev)
        if col_rev is not None and mix_rev is not None and self._badge_cache_key == key:
            cached = self._badge_cache_value
            if cached is not None:
                return cached
        image_collection_ids = collections.image_member_ids()
        mixed_memberships = mixed.library_item_memberships()
        value = (image_collection_ids, mixed_memberships)
        if col_rev is not None and mix_rev is not None:
            self._badge_cache_key = key
            self._badge_cache_value = value
        return value

    def items_with_badges(self, items: list[Any]) -> list[Any]:
        if not items:
            return items
        t = self._context.translator.tr
        try:
            image_collection_ids, mixed_memberships = self._badge_sets()
        except Exception:
            logger.exception("Could not compute collection badges")
            return items
        result: list[Any] = []
        for item in items:
            badges: list[str] = []
            if item.category == "games" and item.game_status in _GAME_STATUSES:
                badges.append(t(f"game.progress.status.{item.game_status}"))
            if item.id in image_collection_ids:
                badges.append(t("collection.badge.images"))
            if item.id in mixed_memberships:
                badges.append(t("collection.badge.mixed"))
            result.append(replace(item, badges=tuple(badges)) if badges else item)
        return result

    def query_page(self, request: CatalogPageQuery) -> tuple[list[Any], int]:
        """Run one bounded catalog page; safe to call from a worker thread."""
        page = self._context.library.query_items_page(
            request.category,
            request.query,
            tag_ids=request.tag_ids,
            excluded_tag_ids=request.excluded_tag_ids,
            tag_match=request.tag_match,
            favorites_only=request.favorites_only,
            sort=request.sort,
            rating_min=request.rating_min,
            year_from=request.year_from,
            year_to=request.year_to,
            creator=request.creator,
            artists=request.artists,
            voice_actors=request.voice_actors,
            availability=request.availability,
            completion=request.completion,
            game_status=request.game_status,
            include_text=request.include_text,
            limit=request.limit,
            offset=request.offset,
        )
        return self.items_with_badges(page.items), page.total

    def hidden_count(self, category: str) -> int:
        if category not in FOLDER_CATEGORIES:
            return 0
        try:
            return int(self._context.library.hidden_counts_by_category().get(category, 0))
        except Exception:
            logger.exception("Could not count mixed-hidden items")
            return 0

    def hidden_mixed_items(self, category: str) -> list[tuple[Any, Any]]:
        memberships = self._context.mixed.library_item_memberships()
        result: list[tuple[Any, Any]] = []
        for item in self._context.library.list_items("all"):
            if item.category != category or item.id not in memberships:
                continue
            result.append((item, self._context.mixed.get_collection(memberships[item.id])))
        return result

    def membership_links(self, item: Any) -> list[tuple[str, int, str]]:
        """Return (kind, collection id, collection name) links for one item."""
        links: list[tuple[str, int, str]] = []
        for collection in self._context.collections.list_collections():
            try:
                members = self._context.collections.list_members(collection.id)
            except Exception:
                logger.exception("Could not list collection members")
                continue
            if any(member.item_id == item.id for member in members):
                links.append(("collection", collection.id, collection.name))
        member = self._context.mixed.member_for_library_item(item.id)
        if member is not None:
            mixed = self._context.mixed.get_collection(member.collection_id)
            links.append(("mixed", mixed.id, mixed.name))
        return links
