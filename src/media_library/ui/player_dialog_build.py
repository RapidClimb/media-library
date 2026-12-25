"""Behavioural mixin extracted from PlayerDialog (player_dialog.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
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

from .dialog_base import CenteredDialog
from .endfield import token_color
from .endfield_widgets import BadgeLabel, VideoSurface
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ThemedFrame as QFrame
from .player_widgets import SeekBar, make_player_icon


class PlayerDialogBuildMixin(CenteredDialog):
    """Methods of PlayerDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        CHAPTER_LIST_MAX_HEIGHT: int
        CHAPTER_LIST_MIN_HEIGHT: int
        SEEK_STEP_SECONDS: float
        SUBTITLE_DELAY_STEP: float
        SUBTITLE_FONT_STEP: int
        SUBTITLE_OUTLINE_STEP: float
        _add_stat_row: Any
        _adjust_subtitle_outline: Any
        _adjust_subtitle_size: Any
        _audio_playlist: Any
        _back_button: Any
        _build_playback_options: Any
        _chapter_count_label: Any
        _chapter_list: Any
        _chapters_panel: Any
        _controls_panel: Any
        _files: Any
        _forward_button: Any
        _fullscreen_button: Any
        _icon_cache: dict[tuple[str, int, str], object]
        _item: Any
        _last_value: Any
        _lyrics_empty: Any
        _lyrics_list: Any
        _lyrics_panel: Any
        _mute_button: Any
        _next_button: Any
        _now_meta_label: Any
        _now_title_label: Any
        _nudge_subtitle_delay: Any
        _on_chapter_clicked: Any
        _on_lyric_clicked: Any
        _on_playlist_button_toggled: Any
        _on_seek_committed: Any
        _on_seek_preview: Any
        _on_track_row_changed: Any
        _on_volume_changed: Any
        _play_adjacent: Any
        _play_button: Any
        _playlist_button: Any
        _prev_button: Any
        _progress: Any
        _replay: Any
        _replay_button: Any
        _reset_subtitle_delay: Any
        _screenshot_button: Any
        _screenshot_notice: Any
        _seek_relative: Any
        _session_value: Any
        _side_content: Any
        _side_layout: Any
        _side_panel: Any
        _side_scroll: Any
        _state_badge: Any
        _stop_button: Any
        _stop_playback: Any
        _subtitle_delay_back: Any
        _subtitle_delay_forward: Any
        _subtitle_delay_reset: Any
        _subtitle_delay_value: Any
        _subtitle_outline_down: Any
        _subtitle_outline_up: Any
        _subtitle_outline_value: Any
        _subtitle_size_down: Any
        _subtitle_size_up: Any
        _subtitle_size_value: Any
        _subtitle_value_labels: Any
        _surface: Any
        _t: Any
        _take_screenshot: Any
        _time_label: Any
        _toggle_fullscreen: Any
        _toggle_mute: Any
        _toggle_playback: Any
        _total_value: Any
        _track_list: Any
        _update_subtitle_values: Any
        _volume_slider: Any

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
