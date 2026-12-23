"""Shared construction and message helpers for the app's large tool dialogs."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QWidget,
)
from shiboken6 import isValid

from .endfield_polish import set_text_tone
from .endfield_widgets import ChamferButton as QPushButton

_DIALOG_SCREEN_MARGIN = 24
_DIALOG_SCREEN_EDGE = 8


def fit_dialog_to_screen(
    dialog: QDialog,
    *,
    margin: int = _DIALOG_SCREEN_MARGIN,
    available: QRect | None = None,
) -> bool:
    """Clamp *dialog* to the usable screen area and centre it there.

    Returns ``True`` when the dialog was resized/moved. A virtual screen that
    is too small to hold the dialog's designed minimum (for example the
    800x800 offscreen platform used by the tests) is left untouched, so the
    minimum size and the layout built around it survive headless runs. On a
    real screen the dialog keeps its minimum size and shrinks toward
    ``available - 2 * margin``; when the margin cannot be honoured but the
    minimum still fits, the minimum wins rather than the window overflowing.
    """
    if available is None:
        # A dialog that is not shown yet has no real screen assignment: start
        # from the primary screen, then re-fit on the owning screen in showEvent.
        screen = (
            dialog.screen() if dialog.isVisible() else None
        ) or QGuiApplication.primaryScreen()
        if screen is None:
            return False
        available = screen.availableGeometry()
    if not available.isValid() or available.width() <= 0 or available.height() <= 0:
        return False
    frame = dialog.frameGeometry()
    usable_width = max(1, available.width() - max(0, frame.width() - dialog.width()))
    usable_height = max(1, available.height() - max(0, frame.height() - dialog.height()))
    minimum = dialog.minimumSize()
    if (
        usable_width < minimum.width() + _DIALOG_SCREEN_EDGE
        or usable_height < minimum.height() + _DIALOG_SCREEN_EDGE
    ):
        return False
    limit_width = max(minimum.width(), usable_width - 2 * margin)
    limit_height = max(minimum.height(), usable_height - 2 * margin)
    width = min(max(dialog.width(), minimum.width()), limit_width)
    height = min(max(dialog.height(), minimum.height()), limit_height)
    dialog.resize(width, height)
    frame = dialog.frameGeometry()
    frame.moveCenter(available.center())
    x = max(available.left(), min(frame.left(), available.right() - frame.width() + 1))
    y = max(available.top(), min(frame.top(), available.bottom() - frame.height() + 1))
    dialog.move(x, y)
    return True


class CenteredDialog(QDialog):
    """QDialog with the shared parent-centering helper."""

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())

    def _make_button(self, object_name: str, handler) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def _new_section_heading(self, text: str) -> QLabel:
        heading = QLabel(text, self)
        heading.setObjectName("sectionHeading")
        return heading

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(
            self,
            title,
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes


class WrappedListDialog(CenteredDialog):
    """Centered dialog whose wrapping ``_list`` rows resize to fit their text."""

    _list: QListWidget

    def _wrapped_item_height(self, text: str) -> int:
        metrics = self._list.fontMetrics()
        width = max(160, self._list.viewport().width() - 32)
        height = 0
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        for paragraph in text.split("\n") or [""]:
            bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, paragraph)
            height += max(metrics.lineSpacing(), bounds.height())
        return height + 12

    def _refresh_item_heights(self) -> None:
        if not hasattr(self, "_list"):
            return
        for row in range(self._list.count()):
            item = self._list.item(row)
            if item is not None:
                item.setSizeHint(QSize(0, self._wrapped_item_height(item.text())))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refresh_item_heights()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._refresh_item_heights()


class ToolDialog(CenteredDialog):
    """Common widget/text helpers; cancellation semantics stay in subclasses.

    The maintenance and import-preview dialogs share construction and message
    helpers, but their closing rules differ (for example, an import that has
    been confirmed may not be closed until it is applied). Those lifecycle
    methods therefore remain in the individual dialogs.
    """

    _status_label: QLabel

    def fit_to_available_screen(self, *, available: QRect | None = None) -> bool:
        """Fit this dialog to the screen that currently owns it (see helper)."""
        return fit_dialog_to_screen(self, available=available)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        # Re-fit on the actual screen when the dialog becomes visible (it may
        # have been constructed on another monitor than the one showing it).
        self.fit_to_available_screen()

    def _new_button(self, object_name: str, handler) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def _new_list(self, object_name: str, min_height: int) -> QListWidget:
        view = QListWidget(self)
        view.setObjectName(object_name)
        view.setMinimumHeight(min_height)
        view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        view.setWordWrap(True)
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return view

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self._status_label.setText(text)
        set_text_tone(self._status_label, "attention" if error else "ink")

    def _alive(self) -> bool:
        return isValid(self)
