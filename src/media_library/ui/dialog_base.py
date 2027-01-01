"""Shared construction and message helpers for the app's large tool dialogs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QCloseEvent, QGuiApplication, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .list_rows import apply_two_line_row

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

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
    """QDialog with parent-centering and a single idempotent cleanup lifecycle.

    Dialogs register cleanup callbacks (and timers / tasks) once during
    construction.  The base runs them exactly once no matter how the dialog
    exits: ``accept`` / ``done`` / ``reject`` / Escape / close button /
    ``finished`` / ``destroyed``.  Callbacks run in reverse registration order
    (dependents before their owners); one failing callback is logged and never
    prevents the remaining callbacks from running.  Registering a callback
    after cleanup has already happened invokes it immediately so late-created
    resources cannot outlive the dialog.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._lifecycle_entries: list[tuple[str, Callable[[], object]]] = []
        self._lifecycle_cleaned = False
        self.finished.connect(self._on_dialog_finished)
        self.destroyed.connect(lambda *_args, owner=self: owner._on_dialog_destroyed())

    # ------------------------------------------------------------------ lifecycle API
    def register_cleanup(
        self,
        callback: Callable[[], object],
        *,
        name: str | None = None,
    ) -> Callable[[], None]:
        """Register *callback* to run once when the dialog closes.

        Returns a disposer that removes the callback if it has not run yet.
        Duplicate registrations of the same callback are coalesced.
        """
        if not callable(callback):
            raise TypeError("Dialog cleanup callback must be callable.")
        label = name or getattr(callback, "__name__", "") or "cleanup"
        for existing_name, existing in self._lifecycle_entries:
            if existing == callback:
                return self._make_cleanup_disposer(existing_name, existing)
        if self._lifecycle_cleaned:
            self._lifecycle_entries.append((label, callback))
            self._invoke_cleanup(label, callback, reason="late register")
            return lambda: None
        self._lifecycle_entries.append((label, callback))
        return self._make_cleanup_disposer(label, callback)

    def register_timer(self, timer: Any, *, name: str | None = None) -> Any:
        """Stop *timer* during dialog cleanup and return it for chaining."""
        stop = getattr(timer, "stop", None)
        if not callable(stop):
            raise TypeError("Registered timer must provide stop().")
        timer_name = name or (getattr(timer, "objectName", lambda: "")() or "timer")
        self.register_cleanup(stop, name=f"timer:{timer_name}")
        return timer

    def register_task(self, task: Any, *, name: str | None = None) -> Any:
        """Cancel/stop a non-blocking task during dialog cleanup.

        Long-lived threads or pools must not use this as a substitute for a
        safe ownership model; this helper is for cooperative cancel/stop
        handles whose owner keeps them alive independently.
        """
        action = None
        for attr in ("cancel", "shutdown", "stop"):
            candidate = getattr(task, attr, None)
            if callable(candidate):
                action = candidate
                break
        if action is None:
            raise TypeError("Registered task must provide cancel(), shutdown() or stop().")
        task_name = name or getattr(task, "name", "") or "task"
        self.register_cleanup(action, name=f"task:{task_name}")
        return task

    def cleanup_names(self) -> tuple[str, ...]:
        """Return registered cleanup names in registration order."""
        return tuple(name for name, _callback in self._lifecycle_entries)

    @property
    def cleanup_done(self) -> bool:
        return self._lifecycle_cleaned

    def _make_cleanup_disposer(
        self,
        name: str,
        callback: Callable[[], object],
    ) -> Callable[[], None]:
        def dispose() -> None:
            self._lifecycle_entries = [
                entry
                for entry in self._lifecycle_entries
                if not (entry[0] == name and entry[1] == callback)
            ]

        return dispose

    def _on_dialog_finished(self, _result: int = 0) -> None:
        self._run_lifecycle_cleanups("finished")

    def _on_dialog_destroyed(self, *_args: object) -> None:
        self._run_lifecycle_cleanups("destroyed")

    def _invoke_cleanup(
        self,
        name: str,
        callback: Callable[[], object],
        *,
        reason: str,
    ) -> None:
        try:
            callback()
        except Exception:
            logger.exception("Dialog cleanup %r failed (%s)", name, reason)

    def _run_lifecycle_cleanups(self, reason: str = "done") -> None:
        if self._lifecycle_cleaned:
            return
        self._lifecycle_cleaned = True
        entries = list(self._lifecycle_entries)
        for name, callback in reversed(entries):
            self._invoke_cleanup(name, callback, reason=reason)

    # ------------------------------------------------------------------ Qt exit paths
    def accept(self) -> None:  # Qt override
        self._run_lifecycle_cleanups("accept")
        super().accept()

    def reject(self) -> None:  # Qt override
        self._run_lifecycle_cleanups("reject")
        super().reject()

    def done(self, result: int) -> None:  # Qt override
        self._run_lifecycle_cleanups("done")
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        self._run_lifecycle_cleanups("closeEvent")
        super().closeEvent(event)

    # ------------------------------------------------------------------ helpers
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

    def resizeEvent(self, event) -> None:  # Qt override
        super().resizeEvent(event)
        self._refresh_item_heights()

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._refresh_item_heights()


