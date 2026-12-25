"""Game completion-status detail control and session undo wiring."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtWidgets import QMessageBox

from ..game_progress import GAME_PROGRESS_STATUSES, GameProgressError
from ..library import LibraryItem
from ..undo import record_game_progress_change
from .formatting import format_local_time
from .main_window_base import MainWindowMixinBase

logger = logging.getLogger(__name__)


class GameProgressMixin(MainWindowMixinBase):
    """Shows and updates one game's status in the detail dossier."""

    def _set_game_progress_combo_data(self, combo: Any, value: str | None) -> None:
        combo.blockSignals(True)
        try:
            target = 0
            for index in range(combo.count()):
                if combo.itemData(index) == value:
                    target = index
                    break
            combo.setCurrentIndex(target)
        finally:
            combo.blockSignals(False)

    def _refresh_game_progress_combo_texts(self) -> None:
        combo = getattr(self, "_game_progress_combo", None)
        if combo is None:
            return
        current = combo.currentData()
        t = self._t
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(t("game.progress.unset"), None)
            for status in GAME_PROGRESS_STATUSES:
                combo.addItem(t(f"game.progress.status.{status}"), status)
        finally:
            combo.blockSignals(False)
        self._set_game_progress_combo_data(combo, current)

    def _populate_game_progress_field(self, item: LibraryItem) -> None:
        t = self._t
        field = self._detail_field_widgets["game_progress"]
        if item.category != "games":
            field.hide()
            self._set_detail_value("game_progress", "")
            return
        field.show()
        self._refresh_game_progress_combo_texts()
        combo = self._game_progress_combo
        combo.setEnabled(item.availability == "available")
        combo.setAccessibleName(t("game.progress.key"))
        combo.setToolTip(t("game.progress.tooltip"))
        record = self._context.game_progress.get(item.id)
        status = record.status if record is not None else None
        self._set_game_progress_combo_data(combo, status)
        status_text = (
            t(f"game.progress.status.{status}") if status is not None else t("game.progress.unset")
        )
        if record is not None:
            value = t(
                "game.progress.summary",
                status=status_text,
                time=format_local_time(record.updated_at),
            )
        else:
            value = status_text
        self._set_detail_value("game_progress", value, True)

    def _on_game_progress_combo_changed(self, index: int) -> None:
        if getattr(self, "_syncing_game_progress", False):
            return
        item = self._current_item
        if item is None or item.category != "games":
            return
        combo = self._game_progress_combo
        status = combo.itemData(index)
        if status is not None and status not in GAME_PROGRESS_STATUSES:
            return
        current = self._context.game_progress.status_for(item.id)
        if status == current:
            return
        self._set_game_progress_status(item, status)

    def _set_game_progress_status(self, item: LibraryItem, status: str | None) -> None:
        t = self._t
        self._syncing_game_progress = True
        try:
            try:
                result = self._context.game_progress.set_status(item.id, status)
            except GameProgressError as exc:
                logger.exception("Could not update game progress for item %s", item.id)
                key = f"game.progress.error.{exc.code}"
                QMessageBox.warning(self, t("game.progress.error_title"), t(key))
                self._populate_game_progress_field(item)
                return
            if result.success_count == 0:
                self._populate_game_progress_field(item)
                return
            receipt = record_game_progress_change(
                self._context.game_progress, self._context.undo, result
            )
            self._show_receipt(receipt)
            self._after_tag_change()
        finally:
            self._syncing_game_progress = False

    def _set_game_progress_from_controls(self, item: LibraryItem, status: str | None) -> None:
        """Programmatic entry used by tests and keyboard flows."""
        self._set_game_progress_status(item, status)
