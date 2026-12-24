"""PotPlayer-style embedded mpv player dialog for one library item.

The window keeps the existing session timing rules (wall clock, pauses count)
while presenting a compact dark layout: video stage, seek bar, transport row,
volume control, a collapsible playlist and a small playback-record footer.
"""

from __future__ import annotations

import logging
import math
import random
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QCursor, QKeyEvent, QKeySequence, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..media_files import AUDIO_EXTENSIONS, MediaFile
from ..playback.completion import is_completed_position
from ..playback.engine import Chapter, MpvEngine
from ..playback.history import PlaybackSessionTracker
from ..playback.lrc import LyricsTimeline, find_lrc_file, read_lrc
from ..playback.positions import is_resumable
from ..playback.runtime import PlaybackError
from ..playback.volumes import DEFAULT_VOLUME
from ..settings import (
    DEFAULT_REPLAYGAIN_MODE,
    DEFAULT_SUBTITLE_FONT_SIZE,
    DEFAULT_SUBTITLE_OUTLINE,
    REPLAYGAIN_MODES,
    SUBTITLE_FONT_SIZE_RANGE,
    SUBTITLE_OUTLINE_RANGE,
)
from .dialog_base import CenteredDialog
from .endfield import token_color
from .endfield_polish import polish_endfield
from .endfield_style import endfield_palette
from .endfield_widgets import BadgeLabel, VideoSurface
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ThemedFrame as QFrame
from .formatting import format_clock, format_local_time
from .player_widgets import SeekBar, make_player_icon

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


