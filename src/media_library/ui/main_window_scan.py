"""Library scanning, watcher sync and automatic fingerprint job handlers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ..fingerprint_index import FingerprintRefreshReport
from ..library import ScanReport
from ..tasks.jobs import JobEvent, JobSpec
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    MIXED_VIEW,
)
from .main_window_fulltext import TEXT_INDEX_JOB_KEY

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class ScanMixin(MainWindowMixinBase):
    """Library scanning, watcher sync and automatic fingerprint job handlers."""

    def _update_scan_button(self) -> None:
        t = self._t
        self._scan_button.setText(
            t("library.scan.scanning") if self._scanning else t("library.scan.button")
        )
        self._scan_button.setToolTip(
            t("library.scan.scanning") if self._scanning else t("library.scan.button_tooltip")
        )
        self._scan_button.setEnabled(not self._scanning)
        self._tools_button.setEnabled(not self._scanning)
        for action in self._tool_actions:
            action.setEnabled(not self._scanning)

    def _scan_status_text(self) -> str:
        t = self._t
        ctl = self._metadata_ctl
        if self._scanning:
            return t("library.scan.scanning")
        if self._scan_error is not None:
            return t("library.scan.failed", detail=self._scan_error)
        report = self._last_scan_report
        if report is None:
            if self._mixed_scanning:
                return t("library.scan.mixed_scanning")
            if self._mixed_scan_error is not None:
                return t("library.scan.mixed_failed", detail=self._mixed_scan_error)
            return ""
        if not report.roots:
            return t("library.scan.no_roots")
        parts = [t("library.scan.items", count=report.indexed_count)]
        if report.offline_count:
            parts.append(t("library.scan.offline", count=report.offline_count))
        if report.error_count:
            parts.append(t("library.scan.errors", count=report.error_count))
        if ctl.active:
            parts.append(
                t(
                    "library.scan.metadata_progress",
                    done=ctl.done,
                    total=ctl.total,
                )
            )
        elif ctl.summary_visible:
            summary_key = (
                "library.scan.metadata_stopped"
                if ctl.stop_reason in {"rate_limited", "blocked"}
                else "library.scan.metadata_done"
            )
            parts.append(
                t(
                    summary_key,
                    updated=ctl.updated,
                    failed=ctl.failed,
                )
            )
        if self._task_center.fingerprint_active:
            done, total = self._fingerprint_progress or (0, 0)
            parts.append(t("library.scan.fingerprints_progress", done=done, total=total))
        elif self._fingerprint_error is not None:
            parts.append(t("library.scan.fingerprints_failed"))
        elif self._last_fingerprint_report is not None and (
            self._last_fingerprint_report.succeeded or self._last_fingerprint_report.failed
        ):
            parts.append(
                t(
                    "library.scan.fingerprints_done",
                    succeeded=self._last_fingerprint_report.succeeded,
                    failed=self._last_fingerprint_report.failed,
                )
            )
        text_part = self._text_index_status_part()
        if text_part:
            parts.append(text_part)
        if self._mixed_scanning:
            parts.append(t("library.scan.mixed_scanning"))
        elif self._mixed_scan_error is not None:
            parts.append(t("library.scan.mixed_failed", detail=self._mixed_scan_error))
        if self._last_mixed_report is not None and self._last_mixed_report.changed:
            parts.append(
                t(
                    "library.scan.mixed_done",
                    created=self._last_mixed_report.created,
                    updated=self._last_mixed_report.updated,
                    removed=self._last_mixed_report.removed,
                )
            )
        return t("library.scan.prefix") + " / ".join(parts)

    def _sync_library_watcher(self, *, force: bool = False) -> None:
        if not hasattr(self, "_watcher"):
            return
        try:
            roots = self._library.list_roots()
        except Exception:
            logger.exception("Could not read library roots for the folder watcher")
            return
        paths = [root.resolved_root for root in roots if root.resolved_root is not None]
        self._watcher.set_enabled(self._settings.watch_folders, paths, force=force)

    def _start_scan(self) -> None:
        if self._scanning:
            self._pending_rescan = True
            return
        self._scanning = True
        self._scan_started_once = True
        self._pending_rescan = False
        self._scan_error = None
        if not self._metadata_ctl.active:
            self._metadata_ctl.clear_summary()
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if not self._task_center.start_scan(self._library):
            self._scanning = False
            self._update_scan_button()
            self._scan_status_label.setText(self._scan_status_text())
        self._start_mixed_scan()

    def _start_mixed_scan(self) -> None:
        if getattr(self, "_mixed_scanning", False):
            return
        self._mixed_scanning = True
        self._mixed_scan_error = None
        self._scan_status_label.setText(self._scan_status_text())

        def runner(ctx) -> object:
            return self._context.mixed.scan(is_cancelled=ctx.is_cancelled)

        if not self._task_center.start_job(
            JobSpec("scan:mixed", "mixed_scan", runner, group="heavy_disk", priority=25)
        ):
            self._mixed_scanning = False
            self._scan_status_label.setText(self._scan_status_text())

    def _on_background_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent):
            return
        if event.key == TEXT_INDEX_JOB_KEY:
            self._on_text_index_job_event(event)
            return
        if event.key != "scan:mixed":
            return
        if event.event == "finished":
            self._mixed_scanning = False
            self._last_mixed_report = event.result
            self._mixed_scan_error = None
            self._scan_status_label.setText(self._scan_status_text())
            # Mixed membership does not change whole-library media stats; only
            # refresh the mixed collection count instead of probing all roots.
            if self._category_counts is not None:
                self._category_counts[MIXED_VIEW] = len(
                    self._context.mixed.list_visible_collections()
                )
                self._apply_catalog_stats()
            else:
                self._stats_dirty = True
                self._apply_catalog_stats()
            if self._current_category == MIXED_VIEW:
                self._mixed_page.refresh(self._search_input.text())
            elif self._current_category == "images":
                self._image_page.refresh(self._search_input.text())
        elif event.event in ("failed", "cancelled"):
            self._mixed_scanning = False
            self._mixed_scan_error = (
                event.error if event.event == "failed" else self._t("library.scan.mixed_cancelled")
            )
            self._scan_status_label.setText(self._scan_status_text())

    def _on_scan_cancelled(self) -> None:
        self._scanning = False
        self._pending_rescan = False
        self._scan_error = None
        self._stats_dirty = True
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)

    def _on_scan_finished(self, report: object) -> None:
        if not isinstance(report, ScanReport):
            self._on_scan_failed("Unexpected scan result")
            return
        self._scanning = False
        self._last_scan_report = report
        self._scan_error = None
        self._stats_dirty = True
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        self._reload_items(preserve_selection=True)
        self._update_metadata_action_buttons()
        self._sync_library_watcher(force=True)
        if self._pending_rescan:
            self._pending_rescan = False
            self._start_scan()
            return
        self._maybe_start_auto_fingerprints()
        online_roots = any(result.status == "scanned" for result in report.roots)
        if self._text_index_pending_after_scan or online_roots:
            self._maybe_start_auto_text_index()

    def _on_scan_failed(self, message: str) -> None:
        self._scanning = False
        self._scan_error = message
        self._text_index_pending_after_scan = False
        self._text_index_pending_force = False
        self._stats_dirty = True
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if self._pending_rescan:
            self._pending_rescan = False
            self._start_scan()

    def _maybe_start_auto_fingerprints(self) -> None:
        """Start a background fingerprint refresh after catalog data changed."""
        if not self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            return
        if not self._task_center.start_fingerprints(self._fingerprints):
            # Usually another fingerprint job is still running; retry once it ends.
            self._auto_fingerprint_rerun = True
            return
        self._auto_fingerprint_rerun = False

    def _on_fingerprints_started(self) -> None:
        self._fingerprint_progress = (0, 0)
        self._fingerprint_error = None
        self._last_fingerprint_report = None
        self._scan_status_label.setText(self._scan_status_text())

    def _on_fingerprints_progress(self, done: int, total: int) -> None:
        self._fingerprint_progress = (int(done), int(total))
        self._scan_status_label.setText(self._scan_status_text())

    def _on_fingerprints_finished(self, report: object) -> None:
        self._fingerprint_progress = None
        if isinstance(report, FingerprintRefreshReport):
            self._last_fingerprint_report = report
            self._fingerprint_error = None
        else:
            self._last_fingerprint_report = None
            self._fingerprint_error = "Unexpected fingerprint result"
            logger.warning("Unexpected automatic fingerprint refresh result: %r", report)
        self._scan_status_label.setText(self._scan_status_text())
        if self._auto_fingerprint_rerun and self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            self._maybe_start_auto_fingerprints()

    def _on_fingerprints_cancelled(self) -> None:
        self._fingerprint_progress = None
        self._fingerprint_error = None
        self._last_fingerprint_report = None
        self._auto_fingerprint_rerun = False
        self._scan_status_label.setText(self._scan_status_text())

    def _on_fingerprints_failed(self, message: str) -> None:
        self._fingerprint_progress = None
        self._fingerprint_error = message or "Fingerprint refresh failed"
        self._last_fingerprint_report = None
        logger.warning("Automatic fingerprint refresh failed: %s", message)
        self._scan_status_label.setText(self._scan_status_text())
        if self._auto_fingerprint_rerun and self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            self._maybe_start_auto_fingerprints()
