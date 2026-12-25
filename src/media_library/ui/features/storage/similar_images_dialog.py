"""Read-only perceptual image similarity dialog (evidence only, never deletes)."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt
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
from ....tasks.jobs import JobEvent, JobManager, JobSpec
from ...dialog_scaffold import DialogHeader, EmptyState
from ...dialog_utils import exec_and_release
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton as QPushButton
from ...image_compare import (
    MAX_COMPARE_IMAGES,
    MIN_COMPARE_IMAGES,
    ImageCompareDialog,
)

logger = logging.getLogger(__name__)

_JOB_KEY = "similar_images:find"


class SimilarImagesDialog(QDialog):
    """Groups perceptually similar images using a 64-bit perceptual hash."""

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
        self.setObjectName("similarImagesDialog")
        self.setWindowTitle(self._t("similar.dialog_title"))
        self.setModal(True)
        self.resize(1020, 720)
        self.setMinimumSize(840, 580)
        self._build_ui()
        polish_endfield(self)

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
        self.results_list = QListWidget(self)
        self.results_list.setObjectName("similarResults")
        self.results_list.setWordWrap(True)
        self.results_list.setIconSize(QSize(88, 88))
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.itemSelectionChanged.connect(self._on_group_selected)
        self.results_container = QWidget(self)
        results_row = QHBoxLayout(self.results_container)
        results_row.setContentsMargins(0, 0, 0, 0)
        results_row.setSpacing(12)
        results_row.addWidget(self.results_list, 3)
        self.files_panel = QWidget(self.results_container)
        self.files_panel.setMinimumWidth(220)
        files_layout = QVBoxLayout(self.files_panel)
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(8)
        self.files_title = QLabel(t("similar.files_title"), self.files_panel)
        self.files_title.setObjectName("settingsHint")
        self.files_title.setWordWrap(True)
        files_layout.addWidget(self.files_title)
        self.files_list = QListWidget(self.files_panel)
        self.files_list.setObjectName("similarFiles")
        self.files_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.files_list.setWordWrap(True)
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files_list.itemChanged.connect(self._on_file_item_changed)
        files_layout.addWidget(self.files_list, 1)
        self.files_panel.setVisible(False)
        results_row.addWidget(self.files_panel, 2)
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
        self.scan_button = QPushButton(t("similar.scan"), self)
        self.scan_button.setObjectName("primaryButton")
        self.scan_button.clicked.connect(self.start_scan)
        footer.addWidget(self.scan_button)
        self.cancel_button = QPushButton(t("similar.cancel"), self)
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(lambda: self._jobs.cancel(_JOB_KEY))
        footer.addWidget(self.cancel_button)
        self.compare_button = QPushButton(t("compare.action"), self)
        self.compare_button.setObjectName("secondaryButton")
        self.compare_button.setEnabled(False)
        self.compare_button.setToolTip(t("compare.action_need"))
        self.compare_button.clicked.connect(self._open_compare_selected)
        footer.addWidget(self.compare_button)
        self.close_button = QPushButton(t("similar.close"), self)
        self.close_button.setObjectName("secondaryButton")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    def start_scan(self) -> None:
        if self._jobs.is_active(_JOB_KEY):
            return
        self.results_list.clear()
        self._populate_group_files(-1)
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

    def _render_report(self, report: SimilarImageReport) -> None:
        t = self._t
        self._report = report
        if report.cancelled:
            self.status_label.setText(t("similar.cancelled"))
            return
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
        if not report.groups:
            self.results_container.hide()
            self._populate_group_files(-1)
            self.empty_state.set_text(t("similar.empty_title"), t("similar.empty"))
            self.empty_state.show()
        else:
            self.empty_state.hide()
            self.results_container.show()
            self._populate_group_files(-1)
        for index, group in enumerate(report.groups, start=1):
            flags: list[str] = []
            if group.same_root:
                flags.append(t("similar.flag.same_root"))
            if group.same_size:
                flags.append(t("similar.flag.same_size"))
            flag_text = " / ".join(flags) if flags else t("similar.flag.mixed")
            header = t(
                "similar.group_title",
                index=index,
                count=group.count,
                distance=group.max_distance,
                flags=flag_text,
            )
            paths = "\n".join(f"    {record.path}" for record in group.files)
            item = QListWidgetItem(f"{header}\n{paths}")
            item.setSizeHint(QSize(0, self._wrapped_item_height(item.text())))
            icon = self._thumbnail(group.anchor.path)
            if not icon.isNull():
                item.setIcon(icon)
            item.setToolTip("\n".join(str(record.path) for record in group.files))
            self.results_list.addItem(item)
        if report.errors:
            self.errors_label.setText(t("similar.errors", count=len(report.errors)))
        else:
            self.errors_label.setText("")

    def _on_group_selected(self) -> None:
        self._populate_group_files(self.results_list.currentRow())

    def _populate_group_files(self, row: int) -> None:
        self.files_list.blockSignals(True)
        try:
            self.files_list.clear()
            groups = self._report.groups if self._report is not None else ()
            group = groups[row] if 0 <= row < len(groups) else None
            if group is None:
                self.files_title.setText(self._t("similar.files_title"))
                self.files_panel.setVisible(False)
                return
            for index, record in enumerate(group.files):
                item = QListWidgetItem(record.relative_path or Path(record.path).name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setToolTip(str(record.path))
                item.setData(Qt.ItemDataRole.UserRole, record)
                item.setCheckState(
                    Qt.CheckState.Checked if index < MAX_COMPARE_IMAGES else Qt.CheckState.Unchecked
                )
                item.setSizeHint(QSize(0, self._file_item_height(item.text())))
                self.files_list.addItem(item)
            self.files_title.setText(self._t("similar.files_title"))
            self.files_panel.setVisible(True)
        finally:
            self.files_list.blockSignals(False)
        self._update_compare_button()

    def _file_item_height(self, text: str) -> int:
        metrics = self.files_list.fontMetrics()
        width = max(120, self.files_list.width() - 36)
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, text)
        return max(26, bounds.height() + 12)

    def _checked_file_items(self) -> list[QListWidgetItem]:
        checked: list[QListWidgetItem] = []
        for row in range(self.files_list.count()):
            item = self.files_list.item(row)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                checked.append(item)
        return checked

    def _on_file_item_changed(self, item: QListWidgetItem) -> None:
        checked = self._checked_file_items()
        if len(checked) > MAX_COMPARE_IMAGES:
            self.files_list.blockSignals(True)
            try:
                item.setCheckState(Qt.CheckState.Unchecked)
            finally:
                self.files_list.blockSignals(False)
            self.files_title.setText(self._t("similar.compare_limit"))
        else:
            self.files_title.setText(self._t("similar.files_title"))
        self._update_compare_button()

    def _update_compare_button(self) -> None:
        count = len(self._checked_file_items())
        enabled = MIN_COMPARE_IMAGES <= count <= MAX_COMPARE_IMAGES
        self.compare_button.setEnabled(enabled)
        self.compare_button.setToolTip(
            self._t("compare.action_tooltip") if enabled else self._t("compare.action_need")
        )

    def _open_compare_selected(self) -> None:
        items = self._checked_file_items()
        if not MIN_COMPARE_IMAGES <= len(items) <= MAX_COMPARE_IMAGES:
            return
        files: list[MediaFile] = []
        for item in items:
            record = item.data(Qt.ItemDataRole.UserRole)
            if record is None:
                continue
            path = Path(record.path)
            files.append(MediaFile(path=path, relative_path=record.relative_path or path.name))
        if not MIN_COMPARE_IMAGES <= len(files) <= MAX_COMPARE_IMAGES:
            return
        dialog = ImageCompareDialog(self._context, files, self)
        exec_and_release(dialog)

    def _wrapped_item_height(self, text: str) -> int:
        metrics = self.results_list.fontMetrics()
        width = max(200, self.results_list.viewport().width() - 128)
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        height = 0
        for paragraph in text.split("\n") or [""]:
            bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, paragraph)
            height += max(metrics.lineSpacing(), bounds.height())
        return max(112, height + 20)

    def _refresh_item_heights(self) -> None:
        if not hasattr(self, "results_list"):
            return
        for row in range(self.results_list.count()):
            item = self.results_list.item(row)
            if item is not None:
                item.setSizeHint(QSize(0, self._wrapped_item_height(item.text())))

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
