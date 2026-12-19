"""Virtual collections dialog: collections, memberships, covers, and ratings.

Collections are virtual: this dialog only edits catalog rows through
:class:`~media_library.collections.CollectionService`.  It never moves, renames,
or deletes media files, and deleting a collection leaves every library item in
place.  The item picker lists all catalog items, so the same item can join any
number of collections.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..collections import (
    CollectionError,
    CollectionMember,
    CollectionRecord,
    CollectionService,
    CollectionStats,
)
from ..i18n import Translator
from ..library import FOLDER_CATEGORIES, LibraryError
from .dialog_base import CenteredDialog
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_clock

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem, LibraryService

logger = logging.getLogger(__name__)

__all__ = ["CollectionItemPickerDialog", "CollectionsDialog"]

_ERRORS = (CollectionError, sqlite3.Error)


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
    def _new_button(self, object_name: str, handler) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        heading = QVBoxLayout()
        heading.setSpacing(2)
        badge = QLabel(t("collections.picker.badge"), self)
        badge.setObjectName("eyebrow")
        title = QLabel(t("collections.picker.title"), self)
        title.setObjectName("dialogTitle")
        heading.addWidget(badge)
        heading.addWidget(title)
        layout.addLayout(heading)
        layout.addSpacing(6)

        description = QLabel(
            self._description_override or t("collections.picker.description"), self
        )
        description.setObjectName("dialogDescription")
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addSpacing(10)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._search_edit = QLineEdit(self)
        self._search_edit.setObjectName("collectionPickerSearch")
        self._search_edit.setPlaceholderText(t("collections.picker.search.placeholder"))
        self._search_edit.setAccessibleName(t("collections.picker.search.accessible"))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._apply_filter)
        search_row.addWidget(self._search_edit, 1)
        self._select_all_button = self._new_button("secondaryButton", self._select_all)
        search_row.addWidget(self._select_all_button)
        self._select_none_button = self._new_button("secondaryButton", self._select_none)
        search_row.addWidget(self._select_none_button)
        layout.addLayout(search_row)
        layout.addSpacing(8)

        self._count_label = QLabel(self)
        self._count_label.setObjectName("collectionPickerCount")
        self._count_label.setWordWrap(True)
        set_text_tone(self._count_label, "muted")
        layout.addWidget(self._count_label)
        layout.addSpacing(6)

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
        layout.addSpacing(10)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self._cancel_button = self._new_button("secondaryButton", self.reject)
        footer.addWidget(self._cancel_button)
        self._add_button = self._new_button("primaryButton", self.accept)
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


class CollectionsDialog(CenteredDialog):
    """Bilingual virtual collection manager: membership, cover, rating, CRUD."""

    def __init__(
        self,
        context: AppContext,
        parent: QWidget | None = None,
        *,
        initial_collection_id: int | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._library = context.library
        self._service = CollectionService(context.database)
        self._collections: list[CollectionRecord] = []
        self._members: list[CollectionMember] = []
        self._current_id: int | None = None

        self.setObjectName("collectionsDialog")
        self.setWindowTitle(self._t("collections.title"))
        self.setModal(True)
        self.setMinimumSize(1080, 760)
        self.resize(1260, 860)
        self._build_ui()
        polish_endfield(self)
        self._refresh_collections(select_id=initial_collection_id)
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ UI construction
    def _new_button(self, object_name: str, handler) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def _new_section_heading(self, text: str) -> QLabel:
        heading = QLabel(text, self)
        heading.setObjectName("sectionHeading")
        return heading

    def _new_list(
        self,
        object_name: str,
        min_height: int,
        *,
        multi_select: bool = False,
    ) -> QListWidget:
        view = QListWidget(self)
        view.setObjectName(object_name)
        view.setMinimumHeight(min_height)
        view.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
            if multi_select
            else QAbstractItemView.SelectionMode.SingleSelection
        )
        view.setWordWrap(True)
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return view

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(10)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        badge = QLabel(t("collections.badge"), self)
        badge.setObjectName("eyebrow")
        title = QLabel(t("collections.title"), self)
        title.setObjectName("dialogTitle")
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        self._refresh_button = self._new_button("secondaryButton", self._on_refresh_clicked)
        header.addWidget(self._refresh_button, 0, Qt.AlignmentFlag.AlignTop)
        self._close_button = self._new_button("secondaryButton", self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(6)

        description = QLabel(t("collections.description"), self)
        description.setObjectName("dialogDescription")
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(22)

        # Left column: create + collection list + delete.
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self._new_section_heading(t("collections.new.heading")))
        create_row = QHBoxLayout()
        create_row.setSpacing(8)
        self._new_name_edit = QLineEdit(self)
        self._new_name_edit.setObjectName("collectionNewName")
        self._new_name_edit.setPlaceholderText(t("collections.new_name.placeholder"))
        self._new_name_edit.setAccessibleName(t("collections.new_name.accessible"))
        self._new_name_edit.setClearButtonEnabled(True)
        self._new_name_edit.returnPressed.connect(self._on_create)
        create_row.addWidget(self._new_name_edit, 1)
        self._create_button = self._new_button("primaryButton", self._on_create)
        create_row.addWidget(self._create_button)
        left.addLayout(create_row)
        left.addSpacing(8)
        self._collections_heading_label = self._new_section_heading("")
        left.addWidget(self._collections_heading_label)
        self._collections_list = self._new_list("collectionsList", 240)
        self._collections_list.setMinimumWidth(320)
        self._collections_list.setAccessibleName(t("collections.list.accessible"))
        self._collections_list.currentRowChanged.connect(self._on_collection_selected)
        left.addWidget(self._collections_list, 1)
        self._empty_label = QLabel(t("collections.empty"), self)
        self._empty_label.setObjectName("collectionsEmpty")
        self._empty_label.setWordWrap(True)
        set_text_tone(self._empty_label, "muted")
        left.addWidget(self._empty_label)
        list_hint = QLabel(t("collections.list.hint"), self)
        list_hint.setObjectName("collectionsListHint")
        list_hint.setWordWrap(True)
        set_text_tone(list_hint, "muted")
        left.addWidget(list_hint)
        delete_row = QHBoxLayout()
        delete_row.setSpacing(8)
        delete_row.addStretch(1)
        self._delete_button = self._new_button("secondaryButton", self._on_delete)
        delete_row.addWidget(self._delete_button)
        left.addLayout(delete_row)
        body.addLayout(left, 0)

        # Right column: selected collection details + members.
        right = QVBoxLayout()
        right.setSpacing(6)
        self._detail_heading_label = self._new_section_heading(t("collections.detail.none"))
        right.addWidget(self._detail_heading_label)
        self._stats_label = QLabel(self)
        self._stats_label.setObjectName("collectionsStats")
        self._stats_label.setWordWrap(True)
        self._stats_label.setAccessibleName(t("collections.stats.accessible"))
        set_text_tone(self._stats_label, "muted")
        right.addWidget(self._stats_label)
        form_row = QHBoxLayout()
        form_row.setSpacing(8)
        self._name_label = QLabel(t("collections.name.label"), self)
        self._name_label.setObjectName("fieldLabel")
        form_row.addWidget(self._name_label)
        self._name_edit = QLineEdit(self)
        self._name_edit.setObjectName("collectionNameEdit")
        self._name_edit.setPlaceholderText(t("collections.name.placeholder"))
        self._name_edit.setAccessibleName(t("collections.name.accessible"))
        form_row.addWidget(self._name_edit, 1)
        self._name_label.setBuddy(self._name_edit)
        self._rating_label = QLabel(t("collections.rating.label"), self)
        self._rating_label.setObjectName("fieldLabel")
        form_row.addWidget(self._rating_label)
        self._rating_spin = QSpinBox(self)
        self._rating_spin.setObjectName("collectionRatingSpin")
        self._rating_spin.setRange(0, 5)
        self._rating_spin.setToolTip(t("collections.rating.tooltip"))
        self._rating_spin.setAccessibleName(t("collections.rating.accessible"))
        self._rating_label.setBuddy(self._rating_spin)
        form_row.addWidget(self._rating_spin)
        right.addLayout(form_row)
        self._description_label = QLabel(t("collections.description.label"), self)
        self._description_label.setObjectName("fieldLabel")
        right.addWidget(self._description_label)
        self._description_edit = QPlainTextEdit(self)
        self._description_edit.setObjectName("collectionDescriptionEdit")
        self._description_edit.setPlaceholderText(t("collections.description.placeholder"))
        self._description_edit.setAccessibleName(t("collections.description.accessible"))
        self._description_edit.setTabChangesFocus(True)
        self._description_edit.setMaximumHeight(84)
        self._description_label.setBuddy(self._description_edit)
        right.addWidget(self._description_edit)
        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        save_row.addStretch(1)
        self._save_button = self._new_button("primaryButton", self._on_save)
        save_row.addWidget(self._save_button)
        right.addLayout(save_row)
        right.addSpacing(8)

        self._members_heading_label = self._new_section_heading("")
        right.addWidget(self._members_heading_label)
        self._members_hint_label = QLabel(self)
        self._members_hint_label.setObjectName("collectionsMembersHint")
        self._members_hint_label.setWordWrap(True)
        set_text_tone(self._members_hint_label, "muted")
        right.addWidget(self._members_hint_label)
        self._members_list = self._new_list("collectionsMembersList", 180, multi_select=True)
        self._members_list.setAccessibleName(t("collections.members.list_accessible"))
        self._members_list.itemSelectionChanged.connect(self._update_action_state)
        right.addWidget(self._members_list, 1)
        self._cover_label = QLabel(self)
        self._cover_label.setObjectName("collectionsCoverLabel")
        self._cover_label.setWordWrap(True)
        right.addWidget(self._cover_label)
        member_actions = QHBoxLayout()
        member_actions.setSpacing(8)
        self._add_button = self._new_button("primaryButton", self._on_add_items)
        member_actions.addWidget(self._add_button)
        self._remove_button = self._new_button("secondaryButton", self._on_remove_selected)
        member_actions.addWidget(self._remove_button)
        self._set_cover_button = self._new_button("secondaryButton", self._on_set_cover)
        member_actions.addWidget(self._set_cover_button)
        self._clear_cover_button = self._new_button("secondaryButton", self._on_clear_cover)
        member_actions.addWidget(self._clear_cover_button)
        member_actions.addStretch(1)
        right.addLayout(member_actions)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        layout.addSpacing(8)

        self._status_label = QLabel(self)
        self._status_label.setObjectName("collectionsStatus")
        self._status_label.setWordWrap(True)
        self._status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_text_tone(self._status_label, "muted")
        layout.addWidget(self._status_label)
        layout.addSpacing(4)
        hint = QLabel(t("collections.hint"), self)
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._refresh_button.setText(t("collections.refresh"))
        self._close_button.setText(t("collections.close"))
        self._create_button.setText(t("collections.create"))
        self._delete_button.setText(t("collections.delete"))
        self._save_button.setText(t("collections.save"))
        self._add_button.setText(t("collections.add"))
        self._remove_button.setText(t("collections.remove"))
        self._set_cover_button.setText(t("collections.set_cover"))
        self._clear_cover_button.setText(t("collections.clear_cover"))
        self._members_hint_label.setText(t("collections.members.hint"))

    # ------------------------------------------------------------------ state and refresh
    @property
    def current_collection_id(self) -> int | None:
        """Id of the collection currently shown on the right, if any."""
        return self._current_id

    def _selected_collection(self) -> CollectionRecord | None:
        if self._current_id is None:
            return None
        return next(
            (record for record in self._collections if record.id == self._current_id),
            None,
        )

    def _selected_member_ids(self) -> list[int]:
        ids: list[int] = []
        for row in range(self._members_list.count()):
            entry = self._members_list.item(row)
            if not entry.isSelected():
                continue
            value = entry.data(Qt.ItemDataRole.UserRole)
            if isinstance(value, int):
                ids.append(value)
        return ids

    def _coerce_category_text(self, category: str) -> str:
        if category in FOLDER_CATEGORIES:
            return self._t(f"nav.{category}")
        return category

    def _collection_text(self, record: CollectionRecord) -> str:
        parts = [
            self._t("collections.list.count", count=record.item_count),
            self._t("collections.list.rating", rating=record.rating),
        ]
        if record.cover_item_id is not None:
            parts.append(self._t("collections.list.cover_set"))
        return record.name + "\n" + " / ".join(parts)

    def _member_text(self, member: CollectionMember, cover_item_id: int | None) -> str:
        title = member.effective_title
        if cover_item_id is not None and member.item_id == cover_item_id:
            title = self._t("collections.member.title_with_cover", title=title)
        meta = [self._coerce_category_text(member.category), member.relative_path]
        if member.is_missing:
            meta.append(self._t("collections.member.missing"))
        return title + "\n" + " / ".join(meta)

    def _stats_text(self, stats: CollectionStats) -> str:
        return self._t(
            "collections.stats.summary",
            members=stats.member_count,
            views=stats.view_count,
            view_time=format_clock(stats.view_seconds),
            games=stats.game_count,
            game_time=format_clock(stats.game_seconds),
            completed=stats.completed_count,
        )

    def _show_stats(self, stats: CollectionStats | None) -> None:
        if stats is None:
            self._stats_label.setText(self._t("collections.stats.unavailable"))
        else:
            self._stats_label.setText(self._stats_text(stats))
        self._stats_label.setVisible(True)

    def _hide_stats(self) -> None:
        self._stats_label.clear()
        self._stats_label.setVisible(False)

    def _refresh_collections(self, *, select_id: int | None = None) -> bool:
        """Reload the collection list and whichever collection is selected."""
        target = self._current_id if select_id is None else select_id
        previous_id = self._current_id
        try:
            records = list(self._service.list_collections())
        except _ERRORS as exc:
            logger.warning("Could not list collections: %s", exc)
            self._show_status(self._t("collections.refresh_failed", detail=str(exc)), error=True)
            return False
        self._collections = records
        self._populate_collections(select_id=target)
        return self._load_detail(
            keep_selection=previous_id is not None and self._current_id == previous_id
        )

    def _populate_collections(self, *, select_id: int | None) -> None:
        t = self._t
        self._collections_list.blockSignals(True)
        self._collections_list.clear()
        row_to_select = -1
        for index, record in enumerate(self._collections):
            entry = QListWidgetItem(self._collection_text(record))
            entry.setData(Qt.ItemDataRole.UserRole, record.id)
            entry.setToolTip(record.description or record.name)
            self._collections_list.addItem(entry)
            if record.id == select_id:
                row_to_select = index
        if row_to_select < 0 and self._collections:
            row_to_select = 0
        if row_to_select >= 0:
            self._collections_list.setCurrentRow(row_to_select)
        current = self._collections_list.currentItem()
        self._current_id = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        self._collections_list.blockSignals(False)
        self._collections_heading_label.setText(
            t("collections.list.heading", count=len(self._collections))
        )
        self._empty_label.setText(t("collections.empty"))
        self._empty_label.setVisible(not self._collections)

    def _clear_members_view(self) -> None:
        self._members = []
        self._members_list.blockSignals(True)
        self._members_list.clear()
        self._members_list.blockSignals(False)

    def _load_detail(self, *, keep_selection: bool = False) -> bool:
        t = self._t
        record = self._selected_collection()
        pending = set(self._selected_member_ids()) if keep_selection else set()
        if record is None:
            self._clear_members_view()
            self._detail_heading_label.setText(t("collections.detail.none"))
            self._hide_stats()
            self._name_edit.clear()
            self._description_edit.clear()
            self._rating_spin.setValue(0)
            self._members_heading_label.setText(t("collections.members.heading", count=0))
            self._members_hint_label.setText(t("collections.members.hint"))
            self._cover_label.setText(t("collections.cover.none_members"))
            self._update_action_state()
            return True
        stats: CollectionStats | None = None
        stats_error: Exception | None = None
        try:
            stats = self._service.get_collection_stats(record.id)
        except _ERRORS as exc:
            logger.warning("Could not load statistics of collection %s: %s", record.id, exc)
            stats_error = exc
        try:
            members = list(self._service.list_members(record.id))
        except _ERRORS as exc:
            logger.warning("Could not load members of collection %s: %s", record.id, exc)
            self._clear_members_view()
            self._members_heading_label.setText(t("collections.members.heading", count=0))
            self._members_hint_label.setText(t("collections.members.hint"))
            self._cover_label.setText(t("collections.cover.none"))
            self._show_stats(stats)
            self._update_action_state()
            self._show_status(t("collections.error.members", detail=str(exc)), error=True)
            return False
        self._members = members
        self._detail_heading_label.setText(t("collections.detail.heading", name=record.name))
        self._name_edit.setText(record.name)
        self._description_edit.setPlainText(record.description)
        self._rating_spin.setValue(record.rating)
        self._members_heading_label.setText(t("collections.members.heading", count=len(members)))
        self._members_hint_label.setText(
            t("collections.members.hint") if members else t("collections.members.empty")
        )
        self._members_list.blockSignals(True)
        self._members_list.clear()
        for member in members:
            entry = QListWidgetItem(self._member_text(member, record.cover_item_id))
            entry.setData(Qt.ItemDataRole.UserRole, member.item_id)
            entry.setToolTip(member.relative_path)
            self._members_list.addItem(entry)
            if member.item_id in pending:
                entry.setSelected(True)
        self._members_list.blockSignals(False)
        self._update_cover_label(record, members)
        self._show_stats(stats)
        self._update_action_state()
        if stats_error is not None:
            self._show_status(t("collections.error.stats", detail=str(stats_error)), error=True)
            return False
        return True

    def _update_cover_label(
        self, record: CollectionRecord, members: list[CollectionMember]
    ) -> None:
        if record.cover_item_id is None:
            text = (
                self._t("collections.cover.none")
                if members
                else self._t("collections.cover.none_members")
            )
        else:
            cover = next(
                (member for member in members if member.item_id == record.cover_item_id), None
            )
            if cover is not None:
                text = self._t("collections.cover.set", title=cover.effective_title)
            else:
                text = self._t("collections.cover.orphan", item_id=record.cover_item_id)
        self._cover_label.setText(text)

    def _cover_candidate_id(self, record: CollectionRecord | None) -> int | None:
        """First selected member that is a real member and not already the cover."""
        if record is None:
            return None
        member_ids = {member.item_id for member in self._members}
        return next(
            (
                item_id
                for item_id in self._selected_member_ids()
                if item_id in member_ids and item_id != record.cover_item_id
            ),
            None,
        )

    def _update_action_state(self) -> None:
        record = self._selected_collection()
        has_record = record is not None
        for widget in (
            self._name_edit,
            self._description_edit,
            self._rating_spin,
            self._save_button,
            self._add_button,
            self._delete_button,
        ):
            widget.setEnabled(has_record)
        selected_ids = self._selected_member_ids() if has_record else []
        self._remove_button.setEnabled(bool(selected_ids))
        self._set_cover_button.setEnabled(self._cover_candidate_id(record) is not None)
        self._clear_cover_button.setEnabled(
            has_record and record is not None and record.cover_item_id is not None
        )

    # ------------------------------------------------------------------ collection actions
    def _on_refresh_clicked(self) -> None:
        if self._refresh_collections():
            self._show_status(self._t("collections.reloaded"))

    def _on_collection_selected(self, row: int) -> None:
        entry = self._collections_list.item(row) if row >= 0 else None
        value = entry.data(Qt.ItemDataRole.UserRole) if entry is not None else None
        self._current_id = value if isinstance(value, int) else None
        self._load_detail()

    def _on_create(self) -> None:
        t = self._t
        name = self._new_name_edit.text()
        if not name.strip():
            self._show_status(
                t("collections.error.create", detail=t("collections.error.name_required")),
                error=True,
            )
            return
        try:
            record = self._service.create_collection(name)
        except _ERRORS as exc:
            logger.info("Could not create a collection: %s", exc)
            self._show_status(t("collections.error.create", detail=str(exc)), error=True)
            return
        self._new_name_edit.clear()
        if self._refresh_collections(select_id=record.id):
            self._show_status(t("collections.created", name=record.name))

    def _on_save(self) -> None:
        t = self._t
        record = self._selected_collection()
        if record is None:
            return
        name = self._name_edit.text()
        if not name.strip():
            self._show_status(
                t("collections.error.save", detail=t("collections.error.name_required")),
                error=True,
            )
            return
        try:
            saved = self._service.update_collection(
                record.id,
                name=name,
                description=self._description_edit.toPlainText(),
                rating=int(self._rating_spin.value()),
            )
        except _ERRORS as exc:
            logger.info("Could not save collection %s: %s", record.id, exc)
            self._show_status(t("collections.error.save", detail=str(exc)), error=True)
            return
        if self._refresh_collections(select_id=saved.id):
            self._show_status(t("collections.saved", name=saved.name))

    def _on_delete(self) -> None:
        t = self._t
        record = self._selected_collection()
        if record is None:
            return
        answer = QMessageBox.question(
            self,
            t("collections.delete.title"),
            t("collections.delete.text", name=record.name, count=record.item_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._show_status(t("collections.delete.cancelled"))
            return
        try:
            self._service.delete_collection(record.id)
        except _ERRORS as exc:
            logger.info("Could not delete collection %s: %s", record.id, exc)
            self._show_status(t("collections.error.delete", detail=str(exc)), error=True)
            return
        self._current_id = None
        if self._refresh_collections(select_id=None):
            self._show_status(t("collections.deleted", name=record.name))

    # ------------------------------------------------------------------ membership actions
    def _on_add_items(self) -> None:
        t = self._t
        record = self._selected_collection()
        if record is None:
            return
        existing = {member.item_id for member in self._members}
        picker = CollectionItemPickerDialog(self._library, existing, self._context.translator, self)
        accepted = exec_and_release(picker) == QDialog.DialogCode.Accepted
        chosen = picker.selected_item_ids() if accepted else []
        if not accepted or not chosen:
            return
        try:
            added = self._service.add_items(record.id, chosen)
        except _ERRORS as exc:
            logger.info("Could not add items to collection %s: %s", record.id, exc)
            self._show_status(t("collections.error.add", detail=str(exc)), error=True)
            return
        if self._refresh_collections(select_id=record.id):
            if added:
                self._show_status(t("collections.added", count=added))
            else:
                self._show_status(t("collections.added.none"))

    def _on_remove_selected(self) -> None:
        t = self._t
        record = self._selected_collection()
        if record is None:
            return
        known = {member.item_id for member in self._members}
        chosen = [item_id for item_id in self._selected_member_ids() if item_id in known]
        if not chosen:
            return
        cover_removed = record.cover_item_id in chosen
        try:
            removed = self._service.remove_items(record.id, chosen)
            if cover_removed:
                self._service.update_collection(record.id, cover_item_id=None)
        except _ERRORS as exc:
            logger.info("Could not remove items from collection %s: %s", record.id, exc)
            self._refresh_collections(select_id=record.id)
            self._show_status(t("collections.error.remove", detail=str(exc)), error=True)
            return
        if self._refresh_collections(select_id=record.id):
            message = t("collections.removed", count=removed)
            if cover_removed:
                message = message + " " + t("collections.removed.cover_cleared")
            self._show_status(message)

    def _on_set_cover(self) -> None:
        t = self._t
        record = self._selected_collection()
        candidate = self._cover_candidate_id(record)
        if record is None or candidate is None:
            return
        title = next(
            member.effective_title for member in self._members if member.item_id == candidate
        )
        try:
            self._service.update_collection(record.id, cover_item_id=candidate)
        except _ERRORS as exc:
            logger.info("Could not set the cover of collection %s: %s", record.id, exc)
            self._show_status(t("collections.error.cover", detail=str(exc)), error=True)
            return
        if self._refresh_collections(select_id=record.id):
            self._show_status(t("collections.cover.updated", title=title))

    def _on_clear_cover(self) -> None:
        t = self._t
        record = self._selected_collection()
        if record is None or record.cover_item_id is None:
            return
        try:
            self._service.update_collection(record.id, cover_item_id=None)
        except _ERRORS as exc:
            logger.info("Could not clear the cover of collection %s: %s", record.id, exc)
            self._show_status(t("collections.error.cover", detail=str(exc)), error=True)
            return
        if self._refresh_collections(select_id=record.id):
            self._show_status(t("collections.cover.cleared"))

    # ------------------------------------------------------------------ messages
    def _show_status(self, text: str, *, error: bool = False) -> None:
        self._status_label.setText(text)
        set_text_tone(self._status_label, "attention" if error else "ink")
