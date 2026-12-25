"""Perceptual image similarity dialog with an in-memory review flow (N-13).

The scan and every review action stay read-only: decisions live only in this
dialog session and the cleanup list is a read-only record the user may copy or
export; nothing is deleted, moved or renamed.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QIcon, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ....media_files import MediaFile
from ....storage import SimilarImageFinder, SimilarImageReport
from ....storage.decisions import DecisionFile, DecisionSession, similar_session
from ....tasks.jobs import JobEvent, JobManager, JobSpec
from ...dialog_scaffold import DialogHeader, EmptyState
from ...dialog_utils import exec_and_release
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton
from ...image_compare import MAX_COMPARE_IMAGES, MIN_COMPARE_IMAGES, ImageCompareDialog
from .cleanup_list_dialog import CleanupListDialog
from .decision_flow import (
    DecisionToolbar,
    GroupDecisionPanel,
    refresh_wrapped_heights,
    wrapped_item_height,
)

logger = logging.getLogger(__name__)

_JOB_KEY = "similar_images:find"
_GROUP_ROW_MIN_HEIGHT = 112
_GROUP_ICON_SPACE = 128


class SimilarImagesDialog(QDialog):
    """Groups perceptually similar images and records per-group review decisions."""

    def __init__(self, context, parent=None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service: SimilarImageFinder = getattr(context, "similar_images", None) or (
            SimilarImageFinder(context.storage_inventory)
        )
        self._jobs = JobManager(self)
        self._jobs.event.connect(self._on_job_event)
        self._report: SimilarImageReport | None = None
        self._session: DecisionSession | None = None
        self._group_keys: list[str] = []
        self._filter_unprocessed = False
        self.setObjectName("similarImagesDialog")
        self.setWindowTitle(self._t("similar.dialog_title"))
        self.setModal(True)
        self.resize(1020, 720)
        self.setMinimumSize(840, 580)
        self._build_ui()
        polish_endfield(self)

    # ------------------------------------------------------------------ properties
    @property
    def session(self) -> DecisionSession | None:
        return self._session

    @property
    def group_keys(self) -> list[str]:
        return list(self._group_keys)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(8)
        self._header = DialogHeader(
            self,
            eyebrow=t("similar.badge"),
            title=t("similar.dialog_title"),
            description=t("similar.description"),
        )
        self._header.add_to(layout)
        self.status_label = QLabel(t("similar.idle"), self)
        self.status_label.setObjectName("similarStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress = QProgressBar(self)
        self.progress.setObjectName("similarProgress")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("similarSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.toolbar = DecisionToolbar(t, self)
        self.toolbar.setVisible(False)
        self.toolbar.filterToggled.connect(self._on_filter_toggled)
        self.toolbar.undoRequested.connect(self._undo_last)
        self.toolbar.listRequested.connect(self._open_cleanup_list)
        layout.addWidget(self.toolbar)

        self.results_container = QWidget(self)
        results_row = QHBoxLayout(self.results_container)
        results_row.setContentsMargins(0, 0, 0, 0)
        results_row.setSpacing(12)
        self.results_list = QListWidget(self.results_container)
        self.results_list.setObjectName("similarResults")
        self.results_list.setWordWrap(True)
        self.results_list.setIconSize(QSize(88, 88))
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.itemSelectionChanged.connect(self._on_group_selected)
        self.results_list.viewport().installEventFilter(self)
        results_row.addWidget(self.results_list, 3)
        self.decision_panel = GroupDecisionPanel(
            t,
            files_title=t("similar.files_title"),
            compare_limit=t("similar.compare_limit"),
            parent=self.results_container,
        )
        self.decision_panel.setVisible(False)
        self.decision_panel.checkedChanged.connect(self._update_compare_button)
        self.decision_panel.decisionsChanged.connect(self._on_decisions_changed)
        results_row.addWidget(self.decision_panel, 2)
        # Kept as aliases for callers that inspect the group file list directly.
        self.files_panel = self.decision_panel
        self.files_title = self.decision_panel.files_title
        self.files_list = self.decision_panel.files_list
        self.results_container.hide()
        layout.addWidget(self.results_container, 1)

        self.empty_state = EmptyState(t("similar.empty_title"), t("similar.idle"), self)
        layout.addWidget(self.empty_state, 1)
        self.errors_label = QLabel("", self)
        self.errors_label.setObjectName("similarErrors")
        self.errors_label.setWordWrap(True)
        set_text_tone(self.errors_label, "attention")
        layout.addWidget(self.errors_label)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.scan_button = ChamferButton(t("similar.scan"), self)
        self.scan_button.setObjectName("primaryButton")
        self.scan_button.clicked.connect(self.start_scan)
        footer.addWidget(self.scan_button)
        self.cancel_button = ChamferButton(t("similar.cancel"), self)
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(lambda: self._jobs.cancel(_JOB_KEY))
        footer.addWidget(self.cancel_button)
        self.compare_button = ChamferButton(t("compare.action"), self)
        self.compare_button.setObjectName("secondaryButton")
        self.compare_button.setAutoDefault(False)
        self.compare_button.setEnabled(False)
        self.compare_button.setToolTip(t("compare.action_need"))
        self.compare_button.clicked.connect(self._open_compare_selected)
        footer.addWidget(self.compare_button)
        self.close_button = ChamferButton(t("similar.close"), self)
        self.close_button.setObjectName("secondaryButton")
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    # ------------------------------------------------------------------ scan lifecycle
    def start_scan(self) -> None:
        if self._jobs.is_active(_JOB_KEY):
            return
        self.results_list.clear()
        self._session = None
        self._group_keys = []
        self._filter_unprocessed = False
        self.toolbar.reset()
        self.toolbar.setVisible(False)
        self.toolbar.refresh(None)
        self.decision_panel.bind_session(None)
        self.decision_panel.setVisible(False)
        self.results_container.hide()
        self.empty_state.hide()
        self._report = None
        self.summary_label.setText("")
        self.errors_label.setText("")
        self.scan_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status_label.setText(self._t("similar.scanning"))
        set_text_tone(self.status_label, "muted")

        def runner(ctx):
            return self._service.find(
                is_cancelled=ctx.is_cancelled,
                progress=ctx.report_progress,
            )

        if not self._jobs.start(JobSpec(_JOB_KEY, "similar_images", runner, group="heavy_disk")):
            self._finish_controls()

    def _finish_controls(self) -> None:
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.progress.setVisible(False)

    def _on_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.key != _JOB_KEY:
            return
        if event.event == "progress":
            total = max(1, event.total)
            self.progress.setRange(0, total)
            self.progress.setValue(min(event.done, total))
            self.status_label.setText(
                self._t("similar.progress", done=event.done, total=event.total)
            )
        elif event.event == "finished":
            self._finish_controls()
            report = event.result
            if isinstance(report, SimilarImageReport):
                self._report = report
                self._render_report(report)
        elif event.event in ("failed", "cancelled"):
            self._finish_controls()
            if event.event == "cancelled":
                self.status_label.setText(self._t("similar.cancelled"))
            else:
                self.status_label.setText(self._t("similar.failed", detail=event.error or ""))
                set_text_tone(self.status_label, "attention")

    @staticmethod
    def _thumbnail(path) -> QIcon:
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return QIcon()
        return QIcon(
            pixmap.scaled(
                88,
                88,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    # ------------------------------------------------------------------ report rendering
    def _render_report(self, report: SimilarImageReport) -> None:
        t = self._t
        self._report = report
        if report.cancelled:
            self.status_label.setText(t("similar.cancelled"))
            return
        self._session = similar_session(report)
        self._group_keys = list(self._session.group_keys())
        self._filter_unprocessed = False
        self.toolbar.reset()
        self.decision_panel.bind_session(self._session)
        self.status_label.setText(t("similar.done"))
        set_text_tone(self.status_label, "muted")
        self.summary_label.setText(
            t(
                "similar.summary",
                scanned=report.scanned_files,
                images=report.image_files,
                hashed=report.hashed_images,
                groups=len(report.groups),
                files=report.similar_file_count,
            )
        )
        if report.errors:
            self.errors_label.setText(t("similar.errors", count=len(report.errors)))
        else:
            self.errors_label.setText("")
        if not report.groups:
            self.empty_state.set_text(t("similar.empty_title"), t("similar.empty"))
            self.empty_state.show()
            self.results_container.hide()
            self.toolbar.setVisible(False)
            self._populate_group_files(-1)
            self.toolbar.refresh(self._session)
            return
        self.empty_state.hide()
        self.results_container.show()
        self.toolbar.setVisible(True)
        self._repopulate_group_list(fallback_first=False)
        self.toolbar.refresh(self._session)

    def _build_group_item(self, index: int, group) -> QListWidgetItem:
        t = self._t
        assert self._session is not None
        key = self._group_keys[index]
        status = (
            t("decision.group_processed")
            if self._session.is_processed(key)
            else t("decision.group_unprocessed")
        )
        flags: list[str] = []
        if group.same_root:
            flags.append(t("similar.flag.same_root"))
        if group.same_size:
            flags.append(t("similar.flag.same_size"))
        flag_text = " / ".join(flags) if flags else t("similar.flag.mixed")
        header = t(
            "similar.group_title",
            index=index + 1,
            count=group.count,
            distance=group.max_distance,
            flags=flag_text,
        )
        paths = "\n".join(f"    {record.path}" for record in group.files)
        item = QListWidgetItem(f"{status} │ {header}\n{paths}")
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setSizeHint(
            QSize(
                0,
                wrapped_item_height(
                    self.results_list,
                    item.text(),
                    min_height=_GROUP_ROW_MIN_HEIGHT,
                    icon_space=_GROUP_ICON_SPACE,
                ),
            )
        )
        icon = self._thumbnail(group.anchor.path)
        if not icon.isNull():
            item.setIcon(icon)
        item.setToolTip("\n".join(str(record.path) for record in group.files))
        return item

    def _repopulate_group_list(
        self, select_key: str | None = None, *, fallback_first: bool = True
    ) -> None:
        report = self._report
        session = self._session
        if report is None or session is None:
            return
        current = self._current_group_key()
        had_previous = select_key is not None or current is not None
        previous = select_key or current
        self.results_list.blockSignals(True)
        try:
            self.results_list.clear()
            target_row = -1
            for index, group in enumerate(report.groups):
                key = self._group_keys[index]
                if self._filter_unprocessed and session.is_processed(key):
                    continue
                self.results_list.addItem(self._build_group_item(index, group))
                if key == previous and target_row < 0:
                    target_row = self.results_list.count() - 1
            if target_row < 0 and fallback_first and had_previous and self.results_list.count() > 0:
                target_row = 0
            if target_row >= 0:
                self.results_list.setCurrentRow(target_row)
        finally:
            self.results_list.blockSignals(False)
        self._on_group_selected()

    def _current_group_key(self) -> str | None:
        item = self.results_list.currentItem()
        if item is None:
            return None
        key = item.data(Qt.ItemDataRole.UserRole)
        return key if isinstance(key, str) else None

    def _on_group_selected(self) -> None:
        self._populate_group_files(self.results_list.currentRow())

    def _populate_group_files(self, row: int) -> None:
        item = self.results_list.item(row) if 0 <= row < self.results_list.count() else None
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self.decision_panel.load_group(key if isinstance(key, str) else None)
        self.decision_panel.setVisible(isinstance(key, str))
        self._update_compare_button()

    def _refresh_group_item(self, key: str) -> None:
        if self._report is None or self._session is None:
            return
        try:
            index = self._group_keys.index(key)
        except ValueError:
            return
        if index >= len(self._report.groups):
            return
        group = self._report.groups[index]
        for row in range(self.results_list.count()):
            item = self.results_list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == key:
                fresh = self._build_group_item(index, group)
                item.setText(fresh.text())
                item.setSizeHint(fresh.sizeHint())
                item.setToolTip(fresh.toolTip())
                return

    # ------------------------------------------------------------------ decisions
    def _on_decisions_changed(self) -> None:
        session = self._session
        if session is None:
            return
        key = self._current_group_key()
        if key is not None:
            if self._filter_unprocessed and session.is_processed(key):
                self._repopulate_group_list()
            else:
                self._refresh_group_item(key)
        self.toolbar.refresh(session)

    def _undo_last(self) -> None:
        session = self._session
        if session is None:
            return
        key = session.undo()
        if key is None:
            return
        self.toolbar.refresh(session)
        if self._filter_unprocessed:
            visible_key = key if not session.is_processed(key) else None
            self._repopulate_group_list(select_key=visible_key)
            return
        if self._current_group_key() == key:
            self.decision_panel.refresh()
        self._refresh_group_item(key)

    def _on_filter_toggled(self, checked: bool) -> None:
        self._filter_unprocessed = bool(checked)
        self._repopulate_group_list()
        self.toolbar.refresh(self._session)

    def _open_cleanup_list(self) -> None:
        if self._session is None:
            return
        dialog = CleanupListDialog(self._context, self._session, self)
        exec_and_release(dialog)

    # ------------------------------------------------------------------ compare entry (N-10)
    def _update_compare_button(self) -> None:
        count = len(self.decision_panel.checked_files())
        enabled = MIN_COMPARE_IMAGES <= count <= MAX_COMPARE_IMAGES
        self.compare_button.setEnabled(enabled)
        self.compare_button.setToolTip(
            self._t("compare.action_tooltip") if enabled else self._t("compare.action_need")
        )

    def _open_compare_selected(self) -> None:
        checked: list[DecisionFile] = self.decision_panel.checked_files()
        if not MIN_COMPARE_IMAGES <= len(checked) <= MAX_COMPARE_IMAGES:
            return
        files = [
            MediaFile(
                path=Path(file.path),
                relative_path=file.relative_path or Path(file.path).name,
            )
            for file in checked
        ]
        if not MIN_COMPARE_IMAGES <= len(files) <= MAX_COMPARE_IMAGES:
            return
        dialog = ImageCompareDialog(self._context, files, self)
        exec_and_release(dialog)

    # ------------------------------------------------------------------ Qt events
    def _refresh_item_heights(self) -> None:
        if not hasattr(self, "results_list"):
            return
        refresh_wrapped_heights(
            self.results_list,
            min_height=_GROUP_ROW_MIN_HEIGHT,
            icon_space=_GROUP_ICON_SPACE,
        )

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self.results_list.viewport() and event.type() == QEvent.Type.Resize:
            self._refresh_item_heights()
        return super().eventFilter(watched, event)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._refresh_item_heights()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refresh_item_heights()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._jobs.shutdown(500)
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._jobs.shutdown(500)
        super().done(result)