def _clamp_int(value: object, low: int, high: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(low, min(high, value))


def _clamp_float(value: object, low: float, high: float, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    if not math.isfinite(number):
        return default
    return max(low, min(high, number))


class PlayerDialog(CenteredDialog):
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

    # ------------------------------------------------------------------ UI construction
    def _icon(self, name: str, size: int, color: str):
        key = (name, size, color)
        icon = self._icon_cache.get(key)
        if icon is None:
            icon = make_player_icon(name, size, color)
            self._icon_cache[key] = icon
        return icon

    def _set_icon_button(self, button: QToolButton, icon_name: str, label: str) -> None:
        primary = button.objectName() == "playPauseButton"
        size = 26 if primary else 20
        color = token_color("ink", "dark") if primary else token_color("ink2", "dark")
        button.setIcon(self._icon(icon_name, size, color))
        button.setText(label)
        button.setToolTip(label)
        button.setAccessibleName(label)

    def _icon_button(
        self,
        parent: QWidget,
        icon_name: str,
        label: str,
        slot=None,
        *,
        primary: bool = False,
    ) -> QToolButton:
        button = QToolButton(parent)
        button.setObjectName("playPauseButton" if primary else "mediaButton")
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIconSize(QSize(26, 26) if primary else QSize(20, 20))
        button.setFixedSize(QSize(38, 34) if primary else QSize(30, 28))
        self._set_icon_button(button, icon_name, label)
        if slot is not None:
            button.clicked.connect(slot)
        return button

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        root = QWidget(self)
        root.setObjectName("playerRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        stage = QWidget(root)
        stage.setObjectName("playerStage")
        stage.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(0)

        self._surface = VideoSurface(stage)
        self._surface.setObjectName("videoSurface")
        self._surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self._surface.setMinimumSize(640, 360)
        self._surface.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._surface.setMouseTracking(True)
        stage_layout.addWidget(self._surface, 1)
        stage_layout.addWidget(self._build_controls(stage))

        layout.addWidget(stage, 1)
        self._side_panel = self._build_playlist_panel(root)
        layout.addWidget(self._side_panel)

    def _build_controls(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("playerControls")
        panel.setMouseTracking(True)
        self._controls_panel = panel
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(0)

        self._progress = SeekBar(panel)
        self._progress.previewChanged.connect(self._on_seek_preview)
        self._progress.seekCommitted.connect(self._on_seek_committed)
        layout.addWidget(self._progress)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self._play_button = self._icon_button(
            panel, "play", t("player.play"), self._toggle_playback, primary=True
        )
        self._stop_button = self._icon_button(panel, "stop", t("player.stop"), self._stop_playback)
        self._prev_button = self._icon_button(
            panel, "previous", t("player.prev"), lambda: self._play_adjacent(-1)
        )
        self._next_button = self._icon_button(
            panel, "next", t("player.next"), lambda: self._play_adjacent(1)
        )
        row.addWidget(self._play_button)
        row.addWidget(self._stop_button)
        row.addWidget(self._prev_button)
        row.addWidget(self._next_button)
        row.addSpacing(8)
        self._back_button = self._icon_button(
            panel,
            "back10",
            t("player.back"),
            lambda: self._seek_relative(-self.SEEK_STEP_SECONDS),
        )
        self._forward_button = self._icon_button(
            panel,
            "forward10",
            t("player.forward"),
            lambda: self._seek_relative(self.SEEK_STEP_SECONDS),
        )
        self._replay_button = self._icon_button(panel, "replay", t("player.replay"), self._replay)
        row.addWidget(self._back_button)
        row.addWidget(self._forward_button)
        row.addWidget(self._replay_button)
        self._screenshot_button = self._icon_button(
            panel, "camera", t("player.screenshot"), self._take_screenshot
        )
        self._screenshot_button.setVisible(not self._audio_playlist)
        row.addWidget(self._screenshot_button)
        row.addStretch(1)

        self._state_badge = BadgeLabel(t("player.state.ready"), panel)
        self._state_badge.setObjectName("stateBadge")
        self._state_badge.setProperty("state", "ready")
        self._state_badge.setVisible(False)
        row.addWidget(self._state_badge)
        self._time_label = QLabel("--:-- / --:--", panel)
        self._time_label.setObjectName("timeLabel")
        row.addWidget(self._time_label)
        row.addSpacing(8)
        self._screenshot_notice = QLabel("", panel)
        self._screenshot_notice.setObjectName("playerNotice")
        self._screenshot_notice.setVisible(False)
        row.addWidget(self._screenshot_notice)
        row.addStretch(1)

        self._mute_button = self._icon_button(panel, "volume", t("player.mute"), self._toggle_mute)
        row.addWidget(self._mute_button)
        self._volume_slider = QSlider(Qt.Orientation.Horizontal, panel)
        self._volume_slider.setObjectName("volumeSlider")
        self._volume_slider.setRange(0, 100)
        self._volume_slider.setValue(80)
        self._volume_slider.setFixedWidth(108)
        self._volume_slider.setFixedHeight(22)
        self._volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._volume_slider.setToolTip(t("player.volume"))
        self._volume_slider.valueChanged.connect(self._on_volume_changed)
        row.addWidget(self._volume_slider)
        row.addSpacing(8)

        self._playlist_button = self._icon_button(panel, "playlist", t("player.playlist"), None)
        self._playlist_button.setCheckable(True)
        self._playlist_button.setChecked(True)
        self._playlist_button.clicked.connect(self._on_playlist_button_toggled)
        row.addWidget(self._playlist_button)
        self._fullscreen_button = self._icon_button(
            panel, "fullscreen", t("player.fullscreen"), self._toggle_fullscreen
        )
        row.addWidget(self._fullscreen_button)
        layout.addLayout(row)
        return panel

    def _build_playlist_panel(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("playlistPanel")
        panel.setFixedWidth(310)
        outer_layout = QVBoxLayout(panel)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # Now-playing block: the fixed anchor of the side rail.  Without it
        # the rail opened straight on the playlist heading and the user had
        # to scan the list to know what was actually loaded.
        now_block = QFrame(panel)
        now_block.setObjectName("nowPlayingBlock")
        now_layout = QVBoxLayout(now_block)
        now_layout.setContentsMargins(16, 12, 16, 12)
        now_layout.setSpacing(4)
        now_eyebrow = QLabel(t("player.now_playing"), now_block)
        now_eyebrow.setObjectName("eyebrow")
        now_layout.addWidget(now_eyebrow)
        self._now_title_label = QLabel(self._item.effective_title, now_block)
        self._now_title_label.setObjectName("playerHeaderTitle")
        self._now_title_label.setWordWrap(True)
        now_layout.addWidget(self._now_title_label)
        self._now_meta_label = QLabel(t("player.now_idle"), now_block)
        self._now_meta_label.setObjectName("playerNowMeta")
        now_layout.addWidget(self._now_meta_label)
        outer_layout.addWidget(now_block)

        # The rest of the rail scrolls vertically so the chapters, subtitle
        # controls, loudness, sleep timer and record footer stay reachable at
        # the minimum window height and at high-DPI text sizes.
        scroll = QScrollArea(panel)
        self._side_scroll = scroll
        scroll.setObjectName("playerSideScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QWidget()
        content.setObjectName("playerSideContent")
        self._side_content = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        scroll.setWidget(content)
        outer_layout.addWidget(scroll, 1)

        header = QVBoxLayout()
        header.setContentsMargins(16, 12, 16, 8)
        header.setSpacing(4)
        heading = QLabel(t("player.playlist"), content)
        heading.setObjectName("playlistTitle")
        header.addWidget(heading)
        count = len(self._files)
        context_key = "player.context_one" if count == 1 else "player.context_many"
        context = QLabel(
            t(context_key, category=t(f"nav.{self._item.category}"), count=count),
            content,
        )
        context.setObjectName("playlistContext")
        header.addWidget(context)
        layout.addLayout(header)

        self._track_list = QListWidget(content)
        self._track_list.setObjectName("trackList")
        self._track_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._track_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._track_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._track_list.setMinimumHeight(112)
        self._track_list.blockSignals(True)
        for media in self._files:
            item = QListWidgetItem(media.relative_path)
            item.setToolTip(str(media.path))
            self._track_list.addItem(item)
        self._track_list.blockSignals(False)
        self._track_list.currentRowChanged.connect(self._on_track_row_changed)
        layout.addWidget(self._track_list, 1)

        self._chapters_panel = self._build_chapters_panel(content)
        self._chapters_panel.setVisible(False)
        layout.addWidget(self._chapters_panel)

        self._side_layout = layout
        self._lyrics_panel = self._build_lyrics_panel(content)
        layout.addWidget(self._lyrics_panel, 1)
        layout.setStretchFactor(self._lyrics_panel, 0)
        layout.addWidget(self._build_playback_options(content))

        footer = QFrame(content)
        footer.setObjectName("playlistFooter")
        footer.setToolTip(t("player.hint"))
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(16, 12, 16, 12)
        footer_layout.setSpacing(8)
        record_heading = QLabel(t("player.record.heading"), footer)
        record_heading.setObjectName("footerHeading")
        footer_layout.addWidget(record_heading)
        self._session_value = self._add_stat_row(footer, footer_layout, "player.session.current")
        self._total_value = self._add_stat_row(footer, footer_layout, "player.session.total")
        self._last_value = self._add_stat_row(footer, footer_layout, "player.session.last")
        layout.addWidget(footer)
        return panel

    def _build_chapters_panel(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("chaptersPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(8)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        eyebrow = QLabel(t("player.chapters"), panel)
        eyebrow.setObjectName("eyebrow")
        header.addWidget(eyebrow)
        header.addStretch(1)
        self._chapter_count_label = QLabel("", panel)
        self._chapter_count_label.setObjectName("playlistContext")
        header.addWidget(self._chapter_count_label)
        layout.addLayout(header)
        self._chapter_list = QListWidget(panel)
        self._chapter_list.setObjectName("chapterList")
        self._chapter_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._chapter_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._chapter_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._chapter_list.setMinimumHeight(self.CHAPTER_LIST_MIN_HEIGHT)
        self._chapter_list.setMaximumHeight(self.CHAPTER_LIST_MAX_HEIGHT)
        self._chapter_list.itemClicked.connect(self._on_chapter_clicked)
        layout.addWidget(self._chapter_list)
        return panel

    def _build_lyrics_panel(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("lyricsPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(8)
        heading = QLabel(t("player.lyrics.heading"), panel)
        heading.setObjectName("footerHeading")
        layout.addWidget(heading)
        self._lyrics_empty = QLabel(t("player.lyrics.empty"), panel)
        self._lyrics_empty.setObjectName("playlistContext")
        self._lyrics_empty.setWordWrap(True)
        self._lyrics_empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._lyrics_empty)
        self._lyrics_list = QListWidget(panel)
        self._lyrics_list.setObjectName("lyricsList")
        self._lyrics_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._lyrics_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._lyrics_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._lyrics_list.setWordWrap(True)
        self._lyrics_list.setMinimumHeight(72)
        self._lyrics_list.itemClicked.connect(self._on_lyric_clicked)
        layout.addWidget(self._lyrics_list, 1)
        self._lyrics_list.hide()
        panel.setVisible(self._audio_playlist)
        return panel

    def _mini_button(
        self,
        parent: QWidget,
        text: str,
        tooltip: str,
        slot,
        width: int,
        *,
        fit_text: bool = False,
    ) -> QPushButton:
        button = QPushButton(text, parent)
        button.setObjectName("miniButton")
        # Text-labeled mini buttons never shrink below their own sizeHint:
        # ChamferButton paints mini labels at 13px, and its sizeHint reserves
        # text width + 34px (min 58), which leaves ample room for 13px labels.
        fixed_width = max(width, button.sizeHint().width()) if fit_text else width
        button.setFixedSize(fixed_width, 28)
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.clicked.connect(slot)
        return button

    def _build_subtitle_adjust(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("subtitleAdjust")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)

        def caption(text: str) -> QLabel:
            label = QLabel(text, panel)
            label.setObjectName("optionLabel")
            return label

        def value_label() -> QLabel:
            label = QLabel("", panel)
            label.setObjectName("playerOptionValue")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setFixedWidth(56)
            return label

        grid.addWidget(caption(t("player.subtitle.size")), 0, 0)
        self._subtitle_size_down = self._mini_button(
            panel,
            "−",
            t("player.subtitle.size_down"),
            lambda: self._adjust_subtitle_size(-self.SUBTITLE_FONT_STEP),
            32,
        )
        self._subtitle_size_value = value_label()
        self._subtitle_size_up = self._mini_button(
            panel,
            "+",
            t("player.subtitle.size_up"),
            lambda: self._adjust_subtitle_size(self.SUBTITLE_FONT_STEP),
            32,
        )
        grid.addWidget(self._subtitle_size_down, 0, 1)
        grid.addWidget(self._subtitle_size_value, 0, 2)
        grid.addWidget(self._subtitle_size_up, 0, 3)

        grid.addWidget(caption(t("player.subtitle.outline")), 1, 0)
        self._subtitle_outline_down = self._mini_button(
            panel,
            "−",
            t("player.subtitle.outline_down"),
            lambda: self._adjust_subtitle_outline(-self.SUBTITLE_OUTLINE_STEP),
            32,
        )
        self._subtitle_outline_value = value_label()
        self._subtitle_outline_up = self._mini_button(
            panel,
            "+",
            t("player.subtitle.outline_up"),
            lambda: self._adjust_subtitle_outline(self.SUBTITLE_OUTLINE_STEP),
            32,
        )
        grid.addWidget(self._subtitle_outline_down, 1, 1)
        grid.addWidget(self._subtitle_outline_value, 1, 2)
        grid.addWidget(self._subtitle_outline_up, 1, 3)

        grid.addWidget(caption(t("player.subtitle.delay")), 2, 0)
        self._subtitle_delay_back = self._mini_button(
            panel,
            "−0.1",
            t("player.subtitle.delay_back"),
            lambda: self._nudge_subtitle_delay(-self.SUBTITLE_DELAY_STEP),
            48,
        )
        self._subtitle_delay_value = value_label()
        self._subtitle_delay_forward = self._mini_button(
            panel,
            "+0.1",
            t("player.subtitle.delay_forward"),
            lambda: self._nudge_subtitle_delay(self.SUBTITLE_DELAY_STEP),
            48,
        )
        self._subtitle_delay_reset = self._mini_button(
            panel,
            t("player.subtitle.delay_reset"),
            t("player.subtitle.delay_reset_tip"),
            self._reset_subtitle_delay,
            46,
            fit_text=True,
        )
        grid.addWidget(self._subtitle_delay_back, 2, 1)
        grid.addWidget(self._subtitle_delay_value, 2, 2)
        grid.addWidget(self._subtitle_delay_forward, 2, 3)
        # Put the text reset button on its own row spanning cols 1-3 so it gets
        # its full sizeHint width without widening the delay column minima.
        grid.addWidget(self._subtitle_delay_reset, 3, 1, 1, 3, Qt.AlignmentFlag.AlignRight)
        grid.setColumnStretch(5, 1)
        layout.addLayout(grid)
        self._subtitle_value_labels = (
            self._subtitle_size_value,
            self._subtitle_outline_value,
            self._subtitle_delay_value,
        )
        self._update_subtitle_values()
        panel.setVisible(not self._audio_playlist)
        return panel

    def _build_playback_options(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("playbackOptions")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 8, 16, 12)
        layout.setSpacing(8)
        heading = QLabel(t("player.options"), panel)
        heading.setObjectName("footerHeading")
        layout.addWidget(heading)

        tracks_row = QHBoxLayout()
        tracks_row.setSpacing(8)
        self._audio_label = QLabel(t("player.audio_track"), panel)
        self._audio_label.setObjectName("optionLabel")
        self._audio_combo = QComboBox(panel)
        self._audio_combo.setObjectName("playerCombo")
        self._audio_combo.currentIndexChanged.connect(self._on_audio_track_changed)
        tracks_row.addWidget(self._audio_label)
        tracks_row.addWidget(self._audio_combo, 1)
        layout.addLayout(tracks_row)

        subs_row = QHBoxLayout()
        subs_row.setSpacing(8)
        self._subtitle_label = QLabel(t("player.subtitle_track"), panel)
        self._subtitle_label.setObjectName("optionLabel")
        self._subtitle_combo = QComboBox(panel)
        self._subtitle_combo.setObjectName("playerCombo")
        self._subtitle_combo.currentIndexChanged.connect(self._on_subtitle_track_changed)
        subs_row.addWidget(self._subtitle_label)
        subs_row.addWidget(self._subtitle_combo, 1)
        layout.addLayout(subs_row)

        self._subtitle_adjust_panel = self._build_subtitle_adjust(panel)
        layout.addWidget(self._subtitle_adjust_panel)

        speed_row = QHBoxLayout()
        speed_row.setSpacing(8)
        self._speed_label = QLabel(t("player.speed"), panel)
        self._speed_label.setObjectName("optionLabel")
        self._speed_button = QPushButton(t("player.speed_button", speed="1"), panel)
        self._speed_button.setObjectName("playerOptionButton")
        self._speed_button.clicked.connect(self._cycle_speed)
        speed_row.addWidget(self._speed_label)
        speed_row.addWidget(self._speed_button)
        speed_row.addStretch(1)
        layout.addLayout(speed_row)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self._mode_label = QLabel(t("player.play_mode"), panel)
        self._mode_label.setObjectName("optionLabel")
        self._play_mode_button = QPushButton(t("player.mode.sequential"), panel)
        self._play_mode_button.setObjectName("playerOptionButton")
        self._play_mode_button.clicked.connect(self._cycle_play_mode)
        mode_row.addWidget(self._mode_label)
        mode_row.addWidget(self._play_mode_button)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)
        self._mode_label.setVisible(self._audio_playlist)
        self._play_mode_button.setVisible(self._audio_playlist)
        self._refresh_play_mode_button()

        replaygain_row = QHBoxLayout()
        replaygain_row.setSpacing(8)
        self._replaygain_label = QLabel(t("player.replaygain"), panel)
        self._replaygain_label.setObjectName("optionLabel")
        self._replaygain_button = QPushButton("", panel)
        self._replaygain_button.setObjectName("playerOptionButton")
        self._replaygain_button.clicked.connect(self._cycle_replaygain)
        replaygain_row.addWidget(self._replaygain_label)
        replaygain_row.addWidget(self._replaygain_button)
        replaygain_row.addStretch(1)
        layout.addLayout(replaygain_row)
        self._refresh_replaygain_button()

        sleep_row = QHBoxLayout()
        sleep_row.setSpacing(8)
        self._sleep_label = QLabel(t("player.sleep"), panel)
        self._sleep_label.setObjectName("optionLabel")
        self._sleep_button = QPushButton("", panel)
        self._sleep_button.setObjectName("playerOptionButton")
        self._sleep_button.clicked.connect(self._cycle_sleep_timer)
        sleep_row.addWidget(self._sleep_label)
        sleep_row.addWidget(self._sleep_button)
        sleep_row.addStretch(1)
        layout.addLayout(sleep_row)
        self._sleep_status_label = QLabel("", panel)
        self._sleep_status_label.setObjectName("abLoopLabel")
        self._sleep_status_label.setWordWrap(True)
        self._sleep_status_label.setVisible(False)
        layout.addWidget(self._sleep_status_label)
        self._sleep_label.setVisible(self._audio_playlist)
        self._sleep_button.setVisible(self._audio_playlist)
        self._refresh_sleep_button()

        self._loop_label = QLabel(t("player.ab_loop"), panel)
        self._loop_label.setObjectName("optionLabel")
        self._loop_a_button = QPushButton(t("player.ab_a"), panel)
        self._loop_a_button.setObjectName("playerOptionButton")
        self._loop_a_button.clicked.connect(lambda: self._mark_loop_point("a"))
        self._loop_b_button = QPushButton(t("player.ab_b"), panel)
        self._loop_b_button.setObjectName("playerOptionButton")
        self._loop_b_button.clicked.connect(lambda: self._mark_loop_point("b"))
        self._loop_clear_button = QPushButton(t("player.ab_clear"), panel)
        self._loop_clear_button.setObjectName("playerOptionButton")
        self._loop_clear_button.clicked.connect(self._clear_ab_loop)
        loop_header = QHBoxLayout()
        loop_header.setSpacing(8)
        loop_header.addWidget(self._loop_label)
        loop_header.addStretch(1)
        layout.addLayout(loop_header)
        loop_row = QHBoxLayout()
        loop_row.setSpacing(8)
        loop_row.addWidget(self._loop_a_button)
        loop_row.addWidget(self._loop_b_button)
        loop_row.addWidget(self._loop_clear_button)
        loop_row.addStretch(1)
        layout.addLayout(loop_row)
        self._loop_status_label = QLabel(t("player.ab_empty"), panel)
        self._loop_status_label.setObjectName("abLoopLabel")
        self._loop_status_label.setWordWrap(True)
        layout.addWidget(self._loop_status_label)
        return panel

    def _add_stat_row(self, parent: QWidget, layout: QVBoxLayout, key: str) -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(8)
        caption = QLabel(self._t(key), parent)
        caption.setObjectName("detailKey")
        value = QLabel("—", parent)
        value.setObjectName("detailValue")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(caption)
        row.addStretch(1)
        row.addWidget(value)
        layout.addLayout(row)
        return value

    # ------------------------------------------------------------------ playback options
    def _track_label(self, track: dict) -> str:
        title = str(track.get("title") or "").strip()
        language = str(track.get("lang") or "").strip()
        if title and language:
            return f"{title} ({language})"
        if title or language:
            return title or language
        return self._t("player.track_number", number=track.get("id", "?"))

    def _refresh_track_controls(self) -> None:
        engine = self._engine
        if engine is None:
            return
        tracks = list(engine.tracks)
        audio = [track for track in tracks if track.get("type") == "audio"]
        subtitles = [track for track in tracks if track.get("type") == "sub"]
        selected_audio = engine.selected_tracks("audio")
        selected_sub = engine.selected_tracks("sub")

        self._audio_combo.blockSignals(True)
        self._audio_combo.clear()
        for track in audio:
            self._audio_combo.addItem(self._track_label(track), track.get("id"))
        if not audio:
            self._audio_combo.addItem(self._t("player.track_none"), None)
        self._audio_combo.setEnabled(bool(audio))
        if selected_audio:
            index = self._audio_combo.findData(selected_audio[0].get("id"))
            if index >= 0:
                self._audio_combo.setCurrentIndex(index)
        self._audio_combo.blockSignals(False)

        self._subtitle_combo.blockSignals(True)
        self._subtitle_combo.clear()
        self._subtitle_combo.addItem(self._t("player.subtitles_off"), "no")
        for track in subtitles:
            self._subtitle_combo.addItem(self._track_label(track), track.get("id"))
        self._subtitle_combo.setEnabled(bool(subtitles))
        if selected_sub:
            index = self._subtitle_combo.findData(selected_sub[0].get("id"))
            if index >= 0:
                self._subtitle_combo.setCurrentIndex(index)
        self._subtitle_combo.blockSignals(False)

    def _on_audio_track_changed(self, index: int) -> None:
        engine = self._engine
        track_id = self._audio_combo.itemData(index)
        if engine is None or track_id is None:
            return
        try:
            engine.set_track("audio", int(track_id))
            logger.info("Player selected audio track %s", track_id)
        except Exception:
            logger.exception("Could not select audio track %s", track_id)
            self._refresh_track_controls()

    def _on_subtitle_track_changed(self, index: int) -> None:
        engine = self._engine
        raw_id = self._subtitle_combo.itemData(index)
        if engine is None:
            return
        track_id = None if raw_id in {None, "no"} else int(raw_id)
        try:
            engine.set_track("sub", track_id)
            logger.info("Player selected subtitle track %s", track_id)
        except Exception:
            logger.exception("Could not select subtitle track %s", track_id)
            self._refresh_track_controls()

    def _cycle_speed(self) -> None:
        self._speed_index = (self._speed_index + 1) % len(self.PLAYBACK_SPEEDS)
        speed = self.PLAYBACK_SPEEDS[self._speed_index]
        engine = self._engine
        if engine is not None:
            try:
                engine.set_speed(speed)
            except Exception:
                logger.exception("Could not set playback speed %.2f", speed)
        self._speed_button.setText(self._t("player.speed_button", speed=f"{speed:g}"))

    def _refresh_play_mode_button(self) -> None:
        if not hasattr(self, "_play_mode_button"):
            return
        if self._play_mode in self.AUDIO_PLAY_MODES:
            text = self._t(f"player.mode.{self._play_mode}")
            tip = self._t("player.play_mode_tip", mode=text)
        else:
            text = ""
            tip = ""
        self._play_mode_button.setText(text)
        self._play_mode_button.setToolTip(tip)
        self._play_mode_button.setAccessibleName(tip or text)

    def _cycle_play_mode(self) -> None:
        if not self._audio_playlist:
            return
        order = self.AUDIO_PLAY_MODES
        current = self._play_mode if self._play_mode in order else order[-1]
        self._set_play_mode(order[(order.index(current) + 1) % len(order)])

    def _set_play_mode(self, mode: str) -> None:
        if not self._audio_playlist or mode not in self.AUDIO_PLAY_MODES:
            return
        self._play_mode = mode
        if mode == "shuffle":
            self._reset_shuffle_plan(
                exclude=self._current_index if self._current_index >= 0 else None
            )
        else:
            self._shuffle_remaining = None
        self._refresh_play_mode_button()
        logger.info("Player play mode set to %s", mode)

    def _reset_shuffle_plan(self, exclude: int | None = None) -> None:
        remaining = [index for index in range(len(self._files)) if index != exclude]
        self._shuffle_rng.shuffle(remaining)
        self._shuffle_remaining = remaining

    def _set_loop_status_empty(self) -> None:
        self._loop_status_label.setText(self._t("player.ab_empty"))

    def _reset_ab_loop(self) -> None:
        self._loop_a = None
        self._loop_b = None
        engine = self._engine
        if engine is not None:
            try:
                engine.clear_ab_loop()
            except Exception:
                logger.exception("Could not clear A-B loop")
        self._set_loop_status_empty()

    def _apply_ab_loop(self) -> None:
        engine = self._engine
        if engine is None:
            return
        if self._loop_a is not None and self._loop_b is not None:
            try:
                engine.set_ab_loop(self._loop_a, self._loop_b)
            except Exception:
                logger.exception("Could not set A-B loop")
                self._loop_a = None
                self._loop_b = None
                self._set_loop_status_empty()
                return
            self._loop_status_label.setText(
                self._t(
                    "player.ab_active",
                    a=format_clock(self._loop_a),
                    b=format_clock(self._loop_b),
                )
            )
        elif self._loop_a is not None:
            try:
                engine.clear_ab_loop()
            except Exception:
                logger.exception("Could not clear A-B loop before setting B")
            self._loop_status_label.setText(
                self._t("player.ab_waiting", a=format_clock(self._loop_a))
            )
        else:
            self._set_loop_status_empty()

    def _mark_loop_point(self, which: str) -> None:
        engine = self._engine
        if engine is None or self._current_index < 0:
            self._loop_status_label.setText(self._t("player.ab_unavailable"))
            return
        position = engine.time_pos
        if position is None:
            self._loop_status_label.setText(self._t("player.ab_unavailable"))
            return
        current = max(0.0, float(position))
        if which == "a":
            self._loop_a = current
            self._loop_b = None
        else:
            if self._loop_a is None:
                self._loop_status_label.setText(self._t("player.ab_need_a"))
                return
            if current - self._loop_a < self.LOOP_MIN_DURATION_SECONDS:
                self._loop_status_label.setText(self._t("player.ab_invalid"))
                return
            self._loop_b = current
        self._apply_ab_loop()

    def _clear_ab_loop(self) -> None:
        self._reset_ab_loop()

    # ------------------------------------------------------------------ shortcuts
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

    # ------------------------------------------------------------------ playback actions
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

    # ------------------------------------------------------------------ lyrics
    def _load_lyrics_for(self, media_path: Path) -> None:
        if not self._audio_playlist:
            return
        sidecar = find_lrc_file(media_path)
        if sidecar is None:
            self._set_lyrics(())
            return
        lines = read_lrc(sidecar)
        logger.info("Loaded %d lyric lines from %s", len(lines), sidecar.name)
        self._set_lyrics(lines)

    def _set_lyrics(self, lines: Sequence[tuple[float, str]] = ()) -> None:
        if not self._audio_playlist:
            return
        self._lyrics = LyricsTimeline(lines)
        self._lyrics_list.blockSignals(True)
        self._lyrics_list.clear()
        for seconds, text in self._lyrics.lines:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, float(seconds))
            item.setToolTip(format_clock(seconds))
            self._lyrics_list.addItem(item)
        self._lyrics_list.blockSignals(False)
        has_lyrics = bool(len(self._lyrics))
        self._active_lyric_index = -1
        self._lyrics_list.setCurrentRow(-1)
        self._lyrics_list.setVisible(has_lyrics)
        self._lyrics_empty.setVisible(not has_lyrics)
        self._side_layout.setStretchFactor(self._lyrics_panel, 1 if has_lyrics else 0)

    def _on_lyric_clicked(self, item: QListWidgetItem) -> None:
        raw_seconds = item.data(Qt.ItemDataRole.UserRole)
        if raw_seconds is None:
            return
        try:
            seconds = float(raw_seconds)
        except (TypeError, ValueError):
            return
        self._seek_to(seconds)

    def _sync_lyrics(self, state: str, position: float | None) -> None:
        if not len(self._lyrics) or state not in {"playing", "paused"}:
            self._highlight_lyric(-1)
            return
        self._highlight_lyric(self._lyrics.active_index(position))

    def _highlight_lyric(self, index: int) -> None:
        if index == self._active_lyric_index:
            return
        self._active_lyric_index = index
        if index < 0 or index >= self._lyrics_list.count():
            self._lyrics_list.setCurrentRow(-1)
            self._lyrics_list.clearSelection()
            return
        self._lyrics_list.setCurrentRow(index)
        item = self._lyrics_list.item(index)
        if item is not None:
            self._lyrics_list.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)

    # ------------------------------------------------------------------ volume
    def _update_volume_button(self) -> None:
        engine = self._engine
        muted = bool(getattr(engine, "muted", False)) if engine is not None else False
        volume = (
            int(getattr(engine, "volume", self._volume_slider.value()) or 0)
            if engine is not None
            else self._volume_slider.value()
        )
        label = self._t("player.unmute") if muted else self._t("player.mute")
        self._set_icon_button(
            self._mute_button,
            "volume_muted" if muted or volume == 0 else "volume",
            label,
        )

    def _on_volume_changed(self, value: int) -> None:
        engine = self._engine
        if engine is not None:
            try:
                engine.set_volume(int(value))
                if value > 0 and getattr(engine, "muted", False):
                    engine.set_muted(False)
            except Exception:
                logger.exception("Could not change volume")
        self._volume_slider.setToolTip(f"{self._t('player.volume')} / {int(value)}%")
        if hasattr(self, "_mute_button"):
            self._update_volume_button()
        if self._current_volume_path is not None:
            self._schedule_volume_memory(int(value))

    def _schedule_volume_memory(self, value: int) -> None:
        self._pending_volume_value = int(value)
        timer = getattr(self, "_volume_save_timer", None)
        if timer is not None:
            timer.start()

    def _flush_volume_memory(self) -> None:
        timer = getattr(self, "_volume_save_timer", None)
        if timer is not None:
            timer.stop()
        value, self._pending_volume_value = self._pending_volume_value, None
        path = self._current_volume_path
        if value is None or path is None or self._volume_store is None:
            return
        try:
            self._volume_store.set(path, value)
        except Exception:
            logger.exception("Could not remember volume for %s", path)

    def _apply_volume_for(self, media_path: Path) -> None:
        target = DEFAULT_VOLUME
        if self._volume_store is not None:
            try:
                remembered = self._volume_store.get(media_path)
            except Exception:
                logger.exception("Could not read remembered volume for %s", media_path)
                remembered = None
            if remembered is not None:
                target = int(remembered)
        target = max(0, min(100, target))
        if self._engine is not None:
            try:
                self._engine.set_volume(target)
            except Exception:
                logger.exception("Could not apply remembered volume for %s", media_path)
        self._volume_slider.blockSignals(True)
        self._volume_slider.setValue(target)
        self._volume_slider.blockSignals(False)
        self._volume_slider.setToolTip(f"{self._t('player.volume')} / {target}%")
        if hasattr(self, "_mute_button"):
            self._update_volume_button()
        self._current_volume_path = Path(media_path)
        self._pending_volume_value = None

    def _change_volume(self, delta: int) -> None:
        target = max(0, min(100, self._volume_slider.value() + int(delta)))
        if target == self._volume_slider.value():
            return
        self._volume_slider.setValue(target)

    def _toggle_mute(self) -> None:
        engine = self._engine
        if engine is None:
            return
        try:
            if hasattr(engine, "toggle_mute"):
                engine.toggle_mute()
            else:
                engine.set_muted(not bool(getattr(engine, "muted", False)))
        except Exception:
            logger.exception("Could not toggle mute")
        self._update_volume_button()

    # ------------------------------------------------------------------ player experience
    def _apply_engine_preferences(self) -> None:
        engine = self._engine
        if engine is None:
            return
        actions = (
            ("subtitle delay", lambda: engine.set_sub_delay(0.0)),
            (
                "subtitle font size",
                lambda: engine.set_subtitle_font_size(float(self._subtitle_font_size)),
            ),
            (
                "subtitle outline",
                lambda: engine.set_subtitle_outline(float(self._subtitle_outline)),
            ),
            ("ReplayGain", lambda: engine.set_replaygain(self._replaygain_mode)),
        )
        for label, action in actions:
            try:
                action()
            except Exception:
                logger.exception("Could not apply player %s", label)

    def _persist_player_setting(self, **changes: object) -> None:
        context = self._context
        store = getattr(context, "settings_store", None)
        settings = getattr(context, "settings", None)
        if store is None or settings is None:
            return
        try:
            candidate = replace(settings, **changes)
            if candidate == settings:
                return
            store.save(candidate)
            context.settings = candidate
        except Exception:
            logger.exception("Could not persist player setting")

    def _update_subtitle_values(self) -> None:
        if not hasattr(self, "_subtitle_size_value"):
            return
        self._subtitle_size_value.setText(str(self._subtitle_font_size))
        self._subtitle_outline_value.setText(f"{self._subtitle_outline:.1f}")
        self._subtitle_delay_value.setText(f"{self._subtitle_delay:+.1f}s")
        self._subtitle_delay_reset.setEnabled(abs(self._subtitle_delay) > 1e-9)

    def _set_subtitle_delay(self, seconds: float) -> None:
        value = max(
            -self.SUBTITLE_DELAY_LIMIT,
            min(self.SUBTITLE_DELAY_LIMIT, float(seconds)),
        )
        value = round(value, 1)
        if self._engine is not None:
            try:
                value = float(self._engine.set_sub_delay(value))
            except Exception:
                logger.exception("Could not set subtitle delay")
        self._subtitle_delay = value
        self._update_subtitle_values()

    def _nudge_subtitle_delay(self, delta: float) -> None:
        self._set_subtitle_delay(self._subtitle_delay + float(delta))

    def _reset_subtitle_delay(self) -> None:
        self._set_subtitle_delay(0.0)

    def _adjust_subtitle_size(self, delta: int) -> None:
        low, high = SUBTITLE_FONT_SIZE_RANGE
        target = max(low, min(high, self._subtitle_font_size + int(delta)))
        if target == self._subtitle_font_size:
            return
        self._subtitle_font_size = target
        if self._engine is not None:
            try:
                self._engine.set_subtitle_font_size(float(target))
            except Exception:
                logger.exception("Could not set subtitle font size")
        self._update_subtitle_values()
        self._persist_player_setting(subtitle_font_size=target)
        logger.info("Player subtitle font size set to %s", target)

    def _adjust_subtitle_outline(self, delta: float) -> None:
        low, high = SUBTITLE_OUTLINE_RANGE
        target = round(max(low, min(high, self._subtitle_outline + float(delta))), 1)
        if abs(target - self._subtitle_outline) < 1e-9:
            return
        self._subtitle_outline = target
        if self._engine is not None:
            try:
                self._engine.set_subtitle_outline(float(target))
            except Exception:
                logger.exception("Could not set subtitle outline")
        self._update_subtitle_values()
        self._persist_player_setting(subtitle_outline=target)
        logger.info("Player subtitle outline set to %.1f", target)

    def _refresh_replaygain_button(self) -> None:
        if not hasattr(self, "_replaygain_button"):
            return
        mode_text = self._t(f"player.replaygain.{self._replaygain_mode}")
        tip = self._t("player.replaygain.tip", mode=mode_text)
        self._replaygain_button.setText(mode_text)
        self._replaygain_button.setToolTip(tip)
        self._replaygain_button.setAccessibleName(tip)

    def _cycle_replaygain(self) -> None:
        order = self.REPLAYGAIN_ORDER
        current = self._replaygain_mode if self._replaygain_mode in order else order[0]
        self._set_replaygain_mode(order[(order.index(current) + 1) % len(order)])

    def _set_replaygain_mode(self, mode: str, *, persist: bool = True) -> None:
        if mode not in REPLAYGAIN_MODES:
            return
        self._replaygain_mode = mode
        if self._engine is not None:
            try:
                self._engine.set_replaygain(mode)
            except Exception:
                logger.exception("Could not set ReplayGain mode %s", mode)
        self._refresh_replaygain_button()
        if persist:
            self._persist_player_setting(replaygain_mode=mode)
        logger.info("Player ReplayGain mode set to %s", mode)

    def _refresh_sleep_button(self) -> None:
        if not hasattr(self, "_sleep_button"):
            return
        if self._sleep_minutes is None:
            mode_text = self._t("player.sleep.off")
        else:
            mode_text = self._t("player.sleep.minutes", minutes=self._sleep_minutes)
        tip = self._t("player.sleep.tip", mode=mode_text)
        self._sleep_button.setText(mode_text)
        self._sleep_button.setToolTip(tip)
        self._sleep_button.setAccessibleName(tip)

    def _cycle_sleep_timer(self) -> None:
        if not self._audio_playlist:
            return
        order: tuple[int | None, ...] = (None, *self.SLEEP_TIMER_MINUTES)
        current = self._sleep_minutes if self._sleep_minutes in order else None
        self._set_sleep_timer(order[(order.index(current) + 1) % len(order)])

    def _set_sleep_timer(self, minutes: int | None) -> None:
        if minutes is not None and minutes not in self.SLEEP_TIMER_MINUTES:
            raise ValueError(f"Unsupported sleep timer length: {minutes!r}")
        self._sleep_minutes = minutes
        if minutes is None:
            self._sleep_deadline = None
            self._sleep_status_text = ""
            if hasattr(self, "_sleep_status_label"):
                self._sleep_status_label.setText("")
                self._sleep_status_label.setVisible(False)
            logger.info("Player sleep timer cleared")
        else:
            self._sleep_deadline = time.monotonic() + minutes * 60.0
            self._update_sleep_status(force=True)
            logger.info("Player sleep timer set to %s minutes", minutes)
        self._refresh_sleep_button()

    def _update_sleep_status(self, *, force: bool = False) -> None:
        deadline = self._sleep_deadline
        if deadline is None:
            return
        remaining = max(0.0, deadline - time.monotonic())
        text = self._t("player.sleep.remaining", time=format_clock(int(math.ceil(remaining))))
        if not force and text == self._sleep_status_text:
            return
        self._sleep_status_text = text
        if hasattr(self, "_sleep_status_label"):
            self._sleep_status_label.setText(text)
            if self._audio_playlist:
                self._sleep_status_label.setVisible(True)

    def _update_sleep_timer(self) -> bool:
        deadline = self._sleep_deadline
        if deadline is None:
            return False
        if time.monotonic() >= deadline:
            self._fire_sleep_timer()
            return True
        self._update_sleep_status()
        return False

    def _fire_sleep_timer(self) -> None:
        logger.info("Player sleep timer reached; stopping playback")
        self._sleep_minutes = None
        self._sleep_deadline = None
        self._refresh_sleep_button()
        self._stop_playback()
        self._sleep_status_text = self._t("player.sleep.fired")
        if hasattr(self, "_sleep_status_label"):
            self._sleep_status_label.setText(self._sleep_status_text)
            self._sleep_status_label.setVisible(True)

    def _cancel_sleep_timer(self) -> None:
        if self._sleep_minutes is None and self._sleep_deadline is None:
            return
        self._sleep_minutes = None
        self._sleep_deadline = None
        self._sleep_status_text = ""
        if hasattr(self, "_sleep_status_label"):
            self._sleep_status_label.setText("")
            self._sleep_status_label.setVisible(False)
        self._refresh_sleep_button()

    def _clear_sleep_fired_notice(self) -> None:
        if self._sleep_deadline is not None:
            return
        if not hasattr(self, "_sleep_status_label"):
            return
        if not self._sleep_status_label.isHidden():
            self._sleep_status_text = ""
            self._sleep_status_label.setText("")
            self._sleep_status_label.setVisible(False)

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

    # ------------------------------------------------------------------ layout toggles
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

    # ------------------------------------------------------------------ state rendering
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

    # ------------------------------------------------------------------ lifecycle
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
