"""Embedded mpv player dialog for one library item, with session timing."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..media_files import MediaFile
from ..playback.engine import MpvEngine
from ..playback.history import PlaybackSessionTracker
from ..playback.runtime import PlaybackError
from .formatting import format_clock, format_local_time
from .theme import PLAYER_STYLE

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


class PlayerDialog(QDialog):
    """Modal embedded player for video/anime/voice items.

    A session begins when a file loads successfully and ends at EOF, when
    another file is selected, or when the dialog closes. Session time is
    wall-clock time (pauses count). It is recorded against the top-level
    library item, so files inside a folder accumulate onto that item.
    """

    SEEK_STEP_SECONDS = 10.0

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        files: Sequence[MediaFile],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._item = item
        self._files = list(files)
        self._t = context.translator.tr
        self._history = context.history
        self._tracker = PlaybackSessionTracker(self._history, item.id)

        self._engine: MpvEngine | None = None
        self._current_index = -1
        self._error_message: str | None = None
        self._track_duration: float | None = None
        self._state = ""
        self._initial_load_scheduled = False
        self._shut_down = False
        self._files_heading: QLabel | None = None

        self.setObjectName("playerDialog")
        self.setWindowTitle(self._t("player.window_title", title=item.effective_title))
        self.setModal(True)
        self.setStyleSheet(PLAYER_STYLE)
        self.setMinimumSize(1180, 780)
        self.resize(1340, 860)
        self._build_ui()

        self._engine = MpvEngine(
            window_id=int(self._surface.winId()),
            extra_options={"volume": 80, "sub_auto": "fuzzy"},
        )
        self._read_stats_into_labels()
        self._refresh_ui()
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()
        self._center_on_parent(parent)

    @property
    def item_id(self) -> int:
        return self._item.id

    @property
    def current_index(self) -> int:
        return self._current_index

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        badge = QLabel(t("player.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(self._item.effective_title, root)
        title.setObjectName("playerHeaderTitle")
        title.setWordWrap(True)
        count = len(self._files)
        context_key = "player.context_one" if count == 1 else "player.context_many"
        context = QLabel(
            t(context_key, category=t(f"nav.{self._item.category}"), count=count),
            root,
        )
        context.setObjectName("playerContext")
        heading.addWidget(badge)
        heading.addWidget(title)
        heading.addWidget(context)
        header.addLayout(heading, 1)
        self._close_button = QPushButton(t("player.close"), root)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(18)
        body.addLayout(self._build_left_column(root), 1)
        body.addWidget(self._build_side_panel(root))
        layout.addLayout(body, 1)

    def _build_left_column(self, parent: QWidget) -> QVBoxLayout:
        t = self._t
        column = QVBoxLayout()
        column.setSpacing(0)
        frame = QFrame(parent)
        frame.setObjectName("videoFrame")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(2, 2, 2, 2)
        frame_layout.setSpacing(0)
        self._surface = QWidget(frame)
        self._surface.setObjectName("videoSurface")
        self._surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self._surface.setMinimumSize(660, 372)
        self._surface.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        frame_layout.addWidget(self._surface)
        column.addWidget(frame, 1)
        column.addSpacing(12)

        transport = QFrame(parent)
        transport.setObjectName("transportBar")
        transport_layout = QHBoxLayout(transport)
        transport_layout.setContentsMargins(12, 10, 14, 10)
        transport_layout.setSpacing(8)
        self._play_button = QPushButton(t("player.play"), transport)
        self._play_button.setObjectName("primaryButton")
        self._play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_button.clicked.connect(self._toggle_playback)
        transport_layout.addWidget(self._play_button)
        self._prev_button = self._secondary_button(transport, t("player.prev"))
        self._prev_button.clicked.connect(lambda: self._play_adjacent(-1))
        self._next_button = self._secondary_button(transport, t("player.next"))
        self._next_button.clicked.connect(lambda: self._play_adjacent(1))
        transport_layout.addWidget(self._prev_button)
        transport_layout.addWidget(self._next_button)
        self._back_button = self._secondary_button(transport, t("player.back"))
        self._back_button.clicked.connect(lambda: self._seek_relative(-self.SEEK_STEP_SECONDS))
        self._forward_button = self._secondary_button(transport, t("player.forward"))
        self._forward_button.clicked.connect(lambda: self._seek_relative(self.SEEK_STEP_SECONDS))
        self._replay_button = self._secondary_button(transport, t("player.replay"))
        self._replay_button.clicked.connect(self._replay)
        transport_layout.addWidget(self._back_button)
        transport_layout.addWidget(self._forward_button)
        transport_layout.addWidget(self._replay_button)
        transport_layout.addStretch(1)
        self._state_badge = QLabel(t("player.state.ready"), transport)
        self._state_badge.setObjectName("stateBadge")
        self._state_badge.setProperty("state", "ready")
        self._time_label = QLabel("--:-- / --:--", transport)
        self._time_label.setObjectName("timeLabel")
        transport_layout.addWidget(self._state_badge)
        transport_layout.addSpacing(4)
        transport_layout.addWidget(self._time_label)
        column.addWidget(transport)
        column.addSpacing(9)

        self._progress = QProgressBar(parent)
        self._progress.setObjectName("playbackProgress")
        self._progress.setRange(0, 1000)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(6)
        column.addWidget(self._progress)
        column.addSpacing(8)
        hint = QLabel(t("player.hint"), parent)
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        column.addWidget(hint)
        return column

    def _secondary_button(self, parent: QWidget, text: str) -> QPushButton:
        button = QPushButton(text, parent)
        button.setObjectName("secondaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _build_side_panel(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("sidePanel")
        panel.setFixedWidth(300)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 15, 16, 15)
        layout.setSpacing(0)
        files_heading = QLabel(t("player.files.heading"), panel)
        files_heading.setObjectName("sectionHeading")
        layout.addWidget(files_heading)
        layout.addSpacing(8)
        self._track_list = QListWidget(panel)
        self._track_list.setObjectName("trackList")
        self._track_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._track_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._track_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._track_list.setMinimumHeight(140)
        self._track_list.blockSignals(True)
        for media in self._files:
            item = QListWidgetItem(media.relative_path)
            item.setToolTip(str(media.path))
            self._track_list.addItem(item)
        self._track_list.blockSignals(False)
        self._track_list.currentRowChanged.connect(self._on_track_row_changed)
        layout.addWidget(self._track_list, 1)
        layout.addSpacing(14)

        record_heading = QLabel(t("player.record.heading"), panel)
        record_heading.setObjectName("sectionHeading")
        layout.addWidget(record_heading)
        layout.addSpacing(8)
        record_panel = QFrame(panel)
        record_panel.setObjectName("detailPanel")
        record_layout = QVBoxLayout(record_panel)
        record_layout.setContentsMargins(13, 11, 13, 12)
        record_layout.setSpacing(9)
        self._session_value = self._add_stat_row(
            record_panel, record_layout, "player.session.current"
        )
        self._total_value = self._add_stat_row(record_panel, record_layout, "player.session.total")
        self._last_value = self._add_stat_row(record_panel, record_layout, "player.session.last")
        layout.addWidget(record_panel)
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

    # ------------------------------------------------------------------ playback actions
    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if not self._initial_load_scheduled and self._files:
            self._initial_load_scheduled = True
            QTimer.singleShot(120, self._load_initial_track)

    def _load_initial_track(self) -> None:
        if self._current_index < 0 and not self._shut_down:
            self._play_track(0)

    def _set_track_row(self, index: int) -> None:
        self._track_list.blockSignals(True)
        self._track_list.setCurrentRow(index)
        self._track_list.blockSignals(False)

    def _on_track_row_changed(self, row: int) -> None:
        if row < 0 or row == self._current_index:
            return
        self._play_track(row)

    def _play_track(self, index: int) -> None:
        if self._engine is None or not 0 <= index < len(self._files):
            return
        if self._tracker.active:
            self._finish_session()
        self._error_message = None
        self._track_duration = None
        self._current_index = index
        self._set_track_row(index)
        media = self._files[index]
        try:
            self._engine.load(media.path, timeout=10.0)
        except Exception as exc:
            logger.exception("Player could not load %s", media.path)
            self._error_message = str(exc)
            self._refresh_ui()
            return
        self._tracker.start()
        self._session_value.setText("00:00")
        loaded_duration = self._engine.duration
        if loaded_duration is not None and loaded_duration > 0:
            self._track_duration = loaded_duration
        self._read_stats_into_labels()
        self._refresh_ui()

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
            self._play_track(self._current_index if self._current_index >= 0 else 0)
            return
        try:
            engine.toggle_pause()
        except PlaybackError as exc:
            logger.exception("Could not toggle pause")
            self._error_message = str(exc)
        self._refresh_ui()

    def _seek_relative(self, delta_seconds: float) -> None:
        engine = self._engine
        if engine is None or self._error_message is not None or self._current_index < 0:
            return
        if engine.media_path is None:
            return
        if engine.ended:
            self._play_track(self._current_index)
            return
        try:
            engine.seek_relative(delta_seconds)
        except PlaybackError as exc:
            logger.exception("Could not seek")
            self._error_message = str(exc)
        self._refresh_ui()

    def _replay(self) -> None:
        if self._current_index >= 0:
            self._play_track(self._current_index)

    def _play_adjacent(self, delta: int) -> None:
        if self._current_index < 0:
            return
        target = self._current_index + delta
        if 0 <= target < len(self._files):
            self._play_track(target)

    # ------------------------------------------------------------------ state rendering
    def _read_stats_into_labels(self) -> None:
        stats = self._history.stats(self._item.id)
        self._total_value.setText(format_clock(stats.total_seconds))
        last_played = (
            format_local_time(stats.last_played_at)
            if stats.last_played_at
            else self._t("library.detail.never_played")
        )
        self._last_value.setText(last_played)

    def _finish_session(self) -> None:
        """Persist the active session; must not interrupt dialog shutdown on failure."""
        if not self._tracker.active:
            return
        try:
            self._tracker.finish()
        except Exception:
            logger.exception("Could not persist playback session for item %s", self._item.id)
            return
        self._read_stats_into_labels()

    def _on_tick(self) -> None:
        engine = self._engine
        if engine is None:
            return
        if self._tracker.active and engine.ended:
            self._finish_session()
        duration = engine.duration
        if duration is not None and duration > 0:
            self._track_duration = duration
        if self._tracker.active:
            self._session_value.setText(format_clock(self._tracker.elapsed()))
        self._refresh_ui()

    def _set_state_badge(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self._state_badge.setText(self._t(f"player.state.{state}"))
        self._state_badge.setProperty("state", state)
        style = self._state_badge.style()
        style.unpolish(self._state_badge)
        style.polish(self._state_badge)
        self._state_badge.update()

    def _refresh_ui(self) -> None:
        engine = self._engine
        if engine is None:
            return
        t = self._t
        if self._error_message is not None:
            state = "error"
        elif self._current_index < 0 or engine.media_path is None:
            state = "loading" if self._initial_load_scheduled else "ready"
        elif engine.paused:
            state = "paused"
        elif engine.ended:
            state = "ended"
        elif engine.time_pos is None:
            state = "loading"
        else:
            state = "playing"
        self._set_state_badge(state)
        self._play_button.setText(t("player.pause") if state == "playing" else t("player.play"))

        pos = engine.time_pos
        duration = self._track_duration
        if state == "ended" and duration is not None:
            self._progress.setValue(1000)
            self._time_label.setText(f"{format_clock(duration)} / {format_clock(duration)}")
        elif state == "playing" or state == "paused":
            if duration is not None and duration > 0:
                shown = max(0.0, min(pos if pos is not None else 0.0, duration))
                self._progress.setValue(round(shown / duration * 1000))
                self._time_label.setText(f"{format_clock(shown)} / {format_clock(duration)}")
            else:
                self._progress.setValue(0)
                self._time_label.setText("--:-- / --:--")
        elif state == "error":
            self._progress.setValue(0)
            self._time_label.setText("--:-- / --:--")
        else:
            self._progress.setValue(0)
            self._time_label.setText("--:-- / --:--")

        has_current = 0 <= self._current_index < len(self._files)
        self._back_button.setEnabled(has_current and state in {"playing", "paused"})
        self._forward_button.setEnabled(has_current and state in {"playing", "paused"})
        self._replay_button.setEnabled(has_current)
        previous_ok = has_current and self._current_index > 0
        next_ok = has_current and self._current_index < len(self._files) - 1
        self._prev_button.setEnabled(previous_ok)
        self._next_button.setEnabled(next_ok)

    # ------------------------------------------------------------------ lifecycle
    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        if hasattr(self, "_timer"):
            self._timer.stop()
        if self._tracker.active:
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

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())
