"""Pick (or create) one virtual collection and add the selected items to it."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..collections import CollectionError, CollectionRecord
from ..library import LibraryItem
from .dialog_base import ToolDialog
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton
from .paint_kit import SPACE_SCALE as S

if TYPE_CHECKING:
    from ..app import AppContext
    from ..collections import CollectionMutationResult

logger = logging.getLogger(__name__)


class AddToCollectionDialog(ToolDialog):
    """Add the selected library items to an existing or freshly created collection."""

    def __init__(
        self,
        context: AppContext,
        items: Sequence[LibraryItem],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._items = [item for item in items if item.id >= 0]
        self._service = context.collections
        self._collections: list[CollectionRecord] = []
        self.added_count = 0
        self.skipped_count = 0
        self.collection_id: int | None = None
        self.collection_name = ""
        self.mutation: CollectionMutationResult | None = None
        self.setObjectName("addToCollectionDialog")
        self.setWindowTitle(self._t("collection_picker.title"))
        self.setModal(True)
        self.setMinimumSize(560, 480)
        self.resize(620, 540)
        self._build_ui()
        polish_endfield(self)
        self._refresh()
        self.fit_to_available_screen()

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(S["xl"], S["xl"], S["xl"], S["xl"])
        outer.setSpacing(S["sm"])
        header = DialogHeader(
            self,
            eyebrow=t("collection_picker.badge"),
            title=t("collection_picker.title"),
            description=t("collection_picker.description", count=len(self._items)),
        )
        header.add_to(outer)
        outer.addSpacing(S["sm"])

        self._list = QListWidget(self)
        self._list.setObjectName("tagList")
        self._list.setAccessibleName(t("collection_picker.list.accessible"))
        self._list.setWordWrap(True)
        self._list.currentRowChanged.connect(self._update_action_state)
        self._list.itemDoubleClicked.connect(lambda _item: self._add_selected())
        outer.addWidget(self._list, 1)

        self._status_label = QLabel("", self)
        self._status_label.setObjectName("collectionsStatus")
        self._status_label.setWordWrap(True)
        outer.addWidget(self._status_label)

        create_row = QHBoxLayout()
        create_row.setSpacing(S["sm"])
        self._new_name_edit = QLineEdit(self)
        self._new_name_edit.setObjectName("metadataInput")
        self._new_name_edit.setPlaceholderText(t("collection_picker.new_name_placeholder"))
        self._new_name_edit.setAccessibleName(t("collection_picker.new_name_placeholder"))
        self._new_name_edit.returnPressed.connect(self._create_collection)
        create_row.addWidget(self._new_name_edit, 1)
        self._create_button = ChamferButton(self)
        self._create_button.setObjectName("secondaryButton")
        self._create_button.setText(t("collection_picker.create_button"))
        self._create_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_button.setAutoDefault(False)
        self._create_button.clicked.connect(lambda _checked=False: self._create_collection())
        create_row.addWidget(self._create_button)
        outer.addLayout(create_row)
        outer.addSpacing(S["sm"])

        buttons = QHBoxLayout()
        buttons.setSpacing(S["sm"])
        buttons.addStretch(1)
        self._cancel_button = ChamferButton(self)
        self._cancel_button.setObjectName("secondaryButton")
        self._cancel_button.setText(t("collection_picker.cancel"))
        self._cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_button.setAutoDefault(False)
        self._cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self._cancel_button)
        self._add_button = ChamferButton(self)
        self._add_button.setObjectName("primaryButton")
        self._add_button.setText(t("collection_picker.add_button"))
        self._add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_button.setDefault(True)
        self._add_button.clicked.connect(lambda _checked=False: self._add_selected())
        buttons.addWidget(self._add_button)
        outer.addLayout(buttons)

    def _refresh(self, *, select_id: int | None = None) -> None:
        t = self._t
        try:
            self._collections = list(self._service.list_collections())
        except Exception:
            logger.exception("Could not list collections")
            self._collections = []
        self._list.blockSignals(True)
        self._list.clear()
        row_to_select = -1
        for index, record in enumerate(self._collections):
            item_text = record.name + "\n" + t("collection_picker.members", count=record.item_count)
            entry = QListWidgetItem(item_text)
            entry.setData(Qt.ItemDataRole.UserRole, record.id)
            if record.description:
                entry.setToolTip(record.description)
            self._list.addItem(entry)
            if select_id is not None and record.id == select_id:
                row_to_select = index
        if row_to_select < 0 and self._collections:
            row_to_select = 0
        self._list.setCurrentRow(row_to_select)
        self._list.blockSignals(False)
        if not self._collections:
            self._status_label.setText(t("collection_picker.empty"))
        self._update_action_state()

    def _selected_collection(self):
        entry = self._list.currentItem()
        if entry is None:
            return None
        value = entry.data(Qt.ItemDataRole.UserRole)
        target_id = value if isinstance(value, int) else None
        return next((record for record in self._collections if record.id == target_id), None)

    def _update_action_state(self, *_args) -> None:
        self._add_button.setEnabled(self._selected_collection() is not None and bool(self._items))

    def _create_collection(self) -> None:
        t = self._t
        name = self._new_name_edit.text()
        if not name.strip():
            self._status_label.setText(
                t("collections.error.create", detail=t("collections.error.name_required"))
            )
            return
        try:
            record = self._service.create_collection(name)
        except CollectionError as exc:
            logger.info("Could not create a collection: %s", exc)
            self._status_label.setText(t("collections.error.create", detail=str(exc)))
            return
        except Exception as exc:
            logger.exception("Could not create a collection")
            self._status_label.setText(t("collections.error.create", detail=str(exc)))
            return
        self._new_name_edit.clear()
        self._status_label.setText(t("collections.created", name=record.name))
        self._refresh(select_id=record.id)

    def _add_selected(self) -> None:
        record = self._selected_collection()
        if record is None or not self._items:
            return
        t = self._t
        item_ids = [item.id for item in self._items]
        try:
            result = self._service.add_items_with_snapshot(record.id, item_ids)
        except CollectionError as exc:
            logger.info("Could not add items to collection %s: %s", record.id, exc)
            self._status_label.setText(t("collections.error.add", detail=str(exc)))
            return
        except Exception as exc:
            logger.exception("Could not add items to collection %s", record.id)
            self._status_label.setText(t("collections.error.add", detail=str(exc)))
            return
        self.mutation = result
        added = result.success_count
        skipped = result.skipped_count
        if added <= 0:
            self._status_label.setText(t("collection_picker.status.already", count=len(item_ids)))
            return
        self.added_count = added
        self.skipped_count = skipped
        self.collection_id = record.id
        self.collection_name = record.name
        self.accept()


__all__ = ["AddToCollectionDialog"]
