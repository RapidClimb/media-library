"""Behavioural mixin extracted from FilterMixin (main_window_filters.py)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QInputDialog, QMessageBox

from ..filters import FILTER_NAME_MAX_LENGTH, FilterError, LibraryFilterState, SavedFilter
from .command_registry import SURFACE_FILTERS, CommandContext
from .endfield_menu import EndfieldMenu
from .endfield_widgets import ChamferButton
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import ALL_VIEW


class MainWindowFilterStateMixin(MainWindowMixinBase):
    """Methods of FilterMixin moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _active_smart_collection_id: Any
        _apply_category_layout: Any
        _artists_query: Any
        _availability_filter: Any
        _bookmarks: Any
        _button_group: Any
        _capture_current_layout: Any
        _commands: Any
        _completion_filter: Any
        _creator_query: Any
        _current_category: Any
        _excluded_tag_ids: Any
        _favorites_only: Any
        _filter_service: Any
        _game_status_filter: Any
        _inbox: Any
        _is_filter_view: Any
        _library: Any
        _nav_buttons: Any
        _rating_min: Any
        _reload_items: Any
        _retranslate_ui: Any
        _saved_filters: Any
        _saved_filters_button: Any
        _search_input: Any
        _selected_tag_ids: Any
        _settings: Any
        _settings_ctl: Any
        _smart_collections: Any
        _smart_counts: Any
        _smart_nav_buttons: Any
        _smart_nav_layout: Any
        _smart_warnings: Any
        _sort_key: Any
        _t: Any
        _tag_match_mode: Any
        _tags: Any
        _update_current_layout: Any
        _voice_actors_query: Any
        _year_from: Any
        _year_to: Any

    def _restore_view_state(self) -> None:
        state = self._settings.view_state
        if state.category in self._surfaces.nav_entries():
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
        current_surface = self._surfaces.get(self._current_category)
        return LibraryFilterState(
            # The unavailable buffer is transient state, not a restorable view:
            # persist it as the whole-library view so a restart never reopens
            # a page that only exists while something needs attention.
            category=ALL_VIEW
            if current_surface is not None and current_surface.transient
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
        if state.category in self._surfaces.nav_entries():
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


logger = logging.getLogger(__name__)
