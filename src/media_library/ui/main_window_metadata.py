"""Online metadata fetch/sync actions and their progress handlers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QMessageBox,
    QWidget,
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
        """Refresh item-level refetch and selection-bar metadata eligibility.

        The DLsite sync buttons live in the metadata health dialog and bind to
        the controller signals there, so no chrome buttons are toggled here.
        """
        self._update_refetch_button()
        self._update_selection_bar()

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
        self._detail_tool_row.refresh()

    def _fetch_new_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        ctl.start_new()

    def _fetch_all_metadata(self, parent: QWidget | None = None) -> None:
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
            parent if parent is not None else self,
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
        self._update_scan_status_label()

    def _on_metadata_state_changed(self) -> None:
        ctl = self._metadata_ctl
        if ctl.active:
            self._metadata_progress.setRange(0, max(1, ctl.total))
            self._metadata_progress.setValue(ctl.done)
            self._update_metadata_progress_label()
            self._metadata_strip.show()
        else:
            self._metadata_strip.hide()
        self._update_metadata_action_buttons()
        self._update_scan_status_label()

    def _on_metadata_item_updated(self, item_id: int) -> None:
        logger.info("DLsite metadata updated; refreshing item %s", item_id)
        self._reload_items(preserve_selection=True)

    def _on_metadata_sync_finished(self, report: object) -> None:
        self._metadata_strip.hide()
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
        self._update_scan_status_label()
