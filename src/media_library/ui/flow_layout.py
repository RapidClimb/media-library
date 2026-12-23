"""Flow layout for narrow tool rows that must wrap instead of clipping.

The detail dossier (RV-18) lives in a fixed 332 px corner panel whose inner
width is about 282 px.  English and Japanese labels make several button rows
(here: badge actions, tool actions, field actions, footer) wider than that.
``FlowRow`` lays its visible child widgets out left to right and wraps to
additional lines when the row is too narrow, reporting the needed height
through ``heightForWidth`` so the parent layout reserves enough vertical
space and never widens the scroll page.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QWidget


class FlowLayout(QLayout):
    """Left-to-right layout that wraps visible widgets onto extra rows."""

    def __init__(self, parent: QWidget | None = None, *, spacing: int = 8) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize(0, 0)
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x = effective.x()
        y = effective.y()
        row_height = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            if hint.width() <= 0 and hint.height() <= 0:
                continue
            next_x = x + hint.width()
            if x > effective.x() and next_x > effective.right() + 1:
                x = effective.x()
                y += row_height + self._spacing
                next_x = x + hint.width()
                row_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x + self._spacing
            row_height = max(row_height, hint.height())
        if row_height == 0:
            return margins.top() + margins.bottom()
        return y + row_height + margins.bottom() - rect.y()


class FlowRow(QWidget):
    """Widget owning a :class:`FlowLayout`; call :meth:`refresh` after show/hide."""

    def __init__(self, parent: QWidget | None = None, *, spacing: int = 8) -> None:
        super().__init__(parent)
        self._flow = FlowLayout(self, spacing=spacing)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def add_widget(self, widget: QWidget) -> None:
        self._flow.addWidget(widget)

    def refresh(self) -> None:
        """Recompute wrapping after children change visibility or text."""
        self._flow.invalidate()
        self.updateGeometry()
        if self.width() > 0:
            self._flow.setGeometry(self.rect())


__all__ = ["FlowLayout", "FlowRow"]
