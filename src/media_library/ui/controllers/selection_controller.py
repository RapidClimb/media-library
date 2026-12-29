"""Pure-Python selection / detail coordination state for the main window (B4).

Holds the current item, the deferred selection-sync flag and the selected item
ids, and computes the selection-bar summary without importing Qt.  The window
mixins remain thin adapters that own widgets, signals and timers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...media_files import TRACKED_CATEGORIES

__all__ = ["SelectionController", "SelectionSummary"]


@dataclass(frozen=True, slots=True)
class SelectionSummary:
    """Translated-ready state for the selection bar of the current view."""

    count: int
    tags_enabled: bool
    collections_enabled: bool
    metadata_enabled: bool
    complete_visible: bool
    complete_enabled: bool
    complete_uncomplete: bool
    tags_reason_key: str = ""
    collections_reason_key: str = ""
    metadata_reason_key: str = ""
    complete_reason_key: str = ""


def _item_id(item: object) -> int | None:
    item_id = getattr(item, "id", None)
    return item_id if isinstance(item_id, int) and not isinstance(item_id, bool) else None


class SelectionController[ItemT]:
    """Coordinates current-item / selection state shared by detail and bars."""

    def __init__(self) -> None:
        self._current_item: ItemT | None = None
        self._sync_pending = False
        self._selected_ids: tuple[int, ...] = ()

    # ------------------------------------------------------------------ current item
    @property
    def current_item(self) -> ItemT | None:
        return self._current_item

    def set_current_item(self, item: ItemT | None) -> None:
        self._current_item = item

    def clear_current_item(self) -> None:
        self._current_item = None

    def replace_current_item(self, item: ItemT | None) -> None:
        """Adopt an updated copy of the current item (e.g. after a rating change)."""
        self._current_item = item

    def preserved_id(self, *, preserve_selection: bool) -> int | None:
        """Stable item id to restore after a reload, when selection is preserved."""
        if not preserve_selection or self._current_item is None:
            return None
        return _item_id(self._current_item)

    # ------------------------------------------------------------------ deferred sync
    @property
    def sync_pending(self) -> bool:
        return self._sync_pending

    def set_sync_pending(self, pending: bool) -> None:
        self._sync_pending = bool(pending)

    # ------------------------------------------------------------------ selection
    @property
    def selected_ids(self) -> tuple[int, ...]:
        return self._selected_ids

    def remember_selection(self, items: list[ItemT]) -> tuple[int, ...]:
        ids: list[int] = []
        seen: set[int] = set()
        for item in items:
            item_id = _item_id(item)
            if item_id is not None and item_id not in seen:
                seen.add(item_id)
                ids.append(item_id)
        self._selected_ids = tuple(ids)
        return self._selected_ids

    @staticmethod
    def summarize_selection(
        items: Sequence[object],
        *,
        filter_view: bool,
        library_view: bool,
        bookmark_view: bool,
        completed_ids: set[int] | frozenset[int] = frozenset(),
    ) -> SelectionSummary:
        """Compute selection-bar flags and disabled reason keys without Qt."""
        del bookmark_view
        count = len(items)
        tags_enabled = library_view
        ids = [_item_id(item) for item in items]
        any_real_id = any(item_id is not None and item_id >= 0 for item_id in ids)
        all_real_ids = all(item_id is not None and item_id >= 0 for item_id in ids)
        collections_enabled = library_view and any_real_id
        metadata_enabled = library_view and 0 < count <= 30 and all_real_ids
        eligible = (
            [
                item
                for item, item_id in zip(items, ids, strict=True)
                if getattr(item, "category", None) in TRACKED_CATEGORIES
                and item_id is not None
                and item_id >= 0
            ]
            if library_view
            else []
        )
        complete_uncomplete = bool(eligible) and len(completed_ids) == len(eligible)
        return SelectionSummary(
            count=count,
            tags_enabled=tags_enabled,
            collections_enabled=collections_enabled,
            metadata_enabled=metadata_enabled,
            complete_visible=bool(eligible),
            complete_enabled=bool(eligible),
            complete_uncomplete=complete_uncomplete,
            tags_reason_key="" if tags_enabled else "selection.disabled.tags",
            collections_reason_key="" if collections_enabled else "selection.disabled.collections",
            metadata_reason_key="" if metadata_enabled else "selection.disabled.metadata",
            complete_reason_key="" if eligible else "selection.disabled.complete",
        )
