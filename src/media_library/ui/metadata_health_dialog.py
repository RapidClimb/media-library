"""Metadata health overview dialog: incomplete records and quick jump."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..categories import category_cover_key
from ..metadata_health import (
    HEALTH_ISSUES,
    MetadataHealthRecord,
    collect_metadata_health,
)
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ToneFrame
from .metadata_dialog import MetadataDialog

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class MetadataHealthDialog(CenteredDialog):
    """List incomplete metadata records, open their editor and run DLsite sync."""

    fetch_new_requested = Signal()
    fetch_all_requested = Signal()
    retry_failed_requested = Signal()

    def __init__(
        self,
        context: AppContext,
        parent: QWidget | None = None,
        *,
        sync_host: Any = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._sync_host = sync_host
        self._records: list[MetadataHealthRecord] = []
        self._visible: list[MetadataHealthRecord] = []
        self._sync_connections: list[tuple[Any, Any]] = []
        self.setObjectName("metadataHealthDialog")
        self.setWindowTitle(self._t("health.title"))
        self.setModal(True)
        self.setMinimumSize(720, 640)
        self.resize(820, 700)
        self._build_ui()
        polish_endfield(self)
        self._reload_records()
        self._connect_sync()
        self.register_cleanup(self._detach_sync, name="metadata_health.sync_signals")
        self.refresh_sync()

    def _connect_sync(self) -> None:
        host = self._sync_host
        if host is None:
            return
        ctl = getattr(host, "_metadata_ctl", None)
        if ctl is None:
            return
        for signal_name, handler in (
            ("progress_changed", self.refresh_sync),
            ("state_changed", self.refresh_sync),
            ("finished", self._on_sync_finished),
        ):
            signal = getattr(ctl, signal_name, None)
            if signal is not None:
                signal.connect(handler)
                self._sync_connections.append((signal, handler))

    def _detach_sync(self) -> None:
        connections = list(self._sync_connections)
        self._sync_connections.clear()
        for signal, handler in connections:
            try:
                signal.disconnect(handler)
            except RuntimeError, TypeError:
                pass

    def refresh_sync(self, *_args) -> None:
        """Mirror the window's DLsite sync availability, counts and progress."""
        host = self._sync_host
        if host is None or not hasattr(self, "_sync_frame"):
            return
        try:
            dlsite_sync = getattr(host, "_dlsite_sync", None)
            available = bool(host._dlsite_online_enabled()) and dlsite_sync is not None
        except Exception:
            available = False
        self._sync_frame.setVisible(available)
        if not available:
            return
        t = self._t
        ctl = host._metadata_ctl
        try:
            new_count = len(ctl.new_targets())
            all_count = len(ctl.all_targets())
            pending_count = ctl.pending_count()
        except Exception:
            logger.exception("Could not count DLsite metadata targets")
            new_count = all_count = pending_count = 0
        active = bool(ctl.active)
        self._fetch_new_metadata_button.setText(t("metadata.fetch.new_button", count=new_count))
        self._fetch_new_metadata_button.setToolTip(t("metadata.fetch.new_tooltip"))
        self._fetch_new_metadata_button.setEnabled(not active and new_count > 0)
        self._fetch_all_metadata_button.setText(t("metadata.fetch.all_button", count=all_count))
        self._fetch_all_metadata_button.setToolTip(t("metadata.fetch.all_tooltip"))
        self._fetch_all_metadata_button.setEnabled(not active and all_count > 0)
        self._retry_failed_metadata_button.setText(
            t("metadata.retry.pending_button", count=pending_count)
        )
        self._retry_failed_metadata_button.setToolTip(t("metadata.retry.pending_tooltip"))
        self._retry_failed_metadata_button.setEnabled(not active and pending_count > 0)
        self._retry_failed_metadata_button.setVisible(pending_count > 0)
        self._sync_progress_label.setVisible(active)
        self._sync_progress_bar.setVisible(active)
        if active:
            if ctl.current_rj:
                text = t(
                    "metadata.fetch.progress_label",
                    rj=ctl.current_rj,
                    done=ctl.done,
                    total=ctl.total,
                )
            else:
                text = t("metadata.fetch.progress_start", total=ctl.total)
            self._sync_progress_label.setText(text)
            self._sync_progress_bar.setRange(0, max(1, ctl.total))
            self._sync_progress_bar.setValue(min(max(0, ctl.done), max(1, ctl.total)))

    def _on_sync_finished(self, *_args) -> None:
        self._reload_records()
        self.refresh_sync()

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
        self._sync_frame = ToneFrame(self)
        self._sync_frame.setObjectName("healthSyncFrame")
        sync_layout = QVBoxLayout(self._sync_frame)
        sync_layout.setContentsMargins(16, 12, 12, 12)
        sync_layout.setSpacing(8)
        sync_top = QHBoxLayout()
        sync_top.setSpacing(8)
        self._sync_heading = QLabel(t("metadata.sync.heading"), self._sync_frame)
        self._sync_heading.setObjectName("metadataGroupLabel")
        sync_top.addWidget(self._sync_heading)
        self._sync_hint = QLabel(t("metadata.sync.hint"), self._sync_frame)
        self._sync_hint.setObjectName("metadataHint")
        self._sync_hint.setWordWrap(True)
        sync_top.addWidget(self._sync_hint, 1)
        sync_layout.addLayout(sync_top)
        sync_actions = QHBoxLayout()
        sync_actions.setSpacing(8)
        self._fetch_new_metadata_button = QPushButton(self._sync_frame)
        self._fetch_new_metadata_button.setObjectName("secondaryButton")
        self._fetch_new_metadata_button.clicked.connect(
            lambda _checked=False: self.fetch_new_requested.emit()
        )
        self._fetch_all_metadata_button = QPushButton(self._sync_frame)
        self._fetch_all_metadata_button.setObjectName("secondaryButton")
        self._fetch_all_metadata_button.clicked.connect(
            lambda _checked=False: self.fetch_all_requested.emit()
        )
        self._retry_failed_metadata_button = QPushButton(self._sync_frame)
        self._retry_failed_metadata_button.setObjectName("secondaryButton")
        self._retry_failed_metadata_button.clicked.connect(
            lambda _checked=False: self.retry_failed_requested.emit()
        )
        for button in (
            self._fetch_new_metadata_button,
            self._fetch_all_metadata_button,
            self._retry_failed_metadata_button,
        ):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoDefault(False)
            sync_actions.addWidget(button)
        sync_actions.addStretch(1)
        sync_layout.addLayout(sync_actions)
        sync_progress_row = QHBoxLayout()
        sync_progress_row.setSpacing(12)
        self._sync_progress_label = QLabel("", self._sync_frame)
        self._sync_progress_label.setObjectName("healthSyncStatus")
        self._sync_progress_label.setMinimumWidth(0)
        self._sync_progress_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        sync_progress_row.addWidget(self._sync_progress_label, 1)
        self._sync_progress_bar = QProgressBar(self._sync_frame)
        self._sync_progress_bar.setObjectName("metadataProgress")
        self._sync_progress_bar.setTextVisible(False)
        self._sync_progress_bar.setFixedHeight(8)
        self._sync_progress_bar.setMinimumWidth(160)
        self._sync_progress_bar.setRange(0, 1)
        self._sync_progress_bar.setValue(0)
        sync_progress_row.addWidget(self._sync_progress_bar)
        sync_layout.addLayout(sync_progress_row)
        self._sync_progress_label.hide()
        self._sync_progress_bar.hide()
        self._sync_frame.hide()
        outer.addWidget(self._sync_frame)
        outer.addSpacing(12)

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
        self._list.setWordWrap(True)
        self._list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setUniformItemSizes(False)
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
                category_key = category_cover_key(record.item.category)
                category_label = t(category_key)
                if category_label == category_key:
                    category_label = record.item.category
                item = QListWidgetItem(
                    f"[{category_label}] {record.item.effective_title} — {issues}"
                )
                item.setData(Qt.ItemDataRole.UserRole, record.item.id)
                item.setToolTip(f"{item.text()}\n{record.item.full_path}")
                self._list.addItem(item)
        self._list.blockSignals(False)
        self._refresh_item_heights()
        self._open_button.setEnabled(False)

    def _row_height(self, text: str) -> int:
        metrics = self._list.fontMetrics()
        width = max(120, self._list.viewport().width() - 32)
        bounds = metrics.boundingRect(
            QRect(0, 0, width, 10000),
            int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere),
            text,
        )
        return max(30, bounds.height() + 12)

    def _refresh_item_heights(self) -> None:
        if not hasattr(self, "_list"):
            return
        for row in range(self._list.count()):
            item = self._list.item(row)
            if item is not None:
                item.setSizeHint(QSize(0, self._row_height(item.text())))

    def resizeEvent(self, event) -> None:  # Qt override
        super().resizeEvent(event)
        self._refresh_item_heights()

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._refresh_item_heights()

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
