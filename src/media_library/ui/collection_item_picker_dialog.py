"""Searchable item picker used by the virtual collections dialog.

Split out of :mod:`media_library.ui.collections_dialog` so the picker and the
collection manager each live in their own module. ``collections_dialog`` still
re-exports :class:`CollectionItemPickerDialog` for existing callers and tests.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import Translator
from ..library import FOLDER_CATEGORIES, LibraryError
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield, set_text_tone

if TYPE_CHECKING:
    from ..library import LibraryItem, LibraryService

logger = logging.getLogger(__name__)


class CollectionItemPickerDialog(CenteredDialog):
    """Searchable checkable picker over library items not already in a collection.

    The caller passes the ids that already belong to the current collection;
    they are hidden because adding them again would be a no-op.  Items that
    belong to *other* collections stay selectable, which is what makes a single
    item able to join several collections.
    """

    def __init__(
        self,
        library: LibraryService,
        existing_item_ids: Iterable[int] = (),
        translator: Translator | None = None,
        parent: QWidget | None = None,
        *,
        allowed_item_ids: Iterable[int] | None = None,
        description_override: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._t = (translator or Translator()).tr
        self._library = library
        self._existing_ids = {int(item_id) for item_id in existing_item_ids}
        self._allowed_ids = (
            {int(item_id) for item_id in allowed_item_ids} if allowed_item_ids is not None else None
        )
        self._description_override = description_override
        self._items: list[LibraryItem] = []
        self._shown = 0
        self._load_failed = False

        self.setObjectName("collectionItemPickerDialog")
        self.setWindowTitle(self._t("collections.picker.title"))
        self.setModal(True)
        self.setMinimumSize(640, 520)
        self.resize(760, 620)
        self._build_ui()
        polish_endfield(self)
        self._load_items()
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._header = DialogHeader(
            self,
            eyebrow=t("collections.picker.badge"),
            title=t("collections.picker.title"),
            description=self._description_override or t("collections.picker.description"),
        )
        self._header.add_to(layout)
        layout.addSpacing(12)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._search_edit = QLineEdit(self)
        self._search_edit.setObjectName("collectionPickerSearch")
        self._search_edit.setPlaceholderText(t("collections.picker.search.placeholder"))
        self._search_edit.setAccessibleName(t("collections.picker.search.accessible"))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._apply_filter)
        search_row.addWidget(self._search_edit, 1)
        self._select_all_button = self._make_button("secondaryButton", self._select_all)
        search_row.addWidget(self._select_all_button)
        self._select_none_button = self._make_button("secondaryButton", self._select_none)
        search_row.addWidget(self._select_none_button)
        layout.addLayout(search_row)
        layout.addSpacing(8)

        self._count_label = QLabel(self)
        self._count_label.setObjectName("collectionPickerCount")
        self._count_label.setWordWrap(True)
        set_text_tone(self._count_label, "muted")
        layout.addWidget(self._count_label)
        layout.addSpacing(8)

        self._items_list = QListWidget(self)
        self._items_list.setObjectName("collectionPickerItems")
        self._items_list.setMinimumHeight(260)
        self._items_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._items_list.setWordWrap(True)
        self._items_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._items_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._items_list.setAccessibleName(t("collections.picker.list.accessible"))
        self._items_list.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._items_list, 1)
        layout.addSpacing(8)

        self._message_label = QLabel(self)
        self._message_label.setObjectName("collectionPickerMessage")
        self._message_label.setWordWrap(True)
        layout.addWidget(self._message_label)
        layout.addSpacing(12)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self._cancel_button = self._make_button("secondaryButton", self.reject)
        footer.addWidget(self._cancel_button)
        self._add_button = self._make_button("primaryButton", self.accept)
        self._add_button.setEnabled(False)
        footer.addWidget(self._add_button)
        layout.addLayout(footer)

        self._select_all_button.setText(t("collections.picker.select_all"))
        self._select_none_button.setText(t("collections.picker.select_none"))
        self._cancel_button.setText(t("collections.picker.cancel"))
        self._add_button.setText(t("collections.picker.add"))
        self._message_label.setText(t("collections.picker.hint"))
        set_text_tone(self._message_label, "muted")
        self._count_label.setText(t("collections.picker.count", checked=0, shown=0, total=0))

    # ------------------------------------------------------------------ loading and filtering
    def _load_items(self) -> None:
        t = self._t
        try:
            all_items = list(self._library.list_items("all"))
        except (LibraryError, sqlite3.Error) as exc:
            logger.warning("Could not list library items for the collection picker: %s", exc)
            self._load_failed = True
            self._items = []
            self._items_list.blockSignals(True)
            self._items_list.clear()
            self._items_list.blockSignals(False)
            self._message_label.setText(t("collections.picker.load_failed", detail=str(exc)))
            set_text_tone(self._message_label, "attention")
            self._update_count()
            return
        self._items = [
            item
            for item in all_items
            if item.id not in self._existing_ids
            and (self._allowed_ids is None or item.id in self._allowed_ids)
        ]
        self._items_list.blockSignals(True)
        self._items_list.clear()
        for item in self._items:
            entry = QListWidgetItem(self._item_text(item))
            entry.setFlags(
                entry.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            entry.setData(Qt.ItemDataRole.UserRole, item.id)
            entry.setToolTip(item.relative_path)
            entry.setCheckState(Qt.CheckState.Unchecked)
            self._items_list.addItem(entry)
        self._items_list.blockSignals(False)
        self._apply_filter(self._search_edit.text())

    def _item_text(self, item: LibraryItem) -> str:
        title = item.effective_title
        if item.name and item.name != title:
            title = f"{title} / {item.name}"
        meta = [self._category_text(item.category), item.relative_path]
        if item.is_missing:
            meta.append(self._t("collections.member.missing"))
        return title + "\n" + " / ".join(meta)

    def _category_text(self, category: str) -> str:
        if category in FOLDER_CATEGORIES:
            return self._t(f"nav.{category}")
        return category

    def _apply_filter(self, text: str = "") -> None:
        t = self._t
        if self._load_failed:
            self._update_count()
            return
        query = (text or "").strip().casefold()
        shown = 0
        for row in range(self._items_list.count()):
            entry = self._items_list.item(row)
            item = self._items[row]
            haystack = "\n".join(
                (
                    item.effective_title or "",
                    item.title or "",
                    item.name or "",
                    item.relative_path or "",
                    item.category or "",
                )
            ).casefold()
            matched = not query or query in haystack
            entry.setHidden(not matched)
            if matched:
                shown += 1
        self._shown = shown
        if not self._items:
            self._message_label.setText(t("collections.picker.empty"))
        elif shown == 0:
            self._message_label.setText(
                t("collections.picker.empty_search", query=(text or "").strip())
            )
        else:
            self._message_label.setText(t("collections.picker.hint"))
        set_text_tone(self._message_label, "muted")
        self._update_count()

    def _update_count(self) -> None:
        checked = len(self.selected_item_ids())
        self._count_label.setText(
            self._t(
                "collections.picker.count",
                checked=checked,
                shown=self._shown,
                total=len(self._items),
            )
        )
        self._add_button.setEnabled(checked > 0)
        has_items = bool(self._items)
        self._select_all_button.setEnabled(has_items)
        self._select_none_button.setEnabled(has_items)

    def _visible_rows(self) -> list[int]:
        return [
            row
            for row in range(self._items_list.count())
            if not self._items_list.item(row).isHidden()
        ]

    def _set_visible_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self._items_list.blockSignals(True)
        for row in self._visible_rows():
            self._items_list.item(row).setCheckState(state)
        self._items_list.blockSignals(False)
        self._update_count()

    def _select_all(self) -> None:
        self._set_visible_checked(True)

    def _select_none(self) -> None:
        self._items_list.blockSignals(True)
        for row in range(self._items_list.count()):
            self._items_list.item(row).setCheckState(Qt.CheckState.Unchecked)
        self._items_list.blockSignals(False)
        self._update_count()

    def _on_item_changed(self, _entry: QListWidgetItem) -> None:
        self._update_count()

    # ------------------------------------------------------------------ results
    def selected_item_ids(self) -> list[int]:
        """Checked item ids in list order (including rows hidden by the search)."""
        ids: list[int] = []
        for row in range(self._items_list.count()):
            entry = self._items_list.item(row)
            if entry.checkState() != Qt.CheckState.Checked:
                continue
            value = entry.data(Qt.ItemDataRole.UserRole)
            if isinstance(value, int):
                ids.append(value)
        return ids
