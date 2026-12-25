"""Optional session-state persistence for the main window (work package A).

Schema 2 (N-16) remembers a layout per navigation category: view mode, sort
key/direction, compact column widths, and detail-panel collapse state.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication

from ..settings import LIBRARY_VIEW_MODES
from ..ui_state import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    LAYOUT_SORT_KEYS,
    UI_STATE_LAYOUT_CATEGORIES,
    CategoryLayoutState,
    UiState,
    UiStateStore,
    WindowState,
    clamp_window_geometry,
)
from .main_window_base import MainWindowMixinBase

if TYPE_CHECKING:
    from PySide6.QtGui import QMoveEvent

logger = logging.getLogger(__name__)

SESSION_SAVE_DEBOUNCE_MS = 400


class SessionStateMixin(MainWindowMixinBase):
    """Loads, clamps, debounces, and saves ``data/ui_state.json``."""

    def _init_session_state(self) -> None:
        self._ui_state_store = UiStateStore(self._paths.data_dir / "ui_state.json")
        self._pending_ui_state: UiState | None = None
        self._session_state_ready = False
        self._scheduling_window_state = False
        self._category_layouts: dict[str, CategoryLayoutState] = {}
        self._session_state_timer = QTimer(self)
        self._session_state_timer.setSingleShot(True)
        self._session_state_timer.setInterval(SESSION_SAVE_DEBOUNCE_MS)
        self._session_state_timer.timeout.connect(self._save_session_state_now)

    # ------------------------------------------------------------ category layouts

    def _layout_category_key(self, category: str | None = None) -> str:
        current = getattr(self, "_current_category", "all") if category is None else category
        if current in UI_STATE_LAYOUT_CATEGORIES:
            return current
        # Unavailable is a transient view over the whole library.
        return "all"

    def _base_category_layout(self, *, detail_collapsed: bool = False) -> CategoryLayoutState:
        mode = getattr(self._settings, "library_view_mode", "cards")
        if mode not in LIBRARY_VIEW_MODES:
            mode = "cards"
        sort_key = getattr(getattr(self._settings, "view_state", None), "sort", "default")
        if not isinstance(sort_key, str) or sort_key not in LAYOUT_SORT_KEYS:
            sort_key = "default"
        return CategoryLayoutState(
            view_mode=mode,
            sort_key=sort_key,
            detail_panel_collapsed=detail_collapsed,
        )

    def _initialize_category_layouts(self, state: UiState | None) -> None:
        fallback = self._base_category_layout(
            detail_collapsed=bool(state.detail_panel_collapsed) if state is not None else False
        )
        layouts: dict[str, CategoryLayoutState] = {}
        for category in UI_STATE_LAYOUT_CATEGORIES:
            if state is not None and category in state.categories:
                layouts[category] = state.categories[category]
            else:
                layouts[category] = fallback
        self._category_layouts = layouts

    def _apply_category_layout(self, category: str | None = None) -> None:
        """Apply the remembered layout for *category* without scheduling a save."""
        key = self._layout_category_key(category)
        layout = self._category_layouts.get(key) or CategoryLayoutState()
        mode = layout.view_mode if layout.view_mode in LIBRARY_VIEW_MODES else "cards"
        if hasattr(self, "_apply_catalog_view_mode"):
            self._apply_catalog_view_mode(mode)
        else:
            self._catalog_view_mode = mode
        self._sort_key = layout.sort_key if layout.sort_key in LAYOUT_SORT_KEYS else "default"
        if hasattr(self, "_sync_sort_combo_selection"):
            self._sync_sort_combo_selection()
        if hasattr(self, "_update_table_sort_indicator"):
            self._update_table_sort_indicator()
        if hasattr(self, "_set_detail_collapsed"):
            self._set_detail_collapsed(layout.detail_panel_collapsed, persist=False)
        table = getattr(self, "_table_view", None)
        if table is not None:
            table.set_saved_column_widths(layout.compact_column_widths or None)

    def _update_current_layout(
        self,
        *,
        view_mode: str | None = None,
        sort_key: str | None = None,
        detail_panel_collapsed: bool | None = None,
        compact_column_widths: tuple[int, ...] | None = None,
    ) -> None:
        key = self._layout_category_key()
        current = self._category_layouts.get(key) or CategoryLayoutState()
        self._category_layouts[key] = replace(
            current,
            view_mode=current.view_mode if view_mode is None else view_mode,
            sort_key=current.sort_key if sort_key is None else sort_key,
            detail_panel_collapsed=(
                current.detail_panel_collapsed
                if detail_panel_collapsed is None
                else detail_panel_collapsed
            ),
            compact_column_widths=(
                current.compact_column_widths
                if compact_column_widths is None
                else compact_column_widths
            ),
        )

    def _capture_current_layout(self) -> None:
        """Snapshot the live widgets into the current category's layout entry."""
        if not hasattr(self, "_current_category"):
            return
        mode = getattr(self, "_catalog_view_mode", "cards")
        if mode not in LIBRARY_VIEW_MODES:
            mode = "cards"
        sort_key = getattr(self, "_sort_key", "default")
        if not isinstance(sort_key, str) or sort_key not in LAYOUT_SORT_KEYS:
            sort_key = "default"
        widths: tuple[int, ...] = ()
        table = getattr(self, "_table_view", None)
        if table is not None and hasattr(table, "custom_column_widths"):
            widths = tuple(table.custom_column_widths())
        self._update_current_layout(
            view_mode=mode,
            sort_key=sort_key,
            detail_panel_collapsed=bool(getattr(self, "_detail_collapsed", False)),
            compact_column_widths=widths,
        )

    def _persist_layout_change(self, *, immediate: bool = True) -> None:
        self._capture_current_layout()
        if not self._settings.remember_window_state or not self._session_state_ready:
            return
        if immediate:
            self._save_session_state_now()
        else:
            self._schedule_session_state_save()

    def _schedule_session_state_save(self) -> None:
        if not self._session_state_ready:
            return
        if not self._settings.remember_window_state:
            return
        if not self.isVisible() or self.isMinimized():
            return
        self._session_state_timer.start()

    def _on_compact_column_widths_changed(self, widths: object) -> None:
        if not isinstance(widths, (list, tuple)) or len(widths) != 7:
            return
        self._update_current_layout(compact_column_widths=tuple(int(width) for width in widths))
        if not self._settings.remember_window_state or not self._session_state_ready:
            return
        self._schedule_session_state_save()

    # ------------------------------------------------------------ window state

    def _restore_session_state(self) -> None:
        """Load remembered UI state before show; fall back to centering."""
        state: UiState | None = None
        if self._settings.remember_window_state:
            state = self._ui_state_store.load()
        elif self._ui_state_store.path.exists():
            self._ui_state_store.clear()
        self._pending_ui_state = state
        self._initialize_category_layouts(state)
        self._apply_category_layout(self._current_category)
        if state is None:
            self._center_on_screen()

    def _apply_pending_window_state(self) -> bool:
        """Clamp the remembered rect to the actual screen on first show."""
        state = self._pending_ui_state
        self._pending_ui_state = None
        if state is None:
            return False
        screens = QGuiApplication.screens()
        target = next((screen for screen in screens if screen.name() == state.window.screen), None)
        if target is None:
            target = QGuiApplication.primaryScreen()
        if target is None:
            self._center_on_screen()
            return True
        available = target.availableGeometry()
        if not available.isValid() or available.width() <= 0 or available.height() <= 0:
            self._center_on_screen()
            return True
        frame = self.frameGeometry()
        geometry = self.geometry()
        left_margin = geometry.left() - frame.left()
        top_margin = geometry.top() - frame.top()
        right_margin = frame.right() - geometry.right()
        bottom_margin = frame.bottom() - geometry.bottom()
        clamped = clamp_window_geometry(
            state.window,
            (
                available.x() + left_margin,
                available.y() + top_margin,
                available.width() - left_margin - right_margin,
                available.height() - top_margin - bottom_margin,
            ),
        )
        self._scheduling_window_state = True
        try:
            self.resize(clamped.width, clamped.height)
            self.move(clamped.x - left_margin, clamped.y - top_margin)
            if state.window.maximized:
                self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        finally:
            self._scheduling_window_state = False
        return True

    def _current_window_state(self) -> WindowState:
        if self.isMaximized() or self.isFullScreen():
            geometry = self.normalGeometry()
        else:
            geometry = self.geometry()
        if not geometry.isValid() or geometry.width() <= 0 or geometry.height() <= 0:
            geometry = self.geometry()
            width = max(self.minimumWidth(), geometry.width() or DEFAULT_WINDOW_WIDTH)
            height = max(self.minimumHeight(), geometry.height() or DEFAULT_WINDOW_HEIGHT)
            x, y = geometry.x(), geometry.y()
        else:
            width = max(self.minimumWidth(), geometry.width())
            height = max(self.minimumHeight(), geometry.height())
            x, y = geometry.x(), geometry.y()
        screen_name = ""
        try:
            screen = self.screen() or QGuiApplication.primaryScreen()
            name_getter = getattr(screen, "name", None)
            if callable(name_getter):
                screen_name = str(name_getter())
        except Exception:
            screen_name = ""
        return WindowState(
            x=x,
            y=y,
            width=width,
            height=height,
            maximized=self.isMaximized() or self.isFullScreen(),
            screen=screen_name,
        )

    def _save_session_state_now(self) -> None:
        self._session_state_timer.stop()
        if not self._settings.remember_window_state:
            return
        if not self._session_state_ready:
            return
        self._capture_current_layout()
        current = self._category_layouts.get(self._layout_category_key())
        fallback_collapsed = bool(
            current.detail_panel_collapsed
            if current is not None
            else getattr(self, "_detail_collapsed", False)
        )
        state = UiState(
            window=self._current_window_state(),
            detail_panel_collapsed=fallback_collapsed,
            categories=dict(self._category_layouts),
        )
        if not self._ui_state_store.save(state):
            logger.warning("Remembered UI state could not be saved.")

    def _on_session_geometry_changed(self) -> None:
        if self._scheduling_window_state or not self._session_state_ready:
            return
        self._schedule_session_state_save()

    def _set_session_ready(self) -> None:
        self._session_state_ready = True

    def _flush_session_state_on_close(self) -> None:
        self._session_state_timer.stop()
        if self._settings.remember_window_state and self._session_state_ready:
            self._save_session_state_now()

    def set_remember_window_state(self, enabled: bool) -> bool:
        if not isinstance(enabled, bool):
            raise ValueError("remember_window_state must be a boolean")
        if not self._settings_ctl.set_remember_window_state(enabled):
            return False
        self._session_state_timer.stop()
        if not enabled:
            self._ui_state_store.clear()
        elif self._session_state_ready:
            self._save_session_state_now()
        return True

    def moveEvent(self, event: QMoveEvent) -> None:  # noqa: N802 - Qt override
        super().moveEvent(event)
        self._on_session_geometry_changed()
