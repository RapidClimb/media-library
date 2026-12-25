"""Read-only duplicate page report dialog (N-15).

The scan compares thumbnails of comic archive pages (CBZ / ZIP) and PDF pages
and reports duplicate groups with page numbers.  It never deletes pages or
rewrites archives / PDFs; progress and cancellation are exposed through the
shared task center so the activity entry observes the same job.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ....duplicate_pages import (
    ISSUE_CORRUPT,
    ISSUE_EMPTY,
    ISSUE_ENCRYPTED,
    ISSUE_LIMIT,
    ISSUE_TOO_LARGE,
    ISSUE_UNAVAILABLE,
    ISSUE_UNREADABLE,
    DuplicatePageReport,
    DuplicatePageScanner,
)
from ....tasks.center import COMIC_PAGES_JOB_KEY
from ....tasks.jobs import JobEvent, JobSpec
from ...dialog_scaffold import DialogHeader, EmptyState
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton
from .decision_flow import wrapped_item_height

_HEADER_ROW_MIN_HEIGHT = 34
_MEMBER_ROW_MIN_HEIGHT = 56
_ROW_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_ISSUE_ORDER = (
    ISSUE_ENCRYPTED,
    ISSUE_CORRUPT,
    ISSUE_TOO_LARGE,
    ISSUE_LIMIT,
    ISSUE_UNREADABLE,
    ISSUE_UNAVAILABLE,
    ISSUE_EMPTY,
)


class DuplicatePagesDialog(QDialog):
    """Runs the read-only duplicate page check and renders its grouped report."""

    def __init__(
        self,
        context,
        task_center,
        parent: QWidget | None = None,
        *,
        paths: Sequence[Path] | None = None,
        scanner: DuplicatePageScanner | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._task_center = task_center
        self._paths = tuple(paths) if paths is not None else None
        self._scanner = scanner or DuplicatePageScanner(context.library)
        self._report: DuplicatePageReport | None = None
        self._running = False
        self._closing = False
        self.setObjectName("duplicatePagesDialog")
        self.setWindowTitle(self._t("duplicate_pages.dialog_title"))
        self.setModal(True)
        self.resize(1020, 720)
        self.setMinimumSize(840, 580)
        self._build_ui()
        polish_endfield(self)
        self._task_center.job_event.connect(self._on_job_event)

    @property
    def report(self) -> DuplicatePageReport | None:
        return self._report

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(8)
        self.header = DialogHeader(
            self,
            eyebrow=t("duplicate_pages.badge"),
            title=t("duplicate_pages.title"),
            description=t("duplicate_pages.description"),
        )
        self.header.add_to(layout)
        self.status_label = QLabel(t("duplicate_pages.idle"), self)
        self.status_label.setObjectName("duplicatePagesStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress = QProgressBar(self)
        self.progress.setObjectName("duplicatePagesProgress")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("duplicatePagesSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.results_stack = QStackedWidget(self)
        self.results_stack.setObjectName("duplicatePagesStack")
        self.empty_state = EmptyState(
            t("duplicate_pages.empty_title"),
            t("duplicate_pages.empty_hint"),
            self.results_stack,
        )
        self.results_stack.addWidget(self.empty_state)
        self.results_list = QListWidget(self.results_stack)
        self.results_list.setObjectName("duplicatePagesResults")
        self.results_list.setWordWrap(True)
        self.results_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.viewport().installEventFilter(self)
        self.results_stack.addWidget(self.results_list)
        self.results_stack.setCurrentWidget(self.empty_state)
        layout.addWidget(self.results_stack, 1)

        self.issues_label = QLabel("", self)
        self.issues_label.setObjectName("duplicatePagesIssues")
        self.issues_label.setWordWrap(True)
        self.issues_label.setVisible(False)
        layout.addWidget(self.issues_label)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self.scan_button = ChamferButton(t("duplicate_pages.scan"), self)
        self.scan_button.setObjectName("primaryButton")
        self.scan_button.setAutoDefault(False)
        self.scan_button.clicked.connect(self.start_scan)
        footer.addWidget(self.scan_button)
        self.cancel_button = ChamferButton(t("duplicate_pages.cancel"), self)
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_scan)
        footer.addWidget(self.cancel_button)
        self.close_button = ChamferButton(t("duplicate_pages.close"), self)
        self.close_button.setObjectName("secondaryButton")
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    # ------------------------------------------------------------------ scan lifecycle
    def start_scan(self) -> None:
        if self._running or self._closing:
            return
        t = self._t
        self._report = None
        self.results_list.clear()
        self.empty_state.set_text(t("duplicate_pages.empty_title"), t("duplicate_pages.empty_hint"))
        self.results_stack.setCurrentWidget(self.empty_state)
        self.summary_label.setText("")
        self.issues_label.setText("")
        self.issues_label.setVisible(False)
        self._set_running(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress.setValue(0)
        self.status_label.setText(t("duplicate_pages.scanning"))
        set_text_tone(self.status_label, "muted")

        paths = self._paths
        scanner = self._scanner

        def runner(ctx):
            options: dict[str, object] = {
                "is_cancelled": ctx.is_cancelled,
                "progress": ctx.report_progress,
            }
            if paths is not None:
                options["paths"] = paths
            return scanner.scan(**options)

        spec = JobSpec(
            COMIC_PAGES_JOB_KEY,
            "comic_pages",
            runner,
            group="heavy_disk",
            priority=40,
        )
        if not self._task_center.start_job(spec):
            self._finish_controls()
            self.status_label.setText(t("duplicate_pages.busy"))
            set_text_tone(self.status_label, "attention")

    def _cancel_scan(self) -> None:
        if self._running:
            self._task_center.cancel_job(COMIC_PAGES_JOB_KEY)

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.scan_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)

    def _finish_controls(self) -> None:
        self._set_running(False)
        self.progress.setVisible(False)

    def _on_job_event(self, event: object) -> None:
        if self._closing or not isinstance(event, JobEvent):
            return
        if event.key != COMIC_PAGES_JOB_KEY:
            return
        t = self._t
        if event.event == "progress":
            total = max(1, event.total)
            self.progress.setRange(0, total)
            self.progress.setValue(max(0, min(event.done, total)))
            stage = event.message or ""
            if stage:
                self.status_label.setText(
                    t(
                        "duplicate_pages.progress",
                        done=event.done,
                        total=event.total,
                        stage=stage,
                    )
                )
            else:
                self.status_label.setText(t("duplicate_pages.scanning"))
        elif event.event == "finished":
            self._finish_controls()
            report = event.result
            if isinstance(report, DuplicatePageReport):
                self._render_report(report)
            else:
                self.status_label.setText(t("duplicate_pages.failed", detail=""))
                set_text_tone(self.status_label, "attention")
        elif event.event == "cancelled":
            self._finish_controls()
            self._report = None
            self.status_label.setText(t("duplicate_pages.cancelled"))
            set_text_tone(self.status_label, "muted")
            self._show_empty(t("duplicate_pages.empty_title"), t("duplicate_pages.empty_hint"))
        elif event.event == "failed":
            self._finish_controls()
            self.status_label.setText(t("duplicate_pages.failed", detail=event.error or ""))
            set_text_tone(self.status_label, "attention")

    # ------------------------------------------------------------------ report rendering
    def _render_report(self, report: DuplicatePageReport) -> None:
        t = self._t
        self._report = report
        if report.cancelled:
            self.status_label.setText(t("duplicate_pages.cancelled"))
            set_text_tone(self.status_label, "muted")
            self._show_empty(t("duplicate_pages.empty_title"), t("duplicate_pages.empty_hint"))
            return
        self.status_label.setText(t("duplicate_pages.done"))
        set_text_tone(self.status_label, "muted")
        self.summary_label.setText(
            t(
                "duplicate_pages.summary",
                scanned=report.scanned_files,
                pages=report.scanned_pages,
                groups=report.group_count,
                duplicate_pages=report.duplicate_page_count,
                blank=report.blank_pages,
            )
        )
        if report.issues:
            counts: dict[str, int] = {}
            for issue in report.issues:
                counts[issue.kind] = counts.get(issue.kind, 0) + 1
            ordered_kinds = [kind for kind in _ISSUE_ORDER if kind in counts]
            ordered_kinds.extend(sorted(kind for kind in counts if kind not in _ISSUE_ORDER))
            detail = " / ".join(
                f"{t(f'duplicate_pages.issue.{kind}')} {counts[kind]}" for kind in ordered_kinds
            )
            self.issues_label.setText(
                t("duplicate_pages.issues", count=len(report.issues), detail=detail)
            )
            self.issues_label.setVisible(True)
        else:
            self.issues_label.setText("")
            self.issues_label.setVisible(False)
        self.results_list.clear()
        if not report.groups:
            self._show_empty(
                t("duplicate_pages.empty_result_title"),
                t("duplicate_pages.empty_result_hint"),
            )
            return
        for group_index, group in enumerate(report.groups, start=1):
            header_item = QListWidgetItem(
                t(
                    "duplicate_pages.group_title",
                    index=group_index,
                    count=len(group.pages),
                )
            )
            header_item.setData(_ROW_ROLE, 1)
            self.results_list.addItem(header_item)
            for page in group.pages:
                detail = page.page_label or t(f"duplicate_pages.format.{page.format}")
                first_line = t(
                    "duplicate_pages.member",
                    page=t("duplicate_pages.page_label", number=page.page_number),
                    file=page.path.name,
                    detail=detail,
                )
                second_line = t(
                    "duplicate_pages.member_meta",
                    item=page.item_title or page.path.parent.name,
                    relative=page.relative_path or page.path.name,
                )
                member_item = QListWidgetItem(f"{first_line}\n{second_line}")
                member_item.setData(_ROW_ROLE, 0)
                member_item.setToolTip(str(page.path))
                self.results_list.addItem(member_item)
        self.results_stack.setCurrentWidget(self.results_list)
        self._refresh_item_heights()

    def _show_empty(self, title: str, description: str) -> None:
        self.results_list.clear()
        self.empty_state.set_text(title, description)
        self.results_stack.setCurrentWidget(self.empty_state)

    # ------------------------------------------------------------------ Qt events
    def _refresh_item_heights(self) -> None:
        if not hasattr(self, "results_list"):
            return
        for row in range(self.results_list.count()):
            item = self.results_list.item(row)
            if item is None:
                continue
            is_header = item.data(_ROW_ROLE) == 1
            minimum = _HEADER_ROW_MIN_HEIGHT if is_header else _MEMBER_ROW_MIN_HEIGHT
            item.setSizeHint(
                QSize(
                    0,
                    wrapped_item_height(self.results_list, item.text(), min_height=minimum),
                )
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

    def _prepare_close(self) -> None:
        self._closing = True
        if self._running:
            self._task_center.cancel_job(COMIC_PAGES_JOB_KEY)
        self._running = False

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._prepare_close()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._prepare_close()
        super().done(result)
