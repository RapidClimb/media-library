"""Game launch tracking, play sessions and the play-history entry point."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)

from ..games import (
    DEFAULT_TRACKING_MODE,
    GameError,
    GameProcessSession,
    LaunchTarget,
    count_processes_by_name,
    count_processes_in_directory,
    is_game_launch_candidate,
    launch_game_process,
    list_processes,
)
from ..library import LibraryItem
from .dialog_utils import exec_and_release
from .features.common.error_presenter import ErrorPresenter
from .formatting import format_clock, format_local_time
from .game_actions_dialog import GameActionsDialog
from .game_fullscreen_dialog import GameFullscreenDialog
from .game_history_dialog import GameHistoryDialog
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import MIXED_VIEW

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _ActiveGame:
    item_id: int
    title: str
    started_at: str
    started_monotonic: float
    executable_relative_path: str | None
    process: GameProcessSession
    tracking_mode: str = DEFAULT_TRACKING_MODE
    action_id: int | None = None
    action_name: str | None = None
    executable_name: str = ""
    tracking_directory: str | None = None

    def elapsed(self) -> float:
        return max(0.0, time.monotonic() - self.started_monotonic)


class GamesMixin(MainWindowMixinBase):
    """Game launch tracking, play sessions and the play-history entry point."""

    def _game_activity_text(self, item: LibraryItem) -> str:
        t = self._t
        stats = self._games.stats(item.id)
        active = self._active_games.get(item.id)
        lines: list[str] = []
        elapsed = active.elapsed() if active is not None else 0.0
        if active is not None:
            lines.append(t("game.activity.running", value=format_clock(elapsed)))
        if active is not None:
            last_started = format_local_time(active.started_at)
        elif stats.last_started_at:
            last_started = format_local_time(stats.last_started_at)
        else:
            last_started = t("game.never")
        lines.append(t("game.last_started", value=last_started))
        lines.append(
            t(
                "game.total_played",
                value=format_clock(stats.total_seconds + elapsed),
            )
        )
        return "\n".join(lines)

    def _update_game_status_label(self) -> None:
        active_games = list(self._active_games.values())
        if not active_games:
            self._game_status_label.clear()
            self._game_status_label.hide()
            return
        if len(active_games) == 1:
            game = active_games[0]
            text = self._t(
                "game.status.running_one",
                title=game.title,
                elapsed=format_clock(game.elapsed()),
            )
        else:
            longest = max(game.elapsed() for game in active_games)
            text = self._t(
                "game.status.running_many",
                count=len(active_games),
                elapsed=format_clock(longest),
            )
        self._game_status_label.setText(text)
        self._game_status_label.show()

    def _choose_game_executable_clicked(self) -> None:
        if self._current_item is not None:
            self._choose_game_executable(self._current_item)

    def _open_game_actions(self) -> None:
        item = self._current_item
        if item is None or item.category != "games" or item.kind != "folder":
            return
        dialog = GameActionsDialog(self._games, item, self._translator, self)
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _choose_game_executable(self, item: LibraryItem) -> LaunchTarget | None:
        t = self._t
        if item.category != "games" or item.kind != "folder" or item.availability != "available":
            return None
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            t("game.choose.title"),
            item.full_path,
            t("game.choose.filter"),
        )
        if not selected:
            return None
        try:
            target = self._games.set_target(item, Path(selected))
        except GameError:
            logger.exception("Could not set game executable for %s", item.full_path)
            QMessageBox.warning(self, t("game.choose.title"), t("game.choose.invalid"))
            return None
        self._reload_items(preserve_selection=True)
        return target

    def _launch_game_item(self, item: LibraryItem) -> None:
        t = self._t
        if item.category != "games" or item.id in self._active_games:
            return
        target = self._games.target_for_item(item)
        if target is None and item.kind == "folder":
            target = self._choose_game_executable(item)
            if target is None:
                return
        if target is None:
            if is_game_launch_candidate(item):
                QMessageBox.warning(self, t("game.launch.failed_title"), t("game.choose.invalid"))
            return
        try:
            process = launch_game_process(
                target.path,
                arguments=target.arguments,
                cwd=target.working_directory,
            )
        except Exception as exc:
            logger.exception("Could not launch game %s", target.path)
            ErrorPresenter(t).present(
                exc,
                parent=self,
                title=t("game.launch.failed_title"),
                message_key="game.launch.failed_message",
                retry=lambda: self._launch_game_item(item),
            )
            return
        active = _ActiveGame(
            item_id=item.id,
            title=item.effective_title,
            started_at=datetime.now(UTC).isoformat(timespec="microseconds"),
            started_monotonic=time.monotonic(),
            executable_relative_path=target.relative_path,
            process=process,
            tracking_mode=target.tracking_mode,
            action_id=target.action_id,
            action_name=target.action_name or None,
            executable_name=target.path.name,
            # "directory" tracking watches the executable's own folder; the
            # working directory is only the launched process's cwd and may be
            # a subfolder that does not contain the executable.
            tracking_directory=str(target.path.parent),
        )
        self._active_games[item.id] = active
        logger.info(
            "Game launched: item=%s title=%s pid=%s executable=%s",
            item.id,
            item.effective_title,
            process.pid,
            target.path,
        )
        if not self._game_timer.isActive():
            self._game_timer.start()
        self._update_game_status_label()
        self._reload_items(preserve_selection=True)

    def _finish_game_session(
        self,
        active: _ActiveGame,
        *,
        now_monotonic: float | None = None,
        now_utc: datetime | None = None,
    ) -> None:
        if active.item_id not in self._active_games:
            return
        now_mono = time.monotonic() if now_monotonic is None else now_monotonic
        now_dt = datetime.now(UTC) if now_utc is None else now_utc
        duration = max(0.0, now_mono - active.started_monotonic)
        ended_at = now_dt.isoformat(timespec="microseconds")
        try:
            exit_code = active.process.exit_code()
        except Exception:
            logger.exception("Could not read exit code for game '%s'", active.title)
            exit_code = None
        try:
            self._games.record_session(
                active.item_id,
                active.started_at,
                ended_at,
                duration,
                active.executable_relative_path,
                exit_code,
            )
        except Exception:
            logger.exception("Could not record game session for '%s'", active.title)
        finally:
            self._active_games.pop(active.item_id, None)
            try:
                active.process.close_tracking()
            except Exception:
                logger.exception("Could not close game tracking for '%s'", active.title)
        logger.info(
            "Game session ended: title=%s duration=%.3fs exit_code=%s",
            active.title,
            duration,
            exit_code,
        )

    def _tracked_process_count(self, active: _ActiveGame) -> int:
        """Alive process count for one active game, per its action's tracking mode."""
        mode = active.tracking_mode
        if mode == "original_process":
            return 0 if active.process.exit_code() is not None else 1
        if mode == "directory":
            processes = list_processes()
            return count_processes_in_directory(active.tracking_directory or "", processes)
        if mode == "process_name":
            processes = list_processes()
            return count_processes_by_name(active.executable_name, processes)
        return active.process.active_process_count()

    def _poll_games(self) -> None:
        if not self._active_games:
            self._game_timer.stop()
            self._update_game_status_label()
            return
        now_monotonic = time.monotonic()
        now_utc = datetime.now(UTC)
        finished = False
        for active in list(self._active_games.values()):
            try:
                remaining = self._tracked_process_count(active)
            except Exception:
                logger.exception("Could not query tracked processes for game '%s'", active.title)
                remaining = 0
            if remaining <= 0:
                self._finish_game_session(active, now_monotonic=now_monotonic, now_utc=now_utc)
                finished = True
        if not self._active_games:
            self._game_timer.stop()
        self._update_game_status_label()
        if finished:
            self._reload_items(preserve_selection=True)
            if self._current_category == MIXED_VIEW:
                self._mixed_page.refresh(self._search_input.text())
        elif (
            self._current_item is not None
            and self._current_item.category == "games"
            and self._current_item.id in self._active_games
        ):
            self._detail_values["game_activity"].setText(
                self._game_activity_text(self._current_item)
            )

    def _open_game_history(self) -> None:
        item = self._current_item
        if item is None or item.category != "games":
            return
        dialog = GameHistoryDialog(self._games, item, self._translator, self)
        exec_and_release(dialog)

    def _open_game_fullscreen(self) -> None:
        """Open the full-screen game browser without launching anything automatically."""
        items = self._library.list_items(
            category="games",
            sort="title",
            include_mixed_hidden=True,
        )
        dialog = GameFullscreenDialog(
            self._context,
            items,
            self,
            launch_callback=self._launch_game_item,
            is_active=lambda item_id: item_id in self._active_games,
        )
        dialog.showFullScreen()
        try:
            exec_and_release(dialog)
        finally:
            self._reload_items(preserve_selection=True)
            self._update_game_status_label()
