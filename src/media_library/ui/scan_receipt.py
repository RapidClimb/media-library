"""Dismissible scan-result receipt shared by the wizard and main window (N-17)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..activity import STATUS_FAILED
from ..onboarding import ScanReceipt
from .endfield_widgets import ChamferButton, ToneFrame
from .paint_kit import SPACE_SCALE as S


def _format_duration(t: Callable[..., str], seconds: float) -> str:
    total = max(0, int(round(max(0.0, float(seconds)))))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return t("activity.duration.hours", hours=hours, minutes=minutes)
    if minutes:
        return t("activity.duration.minutes", minutes=minutes, seconds=secs)
    return t("activity.duration.seconds", seconds=secs)


def receipt_title_key(receipt: ScanReceipt) -> str:
    if receipt.status == STATUS_FAILED:
        return "onboarding.receipt.title_failed"
    if receipt.failed > 0:
        return "onboarding.receipt.title_partial"
    return "onboarding.receipt.title"


def receipt_summary_text(t: Callable[..., str], receipt: ScanReceipt) -> str:
    counts = t(
        "onboarding.receipt.counts",
        added=receipt.added,
        updated=receipt.updated,
        skipped=receipt.skipped,
        failed=receipt.failed,
    )
    duration = _format_duration(t, receipt.elapsed_seconds)
    return t("onboarding.receipt.summary", counts=counts, duration=duration)


def receipt_reason_text(t: Callable[..., str], receipt: ScanReceipt) -> str:
    if not receipt.reason_keys:
        return ""
    reasons = "；".join(t(key) for key in receipt.reason_keys)
    return t("onboarding.receipt.reason", reasons=reasons)


def _wrapped_height(label: QLabel, width: int) -> int:
    rect = QFontMetrics(label.font()).boundingRect(
        QRect(0, 0, max(1, width), 1_000_000),
        Qt.TextFlag.TextWordWrap,
        label.text() or " ",
    )
    return max(label.fontMetrics().lineSpacing(), rect.height())


class ScanReceiptBar(ToneFrame):
    """Compact, dismissible receipt for the latest finished scan."""

    activity_requested = Signal()
    inbox_requested = Signal()
    dismiss_requested = Signal()

    def __init__(self, t: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = t
        self._receipt: ScanReceipt | None = None
        self.setObjectName("scanReceiptBar")
        layout = QVBoxLayout(self)
        self._content_layout = layout
        layout.setContentsMargins(S["lg"], S["sm"], S["md"], S["sm"])
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(S["sm"])
        self.title_label = QLabel(self)
        self.title_label.setObjectName("receiptSummary")
        top.addWidget(self.title_label)
        top.addStretch(1)

        self.activity_button = self._button("miniButton")
        self.activity_button.clicked.connect(self.activity_requested.emit)
        self.inbox_button = self._button("miniButton")
        self.inbox_button.clicked.connect(self.inbox_requested.emit)
        self.close_button = self._button("miniButton")
        self.close_button.clicked.connect(self.dismiss_requested.emit)
        top.addWidget(self.close_button)
        layout.addLayout(top)

        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("receiptDetails")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.error_label = QLabel(self)
        self.error_label.setObjectName("receiptDetails")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        actions = QHBoxLayout()
        actions.setSpacing(S["sm"])
        actions.addWidget(self.activity_button)
        actions.addWidget(self.inbox_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.hide()
        self.retranslate(t)

    def _button(self, object_name: str) -> ChamferButton:
        button = ChamferButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        return button

    def summary_text(self) -> str:
        return self.summary_label.text()

    def height_for_width(self, width: int) -> int:
        """Overlay height for a stack-width budget, including wrapped rows."""
        margins = self._content_layout.contentsMargins()
        inner = max(1, int(width) - margins.left() - margins.right())
        top_height = max(
            self.title_label.sizeHint().height(), self.close_button.sizeHint().height()
        )
        action_height = max(
            self.activity_button.sizeHint().height(), self.inbox_button.sizeHint().height()
        )
        total = margins.top() + margins.bottom() + top_height + action_height
        gap = max(4, self._content_layout.spacing())
        total += gap * 2 + _wrapped_height(self.summary_label, inner)
        if not self.error_label.isHidden():
            total += gap + _wrapped_height(self.error_label, inner)
        return max(48, total)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        height = self.height_for_width(self.width())
        if height != self.height():
            self.setFixedHeight(height)

    # ------------------------------------------------------------------ content
    @property
    def receipt(self) -> ScanReceipt | None:
        return self._receipt

    def set_receipt(self, receipt: ScanReceipt, t: Callable[..., str] | None = None) -> None:
        if t is not None:
            self._t = t
        self._receipt = receipt
        self.retranslate(self._t)

    def clear(self) -> None:
        self._receipt = None
        self.hide()

    def retranslate(self, t: Callable[..., str] | None = None) -> None:
        if t is not None:
            self._t = t
        self.activity_button.setText(self._t("onboarding.receipt.actions.activity"))
        self.activity_button.setAccessibleName(self.activity_button.text())
        self.inbox_button.setText(self._t("onboarding.receipt.actions.inbox"))
        self.inbox_button.setAccessibleName(self.inbox_button.text())
        self.close_button.setText(self._t("onboarding.receipt.actions.dismiss"))
        self.close_button.setAccessibleName(self.close_button.text())
        self.close_button.setToolTip(self.close_button.text())
        if self._receipt is None:
            return
        self.title_label.setText(self._t(receipt_title_key(self._receipt)))
        self.summary_label.setText(receipt_summary_text(self._t, self._receipt))
        reason = receipt_reason_text(self._t, self._receipt)
        self.error_label.setText(reason)
        self.error_label.setVisible(bool(reason))
        self.updateGeometry()


__all__ = [
    "ScanReceiptBar",
    "receipt_reason_text",
    "receipt_summary_text",
    "receipt_title_key",
]
