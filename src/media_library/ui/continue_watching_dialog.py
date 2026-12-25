"""Dialog listing unfinished playback positions ("continue watching")."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ..playback.positions import ResumablePlayback
from .dialog_base import PositionPickerDialog
from .formatting import format_clock, format_local_time

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from ..app import AppContext

logger = logging.getLogger(__name__)


class ContinueWatchingDialog(PositionPickerDialog):
    """Show resumable items; ``selected_item_id`` is set when one is opened.

    The dialog only reads the local database. Entries that are missing,
    already finished, on offline roots, or outside the normal resume range
    are not listed. Accepting the dialog never starts playback itself: the
    caller (the main window) reveals the chosen item in the library.
    """

    I18N_PREFIX = "continue.watching"
    DIALOG_OBJECT_NAME = "continueWatchingDialog"
    LIST_OBJECT_NAME = "continueWatchingList"
    TWO_LINE_ROWS = True

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        self.selected_item_id: int | None = None
        super().__init__(context, parent)

    # ------------------------------------------------------------------ data
    def _load_entries(self) -> None:
        try:
            roots = {root.id: root.online for root in self._context.library.list_roots()}
            self.entries = self._context.playback_positions.resumable(roots=roots)
        except Exception as exc:
            logger.exception("Could not load resumable playback positions")
            self.entries = []
            self.load_error = str(exc)

    def _entry_text(self, entry: ResumablePlayback) -> str:
        return self._t(
            "continue.watching.entry",
            title=entry.title,
            percent=f"{entry.percent:.0f}",
            position=format_clock(entry.position_seconds),
            duration=format_clock(entry.duration_seconds),
            updated=format_local_time(entry.updated_at),
        )

    def _entry_tooltip(self, entry: ResumablePlayback) -> str:
        return entry.media_relative_path

    def _entry_data(self, index: int, entry: ResumablePlayback) -> int:
        return entry.item_id

    def _entry_identity(self, entry: ResumablePlayback) -> int:
        return entry.item_id

    def _current_entry(self) -> ResumablePlayback | None:
        value = self._current_data()
        for entry in self.entries:
            if entry.item_id == value:
                return entry
        return None

    def _accept_entry(self, entry: ResumablePlayback) -> None:
        self.selected_item_id = entry.item_id

    def _on_empty(self) -> None:
        self._summary_label.setText(self._t("continue.watching.summary_empty"))
