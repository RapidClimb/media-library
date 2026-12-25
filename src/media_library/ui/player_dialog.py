"""PotPlayer-style embedded mpv player dialog for one library item.

The window keeps the existing session timing rules (wall clock, pauses count)
while presenting a compact dark layout: video stage, seek bar, transport row,
volume control, a collapsible playlist and a small playback-record footer.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QWidget,
)

from ..media_files import AUDIO_EXTENSIONS, MediaFile
from ..playback.completion import is_completed_position
from ..playback.engine import Chapter, MpvEngine
from ..playback.history import PlaybackSessionTracker
from ..playback.lrc import LyricsTimeline
from ..settings import (
    DEFAULT_REPLAYGAIN_MODE,
    DEFAULT_SUBTITLE_FONT_SIZE,
    DEFAULT_SUBTITLE_OUTLINE,
    REPLAYGAIN_MODES,
    SUBTITLE_FONT_SIZE_RANGE,
    SUBTITLE_OUTLINE_RANGE,
)
from .dialog_base import CenteredDialog
from .endfield_polish import polish_endfield
from .endfield_style import endfield_palette
from .formatting import format_clock, format_local_time
from .player_dialog_build import PlayerDialogBuildMixin
from .player_dialog_common import _clamp_float, _clamp_int
from .player_dialog_extras import PlayerDialogExtrasMixin
from .player_dialog_media import PlayerDialogMediaMixin
from .player_dialog_options import PlayerDialogOptionsMixin
from .player_dialog_playback import PlayerDialogPlaybackMixin

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


class PlayerDialog(
    PlayerDialogBuildMixin,
    PlayerDialogOptionsMixin,
    PlayerDialogPlaybackMixin,
    PlayerDialogMediaMixin,
    PlayerDialogExtrasMixin,
    CenteredDialog,
):
    """Modal embedded player for video/anime/voice items.

    A session begins when a file loads successfully and ends at EOF, when
    another file is selected, when playback is stopped, or when the dialog
    closes. Session time is wall-clock time (pauses count). It is recorded
    against the top-level library item, so files inside a folder accumulate
    onto that item.
    """

    SEEK_STEP_SECONDS = 10.0
    VOLUME_STEP = 5
    FULLSCREEN_HIDE_MS = 2600
    PLAYBACK_SPEEDS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
    AUDIO_PLAY_MODES = ("sequential", "shuffle", "repeat_one")
    LOOP_MIN_DURATION_SECONDS = 0.5
    SUBTITLE_DELAY_STEP = 0.1
    SUBTITLE_DELAY_LIMIT = 30.0
    SUBTITLE_FONT_STEP = 4
    SUBTITLE_OUTLINE_STEP = 0.5
    REPLAYGAIN_ORDER = REPLAYGAIN_MODES
    SLEEP_TIMER_MINUTES = (15, 30, 60, 90)
    VOLUME_SAVE_DELAY_MS = 300
    NOTICE_MS = 3500
    CHAPTER_ROW_HEIGHT = 26
    CHAPTER_LIST_MIN_HEIGHT = 56
    CHAPTER_LIST_MAX_HEIGHT = 132

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        files: Sequence[MediaFile],
        parent: QWidget | None = None,
        *,
        track_activity: bool = True,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._item = item
        self._files = list(files)
        self._t = context.translator.tr
        self._track_activity = bool(track_activity)
        self._history = context.history
        self._positions = (
            getattr(context, "playback_positions", None) if self._track_activity else None
        )
        self._completion = (
            getattr(context, "playback_completion", None) if self._track_activity else None
        )
        self._tracker = (
            PlaybackSessionTracker(self._history, item.id) if self._track_activity else None
        )

        self._engine: MpvEngine | None = None
        self._current_index = -1
        self._error_message: str | None = None
        self._track_duration: float | None = None
        self._state = ""
        self._initial_load_scheduled = False
        self._shut_down = False
        self._last_position_saved_at = 0.0
        self._position_save_interval_seconds = 2.0
        self._loop_a: float | None = None
        self._loop_b: float | None = None
        self._speed_index = self.PLAYBACK_SPEEDS.index(1.0)
        self._seeking = False
        self._playlist_visible = True
        self._playlist_before_fullscreen = True
        self._controls_hovered = False
        self._icon_cache: dict[tuple[str, int, str], object] = {}
        self._audio_playlist = self._is_audio_playlist(item.category, self._files)
        self._play_mode = "sequential" if self._audio_playlist else "off"
        self._shuffle_remaining: list[int] | None = None
        self._shuffle_rng = random.Random()
        self._ended_handled = False
        self._lyrics = LyricsTimeline()
        self._active_lyric_index = -1
        settings = getattr(context, "settings", None)
        self._subtitle_font_size = _clamp_int(
            getattr(settings, "subtitle_font_size", DEFAULT_SUBTITLE_FONT_SIZE),
            *SUBTITLE_FONT_SIZE_RANGE,
            DEFAULT_SUBTITLE_FONT_SIZE,
        )
        self._subtitle_outline = _clamp_float(
            getattr(settings, "subtitle_outline", DEFAULT_SUBTITLE_OUTLINE),
            *SUBTITLE_OUTLINE_RANGE,
            DEFAULT_SUBTITLE_OUTLINE,
        )
        saved_replaygain = getattr(settings, "replaygain_mode", DEFAULT_REPLAYGAIN_MODE)
        self._replaygain_mode = (
            saved_replaygain if saved_replaygain in REPLAYGAIN_MODES else DEFAULT_REPLAYGAIN_MODE
        )
        self._subtitle_delay = 0.0
        self._chapters: tuple[Chapter, ...] = ()
        self._active_chapter_index = -1
        self._sleep_minutes: int | None = None
        self._sleep_deadline: float | None = None
        self._sleep_status_text = ""
        self._last_screenshot: Path | None = None
        self._volume_store = getattr(context, "playback_volumes", None)
        self._current_volume_path: Path | None = None
        self._pending_volume_value: int | None = None

        self.setObjectName("playerDialog")
        self.setWindowTitle(self._t("player.window_title", title=item.effective_title))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setProperty("endfieldTheme", "dark")
        self.setPalette(endfield_palette("dark"))
        self.setMinimumSize(960, 600)
        self.resize(1280, 760)
        self._build_ui()
        polish_endfield(self)
        self._install_shortcuts()

        self._engine = MpvEngine(
            window_id=int(self._surface.winId()),
            extra_options={"volume": 80, "sub_auto": "fuzzy"},
        )
        self._apply_engine_preferences()
        initial_volume = int(max(0, min(100, int(getattr(self._engine, "volume", 80) or 0))))
        self._volume_slider.blockSignals(True)
        self._volume_slider.setValue(initial_volume)
        self._volume_slider.blockSignals(False)
        self._update_volume_button()
        self._surface.installEventFilter(self)
        self._controls_panel.installEventFilter(self)

        self._read_stats_into_labels()
        self._refresh_ui()
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()
        self._control_hide_timer = QTimer(self)
        self._control_hide_timer.setSingleShot(True)
        self._control_hide_timer.setInterval(self.FULLSCREEN_HIDE_MS)
        self._control_hide_timer.timeout.connect(self._hide_fullscreen_controls)
        self._volume_save_timer = QTimer(self)
        self._volume_save_timer.setSingleShot(True)
        self._volume_save_timer.setInterval(self.VOLUME_SAVE_DELAY_MS)
        self._volume_save_timer.timeout.connect(self._flush_volume_memory)
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.setInterval(self.NOTICE_MS)
        self._notice_timer.timeout.connect(self._hide_notice)
        self._center_on_parent(parent)

    @property
    def item_id(self) -> int:
        return self._item.id

    @property
    def current_index(self) -> int:
        return self._current_index

    @property
    def play_mode(self) -> str:
        return self._play_mode

    @staticmethod
    def _is_audio_playlist(category: str, files: Sequence[MediaFile]) -> bool:
        """Audio-only playlists get play modes and LRC lyrics; videos do not."""
        if not files:
            return False
        if category == "voice":
            return True
        return all(
            Path(media.path).suffix.lower().lstrip(".") in AUDIO_EXTENSIONS for media in files
        )

    _FOCUS_OWNED_KEYS: frozenset[Qt.Key] = frozenset(
        {
            Qt.Key.Key_Space,
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_M,
            Qt.Key.Key_S,
            Qt.Key.Key_F,
            Qt.Key.Key_C,
            Qt.Key.Key_BracketLeft,
            Qt.Key.Key_BracketRight,
        }
    )

    def _read_stats_into_labels(self) -> None:
        if not self._track_activity:
            self._total_value.setText(format_clock(0))
            self._last_value.setText(self._t("library.detail.never_played"))
            return
        stats = self._history.stats(self._item.id)
        self._total_value.setText(format_clock(stats.total_seconds))
        last_played = (
            format_local_time(stats.last_played_at)
            if stats.last_played_at
            else self._t("library.detail.never_played")
        )
        self._last_value.setText(last_played)

    def _clear_position(self) -> None:
        if self._positions is None:
            return
        try:
            self._positions.clear(self._item.id)
        except Exception:
            logger.exception("Could not clear playback position for item %s", self._item.id)

    def _mark_completed(self) -> None:
        completion = self._completion
        if completion is None:
            return
        try:
            completion.mark_completed(self._item.id)
        except Exception:
            logger.exception("Could not mark playback item %s as completed", self._item.id)

    def _save_position(self) -> None:
        positions = self._positions
        engine = self._engine
        if (
            positions is None
            or engine is None
            or not 0 <= self._current_index < len(self._files)
            or self._error_message is not None
            or engine.media_path is None
        ):
            return
        duration = engine.duration or self._track_duration
        position = engine.time_pos
        try:
            if engine.ended:
                positions.clear(self._item.id)
                self._mark_completed()
                return
            if position is None or duration is None or duration <= 0:
                positions.clear(self._item.id)
                return
            # Finishing clears the resume point and remembers completion.  One
            # threshold applies to every duration: >= 95% or the engine ended.
            # Short clips therefore never count as finished far below the end.
            if is_completed_position(position, duration):
                positions.clear(self._item.id)
                self._mark_completed()
                return
            positions.save(
                self._item.id,
                self._files[self._current_index].relative_path,
                position,
                duration,
            )
        except Exception:
            logger.exception("Could not persist playback position for item %s", self._item.id)

    def _finish_session(self) -> None:
        """Persist the active session; must not interrupt dialog shutdown on failure."""
        if self._tracker is None or not self._tracker.active:
            return
        try:
            self._tracker.finish()
        except Exception:
            logger.exception("Could not persist playback session for item %s", self._item.id)
        else:
            self._read_stats_into_labels()
        self._save_position()

    def _on_tick(self) -> None:
        engine = self._engine
        if engine is None:
            return
        if self._update_sleep_timer():
            return
        if engine.ended:
            if self._tracker is not None and self._tracker.active:
                self._finish_session()
            if not self._ended_handled:
                self._ended_handled = True
                self._advance_after_end()
        else:
            self._ended_handled = False
        duration = engine.duration
        if duration is not None and duration > 0:
            self._track_duration = duration
        if self._tracker is not None and self._tracker.active:
            self._session_value.setText(format_clock(self._tracker.elapsed()))
            now = time.monotonic()
            if now - self._last_position_saved_at >= self._position_save_interval_seconds:
                self._last_position_saved_at = now
                self._save_position()
        self._refresh_ui()

    def _set_state_badge(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self._state_badge.setText(self._t(f"player.state.{state}"))
        self._state_badge.setProperty("state", state)
        self._state_badge.updateGeometry()
        self._state_badge.update()

    def _refresh_ui(self) -> None:
        engine = self._engine
        if engine is None:
            return
        t = self._t
        if self._error_message is not None:
            state = "error"
        elif self._current_index < 0:
            state = "loading" if self._initial_load_scheduled else "ready"
        elif engine.media_path is None:
            state = "ready"
        elif engine.paused:
            state = "paused"
        elif engine.ended:
            state = "ended"
        elif engine.time_pos is None:
            state = "loading"
        else:
            state = "playing"
        self._set_state_badge(state)
        self._state_badge.setVisible(state in {"loading", "error"})
        self._state_badge.setToolTip(self._error_message or "")
        if state == "playing":
            self._set_icon_button(self._play_button, "pause", t("player.pause"))
        else:
            self._set_icon_button(self._play_button, "play", t("player.play"))

        pos = engine.time_pos
        duration = self._track_duration
        if not self._seeking:
            if state == "ended" and duration is not None:
                self._progress.setValue(1000)
                self._time_label.setText(f"{format_clock(duration)} / {format_clock(duration)}")
                self._progress.set_duration(duration)
            elif state in {"playing", "paused"}:
                if duration is not None and duration > 0:
                    shown = max(0.0, min(pos if pos is not None else 0.0, duration))
                    self._progress.setValue(round(shown / duration * 1000))
                    self._time_label.setText(f"{format_clock(shown)} / {format_clock(duration)}")
                    self._progress.set_duration(duration)
                else:
                    self._progress.setValue(0)
                    self._time_label.setText("--:-- / --:--")
                    self._progress.set_duration(0.0)
            else:
                self._progress.setValue(0)
                self._time_label.setText("--:-- / --:--")
                self._progress.set_duration(0.0)
            self._progress.setEnabled(
                duration is not None and duration > 0 and state in {"playing", "paused"}
            )

        has_current = 0 <= self._current_index < len(self._files)
        scrubbable = has_current and state in {"playing", "paused"}
        self._back_button.setEnabled(scrubbable)
        self._forward_button.setEnabled(scrubbable)
        self._replay_button.setEnabled(has_current)
        self._stop_button.setEnabled(scrubbable)
        previous_ok = has_current and self._current_index > 0
        next_ok = has_current and self._current_index < len(self._files) - 1
        self._prev_button.setEnabled(previous_ok)
        self._next_button.setEnabled(next_ok)
        self._screenshot_button.setEnabled(scrubbable)
        self._sync_lyrics(state, pos if state in {"playing", "paused"} else None)
        self._refresh_chapter_highlight(state, pos if state in {"playing", "paused"} else None)

    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._flush_volume_memory()
        if hasattr(self, "_timer"):
            self._timer.stop()
        if hasattr(self, "_control_hide_timer"):
            self._control_hide_timer.stop()
        if hasattr(self, "_volume_save_timer"):
            self._volume_save_timer.stop()
        if hasattr(self, "_notice_timer"):
            self._notice_timer.stop()
        if self._tracker is not None and self._tracker.active:
            self._finish_session()
        engine, self._engine = self._engine, None
        if engine is not None:
            try:
                engine.close()
            except Exception:
                logger.exception("Error while closing embedded player")

    def done(self, result: int) -> None:
        self._shutdown()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._shutdown()
        super().closeEvent(event)
