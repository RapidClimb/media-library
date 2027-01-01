"""Library scanning, watcher sync and automatic fingerprint job handlers."""

from __future__ import annotations

import logging

from ..fingerprint_index import FingerprintRefreshReport
from ..library import ScanReport
from ..tasks.jobs import JobEvent, JobSpec
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    MIXED_VIEW,
)
from .main_window_fulltext import TEXT_INDEX_JOB_KEY

logger = logging.getLogger(__name__)


class ScanMixin(MainWindowMixinBase):
    """Adapter between scan widgets/tasks and :class:`ScanController`."""

    # Legacy attributes stay available to existing callers and tests while the
    # state machine lives in ScanController (B4).
    @property
    def _scanning(self) -> bool:
        return self._scan_ctl.scanning

    @_scanning.setter
    def _scanning(self, value: bool) -> None:
        self._scan_ctl.scanning = bool(value)

    @property
    def _scan_error(self) -> str | None:
        return self._scan_ctl.scan_error

    @_scan_error.setter
    def _scan_error(self, value: str | None) -> None:
        self._scan_ctl.scan_error = value

    @property
    def _pending_rescan(self) -> bool:
        return self._scan_ctl.pending_rescan

    @_pending_rescan.setter
    def _pending_rescan(self, value: bool) -> None:
        self._scan_ctl.pending_rescan = bool(value)

    @property
    def _scan_started_once(self) -> bool:
        return self._scan_ctl.scan_started_once

    @_scan_started_once.setter
    def _scan_started_once(self, value: bool) -> None:
        self._scan_ctl.scan_started_once = bool(value)

    @property
    def _last_scan_report(self) -> object | None:
        return self._scan_ctl.last_scan_report

    @_last_scan_report.setter
    def _last_scan_report(self, value: object | None) -> None:
        self._scan_ctl.last_scan_report = value

    @property
    def _mixed_scanning(self) -> bool:
        return self._scan_ctl.mixed_scanning

    @_mixed_scanning.setter
    def _mixed_scanning(self, value: bool) -> None:
        self._scan_ctl.mixed_scanning = bool(value)

    @property
    def _mixed_scan_error(self) -> str | None:
        return self._scan_ctl.mixed_scan_error

    @_mixed_scan_error.setter
    def _mixed_scan_error(self, value: str | None) -> None:
        self._scan_ctl.mixed_scan_error = value

    @property
    def _last_mixed_report(self) -> object | None:
        return self._scan_ctl.last_mixed_report

    @_last_mixed_report.setter
    def _last_mixed_report(self, value: object | None) -> None:
        self._scan_ctl.last_mixed_report = value

    @property
    def _fingerprint_progress(self) -> tuple[int, int] | None:
        return self._scan_ctl.fingerprint_progress

    @_fingerprint_progress.setter
    def _fingerprint_progress(self, value: tuple[int, int] | None) -> None:
        self._scan_ctl.fingerprint_progress = value

    @property
    def _fingerprint_error(self) -> str | None:
        return self._scan_ctl.fingerprint_error

    @_fingerprint_error.setter
    def _fingerprint_error(self, value: str | None) -> None:
        self._scan_ctl.fingerprint_error = value

    @property
    def _last_fingerprint_report(self) -> object | None:
        return self._scan_ctl.last_fingerprint_report

    @_last_fingerprint_report.setter
    def _last_fingerprint_report(self, value: object | None) -> None:
        self._scan_ctl.last_fingerprint_report = value

    @property
    def _auto_fingerprint_rerun(self) -> bool:
        return self._scan_ctl.auto_fingerprint_rerun

    @_auto_fingerprint_rerun.setter
    def _auto_fingerprint_rerun(self, value: bool) -> None:
        self._scan_ctl.auto_fingerprint_rerun = bool(value)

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
        self._refresh_tool_action_states()

    def _scan_status_text(self) -> str:
        """Single-line running / error status only; steady state stays silent.

        Completed recaps are gone on purpose: the grid header must not carry a
        permanent log line. Running tasks keep a visible line (and the activity
        panel keeps cancel / retry / log), failures keep their sanitized text.
        """
        t = self._t
        ctl = self._metadata_ctl
        parts: list[str] = []
        if self._scanning:
            parts.append(t("library.scan.scanning"))
        elif self._scan_error is not None:
            parts.append(t("library.scan.failed", detail=self._scan_error))
        if self._mixed_scanning:
            parts.append(t("library.scan.mixed_scanning"))
        elif self._mixed_scan_error is not None:
            parts.append(t("library.scan.mixed_failed", detail=self._mixed_scan_error))
        if ctl.active:
            parts.append(t("library.scan.metadata_progress", done=ctl.done, total=ctl.total))
        if self._task_center.fingerprint_active:
            done, total = self._fingerprint_progress or (0, 0)
            parts.append(t("library.scan.fingerprints_progress", done=done, total=total))
        elif self._fingerprint_error is not None:
            parts.append(t("library.scan.fingerprints_failed"))
        text_part = self._text_index_status_part()
        if text_part:
            parts.append(text_part)
        if not parts:
            return ""
        return t("library.scan.prefix") + " / ".join(parts)

    def _set_scan_status_text(self, text: str) -> None:
        if not hasattr(self, "_scan_status_label"):
            return
        self._scan_status_label.setText(text)
        self._scan_status_label.setToolTip(text)
        self._scan_status_label.setVisible(bool(text) and not self._is_empty_state_showing())

    def _update_scan_status_label(self) -> None:
        self._set_scan_status_text(self._scan_status_text())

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

    def enter_restore_maintenance(self, timeout_ms: int = 10000) -> bool:
        """Quiesce background writers before a destructive restore starts."""
        if not self._task_center.begin_maintenance(timeout_ms):
            return False
        self._cancel_catalog_query()
        if hasattr(self, "_watcher"):
            self._watcher.set_enabled(False, [], force=True)
        self._game_timer.stop()
        return True

    @property
    def restore_maintenance_active(self) -> bool:
        return self._task_center.maintenance_active

    def leave_restore_maintenance(self) -> None:
        """Resume background writers when a restore failed before committing."""
        self._task_center.end_maintenance()
        self._sync_library_watcher(force=True)
        if self._active_games and not self._game_timer.isActive():
            self._game_timer.start()

    def _start_scan(self) -> None:
        if not self._scan_ctl.request_scan():
            return
        self._update_scan_button()
        self._update_scan_status_label()
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if not self._task_center.start_scan(self._library):
            self._scan_ctl.scan_start_failed()
            self._update_scan_button()
            self._update_scan_status_label()
        self._start_mixed_scan()

    def _start_mixed_scan(self) -> None:
        if not self._scan_ctl.begin_mixed_scan():
            return
        self._update_scan_status_label()

        def runner(ctx) -> object:
            return self._context.mixed.scan(is_cancelled=ctx.is_cancelled)

        if not self._task_center.start_job(
            JobSpec("scan:mixed", "mixed_scan", runner, group="heavy_disk", priority=25)
        ):
            self._scan_ctl.mixed_scan_start_failed()
            self._update_scan_status_label()

    def _on_background_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent):
            return
        if self._on_unavailable_probe_event(event):
            return
        if event.key == TEXT_INDEX_JOB_KEY:
            self._on_text_index_job_event(event)
            return
        if event.key != "scan:mixed":
            return
        if event.event == "finished":
            self._scan_ctl.finish_mixed_scan(event.result)
            self._update_scan_status_label()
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
            message = (
                (event.error or "")
                if event.event == "failed"
                else self._t("library.scan.mixed_cancelled")
            )
            self._scan_ctl.fail_mixed_scan(message)
            self._update_scan_status_label()

    def _on_scan_cancelled(self) -> None:
        self._scan_ctl.cancel_scan()
        self._stats_dirty = True
        self._update_scan_button()
        self._update_scan_status_label()
        if self._current_item is None:
            self._reload_items(preserve_selection=True)

    def _on_scan_finished(self, report: object) -> None:
        if not isinstance(report, ScanReport):
            self._on_scan_failed("Unexpected scan result")
            return
        restart_pending = self._scan_ctl.finish_scan(report)
        self._stats_dirty = True
        self._update_scan_button()
        self._update_scan_status_label()
        self._reload_items(preserve_selection=True)
        self._update_metadata_action_buttons()
        self._sync_library_watcher(force=True)
        if restart_pending:
            self._start_scan()
            return
        self._maybe_start_auto_fingerprints()
        online_roots = any(result.status == "scanned" for result in report.roots)
        if self._text_index_pending_after_scan or online_roots:
            self._maybe_start_auto_text_index()

    def _on_scan_failed(self, message: str) -> None:
        restart_pending = self._scan_ctl.fail_scan(message)
        self._text_index_pending_after_scan = False
        self._text_index_pending_force = False
        self._stats_dirty = True
        self._update_scan_button()
        self._update_scan_status_label()
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if restart_pending:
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
        self._scan_ctl.fingerprints_started()
        self._update_scan_status_label()

    def _on_fingerprints_progress(self, done: int, total: int) -> None:
        self._scan_ctl.fingerprints_progressed(done, total)
        self._update_scan_status_label()

    def _on_fingerprints_finished(self, report: object) -> None:
        valid = isinstance(report, FingerprintRefreshReport)
        self._scan_ctl.fingerprints_finished(report, valid=valid)
        if not valid:
            logger.warning("Unexpected automatic fingerprint refresh result: %r", report)
        self._update_scan_status_label()
        if self._auto_fingerprint_rerun and self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            self._maybe_start_auto_fingerprints()

    def _on_fingerprints_cancelled(self) -> None:
        self._scan_ctl.fingerprints_cancelled()
        self._update_scan_status_label()

    def _on_fingerprints_failed(self, message: str) -> None:
        self._scan_ctl.fingerprints_failed(message)
        logger.warning("Automatic fingerprint refresh failed: %s", message)
        self._update_scan_status_label()
        if self._auto_fingerprint_rerun and self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            self._maybe_start_auto_fingerprints()
