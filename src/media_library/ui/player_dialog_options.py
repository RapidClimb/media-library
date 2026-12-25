"""Behavioural mixin extracted from PlayerDialog (player_dialog.py)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..playback.engine import MpvEngine
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ThemedFrame as QFrame
from .formatting import format_clock


class PlayerDialogOptionsMixin:
    """Methods of PlayerDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        AUDIO_PLAY_MODES: tuple
        LOOP_MIN_DURATION_SECONDS: float
        PLAYBACK_SPEEDS: tuple
        _audio_combo: Any
        _audio_label: Any
        _audio_playlist: Any
        _build_subtitle_adjust: Any
        _current_index: Any
        _cycle_replaygain: Any
        _cycle_sleep_timer: Any
        _engine: MpvEngine | None
        _files: Any
        _loop_a: float | None
        _loop_a_button: Any
        _loop_b: float | None
        _loop_b_button: Any
        _loop_clear_button: Any
        _loop_label: Any
        _loop_status_label: Any
        _mode_label: Any
        _play_mode: Any
        _play_mode_button: Any
        _refresh_replaygain_button: Any
        _refresh_sleep_button: Any
        _replaygain_button: Any
        _replaygain_label: Any
        _shuffle_remaining: list[int] | None
        _shuffle_rng: Any
        _sleep_button: Any
        _sleep_label: Any
        _sleep_status_label: Any
        _speed_button: Any
        _speed_index: Any
        _speed_label: Any
        _subtitle_adjust_panel: Any
        _subtitle_combo: Any
        _subtitle_label: Any
        _t: Any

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


logger = logging.getLogger(__name__)
