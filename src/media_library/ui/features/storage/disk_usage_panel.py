"""Inline, read-only disk usage panel embedded in Storage & backups."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ....storage import DiskUsageRecord, DiskUsageReport, DiskUsageService
from ....tasks.jobs import JobEvent, JobManager, JobSpec
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ElidedLabel, Hairline
from ...formatting import format_local_time, format_size
from ...paint_kit import SPACE_SCALE as S

logger = logging.getLogger(__name__)


class DiskUsagePanel(QWidget):
    """Shows cached disk data immediately and refreshes itself when shown."""

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service: DiskUsageService = getattr(context, "disk_usage", None) or DiskUsageService(
            context.database, context.paths, context.library
        )
        self._jobs = JobManager(self)
        self._jobs.event.connect(self._on_job_event)
        self._report: DiskUsageReport | None = None
        self._refresh_requested = False
        self._status_key = "disk.inline_idle"
        self._status_kwargs: dict[str, object] = {}
        self._status_tone = "muted"
        self._shut_down = False
        self.setObjectName("diskUsagePanel")
        self._build_ui()
        self._load_cached()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["sm"])
        self.status_label = QLabel("", self)
        self.status_label.setObjectName("settingsHint")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress = QProgressBar(self)
        self.progress.setObjectName("diskUsageProgress")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.rows_widget = QWidget(self)
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.rows_layout.addStretch(1)
        layout.addWidget(self.rows_widget)
        self.setVisible(True)

    def _load_cached(self) -> None:
        try:
            report = self._service.load_cached_report()
        except Exception:
            logger.exception("Could not read cached disk usage")
            return
        if report.records:
            self._report = report
            self._set_status("disk.cached_status")
            self._render(report)
        else:
            self._set_status("disk.inline_idle")

    def ensure_refreshed(self) -> None:
        if self._shut_down or self._refresh_requested or self._jobs.is_active("disk:usage"):
            return
        self._refresh_requested = True
        self.refresh()

    def refresh(self) -> None:
        if self._shut_down or self._jobs.is_active("disk:usage"):
            return
        self._refresh_requested = True
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self._set_status("disk.refreshing")

        def runner(ctx):
            return self._service.scan(
                is_cancelled=ctx.is_cancelled,
                progress=ctx.report_progress,
            )

        if not self._jobs.start(JobSpec("disk:usage", "disk_usage", runner, group="heavy_disk")):
            self.progress.setVisible(False)

    def _on_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.key != "disk:usage":
            return
        if event.event == "started":
            self.progress.setVisible(True)
            self.progress.setRange(0, 0)
            self._set_status("disk.refreshing")
        elif event.event == "progress":
            total = max(1, event.total)
            self.progress.setRange(0, total)
            self.progress.setValue(min(event.done, total))
            self._set_status("disk.progress", {"done": event.done, "total": event.total})
        elif event.event == "finished":
            self.progress.setVisible(False)
            report = event.result
            if isinstance(report, DiskUsageReport):
                self._report = report
                key, kwargs = self._report_status(report)
                self._set_status(key, kwargs)
                self._render(report)
            else:
                self._set_status("disk.failed_generic", tone="attention")
        elif event.event in ("failed", "cancelled"):
            self.progress.setVisible(False)
            if event.event == "cancelled":
                self._set_status("disk.cancelled")
            else:
                self._set_status("disk.failed", {"detail": event.error or ""}, tone="attention")

    def _report_status(self, report: DiskUsageReport) -> tuple[str, dict[str, object]]:
        if report.errors:
            return "disk.partial", {"count": len(report.errors)}
        if report.cancelled:
            return "disk.cancelled", {}
        return "disk.scanned", {"time": format_local_time(report.captured_at)}

    def _set_status(
        self,
        key: str,
        kwargs: dict[str, object] | None = None,
        *,
        tone: str = "muted",
    ) -> None:
        self._status_key = key
        self._status_kwargs = kwargs or {}
        self._status_tone = tone
        self.status_label.setText(self._t(key, **self._status_kwargs))
        set_text_tone(self.status_label, tone)

    def retranslate(self) -> None:
        self._t = self._context.translator.tr
        self._set_status(self._status_key, self._status_kwargs, tone=self._status_tone)
        if self._report is not None:
            self._render(self._report)

    def _clear_rows(self) -> None:
        while self.rows_layout.count() > 1:
            item = self.rows_layout.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                # deleteLater runs after the next event-loop turn.  Hide the old
                # row now so its progress bar cannot be painted at stale
                # coordinates behind the freshly built title on a fast refresh.
                widget.hide()
                widget.deleteLater()

    def _volume_row(self, record: DiskUsageRecord) -> QWidget:
        """Build one flat volume record; the title and capacity never share a label."""
        t = self._t
        row = QWidget(self.rows_widget)
        row.setObjectName("diskVolumeRow")
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, S["md"], 0, S["md"])
        layout.setSpacing(S["sm"])

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(S["md"])
        identity = QVBoxLayout()
        identity.setContentsMargins(0, 0, 0, 0)
        identity.setSpacing(0)
        label_text = record.label or record.volume_key
        title = ElidedLabel(row, mode=Qt.TextElideMode.ElideRight)
        title.setObjectName("settingsItemTitle")
        title.setText(label_text)
        title.setToolTip(label_text)
        title.setAccessibleName(label_text)
        identity.addWidget(title)
        path = ElidedLabel(row, mode=Qt.TextElideMode.ElideMiddle)
        path.setObjectName("settingsHint")
        path.setText(record.mount_path)
        path.setToolTip(record.mount_path)
        path.setAccessibleName(record.mount_path)
        identity.addWidget(path)
        header_row.addLayout(identity, 1)
        percent_text = t("disk.inline.used_percent", percent=f"{record.used_percent:.1f}")
        percent = QLabel(percent_text, row)
        percent.setObjectName("settingsMetric")
        percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        percent.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        header_row.addWidget(percent, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header_row)

        if record.from_previous_snapshot or not record.online:
            cached = QLabel(t("disk.offline", time=format_local_time(record.captured_at)), row)
            cached.setObjectName("settingsHint")
            cached.setWordWrap(True)
            set_text_tone(cached, "attention")
            layout.addWidget(cached)

        used_line = t(
            "disk.inline.used_line",
            total=format_size(record.total_bytes),
            used=format_size(record.used_bytes),
            free=format_size(record.free_bytes),
        )
        used_bar = QProgressBar(row)
        used_bar.setObjectName("diskUsedBar")
        used_bar.setProperty("endfieldProgressTone", "capacity")
        used_bar.setRange(0, 1000)
        used_bar.setValue(max(0, min(1000, round(record.used_percent * 10))))
        used_bar.setTextVisible(False)
        used_bar.setFixedHeight(S["sm"])
        used_bar.setAccessibleName(percent_text)
        used_bar.setAccessibleDescription(used_line)
        layout.addWidget(used_bar)
        used = QLabel(used_line, row)
        used.setObjectName("settingsHint")
        used.setWordWrap(True)
        layout.addWidget(used)
        media = QLabel(
            t(
                "disk.inline.media_line",
                managed=format_size(record.managed_bytes),
                percent=f"{record.media_percent:.1f}",
                roots=record.managed_root_count,
            ),
            row,
        )
        media.setObjectName("settingsHint")
        media.setWordWrap(True)
        layout.addWidget(media)
        return row

    def _render(self, report: DiskUsageReport) -> None:
        t = self._t
        self._clear_rows()
        if not report.records:
            empty = QLabel(t("disk.empty"), self.rows_widget)
            empty.setObjectName("settingsHint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            self.rows_layout.insertWidget(0, empty)
            polish_endfield(self)
            return
        for index, record in enumerate(report.records):
            if index:
                self.rows_layout.insertWidget(
                    self.rows_layout.count() - 1, Hairline(self.rows_widget)
                )
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, self._volume_row(record))
        if report.unassigned_managed_bytes:
            note = QLabel(
                t(
                    "disk.unassigned",
                    size=format_size(report.unassigned_managed_bytes),
                    roots=report.unassigned_managed_root_count,
                ),
                self.rows_widget,
            )
            note.setObjectName("settingsHint")
            note.setWordWrap(True)
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, note)
        # Labels created during a refresh miss the dialog's initial polish pass;
        # apply the role fonts/tones now so titles and metrics keep their hierarchy.
        polish_endfield(self)

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        try:
            self._jobs.event.disconnect(self._on_job_event)
        except RuntimeError, TypeError:
            pass
        self._jobs.cancel("disk:usage")
        self._jobs.shutdown(500)
