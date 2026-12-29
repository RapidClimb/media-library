"""Webtoon mode for the comic reader (N-02).

Lazy vertical scrolling, bounded page cache, generation-safe decode
cancellation and scroll-position persistence.  Kept separate from
:mod:`media_library.ui.reader_comic_view` so the paged view stays under the
project's 1000-line maintainability limit.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QImage

from ..comic_layout import fit_comic_size
from .reader_view_base import ReaderViewMixinBase

logger = logging.getLogger(__name__)


class ReaderComicWebtoonMixin(ReaderViewMixinBase):
    """Webtoon continuous-scroll mode mixed into the comic reader."""

    def _set_comic_webtoon(self, enabled: bool, *, persist: bool = True) -> None:
        flag = bool(enabled)
        if flag == self._comic_webtoon:
            return
        self._comic_webtoon = flag
        self._update_comic_hint()
        if persist:
            self._persist_comic_preference("webtoon", flag)
        if not self.is_comic or self._message_kind is not None:
            return
        if flag:
            anchor = self._page_index
            self._cancel_comic_paged_decode()
            self._enter_webtoon(restore_anchor=anchor)
        else:
            anchor = self._comic_webtoon_anchor
            self._cancel_comic_webtoon_decode()
            self._comic_webtoon_view.clear()
            self._comic_webtoon_cache.clear()
            self._comic_webtoon_failed.clear()
            self._comic_webtoon_layout_ready = False
            self._comic_webtoon_last_config = None
            self._stack.setCurrentWidget(self._comic_page)
            self._rebuild_comic_spreads(preserve_page=anchor)
            self._load_comic_page()

    # ------------------------------------------------------------------ Webtoon

    def _enter_webtoon(
        self, *, restore_anchor: int | None = None, ratio: float | None = None
    ) -> None:
        self._cancel_comic_paged_decode()
        self._cancel_comic_webtoon_decode()
        self._comic_webtoon_view.clear()
        self._comic_webtoon_cache.clear()
        self._comic_webtoon_failed.clear()
        self._comic_webtoon_layout_ready = False
        self._comic_webtoon_last_config = None
        self._comic_webtoon_restore_anchor = restore_anchor
        self._comic_webtoon_restore_ratio = ratio
        content = self._content
        total = len(content.pages) if content is not None else 0
        anchor = restore_anchor if restore_anchor is not None else self._page_index
        self._comic_webtoon_anchor = max(0, min(int(anchor), max(0, total - 1)))
        self._page_index = self._comic_webtoon_anchor
        self._stack.setCurrentWidget(self._comic_webtoon_view)
        self._update_comic_controls()
        self._update_progress()
        QTimer.singleShot(0, self._initial_webtoon_layout)

    def _initial_webtoon_layout(self) -> None:
        if (
            self._shut_down
            or not self.is_comic
            or self._message_kind is not None
            or not self._comic_webtoon
            or self._comic_webtoon_layout_ready
        ):
            return
        self._configure_webtoon_layout(initial=True)

    def _webtoon_available_size(self) -> tuple[int, int]:
        viewport = self._comic_webtoon_view.viewport()
        width = max(1, viewport.width())
        height = max(1, viewport.height())
        if width <= 1 or height <= 1:
            stack = self._stack.size()
            width = max(320, stack.width())
            height = max(240, stack.height())
        return width, height

    def _compute_webtoon_page_sizes(self) -> list[QSize]:
        content = self._content
        if content is None:
            return []
        width, height = self._webtoon_available_size()
        sizes: list[QSize] = []
        for index in range(len(content.pages)):
            natural = self._comic_page_sizes[index] if index < len(self._comic_page_sizes) else None
            if natural is None:
                sizes.append(QSize(width, max(480, height)))
                continue
            page_width, page_height = fit_comic_size(
                natural[0], natural[1], width, height, self._comic_fit
            )
            sizes.append(QSize(max(1, page_width), max(1, page_height)))
        return sizes

    def _configure_webtoon_layout(
        self, *, preserve_ratio: bool = False, initial: bool = False
    ) -> None:
        if (
            not self.is_comic
            or self._message_kind is not None
            or not self._comic_webtoon
            or not self._comic_webtoon_layout_ready
            and not initial
        ):
            return
        view = self._comic_webtoon_view
        width, height = self._webtoon_available_size()
        config_key = (width, height, self._comic_fit)
        if not initial and preserve_ratio and self._comic_webtoon_last_config == config_key:
            return
        sizes = self._compute_webtoon_page_sizes()
        if not sizes:
            return
        previous_sizes = self._comic_webtoon_page_sizes
        anchor_before = view.current_page_index()
        offset_fraction = 0.0
        if not initial and preserve_ratio:
            # Preserve the current page anchor and its in-page offset across
            # viewport/slot size changes (pure scroll ratio loses the anchor
            # near the archive end when viewport height changes).
            bar = view.verticalScrollBar()
            slot_height_before = (
                previous_sizes[anchor_before].height()
                if anchor_before < len(previous_sizes)
                else max(1, height)
            )
            offset_before = bar.value() - view.canvas.page_top(anchor_before)
            offset_fraction = max(0.0, min(1.0, offset_before / max(1, slot_height_before)))
        if not initial and previous_sizes and previous_sizes != sizes:
            # Display target size changed (viewport resize, scrollbar appearing):
            # drop old-sized bitmaps and cancel in-flight decodes so pages reload
            # at the new target size.  Keep decode-error placeholders untouched.
            self._cancel_comic_webtoon_decode()
            self._comic_webtoon_cache.clear()
            for loaded_index in list(view.loaded_indices()):
                view.remove_image(loaded_index)
        self._comic_webtoon_last_config = config_key
        self._comic_webtoon_page_sizes = sizes
        view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if self._comic_fit == "width"
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        view.set_loading_text(self._t("reader.page_loading"))
        view.configure([size.width() for size in sizes], [size.height() for size in sizes])
        self._comic_webtoon_layout_ready = True
        content = self._content
        total = len(content.pages) if content is not None else 0
        if initial:
            restore_ratio = self._comic_webtoon_restore_ratio
            restore_anchor = self._comic_webtoon_restore_anchor
            self._comic_webtoon_restore_ratio = None
            self._comic_webtoon_restore_anchor = None
            if restore_ratio is not None:
                view.scroll_to_ratio(restore_ratio)
            elif restore_anchor is not None:
                anchor = max(0, min(int(restore_anchor), max(0, total - 1)))
                view.scroll_to_page(anchor)
        elif preserve_ratio:
            anchor_index = max(0, min(anchor_before, total - 1))
            slot_height = (
                sizes[anchor_index].height() if anchor_index < len(sizes) else max(1, height)
            )
            bar = view.verticalScrollBar()
            restored = view.canvas.page_top(anchor_index) + round(offset_fraction * slot_height)
            bar.setValue(max(0, min(bar.maximum(), restored)))
        anchor = view.current_page_index()
        self._comic_webtoon_anchor = max(0, min(anchor, max(0, total - 1)))
        self._page_index = self._comic_webtoon_anchor
        self._update_comic_controls()
        self._update_progress()
        self._refresh_webtoon_visible()

    def _on_webtoon_view_width_changed(self, _width: int) -> None:
        if (
            self.is_comic
            and self._message_kind is None
            and self._comic_webtoon
            and self._comic_webtoon_layout_ready
        ):
            self._configure_webtoon_layout(preserve_ratio=True)

    def webtoon_pending_count(self) -> int:
        """Public snapshot: number of in-flight webtoon page decodes."""
        return len(self._comic_webtoon_pending)

    def _refresh_webtoon_visible(self) -> None:
        if not self._comic_webtoon or not self._comic_webtoon_layout_ready:
            return
        for index in self._comic_webtoon_view.prefetch_page_indices():
            self._on_webtoon_page_requested(index)

    def _on_webtoon_page_requested(self, index: int) -> None:
        from .reader_comic_view import _ComicDecodeTask, _DecodeToken

        content = self._content
        if (
            content is None
            or not self._comic_webtoon
            or not self._comic_webtoon_layout_ready
            or not 0 <= index < len(content.pages)
        ):
            return
        if index in self._comic_webtoon_failed:
            return
        if index in self._comic_webtoon_pending:
            return
        if index in self._comic_webtoon_view.loaded_indices():
            return
        target = (
            self._comic_webtoon_page_sizes[index]
            if index < len(self._comic_webtoon_page_sizes)
            else QSize()
        )
        token = _DecodeToken()
        self._comic_webtoon_pending[index] = token
        self._comic_pool.start(
            _ComicDecodeTask(
                kind="webtoon",
                generation=self._comic_webtoon_generation,
                page_index=index,
                target=target,
                token=token,
                bridge=self._comic_bridge,
                path=self._path,
                page_names=(content.pages[index],),
                page_indices=(index,),
                fit_mode="exact",
            )
        )

    def _on_webtoon_anchor_changed(self, index: int) -> None:
        if not self._comic_webtoon:
            return
        content = self._content
        total = len(content.pages) if content is not None else 0
        anchor = max(0, min(int(index), max(0, total - 1)))
        self._comic_webtoon_anchor = anchor
        self._page_index = anchor
        self._update_comic_controls()
        self._update_progress()

    def _on_webtoon_user_scrolled(self) -> None:
        if (
            self.is_comic
            and self._message_kind is None
            and self._comic_webtoon
            and self._comic_webtoon_layout_ready
        ):
            self._comic_webtoon_save_timer.start()

    def _webtoon_cache_bytes(self) -> int:
        return sum(int(image.sizeInBytes()) for image in self._comic_webtoon_cache.values())

    def _evict_webtoon_cache(self) -> None:
        cache = self._comic_webtoon_cache
        limit = self.WEBTOON_CACHE_LIMIT
        byte_limit = self.WEBTOON_CACHE_BYTE_LIMIT
        view = self._comic_webtoon_view
        # Protect strictly visible pages (padding=0) plus the anchor only — never
        # the ±1 screen prefetch window.  Never call _refresh_webtoon_visible()
        # from here: re-requesting evicted offscreen pages causes decode thrash.
        protected = set(view.visible_page_indices(0))
        protected.add(self._comic_webtoon_anchor)

        def over_budget() -> bool:
            return len(cache) > limit or self._webtoon_cache_bytes() > byte_limit

        if over_budget() or any(key not in cache for key in view.loaded_indices()):
            # 1. Evict non-protected LRU entries from both cache and canvas.
            for key in list(cache):
                if not over_budget():
                    break
                if key not in protected:
                    cache.pop(key, None)
                    view.remove_image(key)
            # 2. Protected pages stay painted on canvas, but if their combined
            # size/count still exceeds the budget they leave the bounded cache
            # dict (still in loaded_indices, so never auto re-decoded).
            while over_budget():
                key = next(iter(cache))
                cache.pop(key, None)
            # 3. Release uncached canvas-only images once offscreen so oversize or
            # spilled bitmaps cannot accumulate memory away from the viewport.
            for loaded_index in list(view.loaded_indices()):
                if loaded_index not in cache and loaded_index not in protected:
                    view.remove_image(loaded_index)

    def _cancel_comic_webtoon_decode(self) -> None:
        self._comic_webtoon_generation += 1
        for token in self._comic_webtoon_pending.values():
            token.cancel()
        self._comic_webtoon_pending.clear()

    def _handle_webtoon_decode_finished(
        self,
        generation: object,
        page_index: int,
        scaled: object,
        original: object,
        error: object,
        failed_name: object,
    ) -> None:
        if generation != self._comic_webtoon_generation:
            return
        token = self._comic_webtoon_pending.pop(page_index, None)
        if token is None or token.cancelled:
            return
        content = self._content
        if error or scaled is None or not isinstance(scaled, QImage) or scaled.isNull():
            self._comic_webtoon_failed.add(page_index)
            if failed_name:
                name = str(failed_name)
            elif content is not None and 0 <= page_index < len(content.pages):
                name = content.pages[page_index]
            else:
                name = ""
            logger.warning("Could not display comic page %s in %s: %s", name, self._path, error)
            self._comic_webtoon_view.set_error(
                page_index, self._t("reader.page_error", name=Path(name).name)
            )
            return
        image = scaled
        if int(image.sizeInBytes()) <= self.WEBTOON_CACHE_BYTE_LIMIT:
            self._comic_webtoon_cache[page_index] = image
            self._comic_webtoon_cache.move_to_end(page_index)
        else:
            # Single page larger than the whole byte budget: hold on canvas only
            # (short-term, already in loaded_indices) instead of caching it.
            self._comic_webtoon_cache.pop(page_index, None)
        self._comic_webtoon_view.set_image(page_index, image)
        self._evict_webtoon_cache()
