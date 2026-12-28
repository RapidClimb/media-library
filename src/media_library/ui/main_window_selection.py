"""Behavioural mixin extracted from FilterMixin (main_window_filters.py)."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from ..bookmarks import Bookmark, BookmarkError
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryItem
from ..media_files import TRACKED_CATEGORIES
from ..undo import record_collection_change, record_completion_change
from .bookmark_dialog import BookmarkDialog, bookmark_error_text
from .collection_picker_dialog import AddToCollectionDialog
from .dialog_utils import exec_and_release
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import BOOKMARKS
from .tag_picker_dialog import TagAssignmentDialog


class MainWindowSelectionMixin(MainWindowMixinBase):
    """Methods of FilterMixin moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _active_catalog_view: Any
        _active_smart_collection_id: Any
        _after_tag_change: Any
        _apply_category_layout: Any
        _bookmark_map: Any
        _bookmarks: Any
        _capture_current_layout: Any
        _context: Any
        _current_category: Any
        _current_item: Any
        _delete_bookmark_button: Any
        _ensure_catalog_query_state: Any
        _image_page: Any
        _library: Any
        _model: Any
        _nav_buttons: Any
        _persist_view_state: Any
        _populate_detail: Any
        _populate_detail_membership: Any
        _position_selection_bar: Any
        _rating_min: Any
        _record_tag_mutation: Any
        _refresh_smart_collection_counts: Any
        _reload_items: Any
        _request_catalog_query: Any
        _retranslate_ui: Any
        _selection_bar: Any
        _should_query_async: Any
        _show_receipt: Any
        _sort_key: Any
        _start_mixed_scan: Any
        _stats_dirty: Any
        _sync_tag_drop_bar: Any
        _t: Any

    def _open_tags_for_item(self, item: LibraryItem | None) -> None:
        if item is None or item.category not in FOLDER_CATEGORIES or item.id < 0:
            return
        dialog = TagAssignmentDialog(self._context, [item], self)
        if exec_and_release(dialog):
            self._record_tag_mutation(dialog)
            self._after_tag_change()

    def activate_surface(self, surface_key: str) -> bool:
        """Public activation entry for registered surfaces (commands and tests)."""
        surface = self._surfaces.get(surface_key)
        if surface is None:
            return False
        if surface.group is None and surface_key == self._current_category:
            self._reload_items(preserve_selection=True)
            return True
        return self._activate_surface(surface_key, allow_non_nav=True)

    def _activate_surface(self, surface_key: str, *, allow_non_nav: bool = False) -> bool:
        surface = self._surfaces.get(surface_key)
        if surface is None:
            return False
        if surface.group is None and not allow_non_nav:
            return False
        self._active_smart_collection_id = None
        if surface_key != self._current_category:
            self._capture_current_layout()
            self._current_category = surface_key
            self._apply_category_layout(surface_key)
        if surface.group is not None:
            button = self._nav_buttons.get(surface_key)
            if button is not None:
                button.setChecked(True)
        else:
            self._clear_nav_selection()
        if surface.on_activate:
            handler = getattr(self, surface.on_activate, None)
            if callable(handler):
                handler()
        self._retranslate_ui()
        self._persist_view_state()
        return True

    def _on_category_clicked(self, category: str) -> None:
        self._activate_surface(category, allow_non_nav=False)

    def _on_search_changed(self, text: str) -> None:
        del text
        self._ensure_catalog_query_state()
        if self._should_query_async():
            self._request_catalog_query(
                preserve_selection=False,
                debounce=max(1, int(getattr(self, "_catalog_search_debounce_ms", 160))),
            )
            return
        self._reload_items(preserve_selection=False)

    def _on_search_submitted(self) -> None:
        """Enter confirms the in-view filter; full-text search has its own button."""
        self._ensure_catalog_query_state()
        if self._should_query_async():
            self._request_catalog_query(preserve_selection=False, debounce=0)
            return
        self._reload_items(preserve_selection=False)

    def _is_library_view(self) -> bool:
        surface = self._surfaces.get(self._current_category)
        return bool(surface.library_view) if surface is not None else False

    def _is_filter_view(self) -> bool:
        surface = self._surfaces.get(self._current_category)
        return surface.filter_view if surface is not None else True

    def _selected_items(self) -> list[LibraryItem]:
        if not hasattr(self, "_list_view"):
            return []
        active = self._active_catalog_view()
        items: list[LibraryItem] = []
        seen: set[int] = set()
        for index in active.selectionModel().selectedIndexes():
            item = self._model.item(index.row())
            if item is not None and item.id not in seen:
                seen.add(item.id)
                items.append(item)
        return items

    def _update_selection_bar(self) -> None:
        if not hasattr(self, "_selection_bar"):
            return
        t = self._t
        items = self._selected_items()
        count = len(items)
        filter_view = self._is_filter_view()
        library_view = self._is_library_view()
        if hasattr(self, "_delete_bookmark_button"):
            self._delete_bookmark_button.setEnabled(
                self._current_category == BOOKMARKS and bool(items)
            )
        if count <= 0 or not filter_view or not library_view:
            self._selection_bar.hide()
            self._sync_tag_drop_bar()
            return
        tags_enabled = library_view
        collections_enabled = library_view and any(item.id >= 0 for item in items)
        metadata_enabled = library_view and 0 < count <= 30 and all(item.id >= 0 for item in items)
        tags_reason = "" if tags_enabled else t("selection.disabled.tags")
        collections_reason = "" if collections_enabled else t("selection.disabled.collections")
        metadata_reason = "" if metadata_enabled else t("selection.disabled.metadata")
        eligible = (
            [item for item in items if item.category in TRACKED_CATEGORIES and item.id >= 0]
            if library_view
            else []
        )
        complete_uncomplete = False
        if eligible:
            try:
                completed_ids = self._context.playback_completion.completed_item_ids(
                    [item.id for item in eligible]
                )
            except Exception:
                logger.exception("Could not read playback completion for the selection")
                completed_ids = set()
            complete_uncomplete = len(completed_ids) == len(eligible)
        self._selection_bar.set_state(
            count=count,
            tags_enabled=tags_enabled,
            tags_reason=tags_reason,
            collections_enabled=collections_enabled,
            collections_reason=collections_reason,
            metadata_enabled=metadata_enabled,
            metadata_reason=metadata_reason,
            complete_visible=bool(eligible),
            complete_enabled=bool(eligible),
            complete_reason="" if eligible else t("selection.disabled.complete"),
            complete_uncomplete=complete_uncomplete,
        )
        self._selection_bar.show()
        self._selection_bar.raise_()
        self._sync_tag_drop_bar()
        self._position_selection_bar()

    def _clear_selection(self) -> None:
        if not hasattr(self, "_list_view"):
            return
        self._active_catalog_view().selectionModel().clearSelection()
        self._update_selection_bar()

    def _toggle_selected_completion(self) -> None:
        """Batch mark (or unmark) the selected tracked items as finished."""
        if not self._is_library_view():
            return
        items = [
            item
            for item in self._selected_items()
            if item.category in TRACKED_CATEGORIES and item.id >= 0
        ]
        if not items:
            return
        completion = self._context.playback_completion
        item_ids = [item.id for item in items]
        try:
            completed_ids = completion.completed_item_ids(item_ids)
            unmark = len(completed_ids) == len(items)
            result = completion.set_completed_bulk(item_ids, completed=not unmark)
        except Exception:
            logger.exception("Could not change playback completion for the selection")
            return
        receipt = record_completion_change(completion, self._context.undo, result)
        self._show_receipt(receipt)
        self._reload_items(preserve_selection=True)

    def _open_add_to_collection_dialog(self) -> None:
        if not self._is_library_view():
            return
        self._open_add_to_collection_for_items(self._selected_items())

    def _open_add_to_collection_for_items(self, items: list[LibraryItem]) -> None:
        items = [item for item in items if item.id >= 0]
        if not items:
            return
        dialog = AddToCollectionDialog(self._context, items, self)
        accepted = bool(exec_and_release(dialog))
        if dialog.mutation is not None:
            receipt = record_collection_change(
                self._context.collections, self._context.undo, dialog.mutation
            )
            self._show_receipt(receipt)
        if accepted and dialog.added_count:
            if self._current_item is not None:
                self._populate_detail_membership(
                    self._current_item, self._current_category == BOOKMARKS
                )
            self._reload_items(preserve_selection=True)

    def _bookmark_to_item(self, bookmark: Bookmark) -> LibraryItem:
        icon = self._bookmarks.icon_path(bookmark.icon_filename)
        return LibraryItem(
            id=-bookmark.id,
            root_id=0,
            category=BOOKMARKS,
            relative_path=str(bookmark.id),
            name=bookmark.title,
            title=bookmark.title,
            kind="bookmark",
            size_bytes=None,
            modified_ns=None,
            indexed_at=bookmark.created_at,
            is_missing=False,
            availability="available",
            root_path="",
            full_path=bookmark.url,
            is_favorite=bookmark.favorite,
            icon_path=str(icon) if icon is not None and icon.is_file() else None,
        )

    def _open_bookmark_item(self, item: LibraryItem) -> None:
        bookmark = self._bookmark_map.get(item.id)
        if bookmark is not None:
            QDesktopServices.openUrl(QUrl(bookmark.url))

    def _open_new_bookmark_dialog(self) -> None:
        dialog = BookmarkDialog(self._context, None, self)
        if exec_and_release(dialog) and dialog.saved_bookmark is not None:
            self._stats_dirty = True
            self._reload_items(preserve_selection=False)

    def _open_bookmark_edit_dialog(self) -> None:
        if self._current_item is None:
            return
        bookmark = self._bookmark_map.get(self._current_item.id)
        if bookmark is None:
            return
        dialog = BookmarkDialog(self._context, bookmark, self)
        if exec_and_release(dialog) and dialog.saved_bookmark is not None:
            self._stats_dirty = True
            self._reload_items(preserve_selection=True)

    def _delete_selected_bookmarks(self) -> None:
        if self._current_category != BOOKMARKS:
            return
        bookmarks = [
            self._bookmark_map[item.id]
            for item in self._selected_items()
            if item.id in self._bookmark_map
        ]
        if not bookmarks:
            return
        answer = QMessageBox.question(
            self,
            self._t("bookmark.delete_confirm_title"),
            self._t("bookmark.delete_confirm", count=len(bookmarks)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            for bookmark in bookmarks:
                self._bookmarks.delete_bookmark(bookmark.id)
        except BookmarkError as exc:
            QMessageBox.warning(
                self,
                self._t("bookmark.delete_confirm_title"),
                bookmark_error_text(self._context, exc),
            )
        self._stats_dirty = True
        self._reload_items(preserve_selection=False)

    def _toggle_favorite(self) -> None:
        item = self._current_item
        if item is None or self._current_category == INBOX_CATEGORY:
            return
        self._toggle_favorite_for_item(item)

    def _toggle_favorite_for_item(self, item: LibraryItem) -> None:
        if item.category == INBOX_CATEGORY:
            return
        try:
            if item.category == BOOKMARKS:
                bookmark = self._bookmark_map.get(item.id)
                if bookmark is None:
                    return
                self._bookmarks.set_favorite(bookmark.id, not bookmark.favorite)
            else:
                self._library.set_favorite(item.id, not item.is_favorite)
        except BookmarkError as exc:
            QMessageBox.warning(
                self,
                self._t("app.name"),
                bookmark_error_text(self._context, exc),
            )
            return
        except LibraryError as exc:
            QMessageBox.warning(self, self._t("app.name"), str(exc))
            return
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)

    def _on_rating_changed(self, value: int) -> None:
        """Persist a 0-5 star rating for the current media item (not bookmarks)."""
        item = self._current_item
        if item is None or item.category not in FOLDER_CATEGORIES:
            return
        try:
            rating = self._library.set_rating(item.id, int(value))
        except LibraryError as exc:
            QMessageBox.warning(self, self._t("app.name"), str(exc))
            return
        updated = replace(item, rating=rating)
        self._current_item = updated
        if self._current_category == "images":
            # The image-page dossier borrows a library row. Refresh the cached
            # copy and the visible detail in place: rebuilding the image page
            # here dropped its selection and closed the detail panel.
            self._image_page.invalidate_library_lookup()
            self._refresh_smart_collection_counts()
            self._populate_detail(updated)
            return
        if self._sort_key in ("rating_desc", "rating_asc") or self._rating_min > 0:
            # Ordering or the "at least N stars" filter depends on the rating.
            self._reload_items(preserve_selection=True)
            return
        for row in range(self._model.rowCount()):
            row_item = self._model.item(row)
            if row_item is not None and row_item.id == updated.id:
                self._model.replace_item(row, updated)
                break
        self._refresh_smart_collection_counts()
        self._populate_detail(updated)


logger = logging.getLogger(__name__)
