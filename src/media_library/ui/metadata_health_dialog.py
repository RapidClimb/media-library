"""Metadata health overview dialog: incomplete records and quick jump."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..metadata_health import (
    HEALTH_ISSUES,
    MetadataHealthRecord,
    collect_metadata_health,
)
from .dialog_scaffold import DialogHeader
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .metadata_dialog import MetadataDialog

if TYPE_CHECKING:
    from ..app import AppContext


class MetadataHealthDialog(QDialog):
    """List media items with missing metadata fields and open their editor."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._records: list[MetadataHealthRecord] = []
        self._visible: list[MetadataHealthRecord] = []
        self.setObjectName("metadataHealthDialog")
        self.setWindowTitle(self._t("health.title"))
        self.setModal(True)
        self.setMinimumSize(720, 560)
        self.resize(820, 640)
        self._build_ui()
        polish_endfield(self)
        self._reload_records()

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(0)
        self._header = DialogHeader(
            self,
            eyebrow=t("health.badge"),
            title=t("health.title"),
            description=t("health.intro"),
        )
        self._header.add_to(outer)
        outer.addSpacing(16)
        self._summary_label = QLabel("", self)
        self._summary_label.setObjectName("metadataStatus")
        self._summary_label.setWordWrap(True)
        outer.addWidget(self._summary_label)
        outer.addSpacing(8)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_label = QLabel(t("health.filter.label"), self)
        filter_label.setObjectName("detailKey")
        filter_row.addWidget(filter_label)
        self._filter_combo = QComboBox(self)
        self._filter_combo.setObjectName("categoryCombo")
        self._filter_combo.addItem(t("health.filter.all"), "all")
        for issue in HEALTH_ISSUES:
            self._filter_combo.addItem(t(f"health.issue.{issue}"), issue)
        self._filter_combo.currentIndexChanged.connect(self._refresh_list)
        filter_row.addWidget(self._filter_combo)
        filter_row.addStretch(1)
        outer.addLayout(filter_row)
        outer.addSpacing(8)

        self._list = QListWidget(self)
        self._list.setObjectName("tagList")
        self._list.setAccessibleName(t("health.title"))
        self._list.currentItemChanged.connect(self._on_selection_changed)
        self._list.itemDoubleClicked.connect(lambda _item: self._open_selected())
        outer.addWidget(self._list, 1)
        outer.addSpacing(8)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self._open_button = QPushButton(t("health.open_button"), self)
        self._open_button.setObjectName("primaryButton")
        self._open_button.setEnabled(False)
        self._open_button.clicked.connect(self._open_selected)
        buttons.addWidget(self._open_button)
        buttons.addStretch(1)
        close = QPushButton(t("health.close"), self)
        close.setObjectName("secondaryButton")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        outer.addLayout(buttons)

    def _reload_records(self) -> None:
        self._records = collect_metadata_health(
            self._context.library, self._context.metadata, self._context.tags
        )
        self._refresh_list()

    def _refresh_list(self, *_args) -> None:
        t = self._t
        counts = dict.fromkeys(HEALTH_ISSUES, 0)
        for record in self._records:
            for issue in record.missing:
                if issue in counts:
                    counts[issue] += 1
        unhealthy = sum(1 for record in self._records if not record.healthy)
        self._summary_label.setText(
            t(
                "health.summary",
                total=len(self._records),
                unhealthy=unhealthy,
                **counts,
            )
        )
        selected = str(self._filter_combo.currentData() or "all")
        self._visible = [
            record
            for record in self._records
            if not record.healthy and (selected == "all" or selected in record.missing)
        ]
        self._list.blockSignals(True)
        self._list.clear()
        if not self._visible:
            placeholder = QListWidgetItem(t("health.list.empty"))
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list.addItem(placeholder)
        else:
            for record in self._visible:
                issues = " / ".join(t(f"health.issue.{issue}") for issue in record.missing)
                category_key = f"library.cover.{record.item.category}"
                category_label = t(category_key)
                if category_label == category_key:
                    category_label = record.item.category
                item = QListWidgetItem(
                    f"[{category_label}] {record.item.effective_title} — {issues}"
                )
                item.setData(Qt.ItemDataRole.UserRole, record.item.id)
                item.setToolTip(record.item.full_path)
                self._list.addItem(item)
        self._list.blockSignals(False)
        self._open_button.setEnabled(False)

    def _current_record(self) -> MetadataHealthRecord | None:
        current = self._list.currentItem()
        if current is None:
            return None
        item_id = current.data(Qt.ItemDataRole.UserRole)
        if item_id is None:
            return None
        return next((record for record in self._visible if record.item.id == int(item_id)), None)

    def _on_selection_changed(self, *_args) -> None:
        self._open_button.setEnabled(self._current_record() is not None)

    def _open_selected(self) -> None:
        record = self._current_record()
        if record is None:
            return
        dialog = MetadataDialog(self._context, record.item, self)
        exec_and_release(dialog)
        self._reload_records()
