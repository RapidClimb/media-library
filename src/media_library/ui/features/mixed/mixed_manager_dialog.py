"""Manager dialog for independent mixed collections."""

from __future__ import annotations

import logging

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ....mixed import MixedCollection, MixedCollectionError, MixedMembershipError
from ...collections_dialog import CollectionItemPickerDialog
from ...dialog_scaffold import DialogHeader
from ...dialog_utils import exec_and_release
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton as QPushButton

logger = logging.getLogger(__name__)


class MixedCollectionsManagerDialog(QDialog):
    """Create/edit mixed collections while keeping empty ones visible here."""

    def __init__(self, context, parent: QWidget | None = None, select_id: int | None = None):
        super().__init__(parent)
        self._context = context
        self._service = context.mixed
        self._t = context.translator.tr
        self._records: list[MixedCollection] = []
        self._current_id = select_id
        self.open_collection_id: int | None = None
        self.setObjectName("mixedCollectionsManager")
        self.setWindowTitle(self._t("mixed.manager.title"))
        self.resize(1040, 680)
        self.setMinimumSize(900, 560)
        self._build_ui()
        polish_endfield(self)
        self._refresh(select_id=select_id)

    def _button(self, text: str, handler, object_name: str = "secondaryButton") -> QPushButton:
        button = QPushButton(text, self)
        button.setObjectName(object_name)
        button.clicked.connect(handler)
        return button

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(12)
        self._header = DialogHeader(
            self,
            eyebrow=t("mixed.manager.badge"),
            title=t("mixed.manager.title"),
            description=t("mixed.manager.description"),
        )
        self._header.add_to(layout)
        splitter = QSplitter(self)
        left = QWidget(splitter)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        self.collection_list = QListWidget(left)
        self.collection_list.setObjectName("mixedManagerCollections")
        self.collection_list.currentRowChanged.connect(self._on_collection_selected)
        left_layout.addWidget(self.collection_list, 1)
        left_buttons = QHBoxLayout()
        left_buttons.addWidget(self._button(t("mixed.manager.new"), self._new_collection))
        self._collection_menu = QMenu(self)
        for key, handler in (
            ("mixed.manager.rename", self._rename_collection),
            ("mixed.manager.delete", self._delete_collection),
            ("mixed.manager.restore", self._restore_ignored),
        ):
            action = self._collection_menu.addAction(t(key))
            action.triggered.connect(lambda _checked=False, callback=handler: callback())
        self._collection_menu_button = self._button(
            t("mixed.manager.collection_actions"), self._show_collection_menu
        )
        left_buttons.addWidget(self._collection_menu_button)
        left_layout.addLayout(left_buttons)

        right = QWidget(splitter)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        self.detail_label = QLabel("", right)
        self.detail_label.setObjectName("dialogDescription")
        self.detail_label.setWordWrap(True)
        right_layout.addWidget(self.detail_label)
        self.members_list = QListWidget(right)
        self.members_list.setObjectName("mixedManagerMembers")
        right_layout.addWidget(self.members_list, 1)
        row1 = QHBoxLayout()
        row1.addWidget(
            self._button(t("mixed.manager.add_members"), self._add_members, "primaryButton")
        )
        row1.addWidget(self._button(t("mixed.manager.remove_members"), self._remove_selected))
        self._item_menu = QMenu(self)
        for key, handler in (
            ("mixed.manager.set_cover", self._set_cover),
            ("mixed.manager.clear_cover", self._clear_cover),
            ("mixed.manager.move_up", lambda: self._move(-1)),
            ("mixed.manager.move_down", lambda: self._move(1)),
            ("mixed.manager.natural", self._reset_order),
        ):
            action = self._item_menu.addAction(t(key))
            action.triggered.connect(lambda _checked=False, callback=handler: callback())
        self._item_menu_button = self._button(t("mixed.manager.item_actions"), self._show_item_menu)
        row1.addWidget(self._item_menu_button)
        row1.addStretch(1)
        right_layout.addLayout(row1)
        self.status_label = QLabel("", right)
        self.status_label.setObjectName("settingsHint")
        set_text_tone(self.status_label, "muted")
        right_layout.addWidget(self.status_label)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(self._button(t("mixed.manager.close"), self.accept))
        layout.addLayout(footer)

    def _show_collection_menu(self) -> None:
        self._collection_menu.popup(
            self._collection_menu_button.mapToGlobal(
                self._collection_menu_button.rect().bottomLeft()
            )
        )

    def _show_item_menu(self) -> None:
        self._item_menu.popup(
            self._item_menu_button.mapToGlobal(self._item_menu_button.rect().bottomLeft())
        )

    # ------------------------------------------------------------------ data
    def _refresh(self, *, select_id: int | None = None) -> None:
        try:
            records = self._service.list_collections()
        except Exception as exc:
            logger.exception("Could not list mixed collections")
            self._show_status(str(exc), error=True)
            records = []
        self._records = records
        target = select_id if select_id is not None else self._current_id
        self.collection_list.blockSignals(True)
        self.collection_list.clear()
        select_row = -1
        for index, record in enumerate(records):
            counts = record.member_count
            text = f"{record.name} / {self._t('mixed.manager.count', count=counts)}"
            if record.is_empty:
                text += f" / {self._t('mixed.manager.empty_marker')}"
            item = QListWidgetItem(text)
            item.setData(256, record.id)
            self.collection_list.addItem(item)
            if record.id == target:
                select_row = index
        self.collection_list.blockSignals(False)
        if select_row < 0 and records:
            select_row = 0
        if select_row >= 0:
            self.collection_list.setCurrentRow(select_row)
            self._current_id = self.collection_list.item(select_row).data(256)
        else:
            self._current_id = None
        self._load_members()

    def _selected_record(self):
        if self._current_id is None:
            return None
        return next((record for record in self._records if record.id == self._current_id), None)

    def _on_collection_selected(self, row: int) -> None:
        item = self.collection_list.item(row) if row >= 0 else None
        self._current_id = item.data(256) if item is not None else None
        self._load_members()

    def _load_members(self) -> None:
        record = self._selected_record()
        self.members_list.clear()
        if record is None:
            self.detail_label.setText(self._t("mixed.manager.no_selection"))
            return
        self.detail_label.setText(
            self._t(
                "mixed.manager.detail",
                name=record.name,
                count=record.root_count,
                mode=self._t(
                    "mixed.manager.mode_manual"
                    if record.is_manual_order
                    else "mixed.manager.mode_natural"
                ),
            )
        )
        try:
            members = self._service.list_root_members(record.id)
        except Exception as exc:
            logger.exception("Could not list mixed members")
            self._show_status(str(exc), error=True)
            return
        for member in members:
            cover = (
                self._t("mixed.manager.cover_marked") if record.cover_node_id == member.id else ""
            )
            source = self._t(
                "mixed.manager.source_library"
                if member.library_item is not None
                else "mixed.manager.source_managed"
            )
            text = (
                f"{member.effective_title} / {source} / "
                f"{self._t('mixed.category.' + member.category)}"
            )
            if cover:
                text += f" / {cover}"
            item = QListWidgetItem(text)
            item.setData(256, member.id)
            item.setToolTip(member.full_path)
            self.members_list.addItem(item)

    def _show_status(self, message: str, *, error: bool = False) -> None:
        self.status_label.setText(message)
        set_text_tone(self.status_label, "attention" if error else "muted")

    def _selected_member_ids(self) -> list[int]:
        result: list[int] = []
        for item in self.members_list.selectedItems():
            value = item.data(256)
            if isinstance(value, int):
                result.append(value)
        return result

    # ------------------------------------------------------------------ actions
    def _new_collection(self) -> None:
        name, ok = QInputDialog.getText(
            self, self._t("mixed.manager.new"), self._t("mixed.manager.name_prompt")
        )
        if not ok or not name.strip():
            return
        try:
            record = self._service.create_collection(name)
        except MixedCollectionError as exc:
            QMessageBox.warning(self, self._t("mixed.manager.title"), str(exc))
            return
        self._refresh(select_id=record.id)
        self._show_status(self._t("mixed.manager.created", name=record.name))

    def _rename_collection(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        name, ok = QInputDialog.getText(
            self,
            self._t("mixed.manager.rename"),
            self._t("mixed.manager.name_prompt"),
            text=record.name,
        )
        if not ok or not name.strip() or name.strip() == record.name:
            return
        try:
            updated = self._service.rename_collection(record.id, name)
        except MixedCollectionError as exc:
            QMessageBox.warning(self, self._t("mixed.manager.title"), str(exc))
            return
        self._refresh(select_id=updated.id)
        self._show_status(self._t("mixed.manager.renamed", name=updated.name))

    def _delete_collection(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        answer = QMessageBox.question(
            self,
            self._t("mixed.manager.delete"),
            self._t("mixed.manager.delete_confirm", name=record.name, count=record.root_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.delete_collection(record.id)
        except MixedCollectionError as exc:
            QMessageBox.warning(self, self._t("mixed.manager.title"), str(exc))
            return
        self._current_id = None
        self._refresh()
        self._show_status(self._t("mixed.manager.deleted", name=record.name))

    def _restore_ignored(self) -> None:
        try:
            ignored = self._service.list_ignored_paths()
        except Exception as exc:
            self._show_status(str(exc), error=True)
            return
        if not ignored:
            QMessageBox.information(
                self, self._t("mixed.manager.restore"), self._t("mixed.manager.no_ignored")
            )
            return
        labels = [
            self._t("mixed.manager.ignored_row", path=entry.relative_path, kind=entry.kind)
            for entry in ignored
        ]
        label, ok = QInputDialog.getItem(
            self,
            self._t("mixed.manager.restore"),
            self._t("mixed.manager.restore_prompt"),
            labels,
            0,
            False,
        )
        if not ok:
            return
        entry = ignored[labels.index(label)]
        try:
            report = self._service.restore_ignored_path(entry.path_key)
        except MixedCollectionError as exc:
            QMessageBox.warning(self, self._t("mixed.manager.title"), str(exc))
            return
        self._refresh()
        self._show_status(
            self._t("mixed.manager.restored", count=report.created + report.updated)
            if report.ok
            else self._t("mixed.manager.restore_error")
        )

    def _add_members(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        try:
            current_ids = [
                member.library_item_id
                for member in self._service.list_root_members(record.id)
                if member.library_item_id is not None
            ]
        except Exception as exc:
            self._show_status(str(exc), error=True)
            return
        picker = CollectionItemPickerDialog(
            self._context.library,
            existing_item_ids=current_ids,
            translator=self._context.translator,
            parent=self,
        )
        accepted = exec_and_release(picker) == QDialog.DialogCode.Accepted
        selected = picker.selected_item_ids() if accepted else []
        if not selected:
            return
        added = 0
        for item_id in selected:
            try:
                added += self._service.add_library_items(record.id, [item_id])
            except MixedMembershipError as exc:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle(self._t("mixed.manager.conflict_title"))
                box.setText(
                    self._t(
                        "mixed.manager.conflict_text",
                        name=exc.existing_collection_name,
                    )
                )
                go_button = box.addButton(
                    self._t("mixed.manager.conflict_go"), QMessageBox.ButtonRole.ActionRole
                )
                remove_button = box.addButton(
                    self._t("mixed.manager.conflict_remove"), QMessageBox.ButtonRole.ActionRole
                )
                box.addButton(self._t("mixed.manager.cancel"), QMessageBox.ButtonRole.RejectRole)
                box.exec()
                clicked = box.clickedButton()
                if clicked is go_button:
                    self.open_collection_id = exc.existing_collection_id
                    self.done(2)
                    return
                if clicked is remove_button:
                    member = self._service.member_for_library_item(item_id)
                    if member is not None:
                        self._service.remove_members([member.id])
                        try:
                            added += self._service.add_library_items(record.id, [item_id])
                        except MixedCollectionError as retry_exc:
                            self._show_status(str(retry_exc), error=True)
                continue
            except MixedCollectionError as exc:
                self._show_status(str(exc), error=True)
        self._refresh(select_id=record.id)
        self._show_status(self._t("mixed.manager.added", count=added))

    def _remove_selected(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        ids = self._selected_member_ids()
        if not ids:
            return
        answer = QMessageBox.question(
            self,
            self._t("mixed.manager.remove_title"),
            self._t("mixed.manager.remove_confirm", count=len(ids)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            removed = self._service.remove_members(ids)
        except MixedCollectionError as exc:
            self._show_status(str(exc), error=True)
            return
        self._refresh(select_id=record.id)
        self._show_status(self._t("mixed.manager.removed", count=removed))

    def _set_cover(self) -> None:
        record = self._selected_record()
        ids = self._selected_member_ids()
        if record is None:
            return
        if not ids:
            self._show_status(self._t("mixed.manager.select_member_first"))
            return
        try:
            self._service.set_cover(record.id, ids[0])
            self._refresh(select_id=record.id)
            self._show_status(self._t("mixed.manager.cover_set"))
        except MixedCollectionError as exc:
            self._show_status(str(exc), error=True)

    def _clear_cover(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        try:
            self._service.clear_cover(record.id)
            self._refresh(select_id=record.id)
            self._show_status(self._t("mixed.manager.cover_cleared"))
        except MixedCollectionError as exc:
            self._show_status(str(exc), error=True)

    def _move(self, delta: int) -> None:
        record = self._selected_record()
        ids = self._selected_member_ids()
        if record is None or len(ids) != 1:
            return
        try:
            members = self._service.list_root_members(record.id)
            ordered_ids = [member.id for member in members]
            if ids[0] not in ordered_ids:
                return
            target = max(0, min(ordered_ids.index(ids[0]) + delta, len(ordered_ids) - 1))
            self._service.move_root_member(record.id, ids[0], target)
            self._refresh(select_id=record.id)
            self._select_member(ids[0])
        except MixedCollectionError as exc:
            self._show_status(str(exc), error=True)

    def _reset_order(self) -> None:
        record = self._selected_record()
        if record is None:
            return
        try:
            self._service.reset_natural_order(record.id)
            self._refresh(select_id=record.id)
            self._show_status(self._t("mixed.manager.order_reset"))
        except MixedCollectionError as exc:
            self._show_status(str(exc), error=True)

    def _select_member(self, member_id: int) -> None:
        for row in range(self.members_list.count()):
            item = self.members_list.item(row)
            if item.data(256) == member_id:
                self.members_list.setCurrentItem(item)
                break
