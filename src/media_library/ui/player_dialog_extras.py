"""Behavioural mixin extracted from PlayerDialog (player_dialog.py)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QAbstractItemView, QListWidgetItem

from ..playback.engine import Chapter, MpvEngine
from .formatting import format_clock


class PlayerDialogExtrasMixin:
    """Methods of PlayerDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        CHAPTER_LIST_MAX_HEIGHT: int
        CHAPTER_LIST_MIN_HEIGHT: int
        CHAPTER_ROW_HEIGHT: int
        _active_chapter_index: Any
        _audio_playlist: Any
        _chapter_count_label: Any
        _chapter_list: Any
        _chapters: tuple[Chapter, ...]
        _chapters_panel: Any
        _context: Any
        _control_hide_timer: Any
        _controls_hovered: Any
        _controls_panel: Any
        _engine: MpvEngine | None
        _error_message: str | None
        _fullscreen_button: Any
        _last_screenshot: Path | None
        _playlist_before_fullscreen: Any
        _playlist_button: Any
        _playlist_visible: Any
        _refresh_ui: Any
        _seeking: Any
        _set_icon_button: Any
        _side_panel: Any
        _t: Any
        isFullScreen: Any
        setCursor: Any
        showFullScreen: Any
        showNormal: Any
        unsetCursor: Any

    def _clear_chapters(self) -> None:
        self._chapters = ()
        self._active_chapter_index = -1
        if not hasattr(self, "_chapter_list"):
            return
        self._chapter_list.blockSignals(True)
        self._chapter_list.clear()
        self._chapter_list.blockSignals(False)
        self._chapter_count_label.setText("")
        self._chapters_panel.setVisible(False)

    def _load_chapters(self) -> None:
        chapters: tuple[Chapter, ...] = ()
        engine = self._engine
        if engine is not None and not self._audio_playlist:
            try:
                chapters = tuple(getattr(engine, "chapters", ()) or ())
            except Exception:
                logger.exception("Could not read chapters for the loaded file")
                chapters = ()
        self._chapters = chapters
        self._active_chapter_index = -1
        self._chapter_list.blockSignals(True)
        self._chapter_list.clear()
        if chapters:
            for position, chapter in enumerate(chapters, start=1):
                title = chapter.title.strip() or self._t("player.chapters.unnamed", number=position)
                item = QListWidgetItem(f"{position:02d}  {title}")
                item.setToolTip(f"{format_clock(chapter.time)} / {self._t('player.chapters.tip')}")
                item.setData(Qt.ItemDataRole.UserRole, chapter.index)
                self._chapter_list.addItem(item)
            count_key = (
                "player.chapters.count_one" if len(chapters) == 1 else "player.chapters.count_many"
            )
            self._chapter_count_label.setText(self._t(count_key, count=len(chapters)))
            height = min(
                self.CHAPTER_LIST_MAX_HEIGHT,
                max(
                    self.CHAPTER_LIST_MIN_HEIGHT,
                    len(chapters) * self.CHAPTER_ROW_HEIGHT + 16,
                ),
            )
            self._chapter_list.setFixedHeight(height)
        else:
            self._chapter_count_label.setText("")
        self._chapter_list.blockSignals(False)
        self._chapters_panel.setVisible(bool(chapters))

    def _on_chapter_clicked(self, item: QListWidgetItem) -> None:
        raw_index = item.data(Qt.ItemDataRole.UserRole)
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            return
        self._seek_chapter(index)

    def _seek_chapter(self, index: int) -> None:
        if self._engine is None or not 0 <= index < len(self._chapters):
            return
        setter = getattr(self._engine, "set_chapter", None)
        if setter is None:
            return
        try:
            setter(index)
        except Exception:
            logger.exception("Could not jump to chapter %s", index + 1)
            return
        self._refresh_ui()
        self._set_active_chapter(index)

    def _set_active_chapter(self, index: int | None) -> None:
        target = -1 if index is None else int(index)
        if target == self._active_chapter_index:
            return
        self._active_chapter_index = target
        if not hasattr(self, "_chapter_list"):
            return
        self._chapter_list.blockSignals(True)
        if 0 <= target < self._chapter_list.count():
            self._chapter_list.setCurrentRow(target)
            item = self._chapter_list.item(target)
            if item is not None:
                self._chapter_list.scrollToItem(item, QAbstractItemView.ScrollHint.EnsureVisible)
        else:
            self._chapter_list.setCurrentRow(-1)
            self._chapter_list.clearSelection()
        self._chapter_list.blockSignals(False)

    def _refresh_chapter_highlight(self, state: str, position: float | None) -> None:
        if not self._chapters:
            return
        if state not in {"playing", "paused"}:
            self._set_active_chapter(-1)
            return
        current: int | None = None
        try:
            raw_index = getattr(self._engine, "chapter_index", None)
        except Exception:
            raw_index = None
        if raw_index is not None:
            try:
                current = int(raw_index)
            except (TypeError, ValueError):
                current = None
        if current is None and position is not None:
            for chapter in self._chapters:
                if chapter.time <= float(position) + 0.05:
                    current = chapter.index
                else:
                    break
        self._set_active_chapter(current)

    def _take_screenshot(self) -> None:
        if self._audio_playlist:
            return
        engine = self._engine
        if engine is None or engine.media_path is None or self._error_message is not None:
            return
        paths = getattr(self._context, "paths", None)
        screenshot_dir: Path | None = None
        if paths is not None:
            screenshot_dir = getattr(paths, "screenshots_dir", None)
            if screenshot_dir is None:
                data_dir = getattr(paths, "data_dir", None)
                if data_dir is not None:
                    screenshot_dir = Path(data_dir) / "screenshots"
        if screenshot_dir is None:
            return
        try:
            saved = Path(engine.save_screenshot(screenshot_dir))
        except Exception:
            logger.exception("Could not save player screenshot")
            self._last_screenshot = None
            self._show_notice(self._t("player.screenshot.failed"), "")
            return
        self._last_screenshot = saved
        self._show_notice(self._t("player.screenshot.saved"), str(saved))
        logger.info("Player screenshot saved to %s", saved)

    def _show_notice(self, text: str, tooltip: str) -> None:
        label = getattr(self, "_screenshot_notice", None)
        if label is None:
            return
        label.setText(text)
        label.setToolTip(tooltip)
        label.setVisible(True)
        timer = getattr(self, "_notice_timer", None)
        if timer is not None:
            timer.start()

    def _hide_notice(self) -> None:
        label = getattr(self, "_screenshot_notice", None)
        if label is None:
            return
        timer = getattr(self, "_notice_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        label.setText("")
        label.setToolTip("")
        label.setVisible(False)

    def _set_playlist_visible(self, visible: bool) -> None:
        self._playlist_visible = bool(visible)
        if hasattr(self, "_side_panel"):
            self._side_panel.setVisible(self._playlist_visible)
        if hasattr(self, "_playlist_button"):
            self._playlist_button.blockSignals(True)
            self._playlist_button.setChecked(self._playlist_visible)
            self._playlist_button.blockSignals(False)

    def _on_playlist_button_toggled(self, checked: bool) -> None:
        if self.isFullScreen():
            self._playlist_button.setChecked(False)
            return
        self._set_playlist_visible(checked)

    def _toggle_fullscreen(self) -> None:
        self._set_fullscreen(not self.isFullScreen())

    def _set_fullscreen(self, enabled: bool) -> None:
        if enabled == self.isFullScreen():
            return
        if enabled:
            self._playlist_before_fullscreen = self._playlist_visible
            self._set_playlist_visible(False)
            self._playlist_button.setEnabled(False)
            self.showFullScreen()
            self._set_icon_button(
                self._fullscreen_button,
                "fullscreen_exit",
                self._t("player.fullscreen_exit"),
            )
            self._controls_panel.show()
            self._controls_hovered = False
            self._control_hide_timer.start()
        else:
            self._control_hide_timer.stop()
            self._controls_hovered = False
            self.showNormal()
            self._playlist_button.setEnabled(True)
            self._set_playlist_visible(self._playlist_before_fullscreen)
            self._controls_panel.show()
            self.unsetCursor()
            self._set_icon_button(
                self._fullscreen_button, "fullscreen", self._t("player.fullscreen")
            )

    def _show_fullscreen_controls(self) -> None:
        if not self.isFullScreen():
            return
        self._controls_panel.show()
        self.unsetCursor()
        if not self._controls_hovered:
            self._control_hide_timer.start()

    def _hide_fullscreen_controls(self) -> None:
        if not self.isFullScreen():
            return
        if self._controls_hovered or self._seeking:
            self._control_hide_timer.start()
            return
        if self._controls_panel.isVisible():
            pointer = self._controls_panel.mapFromGlobal(QCursor.pos())
            if self._controls_panel.rect().contains(pointer):
                self._control_hide_timer.start()
                return
        self._controls_panel.hide()
        self.setCursor(Qt.CursorShape.BlankCursor)


logger = logging.getLogger(__name__)
