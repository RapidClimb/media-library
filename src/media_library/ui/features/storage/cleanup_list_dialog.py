"""Read-only cleanup list dialog (N-13): view, copy paths or export JSON only."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ....storage.decisions import DecisionSession
from ...dialog_scaffold import DialogHeader, EmptyState
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton
from ...formatting import format_size
from .decision_flow import refresh_wrapped_heights, wrapped_item_height


class CleanupListDialog(QDialog):
    """Shows duplicate candidates from one review session without touching files."""

    def __init__(self, context, session: DecisionSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._session = session
        self.last_export_path: Path | None = None
        self.setObjectName("cleanupListDialog")
        self.setWindowTitle(self._t("cleanup.dialog_title"))
        self.setModal(True)
        self.setMinimumSize(720, 560)
        self.resize(820, 620)
        self._build_ui()
        self._populate()
        polish_endfield(self)

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(8)
        self._header = DialogHeader(
            self,
            eyebrow=t("cleanup.badge"),
            title=t("cleanup.dialog_title"),
            description=t("cleanup.description"),
        )
        self._header.add_to(layout)
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("cleanupSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        self.list_title = QLabel(t("cleanup.list_title"), self)
        self.list_title.setObjectName("settingsItemTitle")
        self.list_title.setWordWrap(True)
        layout.addWidget(self.list_title)
        self.list_widget = QListWidget(self)
        self.list_widget.setObjectName("cleanupList")
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setWordWrap(True)
        self.list_widget.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.list_widget, 1)
        self.empty_state = EmptyState(t("cleanup.empty_title"), t("cleanup.empty"), self)
        layout.addWidget(self.empty_state, 1)
        self.status_label = QLabel("", self)
        self.status_label.setObjectName("cleanupStatus")
        self.status_label.setWordWrap(True)
        set_text_tone(self.status_label, "muted")
        layout.addWidget(self.status_label)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.copy_button = ChamferButton(t("cleanup.copy_button"), self)
        self.copy_button.setObjectName("secondaryButton")
        self.copy_button.setAutoDefault(False)
        self.copy_button.setToolTip(t("cleanup.copy_tooltip"))
        self.copy_button.clicked.connect(self._copy_paths)
        footer.addWidget(self.copy_button)
        self.export_button = ChamferButton(t("cleanup.export_button"), self)
        self.export_button.setObjectName("secondaryButton")
        self.export_button.setAutoDefault(False)
        self.export_button.clicked.connect(self._export_json)
        footer.addWidget(self.export_button)
        self.close_button = ChamferButton(t("cleanup.close"), self)
        self.close_button.setObjectName("secondaryButton")
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    def _populate(self) -> None:
        t = self._t
        candidates = self._session.cleanup_candidates()
        counts = self._session.counts()
        available = sum(1 for entry in candidates if entry.available)
        missing = len(candidates) - available
        self.summary_label.setText(
            t(
                "cleanup.summary",
                candidates=len(candidates),
                available=available,
                missing=missing,
                alternative=counts.alternative,
                unrelated=counts.unrelated,
                processed=counts.processed,
                groups=counts.groups,
            )
        )
        self.list_widget.clear()
        if not candidates:
            self.list_widget.hide()
            self.empty_state.show()
        else:
            self.empty_state.hide()
            self.list_widget.show()
            for entry in candidates:
                parts = [t("decision.badge.duplicate")]
                if not entry.available:
                    parts.insert(0, t("decision.badge.missing"))
                text = " │ ".join([*parts, entry.relative_path, format_size(entry.size_bytes)])
                item = QListWidgetItem(text)
                item.setToolTip(entry.path)
                item.setSizeHint(
                    QSize(
                        0, wrapped_item_height(self.list_widget, text, min_height=40, min_width=160)
                    )
                )
                self.list_widget.addItem(item)
        self.copy_button.setEnabled(available > 0)
        self.export_button.setEnabled(counts.groups > 0)

    def _copy_paths(self) -> None:
        paths = self._session.cleanup_paths()
        if not paths:
            self.status_label.setText(self._t("cleanup.copy_empty"))
            set_text_tone(self.status_label, "attention")
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("\n".join(paths))
        self.status_label.setText(self._t("cleanup.copy_done", count=len(paths)))
        set_text_tone(self.status_label, "muted")

    def _export_json(self) -> Path | None:
        t = self._t
        target, _selected = QFileDialog.getSaveFileName(
            self,
            t("cleanup.export_dialog_title"),
            "cleanup-decisions.json",
            t("cleanup.export_filter"),
        )
        if not target:
            return None
        if not target.lower().endswith(".json"):
            target = f"{target}.json"
        try:
            written = self._session.export_json(target)
        except OSError as exc:
            self.last_export_path = None
            self.status_label.setText(t("cleanup.export_failed", detail=str(exc)))
            set_text_tone(self.status_label, "attention")
            return None
        self.last_export_path = written
        self.status_label.setText(t("cleanup.export_done", path=str(written)))
        set_text_tone(self.status_label, "muted")
        return written

    def _refresh_item_heights(self) -> None:
        refresh_wrapped_heights(self.list_widget, min_height=40)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._refresh_item_heights()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refresh_item_heights()
