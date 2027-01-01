"""Behavioural mixin extracted from MaintenanceDialog (maintenance_dialog.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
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

from .dialog_base import ToolDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import set_text_tone


class MaintenanceDialogBuildMixin(ToolDialog):
    """Methods of MaintenanceDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _candidate_hint_label: Any
        _attention_label: Any
        _candidates_empty: Any
        _candidates_list: Any
        _candidates_stack: Any
        _close_button: Any
        _find_candidates_button: Any
        _fingerprint_button: Any
        _fingerprint_cancel_button: Any
        _fingerprint_progress: Any
        _fingerprint_section_summary_label: Any
        _fingerprint_status_label: Any
        _fingerprint_summary_label: Any
        _header: Any
        _history_empty: Any
        _history_list: Any
        _history_stack: Any
        _missing_empty: Any
        _missing_hint_label: Any
        _missing_list: Any
        _missing_stack: Any
        _missing_summary_label: Any
        _new_button: Any
        _new_list: Any
        _new_section_heading: Any
        _on_build_fingerprints: Any
        _on_cancel_fingerprints: Any
        _on_candidate_selected: Any
        _on_find_candidates: Any
        _on_history_selected: Any
        _on_missing_selected: Any
        _on_relink: Any
        _on_relocate_root: Any
        _on_root_selected: Any
        _on_undo: Any
        _refresh_all: Any
        _refresh_button: Any
        _relink_button: Any
        _relocate_button: Any
        _roots_empty: Any
        _roots_list: Any
        _roots_stack: Any
        _roots_summary_label: Any
        _show_status: Any
        _status_label: Any
        _t: Any
        _undo_button: Any
        close: Any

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
        self._attention_label = QLabel(self)
        self._attention_label.setObjectName("maintenanceAttentionSummary")
        self._attention_label.setWordWrap(True)
        self._attention_label.setVisible(False)
        set_text_tone(self._attention_label, "attention")
        layout.addWidget(self._attention_label)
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

    def _on_refresh_clicked(self) -> None:
        if self._refresh_all():
            self._show_status(self._t("maintenance.reloaded"))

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

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self._fit_all_list_rows()

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._fit_all_list_rows()
