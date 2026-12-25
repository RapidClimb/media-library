"""Search, category/view filters, saved filters, tags, bookmarks and ratings."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QInputDialog,
    QMessageBox,
)

from ..bookmarks import Bookmark, BookmarkError
from ..filters import FILTER_NAME_MAX_LENGTH, FilterError, LibraryFilterState, SavedFilter
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryItem
from ..media_files import TRACKED_CATEGORIES
from ..tagging import TagError
from ..undo import (
    record_collection_change,
    record_completion_change,
    record_tag_change,
)
from .bookmark_dialog import BookmarkDialog, bookmark_error_text
from .collection_picker_dialog import AddToCollectionDialog
from .command_registry import SURFACE_FILTERS, CommandContext
from .dialog_utils import exec_and_release
from .endfield_menu import EndfieldMenu
from .endfield_widgets import ChamferButton
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    ALL_VIEW,
    BOOKMARKS,
    MIXED_VIEW,
    NAV_ENTRIES,
    UNAVAILABLE_VIEW,
)
from .tag_common import tag_error_text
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
        self._excluded_tag_ids = list(state.excluded_tags)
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
        self._game_status_filter = state.game_status
        self._sort_key = state.sort
        self._reload_saved_filters()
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
            or self._game_status_filter != "all"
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
                self._game_status_filter != "all",
            )
        )

    def _current_filter_state(self) -> LibraryFilterState:
        return LibraryFilterState(
            # The unavailable buffer is transient state, not a restorable view:
            # persist it as the whole-library view so a restart never reopens
            # a page that only exists while something needs attention.
            category=ALL_VIEW
            if self._current_category == UNAVAILABLE_VIEW
            else self._current_category,
            tags=tuple(self._selected_tag_ids),
            excluded_tags=tuple(self._excluded_tag_ids),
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
            game_status=self._game_status_filter,
            sort=self._sort_key if self._settings.remember_window_state else "default",
        )

    def _persist_view_state(self) -> None:
        if not self._settings_ctl.set_view_state(self._current_filter_state()):
            logger.warning("Could not persist view state (%s)", self._settings_ctl.last_error_key)

    def _apply_filter_state(self, state: LibraryFilterState) -> None:
        state = LibraryFilterState.from_dict(state.to_dict())
        if state.category in NAV_ENTRIES:
            if state.category != self._current_category:
                self._capture_current_layout()
                self._current_category = state.category
                self._apply_category_layout(state.category)
        valid_ids = {tag.id for tag in self._tags.list_tags()}
        self._selected_tag_ids = [tag_id for tag_id in state.tags if tag_id in valid_ids]
        self._excluded_tag_ids = [
            tag_id
            for tag_id in state.excluded_tags
            if tag_id in valid_ids and tag_id not in self._selected_tag_ids
        ]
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
        self._game_status_filter = state.game_status
        self._sort_key = state.sort
        self._update_current_layout(sort_key=self._sort_key)
        self._nav_buttons[self._current_category].setChecked(True)
        self._retranslate_ui()
        self._persist_view_state()

    def _reload_saved_filters(self) -> None:
        try:
            self._saved_filters = self._filter_service.list_filters()
        except Exception:
            logger.exception("Could not list saved filters")
            self._saved_filters = []
        try:
            self._smart_collections = self._filter_service.list_smart_collections()
        except Exception:
            logger.exception("Could not list smart collections")
            self._smart_collections = []
        self._refresh_smart_collection_counts()
        self._rebuild_smart_nav()

    # ------------------------------------------------------------- smart collections
    def _active_smart_collection(self) -> SavedFilter | None:
        active_id = getattr(self, "_active_smart_collection_id", None)
        if active_id is None:
            return None
        for saved in self._smart_collections:
            if saved.id == active_id:
                return saved
        return None

    def _smart_error_text(self, exc: FilterError) -> str:
        t = self._t
        code = getattr(exc, "code", None)
        mapping = {
            "filter.error.name_empty": "smart.error.name_empty",
            "filter.error.name_too_long": "smart.error.name_too_long",
            "filter.error.duplicate": "smart.error.duplicate",
            "filter.error.missing": "smart.error.missing",
            "filter.error.save_failed": "smart.error.save_failed",
        }
        key = mapping.get(str(code))
        if key is None:
            return str(exc)
        if key == "smart.error.name_too_long":
            return t(key, max=FILTER_NAME_MAX_LENGTH)
        return t(key)

    def _smart_warning_text(self, saved: SavedFilter) -> str:
        warnings = self._smart_warnings.get(saved.id, ())
        if not warnings:
            return ""
        details = " / ".join(self._t(f"smart.warning.{code}") for code in warnings)
        return self._t("smart.warning.prefix", details=details)

    def _count_smart_collection(self, saved: SavedFilter) -> int:
        state = saved.state
        valid_ids = {tag.id for tag in self._tags.list_tags()}
        tag_ids = [tag_id for tag_id in state.tags if tag_id in valid_ids]
        excluded_tag_ids = [tag_id for tag_id in state.excluded_tags if tag_id in valid_ids]
        query = saved.query
        if state.category == "inbox":
            return len(self._inbox.library_items(query))
        if state.category == "bookmarks":
            return len(
                self._bookmarks.list_bookmarks(
                    query,
                    tag_ids=tag_ids,
                    tag_match=state.tag_match,
                    excluded_tag_ids=excluded_tag_ids,
                    favorites_only=state.favorites_only,
                    sort="default",
                )
            )
        category = None if state.category == "all" else state.category
        count = self._library.list_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=state.tag_match,
            favorites_only=state.favorites_only,
            sort=state.sort,
            rating_min=state.rating_min,
            year_from=state.year_from,
            year_to=state.year_to,
            creator=state.creator,
            artists=state.artists,
            voice_actors=state.voice_actors,
            availability=state.availability,
            completion=state.completion,
            game_status=state.game_status,
            include_text=self._settings.fulltext_search_enabled,
            count_only=True,
        )
        return int(count)

    def _refresh_smart_collection_counts(self) -> None:
        if not hasattr(self, "_smart_collections"):
            return
        for saved in self._smart_collections:
            try:
                warnings = self._filter_service.smart_collection_warnings(saved.id)
            except Exception:
                logger.exception("Could not inspect smart collection warnings")
                warnings = ("corrupt",)
            try:
                count = self._count_smart_collection(saved)
            except Exception:
                logger.exception("Could not count smart collection")
                count = 0
            self._smart_warnings[saved.id] = warnings
            self._smart_counts[saved.id] = count
        self._update_smart_nav_labels()

    def _rebuild_smart_nav(self) -> None:
        if not hasattr(self, "_smart_nav_layout"):
            return
        for button in list(self._smart_nav_buttons.values()):
            self._button_group.removeButton(button)
            self._smart_nav_layout.removeWidget(button)
            button.deleteLater()
        self._smart_nav_buttons = {}
        parent = self._smart_nav_layout.parentWidget() or self
        for saved in self._smart_collections:
            button = ChamferButton(parent)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda checked=False, cid=saved.id: self._click_smart_collection(cid)
            )
            self._button_group.addButton(button)
            self._smart_nav_layout.addWidget(button)
            self._smart_nav_buttons[saved.id] = button
        self._update_smart_nav_labels()

    def _update_smart_nav_labels(self) -> None:
        if not hasattr(self, "_smart_nav_buttons"):
            return
        t = self._t
        for saved in self._smart_collections:
            button = self._smart_nav_buttons.get(saved.id)
            if button is None:
                continue
            count = self._smart_counts.get(saved.id, 0)
            button.setText(f"{saved.name}  ·  {count}")
            button.setAccessibleName(t("smart.nav.accessible", name=saved.name, count=count))
            tooltip = t("smart.nav.tooltip", name=saved.name, count=count)
            warning = self._smart_warning_text(saved)
            if warning:
                tooltip = f"{tooltip}\n{warning}"
            button.setToolTip(tooltip)
            button.setChecked(self._active_smart_collection_id == saved.id)

    def _click_smart_collection(self, filter_id: int) -> None:
        self._load_smart_collection(filter_id)

    def _load_smart_collection(self, filter_id: int) -> None:
        try:
            saved = self._filter_service.get_filter(filter_id)
        except FilterError:
            self._active_smart_collection_id = None
            self._reload_saved_filters()
            self._retranslate_ui()
            return
        self._active_smart_collection_id = saved.id
        self._apply_filter_state(saved.state)
        if hasattr(self, "_search_input"):
            self._search_input.blockSignals(True)
            self._search_input.setText(saved.query)
            self._search_input.blockSignals(False)
        for button_id, button in self._smart_nav_buttons.items():
            button.setChecked(button_id == saved.id)
        self._persist_view_state()
        self._reload_items(preserve_selection=False)

    def _save_current_smart_collection(self, name: str | None = None) -> SavedFilter | None:
        if name is None:
            name, accepted = QInputDialog.getText(
                self,
                self._t("smart.save.title"),
                self._t("smart.save.prompt"),
            )
            if not accepted:
                return None
        if name is None:
            return None
        query = self._search_input.text().strip() if hasattr(self, "_search_input") else ""
        try:
            saved = self._filter_service.save_smart_collection(
                name, self._current_filter_state(), query=query
            )
        except FilterError as exc:
            QMessageBox.warning(self, self._t("smart.save.title"), self._smart_error_text(exc))
            return None
        self._active_smart_collection_id = saved.id
        self._reload_saved_filters()
        self._retranslate_ui()
        return saved

    def _update_smart_collection_from_current(self, filter_id: int) -> SavedFilter | None:
        try:
            existing = self._filter_service.get_filter(filter_id)
        except FilterError as exc:
            QMessageBox.warning(self, self._t("smart.menu.saved"), self._smart_error_text(exc))
            self._reload_saved_filters()
            return None
        query = self._search_input.text().strip() if hasattr(self, "_search_input") else ""
        try:
            saved = self._filter_service.save_smart_collection(
                existing.name, self._current_filter_state(), query=query, collection_id=filter_id
            )
        except FilterError as exc:
            QMessageBox.warning(self, self._t("smart.menu.saved"), self._smart_error_text(exc))
            return None
        self._reload_saved_filters()
        self._retranslate_ui()
        return saved

    def _rename_smart_collection(
        self, filter_id: int, name: str | None = None
    ) -> SavedFilter | None:
        try:
            existing = self._filter_service.get_filter(filter_id)
        except FilterError as exc:
            QMessageBox.warning(self, self._t("smart.menu.saved"), self._smart_error_text(exc))
            self._reload_saved_filters()
            return None
        if name is None:
            name, accepted = QInputDialog.getText(
                self,
                self._t("smart.rename.title"),
                self._t("smart.rename.prompt"),
                text=existing.name,
            )
            if not accepted:
                return None
        if name is None:
            return None
        try:
            saved = self._filter_service.save_smart_collection(
                name, existing.state, query=existing.query, collection_id=filter_id
            )
        except FilterError as exc:
            QMessageBox.warning(self, self._t("smart.rename.title"), self._smart_error_text(exc))
            return None
        self._reload_saved_filters()
        self._retranslate_ui()
        return saved

    def _delete_smart_collection(self, filter_id: int) -> bool:
        deleted = self._filter_service.delete_filter(filter_id)
        if deleted and self._active_smart_collection_id == filter_id:
            self._active_smart_collection_id = None
        if deleted:
            self._reload_saved_filters()
            self._retranslate_ui()
        return bool(deleted)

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
        self._active_smart_collection_id = None
        self._apply_filter_state(saved.state)

    def _delete_saved_filter(self, filter_id: int) -> None:
        self._filter_service.delete_filter(filter_id)
        self._reload_saved_filters()
        self._retranslate_ui()

    def _show_saved_filters_menu(self) -> None:
        self._reload_saved_filters()
        t = self._t
        menu = EndfieldMenu(self)
        menu.setObjectName("savedFiltersMenu")
        current_state = self._current_filter_state().to_dict()
        menu.add_header(t("smart.menu.saved"))
        if not self._smart_collections:
            menu.add_disabled_note(t("smart.empty"))
        else:
            for saved in self._smart_collections:
                action = QAction(f"{saved.name} ({self._smart_counts.get(saved.id, 0)})", menu)
                action.setCheckable(True)
                action.setChecked(self._active_smart_collection_id == saved.id)
                action.triggered.connect(
                    lambda _checked=False, cid=saved.id: self._load_smart_collection(cid)
                )
                menu.addAction(action)
        save_smart = QAction(t("smart.menu.save_current"), menu)
        save_smart.triggered.connect(lambda _checked=False: self._save_current_smart_collection())
        menu.addAction(save_smart)
        if self._smart_collections:
            manage_menu = EndfieldMenu(menu)
            manage_menu.setObjectName("smartCollectionManageMenu")
            manage_menu.setTitle(t("smart.menu.manage"))
            for saved in self._smart_collections:
                update_action = QAction(t("smart.menu.update", name=saved.name), manage_menu)
                update_action.triggered.connect(
                    lambda _checked=False, cid=saved.id: self._update_smart_collection_from_current(
                        cid
                    )
                )
                manage_menu.addAction(update_action)
                rename_action = QAction(t("smart.menu.rename", name=saved.name), manage_menu)
                rename_action.triggered.connect(
                    lambda _checked=False, cid=saved.id: self._rename_smart_collection(cid)
                )
                manage_menu.addAction(rename_action)
                delete_action = QAction(t("smart.menu.delete", name=saved.name), manage_menu)
                delete_action.triggered.connect(
                    lambda _checked=False, cid=saved.id: self._delete_smart_collection(cid)
                )
                manage_menu.addAction(delete_action)
                manage_menu.addSeparator()
            menu.addMenu(manage_menu)
        menu.add_header(t("filter.saved.menu.saved"))
        if not self._saved_filters:
            menu.add_disabled_note(t("filter.saved.empty"))
        else:
            for saved in self._saved_filters:
                action = QAction(saved.name, menu)
                action.setCheckable(True)
                action.setChecked(saved.state.to_dict() == current_state)
                action.triggered.connect(
                    lambda _checked=False, filter_id=saved.id: self._load_saved_filter(filter_id)
                )
                menu.addAction(action)
        menu.add_header(t("filter.saved.menu.actions"))
        save_spec = self._commands.require("filters.save_current")
        menu.add_command(
            self._commands,
            save_spec,
            context=CommandContext(source=SURFACE_FILTERS),
        )
        if self._saved_filters:
            delete_menu = EndfieldMenu(menu)
            delete_menu.setObjectName("savedFilterDeleteMenu")
            delete_menu.setTitle(t("filter.saved.delete"))
            for saved in self._saved_filters:
                action = QAction(saved.name, delete_menu)
                action.triggered.connect(
                    lambda _checked=False, filter_id=saved.id: self._delete_saved_filter(filter_id)
                )
                delete_menu.addAction(action)
            menu.addMenu(delete_menu)
        menu.exec(
            self._saved_filters_button.mapToGlobal(self._saved_filters_button.rect().bottomLeft())
        )

    def _open_tags_for_item(self, item: LibraryItem | None) -> None:
        if item is None or item.category not in FOLDER_CATEGORIES or item.id < 0:
            return
        dialog = TagAssignmentDialog(self._context, [item], self)
        if exec_and_release(dialog):
            self._record_tag_mutation(dialog)
            self._after_tag_change()

    def _on_category_clicked(self, category: str) -> None:
        if category not in NAV_ENTRIES:
            return
        self._active_smart_collection_id = None
        if category != self._current_category:
            self._capture_current_layout()
            self._current_category = category
            self._apply_category_layout(category)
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

    def _on_search_submitted(self) -> None:
        """Enter confirms the in-view filter; full-text search has its own button."""
        self._ensure_catalog_query_state()
        if self._should_query_async():
            self._request_catalog_query(preserve_selection=False, debounce=0)
            return
        self._reload_items(preserve_selection=False)

    def _is_library_view(self) -> bool:
        return self._current_category in (ALL_VIEW, *FOLDER_CATEGORIES)

    def _is_filter_view(self) -> bool:
        return self._current_category not in (INBOX_CATEGORY, MIXED_VIEW, UNAVAILABLE_VIEW)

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

    def _update_bulk_tags_button(self) -> None:
        """Legacy alias kept for callers; refreshes the selection action bar."""
        self._update_selection_bar()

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
            "game_status": self._game_status_filter,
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
        if self._game_status_filter != "all":
            parts.append(
                t(
                    "filter.summary.game_status",
                    value=t(f"filter.game_status.{self._game_status_filter}")
                    if self._game_status_filter == "unset"
                    else t(f"game.progress.status.{self._game_status_filter}"),
                )
            )
        return " / ".join(parts)

    def _advanced_filter_chips(self) -> list[tuple[str, str]]:
        """One chip per active advanced filter; keys match ``_remove_filter_chip``."""
        t = self._t
        chips: list[tuple[str, str]] = []
        if self._rating_min > 0:
            chips.append(("adv:rating", t("filter.summary.rating", value=self._rating_min)))
        if self._year_from is not None and self._year_to is not None:
            label = t("filter.summary.year_range", start=self._year_from, end=self._year_to)
            chips.append(("adv:year", label))
        elif self._year_from is not None:
            chips.append(("adv:year", t("filter.summary.year_from", year=self._year_from)))
        elif self._year_to is not None:
            chips.append(("adv:year", t("filter.summary.year_to", year=self._year_to)))
        if self._creator_query:
            chips.append(("adv:creator", t("filter.summary.creator", value=self._creator_query)))
        if self._artists_query:
            chips.append(("adv:artists", t("filter.summary.artists", value=self._artists_query)))
        if self._voice_actors_query:
            chips.append(
                (
                    "adv:voice_actors",
                    t("filter.summary.voice_actors", value=self._voice_actors_query),
                )
            )
        if self._availability_filter != "all":
            chips.append(
                (
                    "adv:availability",
                    t(
                        "filter.summary.availability",
                        value=t(f"filter.availability.{self._availability_filter}"),
                    ),
                )
            )
        if self._completion_filter != "all":
            chips.append(
                (
                    "adv:completion",
                    t(
                        "filter.summary.completion",
                        value=t(f"filter.completion.{self._completion_filter}"),
                    ),
                )
            )
        if self._game_status_filter != "all":
            chips.append(
                (
                    "adv:game_status",
                    t(
                        "filter.summary.game_status",
                        value=t(f"filter.game_status.{self._game_status_filter}")
                        if self._game_status_filter == "unset"
                        else t(f"game.progress.status.{self._game_status_filter}"),
                    ),
                )
            )
        return chips

    def _update_tag_filter_ui(self) -> None:
        t = self._t
        tags = self._tags.list_tags()
        valid = {tag.id: tag for tag in tags}
        self._selected_tag_ids = [tag_id for tag_id in self._selected_tag_ids if tag_id in valid]
        self._excluded_tag_ids = [
            tag_id
            for tag_id in self._excluded_tag_ids
            if tag_id in valid and tag_id not in self._selected_tag_ids
        ]
        library_view = self._is_library_view()
        bookmark_view = self._current_category == BOOKMARKS
        filter_view = self._is_filter_view()
        self._apply_chrome_visibility()
        self._favorites_only_button.setChecked(self._favorites_only)
        tag_filter_active = filter_view and bool(self._selected_tag_ids or self._excluded_tag_ids)
        advanced_active = library_view and self._advanced_filter_active()
        tag_count = len(self._selected_tag_ids) + len(self._excluded_tag_ids) if filter_view else 0
        condition_count = tag_count + (self._advanced_filter_count() if advanced_active else 0)
        self._tag_filter_button.setText(
            t("filter.button_active", count=condition_count)
            if condition_count
            else t("filter.button")
        )
        self._tag_filter_button.setAccessibleName(t("filter.button_accessible"))
        tooltip = t("filter.button_tooltip")
        if tag_filter_active and self._selected_tag_ids:
            tooltip = f"{tooltip}\n" + t(
                "tag.filter.active_summary",
                mode=t(f"tag.filter.match_{self._tag_match_mode}"),
                tags=", ".join(
                    valid[tag_id].name for tag_id in self._selected_tag_ids if tag_id in valid
                ),
            )
        if tag_filter_active and self._excluded_tag_ids:
            tooltip = f"{tooltip}\n" + t(
                "tag.filter.summary_excluded",
                tags=", ".join(
                    valid[tag_id].name for tag_id in self._excluded_tag_ids if tag_id in valid
                ),
            )
        if advanced_active:
            tooltip = f"{tooltip}\n" + t(
                "filter.active_summary_advanced", summary=self._advanced_summary()
            )
        self._tag_filter_button.setToolTip(tooltip)

        chips: list[tuple[str, str]] = []
        if tag_filter_active:
            for tag_id in self._selected_tag_ids:
                tag = valid.get(tag_id)
                if tag is not None:
                    chips.append((f"tag:{tag_id}", t("filter.chip.tag", name=tag.name)))
            for tag_id in self._excluded_tag_ids:
                tag = valid.get(tag_id)
                if tag is not None:
                    chips.append(
                        (f"tag_exclude:{tag_id}", t("filter.chip.tag_exclude", name=tag.name))
                    )
        if advanced_active:
            chips.extend(self._advanced_filter_chips())
        self._filter_chips_bar.set_translator(t)
        self._filter_chips_bar.set_chips(chips)

        options = (
            (
                "default",
                "title",
                "title_desc",
                "recent",
                "modified",
                "modified_asc",
                "favorite_first",
                "favorite_last",
            )
            if bookmark_view
            else (
                "default",
                "title",
                "title_desc",
                "recent",
                "modified",
                "modified_asc",
                "size",
                "size_asc",
                "favorite_first",
                "favorite_last",
                "rating_desc",
                "rating_asc",
                "category_desc",
                "status_asc",
                "status_desc",
                "game_status",
                "game_recent",
            )
        )
        if self._sort_key not in options:
            self._sort_key = "default"
            self._update_current_layout(sort_key="default")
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
        self._update_metadata_action_buttons()
        self._update_table_sort_indicator()

    def _remove_filter_chip(self, key: str) -> None:
        """Remove exactly one active filter condition from the current view."""
        if key.startswith("tag_exclude:"):
            try:
                excluded_id = int(key[12:])
            except ValueError:
                return
            if excluded_id not in self._excluded_tag_ids:
                return
            self._excluded_tag_ids = [
                excluded for excluded in self._excluded_tag_ids if excluded != excluded_id
            ]
            self._after_tag_change()
            return
        if key.startswith("tag:"):
            try:
                tag_id = int(key[4:])
            except ValueError:
                return
            if tag_id not in self._selected_tag_ids:
                return
            self._selected_tag_ids = [
                selected for selected in self._selected_tag_ids if selected != tag_id
            ]
            self._after_tag_change()
            return
        if key == "adv:rating":
            self._rating_min = 0
        elif key == "adv:year":
            self._year_from = None
            self._year_to = None
        elif key == "adv:creator":
            self._creator_query = ""
        elif key == "adv:artists":
            self._artists_query = ""
        elif key == "adv:voice_actors":
            self._voice_actors_query = ""
        elif key == "adv:availability":
            self._availability_filter = "all"
        elif key == "adv:completion":
            self._completion_filter = "all"
        elif key == "adv:game_status":
            self._game_status_filter = "all"
        else:
            return
        self._after_tag_change()

    def _on_favorites_only_toggled(self, checked: bool) -> None:
        self._favorites_only = bool(checked)
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _on_sort_changed(self, *_args) -> None:
        key = self._sort_combo.currentData()
        if isinstance(key, str) and key != self._sort_key:
            self._sort_key = key
            self._update_table_sort_indicator()
            self._reload_items(preserve_selection=True)
            self._persist_view_state()
            self._update_current_layout(sort_key=key)
            self._persist_layout_change(immediate=True)

    def _bookmark_sort_key(self) -> str:
        return (
            self._sort_key
            if self._sort_key
            in (
                "default",
                "title",
                "title_desc",
                "recent",
                "modified",
                "modified_asc",
                "favorite_first",
                "favorite_last",
            )
            else "default"
        )

    def _clear_tag_filter(self) -> None:
        if (
            not self._selected_tag_ids
            and not self._excluded_tag_ids
            and not self._advanced_filter_active()
        ):
            return
        self._selected_tag_ids = []
        self._excluded_tag_ids = []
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
        self._game_status_filter = "all"

    def _open_tag_manager(self) -> None:
        dialog = TagManagerDialog(self._context, self)
        exec_and_release(dialog)
        self._after_tag_change()
        self._refresh_tag_drop_bar()

    def _open_tag_filter_dialog(self) -> None:
        dialog = TagFilterDialog(
            self._context,
            selected_ids=self._selected_tag_ids,
            match_mode=self._tag_match_mode,
            parent=self,
            excluded_ids=self._excluded_tag_ids,
            advanced=self._advanced_filter_values(),
            advanced_enabled=self._is_library_view(),
        )
        if exec_and_release(dialog):
            self._selected_tag_ids = list(dialog.selected_tag_ids)
            self._excluded_tag_ids = list(dialog.excluded_tag_ids)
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
                self._game_status_filter = dialog.game_status
            self._after_tag_change()

    def _open_bulk_tags_dialog(self) -> None:
        if not self._is_library_view():
            return
        items = self._selected_items()
        if not items:
            return
        dialog = TagAssignmentDialog(self._context, items, self)
        if exec_and_release(dialog):
            self._record_tag_mutation(dialog)
            self._after_tag_change()

    def _open_item_tags_dialog(self) -> None:
        if self._current_item is None or not self._is_library_view():
            return
        self._open_tags_for_item(self._current_item)

    def _record_tag_mutation(self, dialog: TagAssignmentDialog) -> None:
        mutation = dialog.mutation
        if mutation is None or (mutation.success_count == 0 and mutation.skipped_count == 0):
            return
        receipt = record_tag_change(self._context.tags, self._context.undo, mutation)
        self._show_receipt(receipt)

    # ------------------------------------------------------------------ drag-to-tag (N-07)
    def _drag_item_ids(self) -> tuple[int, ...]:
        if not self._is_library_view():
            return ()
        return tuple(item.id for item in self._selected_items() if item.id >= 0)

    def _refresh_tag_drop_bar(self) -> None:
        bar = getattr(self, "_tag_drop_bar", None)
        if bar is None:
            return
        try:
            tags = self._context.tags.list_tags()
        except Exception:
            logger.exception("Could not load tags for the drag drop bar")
            tags = []
        bar.set_tags(tags)
        self._sync_tag_drop_bar()

    def _sync_tag_drop_bar(self) -> None:
        bar = getattr(self, "_tag_drop_bar", None)
        if bar is None or not hasattr(self, "_stack"):
            return
        active = self._stack.currentWidget() in (
            getattr(self, "_list_view", None),
            getattr(self, "_table_view", None),
        )
        visible = self._is_library_view() and bool(bar.tags) and active
        bar.setVisible(visible)
        if visible:
            self._position_tag_drop_bar()
            bar.raise_()

    def _on_tag_drop_action(self, tag_id: int, action: str, item_ids: object = None) -> None:
        if action not in ("add", "remove") or not self._is_library_view():
            return
        if item_ids is None:
            raw_ids: list[object] = [item.id for item in self._selected_items()]
        elif isinstance(item_ids, (list, tuple, set)):
            raw_ids = list(item_ids)
        else:
            return
        ids: list[int] = []
        for raw in raw_ids:
            if isinstance(raw, bool) or not isinstance(raw, (int, str)):
                continue
            try:
                item_id = int(raw)
            except ValueError:
                continue
            if item_id >= 0 and item_id not in ids:
                ids.append(item_id)
        if not ids:
            return
        try:
            found = self._context.library.get_items_by_ids(ids)
        except Exception:
            logger.exception("Could not resolve items for drag tag action")
            return
        valid_ids = [item_id for item_id in ids if item_id in found]
        if not valid_ids:
            return
        try:
            mutation = self._context.tags.apply_manual_tag_change(
                valid_ids, [int(tag_id)], action=action
            )
        except TagError as exc:
            bar = getattr(self, "_receipt_bar", None)
            if bar is not None:
                bar.show_error(tag_error_text(self._context.translator, exc))
                bar.show()
                self._position_receipt_bar()
                bar.raise_()
            self._refresh_tag_drop_bar()
            return
        if mutation.success_count == 0 and mutation.skipped_count == 0:
            return
        receipt = record_tag_change(self._context.tags, self._context.undo, mutation)
        self._show_receipt(receipt)
        if mutation.success_count > 0:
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
