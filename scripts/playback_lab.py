"""Developer-facing playback validation window for the libmpv integration.

This manual GUI harness lives in ``scripts/`` rather than the installed
``media_library`` package so the production playback layer stays free of UI
dependencies.  Run it from the project root with the validation environment.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QFontDatabase, QGuiApplication, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from media_library import __version__  # noqa: E402
from media_library.app import AppContext, bootstrap  # noqa: E402
from media_library.playback.engine import MpvEngine  # noqa: E402
from media_library.playback.runtime import PlaybackError, PlaybackUnavailable  # noqa: E402
from media_library.playback.sample_media import (  # noqa: E402
    ValidationMedia,
    generate_validation_media,
)
from media_library.ui.branding import BrandMark, make_app_icon  # noqa: E402
from media_library.ui.endfield_polish import polish_endfield  # noqa: E402
from media_library.ui.endfield_widgets import ChamferButton as QPushButton  # noqa: E402
from media_library.ui.formatting import format_clock  # noqa: E402
from media_library.ui.theme import apply_app_style  # noqa: E402

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SampleSpec:
    key: str
    media_attribute: str
    subtitle_attributes: tuple[str, ...] = ()


SAMPLE_SPECS: tuple[SampleSpec, ...] = (
    SampleSpec("video_srt", "video", ("srt",)),
    SampleSpec("video_ass", "video", ("ass",)),
    SampleSpec("audio_mp3", "audio_mp3"),
    SampleSpec("audio_flac", "audio_flac"),
)


class PlaybackLabWindow(QMainWindow):
    """Small lab window used only to validate the embedded playback engine."""

    def __init__(self, context: AppContext, media: ValidationMedia) -> None:
        super().__init__()
        self._context = context
        self._translator = context.translator
        self._t = context.translator.tr
        self._media = media
        self._engine: MpvEngine | None = None
        self._current_key: str | None = None
        self._error_message: str | None = None
        self._initial_load_scheduled = False
        self._last_state = ""
        self._last_tracks_text = ""
        self._last_log_text = ""
        self._sample_by_key = {spec.key: spec for spec in SAMPLE_SPECS}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._detail_values: dict[str, QLabel] = {}

        self.setWindowIcon(make_app_icon())
        self.setWindowTitle(self._t("lab.window_title"))
        self.setMinimumSize(1100, 760)
        self.resize(1260, 840)
        self._build_ui()
        polish_endfield(self)
        self._engine = MpvEngine(
            window_id=int(self._surface.winId()),
            extra_options={"volume": 32},
        )
        self._engine_chip.setText(f"libmpv {self._engine.version.removeprefix('mpv ')}")
        self._detail_values["engine"].setText(self._engine.version)
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._refresh_status)
        self._timer.start()
        self._center_on_screen()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(32, 24, 32, 22)
        outer.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(13)
        header.addWidget(BrandMark(root), 0, Qt.AlignmentFlag.AlignVCenter)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        badge = QLabel(t("lab.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(t("lab.title"), root)
        title.setObjectName("labTitle")
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading)
        header.addStretch(1)
        self._engine_chip = QLabel("libmpv", root)
        self._engine_chip.setObjectName("engineChip")
        header.addWidget(self._engine_chip, 0, Qt.AlignmentFlag.AlignBottom)
        outer.addLayout(header)
        outer.addSpacing(7)
        subtitle = QLabel(t("lab.subtitle"), root)
        subtitle.setObjectName("labSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)
        outer.addSpacing(16)

        body = QHBoxLayout()
        body.setSpacing(20)
        body.addLayout(self._build_left_column(root), 1)
        body.addWidget(self._build_side_panel(root))
        outer.addLayout(body, 1)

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
        self._surface.setMinimumSize(640, 360)
        self._surface.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        frame_layout.addWidget(self._surface)
        column.addWidget(frame, 1)
        column.addSpacing(12)

        transport = QFrame(parent)
        transport.setObjectName("transportBar")
        transport_layout = QHBoxLayout(transport)
        transport_layout.setContentsMargins(12, 10, 14, 10)
        transport_layout.setSpacing(8)
        self._play_button = QPushButton(t("lab.play"), transport)
        self._play_button.setObjectName("primaryButton")
        self._play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_button.clicked.connect(self._toggle_playback)
        transport_layout.addWidget(self._play_button)
        self._back_button = self._secondary_button(transport, t("lab.back"))
        self._back_button.clicked.connect(lambda: self._seek_relative(-2.0))
        self._forward_button = self._secondary_button(transport, t("lab.forward"))
        self._forward_button.clicked.connect(lambda: self._seek_relative(2.0))
        self._replay_button = self._secondary_button(transport, t("lab.replay"))
        self._replay_button.clicked.connect(self._replay_current)
        transport_layout.addWidget(self._back_button)
        transport_layout.addWidget(self._forward_button)
        transport_layout.addWidget(self._replay_button)
        transport_layout.addStretch(1)
        self._state_badge = QLabel(t("lab.state.ready"), transport)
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

        hint = QLabel(t("lab.hint"), parent)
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
        panel.setFixedWidth(328)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(0)

        samples_heading = QLabel(t("lab.samples.heading"), panel)
        samples_heading.setObjectName("sectionHeading")
        layout.addWidget(samples_heading)
        layout.addSpacing(9)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for index, spec in enumerate(SAMPLE_SPECS, start=1):
            label = t(f"lab.sample.{spec.key}")
            button = QPushButton(f"{index:02d}     {label}", panel)
            button.setObjectName("sampleButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(label)
            button.clicked.connect(
                lambda checked=False, sample_key=spec.key: self._play_sample(sample_key)
            )
            group.addButton(button)
            self._nav_buttons[spec.key] = button
            layout.addWidget(button)
            if index < len(SAMPLE_SPECS):
                layout.addSpacing(7)
        layout.addSpacing(13)

        details_heading = QLabel(t("lab.details.heading"), panel)
        details_heading.setObjectName("sectionHeading")
        layout.addWidget(details_heading)
        layout.addSpacing(8)
        details = QFrame(panel)
        details.setObjectName("detailPanel")
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(13, 10, 13, 11)
        details_layout.setSpacing(7)
        self._add_detail(details, details_layout, "engine", "lab.detail.engine")
        self._add_detail(details, details_layout, "sample", "lab.detail.sample")
        self._add_detail(details, details_layout, "tracks", "lab.detail.tracks")
        self._add_detail(details, details_layout, "subtitle", "lab.detail.subtitle")
        layout.addWidget(details)
        layout.addSpacing(14)

        log_heading = QLabel(t("lab.log.heading"), panel)
        log_heading.setObjectName("sectionHeading")
        layout.addWidget(log_heading)
        layout.addSpacing(7)
        self._log_view = QPlainTextEdit(panel)
        self._log_view.setObjectName("logView")
        self._log_view.setReadOnly(True)
        self._log_view.setMinimumHeight(72)
        self._log_view.document().setMaximumBlockCount(200)
        self._log_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self._log_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self._log_view, 1)
        return panel

    def _add_detail(self, parent: QWidget, layout: QVBoxLayout, field: str, key: str) -> None:
        key_label = QLabel(self._t(key), parent)
        key_label.setObjectName("detailKey")
        value_label = QLabel("—", parent)
        value_label.setObjectName("detailValue")
        value_label.setWordWrap(True)
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(key_label)
        layout.addWidget(value_label)
        self._detail_values[field] = value_label

    # ------------------------------------------------------------------ playback actions
    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        if not self._initial_load_scheduled:
            self._initial_load_scheduled = True
            QTimer.singleShot(250, self._load_initial_sample)

    def _load_initial_sample(self) -> None:
        if self._current_key is None:
            self._play_sample(SAMPLE_SPECS[0].key)

    def _play_sample(self, key: str) -> None:
        spec = self._sample_by_key.get(key)
        if spec is None or self._engine is None:
            return
        button = self._nav_buttons[key]
        if not button.isChecked():
            button.setChecked(True)
        self._current_key = key
        self._error_message = None
        media_path: Path = getattr(self._media, spec.media_attribute)
        subtitle_paths = [getattr(self._media, name) for name in spec.subtitle_attributes]
        try:
            self._engine.load(media_path, subtitle_paths)
        except Exception as exc:
            logger.exception("Playback validation sample failed to load: %s", media_path)
            self._error_message = str(exc)
        self._refresh_status()

    def _replay_current(self) -> None:
        self._play_sample(self._current_key or SAMPLE_SPECS[0].key)

    def _toggle_playback(self) -> None:
        if self._engine is None:
            return
        needs_reload = (
            self._error_message is not None
            or self._engine.media_path is None
            or self._engine.ended
            or self._engine.time_pos is None
        )
        if needs_reload:
            self._play_sample(self._current_key or SAMPLE_SPECS[0].key)
            return
        try:
            self._engine.toggle_pause()
        except PlaybackError as exc:
            logger.exception("Could not toggle pause")
            self._error_message = str(exc)
        self._refresh_status()

    def _seek_relative(self, delta_seconds: float) -> None:
        if self._engine is None or self._error_message is not None:
            return
        if self._engine.media_path is None:
            return
        if self._engine.ended:
            self._replay_current()
            return
        try:
            self._engine.seek_relative(delta_seconds)
        except PlaybackError as exc:
            logger.exception("Could not seek")
            self._error_message = str(exc)
        self._refresh_status()

    # ------------------------------------------------------------------ status rendering
    def _set_state_badge(self, state: str) -> None:
        if state == self._last_state:
            return
        self._last_state = state
        self._state_badge.setText(self._t(f"lab.state.{state}"))
        self._state_badge.setProperty("state", state)
        style = self._state_badge.style()
        style.unpolish(self._state_badge)
        style.polish(self._state_badge)
        self._state_badge.update()

    def _refresh_status(self) -> None:
        engine = self._engine
        if engine is None:
            return
        t = self._t
        pos = engine.time_pos
        duration = engine.duration
        if self._error_message is not None:
            state = "error"
        elif engine.media_path is None:
            state = "loading" if self._current_key is not None else "ready"
        elif engine.paused:
            state = "paused"
        elif engine.ended:
            state = "ended"
        elif pos is None:
            state = "ready"
        else:
            state = "playing"
        self._set_state_badge(state)
        self._play_button.setText(t("lab.pause") if state == "playing" else t("lab.play"))

        if duration is not None and duration > 0:
            if state == "ended":
                self._progress.setValue(1000)
                shown_pos = duration
            else:
                shown_pos = pos if pos is not None else 0.0
                self._progress.setValue(max(0, min(1000, round(shown_pos / duration * 1000))))
            self._time_label.setText(f"{format_clock(shown_pos)} / {format_clock(duration)}")
        else:
            self._progress.setValue(0)
            self._time_label.setText("--:-- / --:--")

        if self._current_key:
            self._detail_values["sample"].setText(t(f"lab.sample.{self._current_key}"))

        tracks_text = t("lab.tracks.empty") if self._error_message else self._tracks_text()
        if tracks_text != self._last_tracks_text:
            self._last_tracks_text = tracks_text
            self._detail_values["tracks"].setText(tracks_text)

        subtitle_value = engine.subtitle_text
        if subtitle_value:
            self._detail_values["subtitle"].setText(" / ".join(subtitle_value.splitlines()))
        elif engine.subtitle_paths:
            self._detail_values["subtitle"].setText(t("lab.subtitle.no_cue"))
        else:
            self._detail_values["subtitle"].setText(t("lab.subtitle.no_track"))

        log_lines = engine.log_lines(8)
        if self._error_message is not None:
            log_lines = [*log_lines, f"[error] {self._error_message}"]
        log_text = "\n".join(log_lines[-9:])
        if log_text != self._last_log_text:
            self._last_log_text = log_text
            self._log_view.setPlainText(log_text)
            scrollbar = self._log_view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def _tracks_text(self) -> str:
        t = self._t
        engine = self._engine
        if engine is None:
            return t("lab.tracks.empty")
        labels = {
            "video": t("lab.track.video"),
            "audio": t("lab.track.audio"),
            "sub": t("lab.track.sub"),
        }
        lines: list[str] = []
        for track in engine.tracks:
            if not track.get("selected"):
                continue
            kind = str(track.get("type", ""))
            parts = [labels.get(kind, kind), str(track.get("codec") or track.get("decoder") or "?")]
            if kind == "video":
                width, height = track.get("demux-w"), track.get("demux-h")
                if width and height:
                    parts.append(f"{width}×{height}")
            elif kind == "audio":
                channels, samplerate = track.get("audio-channels"), track.get("demux-samplerate")
                if channels:
                    parts.append(f"{channels}ch")
                if samplerate:
                    parts.append(f"{samplerate}Hz")
            elif kind == "sub" and track.get("external"):
                parts.append(t("lab.track.external"))
            lines.append(" · ".join(parts))
        return "\n".join(lines) if lines else t("lab.tracks.empty")

    # ------------------------------------------------------------------ lifecycle
    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        if hasattr(self, "_timer"):
            self._timer.stop()
        if self._engine is not None:
            self._engine.close()
        super().closeEvent(event)

    def _center_on_screen(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.resize(min(self.width(), available.width()), min(self.height(), available.height()))
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/playback_lab.py",
        description="Run the synthetic stage-2 playback validation window.",
    )
    parser.add_argument(
        "--media-dir",
        type=Path,
        default=None,
        help="Folder for synthetic samples (default: .local/validation-media)",
    )
    parser.add_argument(
        "--regenerate",
        action="store_true",
        help="Regenerate synthetic video/audio files before opening the lab",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Open the playback lab, generating its synthetic samples when needed."""
    arguments = _argument_parser().parse_args(list(argv) if argv is not None else None)
    app = QApplication([sys.argv[0]])
    app.setApplicationName("MediaLibraryPlaybackLab")
    app.setOrganizationName("MediaLibrary")
    app.setApplicationVersion(__version__)
    apply_app_style(app)

    try:
        context = bootstrap()
    except Exception as exc:
        logger.exception("Playback lab startup failed")
        QMessageBox.critical(
            None,
            "Media Library",
            f"Playback Lab could not start.\n\n无法启动播放验证。\n\n{exc}",
        )
        return 1

    t = context.translator.tr
    try:
        media = generate_validation_media(arguments.media_dir, overwrite=arguments.regenerate)
    except Exception as exc:
        logger.exception("Synthetic validation media could not be generated")
        QMessageBox.critical(
            None,
            t("lab.window_title"),
            t("lab.media_error", detail=str(exc)),
        )
        return 1

    try:
        window = PlaybackLabWindow(context, media)
    except PlaybackUnavailable as exc:
        logger.exception("libmpv runtime is unavailable")
        QMessageBox.critical(
            None,
            t("lab.window_title"),
            t("lab.unavailable", detail=str(exc)),
        )
        return 1

    window.show()
    exit_code = app.exec()
    logger.info("Playback Lab exited with code %s", exit_code)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
