"""Read-only duplicate finder dialog (no delete or move actions)."""

from __future__ import annotations

import logging

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ....storage import DuplicateFinder, DuplicateReport
from ....tasks.jobs import JobEvent, JobManager, JobSpec
from ...endfield_polish import polish_endfield, set_text_tone
from ...formatting import format_size

logger = logging.getLogger(__name__)


class DuplicatesDialog(QDialog):
    """Runs the three-stage duplicate finder; results are evidence only."""

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service: DuplicateFinder = getattr(context, "duplicates", None) or DuplicateFinder(
            context.storage_inventory
        )
        self._jobs = JobManager(self)
        self._jobs.event.connect(self._on_job_event)
        self._report: DuplicateReport | None = None
        self.setObjectName("duplicatesDialog")
        self.setWindowTitle(self._t("duplicates.dialog_title"))
        self.setModal(True)
        self.resize(1020, 720)
        self.setMinimumSize(840, 580)
        self._build_ui()
        polish_endfield(self)

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        title = QLabel(t("duplicates.dialog_title"), self)
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        description = QLabel(t("duplicates.description"), self)
        description.setWordWrap(True)
        set_text_tone(description, "muted")
        layout.addWidget(description)
        self.status_label = QLabel(t("duplicates.idle"), self)
        self.status_label.setObjectName("duplicatesStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress = QProgressBar(self)
        self.progress.setObjectName("duplicatesProgress")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("duplicatesSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        self.results_list = QListWidget(self)
        self.results_list.setObjectName("duplicatesResults")
        self.results_list.setWordWrap(True)
        layout.addWidget(self.results_list, 1)
        self.errors_label = QLabel("", self)
        self.errors_label.setObjectName("duplicatesErrors")
        self.errors_label.setWordWrap(True)
        set_text_tone(self.errors_label, "attention")
        layout.addWidget(self.errors_label)
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.scan_button = QPushButton(t("duplicates.scan"), self)
        self.scan_button.setObjectName("primaryButton")
        self.scan_button.clicked.connect(self.start_scan)
        footer.addWidget(self.scan_button)
        self.cancel_button = QPushButton(t("duplicates.cancel"), self)
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(lambda: self._jobs.cancel("duplicates:find"))
        footer.addWidget(self.cancel_button)
        self.close_button = QPushButton(t("duplicates.close"), self)
        self.close_button.setObjectName("secondaryButton")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    def start_scan(self) -> None:
        if self._jobs.is_active("duplicates:find"):
            return
        self.results_list.clear()
        self.summary_label.setText("")
        self.errors_label.setText("")
        self.scan_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status_label.setText(self._t("duplicates.scanning"))

        def runner(ctx):
            return self._service.find(
                is_cancelled=ctx.is_cancelled,
                progress=lambda done, total, message: ctx.report_progress(done, total, message),
            )

        if not self._jobs.start(
            JobSpec("duplicates:find", "duplicates", runner, group="heavy_disk")
        ):
            self._finish_controls()

    def _finish_controls(self) -> None:
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.progress.setVisible(False)

    def _on_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.key != "duplicates:find":
            return
        if event.event == "progress":
            total = max(1, event.total)
            self.progress.setRange(0, total)
            self.progress.setValue(min(event.done, total))
            label = event.message.rsplit(":", 1)[0] or event.message
            self.status_label.setText(
                self._t("duplicates.progress", done=event.done, total=event.total, stage=label)
            )
        elif event.event == "finished":
            self._finish_controls()
            report = event.result
            if isinstance(report, DuplicateReport):
                self._report = report
                self._render_report(report)
        elif event.event in ("failed", "cancelled"):
            self._finish_controls()
            if event.event == "cancelled":
                self.status_label.setText(self._t("duplicates.cancelled"))
            else:
                self.status_label.setText(self._t("duplicates.failed", detail=event.error or ""))
                set_text_tone(self.status_label, "attention")

    def _render_report(self, report: DuplicateReport) -> None:
        t = self._t
        if report.cancelled:
            self.status_label.setText(t("duplicates.cancelled"))
            return
        self.status_label.setText(t("duplicates.done"))
        self.summary_label.setText(
            t(
                "duplicates.summary",
                scanned=report.scanned_files,
                candidates=report.candidate_groups,
                groups=len(report.groups),
                files=report.duplicate_file_count,
                bytes=format_size(report.duplicate_bytes),
            )
        )
        if not report.groups:
            self.results_list.addItem(QListWidgetItem(t("duplicates.empty")))
        for index, group in enumerate(report.groups, start=1):
            header = t(
                "duplicates.group_title",
                index=index,
                count=group.count,
                size=format_size(group.size_bytes),
                digest=group.digest[:16],
            )
            paths = "\n".join(f"    {record.path}" for record in group.files)
            item = QListWidgetItem(f"{header}\n{paths}")
            item.setToolTip(t("duplicates.group_tooltip", digest=group.digest))
            self.results_list.addItem(item)
        if report.errors:
            self.errors_label.setText(t("duplicates.errors", count=len(report.errors)))
        else:
            self.errors_label.setText("")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._jobs.shutdown(500)
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._jobs.shutdown(500)
        super().done(result)
