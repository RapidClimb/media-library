"""Bottom-anchored selection action bar for the library grid.

The bar floats over the lower edge of the library stack and appears only while
items are selected, so the grid geometry never reflows when the selection
changes. Actions flow onto additional rows when the grid column narrows (for
example while the detail dossier is open); the window asks the bar for the
height required at the current width before positioning it.

The bar owns no business logic: buttons emit signals and the window updates the
labels, enabled states and disabled explanations.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QLabel, QWidget

from .endfield_widgets import ChamferButton, ToneFrame
from .paint_kit import SPACE_SCALE as S
from .paint_kit import text_width

_MARGIN_X = S["md"]
_MARGIN_Y = S["sm"]
_GAP_X = S["sm"]
_GAP_Y = S["sm"]
_ROW_HEIGHT = 38
_COUNT_MIN_WIDTH = 72


class SelectionActionBar(ToneFrame):
    """Anchored selection summary plus the batch actions available for it."""

    tags_requested = Signal()
    collections_requested = Signal()
    metadata_requested = Signal()
    complete_requested = Signal()
    clear_requested = Signal()

    def __init__(self, t: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = t
        self.setObjectName("selectionBar")
        self.setAccessibleName(t("selection.bar_accessible"))
        self.count_label = QLabel(self)
        self.count_label.setObjectName("selectionCount")
        self.count_label.setMinimumWidth(0)
        # RV-11: the selection bar is contextual; 标签… is its most frequent
        # batch action but stays secondary so the screen keeps a single
        # primary emphasis (the detail play / read action).
        self.tags_button = self._button("secondaryButton", self.tags_requested)
        self.collections_button = self._button("secondaryButton", self.collections_requested)
        self.metadata_button = self._button("secondaryButton", self.metadata_requested)
        self.complete_button = self._button("secondaryButton", self.complete_requested)
        self.clear_button = self._button("secondaryButton", self.clear_requested)
        self._height = _MARGIN_Y * 2 + _ROW_HEIGHT
        self._state: dict[str, Any] = {
            "count": 0,
            "tags_enabled": False,
            "tags_reason": "",
            "collections_enabled": False,
            "collections_reason": "",
            "metadata_enabled": False,
            "metadata_reason": "",
            "complete_visible": False,
            "complete_enabled": False,
            "complete_reason": "",
            "complete_uncomplete": False,
        }
        self._apply()
        self.hide()

    def _button(self, object_name: str, signal) -> ChamferButton:
        button = ChamferButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: signal.emit())
        return button

    def set_translator(self, t: Callable[..., str]) -> None:
        self._t = t
        self.setAccessibleName(t("selection.bar_accessible"))
        self._apply()

    def set_state(
        self,
        *,
        count: int,
        tags_enabled: bool,
        tags_reason: str = "",
        collections_enabled: bool,
        collections_reason: str = "",
        metadata_enabled: bool,
        metadata_reason: str = "",
        complete_visible: bool,
        complete_enabled: bool,
        complete_reason: str = "",
        complete_uncomplete: bool = False,
    ) -> None:
        self._state = {
            "count": int(count),
            "tags_enabled": bool(tags_enabled),
            "tags_reason": tags_reason,
            "collections_enabled": bool(collections_enabled),
            "collections_reason": collections_reason,
            "metadata_enabled": bool(metadata_enabled),
            "metadata_reason": metadata_reason,
            "complete_visible": bool(complete_visible),
            "complete_enabled": bool(complete_enabled),
            "complete_reason": complete_reason,
            "complete_uncomplete": bool(complete_uncomplete),
        }
        self._apply()

    def _apply(self) -> None:
        t = self._t
        state = self._state
        count = int(state["count"])
        self.count_label.setText(t("selection.count", count=count))
        self.count_label.setAccessibleName(self.count_label.text())
        self._configure(
            self.tags_button,
            t("selection.tags"),
            t("selection.tags_tooltip"),
            bool(state["tags_enabled"]),
            str(state["tags_reason"]),
        )
        self._configure(
            self.collections_button,
            t("selection.collections"),
            t("selection.collections_tooltip"),
            bool(state["collections_enabled"]),
            str(state["collections_reason"]),
        )
        self._configure(
            self.metadata_button,
            t("selection.metadata"),
            t("selection.metadata_tooltip"),
            bool(state["metadata_enabled"]),
            str(state["metadata_reason"]),
        )
        complete_text = (
            t("selection.uncomplete") if state["complete_uncomplete"] else t("selection.complete")
        )
        complete_tooltip = (
            t("selection.uncomplete_tooltip")
            if state["complete_uncomplete"]
            else t("selection.complete_tooltip")
        )
        self._configure(
            self.complete_button,
            complete_text,
            complete_tooltip,
            bool(state["complete_enabled"]),
            str(state["complete_reason"]),
        )
        self.complete_button.setVisible(bool(state["complete_visible"]))
        self._configure(
            self.clear_button,
            t("selection.clear_selection"),
            t("selection.clear_selection_tooltip"),
            True,
            "",
        )
        self.setAccessibleName(t("selection.bar_accessible"))
        self._relayout()

    @staticmethod
    def _configure(
        button: ChamferButton,
        text: str,
        tooltip: str,
        enabled: bool,
        disabled_reason: str,
    ) -> None:
        button.setText(text)
        button.setEnabled(enabled)
        button.setToolTip(tooltip if enabled or not disabled_reason else disabled_reason)
        button.setAccessibleName(text)
        button.setAccessibleDescription("" if enabled else disabled_reason)

    def _items(self) -> list[tuple[QWidget, int]]:
        """Visible row items with their natural widths, in reading order."""
        count_width = max(
            text_width(self.count_label.text(), self.count_label.font()) + 4,
            _COUNT_MIN_WIDTH,
        )
        items: list[tuple[QWidget, int]] = [(self.count_label, count_width)]
        for button in (
            self.tags_button,
            self.collections_button,
            self.metadata_button,
            self.complete_button,
            self.clear_button,
        ):
            if button.isVisibleTo(self):
                items.append((button, button.sizeHint().width()))
        return items

    def height_for_width(self, width: int) -> int:
        available = max(1, int(width) - 2 * _MARGIN_X)
        rows = 1
        x = 0
        row_has_items = False
        for _widget, item_width in self._items():
            if row_has_items and x + item_width > available:
                rows += 1
                x = 0
                row_has_items = False
            x += item_width + _GAP_X
            row_has_items = True
        return _MARGIN_Y * 2 + rows * _ROW_HEIGHT + (rows - 1) * _GAP_Y

    def _relayout(self) -> None:
        width = self.width()
        if width <= 0:
            return
        available = max(1, width - 2 * _MARGIN_X)
        self._height = self.height_for_width(width)
        row_index = 0
        x = _MARGIN_X
        row_has_items = False
        for widget, item_width in self._items():
            if row_has_items and (x - _MARGIN_X) + item_width > available:
                row_index += 1
                x = _MARGIN_X
                row_has_items = False
            y = _MARGIN_Y + row_index * (_ROW_HEIGHT + _GAP_Y)
            widget_height = widget.sizeHint().height()
            widget.setGeometry(x, y + (_ROW_HEIGHT - widget_height) // 2, item_width, widget_height)
            x += item_width + _GAP_X
            row_has_items = True
        if self.minimumHeight() != self._height or self.maximumHeight() != self._height:
            self.setFixedHeight(self._height)
            self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = self.width()
        if width <= 0:
            width = sum(item_width + _GAP_X for _w, item_width in self._items()) + _MARGIN_X
        return QSize(width, self._height)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._relayout()


__all__ = ["SelectionActionBar"]
