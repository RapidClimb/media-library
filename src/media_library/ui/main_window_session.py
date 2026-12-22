"""Optional session-state persistence for the main window (work package A)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication

from ..ui_state import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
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
        self._session_state_timer = QTimer(self)
        self._session_state_timer.setSingleShot(True)
        self._session_state_timer.setInterval(SESSION_SAVE_DEBOUNCE_MS)
        self._session_state_timer.timeout.connect(self._save_session_state_now)

    def _restore_session_state(self) -> None:
        """Load remembered UI state before show; fall back to centering."""
        state: UiState | None = None
        if self._settings.remember_window_state:
            state = self._ui_state_store.load()
        elif self._ui_state_store.path.exists():
            self._ui_state_store.clear()
        self._pending_ui_state = state
        if state is None:
            self._center_on_screen()
            return
        self._set_detail_collapsed(state.detail_panel_collapsed, persist=False)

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
        state = UiState(
            window=self._current_window_state(),
            detail_panel_collapsed=bool(self._detail_collapsed),
        )
        self._ui_state_store.save(state)

    def _on_session_geometry_changed(self) -> None:
        if self._scheduling_window_state or not self._session_state_ready:
            return
        if not self._settings.remember_window_state:
            return
        if not self.isVisible() or self.isMinimized():
            return
        self._session_state_timer.start()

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
