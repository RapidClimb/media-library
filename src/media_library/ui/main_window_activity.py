"""Main-window activity entry, service wiring and existing-entry delegation."""

from __future__ import annotations

import logging

from PySide6.QtCore import QTimer

from ..activity import ActivityRecord, ActivityService
from ..tasks.center import (
    COMIC_PAGES_JOB_KEY,
    FINGERPRINT_JOB_KEY,
    SCAN_JOB_KEY,
)
from .activity_panel import ActivityPanelDialog
from .dialog_utils import exec_and_release
from .main_window_base import MainWindowMixinBase
from .main_window_fulltext import TEXT_INDEX_JOB_KEY

logger = logging.getLogger(__name__)

ACTIVITY_FLASH_MS = 1400
MIXED_SCAN_JOB_KEY = "scan:mixed"


class ActivityMixin(MainWindowMixinBase):
    """Wires the observed activity stream into the single top entry."""

    def _init_activity_service(self) -> None:
        self._activity = ActivityService(self._paths.data_dir / "activity.json", self)
        self._activity.set_cancel_handler(self._cancel_activity_record)
        self._activity.set_retry_handler(self._retry_activity_record)
        self._activity.changed.connect(self._update_activity_entry)
        self._activity.record_finished.connect(self._on_activity_record_finished)
        self._activity_flash_timer = QTimer(self)
        self._activity_flash_timer.setSingleShot(True)
        self._activity_flash_timer.setInterval(ACTIVITY_FLASH_MS)
        self._activity_flash_timer.timeout.connect(self._clear_activity_flash)
        self._task_center.job_event.connect(self._activity.observe)
        self._update_activity_entry()

    def _update_activity_entry(self, *_args: object) -> None:
        if not hasattr(self, "_activity_button"):
            return
        active = self._activity.active_count
        recent = len(self._activity.recent_records())
        visible = active > 0 or recent > 0
        self._activity_button.setVisible(visible)
        if active > 0:
            text = self._t("activity.button.active", count=active)
            tooltip = self._t("activity.tooltip.active", active=active, recent=recent)
        else:
            text = self._t("activity.button.recent")
            tooltip = self._t("activity.tooltip.recent", recent=recent)
        self._activity_button.setText(text)
        self._activity_button.setToolTip(tooltip)
        self._activity_button.setAccessibleName(text)

    def _on_activity_record_finished(self, record: object) -> None:
        if not isinstance(record, ActivityRecord):
            return
        self._handle_scan_activity_finished(record)
        if record.status != "succeeded":
            return
        self._activity_button.setProperty("activityFlash", True)
        self._activity_button.update()
        self._activity_flash_timer.start()

    def _clear_activity_flash(self) -> None:
        if not hasattr(self, "_activity_button"):
            return
        self._activity_button.setProperty("activityFlash", False)
        self._activity_button.update()

    def _open_activity_panel(self) -> None:
        dialog = ActivityPanelDialog(self._activity, self._t, self)
        exec_and_release(dialog)
        self._update_activity_entry()

    # ------------------------------------------------------------------ existing-entry delegation
    def _cancel_activity_record(self, record: ActivityRecord) -> bool:
        kind = record.kind
        if kind == "scan":
            return bool(self._task_center.cancel_job(SCAN_JOB_KEY))
        if kind == "mixed_scan":
            return bool(self._task_center.cancel_job(MIXED_SCAN_JOB_KEY))
        if kind == "text_index":
            return bool(self._task_center.cancel_job(TEXT_INDEX_JOB_KEY))
        if kind == "fingerprints":
            return bool(self._task_center.jobs.cancel(FINGERPRINT_JOB_KEY))
        if kind == "comic_pages":
            return bool(self._task_center.cancel_job(COMIC_PAGES_JOB_KEY))
        if kind == "metadata":
            active = bool(self._task_center.metadata_active)
            self._task_center.cancel_metadata()
            return active
        return False

    def _retry_activity_record(self, record: ActivityRecord) -> bool:
        kind = record.kind
        if kind == "scan":
            if self._scanning:
                return False
            self._start_scan()
            return bool(self._task_center.scan_active)
        if kind == "mixed_scan":
            if getattr(self, "_mixed_scanning", False):
                return False
            self._start_mixed_scan()
            return bool(self._task_center.jobs.is_active(MIXED_SCAN_JOB_KEY))
        if kind == "text_index":
            return bool(self._start_text_index_job(force=False))
        if kind == "fingerprints":
            return bool(self._task_center.start_fingerprints(self._fingerprints))
        return False


__all__ = ["ACTIVITY_FLASH_MS", "ActivityMixin"]
