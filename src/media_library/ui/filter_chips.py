"""Active filter condition chips rendered under the view controls row.

Each chip is a cut-corner, clickable mini button that removes one active
filter; a "clear all" mini button clears every condition. Chips wrap onto a
new row when the content column narrows; the bar reports its own fixed height
so the layout above the grid never guesses.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QWidget

from .endfield_widgets import ChamferButton, button_font, elide, text_width
from .paint_kit import SPACE_SCALE as S

_CHIP_HEIGHT = 29
_CHIP_TEXT_LIMIT = 132
_CHIP_H_INSET = 34
_CHIP_SUFFIX = " ×"


def _painted_measure_font():
    # ChamferButton paints mini-kind labels with the 13/700 wipe face font.
    return button_font("", size=13, weight=700)


class FilterChipsBar(QWidget):
    """Wrapping row of removable filter chips plus one secondary clear action."""

    remove_requested = Signal(str)
    clear_requested = Signal()

    def __init__(self, t: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = t
        self._raw: list[tuple[str, str]] = []
        self._chips: list[tuple[str, ChamferButton]] = []
        self.setObjectName("filterChipsBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(t("filter.chips.accessible"))
        self.clear_button = ChamferButton(self)
        self.clear_button.setObjectName("miniButton")
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setAutoDefault(False)
        self.clear_button.clicked.connect(lambda _checked=False: self.clear_requested.emit())
        self.clear_button.hide()
        self.hide()

    def chips(self) -> list[tuple[str, str]]:
        """Return the ``(key, label)`` pairs currently shown."""
        return list(self._raw)

    def chip_for(self, key: str) -> ChamferButton | None:
        for chip_key, button in self._chips:
            if chip_key == key:
                return button
        return None

    def set_translator(self, t: Callable[..., str]) -> None:
        self._t = t
        self.setAccessibleName(t("filter.chips.accessible"))

    def set_chips(self, chips: list[tuple[str, str]]) -> None:
        self._raw = [(str(key), str(label)) for key, label in chips]
        for _key, button in self._chips:
            button.setParent(None)
            button.deleteLater()
        self._chips = []
        t = self._t
        for key, label in self._raw:
            button = ChamferButton(self)
            button.setObjectName("filterChip")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoDefault(False)
            button.setToolTip(f"{label}\n{t('filter.chip.remove_tooltip')}")
            button.setAccessibleName(t("filter.chip.remove_accessible", label=label))
            button.clicked.connect(
                lambda _checked=False, chip_key=key: self.remove_requested.emit(chip_key)
            )
            display = self._chip_text(label)
            button.setText(display)
            width = text_width(display, _painted_measure_font()) + _CHIP_H_INSET
            button.setFixedSize(width, _CHIP_HEIGHT)
            button.show()
            self._chips.append((key, button))
        self.clear_button.setText(t("filter.clear_all"))
        self.clear_button.setToolTip(t("filter.clear_all_tooltip"))
        self.clear_button.setAccessibleName(t("filter.clear_all"))
        has_chips = bool(self._raw)
        self.clear_button.setVisible(has_chips)
        if not has_chips:
            self.hide()
            return
        self.show()
        self._relayout()

    def _chip_text(self, label: str) -> str:
        font = _painted_measure_font()
        full = label + _CHIP_SUFFIX
        if text_width(full, font) <= _CHIP_TEXT_LIMIT:
            return full
        suffix_width = text_width(_CHIP_SUFFIX, font)
        trimmed = elide(label, font, max(24, _CHIP_TEXT_LIMIT - suffix_width))
        return trimmed + _CHIP_SUFFIX

    def _relayout(self) -> None:
        if not self._chips:
            return
        width = max(1, self.width())
        gap_x = S["sm"]
        gap_y = S["xs"]
        x = 0
        y = 0
        row_has_items = False
        widgets = [button for _key, button in self._chips]
        if self.clear_button.isVisibleTo(self):
            widgets.append(self.clear_button)
        for button in widgets:
            if button is self.clear_button:
                w = text_width(button.text(), _painted_measure_font()) + _CHIP_H_INSET
                button.setFixedSize(w, _CHIP_HEIGHT)
            else:
                w = button.width()
            if row_has_items and x + w > width:
                x = 0
                y += _CHIP_HEIGHT + gap_y
                row_has_items = False
            button.move(x, y)
            x += w + gap_x
            row_has_items = True
        rows = (y // (_CHIP_HEIGHT + gap_y)) + 1
        required = rows * _CHIP_HEIGHT + (rows - 1) * gap_y
        if self.height() != required or self.minimumHeight() != required:
            self.setFixedHeight(required)
            self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        if not self._chips:
            return QSize(0, 0)
        return QSize(self.width(), max(self.height(), _CHIP_HEIGHT))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._relayout()


__all__ = ["FilterChipsBar"]
