"""Online metadata fetch/sync actions and their progress handlers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QMessageBox,
)

from ..metadata import (
    DlsiteSyncReport,
)
from .main_window_base import MainWindowMixinBase

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class MetadataSyncMixin(MainWindowMixinBase):
    """Online metadata fetch/sync actions and their progress handlers."""

    def _update_metadata_action_buttons(self) -> None:
        if not hasattr(self, "_fetch_new_metadata_button"):
            return
        sync = self._dlsite_sync
        ctl = self._metadata_ctl
        show_actions = self._is_library_view() and not self._is_empty_state_showing()
        self._metadata_actions_bar.setVisible(show_actions)
        self._batch_metadata_button.setVisible(show_actions)
        self._metadata_health_button.setVisible(show_actions)
        self._batch_metadata_button.setText(self._t("metadata.batch.button"))
        self._batch_metadata_button.setToolTip(self._t("metadata.batch.button_tooltip"))
        self._metadata_health_button.setText(self._t("health.button"))
        self._metadata_health_button.setToolTip(self._t("health.button_tooltip"))
        if not show_actions:
            self._fetch_new_metadata_button.hide()
            self._fetch_all_metadata_button.hide()
            self._retry_failed_metadata_button.hide()
            self._update_refetch_button()
            return
        if sync is None or not self._dlsite_online_enabled():
            # "Sync is not configured" and "the user switched DLsite online
            # fetching off" share the same quiet state; local RJ recognition
            # lives in the metadata dialog and is deliberately unaffected.
            self._fetch_new_metadata_button.hide()
            self._fetch_all_metadata_button.hide()
            self._retry_failed_metadata_button.hide()
            self._update_refetch_button()
            return
        try:
            new_count = len(ctl.new_targets())
            all_count = len(ctl.all_targets())
            pending_count = ctl.pending_count()
        except Exception:
            logger.exception("Could not count DLsite metadata targets")
            new_count = all_count = pending_count = 0
        t = self._t
        active = ctl.active
        self._fetch_new_metadata_button.setText(t("metadata.fetch.new_button", count=new_count))
        self._fetch_new_metadata_button.setToolTip(t("metadata.fetch.new_tooltip"))
        self._fetch_new_metadata_button.setEnabled(not active and new_count > 0)
        self._fetch_all_metadata_button.setText(t("metadata.fetch.all_button", count=all_count))
        self._fetch_all_metadata_button.setToolTip(t("metadata.fetch.all_tooltip"))
        self._fetch_all_metadata_button.setEnabled(not active and all_count > 0)
        self._fetch_new_metadata_button.show()
        self._fetch_all_metadata_button.show()
        self._retry_failed_metadata_button.setText(
            t("metadata.retry.pending_button", count=pending_count)
        )
        self._retry_failed_metadata_button.setToolTip(t("metadata.retry.pending_tooltip"))
        self._retry_failed_metadata_button.setEnabled(not active and pending_count > 0)
        self._retry_failed_metadata_button.setVisible(pending_count > 0)
        self._update_refetch_button()

    def _update_refetch_button(self) -> None:
        if not hasattr(self, "_refetch_metadata_button"):
            return
        item = self._current_item
        sync = self._dlsite_sync
        ctl = self._metadata_ctl
        eligible = False
        if (
            item is not None
            and sync is not None
            and self._dlsite_online_enabled()
            and self._is_library_view()
        ):
            try:
                eligible = ctl.target_for_item(item.id) is not None
            except Exception:
                logger.exception("Could not check DLsite refetch eligibility")
        self._refetch_metadata_button.setVisible(eligible)
        self._refetch_metadata_button.setEnabled(eligible and not ctl.active)
        if eligible:
            self._refetch_metadata_button.setText(self._t("metadata.refetch.button"))
            self._refetch_metadata_button.setToolTip(self._t("metadata.refetch.tooltip"))

    def _fetch_new_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        ctl.start_new()

    def _fetch_all_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        try:
            targets = ctl.all_targets()
        except Exception:
            logger.exception("Could not determine full DLsite metadata targets")
            return
        if not targets:
            return
        answer = QMessageBox.question(
            self,
            self._t("metadata.fetch.all_confirm_title"),
            self._t("metadata.fetch.all_confirm", count=len(targets)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        ctl.start(targets)

    def _refetch_current_metadata(self) -> None:
        ctl = self._metadata_ctl
        item = self._current_item
        if not self._dlsite_online_enabled() or ctl.sync is None or item is None or ctl.active:
            return
        try:
            target = ctl.target_for_item(item.id)
        except Exception:
            logger.exception("Could not prepare DLsite refetch")
            return
        if target is not None:
            ctl.start([target])

    def _retry_failed_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        try:
            ctl.retry_pending()
        except Exception:
            logger.exception("Could not retry pending DLsite metadata tasks")

    def _update_metadata_progress_label(self) -> None:
        if not hasattr(self, "_metadata_progress_label"):
            return
        ctl = self._metadata_ctl
        if ctl.current_rj:
            text = self._t(
                "metadata.fetch.progress_label",
                rj=ctl.current_rj,
                done=ctl.done,
                total=ctl.total,
            )
        else:
            text = self._t("metadata.fetch.progress_start", total=ctl.total)
        self._metadata_progress_label.setText(text)

    def _on_metadata_progress_changed(self) -> None:
        if not hasattr(self, "_metadata_progress"):
            return
        ctl = self._metadata_ctl
        self._metadata_progress.setRange(0, max(1, ctl.total))
        self._metadata_progress.setValue(ctl.done)
        self._update_metadata_progress_label()
        if hasattr(self, "_scan_status_label"):
            self._scan_status_label.setText(self._scan_status_text())

    def _on_metadata_state_changed(self) -> None:
        ctl = self._metadata_ctl
        if ctl.active:
            self._metadata_progress.setRange(0, max(1, ctl.total))
            self._metadata_progress.setValue(ctl.done)
            self._update_metadata_progress_label()
            self._metadata_progress_panel.show()
        else:
            self._metadata_progress_panel.hide()
        self._update_metadata_action_buttons()
        self._scan_status_label.setText(self._scan_status_text())

    def _on_metadata_item_updated(self, item_id: int) -> None:
        logger.info("DLsite metadata updated; refreshing item %s", item_id)
        self._reload_items(preserve_selection=True)

    def _on_metadata_sync_finished(self, report: object) -> None:
        self._metadata_progress_panel.hide()
        if isinstance(report, DlsiteSyncReport):
            for failure in report.failed:
                logger.warning(
                    "DLsite metadata failed: item=%s code=%s message=%s",
                    failure.item_id,
                    failure.code,
                    failure.message,
                )
            if report.updated:
                self._reload_items(preserve_selection=True)
        else:
            logger.warning("Unexpected DLsite metadata sync result: %r", report)
        self._update_metadata_action_buttons()
        self._scan_status_label.setText(self._scan_status_text())
