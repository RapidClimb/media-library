"""Catalog statistics, item reloads, thumbnail prefetch and empty-state layout."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QTimer

from ..tasks.jobs import JobEvent, JobManager, JobSpec
from .controllers.catalog_controller import CatalogPageQuery
from .main_window_base import MainWindowMixinBase
from .main_window_catalog_empty import MainWindowCatalogEmptyMixin
from .main_window_catalog_view import MainWindowCatalogViewMixin
from .main_window_chrome import ALL_VIEW
from .viewmodels import QueryListViewModel

if TYPE_CHECKING:
    from .features.shell.surfaces import SurfaceSpec

logger = logging.getLogger(__name__)

CATALOG_ASYNC_THRESHOLD = 1000
CATALOG_PAGE_SIZE = 300
CATALOG_SEARCH_DEBOUNCE_MS = 160


class CatalogMixin(MainWindowCatalogViewMixin, MainWindowCatalogEmptyMixin, MainWindowMixinBase):
    """Catalog statistics, item reloads, thumbnail prefetch and empty-state layout."""

    if TYPE_CHECKING:

        def _refresh_smart_collection_counts(self) -> None: ...
        def _active_smart_collection(self) -> Any: ...
        def _smart_warning_text(self, saved: Any) -> str: ...

    @property
    def catalog_list_state(self) -> QueryListViewModel[int]:
        """Shared query / list state for the virtualized catalog query."""
        self._ensure_catalog_query_state()
        return self._catalog_list_state

    def _reload_items(self, *, preserve_selection: bool = False) -> None:
        self._ensure_catalog_query_state()
        self._refresh_smart_collection_counts()
        selected_id = self._selection_ctl.preserved_id(preserve_selection=preserve_selection)
        filter_view = self._is_filter_view()
        tag_ids = self._selected_tag_ids if filter_view else []
        excluded_tag_ids = self._excluded_tag_ids if filter_view else []
        query_text = self._search_input.text()
        surface = self._surfaces.get(self._current_category)
        self._move_history_button.setVisible(
            surface is not None and surface.catalog_source == "inbox"
        )
        if surface is not None and (
            surface.factory is not None or surface.catalog_source != "library"
        ):
            self._cancel_catalog_query()
        if surface is not None and surface.factory is not None:
            self._reload_surface_page(
                surface,
                preserve_selection=preserve_selection,
                query_text=query_text,
            )
            return
        catalog_source = surface.catalog_source if surface is not None else "library"
        if catalog_source == "inbox":
            items = self._inbox.library_items(query_text)
            self._bookmark_map = {}
        elif catalog_source == "bookmarks":
            bookmarks = self._bookmarks.list_bookmarks(
                query_text,
                tag_ids=tag_ids,
                tag_match=self._tag_match_mode,
                excluded_tag_ids=excluded_tag_ids,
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
                excluded_tag_ids=excluded_tag_ids,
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
                game_status=self._game_status_filter,
                include_text=self._settings.fulltext_search_enabled,
            )
            items = self._catalog_ctl.items_with_badges(items)
            self._bookmark_map = {}
            sync_generation = self._catalog_list_state.request(query_text)
            if sync_generation is not None:
                self._catalog_list_state.apply_result(
                    sync_generation,
                    [item.id for item in items],
                    total=len(items),
                )
                self._catalog_query_generation = sync_generation
        self._selection_ctl.clear_current_item()
        self._catalog_loaded_total = len(items)
        self._catalog_result_total = len(items)
        self._model.set_items(items)
        self._apply_catalog_stats()
        self._finish_catalog_reload(
            items,
            total=len(items),
            query_text=query_text,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            preserve_selection=preserve_selection,
            selected_id=selected_id,
            scroll_value=None,
        )

    def _reload_surface_page(
        self,
        surface: SurfaceSpec,
        *,
        preserve_selection: bool,
        query_text: str,
    ) -> None:
        """Reload any page surface through its factory and optional page hooks."""
        page = self._ensure_surface_page(surface)
        self._selection_ctl.clear_current_item()
        self._model.set_items([])
        self._bookmark_map = {}
        self._hidden_mixed_button.hide()
        self._search_input.setEnabled(surface.search_enabled)
        if page is None:
            self._results_label.setText("")
            self._show_no_detail()
            self._update_primary_chrome_visibility()
            return
        selected_key: object = None
        if preserve_selection and callable(getattr(page, "current_card_key", None)):
            selected_key = self._call_surface_hook(surface.key, page, "current_card_key")
        refresh_result = self._call_surface_hook(surface.key, page, "refresh", query_text)
        self._stack.setCurrentWidget(page)
        self._apply_catalog_stats()
        self._results_label.setText(self._surface_results_text(surface, page, refresh_result))
        select_card = getattr(page, "select_card", None)
        if (
            selected_key is None
            or not callable(select_card)
            or not self._call_surface_hook(surface.key, page, "select_card", selected_key)
        ):
            self._show_no_detail()
        self._update_primary_chrome_visibility()

    def _surface_results_text(
        self,
        surface: SurfaceSpec,
        page: object,
        refresh_result: object,
    ) -> str:
        if surface.results_text is not None:
            try:
                return surface.results_text(self._t, page)
            except Exception:
                logger.exception("Surface %r results provider failed", surface.key)
        count: object = getattr(page, "result_count", None)
        if callable(count):
            count = self._call_surface_hook(surface.key, page, "result_count")
        if isinstance(count, bool) or not isinstance(count, int):
            count = refresh_result
        if isinstance(count, bool) or not isinstance(count, int):
            count = 0
        return self._t("library.results.total", count=count)

    def _finish_catalog_reload(
        self,
        items: list,
        *,
        total: int,
        query_text: str,
        tag_ids: list[int],
        excluded_tag_ids: list[int] | tuple[int, ...] = (),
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
        has_tag_filter = filter_view and bool(tag_ids or excluded_tag_ids)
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
        active_smart = self._active_smart_collection()
        if active_smart is not None:
            smart_label = f"{t('smart.results', name=active_smart.name)} · {total}"
            smart_warning = self._smart_warning_text(active_smart)
            if smart_warning:
                smart_label = f"{smart_label} · {smart_warning}"
            self._results_label.setText(smart_label)
        self._update_hidden_mixed_button()
        self._search_input.setEnabled(True)

        if not items:
            self._update_empty_state()
            self._stack.setCurrentWidget(self._empty_state)
            self._fit_empty_state_text()
            self._show_no_detail()
            self._update_primary_chrome_visibility()
            return

        view = self._active_catalog_view()
        self._update_table_sort_indicator()
        self._stack.setCurrentWidget(view)
        row = 0
        if selected_id is not None:
            for index, item in enumerate(items):
                if item.id == selected_id:
                    row = index
                    break
        target = self._model.index(row, 0)
        view.setCurrentIndex(target)
        if preserve_selection and scroll_value is not None:
            bar = view.verticalScrollBar()
            bar.setValue(min(max(0, scroll_value), bar.maximum()))
        self._update_selection_bar()
        self._update_primary_chrome_visibility()

    def _ensure_catalog_query_state(self) -> None:
        if hasattr(self, "_catalog_job_manager"):
            return
        self._catalog_list_state = QueryListViewModel[int](debounce_ms=CATALOG_SEARCH_DEBOUNCE_MS)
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
        for view in (self._list_view, getattr(self, "_table_view", None)):
            if view is not None:
                view.verticalScrollBar().valueChanged.connect(self._maybe_load_more_catalog)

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
        selected = self._selection_ctl.preserved_id(preserve_selection=preserve_selection)
        scroll_value = (
            self._active_catalog_view().verticalScrollBar().value() if preserve_selection else 0
        )
        category = None if self._current_category == ALL_VIEW else self._current_category
        return CatalogPageQuery(
            category=category,
            query=self._search_input.text(),
            tag_ids=tuple(self._selected_tag_ids) if filter_view else (),
            excluded_tag_ids=tuple(self._excluded_tag_ids) if filter_view else (),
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
            game_status=self._game_status_filter,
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
        self._catalog_list_state.cancel()
        self._catalog_query_generation = self._catalog_list_state.generation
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
        selected_id = self._selection_ctl.preserved_id(preserve_selection=preserve_selection)
        generation = self._catalog_list_state.request(
            self._search_input.text(),
            preserve_keys=(selected_id,) if selected_id is not None else (),
            append=append,
            debounce_ms=debounce,
        )
        if generation is None:
            return
        self._catalog_query_generation = generation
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
        if self._catalog_list_state.pending_generation == request.generation:
            self._catalog_list_state.activate(request.generation)
        if self._catalog_list_state.active_generation != request.generation:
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
        if request is None:
            return
        if event.event in ("failed", "cancelled"):
            if event.event == "failed":
                self._catalog_list_state.fail(
                    request.generation,
                    str(getattr(event, "error", "") or "catalog query failed"),
                )
            else:
                self._catalog_list_state.cancel()
                self._catalog_query_generation = self._catalog_list_state.generation
            return
        if event.event != "finished":
            return
        if request.generation != self._catalog_query_generation:
            return
        result = event.result
        if not isinstance(result, tuple) or len(result) != 2:
            self._catalog_list_state.fail(request.generation, "invalid catalog result")
            return
        items, total = result
        items_list = list(items)
        if not self._catalog_list_state.apply_result(
            request.generation,
            [int(getattr(item, "id", -1)) for item in items_list],
            total=int(total),
        ):
            return
        if request.append:
            self._catalog_result_total = int(total)
            self._finish_catalog_reload(
                items_list,
                total=int(total),
                query_text=request.query,
                tag_ids=list(request.tag_ids),
                excluded_tag_ids=list(request.excluded_tag_ids),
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
        self._selection_ctl.clear_current_item()
        self._catalog_loaded_total = len(items)
        self._catalog_result_total = int(total)
        self._model.set_items(list(items))
        self._apply_catalog_stats()
        self._finish_catalog_reload(
            list(items),
            total=int(total),
            query_text=request.query,
            tag_ids=list(request.tag_ids),
            excluded_tag_ids=list(request.excluded_tag_ids),
            preserve_selection=request.preserve_selection,
            selected_id=request.selected_id,
            scroll_value=request.scroll_value if request.preserve_selection else None,
        )
        self.last_catalog_apply_ms = (time.perf_counter() - apply_started) * 1000.0

    def _maybe_load_more_catalog(self, value: int) -> None:
        if not hasattr(self, "_catalog_job_manager"):
            return
        active = self._active_catalog_view()
        if self._stack.currentWidget() is not active:
            return
        if self._catalog_loaded_total >= self._catalog_result_total:
            return
        bar = active.verticalScrollBar()
        if value < max(0, bar.maximum() - bar.pageStep() * 2):
            return
        self._request_catalog_query(preserve_selection=True, debounce=0, append=True)

    def catalog_query_active(self) -> bool:
        """Return whether a catalog query is pending, debounced, or running."""
        if not hasattr(self, "_catalog_job_manager"):
            return False
        return (
            self._catalog_query_timer.isActive()
            or self._catalog_pending_request is not None
            or self._catalog_active_key is not None
        )
