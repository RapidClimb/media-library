"""Dialog choosing one readable book file inside a multi-book library item.

Brief: primary = the book file name with its saved reading percentage;
secondary = "尚未阅读" for unread files; one primary action ("阅读"); the list
uses the same 1 px rule / accent-fill selection as the other list dialogs.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ..reader import ReadableFile, ReadingPositions
from .dialog_base import PositionPickerDialog

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


class BookPickerDialog(PositionPickerDialog):
    """List the readable files of one item; ``selected`` is set when accepted."""

    I18N_PREFIX = "book.picker"
    DIALOG_OBJECT_NAME = "bookPickerDialog"
    LIST_OBJECT_NAME = "bookPickerList"

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        files: list[ReadableFile],
        parent: QWidget | None = None,
    ) -> None:
        self.item = item
        self.files: list[ReadableFile] = list(files)
        self.selected: ReadableFile | None = None
        super().__init__(context, parent)

    def _prepare(self) -> None:
        self._positions = ReadingPositions(self._context.database)
        self.entries = list(self.files)

    # ------------------------------------------------------------------ data
    def _status_text(self, entry: ReadableFile) -> str:
        try:
            position = self._positions.get_for_item(self.item.id, entry.relative_path)
        except Exception:
            logger.exception(
                "Could not read reading position for item %s (%s)",
                self.item.id,
                entry.relative_path,
            )
            position = None
        if position is None:
            return self._t("book.picker.unread")
        return self._t("reader.progress", percent=f"{position.percent:.0f}")

    def _entry_text(self, entry: ReadableFile) -> str:
        return self._t(
            "book.picker.entry", title=entry.relative_path, status=self._status_text(entry)
        )

    def _entry_tooltip(self, entry: ReadableFile) -> str:
        return str(entry.path)

    def _entry_identity(self, entry: ReadableFile) -> str:
        return entry.relative_path

    def _accept_entry(self, entry: ReadableFile) -> None:
        self.selected = entry

    def _empty_texts(self) -> tuple[str, str]:
        return self._t("book.picker.title"), self._t("book.picker.empty")
