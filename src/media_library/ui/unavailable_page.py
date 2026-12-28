"""Unavailable buffer page (N-14).

Lists roots that are offline / path-missing, items a scan marked as missing,
and inbox moves currently in flight.  Every row names its reason, last seen
time and owning root / volume; recovery is driven by the main window, which
rescans when a root comes back and asks this page to reload.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..library import FOLDER_CATEGORIES
from ..unavailable import (
    REASON_ITEM_MISSING,
    REASON_MOVING,
    REASON_ROOT_MISSING,
    REASON_VOLUME_OFFLINE,
    ROOT_REASONS,
    UNAVAILABLE_REASONS,
    UnavailableEntry,
    UnavailableRoot,
    UnavailableService,
    UnavailableSnapshot,
)
from .dialog_scaffold import WrappedLabel
from .endfield_widgets import ChamferButton, ElidedLabel
from .features.storage.decision_flow import wrapped_item_height
from .formatting import format_local_time
from .paint_kit import SPACE_SCALE as S
from .paint_kit import ui_font

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

_GROUP_HEADER_HEIGHT = 32
_ROW_MIN_HEIGHT = 76
_HEADER_ROLE = "group"
_ROOT_ROLE = "root"
_ENTRY_ROLE = "entry"


class UnavailablePage(QWidget):
    """Full-width view listing unavailable roots / entries with recovery actions."""

    relocateRequested = Signal()
    rootsRequested = Signal()
    activityRequested = Signal()

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._service = UnavailableService(context.database, context.library, context.mover)
        self._t = context.translator.tr
        self._snapshot = UnavailableSnapshot()
        self._entry_rows = 0
        self._group_rows = 0
        self._build_ui()
        self.retranslate()
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["sm"])

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(S["sm"])
        self._summary_label = ElidedLabel(self)
        self._summary_label.setObjectName("unavailableSummary")
        self._summary_label.setMinimumWidth(0)
        self._summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        header_row.addWidget(self._summary_label, 1)
        self._relocate_button = ChamferButton(self)
        self._relocate_button.setObjectName("miniButton")
        self._relocate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._relocate_button.clicked.connect(lambda: self.relocateRequested.emit())
        header_row.addWidget(self._relocate_button)
        self._roots_button = ChamferButton(self)
        self._roots_button.setObjectName("miniButton")
        self._roots_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._roots_button.clicked.connect(lambda: self.rootsRequested.emit())
        header_row.addWidget(self._roots_button)
        self._activity_button = ChamferButton(self)
        self._activity_button.setObjectName("miniButton")
        self._activity_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._activity_button.clicked.connect(lambda: self.activityRequested.emit())
        header_row.addWidget(self._activity_button)
        layout.addLayout(header_row)

        self._body_stack = QStackedWidget(self)
        self._list = QListWidget(self._body_stack)
        self._list.setObjectName("unavailableList")
        self._list.setWordWrap(True)
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.setUniformItemSizes(False)
        self._list.setFont(ui_font(13, 500))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body_stack.addWidget(self._list)

        empty_panel = QWidget(self._body_stack)
        empty_panel.setObjectName("unavailableEmptyPanel")
        empty_layout = QVBoxLayout(empty_panel)
        empty_layout.setContentsMargins(S["xl"], S["xl"], S["xl"], S["xl"])
        empty_layout.setSpacing(S["sm"])
        empty_layout.addStretch(1)
        self._empty_title = WrappedLabel("", empty_panel, max_width=560)
        self._empty_title.setObjectName("unavailableEmptyTitle")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._empty_title, 0, Qt.AlignmentFlag.AlignHCenter)
        self._empty_description = WrappedLabel("", empty_panel, max_width=560)
        self._empty_description.setObjectName("unavailableEmptyDescription")
        self._empty_description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._empty_description, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)
        self._body_stack.addWidget(empty_panel)
        layout.addWidget(self._body_stack, 1)

    # ------------------------------------------------------------------ data
    @property
    def snapshot(self) -> UnavailableSnapshot:
        return self._snapshot

    @property
    def row_count(self) -> int:
        """Number of selectable entry rows currently shown (group/root rows excluded)."""
        return self._entry_rows

    @property
    def group_count(self) -> int:
        return self._group_rows

    def refresh(self, query: str = "") -> UnavailableSnapshot:
        """Re-read the read-only snapshot and rebuild the list."""
        del query
        try:
            self._snapshot = self._service.snapshot()
        except Exception:
            logger.exception("Could not build the unavailable snapshot")
        self._render(self._snapshot)
        return self._snapshot

    def render_snapshot(self, snapshot: UnavailableSnapshot) -> None:
        """Render an existing snapshot without hitting the database."""
        self._snapshot = snapshot
        self._render(snapshot)

    def retranslate(self) -> None:
        t = self._t
        self._relocate_button.setText(t("unavailable.action.relocate"))
        self._relocate_button.setAccessibleName(t("unavailable.action.relocate"))
        self._relocate_button.setToolTip(t("unavailable.action.relocate.tooltip"))
        self._roots_button.setText(t("unavailable.action.roots"))
        self._roots_button.setAccessibleName(t("unavailable.action.roots"))
        self._roots_button.setToolTip(t("unavailable.action.roots.tooltip"))
        self._activity_button.setText(t("unavailable.action.activity"))
        self._activity_button.setAccessibleName(t("unavailable.action.activity"))
        self._activity_button.setToolTip(t("unavailable.action.activity.tooltip"))
        self._empty_title.setText(t("unavailable.empty.title"))
        self._empty_description.setText(t("unavailable.empty.description"))
        self._render(self._snapshot)

    # ------------------------------------------------------------------ rendering
    def _category_label(self, category: str) -> str:
        if category in FOLDER_CATEGORIES or category in {"all", "bookmarks", "inbox"}:
            return self._t(f"nav.{category}")
        return category

    def _volume_text(self, label: str, serial: str) -> str:
        if label and serial:
            return self._t("unavailable.volume", label=label, serial=serial)
        return label or serial

    def _time_text(self, stamp: str | None) -> str:
        if not stamp:
            return ""
        return format_local_time(stamp)

    def _method_label(self, method: str) -> str:
        if method in {"rename", "copy_verify_delete", "pending"}:
            return self._t(f"unavailable.method.{method}")
        return method

    def _operation_label(self, operation: str) -> str:
        if operation in {"move", "undo"}:
            return self._t(f"unavailable.operation.{operation}")
        return operation

    def _root_text(self, root: UnavailableRoot) -> str:
        volume = self._volume_text(root.volume_label, root.volume_serial) or root.known_path
        lines = [
            self._t(
                "unavailable.root.title",
                category=self._category_label(root.category),
                volume=volume,
            )
        ]
        detail = [self._t("unavailable.root.detail", path=root.known_path, count=root.item_count)]
        last_seen = self._time_text(root.last_seen_at)
        if last_seen:
            detail.append(self._t("unavailable.last_seen", time=last_seen))
        lines.append(" │ ".join(detail))
        return "\n".join(lines)

    def _entry_text(self, entry: UnavailableEntry) -> str:
        lines = [
            self._t(
                "unavailable.entry.title",
                title=entry.display_title,
                category=self._category_label(entry.category),
                reason=self._t(f"unavailable.reason.{entry.reason}"),
            )
        ]
        meta: list[str] = []
        if entry.reason != REASON_MOVING and (entry.volume_label or entry.volume_serial):
            meta.append(
                self._t(
                    "unavailable.entry.volume",
                    volume=self._volume_text(entry.volume_label, entry.volume_serial),
                )
            )
        last_seen = self._time_text(entry.last_seen_at)
        if last_seen:
            meta.append(self._t("unavailable.last_seen", time=last_seen))
        if entry.rating > 0:
            meta.append(self._t("unavailable.meta.rating", rating=entry.rating))
        if entry.tags:
            meta.append(
                self._t(
                    "unavailable.meta.tags",
                    tags=self._t("unavailable.list_separator").join(entry.tags),
                )
            )
        if entry.collections:
            meta.append(
                self._t(
                    "unavailable.meta.collections",
                    collections=self._t("unavailable.list_separator").join(entry.collections),
                )
            )
        if meta:
            lines.append(" │ ".join(meta))
        path_line = self._t("unavailable.entry.path", path=entry.full_path)
        if entry.reason == REASON_MOVING and entry.destination_path:
            path_line = (
                path_line
                + " │ "
                + self._t(
                    "unavailable.entry.moving",
                    destination=entry.destination_path,
                    method=self._method_label(entry.move_method),
                    operation=self._operation_label(entry.operation),
                )
            )
        lines.append(path_line)
        return "\n".join(lines)

    def _group_text(self, reason: str, snapshot: UnavailableSnapshot) -> str:
        counts = snapshot.counts
        if reason in ROOT_REASONS:
            roots = len(snapshot.roots_for(reason))
            return self._t(f"unavailable.group.{reason}", roots=roots, count=counts.get(reason, 0))
        return self._t(f"unavailable.group.{reason}", count=counts.get(reason, 0))

    def _render(self, snapshot: UnavailableSnapshot) -> None:
        t = self._t
        counts = snapshot.counts
        summary = t(
            "unavailable.summary",
            total=snapshot.total,
            volume_offline=counts.get(REASON_VOLUME_OFFLINE, 0),
            path_missing=counts.get(REASON_ROOT_MISSING, 0),
            item_missing=counts.get(REASON_ITEM_MISSING, 0),
            moving=counts.get(REASON_MOVING, 0),
        )
        self._summary_label.setText(summary)
        self._summary_label.setToolTip(summary)
        self._summary_label.setAccessibleName(summary)
        self._list.clear()
        self._entry_rows = 0
        self._group_rows = 0
        if snapshot.is_empty:
            self._body_stack.setCurrentIndex(1)
            return
        self._body_stack.setCurrentIndex(0)
        for reason in UNAVAILABLE_REASONS:
            roots = snapshot.roots_for(reason) if reason in ROOT_REASONS else ()
            entries = snapshot.entries_for(reason)
            if not roots and not entries:
                continue
            header = QListWidgetItem(self._group_text(reason, snapshot))
            header.setFlags(Qt.ItemFlag.ItemIsEnabled)
            header.setFont(ui_font(13, 700))
            header.setData(Qt.ItemDataRole.UserRole, _HEADER_ROLE)
            self._list.addItem(header)
            self._group_rows += 1
            for root in roots:
                root_item = QListWidgetItem(self._root_text(root))
                root_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                root_item.setData(Qt.ItemDataRole.UserRole, _ROOT_ROLE)
                root_item.setData(Qt.ItemDataRole.UserRole + 1, root.root_id)
                self._list.addItem(root_item)
            for entry in entries:
                entry_item = QListWidgetItem(self._entry_text(entry))
                entry_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                entry_item.setData(Qt.ItemDataRole.UserRole, _ENTRY_ROLE)
                self._list.addItem(entry_item)
                self._entry_rows += 1
        self._resize_rows()

    def _resize_rows(self) -> None:
        for row in range(self._list.count()):
            item = self._list.item(row)
            if item is None:
                continue
            kind = item.data(Qt.ItemDataRole.UserRole)
            if kind == _HEADER_ROLE:
                item.setSizeHint(QSize(0, _GROUP_HEADER_HEIGHT))
            else:
                item.setSizeHint(
                    QSize(
                        0,
                        wrapped_item_height(self._list, item.text(), min_height=_ROW_MIN_HEIGHT),
                    )
                )

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self._resize_rows()


__all__ = ["UnavailablePage"]
