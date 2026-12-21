"""Thin, testable wrapper around libmpv for embedded playback."""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .runtime import PlaybackError, PlaybackUnavailable, load_mpv_module

logger = logging.getLogger(__name__)

SUBTITLE_DELAY_LIMIT_SECONDS = 60.0
SUBTITLE_FONT_SIZE_RANGE = (16.0, 120.0)
SUBTITLE_OUTLINE_RANGE = (0.0, 12.0)
REPLAYGAIN_MODES: tuple[str, ...] = ("off", "track", "album")
_REPLAYGAIN_TO_MPV = {"off": "no", "track": "track", "album": "album"}
_UNSAFE_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
SCREENSHOT_WAIT_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class Chapter:
    """One chapter entry reported by libmpv's ``chapter-list`` property."""

    index: int
    title: str
    time: float


def _safe_stem(stem: str) -> str:
    cleaned = _UNSAFE_FILENAME.sub("_", stem).strip(" .")
    return cleaned[:80] or "screenshot"


_WINDOWS_TO_LOGGING = {
    "fatal": logging.ERROR,
    "error": logging.ERROR,
    "warn": logging.WARNING,
    "info": logging.INFO,
    "v": logging.DEBUG,
    "debug": logging.DEBUG,
    "trace": logging.DEBUG,
}


