"""Read-only perceptual image similarity dialog (evidence only, never deletes)."""

from __future__ import annotations

import logging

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
)

from ....storage import SimilarImageFinder, SimilarImageReport
from ....tasks.jobs import JobEvent, JobManager, JobSpec
from ...dialog_scaffold import DialogHeader, EmptyState
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton as QPushButton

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
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.results_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.hide()
        layout.addWidget(self.results_list, 1)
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
        self.close_button = QPushButton(t("similar.close"), self)
        self.close_button.setObjectName("secondaryButton")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    def start_scan(self) -> None:
        if self._jobs.is_active(_JOB_KEY):
            return
        self.results_list.clear()
        self.results_list.hide()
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
            self.results_list.hide()
            self.empty_state.set_text(t("similar.empty_title"), t("similar.empty"))
            self.empty_state.show()
        else:
            self.empty_state.hide()
            self.results_list.show()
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
