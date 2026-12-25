"""First-run onboarding and scan-receipt wiring for the main window (N-17)."""

from __future__ import annotations

from ..activity import STATUS_FAILED, STATUS_SUCCEEDED, ActivityRecord
from ..inbox import INBOX_CATEGORY
from ..onboarding import (
    OnboardingStore,
    ScanReceipt,
    build_scan_receipt,
    needs_first_run_wizard,
)
from .first_run_wizard import FirstRunWizardDialog
from .main_window_base import MainWindowMixinBase


class OnboardingMixin(MainWindowMixinBase):
    """Shows the first-run wizard once and turns finished scans into receipts."""

    def _init_onboarding(self) -> None:
        self._onboarding_store = OnboardingStore(self._paths.data_dir / "onboarding.json")
        self._first_run_wizard: FirstRunWizardDialog | None = None
        self._wizard_waiting_for_scan = False
        self._last_scan_receipt: ScanReceipt | None = None
        self._suppress_onboarding_persist = False
        bar = getattr(self, "_scan_receipt_bar", None)
        if bar is not None:
            bar.activity_requested.connect(self._open_activity_panel)
            bar.inbox_requested.connect(self._open_inbox_from_scan_receipt)
            bar.dismiss_requested.connect(self._dismiss_scan_receipt)

    # ------------------------------------------------------------------ first-run wizard
    def _maybe_show_first_run_wizard(self) -> None:
        if self._first_run_wizard is not None:
            return
        state = self._onboarding_store.load()
        roots = self._library.list_roots()
        has_items = self._library.catalog_stats().total > 0
        if not needs_first_run_wizard(state, roots=roots, has_items=has_items):
            return
        wizard = FirstRunWizardDialog(self._library, self._t, None)
        wizard.scan_requested.connect(self._on_wizard_scan_requested)
        wizard.activity_requested.connect(self._open_activity_panel)
        wizard.inbox_requested.connect(self._open_inbox_from_wizard)
        wizard.finished.connect(self._on_wizard_finished)
        self._first_run_wizard = wizard
        geometry = wizard.frameGeometry()
        geometry.moveCenter(self.frameGeometry().center())
        wizard.move(geometry.topLeft())
        wizard.show()

    def _on_wizard_scan_requested(self) -> None:
        self._wizard_waiting_for_scan = True
        self._start_scan()

    def _on_wizard_finished(self, _result: int = 0) -> None:
        wizard = self._first_run_wizard
        if wizard is None:
            return
        self._first_run_wizard = None
        self._wizard_waiting_for_scan = False
        outcome = wizard.outcome
        wizard.deleteLater()
        if self._suppress_onboarding_persist:
            self._suppress_onboarding_persist = False
            return
        self._onboarding_store.mark_completed(skipped=outcome != "completed")

    def _close_onboarding_wizard(self) -> None:
        wizard = self._first_run_wizard
        if wizard is None:
            return
        self._suppress_onboarding_persist = True
        self._wizard_waiting_for_scan = False
        wizard.close()
        if self._first_run_wizard is not None:
            self._first_run_wizard = None
            self._suppress_onboarding_persist = False
            wizard.deleteLater()

    def _open_inbox_from_wizard(self) -> None:
        self._open_inbox_workspace()

    def _open_inbox_from_scan_receipt(self) -> None:
        self._dismiss_scan_receipt()
        self._open_inbox_workspace()

    def _open_inbox_workspace(self) -> None:
        button = self._nav_buttons.get(INBOX_CATEGORY)
        if button is not None:
            button.click()

    # ------------------------------------------------------------------ scan receipts
    def _handle_scan_activity_finished(self, record: object) -> None:
        if not isinstance(record, ActivityRecord) or record.kind != "scan":
            return
        if record.status not in (STATUS_SUCCEEDED, STATUS_FAILED):
            return
        if self._scanning:
            # A queued rescan is already running; only its final receipt matters.
            return
        report = self._last_scan_report if record.status == STATUS_SUCCEEDED else None
        receipt = build_scan_receipt(record, report)
        wizard = self._first_run_wizard
        if wizard is not None and self._wizard_waiting_for_scan:
            self._wizard_waiting_for_scan = False
            wizard.set_scan_receipt(receipt)
            return
        if wizard is not None and wizard.isVisible():
            return
        self._show_scan_receipt(receipt)

    def _show_scan_receipt(self, receipt: ScanReceipt) -> None:
        bar = getattr(self, "_scan_receipt_bar", None)
        if bar is None:
            return
        self._last_scan_receipt = receipt
        bar.set_receipt(receipt, self._t)
        bar.show()
        self._position_scan_receipt_bar()
        bar.raise_()

    def _dismiss_scan_receipt(self) -> None:
        bar = getattr(self, "_scan_receipt_bar", None)
        if bar is not None:
            bar.hide()
        self._last_scan_receipt = None

    def _position_scan_receipt_bar(self) -> None:
        """Anchor the scan receipt over the bottom edge, like other overlays."""
        bar = getattr(self, "_scan_receipt_bar", None)
        stack = getattr(self, "_stack", None)
        if bar is None or stack is None or bar.isHidden():
            return
        margin = 12
        width = max(280, stack.width() - 2 * margin)
        height = max(bar.height_for_width(width), 48)
        bottom = stack.height() - margin
        current = stack.currentWidget()
        table_view = getattr(self, "_table_view", None)
        if table_view is not None and current is table_view:
            scrollbar = table_view.horizontalScrollBar()
            if scrollbar.isVisible():
                bottom -= scrollbar.height()
        for other_name in ("_selection_bar", "_tag_drop_bar", "_receipt_bar"):
            other = getattr(self, other_name, None)
            if other is not None and other.isVisible() and other.height() > 0:
                bottom = min(bottom, other.geometry().top() - 8)
        bar.setGeometry(margin, max(0, bottom - height), width, height)
        bar.raise_()


__all__ = ["OnboardingMixin"]
