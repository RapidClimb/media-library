"""Search, category/view filters, saved filters, tags, bookmarks and ratings."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl
from PySide6.QtGui import (
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QInputDialog,
    QMenu,
    QMessageBox,
)

from ..bookmarks import Bookmark, BookmarkError
from ..filters import FilterError, LibraryFilterState
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryItem
from .bookmark_dialog import BookmarkDialog, bookmark_error_text
from .dialog_utils import exec_and_release
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    ALL_VIEW,
    BOOKMARKS,
    MIXED_VIEW,
    NAV_ENTRIES,
)
from .tag_manager_dialog import TagManagerDialog
from .tag_picker_dialog import TagAssignmentDialog, TagFilterDialog

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class FilterMixin(MainWindowMixinBase):
    """Search, category/view filters, saved filters, tags, bookmarks and ratings."""

    def _restore_view_state(self) -> None:
        state = self._settings.view_state
        if state.category in NAV_ENTRIES:
            self._current_category = state.category
        self._selected_tag_ids = list(state.tags)
        self._tag_match_mode = state.tag_match
        self._favorites_only = state.favorites_only
        self._rating_min = state.rating_min
        self._year_from = state.year_from
        self._year_to = state.year_to
        self._creator_query = state.creator
        self._artists_query = state.artists
        self._voice_actors_query = state.voice_actors
        self._availability_filter = state.availability
        self._completion_filter = state.completion
        self._sort_key = state.sort
        self._saved_filters = self._filter_service.list_filters()
        self._nav_buttons[self._current_category].setChecked(True)

    def _advanced_filter_active(self) -> bool:
        return bool(
            self._rating_min > 0
            or self._year_from is not None
            or self._year_to is not None
            or self._creator_query
            or self._artists_query
            or self._voice_actors_query
            or self._availability_filter != "all"
            or self._completion_filter != "all"
        )

    def _advanced_filter_count(self) -> int:
        return sum(
            (
                self._rating_min > 0,
                self._year_from is not None or self._year_to is not None,
                bool(self._creator_query),
                bool(self._artists_query),
                bool(self._voice_actors_query),
                self._availability_filter != "all",
                self._completion_filter != "all",
            )
        )

    def _current_filter_state(self) -> LibraryFilterState:
        return LibraryFilterState(
            category=self._current_category,
            tags=tuple(self._selected_tag_ids),
            tag_match=self._tag_match_mode,
            favorites_only=self._favorites_only,
            rating_min=self._rating_min,
            year_from=self._year_from,
            year_to=self._year_to,
            creator=self._creator_query,
            artists=self._artists_query,
            voice_actors=self._voice_actors_query,
            availability=self._availability_filter,
            completion=self._completion_filter,
            sort=self._sort_key,
        )

    def _persist_view_state(self) -> None:
        if not self._settings_ctl.set_view_state(self._current_filter_state()):
            logger.warning("Could not persist view state (%s)", self._settings_ctl.last_error_key)

    def _apply_filter_state(self, state: LibraryFilterState) -> None:
        state = LibraryFilterState.from_dict(state.to_dict())
        if state.category in NAV_ENTRIES:
            self._current_category = state.category
        valid_ids = {tag.id for tag in self._tags.list_tags()}
        self._selected_tag_ids = [tag_id for tag_id in state.tags if tag_id in valid_ids]
        self._tag_match_mode = state.tag_match
        self._favorites_only = state.favorites_only
        self._rating_min = state.rating_min
        self._year_from = state.year_from
        self._year_to = state.year_to
        self._creator_query = state.creator
        self._artists_query = state.artists
        self._voice_actors_query = state.voice_actors
        self._availability_filter = state.availability
        self._completion_filter = state.completion
        self._sort_key = state.sort
        self._nav_buttons[self._current_category].setChecked(True)
        self._retranslate_ui()
        self._persist_view_state()

    def _reload_saved_filters(self) -> None:
        try:
            self._saved_filters = self._filter_service.list_filters()
        except Exception:
            logger.exception("Could not list saved filters")
            self._saved_filters = []

    def _save_current_filter(self, name: str | None = None) -> object | None:
        if not self._is_filter_view():
            return None
        if name is None:
            name, accepted = QInputDialog.getText(
                self,
                self._t("filter.saved.save_title"),
                self._t("filter.saved.name_prompt"),
            )
            if not accepted:
                return None
        try:
            saved = self._filter_service.save_filter(name, self._current_filter_state())
        except FilterError as exc:
            QMessageBox.warning(self, self._t("filter.saved.save_title"), str(exc))
            return None
        self._reload_saved_filters()
        self._retranslate_ui()
        return saved

    def _load_saved_filter(self, filter_id: int) -> None:
        try:
            saved = self._filter_service.get_filter(filter_id)
        except FilterError:
            self._reload_saved_filters()
            self._retranslate_ui()
            return
        self._apply_filter_state(saved.state)

    def _delete_saved_filter(self, filter_id: int) -> None:
        self._filter_service.delete_filter(filter_id)
        self._reload_saved_filters()
        self._retranslate_ui()

    def _show_saved_filters_menu(self) -> None:
        self._reload_saved_filters()
        menu = QMenu(self)
        if not self._saved_filters:
            action = menu.addAction(self._t("filter.saved.empty"))
            action.setEnabled(False)
        else:
            for saved in self._saved_filters:
                action = menu.addAction(saved.name)
                action.triggered.connect(
                    lambda checked=False, filter_id=saved.id: self._load_saved_filter(filter_id)
                )
        menu.addSeparator()
        save_action = menu.addAction(self._t("filter.saved.save_current"))
        save_action.setEnabled(self._is_filter_view())
        save_action.triggered.connect(self._save_current_filter)
        if self._saved_filters:
            delete_menu = menu.addMenu(self._t("filter.saved.delete"))
            for saved in self._saved_filters:
                action = delete_menu.addAction(saved.name)
                action.triggered.connect(
                    lambda checked=False, filter_id=saved.id: self._delete_saved_filter(filter_id)
                )
        menu.exec(
            self._saved_filters_button.mapToGlobal(self._saved_filters_button.rect().bottomLeft())
        )

    def _on_category_clicked(self, category: str) -> None:
        if category not in NAV_ENTRIES:
            return
        self._current_category = category
        self._nav_buttons[category].setChecked(True)
        if category == MIXED_VIEW:
            self._start_mixed_scan()
        self._retranslate_ui()
        self._persist_view_state()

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

    def _is_library_view(self) -> bool:
        return self._current_category in (ALL_VIEW, *FOLDER_CATEGORIES)

    def _is_filter_view(self) -> bool:
        return self._current_category not in (INBOX_CATEGORY, MIXED_VIEW)

    def _selected_items(self) -> list[LibraryItem]:
        if not hasattr(self, "_list_view"):
            return []
        items: list[LibraryItem] = []
        seen: set[int] = set()
        for index in self._list_view.selectionModel().selectedIndexes():
            item = self._model.item(index.row())
            if item is not None and item.id not in seen:
                seen.add(item.id)
                items.append(item)
        return items

    def _update_bulk_tags_button(self) -> None:
        if not hasattr(self, "_bulk_tags_button"):
            return
        count = len(self._selected_items()) if self._is_library_view() else 0
        self._bulk_tags_button.setText(
            self._t("tag.bulk.button_active", count=count) if count else self._t("tag.bulk.button")
        )
        self._bulk_tags_button.setEnabled(self._is_library_view() and count > 0)
        if hasattr(self, "_delete_bookmark_button"):
            self._delete_bookmark_button.setEnabled(
                self._current_category == BOOKMARKS and bool(self._selected_items())
            )

    def _advanced_filter_values(self) -> dict[str, object]:
        return {
            "rating_min": self._rating_min,
            "year_from": self._year_from,
            "year_to": self._year_to,
            "creator": self._creator_query,
            "artists": self._artists_query,
            "voice_actors": self._voice_actors_query,
            "availability": self._availability_filter,
            "completion": self._completion_filter,
        }

    def _advanced_summary(self) -> str:
        t = self._t
        parts: list[str] = []
        if self._rating_min > 0:
            parts.append(t("filter.summary.rating", value=self._rating_min))
        if self._year_from is not None and self._year_to is not None:
            parts.append(t("filter.summary.year_range", start=self._year_from, end=self._year_to))
        elif self._year_from is not None:
            parts.append(t("filter.summary.year_from", year=self._year_from))
        elif self._year_to is not None:
            parts.append(t("filter.summary.year_to", year=self._year_to))
        if self._creator_query:
            parts.append(t("filter.summary.creator", value=self._creator_query))
        if self._artists_query:
            parts.append(t("filter.summary.artists", value=self._artists_query))
        if self._voice_actors_query:
            parts.append(t("filter.summary.voice_actors", value=self._voice_actors_query))
        if self._availability_filter != "all":
            parts.append(
                t(
                    "filter.summary.availability",
                    value=t(f"filter.availability.{self._availability_filter}"),
                )
            )
        if self._completion_filter != "all":
            parts.append(
                t(
                    "filter.summary.completion",
                    value=t(f"filter.completion.{self._completion_filter}"),
                )
            )
        return " / ".join(parts)

    def _update_tag_filter_ui(self) -> None:
        t = self._t
        tags = self._tags.list_tags()
        valid = {tag.id: tag for tag in tags}
        self._selected_tag_ids = [tag_id for tag_id in self._selected_tag_ids if tag_id in valid]
        library_view = self._is_library_view()
        bookmark_view = self._current_category == BOOKMARKS
        filter_view = self._is_filter_view()
        self._library_controls.setVisible(filter_view)
        self._tag_filter_button.setVisible(filter_view)
        self._saved_filters_button.setVisible(filter_view)
        self._bulk_tags_button.setVisible(library_view)
        self._tag_manager_button.setVisible(library_view)
        self._new_bookmark_button.setVisible(bookmark_view)
        self._favorites_only_button.setVisible(filter_view)
        self._favorites_only_button.setChecked(self._favorites_only)
        self._sort_label.setVisible(filter_view)
        self._sort_combo.setVisible(filter_view)
        tag_filter_active = filter_view and bool(self._selected_tag_ids)
        advanced_active = library_view and self._advanced_filter_active()
        active = tag_filter_active or advanced_active
        self._active_tag_filter_bar.setVisible(active)
        tag_count = len(self._selected_tag_ids) if filter_view else 0
        if advanced_active:
            self._tag_filter_button.setText(
                t("filter.button_active", count=tag_count + self._advanced_filter_count())
            )
        else:
            self._tag_filter_button.setText(
                t("tag.filter.button_active", count=tag_count)
                if tag_count
                else t("tag.filter.button")
            )
        if active:
            parts: list[str] = []
            if tag_filter_active:
                parts.append(
                    t(
                        "tag.filter.active_summary",
                        mode=t(f"tag.filter.match_{self._tag_match_mode}"),
                        tags=", ".join(valid[tag_id].name for tag_id in self._selected_tag_ids),
                    )
                )
            if advanced_active:
                parts.append(t("filter.active_summary_advanced", summary=self._advanced_summary()))
            summary = " / ".join(parts)
            self._tag_filter_summary_label.setText(summary)
            self._tag_filter_summary_label.setToolTip(summary)
        options = (
            ("default", "title", "recent", "modified", "favorite_first")
            if bookmark_view
            else (
                "default",
                "title",
                "recent",
                "modified",
                "size",
                "favorite_first",
                "rating_desc",
                "rating_asc",
            )
        )
        if self._sort_key not in options:
            self._sort_key = "default"
        self._sort_combo.blockSignals(True)
        self._sort_combo.clear()
        for key in options:
            self._sort_combo.addItem(t(f"sort.{key}"), key)
        index = self._sort_combo.findData(self._sort_key)
        self._sort_combo.setCurrentIndex(index if index >= 0 else 0)
        self._sort_combo.blockSignals(False)
        self._saved_filters_button.setToolTip(
            t("filter.saved.tooltip", count=len(self._saved_filters))
        )
        self._update_bulk_tags_button()
        self._update_metadata_action_buttons()

    def _on_favorites_only_toggled(self, checked: bool) -> None:
        self._favorites_only = bool(checked)
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _on_sort_changed(self, *_args) -> None:
        key = self._sort_combo.currentData()
        if isinstance(key, str) and key != self._sort_key:
            self._sort_key = key
            self._reload_items(preserve_selection=True)
            self._persist_view_state()

    def _bookmark_sort_key(self) -> str:
        return (
            self._sort_key
            if self._sort_key
            in (
                "default",
                "title",
                "recent",
                "modified",
                "favorite_first",
            )
            else "default"
        )

    def _clear_tag_filter(self) -> None:
        if not self._selected_tag_ids and not self._advanced_filter_active():
            return
        self._selected_tag_ids = []
        self._reset_advanced_filters()
        self._after_tag_change()

    def _after_tag_change(self) -> None:
        self._update_tag_filter_ui()
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _reset_advanced_filters(self) -> None:
        self._rating_min = 0
        self._year_from = None
        self._year_to = None
        self._creator_query = ""
        self._artists_query = ""
        self._voice_actors_query = ""
        self._availability_filter = "all"
        self._completion_filter = "all"

    def _open_tag_manager(self) -> None:
        dialog = TagManagerDialog(self._context, self)
        exec_and_release(dialog)
        self._after_tag_change()

    def _open_tag_filter_dialog(self) -> None:
        dialog = TagFilterDialog(
            self._context,
            selected_ids=self._selected_tag_ids,
            match_mode=self._tag_match_mode,
            parent=self,
            advanced=self._advanced_filter_values(),
            advanced_enabled=self._is_library_view(),
        )
        if exec_and_release(dialog):
            self._selected_tag_ids = list(dialog.selected_tag_ids)
            self._tag_match_mode = dialog.match_mode
            if self._is_library_view():
                self._rating_min = dialog.rating_min
                self._year_from = dialog.year_from
                self._year_to = dialog.year_to
                self._creator_query = dialog.creator
                self._artists_query = dialog.artists
                self._voice_actors_query = dialog.voice_actors
                self._availability_filter = dialog.availability
                self._completion_filter = dialog.completion
            self._after_tag_change()

    def _open_bulk_tags_dialog(self) -> None:
        if not self._is_library_view():
            return
        items = self._selected_items()
        if not items:
            return
        dialog = TagAssignmentDialog(self._context, items, self)
        if exec_and_release(dialog):
            self._after_tag_change()

    def _open_item_tags_dialog(self) -> None:
        if self._current_item is None or not self._is_library_view():
            return
        dialog = TagAssignmentDialog(self._context, [self._current_item], self)
        if exec_and_release(dialog):
            self._after_tag_change()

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
        try:
            if self._current_category == BOOKMARKS:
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
        self._populate_detail(updated)
