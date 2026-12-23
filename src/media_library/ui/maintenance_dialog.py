"""Collection health dialog: roots, missing items, relinking, fingerprints, history.

Every action here only changes catalog rows (or rebuilds fingerprints) - no
media file is moved, renamed, or deleted. Relocation and relinking ask for
confirmation first and are recorded in ``maintenance_history`` so they can be
undone from the same dialog. Fingerprint building runs on a ``QThreadPool``
worker and reports progress through Qt signals.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect, QSize, Qt, QThreadPool, Slot
from PySide6.QtGui import QCloseEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..fingerprint_index import FingerprintRefreshReport
from ..identity import FILE_ALGO, TREE_ALGO
from ..library import LibraryError, missing_item_predicate
from ..maintenance import (
    STATE_ONLINE,
    STATE_PATH_MISSING,
    STATE_VOLUME_OFFLINE,
    MaintenanceError,
    MaintenanceHistoryRecord,
    MaintenanceService,
    RelocationCandidate,
    RootHealth,
)
from ..tasks import FingerprintWorker
from .dialog_base import ToolDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield, set_text_tone
from .formatting import format_local_time, format_size
from .paint_kit import text_width

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)

__all__ = ["FingerprintWorker", "MaintenanceDialog"]

_HISTORY_KINDS = frozenset({"item_relink", "root_relocate"})


class MaintenanceDialog(ToolDialog):
    """Bilingual collection checkup: roots, missing items, fingerprints, history."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._library = context.library
        self._maintenance = MaintenanceService(
            context.database,
            resolver=context.library.resolver,
            library=context.library,
        )
        self._fingerprints = context.fingerprints
        self._health: list[RootHealth] = []
        self._missing_items: list[LibraryItem] = []
        self._all_items: dict[int, LibraryItem] = {}
        self._history: list[MaintenanceHistoryRecord] = []
        self._candidates: list[RelocationCandidate] = []
        self._candidate_source_id: int | None = None
        self._fingerprint_running = False
        self._fingerprint_worker: FingerprintWorker | None = None
        self._cancel_event: threading.Event | None = None
        self._last_fingerprint_report: FingerprintRefreshReport | None = None
        self._closing = False

        self.setObjectName("maintenanceDialog")
        self.setWindowTitle(self._t("maintenance.title"))
        self.setModal(True)
        self.setMinimumSize(1000, 640)
        self.resize(1260, 860)
        self._build_ui()
        polish_endfield(self)
        self._refresh_all()
        self._center_on_parent(parent)
        self.fit_to_available_screen()

    # ------------------------------------------------------------------ UI construction
    def _wrap_list_with_empty_state(
        self, view: QListWidget, title: str, hint: str
    ) -> tuple[QStackedWidget, EmptyState]:
        """Place the list in a stack with a centred empty-state page."""
        stack = QStackedWidget(self)
        stack.addWidget(view)
        empty = EmptyState(title, hint, stack)
        stack.addWidget(empty)
        stack.setCurrentWidget(view)
        return stack, empty

    @staticmethod
    def _sync_list_stack(stack: QStackedWidget, view: QListWidget, empty: EmptyState) -> None:
        stack.setCurrentWidget(view if view.count() else empty)

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setObjectName("maintenanceScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        content.setObjectName("maintenanceContent")
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._refresh_button = self._new_button("secondaryButton", self._on_refresh_clicked)
        self._close_button = self._new_button("secondaryButton", self.close)
        side = QWidget(self)
        side_layout = QHBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(8)
        side_layout.addWidget(self._refresh_button)
        side_layout.addWidget(self._close_button)
        self._header = DialogHeader(
            self,
            eyebrow=t("maintenance.badge"),
            title=t("maintenance.title"),
            description=t("maintenance.description"),
            trailing=side,
        )
        self._header.add_to(layout)
        layout.addSpacing(16)

        overview = QHBoxLayout()
        overview.setSpacing(24)
        self._roots_summary_label = QLabel(self)
        self._roots_summary_label.setObjectName("maintenanceRootsSummary")
        self._missing_summary_label = QLabel(self)
        self._missing_summary_label.setObjectName("maintenanceMissingSummary")
        self._fingerprint_summary_label = QLabel(self)
        self._fingerprint_summary_label.setObjectName("maintenanceFingerprintSummary")
        overview.addWidget(self._roots_summary_label)
        overview.addWidget(self._missing_summary_label)
        overview.addWidget(self._fingerprint_summary_label)
        overview.addStretch(1)
        layout.addLayout(overview)
        layout.addSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(24)

        # Left column: roots and missing items.
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(self._new_section_heading(t("maintenance.roots.heading")))
        self._roots_list = self._new_list("maintenanceRootsList", 120)
        self._roots_list.currentRowChanged.connect(self._on_root_selected)
        self._roots_stack, self._roots_empty = self._wrap_list_with_empty_state(
            self._roots_list,
            t("maintenance.roots.empty_title"),
            t("maintenance.roots.empty_hint"),
        )
        left.addWidget(self._roots_stack, 2)
        root_actions = QHBoxLayout()
        root_actions.addStretch(1)
        self._relocate_button = self._new_button("secondaryButton", self._on_relocate_root)
        root_actions.addWidget(self._relocate_button)
        left.addLayout(root_actions)
        left.addSpacing(8)
        left.addWidget(self._new_section_heading(t("maintenance.missing.heading")))
        self._missing_list = self._new_list("maintenanceMissingList", 140)
        self._missing_list.currentRowChanged.connect(self._on_missing_selected)
        self._missing_stack, self._missing_empty = self._wrap_list_with_empty_state(
            self._missing_list,
            t("maintenance.missing.empty_title"),
            t("maintenance.missing.empty_hint"),
        )
        left.addWidget(self._missing_stack, 3)
        missing_actions = QHBoxLayout()
        self._missing_hint_label = QLabel(self)
        self._missing_hint_label.setObjectName("maintenanceMissingHint")
        self._missing_hint_label.setWordWrap(True)
        missing_actions.addWidget(self._missing_hint_label, 1)
        self._find_candidates_button = self._new_button("primaryButton", self._on_find_candidates)
        missing_actions.addWidget(self._find_candidates_button, 0, Qt.AlignmentFlag.AlignBottom)
        left.addLayout(missing_actions)
        body.addLayout(left, 1)

        # Right column: candidates, fingerprints, history.
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self._new_section_heading(t("maintenance.candidates.heading")))
        self._candidate_hint_label = QLabel(self)
        self._candidate_hint_label.setObjectName("maintenanceCandidateHint")
        self._candidate_hint_label.setWordWrap(True)
        right.addWidget(self._candidate_hint_label)
        self._candidates_list = self._new_list("maintenanceCandidateList", 110)
        self._candidates_list.currentRowChanged.connect(self._on_candidate_selected)
        self._candidates_stack, self._candidates_empty = self._wrap_list_with_empty_state(
            self._candidates_list,
            t("maintenance.candidates.empty_title"),
            "",
        )
        right.addWidget(self._candidates_stack, 2)
        relink_actions = QHBoxLayout()
        relink_actions.addStretch(1)
        self._relink_button = self._new_button("primaryButton", self._on_relink)
        relink_actions.addWidget(self._relink_button)
        right.addLayout(relink_actions)
        right.addSpacing(8)

        right.addWidget(self._new_section_heading(t("maintenance.fingerprint.heading")))
        self._fingerprint_section_summary_label = QLabel(self)
        self._fingerprint_section_summary_label.setObjectName("maintenanceFingerprintStats")
        self._fingerprint_section_summary_label.setWordWrap(True)
        right.addWidget(self._fingerprint_section_summary_label)
        self._fingerprint_progress = QProgressBar(self)
        self._fingerprint_progress.setObjectName("maintenanceFingerprintProgress")
        self._fingerprint_progress.setTextVisible(False)
        self._fingerprint_progress.setFixedHeight(8)
        self._fingerprint_progress.setRange(0, 1)
        self._fingerprint_progress.setValue(0)
        self._fingerprint_progress.setVisible(False)
        right.addWidget(self._fingerprint_progress)
        self._fingerprint_status_label = QLabel(self)
        self._fingerprint_status_label.setObjectName("maintenanceFingerprintStatus")
        self._fingerprint_status_label.setWordWrap(True)
        right.addWidget(self._fingerprint_status_label)
        fingerprint_actions = QHBoxLayout()
        fingerprint_actions.setSpacing(8)
        self._fingerprint_button = self._new_button("secondaryButton", self._on_build_fingerprints)
        fingerprint_actions.addWidget(self._fingerprint_button)
        self._fingerprint_cancel_button = self._new_button(
            "secondaryButton", self._on_cancel_fingerprints
        )
        self._fingerprint_cancel_button.setEnabled(False)
        fingerprint_actions.addWidget(self._fingerprint_cancel_button)
        fingerprint_actions.addStretch(1)
        right.addLayout(fingerprint_actions)
        right.addSpacing(8)

        right.addWidget(self._new_section_heading(t("maintenance.history.heading")))
        self._history_list = self._new_list("maintenanceHistoryList", 100)
        self._history_list.currentRowChanged.connect(self._on_history_selected)
        self._history_stack, self._history_empty = self._wrap_list_with_empty_state(
            self._history_list,
            t("maintenance.history.empty_title"),
            t("maintenance.history.empty_hint"),
        )
        right.addWidget(self._history_stack, 2)
        history_actions = QHBoxLayout()
        history_actions.addStretch(1)
        self._undo_button = self._new_button("secondaryButton", self._on_undo)
        history_actions.addWidget(self._undo_button)
        right.addLayout(history_actions)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        layout.addSpacing(8)

        self._status_label = QLabel(self)
        self._status_label.setObjectName("maintenanceStatus")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)
        layout.addSpacing(4)
        hint = QLabel(t("maintenance.hint"), self)
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._roots_summary_label.setToolTip(t("maintenance.overview.roots_tooltip"))
        self._missing_summary_label.setToolTip(t("maintenance.overview.missing_tooltip"))
        self._fingerprint_summary_label.setToolTip(t("maintenance.overview.fingerprints_tooltip"))
        self._refresh_button.setText(t("maintenance.refresh"))
        self._close_button.setText(t("maintenance.close"))
        self._relocate_button.setText(t("maintenance.roots.relocate"))
        self._find_candidates_button.setText(t("maintenance.missing.find"))
        self._relink_button.setText(t("maintenance.relink.button"))
        self._fingerprint_button.setText(t("maintenance.fingerprint.button"))
        self._fingerprint_cancel_button.setText(t("maintenance.fingerprint.cancel"))
        self._undo_button.setText(t("maintenance.history.undo"))
        self._missing_hint_label.setText(t("maintenance.missing.hint"))
        set_text_tone(self._missing_hint_label, "muted")
        set_text_tone(self._candidate_hint_label, "muted")
        set_text_tone(self._fingerprint_status_label, "muted")
        set_text_tone(self._status_label, "muted")

    # ------------------------------------------------------------------ refresh
    def _on_refresh_clicked(self) -> None:
        if self._refresh_all():
            self._show_status(self._t("maintenance.reloaded"))

    def _refresh_all(self) -> bool:
        """Reload roots, missing items, history and fingerprint stats from disk.

        Selections are kept when the same row still exists; the candidate list
        is dropped when its missing item is no longer the selected one.
        """
        previous_root_id = self._selected_root_id()
        previous_missing = self._selected_missing_item()
        previous_missing_id = previous_missing.id if previous_missing is not None else None
        previous_history_id = self._selected_history_id()
        try:
            health = self._maintenance.list_root_health()
            missing_items = self._library.list_items("all", availability="missing")
            all_items = self._library.list_items()
            history = self._maintenance.list_history()
        except (MaintenanceError, LibraryError, sqlite3.Error) as exc:
            logger.exception("Could not refresh the maintenance dialog")
            self._show_status(self._t("maintenance.refresh_failed", detail=str(exc)), error=True)
            return False
        self._health = list(health)
        self._missing_items = list(missing_items)
        self._all_items = {item.id: item for item in all_items}
        self._history = list(history)
        self._populate_roots(select_root_id=previous_root_id)
        self._populate_missing(select_missing_id=previous_missing_id)
        self._populate_history(select_history_id=previous_history_id)
        selected_missing = self._selected_missing_item()
        if (
            self._candidate_source_id is None
            or selected_missing is None
            or selected_missing.id != self._candidate_source_id
        ):
            self._clear_candidates()
        self._update_overview()
        self._update_action_buttons()
        return True

    @staticmethod
    def _fit_item_height(view: QListWidget, item: QListWidgetItem) -> None:
        metrics = view.fontMetrics()
        width = max(160, view.viewport().width() - 32)
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        height = 0
        for paragraph in item.text().split("\n") or [""]:
            bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, paragraph)
            height += max(metrics.lineSpacing(), bounds.height())
        item.setSizeHint(QSize(0, height + 12))

    def _fit_list_rows(self, view: QListWidget) -> None:
        for row in range(view.count()):
            item = view.item(row)
            if item is not None:
                self._fit_item_height(view, item)

    def _fit_all_list_rows(self) -> None:
        for view in (
            getattr(self, "_roots_list", None),
            getattr(self, "_missing_list", None),
            getattr(self, "_history_list", None),
            getattr(self, "_candidates_list", None),
        ):
            if view is not None:
                self._fit_list_rows(view)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_all_list_rows()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._fit_all_list_rows()

    def _populate_roots(self, *, select_root_id: int | None) -> None:
        t = self._t
        self._roots_list.blockSignals(True)
        self._roots_list.clear()
        row_to_select = -1
        for index, entry in enumerate(self._health):
            state_text = t(f"maintenance.roots.state.{entry.state}")
            if entry.state == STATE_ONLINE and entry.resolved_root is not None:
                path_text = str(entry.resolved_root)
            else:
                path_text = entry.last_known_path
            text = t(
                "maintenance.roots.entry",
                category=t(f"nav.{entry.category}"),
                state=state_text,
                path=path_text,
                label=entry.volume_label or "—",
                serial=entry.volume_serial or "—",
                relative=entry.relative_path or "/",
            )
            item = QListWidgetItem(text)
            self._fit_item_height(self._roots_list, item)
            item.setData(Qt.ItemDataRole.UserRole, entry.root_id)
            item.setToolTip(path_text)
            self._roots_list.addItem(item)
            if entry.root_id == select_root_id:
                row_to_select = index
        if row_to_select >= 0:
            self._roots_list.setCurrentRow(row_to_select)
        self._roots_list.blockSignals(False)
        self._sync_list_stack(self._roots_stack, self._roots_list, self._roots_empty)

    def _populate_missing(self, *, select_missing_id: int | None) -> None:
        t = self._t
        self._missing_list.blockSignals(True)
        self._missing_list.clear()
        row_to_select = -1
        for index, entry in enumerate(self._missing_items):
            title = entry.effective_title or entry.name
            if title != entry.name:
                title = f"{title} / {entry.name}"
            missing_at = (
                format_local_time(entry.missing_at)
                if entry.missing_at is not None
                else t("maintenance.missing.unknown_time")
            )
            text = t(
                "maintenance.missing.entry",
                title=title,
                category=t(f"nav.{entry.category}"),
                path=entry.full_path,
                missing_at=missing_at,
            )
            item = QListWidgetItem(text)
            self._fit_item_height(self._missing_list, item)
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            item.setToolTip(entry.full_path)
            self._missing_list.addItem(item)
            if entry.id == select_missing_id:
                row_to_select = index
        if row_to_select >= 0:
            self._missing_list.setCurrentRow(row_to_select)
        self._missing_list.blockSignals(False)
        self._sync_list_stack(self._missing_stack, self._missing_list, self._missing_empty)
        self._on_missing_selected(self._missing_list.currentRow())

    def _history_kind_text(self, kind: str) -> str:
        if kind in _HISTORY_KINDS:
            return self._t(f"maintenance.history.kind.{kind}")
        return kind

    def _history_target_text(self, record: MaintenanceHistoryRecord) -> str:
        if record.kind == "item_relink":
            item = self._all_items.get(record.target_id)
            if item is not None:
                return self._t(
                    "maintenance.history.target_item",
                    name=item.effective_title or item.name,
                    id=record.target_id,
                )
        elif record.kind == "root_relocate":
            health = next(
                (entry for entry in self._health if entry.root_id == record.target_id),
                None,
            )
            if health is not None:
                return self._t(
                    "maintenance.history.target_root",
                    category=self._t(f"nav.{health.category}"),
                    id=record.target_id,
                )
        return self._t("maintenance.history.unknown_target", id=record.target_id)

    def _populate_history(self, *, select_history_id: int | None) -> None:
        t = self._t
        self._history_list.blockSignals(True)
        self._history_list.clear()
        row_to_select = -1
        for index, record in enumerate(self._history):
            kind_text = self._history_kind_text(record.kind)
            target_text = self._history_target_text(record)
            state_text = (
                t("maintenance.history.undone")
                if record.undone_at is not None
                else t("maintenance.history.active")
            )
            text = t(
                "maintenance.history.entry",
                kind=kind_text,
                target=target_text,
                time=format_local_time(record.created_at),
                state=state_text,
            )
            item = QListWidgetItem(text)
            self._fit_item_height(self._history_list, item)
            item.setData(Qt.ItemDataRole.UserRole, record.id)
            self._history_list.addItem(item)
            if record.id == select_history_id:
                row_to_select = index
        if row_to_select >= 0:
            self._history_list.setCurrentRow(row_to_select)
        self._history_list.blockSignals(False)
        self._sync_list_stack(self._history_stack, self._history_list, self._history_empty)

    def _collect_fingerprint_stats(self) -> tuple[int, int, int]:
        """Return ``(stored, total, pending)`` fingerprint counts from the catalog.

        ``pending`` mirrors what a refresh would attempt: catalog items that
        are not missing, live on an online root, and have no fingerprint or a
        fingerprint under an outdated algorithm or a stale freshness snapshot
        (the item's current size or modification time differs from what was
        recorded when the fingerprint was stored).
        """
        online_ids = [entry.root_id for entry in self._health if entry.state == STATE_ONLINE]
        if online_ids:
            placeholders = ", ".join("?" for _ in online_ids)
            online_clause = f"li.root_id IN ({placeholders})"
            parameters: list[object] = [*online_ids, TREE_ALGO, FILE_ALGO]
        else:
            online_clause = "0"
            parameters = [TREE_ALGO, FILE_ALGO]
        sql = f"""
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN f.item_id IS NULL THEN 0 ELSE 1 END), 0) AS stored,
                   COALESCE(SUM(CASE
                        WHEN NOT {missing_item_predicate("li")}
                        AND {online_clause}
                        AND (f.item_id IS NULL OR f.algo <> CASE
                                WHEN li.kind = 'folder' THEN ? ELSE ? END
                            OR f.source_size_bytes IS NOT li.size_bytes
                            OR f.source_modified_ns IS NOT li.modified_ns)
                       THEN 1 ELSE 0 END), 0) AS pending
            FROM library_items AS li
            JOIN library_roots AS active_root
                ON active_root.id = li.root_id AND active_root.removed_at IS NULL
            LEFT JOIN library_item_fingerprints AS f ON f.item_id = li.id
        """
        connection = self._context.database.connect()
        try:
            row = connection.execute(sql, parameters).fetchone()
        finally:
            connection.close()
        if row is None:  # pragma: no cover - an aggregate always returns one row
            return (0, 0, 0)
        return (int(row["stored"]), int(row["total"]), int(row["pending"]))

    @staticmethod
    def _fit_summary_label(label: QLabel) -> None:
        text = label.text()
        if text:
            label.setMinimumWidth(text_width(text, label.font()) + 4)

    def _update_overview(self) -> None:
        t = self._t
        online = sum(1 for entry in self._health if entry.state == STATE_ONLINE)
        offline = sum(1 for entry in self._health if entry.state == STATE_VOLUME_OFFLINE)
        path_missing = sum(1 for entry in self._health if entry.state == STATE_PATH_MISSING)
        self._roots_summary_label.setText(
            t("maintenance.overview.roots", online=online, offline=offline, missing=path_missing)
        )
        self._missing_summary_label.setText(
            t("maintenance.overview.missing", count=len(self._missing_items))
        )
        try:
            stored, total, pending = self._collect_fingerprint_stats()
        except sqlite3.Error:
            logger.exception("Could not read fingerprint statistics")
            self._fingerprint_summary_label.setText(t("maintenance.fingerprint.stats_failed"))
            self._fingerprint_section_summary_label.setText(
                t("maintenance.fingerprint.stats_failed")
            )
            for label in (
                self._roots_summary_label,
                self._missing_summary_label,
                self._fingerprint_summary_label,
            ):
                self._fit_summary_label(label)
            return
        self._fingerprint_summary_label.setText(
            t(
                "maintenance.overview.fingerprints",
                done=stored,
                total=total,
                pending=pending,
            )
        )
        for label in (
            self._roots_summary_label,
            self._missing_summary_label,
            self._fingerprint_summary_label,
        ):
            self._fit_summary_label(label)
        self._fingerprint_section_summary_label.setText(
            t(
                "maintenance.fingerprint.summary",
                done=stored,
                total=total,
                pending=pending,
            )
        )

    def _update_action_buttons(self) -> None:
        busy = self._fingerprint_running
        root = self._selected_root_health()
        self._relocate_button.setEnabled(
            not busy and root is not None and root.state == STATE_PATH_MISSING
        )
        self._find_candidates_button.setEnabled(
            not busy and self._selected_missing_item() is not None
        )
        self._relink_button.setEnabled(not busy and self._selected_candidate() is not None)
        record = self._selected_history_record()
        self._undo_button.setEnabled(not busy and record is not None and record.undone_at is None)
        # Refreshing and cancelling stay available while the index is rebuilt;
        # every action that mutates catalog rows or root paths waits for it.
        self._fingerprint_button.setEnabled(not busy)
        self._fingerprint_cancel_button.setEnabled(busy)

    # ------------------------------------------------------------------ selection helpers
    def _selected_root_id(self) -> int | None:
        item = self._roots_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, int) else None

    def _selected_root_health(self) -> RootHealth | None:
        root_id = self._selected_root_id()
        if root_id is None:
            return None
        return next((entry for entry in self._health if entry.root_id == root_id), None)

    def _selected_missing_item(self) -> LibraryItem | None:
        item = self._missing_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(value, int):
            return None
        return next((entry for entry in self._missing_items if entry.id == value), None)

    def _selected_candidate(self) -> RelocationCandidate | None:
        item = self._candidates_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(value, int):
            return None
        return next((entry for entry in self._candidates if entry.item_id == value), None)

    def _selected_history_id(self) -> int | None:
        item = self._history_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, int) else None

    def _selected_history_record(self) -> MaintenanceHistoryRecord | None:
        history_id = self._selected_history_id()
        if history_id is None:
            return None
        return next((entry for entry in self._history if entry.id == history_id), None)

    # ------------------------------------------------------------------ selection handlers
    def _on_root_selected(self, _row: int) -> None:
        self._update_action_buttons()

    def _on_missing_selected(self, _row: int) -> None:
        item = self._selected_missing_item()
        if self._candidate_source_id is not None and (
            item is None or item.id != self._candidate_source_id
        ):
            self._clear_candidates()
        self._update_action_buttons()

    def _on_candidate_selected(self, _row: int) -> None:
        self._update_action_buttons()

    def _on_history_selected(self, _row: int) -> None:
        self._update_action_buttons()

    # ------------------------------------------------------------------ candidates
    def _clear_candidates(self) -> None:
        self._candidates = []
        self._candidate_source_id = None
        self._candidates_list.blockSignals(True)
        self._candidates_list.clear()
        self._candidates_list.setCurrentRow(-1)
        self._candidates_list.blockSignals(False)
        self._sync_list_stack(self._candidates_stack, self._candidates_list, self._candidates_empty)
        self._candidate_hint_label.setText(self._t("maintenance.missing.find_hint"))
        self._update_action_buttons()

    def _candidate_text(self, candidate: RelocationCandidate) -> str:
        t = self._t
        size = candidate.total_bytes if candidate.total_bytes is not None else candidate.size_bytes
        size_text = format_size(size) or t("maintenance.candidates.size_unknown")
        relationship = (
            t("maintenance.candidates.same_root")
            if candidate.same_root
            else t("maintenance.candidates.other_root")
        )
        return t(
            "maintenance.candidates.entry",
            title=candidate.title or candidate.name,
            kind=candidate.kind,
            path=candidate.full_path,
            root=candidate.root_path,
            relationship=relationship,
            size=size_text,
            algo=candidate.algo,
            digest=candidate.value[:12],
        )

    def _populate_candidates(self, item: LibraryItem | None) -> None:
        t = self._t
        self._candidates_list.blockSignals(True)
        self._candidates_list.clear()
        for candidate in self._candidates:
            entry = QListWidgetItem(self._candidate_text(candidate))
            self._fit_item_height(self._candidates_list, entry)
            entry.setData(Qt.ItemDataRole.UserRole, candidate.item_id)
            entry.setToolTip(candidate.full_path)
            self._candidates_list.addItem(entry)
        self._candidates_list.setCurrentRow(-1)
        self._candidates_list.blockSignals(False)
        self._sync_list_stack(self._candidates_stack, self._candidates_list, self._candidates_empty)
        if item is None:
            self._candidate_hint_label.setText(t("maintenance.missing.find_hint"))
        elif self._candidates:
            self._candidate_hint_label.setText(
                t(
                    "maintenance.missing.find_found",
                    name=item.effective_title or item.name,
                    count=len(self._candidates),
                )
            )
        else:
            self._candidate_hint_label.setText(t("maintenance.missing.find_none"))
        self._update_action_buttons()

    def _on_find_candidates(self) -> None:
        if self._fingerprint_running:
            return
        item = self._selected_missing_item()
        if item is None:
            self._show_status(self._t("maintenance.missing.find_hint"), error=True)
            return
        try:
            candidates = self._maintenance.find_relocation_candidates(item.id)
        except MaintenanceError as exc:
            # Never leave candidates from an earlier lookup next to a failure.
            self._clear_candidates()
            self._show_status(
                self._t("maintenance.missing.find_failed", detail=str(exc)), error=True
            )
            return
        self._candidate_source_id = item.id
        self._candidates = list(candidates)
        self._populate_candidates(item)

    # ------------------------------------------------------------------ relink
    def _on_relink(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        item = self._selected_missing_item()
        candidate = self._selected_candidate()
        if item is None or candidate is None or self._candidate_source_id != item.id:
            self._show_status(t("maintenance.relink.need_selection"), error=True)
            return
        title = item.effective_title or item.name
        if not self._confirm(
            t("maintenance.relink.title"),
            t(
                "maintenance.relink.confirm",
                source=title,
                source_path=item.full_path,
                candidate_path=candidate.full_path,
                algo=candidate.algo,
            ),
        ):
            return
        try:
            self._maintenance.relink_item(item.id, candidate.item_id)
        except MaintenanceError as exc:
            logger.warning("Could not relink item %s: %s", item.id, exc)
            self._show_status(t("maintenance.relink.failed", detail=str(exc)), error=True)
            self._refresh_all()
            return
        self._clear_candidates()
        if not self._refresh_all():
            return
        self._show_status(t("maintenance.relink.done", name=title))

    # ------------------------------------------------------------------ root relocation
    def _on_relocate_root(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        root = self._selected_root_health()
        if root is None or root.state != STATE_PATH_MISSING:
            self._show_status(t("maintenance.roots.needs_selection"), error=True)
            return
        start_dir = self._relocation_start_dir(root)
        folder = QFileDialog.getExistingDirectory(
            self,
            t("maintenance.roots.choose_title"),
            start_dir,
            QFileDialog.Option.ShowDirsOnly,
        )
        if not folder:
            return
        if not self._confirm(
            t("maintenance.roots.relocate_title"),
            t(
                "maintenance.roots.relocate_confirm",
                category=t(f"nav.{root.category}"),
                new_path=folder,
                old_path=root.last_known_path,
            ),
        ):
            return
        try:
            self._maintenance.relocate_root(root.root_id, folder)
        except MaintenanceError as exc:
            logger.warning("Could not relocate root %s: %s", root.root_id, exc)
            self._show_status(t("maintenance.roots.relocate_failed", detail=str(exc)), error=True)
            return
        try:
            report = self._library.scan(root_ids=[root.root_id])
        except (LibraryError, MaintenanceError, OSError, sqlite3.Error) as exc:
            self._show_status(
                t("maintenance.roots.relocate_scan_failed", path=folder, detail=str(exc)),
                error=True,
            )
            self._refresh_all()
            return
        result = report.roots[0] if report.roots else None
        if result is None or result.status != "scanned":
            detail = (
                result.error
                if result is not None and result.error
                else (result.status if result is not None else "no root")
            )
            self._show_status(
                t("maintenance.roots.relocate_scan_failed", path=folder, detail=detail),
                error=True,
            )
            self._refresh_all()
            return
        if not self._refresh_all():
            return
        self._show_status(t("maintenance.roots.relocate_done", path=result.path or folder))

    @staticmethod
    def _relocation_start_dir(root: RootHealth) -> str:
        last_known = Path(root.last_known_path)
        if last_known.is_dir():
            return str(last_known)
        parent = last_known.parent
        if parent.is_dir():
            return str(parent)
        return str(Path.home())

    # ------------------------------------------------------------------ history undo
    def _on_undo(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        record = self._selected_history_record()
        if record is None or record.undone_at is not None:
            self._show_status(t("maintenance.history.need_selection"), error=True)
            return
        if not self._confirm(
            t("maintenance.history.undo_title"),
            t(
                "maintenance.history.undo_confirm",
                kind=self._history_kind_text(record.kind),
                target=self._history_target_text(record),
                time=format_local_time(record.created_at),
            ),
        ):
            return
        try:
            self._maintenance.undo(record.id)
        except MaintenanceError as exc:
            logger.warning("Could not undo maintenance history %s: %s", record.id, exc)
            self._show_status(t("maintenance.history.undo_failed", detail=str(exc)), error=True)
            self._refresh_all()
            return
        if not self._refresh_all():
            return
        self._show_status(t("maintenance.history.undo_done"))

    # ------------------------------------------------------------------ fingerprints
    def _on_build_fingerprints(self) -> None:
        if self._fingerprint_running:
            return
        t = self._t
        self._fingerprint_running = True
        self._last_fingerprint_report = None
        self._closing = False
        self._cancel_event = threading.Event()
        worker = FingerprintWorker(self._fingerprints, cancel_event=self._cancel_event)
        self._fingerprint_worker = worker
        worker.signals.progress.connect(self._on_fingerprint_progress)
        worker.signals.finished.connect(self._on_fingerprint_finished)
        worker.signals.failed.connect(self._on_fingerprint_failed)
        self._fingerprint_progress.setRange(0, 0)
        self._fingerprint_progress.setValue(0)
        self._fingerprint_progress.setVisible(True)
        self._fingerprint_status_label.setText(t("maintenance.fingerprint.starting"))
        set_text_tone(self._fingerprint_status_label, "muted")
        self._update_action_buttons()
        QThreadPool.globalInstance().start(worker)

    def _on_cancel_fingerprints(self) -> None:
        if not self._fingerprint_running or self._fingerprint_worker is None:
            return
        self._fingerprint_worker.cancel()
        self._fingerprint_cancel_button.setEnabled(False)
        self._fingerprint_status_label.setText(self._t("maintenance.fingerprint.cancel_requested"))

    @Slot(int, int)
    def _on_fingerprint_progress(self, done: int, total: int) -> None:
        if self._closing or not self._alive():
            return
        self._fingerprint_progress.setVisible(True)
        if total > 0:
            self._fingerprint_progress.setRange(0, total)
            self._fingerprint_progress.setValue(min(max(done, 0), total))
        else:
            self._fingerprint_progress.setRange(0, 1)
            self._fingerprint_progress.setValue(1 if done > 0 else 0)
        self._fingerprint_status_label.setText(
            self._t("maintenance.fingerprint.progress", done=done, total=total)
        )

    @Slot(object)
    def _on_fingerprint_finished(self, report: object) -> None:
        self._fingerprint_worker = None
        self._fingerprint_running = False
        if self._closing or not self._alive():
            return
        if not isinstance(report, FingerprintRefreshReport):
            self._fingerprint_progress.setRange(0, 1)
            self._fingerprint_progress.setValue(0)
            self._fingerprint_progress.setVisible(False)
            self._fingerprint_status_label.setText(
                self._t("maintenance.fingerprint.failed", detail="Unexpected result")
            )
            set_text_tone(self._fingerprint_status_label, "attention")
            self._update_action_buttons()
            return
        self._last_fingerprint_report = report
        attempted = report.succeeded + report.failed
        if report.candidates > 0:
            self._fingerprint_progress.setRange(0, report.candidates)
            self._fingerprint_progress.setValue(min(max(attempted, 0), report.candidates))
            self._fingerprint_progress.setVisible(True)
        else:
            self._fingerprint_progress.setRange(0, 1)
            self._fingerprint_progress.setValue(0)
            self._fingerprint_progress.setVisible(False)
        key = (
            "maintenance.fingerprint.done_cancelled"
            if report.cancelled
            else "maintenance.fingerprint.done"
        )
        text = self._t(
            key,
            succeeded=report.succeeded,
            failed=report.failed,
            skipped=report.skipped,
        )
        if report.failures:
            first = report.failures[0]
            detail = self._t(
                "maintenance.fingerprint.failure_detail",
                item_id=first.item_id,
                error=first.error,
            )
            text = f"{text} {detail}"
        self._fingerprint_status_label.setText(text)
        set_text_tone(
            self._fingerprint_status_label,
            "attention" if report.failed and not report.succeeded else "ink",
        )
        self._refresh_all()
        self._update_action_buttons()

    @Slot(str)
    def _on_fingerprint_failed(self, message: str) -> None:
        self._fingerprint_worker = None
        self._fingerprint_running = False
        if self._closing or not self._alive():
            return
        self._fingerprint_progress.setRange(0, 1)
        self._fingerprint_progress.setValue(0)
        self._fingerprint_progress.setVisible(False)
        self._fingerprint_status_label.setText(
            self._t("maintenance.fingerprint.failed", detail=message)
        )
        set_text_tone(self._fingerprint_status_label, "attention")
        self._update_action_buttons()

    # ------------------------------------------------------------------ closing
    def _request_fingerprint_cancel(self) -> None:
        worker = self._fingerprint_worker
        if worker is None:
            return
        worker.cancel()
        if self._fingerprint_running and not self._closing:
            self._fingerprint_cancel_button.setEnabled(False)
            self._fingerprint_status_label.setText(
                self._t("maintenance.fingerprint.cancel_requested")
            )

    def reject(self) -> None:
        self._closing = True
        self._request_fingerprint_cancel()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._closing = True
        self._request_fingerprint_cancel()
        super().closeEvent(event)
