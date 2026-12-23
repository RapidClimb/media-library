"""Minimal activity dialog: running / recent rows with real progress and actions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..activity import (
    ACTIVE_STATUSES,
    STATUS_FAILED,
    STATUS_INTERRUPTED,
    ActivityRecord,
    ActivityService,
)
from .dialog_base import ToolDialog
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton


def _format_timestamp(value: float | None) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromtimestamp(value).strftime("%Y.%m.%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return "—"


def _activity_title(t: Callable[..., str], record: ActivityRecord) -> str:
    try:
        return t(record.title_key, **record.title_args)
    except Exception:
        return t("activity.task.generic")


def _activity_status(t: Callable[..., str], record: ActivityRecord) -> str:
    key = f"activity.status.{record.status}"
    text = t(key)
    return text if text != key else t("activity.status.failed")


def _format_duration(t: Callable[..., str], seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return t("activity.duration.hours", hours=hours, minutes=minutes)
    if minutes:
        return t("activity.duration.minutes", minutes=minutes, seconds=secs)
    return t("activity.duration.seconds", seconds=secs)


def _activity_duration_text(t: Callable[..., str], record: ActivityRecord) -> str:
    if not record.started_at:
        return ""
    end = record.finished_at if record.finished_at else datetime.now().timestamp()
    try:
        elapsed = max(0.0, float(end) - float(record.started_at))
    except (TypeError, ValueError):
        return ""
    return _format_duration(t, elapsed)


def _activity_meta(t: Callable[..., str], record: ActivityRecord) -> str:
    started = _format_timestamp(record.started_at)
    if started == "—":
        return ""
    duration = _activity_duration_text(t, record)
    if not duration:
        return started
    key = "activity.meta" if record.finished_at else "activity.meta.running"
    return t(key, started=started, duration=duration)


def _activity_reason(t: Callable[..., str], record: ActivityRecord) -> str:
    """Sanitized failure reason; unknown keys fall back to the generic label."""
    if not record.error:
        return ""
    text = t(record.error)
    return text if text != record.error else t("activity.error.failed")


class ActivityRow(QFrame):
    """One task row; widgets are reused while the record id stays the same."""

    def __init__(
        self,
        service: ActivityService,
        t: Callable[..., str],
        on_view_log: Callable[[ActivityRecord], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._t = t
        self._on_view_log = on_view_log
        self.record_id = ""
        self._record: ActivityRecord | None = None
        self.setObjectName("activityRow")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.title_label = QLabel(self)
        self.title_label.setObjectName("activityRowTitle")
        self.title_label.setWordWrap(True)
        top.addWidget(self.title_label, 1)
        self.status_label = QLabel(self)
        self.status_label.setObjectName("activityRowStatus")
        top.addWidget(self.status_label, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("activityRowProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setMinimumWidth(160)
        progress_row.addWidget(self.progress_bar, 1)
        self.progress_label = QLabel(self)
        self.progress_label.setObjectName("activityRowProgressLabel")
        progress_row.addWidget(self.progress_label)
        layout.addLayout(progress_row)

        self.meta_label = QLabel(self)
        self.meta_label.setObjectName("activityRowMeta")
        self.meta_label.setWordWrap(True)
        layout.addWidget(self.meta_label)

        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("activityRowSummary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.log_button = self._make_button("miniButton", self._view_log)
        actions.addWidget(self.log_button)
        self.retry_button = self._make_button("miniButton", self._retry)
        actions.addWidget(self.retry_button)
        self.cancel_button = self._make_button("secondaryButton", self._cancel)
        actions.addWidget(self.cancel_button)
        layout.addLayout(actions)

    def _make_button(self, object_name: str, handler: Callable[[], None]) -> ChamferButton:
        button = ChamferButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def update_record(self, record: ActivityRecord) -> None:
        self.record_id = record.id
        self._record = record
        t = self._t
        self.title_label.setText(_activity_title(t, record))
        self.status_label.setText(_activity_status(t, record))
        set_text_tone(self.status_label, "muted" if record.is_active else "ink")

        if record.total > 0:
            self.progress_bar.setRange(0, max(1, record.total))
            self.progress_bar.setValue(min(record.done, max(1, record.total)))
            self.progress_bar.show()
            self.progress_label.setText(
                t("activity.progress", done=record.done, total=record.total)
            )
            self.progress_label.show()
        elif record.is_active:
            self.progress_bar.hide()
            self.progress_label.setText(t("activity.progress.indeterminate"))
            self.progress_label.show()
        else:
            self.progress_bar.hide()
            self.progress_label.hide()

        meta_text = _activity_meta(t, record)
        if meta_text:
            self.meta_label.setText(meta_text)
            self.meta_label.show()
        else:
            self.meta_label.clear()
            self.meta_label.hide()

        show_summary = bool(record.error) and record.status in (
            STATUS_FAILED,
            STATUS_INTERRUPTED,
        )
        if show_summary:
            self.summary_label.setText(_activity_reason(t, record))
            set_text_tone(self.summary_label, "ink")
            self.summary_label.show()
        else:
            self.summary_label.clear()
            self.summary_label.hide()

        active = record.status in ACTIVE_STATUSES
        self.cancel_button.setText(t("activity.cancel"))
        self.cancel_button.setVisible(active and record.can_cancel)
        self.retry_button.setText(t("activity.retry"))
        self.retry_button.setVisible(not active and record.can_retry)
        self.log_button.setText(t("activity.view_log"))
        self.log_button.setVisible(record.status in (STATUS_FAILED, STATUS_INTERRUPTED))
        for button in (self.log_button, self.retry_button, self.cancel_button):
            button.setAccessibleName(button.text())

    def _cancel(self) -> None:
        if self.record_id:
            self._service.cancel(self.record_id)

    def _retry(self) -> None:
        if self.record_id:
            self._service.retry(self.record_id)

    def _view_log(self) -> None:
        if self._record is not None:
            self._on_view_log(self._record)


class ActivityLogDialog(ToolDialog):
    """Sanitized detail/log entry for one finished record."""

    def __init__(
        self,
        record: ActivityRecord,
        t: Callable[..., str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._record = record
        self._t = t
        self.setObjectName("activityLogDialog")
        self.setWindowTitle(t("activity.log.title"))
        self.setModal(True)
        self.setMinimumSize(520, 340)
        self.resize(600, 400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        close_button = self._new_button("secondaryButton", self.close)
        close_button.setText(t("activity.close"))
        header = DialogHeader(
            self,
            eyebrow=t("activity.log.badge"),
            title=t("activity.log.title"),
            description=t("activity.log.description"),
            trailing=close_button,
        )
        header.add_to(layout)
        self.text_view = QPlainTextEdit(self)
        self.text_view.setObjectName("activityLogText")
        self.text_view.setReadOnly(True)
        summary = _activity_reason(t, record) if record.error else t("activity.log.empty_detail")
        duration = _activity_duration_text(t, record) or "—"
        lines = [
            f"{t('activity.field.title')}: {_activity_title(t, record)}",
            f"{t('activity.field.status')}: {_activity_status(t, record)}",
            f"{t('activity.field.started')}: {_format_timestamp(record.started_at)}",
            f"{t('activity.field.finished')}: {_format_timestamp(record.finished_at)}",
            f"{t('activity.field.duration')}: {duration}",
            f"{t('activity.field.error')}: {summary}",
            "",
            t("activity.log.note"),
        ]
        self.text_view.setPlainText("\n".join(lines))
        layout.addWidget(self.text_view, 1)
        polish_endfield(self)
        self.fit_to_available_screen()


class ActivityPanelDialog(ToolDialog):
    """Modeless-style modal panel listing running and recent activities."""

    def __init__(
        self,
        service: ActivityService,
        t: Callable[..., str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._t = t
        self._rows: dict[str, ActivityRow] = {}
        self._keep_ids: set[str] = set()
        self.setObjectName("activityDialog")
        self.setWindowTitle(t("activity.title"))
        self.setModal(True)
        self.setMinimumSize(680, 480)
        self.resize(780, 580)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setObjectName("activityScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        content.setObjectName("activityContent")
        scroll.setWidget(content)
        outer.addWidget(scroll)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        close_button = self._new_button("secondaryButton", self.close)
        close_button.setText(t("activity.close"))
        header = DialogHeader(
            self,
            eyebrow=t("activity.badge"),
            title=t("activity.title"),
            description=t("activity.description"),
            trailing=close_button,
        )
        header.add_to(layout)
        self.summary_label = QLabel("", content)
        self.summary_label.setObjectName("activitySummary")
        layout.addWidget(self.summary_label)

        self.active_heading = QLabel(t("activity.section.active"), content)
        self.active_heading.setObjectName("sectionHeading")
        layout.addWidget(self.active_heading)
        self.active_empty_label = QLabel(t("activity.empty.active"), content)
        self.active_empty_label.setObjectName("activityEmpty")
        self.active_empty_label.setWordWrap(True)
        layout.addWidget(self.active_empty_label)
        self._active_container = QWidget(content)
        self._active_layout = QVBoxLayout(self._active_container)
        self._active_layout.setContentsMargins(0, 0, 0, 0)
        self._active_layout.setSpacing(0)
        layout.addWidget(self._active_container)

        recent_header = QHBoxLayout()
        recent_header.setSpacing(8)
        self.recent_heading = QLabel(t("activity.section.recent"), content)
        self.recent_heading.setObjectName("sectionHeading")
        recent_header.addWidget(self.recent_heading)
        recent_header.addStretch(1)
        self.clear_button = self._new_button("miniButton", self._clear_history)
        self.clear_button.setText(t("activity.clear_history"))
        recent_header.addWidget(self.clear_button)
        layout.addLayout(recent_header)
        self.recent_empty_label = QLabel(t("activity.empty.recent"), content)
        self.recent_empty_label.setObjectName("activityEmpty")
        self.recent_empty_label.setWordWrap(True)
        layout.addWidget(self.recent_empty_label)
        self._recent_container = QWidget(content)
        self._recent_layout = QVBoxLayout(self._recent_container)
        self._recent_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_layout.setSpacing(0)
        layout.addWidget(self._recent_container)
        layout.addStretch(1)

        self._service.changed.connect(self._refresh)
        polish_endfield(self)
        self._refresh()
        self.fit_to_available_screen()

    # ------------------------------------------------------------------ rows
    def row_for(self, record_id: str) -> ActivityRow | None:
        return self._rows.get(record_id)

    def _clear_layout(self, layout: QVBoxLayout, keep: set[str]) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is None:
                continue
            record_id = getattr(widget, "record_id", "")
            if record_id and record_id not in keep:
                self._rows.pop(record_id, None)
                widget.deleteLater()
            elif not record_id:
                widget.deleteLater()

    def _sync_section(self, layout: QVBoxLayout, records: list[ActivityRecord]) -> None:
        self._clear_layout(layout, self._keep_ids)
        for record in records:
            row = self._rows.get(record.id)
            if row is None:
                row = ActivityRow(self._service, self._t, self._show_log, layout.parentWidget())
                self._rows[record.id] = row
                polish_endfield(row)
            row.update_record(record)
            if layout.indexOf(row) == -1:
                layout.addWidget(row)

    def _refresh(self) -> None:
        active = self._service.active_records()
        recent = self._service.recent_records()
        failed = sum(1 for record in recent if record.status in (STATUS_FAILED, STATUS_INTERRUPTED))
        self.summary_label.setText(
            self._t(
                "activity.summary",
                active=len(active),
                recent=len(recent),
                failed=failed,
            )
        )
        self._keep_ids = {record.id for record in active} | {record.id for record in recent}
        self.active_empty_label.setVisible(not active)
        self.recent_empty_label.setVisible(not recent)
        self._active_container.setVisible(bool(active))
        self._recent_container.setVisible(bool(recent))
        self.clear_button.setEnabled(bool(recent))
        self._sync_section(self._active_layout, active)
        self._sync_section(self._recent_layout, recent)

    def _clear_history(self) -> None:
        self._service.clear_history()

    def _show_log(self, record: ActivityRecord) -> None:
        dialog = ActivityLogDialog(record, self._t, self)
        dialog.exec()
        dialog.deleteLater()


__all__ = ["ActivityLogDialog", "ActivityPanelDialog", "ActivityRow"]
