"""Dialog listing unfinished reading positions ("continue reading")."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from ..reader import ReadingPosition, ReadingPositions
from .dialog_base import PositionPickerDialog
from .formatting import format_local_time

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from ..app import AppContext

logger = logging.getLogger(__name__)


class ContinueReadingDialog(PositionPickerDialog):
    """Show saved reading positions; ``selected_position`` is set when one is opened.

    The dialog only reads the local database. Positions read to the end
    (99.5 % or more) are not listed. Accepting never opens a file itself: the
    caller (the main window) opens the chosen book in the reader.
    """

    FINISHED_PERCENT = 99.5
    LIMIT: int | None = None
    I18N_PREFIX = "continue.reading"
    DIALOG_OBJECT_NAME = "continueReadingDialog"
    LIST_OBJECT_NAME = "continueReadingList"
    TWO_LINE_ROWS = True

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        self.selected_position: ReadingPosition | None = None
        super().__init__(context, parent)

    # ------------------------------------------------------------------ data
    def _load_entries(self) -> None:
        try:
            positions = ReadingPositions(self._context.database)
            recent = positions.list_recent(limit=None)
        except Exception as exc:
            logger.exception("Could not load reading positions")
            self.entries = []
            self.load_error = str(exc)
            return
        self.entries = [entry for entry in recent if entry.percent < self.FINISHED_PERCENT]

    def _entry_title(self, entry: ReadingPosition) -> str:
        if entry.title:
            return entry.title
        return Path(entry.path_key).stem or entry.path_key

    def _entry_text(self, entry: ReadingPosition) -> str:
        return self._t(
            "continue.reading.entry",
            title=self._entry_title(entry),
            percent=f"{entry.percent:.0f}",
            updated=format_local_time(entry.updated_at),
        )

    def _entry_tooltip(self, entry: ReadingPosition) -> str:
        return entry.relative_path or entry.path_key

    def _entry_identity(self, entry: ReadingPosition) -> str:
        return entry.path_key

    def _accept_entry(self, entry: ReadingPosition) -> None:
        self.selected_position = entry
