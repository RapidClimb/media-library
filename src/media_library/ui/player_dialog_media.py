"""Behavioural mixin extracted from PlayerDialog (player_dialog.py)."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QListWidgetItem

from ..playback.engine import MpvEngine
from ..playback.lrc import LyricsTimeline, find_lrc_file, read_lrc
from ..playback.volumes import DEFAULT_VOLUME
from ..settings import REPLAYGAIN_MODES, SUBTITLE_FONT_SIZE_RANGE, SUBTITLE_OUTLINE_RANGE
from .formatting import format_clock


class PlayerDialogMediaMixin:
    """Methods of PlayerDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        REPLAYGAIN_ORDER: Any
        SLEEP_TIMER_MINUTES: tuple
        SUBTITLE_DELAY_LIMIT: float
        _active_lyric_index: Any
        _audio_playlist: Any
        _context: Any
        _current_volume_path: Path | None
        _engine: MpvEngine | None
        _lyrics: Any
        _lyrics_empty: Any
        _lyrics_list: Any
        _lyrics_panel: Any
        _mute_button: Any
        _pending_volume_value: int | None
        _replaygain_button: Any
        _replaygain_mode: Any
        _seek_to: Any
        _set_icon_button: Any
        _side_layout: Any
        _sleep_button: Any
        _sleep_deadline: float | None
        _sleep_minutes: int | None
        _sleep_status_label: Any
        _sleep_status_text: Any
        _stop_playback: Any
        _subtitle_delay: Any
        _subtitle_delay_reset: Any
        _subtitle_delay_value: Any
        _subtitle_font_size: Any
        _subtitle_outline: Any
        _subtitle_outline_value: Any
        _subtitle_size_value: Any
        _t: Any
        _volume_slider: Any
        _volume_store: Any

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


logger = logging.getLogger(__name__)
