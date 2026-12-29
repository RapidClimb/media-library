"""Reading / watch queues panel (N-04): members, order, progress, next item, receipts."""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..reading_lists import (
    ReadingListError,
    ReadingListMember,
    ReadingListMutationResult,
    ReadingListRecord,
)
from ..undo import OperationReceipt, record_reading_list_change
from .collection_item_picker_dialog import CollectionItemPickerDialog
from .dialog_scaffold import EmptyState
from .dialog_utils import exec_and_release
from .endfield_polish import set_text_tone
from .endfield_widgets import ChamferButton
from .list_rows import apply_two_line_row
from .status_feedback import announce_status

if TYPE_CHECKING:
    from ..app import AppContext

from .viewmodels import QueryListViewModel

logger = logging.getLogger(__name__)

_ERRORS = (ReadingListError, sqlite3.Error)


class _QueueMemberList(QListWidget):
    """Internal-move list that reports the new visual order after a drop."""

    orderChanged = Signal()

    def dropEvent(self, event) -> None:  # Qt override
        super().dropEvent(event)
        self.orderChanged.emit()


class ReadingQueuePanel(QWidget):
    """Embeddable queue manager with CRUD, ordered members, progress, and receipts."""

    receiptRecorded = Signal(object)
    openItemRequested = Signal(int)
    contentChanged = Signal()

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._library = context.library
        self._service = context.reading_lists
        self._records: list[ReadingListRecord] = []
        self._members: list[ReadingListMember] = []
        self._current_id: int | None = None
        self._updating = False
        self.last_receipt: OperationReceipt | None = None
        self.list_state: QueryListViewModel[int] = QueryListViewModel()
        self.setObjectName("readingQueuePanel")
        self._build_ui()
        self.retranslate()
        self.refresh()

    # ------------------------------------------------------------------ construction
    def _button(self, object_name: str, handler) -> ChamferButton:
        button = ChamferButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self._name_edit = QLineEdit(self)
        self._name_edit.setObjectName("queueNameEdit")
        self._name_edit.setClearButtonEnabled(True)
        top.addWidget(self._name_edit, 1)
        self._create_button = self._button("primaryButton", self._on_create)
        self._rename_button = self._button("secondaryButton", self._on_rename)
        self._delete_button = self._button("secondaryButton", self._on_delete)
        for widget in (self._create_button, self._rename_button, self._delete_button):
            top.addWidget(widget)
        root.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(12)
        self._lists = QListWidget(self)
        self._lists.setObjectName("queueLists")
        self._lists.setMinimumWidth(210)
        self._lists.setMaximumWidth(300)
        self._lists.setWordWrap(True)
        self._lists.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._lists.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._lists.currentRowChanged.connect(self._on_list_selected)
        body.addWidget(self._lists, 0)

        self._right_stack = QStackedWidget(self)
        self._right_stack.setObjectName("queueRightStack")
        detail = QWidget(self._right_stack)
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(8)
        self._heading_label = QLabel(detail)
        self._heading_label.setObjectName("playerContext")
        self._next_label = QLabel(detail)
        self._next_label.setObjectName("queueNextLabel")
        self._next_label.setWordWrap(True)
        self._hint_label = QLabel(detail)
        self._hint_label.setObjectName("queueHintLabel")
        self._hint_label.setWordWrap(True)
        detail_layout.addWidget(self._heading_label)
        detail_layout.addWidget(self._next_label)
        detail_layout.addWidget(self._hint_label)

        self._members_list = _QueueMemberList(detail)
        self._members_list.setObjectName("queueMembers")
        self._members_list.setWordWrap(True)
        self._members_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._members_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._members_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._members_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._members_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._members_list.setDragEnabled(True)
        self._members_list.setAcceptDrops(True)
        self._members_list.setDropIndicatorShown(True)
        self._members_list.itemSelectionChanged.connect(self._update_actions)
        self._members_list.itemDoubleClicked.connect(self._on_member_activated)
        self._members_list.orderChanged.connect(self._on_order_changed)
        detail_layout.addWidget(self._members_list, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._add_button = self._button("secondaryButton", self._on_add_items)
        self._remove_button = self._button("secondaryButton", self._on_remove_selected)
        self._move_up_button = self._button("secondaryButton", self._on_move_up)
        self._move_down_button = self._button("secondaryButton", self._on_move_down)
        self._open_button = self._button("secondaryButton", self._on_open_selected)
        for button in (
            self._add_button,
            self._remove_button,
            self._move_up_button,
            self._move_down_button,
        ):
            actions.addWidget(button)
        actions.addStretch(1)
        actions.addWidget(self._open_button)
        detail_layout.addLayout(actions)

        empty_page = QWidget(self._right_stack)
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        self._empty_label = EmptyState(parent=empty_page)
        empty_layout.addWidget(self._empty_label, 1)
        self._right_stack.addWidget(detail)
        self._right_stack.addWidget(empty_page)
        self._detail_page = detail
        self._empty_page = empty_page
        body.addWidget(self._right_stack, 1)
        root.addLayout(body, 1)

        self._status_label = QLabel(self)
        self._status_label.setObjectName("queueStatusLabel")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

    # ------------------------------------------------------------------ localization
    def retranslate(self) -> None:
        t = self._t
        self._name_edit.setPlaceholderText(t("queue.name.placeholder"))
        self._name_edit.setAccessibleName(t("queue.name.accessible"))
        self._create_button.setText(t("queue.create.button"))
        self._rename_button.setText(t("queue.rename.button"))
        self._delete_button.setText(t("queue.delete.button"))
        self._lists.setAccessibleName(t("queue.lists.accessible"))
        self._members_list.setAccessibleName(t("queue.members.accessible"))
        self._hint_label.setText(t("queue.members.hint"))
        self._add_button.setText(t("queue.add.button"))
        self._remove_button.setText(t("queue.remove.button"))
        self._move_up_button.setText(t("queue.move_up.button"))
        self._move_down_button.setText(t("queue.move_down.button"))
        self._open_button.setText(t("queue.open.button"))
        self._empty_label.set_text(t("queue.empty.summary"), t("queue.empty.detail"))
        self._populate_lists()
        self._populate_detail()

    # ------------------------------------------------------------------ data helpers
    def queue_count(self) -> int:
        try:
            return len(self._service.list_lists())
        except _ERRORS:
            logger.exception("Could not count reading queues")
            return len(self._records)

    def _current_record(self) -> ReadingListRecord | None:
        return next((record for record in self._records if record.id == self._current_id), None)

    def _selected_member(self) -> ReadingListMember | None:
        item = self._members_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return next((member for member in self._members if member.item_id == value), None)

    def _selected_member_ids(self) -> list[int]:
        ids: list[int] = []
        for row in range(self._members_list.count()):
            entry = self._members_list.item(row)
            value = entry.data(Qt.ItemDataRole.UserRole)
            if entry.isSelected() and isinstance(value, int) and not isinstance(value, bool):
                ids.append(value)
        return ids

    def _select_member(self, item_id: int | None) -> None:
        self._members_list.blockSignals(True)
        self._members_list.clearSelection()
        for row in range(self._members_list.count()):
            entry = self._members_list.item(row)
            if entry.data(Qt.ItemDataRole.UserRole) == item_id:
                self._members_list.setCurrentRow(row)
                entry.setSelected(True)
                break
        self._members_list.blockSignals(False)
        self._update_actions()

    # ------------------------------------------------------------------ rendering
    def refresh(
        self,
        *,
        select_id: int | None = None,
        select_member_id: int | None = None,
        prefer_index: int | None = None,
    ) -> None:
        target = select_id if select_id is not None else self._current_id
        preserve = (target,) if target is not None else ()
        generation = self.list_state.request(preserve_keys=preserve)
        try:
            self._records = self._service.list_lists()
        except _ERRORS:
            logger.exception("Could not load reading queues")
            self._records = []
            if generation is not None:
                self.list_state.fail(generation, "Could not load reading queues")
        else:
            if generation is not None:
                self.list_state.apply_result(
                    generation,
                    [record.id for record in self._records],
                    total=len(self._records),
                )
        restored = self.list_state.selected_keys
        remembered = restored[0] if restored else None
        resolved_target = (
            remembered
            if isinstance(remembered, int) and not isinstance(remembered, bool)
            else target
        )
        self._updating = True
        try:
            self._populate_lists(select_id=resolved_target, prefer_index=prefer_index)
            self.list_state.set_selected_keys(
                (self._current_id,) if self._current_id is not None else ()
            )
            self._populate_detail(select_member_id=select_member_id)
        finally:
            self._updating = False
        self._update_actions()

    def _populate_lists(
        self, *, select_id: int | None = None, prefer_index: int | None = None
    ) -> None:
        self._lists.blockSignals(True)
        self._lists.clear()
        selected_row = -1
        for row, record in enumerate(self._records):
            item = QListWidgetItem(
                self._t("queue.list.entry", name=record.name, count=record.item_count)
            )
            item.setData(Qt.ItemDataRole.UserRole, record.id)
            item.setToolTip(record.name)
            self._lists.addItem(item)
            if record.id == select_id:
                selected_row = row
        if selected_row < 0 and prefer_index is not None and self._records:
            if 0 <= prefer_index < len(self._records):
                selected_row = prefer_index
        if selected_row < 0 and self._records:
            selected_row = 0
        if selected_row >= 0:
            self._lists.setCurrentRow(selected_row)
            self._current_id = self._records[selected_row].id
        else:
            self._current_id = None
        self._lists.blockSignals(False)

    def _populate_detail(self, *, select_member_id: int | None = None) -> None:
        record = self._current_record()
        if record is None:
            self._members = []
            self._members_list.blockSignals(True)
            self._members_list.clear()
            self._members_list.blockSignals(False)
            self._right_stack.setCurrentWidget(self._empty_page)
            self._heading_label.setText("")
            self._next_label.setText("")
            self._update_actions()
            return
        self._right_stack.setCurrentWidget(self._detail_page)
        try:
            members = self._service.list_members(record.id)
            next_member = self._service.next_member(record.id)
        except _ERRORS:
            logger.exception("Could not load members of queue %s", record.id)
            members = []
            next_member = None
        self._members = members
        t = self._t
        self._heading_label.setText(t("queue.members.heading", count=len(members)))
        if not members:
            self._next_label.setText(t("queue.members.empty"))
        elif next_member is not None:
            self._next_label.setText(t("queue.next.label", title=next_member.effective_title))
        else:
            self._next_label.setText(t("queue.next.none"))
        self._members_list.blockSignals(True)
        self._members_list.clear()
        for position, member in enumerate(members, start=1):
            progress = self._progress_text(member)
            row = QListWidgetItem(
                f"{position:02d}  {member.effective_title}\n{member.category} / {progress}"
            )
            row.setData(Qt.ItemDataRole.UserRole, member.item_id)
            row.setToolTip(member.relative_path or member.name)
            self._members_list.addItem(row)
            apply_two_line_row(
                self._members_list,
                row,
                primary=f"{position:02d}  {member.effective_title}",
                secondary=f"{member.category} / {progress}",
            )
        self._members_list.blockSignals(False)
        self._select_member(select_member_id)
        if record.name != self._name_edit.text():
            self._name_edit.setText(record.name)

    def _progress_text(self, member: ReadingListMember) -> str:
        kind = member.progress_kind
        if kind in {"completed", "missing"}:
            return self._t(f"queue.progress.{kind}")
        if kind == "in_progress":
            percent = member.progress_percent if member.progress_percent is not None else 0.0
            return self._t("queue.progress.in_progress", percent=f"{percent:.0f}")
        return self._t("queue.progress.not_started")

    def _update_actions(self) -> None:
        has_record = self._current_record() is not None
        self._name_edit.setEnabled(True)
        self._create_button.setEnabled(True)
        self._rename_button.setEnabled(has_record)
        self._delete_button.setEnabled(has_record)
        self._add_button.setEnabled(has_record)
        selected = self._selected_member()
        has_member = selected is not None
        self._remove_button.setEnabled(bool(self._selected_member_ids()))
        self._open_button.setEnabled(selected is not None and not selected.is_missing)
        row = self._members_list.currentRow()
        count = self._members_list.count()
        self._move_up_button.setEnabled(has_member and row > 0)
        self._move_down_button.setEnabled(has_member and 0 <= row < count - 1)

    # ------------------------------------------------------------------ queue actions
    def _on_list_selected(self, row: int) -> None:
        if self._updating:
            return
        entry = self._lists.item(row) if row >= 0 else None
        value = entry.data(Qt.ItemDataRole.UserRole) if entry is not None else None
        self._current_id = value if isinstance(value, int) and not isinstance(value, bool) else None
        if self._current_id is not None:
            record = self._current_record()
            if record is not None:
                self._name_edit.setText(record.name)
        self._populate_detail()

    def _on_create(self) -> None:
        t = self._t
        name = self._name_edit.text()
        if not name.strip():
            self._show_status(
                t("queue.error.create", detail=t("queue.error.name_required")), error=True
            )
            return
        try:
            record = self._service.create_list(name)
        except _ERRORS as exc:
            logger.info("Could not create queue: %s", exc)
            self._show_status(t("queue.error.create", detail=str(exc)), error=True)
            return
        self.refresh(select_id=record.id)
        self._name_edit.setText(record.name)
        self._show_status(t("queue.created", name=record.name))
        self.contentChanged.emit()

    def _on_rename(self) -> None:
        t = self._t
        record = self._current_record()
        if record is None:
            return
        name = self._name_edit.text()
        if not name.strip():
            self._show_status(
                t("queue.error.save", detail=t("queue.error.name_required")), error=True
            )
            return
        try:
            saved = self._service.rename_list(record.id, name)
        except _ERRORS as exc:
            logger.info("Could not rename queue %s: %s", record.id, exc)
            self._show_status(t("queue.error.save", detail=str(exc)), error=True)
            return
        self.refresh(select_id=saved.id)
        self._show_status(t("queue.renamed", name=saved.name))
        self.contentChanged.emit()

    def _on_delete(self) -> None:
        t = self._t
        record = self._current_record()
        if record is None:
            return
        answer = QMessageBox.question(
            self,
            t("queue.delete.title"),
            t("queue.delete.text", name=record.name, count=record.item_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._show_status(t("queue.delete.cancelled"))
            return
        index = next((i for i, item in enumerate(self._records) if item.id == record.id), 0)
        try:
            self._service.delete_list(record.id)
        except _ERRORS as exc:
            logger.info("Could not delete queue %s: %s", record.id, exc)
            self._show_status(t("queue.error.delete", detail=str(exc)), error=True)
            return
        self._current_id = None
        self.refresh(prefer_index=min(index, max(0, len(self._records) - 2)))
        self._show_status(t("queue.deleted", name=record.name))
        self.contentChanged.emit()

    # ------------------------------------------------------------------ member actions
    def _record_receipt(self, result: ReadingListMutationResult) -> OperationReceipt:
        receipt = record_reading_list_change(self._service, self._context.undo, result)
        self.last_receipt = receipt
        self.receiptRecorded.emit(receipt)
        return receipt

    def _on_add_items(self) -> None:
        t = self._t
        record = self._current_record()
        if record is None:
            return
        existing = {member.item_id for member in self._members}
        picker = CollectionItemPickerDialog(
            self._library,
            existing,
            self._context.translator,
            self,
            description_override=t("queue.picker.description"),
        )
        accepted = exec_and_release(picker) == QDialog.DialogCode.Accepted
        chosen = picker.selected_item_ids() if accepted else []
        if not accepted or not chosen:
            return
        try:
            result = self._service.add_items_with_snapshot(record.id, chosen)
        except _ERRORS as exc:
            logger.info("Could not add items to queue %s: %s", record.id, exc)
            self._show_status(t("queue.error.add", detail=str(exc)), error=True)
            return
        self._record_receipt(result)
        last_added = result.item_ids[-1] if result.item_ids else None
        self.refresh(select_id=record.id, select_member_id=last_added)
        if result.success_count:
            self._show_status(t("queue.added", count=result.success_count))
        else:
            self._show_status(t("queue.added.none"))
        self.contentChanged.emit()

    def _on_remove_selected(self) -> None:
        t = self._t
        record = self._current_record()
        if record is None:
            return
        known = {member.item_id for member in self._members}
        chosen = [item_id for item_id in self._selected_member_ids() if item_id in known]
        if not chosen:
            return
        try:
            result = self._service.remove_items_with_snapshot(record.id, chosen)
        except _ERRORS as exc:
            logger.info("Could not remove items from queue %s: %s", record.id, exc)
            self.refresh(select_id=record.id)
            self._show_status(t("queue.error.remove", detail=str(exc)), error=True)
            return
        self._record_receipt(result)
        self.refresh(select_id=record.id)
        self._show_status(t("queue.removed", count=result.success_count))
        self.contentChanged.emit()

    def _member_ids_in_order(self) -> list[int]:
        ids: list[int] = []
        for row in range(self._members_list.count()):
            value = self._members_list.item(row).data(Qt.ItemDataRole.UserRole)
            if isinstance(value, int) and not isinstance(value, bool):
                ids.append(value)
        return ids

    def _apply_order(self, order_ids: list[int], *, select_member_id: int | None) -> None:
        t = self._t
        record = self._current_record()
        if record is None:
            return
        current = [member.item_id for member in self._members]
        if order_ids == current:
            self._show_status(t("queue.reordered.none"))
            return
        try:
            result = self._service.reorder_items_with_snapshot(record.id, order_ids)
        except _ERRORS as exc:
            logger.info("Could not reorder queue %s: %s", record.id, exc)
            self.refresh(select_id=record.id, select_member_id=select_member_id)
            self._show_status(t("queue.error.reorder", detail=str(exc)), error=True)
            return
        if result.success_count:
            self._record_receipt(result)
        self.refresh(select_id=record.id, select_member_id=select_member_id)
        if result.success_count:
            self._show_status(t("queue.reordered"))
        else:
            self._show_status(t("queue.reordered.none"))
        self.contentChanged.emit()

    def _on_order_changed(self) -> None:
        if self._updating:
            return
        selected = self._selected_member()
        selected_id = selected.item_id if selected is not None else None
        self._apply_order(self._member_ids_in_order(), select_member_id=selected_id)

    def _move_selected(self, delta: int) -> None:
        selected = self._selected_member()
        if selected is None:
            return
        order = [member.item_id for member in self._members]
        try:
            index = order.index(selected.item_id)
        except ValueError:
            return
        target = index + delta
        if not 0 <= target < len(order):
            return
        order[index], order[target] = order[target], order[index]
        self._apply_order(order, select_member_id=selected.item_id)

    def _on_move_up(self) -> None:
        self._move_selected(-1)

    def _on_move_down(self) -> None:
        self._move_selected(1)

    def _on_member_activated(self, _item: QListWidgetItem) -> None:
        self._on_open_selected()

    def _on_open_selected(self) -> None:
        member = self._selected_member()
        if member is None or member.is_missing:
            return
        self.openItemRequested.emit(member.item_id)

    # ------------------------------------------------------------------ status
    def _show_status(self, text: str, *, error: bool = False) -> None:
        announce_status(self._status_label, text, transient=not error)
        set_text_tone(self._status_label, "attention" if error else "ink")
