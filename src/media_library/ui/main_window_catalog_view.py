"""Behavioural mixin extracted from CatalogMixin (main_window_catalog.py)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QAbstractItemView

from ..inbox import INBOX_CATEGORY
from .formatting import format_size
from .library_view import BOOKMARK_TABLE_SORT_COLUMNS, next_table_sort_key
from .main_window_base import MainWindowMixinBase
from .main_window_catalog_common import COMPACT_VIEW_CATEGORIES
from .main_window_chrome import BOOKMARKS, MIXED_VIEW, UNAVAILABLE_VIEW


class MainWindowCatalogViewMixin(MainWindowMixinBase):
    """Methods of CatalogMixin moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _advanced_filter_active: Any
        _bookmarks: Any
        _catalog_stats: Any
        _catalog_view_mode: Any
        _category_counts: Any
        _context: Any
        _current_category: Any
        _current_item: Any
        _detail_collapsed: Any
        _detail_panel: Any
        _detail_toggle_button: Any
        _excluded_tag_ids: Any
        _favorites_only: Any
        _favorites_only_button: Any
        _inbox: Any
        _is_empty_state_showing: Any
        _is_filter_view: Any
        _is_library_view: Any
        _library: Any
        _library_controls: Any
        _list_view: Any
        _model: Any
        _nav_buttons: Any
        _new_bookmark_button: Any
        _persist_layout_change: Any
        _persist_view_state: Any
        _reload_items: Any
        _results_label: Any
        _saved_filters_button: Any
        _selected_items: Any
        _selected_tag_ids: Any
        _selection_bar: Any
        _settings: Any
        _settings_ctl: Any
        _show_settings_error: Any
        _sort_combo: Any
        _sort_key: Any
        _sort_label: Any
        _stack: Any
        _stats_dirty: Any
        _sync_tag_drop_bar: Any
        _sync_unavailable_timer: Any
        _t: Any
        _table_view: Any
        _tag_filter_button: Any
        _telemetry_bar: Any
        _unavailable_counts: Any
        _unavailable_root_states: Any
        _update_continue_controls: Any
        _update_current_layout: Any
        _update_metadata_action_buttons: Any
        _update_scan_status_label: Any
        _update_selection_bar: Any
        _update_unavailable_entry: Any
        _view_cards_button: Any
        _view_compact_button: Any

    def _refresh_catalog_stats(self) -> None:
        """Re-read sidebar counts and telemetry totals from the database.

        These are whole-library totals, independent of the current search,
        tag filter or category. A statistics failure must never break the
        grid, so it is logged and the previous read-out is kept. Scanning
        roots and the inbox is relatively expensive (drive probes + directory
        listing), so ``_reload_items`` uses the cached values via
        ``_apply_catalog_stats`` and only mutations mark the cache dirty.
        """
        try:
            stats = self._library.catalog_stats()
            counts = self._library.counts_by_category()
            counts[MIXED_VIEW] = len(self._context.mixed.list_visible_collections())
            counts[INBOX_CATEGORY] = len(self._inbox.entries())
            counts[BOOKMARKS] = self._bookmarks.count_bookmarks()
            unavailable_service = getattr(self, "_unavailable_service", None)
            unavailable_counts = (
                unavailable_service.counts() if unavailable_service is not None else None
            )
            unavailable_states = (
                unavailable_service.root_states() if unavailable_service is not None else None
            )
        except Exception:
            logger.exception("Could not read library statistics")
            return
        self._catalog_stats = stats
        self._category_counts = counts
        if unavailable_counts is not None:
            self._unavailable_counts = unavailable_counts
            counts[UNAVAILABLE_VIEW] = unavailable_counts.total
        if unavailable_states is not None:
            self._unavailable_root_states = unavailable_states
            self._sync_unavailable_timer()
        self._stats_dirty = False
        self._apply_catalog_stats()

    def _library_is_empty(self) -> bool:
        """True when no category has any indexed, bookmark, mixed, or inbox item."""
        stats = self._catalog_stats
        counts = self._category_counts or {}
        media_empty = stats is None or stats.total == 0
        return media_empty and all(
            counts.get(category, 0) == 0 for category in (BOOKMARKS, MIXED_VIEW, INBOX_CATEGORY)
        )

    def _supports_compact_view(self) -> bool:
        """Compact list applies to catalog surfaces flagged by their SurfaceSpec."""
        surface = self._surfaces.get(self._current_category)
        if surface is not None:
            return surface.compact_view
        return self._current_category in COMPACT_VIEW_CATEGORIES

    def _use_compact_view(self) -> bool:
        return (
            self._supports_compact_view()
            and getattr(self, "_catalog_view_mode", "cards") == "compact"
        )

    def _active_catalog_view(self):
        """The grid or compact table currently owning catalog selection."""
        if self._use_compact_view() and hasattr(self, "_table_view"):
            return self._table_view
        return self._list_view

    def _sync_view_toggle(self) -> None:
        if not hasattr(self, "_view_cards_button"):
            return
        compact = getattr(self, "_catalog_view_mode", "cards") == "compact"
        for button, checked in (
            (self._view_cards_button, not compact),
            (self._view_compact_button, compact),
        ):
            button.blockSignals(True)
            button.setChecked(checked)
            button.blockSignals(False)

    def _set_catalog_view_mode(self, mode: str) -> None:
        """Apply cards/compact for the current category and remember its layout."""
        if mode not in ("cards", "compact"):
            return
        if mode != getattr(self, "_catalog_view_mode", "cards"):
            if self._settings.remember_window_state:
                if not self._settings_ctl.set_library_view_mode(mode):
                    logger.warning(
                        "Could not persist library view mode (%s)",
                        self._settings_ctl.last_error_key,
                    )
                    self._show_settings_error()
                    self._sync_view_toggle()
                    return
            self._apply_catalog_view_mode(mode)
            self._update_current_layout(view_mode=mode)
            self._persist_layout_change(immediate=True)
        else:
            self._sync_view_toggle()

    def _apply_catalog_view_mode(self, mode: str) -> None:
        if not hasattr(self, "_stack") or not hasattr(self, "_list_view"):
            self._catalog_view_mode = mode
            return
        selected_ids = [item.id for item in self._selected_items()]
        current_id = self._current_item.id if self._current_item is not None else None
        old_view = self._active_catalog_view()
        if current_id is None and old_view.currentIndex().isValid():
            current_item = self._model.item(old_view.currentIndex().row())
            if current_item is not None:
                current_id = current_item.id
        self._catalog_view_mode = mode
        self._sync_view_toggle()
        self._update_table_sort_indicator()
        new_view = self._active_catalog_view()
        on_catalog_view = self._stack.currentWidget() in (
            self._list_view,
            getattr(self, "_table_view", None),
        )
        if not on_catalog_view:
            return
        self._stack.setCurrentWidget(new_view)
        if self._model.rowCount() > 0:
            self._restore_view_selection(new_view, selected_ids, current_id)
            self._update_selection_bar()
        else:
            self._update_selection_bar()

    def _restore_view_selection(
        self, view, selected_ids: list[int], current_id: int | None
    ) -> None:
        """Re-select rows by stable item id after swapping card/table views."""
        rows_by_id: dict[int, int] = {}
        for row in range(self._model.rowCount()):
            item = self._model.item(row)
            if item is not None and item.id not in rows_by_id:
                rows_by_id[item.id] = row
        selection_model = view.selectionModel()
        if selection_model is None:
            return
        selection_model.blockSignals(True)
        current_row: int | None = None
        try:
            selection_model.clearSelection()
            current_row = rows_by_id.get(current_id) if current_id is not None else None
            if current_row is None:
                for item_id in selected_ids:
                    if item_id in rows_by_id:
                        current_row = rows_by_id[item_id]
                        break
            if current_row is not None:
                view.setCurrentIndex(self._model.index(current_row, 0))
                # QTableView selects the current row on setCurrentIndex; keep
                # an intentionally empty selection empty and only re-select ids
                # that were selected before the switch.
                selection_model.clearSelection()
            for item_id in selected_ids:
                selected_row = rows_by_id.get(item_id)
                if selected_row is None:
                    continue
                index = self._model.index(selected_row, 0)
                if view is getattr(self, "_table_view", None):
                    flags = (
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows
                    )
                else:
                    flags = QItemSelectionModel.SelectionFlag.Select
                selection_model.select(index, flags)
        finally:
            selection_model.blockSignals(False)
        if current_row is not None:
            view.scrollTo(
                self._model.index(current_row, 0),
                QAbstractItemView.ScrollHint.EnsureVisible,
            )

    def _on_table_sort_requested(self, column: int) -> None:
        if self._current_category == BOOKMARKS and column not in BOOKMARK_TABLE_SORT_COLUMNS:
            return
        key = next_table_sort_key(self._sort_key, column)
        if not key or key == self._sort_key:
            return
        self._sort_key = key
        self._sync_sort_combo_selection()
        self._update_table_sort_indicator()
        self._reload_items(preserve_selection=True)
        self._persist_view_state()
        self._update_current_layout(sort_key=key)
        self._persist_layout_change(immediate=True)

    def _sync_sort_combo_selection(self) -> None:
        if not hasattr(self, "_sort_combo"):
            return
        self._sort_combo.blockSignals(True)
        index = self._sort_combo.findData(self._sort_key)
        if index >= 0:
            self._sort_combo.setCurrentIndex(index)
        self._sort_combo.blockSignals(False)

    def _update_table_sort_indicator(self) -> None:
        if hasattr(self, "_table_view"):
            self._table_view.sync_sort_indicator(self._sort_key)

    def _telemetry_visible(self) -> bool:
        """Show the whole-library telemetry strip on every workspace header.

        Every category and special view keeps the same top area as All
        ("全部馆藏"): the title column stays at the left edge and the five
        library totals sit on the right. Only a library without any items
        hides the strip.
        """
        stats = self._catalog_stats
        return stats is not None and stats.total > 0

    def _apply_chrome_visibility(self) -> None:
        """Hide controls that have nothing to act on in an empty region."""
        if not hasattr(self, "_stack") or not hasattr(self, "_library_controls"):
            return
        empty_state = self._is_empty_state_showing()
        filter_view = self._is_filter_view()
        surface = self._surfaces.get(self._current_category)
        if surface is not None:
            bookmark_view = surface.bookmark_view
            full_width_view = surface.full_width
        else:
            bookmark_view = self._current_category == BOOKMARKS
            full_width_view = self._current_category in (MIXED_VIEW, UNAVAILABLE_VIEW)
        controls_visible = filter_view and not empty_state
        self._library_controls.setVisible(controls_visible)
        self._tag_filter_button.setVisible(controls_visible)
        self._saved_filters_button.setVisible(controls_visible)
        self._favorites_only_button.setVisible(controls_visible)
        self._sort_label.setVisible(controls_visible)
        self._sort_combo.setVisible(controls_visible)
        compact_supported = self._supports_compact_view()
        if hasattr(self, "_view_cards_button"):
            self._view_cards_button.setVisible(controls_visible and compact_supported)
            self._view_compact_button.setVisible(controls_visible and compact_supported)
            self._sync_view_toggle()
        self._new_bookmark_button.setVisible(bookmark_view and not empty_state)
        self._results_label.setVisible(not empty_state)
        # The collections workspace and the unavailable buffer are full-width
        # management surfaces: a detail dossier beside them would squeeze
        # their content below its usable width at 1120x680.
        self._detail_toggle_button.setVisible(not empty_state and not full_width_view)
        if full_width_view:
            self._detail_panel.hide()
        else:
            self._detail_panel.setVisible(not self._detail_collapsed)
        if not self._is_library_view() and hasattr(self, "_selection_bar"):
            self._selection_bar.hide()
        self._telemetry_bar.setVisible(self._telemetry_visible())
        self._update_scan_status_label()
        if hasattr(self, "_tag_drop_bar"):
            self._sync_tag_drop_bar()

    def _update_primary_chrome_visibility(self) -> None:
        self._apply_chrome_visibility()
        self._update_metadata_action_buttons()
        self._update_continue_controls()

    def _apply_catalog_stats(self) -> None:
        """Push cached totals to the sidebar badges and telemetry strip."""
        if self._stats_dirty or self._catalog_stats is None or self._category_counts is None:
            self._refresh_catalog_stats()
            return
        t = self._t
        stats = self._catalog_stats
        counts = self._category_counts
        for category, button in self._nav_buttons.items():
            count = counts.get(category, 0)
            button.set_nav_count(count if count > 0 else None)
        self._telemetry_bar.set_cells(
            (
                (t("library.stats.items"), f"{stats.total:03d}"),
                (t("library.stats.available"), f"{stats.available:03d}"),
                (t("library.stats.offline"), f"{stats.offline:03d}"),
                (t("library.stats.missing"), f"{stats.missing:03d}"),
                (t("library.stats.size"), format_size(stats.size_bytes) or "0 B"),
            )
        )
        self._telemetry_bar.setVisible(self._telemetry_visible())
        self._update_unavailable_entry()
        if hasattr(self, "_results_label") and self._is_empty_state_showing():
            self._results_label.hide()


logger = logging.getLogger(__name__)
