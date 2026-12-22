"""Catalog statistics, item reloads, thumbnail prefetch and empty-state layout."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QMessageBox,
)

from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES
from ..tasks.jobs import JobEvent, JobManager, JobSpec
from .controllers.catalog_controller import CatalogPageQuery
from .formatting import format_size
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    ALL_VIEW,
    BOOKMARKS,
    MIXED_VIEW,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

CATALOG_ASYNC_THRESHOLD = 1000
CATALOG_PAGE_SIZE = 300
CATALOG_SEARCH_DEBOUNCE_MS = 160


class CatalogMixin(MainWindowMixinBase):
    """Catalog statistics, item reloads, thumbnail prefetch and empty-state layout."""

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
        except Exception:
            logger.exception("Could not read library statistics")
            return
        self._catalog_stats = stats
        self._category_counts = counts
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

    def _apply_chrome_visibility(self) -> None:
        """Hide controls that have nothing to act on in an empty region."""
        if not hasattr(self, "_stack") or not hasattr(self, "_library_controls"):
            return
        empty_state = self._is_empty_state_showing()
        filter_view = self._is_filter_view()
        library_view = self._is_library_view()
        bookmark_view = self._current_category == BOOKMARKS
        controls_visible = filter_view and not empty_state
        self._library_controls.setVisible(controls_visible)
        self._tag_filter_button.setVisible(controls_visible)
        self._saved_filters_button.setVisible(controls_visible)
        self._bulk_tags_button.setVisible(library_view and not empty_state)
        self._tag_manager_button.setVisible(library_view and not empty_state)
        self._new_bookmark_button.setVisible(bookmark_view and not empty_state)
        self._favorites_only_button.setVisible(controls_visible)
        self._sort_label.setVisible(controls_visible)
        self._sort_combo.setVisible(controls_visible)
        self._results_label.setVisible(not empty_state)
        self._detail_toggle_button.setVisible(not empty_state)
        stats = self._catalog_stats
        self._telemetry_bar.setVisible(stats is not None and stats.total > 0)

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
        self._telemetry_bar.setVisible(stats.total > 0)
        if hasattr(self, "_results_label") and self._is_empty_state_showing():
            self._results_label.hide()

    def _reload_items(self, *, preserve_selection: bool = False) -> None:
        self._ensure_catalog_query_state()
        t = self._t
        selected_id = self._current_item.id if preserve_selection and self._current_item else None
        filter_view = self._is_filter_view()
        tag_ids = self._selected_tag_ids if filter_view else []
        query_text = self._search_input.text()
        self._move_history_button.setVisible(self._current_category == INBOX_CATEGORY)
        if self._current_category in ("images", MIXED_VIEW, INBOX_CATEGORY, BOOKMARKS):
            self._cancel_catalog_query()
        if self._current_category == "images":
            selected_key = self._image_page.current_card_key() if preserve_selection else None
            self._current_item = None
            self._model.set_items([])
            self._bookmark_map = {}
            self._image_page.refresh(query_text)
            self._stack.setCurrentWidget(self._image_page)
            self._apply_catalog_stats()
            self._results_label.setText(
                t("library.results.total", count=self._image_page.card_count)
            )
            self._hidden_mixed_button.hide()
            self._search_input.setEnabled(True)
            # The image page owns its grid; keep the same card selected (and
            # its dossier open) across a selection-preserving rebuild instead
            # of always dropping back to the empty detail page.
            if selected_key is None or not self._image_page.select_card(selected_key):
                self._show_no_detail()
            self._update_primary_chrome_visibility()
            return
        if self._current_category == MIXED_VIEW:
            self._current_item = None
            self._model.set_items([])
            self._bookmark_map = {}
            self._mixed_page.refresh(query_text)
            self._stack.setCurrentWidget(self._mixed_page)
            self._apply_catalog_stats()
            self._results_label.setText(
                t("library.results.total", count=self._mixed_page.card_count)
            )
            self._hidden_mixed_button.hide()
            self._search_input.setEnabled(True)
            self._show_no_detail()
            self._update_primary_chrome_visibility()
            return
        if self._current_category == INBOX_CATEGORY:
            items = self._inbox.library_items(query_text)
            self._bookmark_map = {}
        elif self._current_category == BOOKMARKS:
            bookmarks = self._bookmarks.list_bookmarks(
                query_text,
                tag_ids=tag_ids,
                tag_match=self._tag_match_mode,
                favorites_only=self._favorites_only,
                sort=self._bookmark_sort_key(),
            )
            self._bookmark_map = {-bookmark.id: bookmark for bookmark in bookmarks}
            items = [self._bookmark_to_item(bookmark) for bookmark in bookmarks]
        else:
            if self._should_query_async():
                self._request_catalog_query(preserve_selection=preserve_selection, debounce=0)
                return
            self._cancel_catalog_query()
            category = None if self._current_category == ALL_VIEW else self._current_category
            items = self._library.list_items(
                category,
                query_text,
                tag_ids=tag_ids,
                tag_match=self._tag_match_mode,
                favorites_only=self._favorites_only,
                sort=self._sort_key,
                rating_min=self._rating_min,
                year_from=self._year_from,
                year_to=self._year_to,
                creator=self._creator_query,
                artists=self._artists_query,
                voice_actors=self._voice_actors_query,
                availability=self._availability_filter,
                completion=self._completion_filter,
                include_text=self._settings.fulltext_search_enabled,
            )
            items = self._catalog_ctl.items_with_badges(items)
            self._bookmark_map = {}
        self._current_item = None
        self._catalog_loaded_total = len(items)
        self._catalog_result_total = len(items)
        self._model.set_items(items)
        self._apply_catalog_stats()
        self._finish_catalog_reload(
            items,
            total=len(items),
            query_text=query_text,
            tag_ids=tag_ids,
            preserve_selection=preserve_selection,
            selected_id=selected_id,
            scroll_value=None,
        )

    def _finish_catalog_reload(
        self,
        items: list,
        *,
        total: int,
        query_text: str,
        tag_ids: list[int],
        preserve_selection: bool,
        selected_id: int | None,
        scroll_value: int | None,
        append: bool = False,
    ) -> None:
        t = self._t
        filter_view = self._is_filter_view()
        if append:
            self._catalog_loaded_total += self._model.append_items(items)
            return
        query = query_text.strip()
        has_tag_filter = filter_view and bool(tag_ids)
        favorites_active = filter_view and self._favorites_only
        advanced_active = self._is_library_view() and self._advanced_filter_active()
        self._results_label.setText(
            t(
                "library.results.filtered"
                if query or has_tag_filter or favorites_active or advanced_active
                else "library.results.total",
                count=total,
            )
        )
        self._update_hidden_mixed_button()
        self._search_input.setEnabled(True)

        if not items:
            self._update_empty_state()
            self._stack.setCurrentWidget(self._empty_state)
            self._fit_empty_state_text()
            self._show_no_detail()
            self._update_primary_chrome_visibility()
            return

        self._stack.setCurrentWidget(self._list_view)
        row = 0
        if selected_id is not None:
            for index, item in enumerate(items):
                if item.id == selected_id:
                    row = index
                    break
        target = self._model.index(row, 0)
        self._list_view.setCurrentIndex(target)
        if preserve_selection and scroll_value is not None:
            bar = self._list_view.verticalScrollBar()
            bar.setValue(min(max(0, scroll_value), bar.maximum()))
        self._update_bulk_tags_button()
        self._update_primary_chrome_visibility()

    # ------------------------------------------------------------------ async catalog query
    def _ensure_catalog_query_state(self) -> None:
        if hasattr(self, "_catalog_job_manager"):
            return
        manager = JobManager(self)
        manager.event.connect(self._on_catalog_query_event)
        self._catalog_job_manager = manager
        self._catalog_query_generation = 0
        self._catalog_query_timer = QTimer(self)
        self._catalog_query_timer.setSingleShot(True)
        self._catalog_query_timer.timeout.connect(self._flush_catalog_query_timer)
        self._catalog_pending_request: CatalogPageQuery | None = None
        self._catalog_active_key: str | None = None
        self._catalog_active_request: CatalogPageQuery | None = None
        self._catalog_loading_more = False
        self._catalog_loaded_total = 0
        self._catalog_result_total = 0
        self._catalog_search_debounce_ms = CATALOG_SEARCH_DEBOUNCE_MS
        self._catalog_input_started_at: float | None = None
        self.last_catalog_query_ms: float | None = None
        self.last_catalog_apply_ms: float | None = None
        self._list_view.verticalScrollBar().valueChanged.connect(self._maybe_load_more_catalog)

    def _should_query_async(self) -> bool:
        if not self._is_library_view():
            return False
        if self._catalog_stats is None or self._stats_dirty:
            self._refresh_catalog_stats()
        stats = self._catalog_stats
        return stats is not None and stats.total > CATALOG_ASYNC_THRESHOLD

    def _build_catalog_query(
        self,
        *,
        generation: int,
        preserve_selection: bool,
        offset: int = 0,
        append: bool = False,
    ) -> CatalogPageQuery:
        filter_view = self._is_filter_view()
        selected = (
            self._current_item.id if preserve_selection and self._current_item is not None else None
        )
        scroll_value = self._list_view.verticalScrollBar().value() if preserve_selection else 0
        category = None if self._current_category == ALL_VIEW else self._current_category
        return CatalogPageQuery(
            category=category,
            query=self._search_input.text(),
            tag_ids=tuple(self._selected_tag_ids) if filter_view else (),
            tag_match=self._tag_match_mode,
            favorites_only=self._favorites_only,
            sort=self._sort_key,
            rating_min=self._rating_min,
            year_from=self._year_from,
            year_to=self._year_to,
            creator=self._creator_query,
            artists=self._artists_query,
            voice_actors=self._voice_actors_query,
            availability=self._availability_filter,
            completion=self._completion_filter,
            include_text=self._settings.fulltext_search_enabled,
            limit=CATALOG_PAGE_SIZE,
            offset=offset,
            generation=generation,
            preserve_selection=preserve_selection,
            selected_id=selected,
            scroll_value=scroll_value,
            append=append,
        )

    def _cancel_catalog_query(self) -> None:
        self._ensure_catalog_query_state()
        self._catalog_query_generation += 1
        self._catalog_query_timer.stop()
        self._catalog_pending_request = None
        self._catalog_loading_more = False
        if self._catalog_active_key is not None:
            self._catalog_job_manager.cancel(self._catalog_active_key)
            self._catalog_active_key = None
            self._catalog_active_request = None

    def _request_catalog_query(
        self,
        *,
        preserve_selection: bool,
        debounce: int = 0,
        append: bool = False,
    ) -> None:
        self._ensure_catalog_query_state()
        if append:
            if self._catalog_loading_more or self._catalog_active_key is not None:
                return
            if self._catalog_loaded_total >= self._catalog_result_total:
                return
        else:
            if self._catalog_active_key is not None:
                self._catalog_job_manager.cancel(self._catalog_active_key)
                self._catalog_active_key = None
                self._catalog_active_request = None
            self._catalog_loading_more = False
            self._catalog_input_started_at = time.perf_counter()
        self._catalog_query_generation += 1
        generation = self._catalog_query_generation
        request = self._build_catalog_query(
            generation=generation,
            preserve_selection=preserve_selection,
            offset=len(self._model.items()) if append else 0,
            append=append,
        )
        self._catalog_pending_request = request
        if debounce > 0:
            self._catalog_query_timer.start(debounce)
            return
        self._flush_catalog_query_timer()

    def _flush_catalog_query_timer(self) -> None:
        request = self._catalog_pending_request
        self._catalog_pending_request = None
        if request is None:
            return
        if request.generation != self._catalog_query_generation:
            return
        if request.append:
            self._catalog_loading_more = True
        key = f"catalog:{request.generation}:{request.offset}"
        controller = self._catalog_ctl

        def runner(context) -> object:
            if context.is_cancelled():
                return None
            return controller.query_page(request)

        started = self._catalog_job_manager.start(
            JobSpec(
                key,
                "catalog_query",
                runner,
                group="catalog_query",
                group_limit=1,
                priority=10,
            )
        )
        if started:
            self._catalog_active_key = key
            self._catalog_active_request = request
        else:
            self._catalog_loading_more = False

    def _on_catalog_query_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.kind != "catalog_query":
            return
        if event.key != self._catalog_active_key:
            return
        request = self._catalog_active_request
        if event.event in ("progress", "started"):
            return
        self._catalog_active_key = None
        self._catalog_active_request = None
        self._catalog_loading_more = False
        if request is None or event.event != "finished":
            return
        if request.generation != self._catalog_query_generation:
            return
        result = event.result
        if not isinstance(result, tuple) or len(result) != 2:
            return
        items, total = result
        if request.append:
            self._catalog_result_total = int(total)
            self._finish_catalog_reload(
                list(items),
                total=int(total),
                query_text=request.query,
                tag_ids=list(request.tag_ids),
                preserve_selection=True,
                selected_id=request.selected_id,
                scroll_value=request.scroll_value,
                append=True,
            )
            return
        if self._catalog_input_started_at is not None:
            self.last_catalog_query_ms = (
                time.perf_counter() - self._catalog_input_started_at
            ) * 1000.0
        apply_started = time.perf_counter()
        self._current_item = None
        self._catalog_loaded_total = len(items)
        self._catalog_result_total = int(total)
        self._model.set_items(list(items))
        self._apply_catalog_stats()
        self._finish_catalog_reload(
            list(items),
            total=int(total),
            query_text=request.query,
            tag_ids=list(request.tag_ids),
            preserve_selection=request.preserve_selection,
            selected_id=request.selected_id,
            scroll_value=request.scroll_value if request.preserve_selection else None,
        )
        self.last_catalog_apply_ms = (time.perf_counter() - apply_started) * 1000.0

    def _maybe_load_more_catalog(self, value: int) -> None:
        if not hasattr(self, "_catalog_job_manager"):
            return
        if self._stack.currentWidget() is not self._list_view:
            return
        if self._catalog_loaded_total >= self._catalog_result_total:
            return
        bar = self._list_view.verticalScrollBar()
        if value < max(0, bar.maximum() - bar.pageStep() * 2):
            return
        self._request_catalog_query(preserve_selection=True, debounce=0, append=True)

    def catalog_query_active(self) -> bool:
        if not hasattr(self, "_catalog_job_manager"):
            return False
        return (
            self._catalog_query_timer.isActive()
            or self._catalog_pending_request is not None
            or self._catalog_active_key is not None
        )

    def _update_hidden_mixed_button(self) -> None:
        category = self._current_category
        count = self._catalog_ctl.hidden_count(category)
        self._hidden_mixed_button.setVisible(count > 0)
        if count > 0:
            self._hidden_mixed_button.setText(self._t("library.hidden_mixed", count=count))

    def _show_hidden_mixed_items(self) -> None:
        category = self._current_category
        if category not in FOLDER_CATEGORIES:
            return
        lines = [
            f"• {item.effective_title} → {mixed.name}"
            for item, mixed in self._catalog_ctl.hidden_mixed_items(category)
        ]
        QMessageBox.information(
            self,
            self._t("library.hidden_mixed_title"),
            "\n".join(lines) or self._t("library.hidden_mixed_empty"),
        )

    def _update_empty_state(self) -> None:
        t = self._t
        category = self._current_category
        query = self._search_input.text().strip()
        filter_view = self._is_filter_view()
        tag_filter_active = filter_view and bool(self._selected_tag_ids)
        favorites_active = filter_view and self._favorites_only
        show_roots = True
        description_kwargs: dict[str, object] = {}
        if tag_filter_active:
            title_key, description_key = (
                "library.empty.tag_filter_title",
                "library.empty.tag_filter_description",
            )
            show_roots = False
        elif filter_view and self._is_library_view() and self._advanced_filter_active():
            title_key, description_key = (
                "library.empty.advanced_title",
                "library.empty.advanced_description",
            )
            show_roots = False
        elif query:
            title_key, description_key = (
                "library.empty.search_title",
                "library.empty.search_description",
            )
            show_roots = False
        elif favorites_active:
            title_key, description_key = (
                "library.empty.favorite_title",
                "library.empty.favorite_description",
            )
            show_roots = False
        elif self._scanning and self._last_scan_report is None:
            title_key, description_key = (
                "library.empty.scanning_title",
                "library.empty.scanning_description",
            )
            show_roots = False
        elif category == INBOX_CATEGORY:
            title_key, description_key = (
                "library.empty.inbox_title",
                "library.empty.inbox_description",
            )
            description_kwargs = {"path": str(self._inbox.directory)}
            show_roots = False
        elif category == BOOKMARKS:
            title_key, description_key = (
                "library.empty.bookmarks_title",
                "library.empty.bookmarks_description",
            )
            show_roots = False
        elif category == ALL_VIEW:
            title_key, description_key = (
                "library.empty.all_title",
                "library.empty.all_description",
            )
        else:
            title_key, description_key = "library.empty.title", "library.empty.description"
        self._empty_title.setText(t(title_key))
        self._empty_description.setText(t(description_key, **description_kwargs))

        roots_text = ""
        heading_visible = False
        if show_roots:
            roots = [
                root
                for root in self._library.list_roots()
                if category == ALL_VIEW or root.category == category
            ]
            if roots:
                lines: list[str] = []
                for root in roots:
                    path = (
                        str(root.resolved_root)
                        if root.online and root.resolved_root is not None
                        else root.last_known_path
                    )
                    suffix = "" if root.online else f" / {t('library.status.offline')}"
                    if category == ALL_VIEW:
                        lines.append(f"{t(f'nav.{root.category}')}:  {path}{suffix}")
                    else:
                        lines.append(f"{path}{suffix}")
                roots_text = "\n".join(lines)
                self._empty_roots_heading.setText(t("library.roots.configured"))
                heading_visible = True
            else:
                roots_text = t("library.roots.none")
        self._empty_roots_heading.setVisible(heading_visible)
        self._empty_roots.setText(roots_text)
        self._empty_roots.setVisible(bool(roots_text))
        self._update_empty_state_actions(
            category=category,
            show_roots=show_roots,
            blocked=(tag_filter_active or favorites_active or bool(query) or self._scanning),
        )
        self._fit_empty_state_text()

    def _update_empty_state_actions(
        self, *, category: str, show_roots: bool, blocked: bool
    ) -> None:
        t = self._t
        self._empty_action_kind: str | None = None
        self._empty_action_button.hide()
        self._empty_secondary_button.hide()
        if blocked:
            return
        if category in (ALL_VIEW, *FOLDER_CATEGORIES) and show_roots:
            try:
                roots = [
                    root
                    for root in self._library.list_roots()
                    if category == ALL_VIEW or root.category == category
                ]
            except Exception:
                logger.exception("Could not list roots for the empty state")
                roots = []
            scanned = self._last_scan_report is not None
            if roots and scanned:
                self._empty_action_kind = "scan"
                self._empty_action_button.setText(t("library.empty.action.scan"))
                self._empty_action_button.setAccessibleName(t("library.empty.action.scan"))
                self._empty_action_button.show()
                self._empty_secondary_button.setText(t("library.empty.action.add_folder"))
                self._empty_secondary_button.setAccessibleName(t("library.empty.action.add_folder"))
                self._empty_secondary_button.show()
            else:
                self._empty_action_kind = "add_folder"
                self._empty_action_button.setText(t("library.empty.action.add_folder"))
                self._empty_action_button.setAccessibleName(t("library.empty.action.add_folder"))
                self._empty_action_button.show()
            return
        if category == BOOKMARKS:
            self._empty_action_kind = "new_bookmark"
            self._empty_action_button.setText(t("bookmark.button.new"))
            self._empty_action_button.setAccessibleName(t("bookmark.button.new"))
            self._empty_action_button.show()

    def _run_empty_state_action(self) -> None:
        kind = getattr(self, "_empty_action_kind", None)
        if kind == "scan":
            self._start_scan()
        elif kind == "add_folder":
            self._open_roots_dialog()
        elif kind == "new_bookmark":
            self._open_new_bookmark_dialog()

    def _fit_empty_state_text(self) -> None:
        """Size wrapped empty-state labels explicitly so long CJK copy never clips.

        Centred widgets get their sizeHint width from the layout rather than the
        available width; QLabel word-wrap height then lags behind text changes.
        Giving the copy a concrete width and re-running adjustSize keeps every
        wrapped line inside the card, including after navigation and resizing.
        """
        if not hasattr(self, "_empty_description") or not hasattr(self, "_empty_roots"):
            return
        available = self._empty_state.width() - 88
        if available < 120:
            return
        width = max(180, min(580, available))
        roots_width = max(180, min(600, available))
        for label, target in (
            (self._empty_description, width),
            (self._empty_roots, roots_width),
        ):
            if (
                label.width() != target
                or label.minimumWidth() != target
                or label.maximumWidth() != target
            ):
                label.setFixedWidth(target)
            # QLabel.adjustSize() can keep the previous wrapped height after a
            # text or width change, clipping the second line of centered copy.
            needed = label.heightForWidth(target)
            if needed <= 0:
                needed = label.sizeHint().height()
            label.setFixedHeight(max(1, needed))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_empty_state_text()
        self._update_sidebar_compact()
        self._position_drop_hint()
        self._on_session_geometry_changed()

    def _update_sidebar_compact(self) -> None:
        if hasattr(self, "_sidebar_note"):
            self._sidebar_note.setVisible(self.height() >= 720)
