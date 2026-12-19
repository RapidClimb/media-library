"""Catalog presentation rules extracted from the main window.

Badges, hidden counts and membership links need data from built-in collections
and mixed collections. Keeping that composition here makes the main window a
shell and lets the rules be tested without Qt.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

logger = logging.getLogger(__name__)


class CatalogController:
    def __init__(self, context: Any) -> None:
        self._context = context

    def items_with_badges(self, items: list[Any]) -> list[Any]:
        if not items:
            return items
        t = self._context.translator.tr
        try:
            image_collection_ids = self._context.collections.image_member_ids()
            mixed_memberships = self._context.mixed.library_item_memberships()
        except Exception:
            logger.exception("Could not compute collection badges")
            return items
        result: list[Any] = []
        for item in items:
            badges: list[str] = []
            if item.id in image_collection_ids:
                badges.append(t("collection.badge.images"))
            if item.id in mixed_memberships:
                badges.append(t("collection.badge.mixed"))
            result.append(replace(item, badges=tuple(badges)) if badges else item)
        return result

    def hidden_count(self, category: str) -> int:
        if category not in ("games", "anime", "videos", "images", "voice"):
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
