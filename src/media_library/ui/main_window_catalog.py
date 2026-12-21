"""Catalog statistics, item reloads, thumbnail prefetch and empty-state layout."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QMessageBox,
)

from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryItem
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

    def _apply_catalog_stats(self) -> None:
        """Push cached totals to the sidebar badges and telemetry strip."""
        if self._stats_dirty or self._catalog_stats is None or self._category_counts is None:
            self._refresh_catalog_stats()
            return
        t = self._t
        stats = self._catalog_stats
        counts = self._category_counts
        for category, button in self._nav_buttons.items():
            button.set_nav_count(counts.get(category, 0))
        self._telemetry_bar.set_cells(
            (
                (t("library.stats.items"), f"{stats.total:03d}"),
                (t("library.stats.available"), f"{stats.available:03d}"),
                (t("library.stats.offline"), f"{stats.offline:03d}"),
                (t("library.stats.missing"), f"{stats.missing:03d}"),
                (t("library.stats.size"), format_size(stats.size_bytes) or "0 B"),
            )
        )

    def _reload_items(self, *, preserve_selection: bool = False) -> None:
        t = self._t
        selected_id = self._current_item.id if preserve_selection and self._current_item else None
        filter_view = self._is_filter_view()
        tag_ids = self._selected_tag_ids if filter_view else []
        query_text = self._search_input.text()
        self._move_history_button.setVisible(self._current_category == INBOX_CATEGORY)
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
        self._model.set_items(items)
        self._apply_catalog_stats()
        self._schedule_thumbnail_prefetch(items)

        query = query_text.strip()
        has_tag_filter = filter_view and bool(tag_ids)
        favorites_active = filter_view and self._favorites_only
        advanced_active = self._is_library_view() and self._advanced_filter_active()
        self._results_label.setText(
            t(
                "library.results.filtered"
                if query or has_tag_filter or favorites_active or advanced_active
                else "library.results.total",
                count=len(items),
            )
        )
        self._update_hidden_mixed_button()
        self._search_input.setEnabled(True)

        if not items:
            self._update_empty_state()
            self._stack.setCurrentWidget(self._empty_state)
            self._fit_empty_state_text()
            self._show_no_detail()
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
        self._update_bulk_tags_button()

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

    def _schedule_thumbnail_prefetch(self, items: list[LibraryItem]) -> None:
        cache = getattr(self._context, "thumbnails", None)
        if cache is None:
            return
        covers = [item.cover_path for item in items[:200] if item.cover_path]
        signature = tuple(covers)
        if not signature or signature == getattr(self, "_prefetch_signature", None):
            return
        self._prefetch_signature = signature
        self._task_center.prefetch_thumbnails(cache, covers)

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
        self._fit_empty_state_text()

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

    def _update_sidebar_compact(self) -> None:
        if hasattr(self, "_sidebar_note"):
            self._sidebar_note.setVisible(self.height() >= 720)