class PositionPickerDialog(WrappedListDialog):
    """Shared single-select list shell for book pickers and resume dialogs."""

    I18N_PREFIX: str
    DIALOG_OBJECT_NAME: str
    LIST_OBJECT_NAME: str
    TWO_LINE_ROWS: bool = False

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self.entries: list[Any] = []
        self.load_error: str | None = None
        self._prepare()
        self.setObjectName(self.DIALOG_OBJECT_NAME)
        self.setWindowTitle(self._t(f"{self.I18N_PREFIX}.title"))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(640, 440)
        self.resize(820, 580)
        self._build_ui()
        polish_endfield(self)
        self._load_entries()
        self._populate()
        self._center_on_parent(parent)

    def _prepare(self) -> None:
        """Hook for subclasses that supply entries before loading."""

    def _load_entries(self) -> None:
        """Populate ``entries``; the default keeps entries supplied by ``_prepare``."""

    def _build_ui(self) -> None:
        t = self._t
        key = self.I18N_PREFIX
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        close_button = QPushButton(t(f"{key}.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.reject)
        header = DialogHeader(
            root,
            eyebrow=t(f"{key}.badge"),
            title=t(f"{key}.title"),
            description=t(f"{key}.intro"),
            trailing=close_button,
        )
        self._header = header
        header.add_to(layout)
        layout.addSpacing(16)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(12)

        self._list = QListWidget(root)
        self._list.setObjectName(self.LIST_OBJECT_NAME)
        self._list.setAccessibleName(t(f"{key}.list.accessible"))
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setWordWrap(True)
        self._list.itemSelectionChanged.connect(self._update_open_button)
        self._list.itemActivated.connect(self._on_item_activated)
        layout.addWidget(self._list, 1)

        self._empty_label = EmptyState(parent=root)
        self._empty_label.hide()
        layout.addWidget(self._empty_label, 1)

        layout.addSpacing(12)
        self._footer = QHBoxLayout()
        self._footer.setSpacing(8)
        self._footer.addStretch(1)
        self._open_button = QPushButton(t(f"{key}.open"), root)
        self._open_button.setObjectName("primaryButton")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_selected)
        self._open_button.setEnabled(False)
        self._footer.addWidget(self._open_button)
        layout.addLayout(self._footer)

    # ------------------------------------------------------------------ data
    def _empty_texts(self) -> tuple[str, str]:
        t = self._t
        key = self.I18N_PREFIX
        if self.load_error is not None:
            return t(f"{key}.summary_empty"), t(f"{key}.load_failed", detail=self.load_error)
        return t(f"{key}.summary_empty"), t(f"{key}.empty")

    def _on_empty(self) -> None:
        """Hook called after the empty state is shown."""

    def _entry_text(self, entry: Any) -> str:
        raise NotImplementedError

    def _entry_tooltip(self, entry: Any) -> str:
        raise NotImplementedError

    def _entry_data(self, index: int, entry: Any) -> Any:
        return index

    def _entry_identity(self, entry: Any) -> str | int:
        raise NotImplementedError

    def _accept_entry(self, entry: Any) -> None:
        raise NotImplementedError

    def _populate(self) -> None:
        t = self._t
        self._list.clear()
        if not self.entries:
            self._list.hide()
            title, detail = self._empty_texts()
            self._empty_label.set_text(title, detail)
            self._empty_label.show()
            self._summary_label.hide()
            self._open_button.setEnabled(False)
            self._open_button.hide()
            self._on_empty()
            return
        self._empty_label.hide()
        self._summary_label.show()
        self._open_button.show()
        for index, entry in enumerate(self.entries):
            row = QListWidgetItem(self._entry_text(entry))
            row.setData(Qt.ItemDataRole.UserRole, self._entry_data(index, entry))
            row.setToolTip(self._entry_tooltip(entry))
            self._list.addItem(row)
            if self.TWO_LINE_ROWS:
                apply_two_line_row(self._list, row)
        self._list.show()
        self._summary_label.setText(t(f"{self.I18N_PREFIX}.summary", count=len(self.entries)))
        self._refresh_item_heights()
        self._list.setCurrentRow(0)
        self._update_open_button()

    # ------------------------------------------------------------------ actions
    def _current_data(self) -> Any:
        item = self._list.currentItem()
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def _current_entry(self) -> Any | None:
        value = self._current_data()
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return self.entries[value] if 0 <= value < len(self.entries) else None

    def _update_open_button(self) -> None:
        self._open_button.setEnabled(self._current_entry() is not None)

    def _on_item_activated(self, _item: QListWidgetItem) -> None:
        self._open_selected()

    def _open_selected(self) -> None:
        entry = self._current_entry()
        if entry is None:
            return
        self._accept_entry(entry)
        self.accept()

    def entry_row(self, key: str | int) -> int:
        """Return the row of *key* or -1; handy for callers and tests."""
        for row, entry in enumerate(self.entries):
            if self._entry_identity(entry) == key:
                return row
        return -1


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

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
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
