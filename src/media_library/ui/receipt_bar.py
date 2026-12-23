"""Transient command receipt overlay anchored over the library stack.

One receipt is shown at a time and replaced by the next command.  It reports
real success / skipped / failed counts, can expand grouped failure details and
offers an undo button only when the session undo token is still attached.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QLabel, QWidget

from ..undo import OperationReceipt
from .endfield_widgets import ChamferButton, ToneFrame
from .paint_kit import SPACE_SCALE as S
from .paint_kit import split_button_caret

_MARGIN_X = S["md"]
_MARGIN_Y = S["sm"]
_GAP_X = S["sm"]
_GAP_Y = S["sm"]
_ROW_HEIGHT = 38
_DETAILS_MIN_HEIGHT = 18


class ReceiptBar(ToneFrame):
    """Dismissible single-command receipt with optional undo / retry actions."""

    undo_requested = Signal()
    retry_requested = Signal()
    dismiss_requested = Signal()
    layout_changed = Signal()

    def __init__(self, t: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = t
        self._receipt: OperationReceipt | None = None
        self._details_expanded = False
        self._height = _MARGIN_Y * 2 + _ROW_HEIGHT
        self.setObjectName("receiptBar")
        self.setAccessibleName(t("receipt.bar_accessible"))

        self._action_label = QLabel(self)
        self._action_label.setObjectName("receiptAction")
        self._summary_label = QLabel(self)
        self._summary_label.setObjectName("receiptSummary")
        self._status_label = QLabel(self)
        self._status_label.setObjectName("receiptStatus")
        self._status_label.setWordWrap(True)
        self._status_label.hide()
        self._details_label = QLabel(self)
        self._details_label.setObjectName("receiptDetails")
        self._details_label.setWordWrap(True)
        self._details_label.hide()

        self._details_button = self._make_button("mini")
        self._details_button.clicked.connect(self._toggle_details)
        self._undo_button = self._make_button("primary")
        self._undo_button.clicked.connect(self.undo_requested.emit)
        self._retry_button = self._make_button("secondary")
        self._retry_button.clicked.connect(self.retry_requested.emit)
        self._close_button = self._make_button("mini")
        self._close_button.clicked.connect(self.dismiss_requested.emit)
        self._close_button.setText("×")
        self._close_button.setObjectName("mini")
        self._close_button.setAccessibleName(t("receipt.dismiss"))
        self._close_button.setToolTip(t("receipt.dismiss"))

        self._retranslate()
        self.hide()

    def _make_button(self, kind: str) -> ChamferButton:
        button = ChamferButton(self)
        button.setObjectName(kind)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.setDefault(False)
        return button

    # ------------------------------------------------------------------ content
    def receipt(self) -> OperationReceipt | None:
        return self._receipt

    def details_expanded(self) -> bool:
        return self._details_expanded

    def details_text(self) -> str:
        return self._details_label.text()

    def _retranslate(self) -> None:
        t = self._t
        self.setAccessibleName(t("receipt.bar_accessible"))
        # The caret "▾" in this copy is painted as a triangle on the button
        # (RV-8); tooltips and accessible names are plain text, so strip it.
        details_label = split_button_caret(t("receipt.details"))[0]
        self._details_button.setAccessibleName(details_label)
        self._details_button.setToolTip(details_label)
        self._undo_button.setText(t("receipt.undo"))
        self._undo_button.setAccessibleName(t("receipt.undo"))
        self._undo_button.setToolTip(t("receipt.undo_tooltip"))
        self._retry_button.setText(t("receipt.retry"))
        self._retry_button.setAccessibleName(t("receipt.retry"))
        self._retry_button.setToolTip(t("receipt.retry_tooltip"))
        self._close_button.setAccessibleName(t("receipt.dismiss"))
        self._close_button.setToolTip(t("receipt.dismiss"))
        self._update_details_button()

    def _update_details_button(self) -> None:
        t = self._t
        if self._details_expanded:
            self._details_button.setText(t("receipt.details_hide"))
        else:
            self._details_button.setText(t("receipt.details"))
        self._details_button.setAccessibleName(split_button_caret(self._details_button.text())[0])

    def set_receipt(self, receipt: OperationReceipt, t: Callable[..., str] | None = None) -> None:
        if t is not None:
            self._t = t
        self._receipt = receipt
        self._details_expanded = False
        translate = self._t
        action_text = translate(f"receipt.action.{receipt.action}", **dict(receipt.args))
        self._action_label.setText(action_text)
        self._summary_label.setText(
            translate(
                "receipt.summary",
                success=receipt.success,
                skipped=receipt.skipped,
                failed=receipt.failed,
            )
        )
        has_details = receipt.failed > 0 or bool(receipt.failures) or receipt.skipped > 0
        lines: list[str] = []
        if receipt.skipped > 0:
            lines.append(translate("receipt.details.skipped", count=receipt.skipped))
        for reason_key, count in receipt.failures:
            lines.append(f"{translate(reason_key)} × {count}")
        if receipt.failed > 0 and not receipt.failures:
            lines.append(translate("receipt.details.failed", count=receipt.failed))
        self._details_label.setText("\n".join(lines))
        self._details_label.setVisible(False)
        self._details_button.setVisible(has_details)
        self._undo_button.setVisible(receipt.undoable)
        self._undo_button.setEnabled(receipt.undoable)
        self._retry_button.setVisible(receipt.retryable)
        self._status_label.clear()
        self._status_label.hide()
        self._retranslate()
        self._relayout()
        self.setAccessibleName(f"{action_text} {self._summary_label.text()}")
        self.layout_changed.emit()

    def show_error(self, message: str) -> None:
        self._status_label.setText(message)
        self._status_label.show()
        self._undo_button.setEnabled(False)
        self._undo_button.setToolTip(message)
        self._relayout()
        self.layout_changed.emit()

    def _toggle_details(self) -> None:
        if self._receipt is None:
            return
        self._details_expanded = not self._details_expanded
        self._details_label.setVisible(self._details_expanded)
        self._update_details_button()
        self._relayout()
        self.layout_changed.emit()

    # ------------------------------------------------------------------ geometry
    def _details_height(self, available: int) -> int:
        if self._details_label.isHidden():
            return 0
        needed = self._details_label.heightForWidth(max(1, available))
        if needed <= 0:
            needed = self._details_label.sizeHint().height()
        return max(_DETAILS_MIN_HEIGHT, needed)

    def height_for_width(self, width: int) -> int:
        available = max(1, int(width) - 2 * _MARGIN_X)
        total = _MARGIN_Y * 2 + _ROW_HEIGHT
        details_height = self._details_height(available)
        if details_height:
            total += _GAP_Y + details_height
        if not self._status_label.isHidden():
            status_height = self._status_label.heightForWidth(available)
            if status_height <= 0:
                status_height = self._status_label.sizeHint().height()
            total += _GAP_Y + max(_DETAILS_MIN_HEIGHT, status_height)
        return total

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        width = self.width()
        if width <= 0:
            width = max(320, self.sizeHint().width())
        height = self.height_for_width(width)
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)
        self._height = height
        available = max(1, width - 2 * _MARGIN_X)
        right = width - _MARGIN_X
        y = _MARGIN_Y

        # Right-side action cluster is laid out from the right edge inwards.
        for widget in (
            self._close_button,
            self._retry_button,
            self._undo_button,
            self._details_button,
        ):
            if widget.isHidden():
                continue
            button_width = max(
                widget.sizeHint().width(), 28 if widget is self._close_button else 64
            )
            button_width = min(button_width, max(28, available // 2))
            widget.setGeometry(right - button_width, y + (_ROW_HEIGHT - 28) // 2, button_width, 28)
            right -= button_width + _GAP_X

        left = _MARGIN_X
        action_width = min(
            max(self._action_label.sizeHint().width(), 48),
            max(48, min(available // 2, right - left)),
        )
        self._action_label.setGeometry(left, y, action_width, _ROW_HEIGHT)
        left += action_width + _GAP_X
        summary_width = max(0, right - left - _GAP_X)
        if summary_width > 0:
            self._summary_label.setGeometry(left, y, summary_width, _ROW_HEIGHT)
            self._summary_label.setVisible(True)
        else:
            self._summary_label.setVisible(False)

        cursor_y = y + _ROW_HEIGHT + _GAP_Y
        details_height = self._details_height(available)
        if details_height:
            self._details_label.setGeometry(_MARGIN_X, cursor_y, available, details_height)
            cursor_y += details_height + _GAP_Y
        if not self._status_label.isHidden():
            status_height = self._status_label.heightForWidth(available)
            if status_height <= 0:
                status_height = self._status_label.sizeHint().height()
            status_height = max(_DETAILS_MIN_HEIGHT, status_height)
            self._status_label.setGeometry(_MARGIN_X, cursor_y, available, status_height)
