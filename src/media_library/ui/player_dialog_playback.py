"""Behavioural mixin extracted from PlayerDialog (player_dialog.py)."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut, QShowEvent

from ..media_files import MediaFile
from ..playback.engine import MpvEngine
from ..playback.positions import is_resumable
from ..playback.runtime import PlaybackError
from .dialog_base import CenteredDialog
from .formatting import format_clock


class PlayerDialogPlaybackMixin(CenteredDialog):
    """Methods of PlayerDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        AUDIO_PLAY_MODES: tuple
        SEEK_STEP_SECONDS: float
        SUBTITLE_DELAY_STEP: float
        VOLUME_STEP: int
        _FOCUS_OWNED_KEYS: frozenset[Qt.Key]
        _apply_volume_for: Any
        _audio_combo: Any
        _audio_playlist: Any
        _cancel_sleep_timer: Any
        _change_volume: Any
        _chapter_list: Any
        _clear_chapters: Any
        _clear_position: Any
        _clear_sleep_fired_notice: Any
        _control_hide_timer: Any
        _controls_hovered: Any
        _controls_panel: Any
        _current_index: Any
        _current_volume_path: Path | None
        _ended_handled: Any
        _engine: MpvEngine | None
        _error_message: str | None
        _files: Any
        _finish_session: Any
        _flush_volume_memory: Any
        _initial_load_scheduled: Any
        _item: Any
        _last_position_saved_at: Any
        _load_chapters: Any
        _load_lyrics_for: Any
        _now_meta_label: Any
        _now_title_label: Any
        _nudge_subtitle_delay: Any
        _play_mode: Any
        _positions: Any
        _read_stats_into_labels: Any
        _refresh_track_controls: Any
        _refresh_ui: Any
        _reset_ab_loop: Any
        _reset_shuffle_plan: Any
        _seeking: Any
        _session_value: Any
        _set_fullscreen: Any
        _set_lyrics: Any
        _set_subtitle_delay: Any
        _shortcuts: Any
        _show_fullscreen_controls: Any
        _shuffle_remaining: list[int] | None
        _shut_down: Any
        _subtitle_combo: Any
        _surface: Any
        _t: Any
        _take_screenshot: Any
        _time_label: Any
        _toggle_fullscreen: Any
        _toggle_mute: Any
        _track_duration: float | None
        _track_list: Any
        _tracker: Any
        close: Any
        focusWidget: Any
        isFullScreen: Any

    def _install_shortcuts(self) -> None:
        bindings = [
            ("Space", self._toggle_playback),
            ("Left", lambda: self._seek_relative(-self.SEEK_STEP_SECONDS)),
            ("Right", lambda: self._seek_relative(self.SEEK_STEP_SECONDS)),
            ("Up", lambda: self._change_volume(self.VOLUME_STEP)),
            ("Down", lambda: self._change_volume(-self.VOLUME_STEP)),
            ("M", self._toggle_mute),
            ("S", self._stop_playback),
            ("F", self._toggle_fullscreen),
            ("C", self._take_screenshot),
            ("[", lambda: self._nudge_subtitle_delay(-self.SUBTITLE_DELAY_STEP)),
            ("]", lambda: self._nudge_subtitle_delay(self.SUBTITLE_DELAY_STEP)),
            ("Esc", self._on_escape),
        ]
        self._shortcuts: list[QShortcut] = []
        for sequence, callback in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def _on_escape(self) -> None:
        if self.isFullScreen():
            self._set_fullscreen(False)
        else:
            self.close()

    def event(self, event) -> bool:  # noqa: ANN001, N802 - Qt override
        # Window shortcuts fire before the focused widget sees the key. Accept
        # ShortcutOverride for the interactive controls so arrows/space/letter
        # search navigate the track/audio/subtitle/chapter lists instead of
        # seeking, muting or closing over them.
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in self._FOCUS_OWNED_KEYS:
            focus = self.focusWidget()
            if focus in (
                self._audio_combo,
                self._subtitle_combo,
                self._track_list,
                self._chapter_list,
            ):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        ):
            super().keyPressEvent(event)
            return
        key = event.key()
        if key == Qt.Key.Key_Space:
            self._toggle_playback()
        elif key == Qt.Key.Key_Left:
            self._seek_relative(-self.SEEK_STEP_SECONDS)
        elif key == Qt.Key.Key_Right:
            self._seek_relative(self.SEEK_STEP_SECONDS)
        elif key == Qt.Key.Key_Up:
            self._change_volume(self.VOLUME_STEP)
        elif key == Qt.Key.Key_Down:
            self._change_volume(-self.VOLUME_STEP)
        elif key == Qt.Key.Key_M:
            self._toggle_mute()
        elif key == Qt.Key.Key_S:
            self._stop_playback()
        elif key == Qt.Key.Key_F:
            self._toggle_fullscreen()
        elif key == Qt.Key.Key_C:
            self._take_screenshot()
        elif key == Qt.Key.Key_BracketLeft:
            self._nudge_subtitle_delay(-self.SUBTITLE_DELAY_STEP)
        elif key == Qt.Key.Key_BracketRight:
            self._nudge_subtitle_delay(self.SUBTITLE_DELAY_STEP)
        elif key == Qt.Key.Key_Escape:
            self._on_escape()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        event_type = event.type()
        if watched is self._surface:
            if (
                event_type == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton
            ):
                self._toggle_fullscreen()
                return True
            if event_type == QEvent.Type.MouseMove and self.isFullScreen():
                self._show_fullscreen_controls()
        elif watched is self._controls_panel and self.isFullScreen():
            if event_type in (QEvent.Type.Enter, QEvent.Type.MouseMove):
                self._controls_hovered = True
                self._show_fullscreen_controls()
                self._control_hide_timer.stop()
            elif event_type == QEvent.Type.Leave:
                self._controls_hovered = False
                self._show_fullscreen_controls()
        return super().eventFilter(watched, event)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if not self._initial_load_scheduled and self._files:
            self._initial_load_scheduled = True
            QTimer.singleShot(120, self._load_initial_track)

    def _load_initial_track(self) -> None:
        if self._current_index < 0 and not self._shut_down:
            self._play_track(self._initial_track_index())

    def _initial_track_index(self) -> int:
        if self._positions is None or not self._files:
            return 0
        try:
            saved = self._positions.get(self._item.id)
        except Exception:
            logger.exception("Could not read playback position for item %s", self._item.id)
            return 0
        if saved is not None:
            for index, media in enumerate(self._files):
                if media.relative_path == saved.media_relative_path:
                    return index
        return 0

    def _update_now_playing(self, index: int) -> None:
        """Mirror the loaded track into the side-rail now-playing block."""
        if not 0 <= index < len(self._files):
            self._now_title_label.setText(self._item.effective_title)
            self._now_meta_label.setText(self._t("player.now_idle"))
            return
        media = self._files[index]
        kind = media.path.suffix.lstrip(".").upper() or "MEDIA"
        self._now_title_label.setText(self._item.effective_title)
        self._now_meta_label.setText(
            self._t(
                "player.now_meta",
                index=f"{index + 1:03d}",
                count=f"{len(self._files):02d}",
                kind=kind,
            )
        )
        self._now_title_label.setToolTip(media.relative_path)

    def _set_track_row(self, index: int) -> None:
        self._track_list.blockSignals(True)
        self._track_list.setCurrentRow(index)
        self._track_list.blockSignals(False)

    def _on_track_row_changed(self, row: int) -> None:
        if row < 0 or row == self._current_index:
            return
        self._play_track(row)

    def _play_track(self, index: int, *, allow_resume: bool = True) -> None:
        if self._engine is None or not 0 <= index < len(self._files):
            return
        self._flush_volume_memory()
        self._current_volume_path = None
        if self._tracker is not None and self._tracker.active:
            self._finish_session()
        self._error_message = None
        self._track_duration = None
        self._seeking = False
        self._ended_handled = False
        self._current_index = index
        self._set_track_row(index)
        self._update_now_playing(index)
        if self._play_mode == "shuffle":
            if self._shuffle_remaining is None:
                self._reset_shuffle_plan(exclude=index)
            elif index in self._shuffle_remaining:
                self._shuffle_remaining.remove(index)
        media = self._files[index]
        self._set_lyrics(())  # never leave the previous track's lyrics behind
        try:
            self._engine.load(media.path, timeout=10.0)
        except Exception as exc:
            logger.exception("Player could not load %s", media.path)
            self._error_message = str(exc)
            self._ended_handled = True
            self._clear_chapters()
            self._refresh_ui()
            return
        self._reset_ab_loop()
        self._apply_volume_for(media.path)
        self._set_subtitle_delay(0.0)
        self._load_chapters()
        self._clear_sleep_fired_notice()
        self._load_lyrics_for(media.path)
        if self._tracker is not None:
            self._tracker.start()
        self._session_value.setText("00:00")
        loaded_duration = self._engine.duration
        if loaded_duration is not None and loaded_duration > 0:
            self._track_duration = loaded_duration
        self._resume_loaded_track(
            media,
            loaded_duration or self._track_duration,
            allow_resume=allow_resume,
        )
        self._refresh_track_controls()
        self._read_stats_into_labels()
        self._refresh_ui()

    def _resume_loaded_track(
        self,
        media: MediaFile,
        duration: float | None,
        *,
        allow_resume: bool,
    ) -> None:
        if self._positions is None:
            return
        if not allow_resume:
            self._clear_position()
            return
        try:
            saved = self._positions.get(self._item.id)
        except Exception:
            logger.exception("Could not read playback position for item %s", self._item.id)
            return
        if saved is None or saved.media_relative_path != media.relative_path:
            return
        effective_duration = duration if duration and duration > 0 else saved.duration_seconds
        if not is_resumable(saved.position_seconds, effective_duration):
            return
        if self._engine is None:
            return
        try:
            self._engine.seek(saved.position_seconds)
            self._last_position_saved_at = time.monotonic()
            logger.info(
                "Resuming item %s at %.1fs of %.1fs",
                self._item.id,
                saved.position_seconds,
                effective_duration,
            )
        except Exception:
            logger.exception("Could not resume playback position for item %s", self._item.id)

    def _toggle_playback(self) -> None:
        engine = self._engine
        if engine is None:
            return
        needs_reload = (
            self._error_message is not None
            or self._current_index < 0
            or engine.media_path is None
            or engine.ended
            or engine.time_pos is None
        )
        if needs_reload:
            self._play_track(
                self._current_index if self._current_index >= 0 else 0,
                allow_resume=False,
            )
            return
        try:
            engine.toggle_pause()
        except PlaybackError as exc:
            logger.exception("Could not toggle pause")
            self._error_message = str(exc)
        self._refresh_ui()

    def _stop_playback(self) -> None:
        engine = self._engine
        if engine is None or engine.media_path is None or self._current_index < 0:
            return
        self._flush_volume_memory()
        if self._tracker is not None and self._tracker.active:
            self._finish_session()
        try:
            engine.stop()
        except PlaybackError as exc:
            logger.exception("Could not stop playback")
            self._error_message = str(exc)
        self._seeking = False
        self._track_duration = None
        self._session_value.setText("00:00")
        self._reset_ab_loop()
        self._clear_chapters()
        self._cancel_sleep_timer()
        self._audio_combo.clear()
        self._audio_combo.setEnabled(False)
        self._subtitle_combo.clear()
        self._subtitle_combo.setEnabled(False)
        self._refresh_ui()

    def _seek_relative(self, delta_seconds: float) -> None:
        engine = self._engine
        if engine is None or self._error_message is not None or self._current_index < 0:
            return
        if engine.media_path is None:
            return
        if engine.ended:
            self._play_track(self._current_index, allow_resume=False)
            return
        try:
            engine.seek_relative(delta_seconds)
        except PlaybackError as exc:
            logger.exception("Could not seek")
            self._error_message = str(exc)
        self._refresh_ui()

    def _seek_to(self, seconds: float) -> None:
        engine = self._engine
        if engine is None or self._error_message is not None or self._current_index < 0:
            return
        if engine.media_path is None:
            return
        try:
            engine.seek(seconds)
        except PlaybackError as exc:
            logger.exception("Could not seek")
            self._error_message = str(exc)
        self._refresh_ui()

    def _on_seek_preview(self, seconds: float) -> None:
        duration = self._track_duration
        if duration is None or duration <= 0:
            return
        self._seeking = True
        preview = max(0.0, min(float(seconds), duration))
        self._time_label.setText(f"{format_clock(preview)} / {format_clock(duration)}")

    def _on_seek_committed(self, seconds: float) -> None:
        self._seeking = False
        self._seek_to(seconds)

    def _replay(self) -> None:
        if self._current_index >= 0:
            self._play_track(self._current_index, allow_resume=False)

    def _advance_after_end(self) -> None:
        """Auto-advance after a natural EOF according to the audio play mode.

        ``off`` (video/anime) keeps the previous behaviour. Sequential stops
        after the last file instead of wrapping. Shuffle walks a shuffled plan
        without repeats and stops once every file has been played. Repeat-one
        reloads the current file. An active A-B loop keeps libmpv inside the
        current file, so a natural EOF never advances while that loop runs.
        """
        if not self._audio_playlist or self._play_mode not in self.AUDIO_PLAY_MODES:
            return
        if self._error_message is not None:
            return
        if not 0 <= self._current_index < len(self._files):
            return
        if self._play_mode == "repeat_one":
            self._play_track(self._current_index, allow_resume=False)
            return
        if self._play_mode == "shuffle":
            if self._shuffle_remaining is None:
                self._reset_shuffle_plan(exclude=self._current_index)
            while self._shuffle_remaining:
                target = self._shuffle_remaining.pop(0)
                if 0 <= target < len(self._files) and target != self._current_index:
                    self._play_track(target)
                    return
            return
        target = self._current_index + 1
        if target < len(self._files):
            self._play_track(target)

    def _play_adjacent(self, delta: int) -> None:
        if self._current_index < 0:
            return
        target = self._current_index + delta
        if 0 <= target < len(self._files):
            self._play_track(target)


logger = logging.getLogger(__name__)
