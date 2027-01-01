"""Typing-only shared surface for the reader view mixins.

``ReaderDialog`` is assembled from the text, comic and PDF view mixins.  They
reach the dialog's state, widgets and sibling helpers through ``self``; this
base declares that shared surface for static type checkers and holds the one
small helper shared by every view (the keyboard modifier check).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog

    class _MixinBase(QDialog):
        """Static base so mixin ``self`` is a dialog for type checkers."""

else:

    class _MixinBase:
        """Runtime base stays empty; the real dialog supplies QDialog via MRO."""


def coerce_index(value: object, default: int = 0) -> int:
    """Best-effort non-negative index from a locator value."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    if isinstance(value, str):
        try:
            return max(0, int(value.strip()))
        except ValueError:
            return default
    return default


def coerce_ratio(value: object) -> float | None:
    """Clamp a finite scroll ratio to ``[0, 1]``; reject invalid values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        ratio = float(value)
    except OverflowError:
        return None
    if not math.isfinite(ratio):
        return None
    return max(0.0, min(1.0, ratio))


class ReaderViewMixinBase(_MixinBase):
    """Static surface shared by the text / comic / PDF reader mixins."""

    # -- class constants defined on ReaderDialog
    MIN_FONT_SIZE: int
    MAX_FONT_SIZE: int
    DEFAULT_FONT_SIZE: int
    FONT_STEP: int
    FONT_PRESETS: tuple[int, ...]
    MEASURE_WIDTH: int
    MEASURE_PADDING: int
    MEASURE_WIDTHS: tuple[int, ...]
    MEASURE_KEYS: tuple[str, ...]
    DEFAULT_MEASURE_INDEX: int
    LINE_HEIGHT_PERCENT: int
    _view_generation: int
    LINE_HEIGHT_PERCENTS: tuple[int, ...]
    LINE_SPACING_KEYS: tuple[str, ...]
    DEFAULT_LINE_SPACING_INDEX: int
    TOC_WIDTH: int
    TOC_MAX_LEVEL: int
    OVERLAY_AUTO_HIDE_MS: int
    COMIC_EDGE_MARGIN: int
    COMIC_HEADER_GAP: int
    COMIC_STACK_GAP: int
    WEBTOON_CACHE_LIMIT: int
    WEBTOON_CACHE_BYTE_LIMIT: int

    # -- dialog state created in ReaderDialog.__init__
    _context: Any
    _path: Any
    _t: Any
    _positions: Any
    _item_id: Any
    _relative_path: Any
    _content: Any
    _error: Any
    _message_kind: Any
    _chapter_index: Any
    _page_index: Any
    _font_size: Any
    _line_spacing_index: Any
    _line_height_percent: Any
    _measure_index: Any
    _measure_width: Any
    _comic_immersive: Any
    _comic_direction: Any
    _comic_layout: Any
    _comic_fit: Any
    _comic_webtoon: Any
    _comic_page_sizes: Any
    _comic_spreads: Any
    _comic_group: Any
    _comic_spread_index: Any
    _comic_webtoon_cache: Any
    _comic_webtoon_pending: Any
    _comic_webtoon_failed: Any
    _comic_webtoon_generation: Any
    _comic_webtoon_anchor: Any
    _comic_webtoon_page_sizes: Any
    _comic_webtoon_layout_ready: Any
    _comic_webtoon_restore_anchor: Any
    _comic_webtoon_restore_ratio: Any
    _comic_pending_webtoon_ratio: Any
    _comic_webtoon_last_config: Any
    _shut_down: Any
    _progress_percent: Any
    _toc_entries: Any
    _toc_items: Any
    _toc_visible: Any
    _page_pixmap: Any
    _page_image: Any
    _page_load_error: Any
    _scaled_target: Any
    _comic_generation: Any
    _comic_scale_generation: Any
    _comic_page_token: Any
    _comic_scale_token: Any
    _comic_scale_target: Any
    _comic_pool: Any
    _comic_bridge: Any
    _pending_text_char: Any
    _restore_scheduled: Any
    _jump_query: Any
    _jump_char: Any
    _highlight_active: Any
    _jump_chapter_index: Any
    _jump_anchor_char: Any
    _is_pdf: Any
    _pdf_view: Any
    _pdf_ready: Any
    _pdf_pending_page: Any
    _pdf_pending_ratio: Any
    _reader_profiles: Any
    _series_key: Any
    _item_only_scope: Any
    # -- widgets created in ReaderDialog._build_ui / view builders
    _root: Any
    _root_layout: Any
    _header_widget: Any
    _badge_label: Any
    _title_label: Any
    _text_settings: Any
    _font_smaller_button: Any
    _font_larger_button: Any
    _font_preset_combo: Any
    _line_spacing_button: Any
    _measure_button: Any
    _close_button: Any
    _header_spacer: Any
    _text_controls: Any
    _toc_button: Any
    _chapter_prev_button: Any
    _chapter_counter_label: Any
    _chapter_next_button: Any
    _text_progress_label: Any
    _comic_controls: Any
    _prev_page_button: Any
    _page_counter_label: Any
    _next_page_button: Any
    _comic_options_button: Any
    _comic_hint_label: Any
    _comic_progress_label: Any
    _immersive_button: Any
    _stack_spacer: Any
    _stack: Any
    _text_page: Any
    _toc_panel: Any
    _toc_badge: Any
    _toc_title: Any
    _toc_list: Any
    _text_column: Any
    _chapter_title_label: Any
    _text_edit: Any
    _comic_page: Any
    _comic_scroll: Any
    _page_label: Any
    _comic_webtoon_view: Any
    _comic_webtoon_save_timer: Any
    _message_label: Any
    _comic_overlay_timer: Any
    _comic_shortcuts: Any

    @property
    def is_comic(self) -> bool:
        raise NotImplementedError

    @staticmethod
    def _has_blocking_modifier(event: QKeyEvent) -> bool:
        blocked = (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        return bool(event.modifiers() & blocked)

    # -- dialog services implemented by ReaderDialog / sibling mixins
    def _save_position(self) -> None:
        raise NotImplementedError

    def _parse_saved_position(self) -> dict[str, object] | None:
        raise NotImplementedError

    def _persist(self, locator: str, percent: float) -> None:
        raise NotImplementedError

    def _show_message(self, text: str, *, kind: str) -> None:
        raise NotImplementedError

    def _show_error(self, detail: str) -> None:
        raise NotImplementedError

    def _update_progress(self) -> None:
        raise NotImplementedError

    def _persist_reader_preferences(self) -> None:
        raise NotImplementedError

    def _persist_comic_preference(self, field: str, value: object) -> None:
        raise NotImplementedError

    def _set_item_only_scope(self, checked: bool) -> None:
        raise NotImplementedError

    def _clear_item_reader_profile(self) -> None:
        raise NotImplementedError

    def _clear_series_reader_profile(self) -> None:
        raise NotImplementedError

    def _save_comic_settings_as_global_default(self) -> None:
        raise NotImplementedError

    def _has_item_profile_override(self) -> bool:
        raise NotImplementedError

    def _has_series_profile_override(self) -> bool:
        raise NotImplementedError

    def _set_comic_direction(self, value: str, *, persist: bool = True) -> None:
        raise NotImplementedError

    def _set_comic_layout(self, value: str, *, persist: bool = True) -> None:
        raise NotImplementedError

    def _set_comic_fit(self, value: str, *, persist: bool = True) -> None:
        raise NotImplementedError

    def _set_comic_webtoon(self, enabled: bool, *, persist: bool = True) -> None:
        raise NotImplementedError

    def _on_comic_immersive_toggled(self, checked: bool, *, persist: bool = True) -> None:
        raise NotImplementedError

    def _set_toc_visible(self, visible: bool) -> None:
        raise NotImplementedError

    def _enable_comic_shortcuts(self, enabled: bool) -> None:
        raise NotImplementedError

    def _update_comic_hint(self) -> None:
        raise NotImplementedError

    def _cancel_comic_paged_decode(self) -> None:
        raise NotImplementedError

    def _rebuild_comic_spreads(self, *, preserve_page: int | None = None) -> None:
        raise NotImplementedError

    def _load_comic_page(self) -> None:
        raise NotImplementedError

    def _update_comic_controls(self) -> None:
        raise NotImplementedError
