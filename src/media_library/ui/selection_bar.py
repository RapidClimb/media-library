"""Bottom-anchored selection action bar for the library grid.

The bar floats over the lower edge of the library stack and appears only while
items are selected, so the grid geometry never reflows when the selection
changes. At default window widths the bar keeps a single row with Clear
selection pinned on the right and lower-priority actions in an overflow menu;
below that width actions fall back to wrapping onto additional rows, and the
window asks the bar for the height required at the current width before
positioning it.

The bar owns no business logic: buttons emit signals and the window updates the
labels, enabled states and disabled explanations.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import QLabel, QWidget

from .endfield_menu import EndfieldMenu
from .endfield_widgets import ChamferButton, ToneFrame
from .paint_kit import SPACE_SCALE as S
from .paint_kit import text_width

_MARGIN_X = S["md"]
_MARGIN_Y = S["sm"]
_GAP_X = S["sm"]
_GAP_Y = S["sm"]
_ROW_HEIGHT = 38
_COUNT_MIN_WIDTH = 60
# The 1120 px minimum window leaves about 436 px for the bar; keep the legacy
# multi-row fallback below this narrow probe-only range.
_SINGLE_ROW_MIN_WIDTH = 360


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
        self.tags_button = self._button("primaryButton", self.tags_requested)
        self.collections_button = self._button("secondaryButton", self.collections_requested)
        self.metadata_button = self._button("secondaryButton", self.metadata_requested)
        self.complete_button = self._button("secondaryButton", self.complete_requested)
        self.clear_button = self._button("secondaryButton", self.clear_requested)
        self.more_button = self._button("secondaryButton")
        self.more_button.clicked.connect(lambda _checked=False: self._open_more_menu())
        self.more_button.hide()
        self._overflow_buttons: list[ChamferButton] = []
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

    def _button(self, object_name: str, signal: Any = None) -> ChamferButton:
        button = ChamferButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        if signal is not None:
            button.clicked.connect(lambda _checked=False, target=signal: target.emit())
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
            self.more_button,
            t("command.more"),
            t("command.more.accessible"),
            True,
            "",
        )
        self.more_button.setAccessibleName(t("command.more.accessible"))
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

    def _action_buttons(self) -> list[ChamferButton]:
        buttons = [self.tags_button, self.collections_button, self.metadata_button]
        if self._state["complete_visible"]:
            buttons.append(self.complete_button)
        return buttons

    def _count_width(self) -> int:
        return max(
            text_width(self.count_label.text(), self.count_label.font()) + 4,
            _COUNT_MIN_WIDTH,
        )

    def _legacy_items(self) -> list[tuple[QWidget, int]]:
        """All items in reading order, used below the single-row minimum width."""
        items: list[tuple[QWidget, int]] = [(self.count_label, self._count_width())]
        for button in (*self._action_buttons(), self.clear_button):
            items.append((button, button.sizeHint().width()))
        return items

    def _legacy_height_for_width(self, width: int) -> int:
        available = max(1, int(width) - 2 * _MARGIN_X)
        rows = 1
        x = 0
        row_has_items = False
        for _widget, item_width in self._legacy_items():
            if row_has_items and x + item_width > available:
                rows += 1
                x = 0
                row_has_items = False
            x += item_width + _GAP_X
            row_has_items = True
        return _MARGIN_Y * 2 + rows * _ROW_HEIGHT + (rows - 1) * _GAP_Y

    def height_for_width(self, width: int) -> int:
        if int(width) >= _SINGLE_ROW_MIN_WIDTH:
            return _MARGIN_Y * 2 + _ROW_HEIGHT
        return self._legacy_height_for_width(width)

    def _single_row_plan(
        self, width: int
    ) -> tuple[list[tuple[ChamferButton, int]], list[ChamferButton], int, int]:
        inner = max(1, width - 2 * _MARGIN_X)
        clear_width = self.clear_button.sizeHint().width()
        count_width = self._count_width()
        flow_limit = max(1, inner - clear_width - _GAP_X)
        canonical = self._action_buttons()
        widths = {button: button.sizeHint().width() for button in canonical}

        def total_width(buttons: list[ChamferButton]) -> int:
            total = count_width
            for button in buttons:
                total += _GAP_X + widths[button]
            return total

        if total_width(canonical) <= flow_limit:
            return [(button, widths[button]) for button in canonical], [], 0, count_width
        # Tags always stay in the row; video completion is the next most common
        # workflow action, while collections and metadata management overflow first.
        priority = [self.tags_button]
        if self._state["complete_visible"]:
            priority.append(self.complete_button)
        priority.extend([self.collections_button, self.metadata_button])
        more_width = self.more_button.sizeHint().width()
        budget = max(1, flow_limit - _GAP_X - more_width)
        used = count_width
        selected: set[ChamferButton] = set()
        for button in priority:
            item_width = widths[button]
            if used + _GAP_X + item_width <= budget:
                selected.add(button)
                used += _GAP_X + item_width
            else:
                break
        visible = [(button, widths[button]) for button in canonical if button in selected]
        overflow = [button for button in canonical if button not in selected]
        return visible, overflow, more_width, count_width

    def _place(self, widget: QWidget, x: int, row_top: int, item_width: int) -> None:
        widget_height = widget.sizeHint().height()
        widget.setGeometry(
            x,
            row_top + (_ROW_HEIGHT - widget_height) // 2,
            item_width,
            widget_height,
        )

    def _sync_height(self) -> None:
        if self.minimumHeight() != self._height or self.maximumHeight() != self._height:
            self.setFixedHeight(self._height)
            self.updateGeometry()

    def _layout_single_row(self, width: int) -> None:
        visible, overflow, more_width, count_width = self._single_row_plan(width)
        visible_ids = {id(button) for button, _item_width in visible}
        for button in self._action_buttons():
            button.setVisible(id(button) in visible_ids)
        self.more_button.setVisible(bool(overflow))
        self.clear_button.setVisible(True)
        self._overflow_buttons = overflow
        self._height = _MARGIN_Y * 2 + _ROW_HEIGHT
        row_top = _MARGIN_Y
        self._place(self.count_label, _MARGIN_X, row_top, count_width)
        x = _MARGIN_X + count_width + _GAP_X
        for button, item_width in visible:
            self._place(button, x, row_top, item_width)
            x += item_width + _GAP_X
        if overflow:
            self._place(self.more_button, x, row_top, more_width)
        clear_width = self.clear_button.sizeHint().width()
        self._place(self.clear_button, width - _MARGIN_X - clear_width, row_top, clear_width)
        self._sync_height()

    def _layout_legacy(self, width: int) -> None:
        self._overflow_buttons = []
        for button in self._action_buttons():
            button.setVisible(True)
        self.more_button.setVisible(False)
        self.clear_button.setVisible(True)
        self._height = self._legacy_height_for_width(width)
        available = max(1, width - 2 * _MARGIN_X)
        row_index = 0
        x = _MARGIN_X
        row_has_items = False
        for widget, item_width in self._legacy_items():
            if row_has_items and (x - _MARGIN_X) + item_width > available:
                row_index += 1
                x = _MARGIN_X
                row_has_items = False
            y = _MARGIN_Y + row_index * (_ROW_HEIGHT + _GAP_Y)
            widget_height = widget.sizeHint().height()
            widget.setGeometry(
                x,
                y + (_ROW_HEIGHT - widget_height) // 2,
                item_width,
                widget_height,
            )
            x += item_width + _GAP_X
            row_has_items = True
        self._sync_height()

    def _relayout(self) -> None:
        width = self.width()
        if width <= 0:
            return
        if width >= _SINGLE_ROW_MIN_WIDTH:
            self._layout_single_row(width)
        else:
            self._layout_legacy(width)

    def _build_more_menu(self) -> EndfieldMenu:
        menu = EndfieldMenu(self)
        for button in self._overflow_buttons:
            action = menu.addAction(button.text())
            action.setEnabled(button.isEnabled())
            action.setToolTip(button.toolTip())
            action.setStatusTip(button.toolTip())
            action.triggered.connect(lambda _checked=False, target=button: target.click())
        return menu

    def _open_more_menu(self) -> None:
        if not self._overflow_buttons:
            return
        menu = self._build_more_menu()
        menu.exec(self.more_button.mapToGlobal(QPoint(0, self.more_button.height() + S["xs"])))
        menu.deleteLater()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = self.width()
        if width <= 0:
            width = sum(item_width + _GAP_X for _w, item_width in self._legacy_items()) + _MARGIN_X
        return QSize(width, self._height)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._relayout()


__all__ = ["SelectionActionBar"]