class MpvEngine:
    """One embedded libmpv instance bound to a native window handle.

    Stage 2 intentionally exposes only the narrow surface needed by the
    playback validation: synchronous local loading, pause, seek, track
    inspection and clean shutdown. Session tracking will be layered on top in
    stage 4.
    """

    def __init__(
        self,
        window_id: int | None = None,
        *,
        extra_options: Mapping[str, Any] | None = None,
        loglevel: str = "info",
    ) -> None:
        mpv = load_mpv_module()
        self._closed = False
        self._media_path: Path | None = None
        self._subtitles: tuple[Path, ...] = ()
        self._logs: deque[str] = deque(maxlen=160)
        self._log_lock = threading.Lock()
        self._player = None

        options: dict[str, Any] = {
            "input_default_bindings": False,
            "input_vo_keyboard": False,
            "osc": False,
            "ytdl": False,
            "terminal": False,
            "loglevel": loglevel,
            "log_handler": self._on_mpv_log,
            "hwdec": "auto-safe",
            "sub_auto": "no",
            "sub_font": "Microsoft YaHei",
            "sub_font_size": 44,
            "volume": 100,
        }
        if window_id is not None:
            options["wid"] = str(window_id)
        if extra_options:
            options.update(extra_options)
        try:
            self._player = mpv.MPV(**options)
        except Exception as exc:
            raise PlaybackUnavailable(f"Could not initialize libmpv: {exc}") from exc
        self.version = str(self._player.mpv_version)
        logger.info("Embedded libmpv ready: %s", self.version)

    # ------------------------------------------------------------------ logging
    def _on_mpv_log(self, level: str, prefix: str, text: str) -> None:
        line = f"{prefix}: {text}".strip() if prefix else text.strip()
        if not line:
            return
        with self._log_lock:
            self._logs.append(f"[{level}] {line}")
        logger.log(_WINDOWS_TO_LOGGING.get(level, logging.DEBUG), "libmpv %s", line)

    def log_lines(self, limit: int = 12) -> list[str]:
        with self._log_lock:
            return list(self._logs)[-limit:]

    # ------------------------------------------------------------------ state
    @property
    def media_path(self) -> Path | None:
        return self._media_path

    @property
    def subtitle_paths(self) -> tuple[Path, ...]:
        return self._subtitles

    @property
    def time_pos(self) -> float | None:
        if self._closed or self._player is None:
            return None
        try:
            value = self._player.time_pos
        except Exception:
            return None
        return float(value) if value is not None else None

    @property
    def duration(self) -> float | None:
        if self._closed or self._player is None:
            return None
        try:
            value = self._player.duration
        except Exception:
            return None
        return float(value) if value is not None else None

    @property
    def paused(self) -> bool:
        if self._closed or self._player is None:
            return False
        try:
            return bool(self._player.pause)
        except Exception:
            return False

    @property
    def core_idle(self) -> bool:
        if self._closed or self._player is None:
            return True
        try:
            return bool(self._player.core_idle)
        except Exception:
            return True

    @property
    def ended(self) -> bool:
        """True after a loaded clip reaches EOF (mpv clears time-pos there)."""
        return (
            self._media_path is not None
            and not self.paused
            and self.core_idle
            and self.time_pos is None
        )

    @property
    def volume(self) -> int:
        if self._closed or self._player is None:
            return 0
        try:
            return max(0, min(100, int(round(float(self._player.volume)))))
        except Exception:
            return 0

    @property
    def muted(self) -> bool:
        if self._closed or self._player is None:
            return False
        try:
            return bool(self._player.mute)
        except Exception:
            return False

    @property
    def speed(self) -> float:
        if self._closed or self._player is None:
            return 1.0
        try:
            return float(self._player.speed)
        except Exception:
            return 1.0

    @property
    def tracks(self) -> tuple[dict[str, Any], ...]:
        if self._closed or self._player is None:
            return ()
        try:
            return tuple(dict(track) for track in (self._player.track_list or ()))
        except Exception:
            return ()

    def selected_tracks(self, kind: str) -> list[dict[str, Any]]:
        return [
            track for track in self.tracks if track.get("type") == kind and track.get("selected")
        ]

    @property
    def subtitle_text(self) -> str | None:
        """Current displayed subtitle text, or None when no cue is visible."""
        if self._closed or self._player is None:
            return None
        try:
            value = self._player.sub_text
        except Exception:
            return None
        return str(value) if value is not None else None

    @property
    def sub_delay(self) -> float:
        """Subtitle delay in seconds (positive shows subtitles later)."""
        if self._closed or self._player is None:
            return 0.0
        try:
            value = self._player.sub_delay
        except Exception:
            return 0.0
        return float(value) if value is not None else 0.0

    @property
    def subtitle_font_size(self) -> float:
        if self._closed or self._player is None:
            return 0.0
        try:
            value = self._player.sub_font_size
        except Exception:
            return 0.0
        return float(value) if value is not None else 0.0

    @property
    def subtitle_outline(self) -> float:
        if self._closed or self._player is None:
            return 0.0
        try:
            value = self._player.sub_border_size
        except Exception:
            return 0.0
        return float(value) if value is not None else 0.0

    @property
    def replaygain(self) -> str:
        if self._closed or self._player is None:
            return "off"
        try:
            value = self._player.replaygain
        except Exception:
            return "off"
        if value in (None, False, "no", "off", "false", "False"):
            return "off"
        text = str(value).lower()
        return text if text in REPLAYGAIN_MODES else "off"

    @property
    def chapters(self) -> tuple[Chapter, ...]:
        """Chapters reported for the loaded file, in playback order."""
        if self._closed or self._player is None:
            return ()
        try:
            raw = self._player.chapter_list
        except Exception:
            return ()
        chapters: list[Chapter] = []
        for entry in raw or ():
            if not isinstance(entry, Mapping):
                continue
            try:
                start = max(0.0, float(entry.get("time", 0.0) or 0.0))
            except (TypeError, ValueError):
                continue
            title = str(entry.get("title") or "").strip()
            chapters.append(Chapter(index=len(chapters), title=title, time=start))
        return tuple(chapters)

    @property
    def chapter_index(self) -> int | None:
        if self._closed or self._player is None:
            return None
        try:
            value = self._player.chapter
        except Exception:
            return None
        if value is None or isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _require_player(self):
        if self._closed or self._player is None:
            raise PlaybackError("The playback engine is closed.")
        return self._player

    # ------------------------------------------------------------------ actions
    def load(
        self,
        media_path: Path | str,
        subtitle_paths: Iterable[Path | str] = (),
        *,
        timeout: float = 10.0,
    ) -> None:
        """Load a local clip, add optional external subtitles, and start playing."""
        player = self._require_player()
        media = Path(media_path).expanduser().resolve()
        subtitles = tuple(Path(path).expanduser().resolve() for path in subtitle_paths)
        if not media.is_file():
            raise PlaybackError(f"Media file does not exist: {media}")
        for subtitle in subtitles:
            if not subtitle.is_file():
                raise PlaybackError(f"Subtitle file does not exist: {subtitle}")

        self._media_path = None
        self._subtitles = ()
        try:
            # Register the waiter before calling loadfile so the event cannot be missed.
            with player.prepare_and_wait_for_event("file-loaded", timeout=timeout):
                player.loadfile(str(media), "replace")
            for subtitle in subtitles:
                player.sub_add(str(subtitle), "select")
            if subtitles:
                player.wait_for_property(
                    "track-list",
                    lambda tracks: (
                        sum(
                            1
                            for track in tracks
                            if track.get("type") == "sub" and track.get("external")
                        )
                        >= len(subtitles)
                    ),
                    timeout=5.0,
                )
            # A previous clip may have been paused; every explicit load starts playing.
            player.pause = False
        except Exception as exc:
            logger.exception("Could not load media %s", media)
            raise PlaybackError(f"Could not load media: {media.name}: {exc}") from exc
        self._media_path = media
        self._subtitles = subtitles
        logger.info(
            "Loaded %s (%s); external subtitles: %s",
            media.name,
            ", ".join(
                f"{track.get('type')}:{track.get('codec')}"
                for track in self.tracks
                if track.get("selected")
            ),
            ", ".join(subtitle.name for subtitle in subtitles) or "none",
        )

    def play(self) -> None:
        player = self._require_player()
        player.pause = False

    def pause(self) -> None:
        player = self._require_player()
        player.pause = True

    def toggle_pause(self) -> bool:
        """Toggle between playing and paused; return the resulting paused state."""
        player = self._require_player()
        new_state = not bool(player.pause)
        player.pause = new_state
        return new_state

    def set_volume(self, volume: int) -> int:
        """Set the player volume to 0-100 and return the clamped value."""
        player = self._require_player()
        clamped = max(0, min(100, int(round(float(volume)))))
        player.volume = clamped
        return clamped

    def set_muted(self, muted: bool) -> None:
        player = self._require_player()
        player.mute = bool(muted)

    def toggle_mute(self) -> bool:
        """Toggle audio mute and return the new muted state."""
        player = self._require_player()
        new_state = not bool(player.mute)
        player.mute = new_state
        return new_state

    def set_speed(self, speed: float) -> float:
        """Set playback rate (0.25x–4.0x) and return the clamped value."""
        player = self._require_player()
        clamped = max(0.25, min(4.0, float(speed)))
        player.speed = clamped
        return clamped

    def set_track(self, kind: str, track_id: int | None) -> None:
        """Select an audio track, or a subtitle track (None disables subtitles)."""
        if kind not in {"audio", "sub"}:
            raise ValueError(f"Unsupported track kind: {kind}")
        player = self._require_player()
        prop = "aid" if kind == "audio" else "sid"
        value: int | str = "no" if track_id is None else int(track_id)
        setattr(player, prop, value)

    def set_ab_loop(self, start_seconds: float, end_seconds: float) -> None:
        """Loop between two absolute timestamps (A must precede B)."""
        player = self._require_player()
        start = max(0.0, float(start_seconds))
        end = float(end_seconds)
        if not (start < end):
            raise ValueError("A-B loop requires A to be earlier than B")
        player.ab_loop_a = start
        player.ab_loop_b = end

    def clear_ab_loop(self) -> None:
        player = self._require_player()
        player.ab_loop_a = "no"
        player.ab_loop_b = "no"

    def set_sub_delay(self, seconds: float) -> float:
        """Shift subtitle timing within ±60 s and return the clamped value."""
        player = self._require_player()
        value = float(seconds)
        if not math.isfinite(value):
            raise ValueError("Subtitle delay must be a finite number")
        clamped = max(-SUBTITLE_DELAY_LIMIT_SECONDS, min(SUBTITLE_DELAY_LIMIT_SECONDS, value))
        player.sub_delay = clamped
        return clamped

    def set_subtitle_font_size(self, size: float) -> float:
        """Set the plain-text subtitle font size (16–120) and return the clamped value."""
        player = self._require_player()
        value = float(size)
        if not math.isfinite(value):
            raise ValueError("Subtitle font size must be a finite number")
        low, high = SUBTITLE_FONT_SIZE_RANGE
        clamped = max(low, min(high, value))
        player.sub_font_size = clamped
        return clamped

    def set_subtitle_outline(self, size: float) -> float:
        """Set the subtitle outline width (0–12) and return the clamped value."""
        player = self._require_player()
        value = float(size)
        if not math.isfinite(value):
            raise ValueError("Subtitle outline must be a finite number")
        low, high = SUBTITLE_OUTLINE_RANGE
        clamped = max(low, min(high, value))
        player.sub_border_size = clamped
        return clamped

    def set_replaygain(self, mode: str) -> str:
        """Apply ReplayGain processing: ``off``, ``track`` or ``album``."""
        if mode not in REPLAYGAIN_MODES:
            raise ValueError(f"Unsupported ReplayGain mode: {mode!r}")
        player = self._require_player()
        player.replaygain = _REPLAYGAIN_TO_MPV[mode]
        return mode

    def set_chapter(self, index: int) -> None:
        """Jump to the chapter at *index* (zero-based)."""
        chapters = self.chapters
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(chapters):
            raise ValueError(f"Chapter index out of range: {index!r}")
        player = self._require_player()
        try:
            player.chapter = index
        except Exception as exc:
            raise PlaybackError(f"Could not switch to chapter {index + 1}: {exc}") from exc

    def save_screenshot(self, directory: Path | str) -> Path:
        """Write a PNG of the current video frame (with subtitles) into *directory*."""
        if self._media_path is None:
            raise PlaybackError("No media is loaded.")
        player = self._require_player()
        target_dir = Path(directory).expanduser()
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PlaybackError(f"Could not create screenshot folder: {exc}") from exc
        stem = _safe_stem(self._media_path.stem)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = target_dir / f"{stem}_{stamp}.png"
        counter = 2
        while target.exists():
            target = target_dir / f"{stem}_{stamp}_{counter}.png"
            counter += 1
        try:
            player.command("screenshot-to-file", str(target), "subtitles")
        except Exception as exc:
            raise PlaybackError(f"Could not save screenshot: {exc}") from exc
        deadline = time.monotonic() + SCREENSHOT_WAIT_SECONDS
        while time.monotonic() < deadline:
            try:
                if target.is_file() and target.stat().st_size > 0:
                    logger.info("Screenshot saved: %s", target)
                    return target
            except OSError:
                pass
            time.sleep(0.02)
        raise PlaybackError("Could not save screenshot: no image was written.")

    def seek(self, seconds: float) -> None:
        """Seek to an absolute timestamp, clamped to the clip duration."""
        player = self._require_player()
        target = max(0.0, float(seconds))
        duration = self.duration
        if duration is not None:
            target = min(target, max(0.0, duration - 0.05))
        player.command("seek", target, "absolute+exact")

    def seek_relative(self, delta_seconds: float) -> None:
        player = self._require_player()
        current = self.time_pos
        if current is None:
            # After EOF, advance relative to the end so "back" still works.
            current = self.duration if self.ended and self.duration is not None else 0.0
        was_ended = self.ended
        self.seek(current + float(delta_seconds))
        if was_ended:
            player.pause = False

    def stop(self) -> None:
        player = self._require_player()
        player.command("stop")
        self._media_path = None
        self._subtitles = ()

    def close(self) -> None:
        """Synchronously destroy the libmpv instance and its event thread."""
        if self._closed:
            return
        self._closed = True
        player, self._player = self._player, None
        if player is not None:
            try:
                player.terminate()
            except Exception:
                logger.exception("Error while terminating libmpv")
        self._media_path = None
        self._subtitles = ()
        logger.info("Embedded libmpv terminated")

    def __enter__(self) -> MpvEngine:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        del exc_type, exc, traceback
        self.close()
