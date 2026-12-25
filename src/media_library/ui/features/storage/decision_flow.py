"""Shared decision controls for the duplicate / similar review dialogs (N-13).

``GroupDecisionPanel`` renders one review group (its files, the primary choice
and per-file marks) and keeps every change in the in-memory
:class:`~media_library.storage.decisions.DecisionSession`.  It never writes,
deletes or moves files.  ``DecisionToolbar`` holds the filter / undo / read-only
list actions that sit above the group list in both dialogs.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ....storage.decisions import (
    MARK_ALTERNATIVE,
    MARK_DUPLICATE,
    MARK_UNRELATED,
    ROLE_UNMARKED,
    DecisionFile,
    DecisionSession,
)
from ...endfield_widgets import ChamferButton
from ...image_compare import MAX_COMPARE_IMAGES

_COMPARE_MARKS = (
    ("", ROLE_UNMARKED),
    (MARK_DUPLICATE, MARK_DUPLICATE),
    (MARK_ALTERNATIVE, MARK_ALTERNATIVE),
    (MARK_UNRELATED, MARK_UNRELATED),
)


def wrapped_item_height(
    view: QListWidget,
    text: str,
    *,
    min_height: int = 112,
    icon_space: int = 0,
    min_width: int = 200,
) -> int:
    """Height needed by a word-wrapped, optional multi-line list item.

    The width budget leaves at least the list's 24 px text padding (or the
    icon column when ``icon_space`` is larger), matching the layout audit's
    row-height measurement so wrapped rows are never clipped.
    """
    metrics = view.fontMetrics()
    width = max(min_width, view.viewport().width() - max(icon_space, 24))
    wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
    lines = max(1, len(text.split("\n")))
    bounds = metrics.boundingRect(QRect(0, 0, width, 1_000_000), wrap_flags, text)
    needed = max(metrics.lineSpacing() * lines, bounds.height())
    return max(min_height, needed + 16)


def file_item_height(view: QListWidget, text: str) -> int:
    """Height needed by one checkable file row in the decision panel."""
    metrics = view.fontMetrics()
    width = max(120, view.width() - 36)
    wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
    bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, text)
    return max(26, bounds.height() + 12)


def refresh_wrapped_heights(
    view: QListWidget,
    *,
    min_height: int = 112,
    icon_space: int = 0,
) -> None:
    """Recompute the size hint of every wrapped row after a resize."""
    for row in range(view.count()):
        item = view.item(row)
        if item is not None:
            item.setSizeHint(
                QSize(
                    0,
                    wrapped_item_height(
                        view, item.text(), min_height=min_height, icon_space=icon_space
                    ),
                )
            )


class GroupDecisionPanel(QWidget):
    """Review controls for the currently selected group."""

    checkedChanged = Signal()
    decisionsChanged = Signal()

    def __init__(
        self,
        t,
        *,
        files_title: str,
        compare_limit: str,
        comparable=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._t = t
        self._default_files_title = files_title
        self._compare_limit = compare_limit
        self._comparable = comparable or (lambda _file: True)
        self._session: DecisionSession | None = None
        self._group_key: str | None = None
        self._updating = False
        self.setMinimumWidth(280)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.files_title = QLabel(files_title, self)
        self.files_title.setObjectName("settingsHint")
        self.files_title.setWordWrap(True)
        layout.addWidget(self.files_title)

        self.files_list = QListWidget(self)
        self.files_list.setObjectName("decisionFiles")
        self.files_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.files_list.setWordWrap(True)
        self.files_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files_list.itemSelectionChanged.connect(self._refresh_controls)
        self.files_list.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.files_list, 1)

        self.selection_label = QLabel(t("decision.select_hint"), self)
        self.selection_label.setObjectName("decisionSelection")
        self.selection_label.setWordWrap(True)
        layout.addWidget(self.selection_label)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.primary_button = ChamferButton(t("decision.primary_button"), self)
        self.primary_button.setObjectName("secondaryButton")
        self.primary_button.setAutoDefault(False)
        self.primary_button.clicked.connect(self._on_primary_clicked)
        action_row.addWidget(self.primary_button, 1)
        self.mark_combo = QComboBox(self)
        self.mark_combo.setObjectName("categoryCombo")
        self.mark_combo.setAccessibleName(t("decision.mark_tooltip"))
        for mark, key in _COMPARE_MARKS:
            self.mark_combo.addItem(t(f"decision.badge.{key}"), mark)
        self.mark_combo.currentIndexChanged.connect(self._on_mark_changed)
        action_row.addWidget(self.mark_combo, 1)
        layout.addLayout(action_row)

        self.unrelated_button = ChamferButton(t("decision.unrelated_button"), self)
        self.unrelated_button.setObjectName("secondaryButton")
        self.unrelated_button.setAutoDefault(False)
        self.unrelated_button.setToolTip(t("decision.unrelated_tooltip"))
        self.unrelated_button.clicked.connect(self._on_unrelated_clicked)
        layout.addWidget(self.unrelated_button)

        self.group_status = QLabel("", self)
        self.group_status.setObjectName("decisionStatus")
        self.group_status.setWordWrap(True)
        layout.addWidget(self.group_status)

    # ------------------------------------------------------------------ public API
    @property
    def session(self) -> DecisionSession | None:
        return self._session

    @property
    def group_key(self) -> str | None:
        return self._group_key

    def bind_session(self, session: DecisionSession | None) -> None:
        self._session = session
        self.load_group(None)

    def load_group(self, group_key: str | None) -> None:
        """Fill the list for *group_key*; checks default to the first four files."""
        self._updating = True
        self.files_list.blockSignals(True)
        try:
            self.files_list.clear()
            self._group_key = group_key
            self.files_title.setText(self._default_files_title)
            if self._session is None or group_key is None:
                self._refresh_controls()
                return
            spec = self._session.group(group_key)
            comparable_seen = 0
            for file in spec.files:
                item = QListWidgetItem(self._item_text(file))
                item.setData(Qt.ItemDataRole.UserRole, file)
                item.setToolTip(file.path)
                flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                if self._comparable(file):
                    flags |= Qt.ItemFlag.ItemIsUserCheckable
                    comparable_seen += 1
                    checked = comparable_seen <= MAX_COMPARE_IMAGES
                    item.setCheckState(
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                    )
                item.setFlags(flags)
                item.setSizeHint(QSize(0, file_item_height(self.files_list, item.text())))
                self.files_list.addItem(item)
            if self.files_list.count() > 0:
                self.files_list.setCurrentRow(0)
        finally:
            self.files_list.blockSignals(False)
            self._updating = False
        self._refresh_controls()

    def refresh(self) -> None:
        """Redraw the current group after an external change (for example undo)."""
        if self._session is None or self._group_key is None:
            return
        self._refresh_item_texts()
        self._refresh_controls()

    def checked_files(self) -> list[DecisionFile]:
        """Checked files in list order (used by the compare entry)."""
        checked: list[DecisionFile] = []
        for row in range(self.files_list.count()):
            item = self.files_list.item(row)
            if item is None or not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                continue
            if item.checkState() == Qt.CheckState.Checked:
                file = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(file, DecisionFile):
                    checked.append(file)
        return checked

    # ------------------------------------------------------------------ rendering
    def _item_text(self, file: DecisionFile) -> str:
        assert self._session is not None and self._group_key is not None
        role = self._session.role_of(self._group_key, file.path)
        parts: list[str] = []
        if role != ROLE_UNMARKED:
            parts.append(self._t(f"decision.badge.{role}"))
        if not Path(file.path).is_file():
            parts.append(self._t("decision.badge.missing"))
        name = file.relative_path or Path(file.path).name
        return f"{' │ '.join(parts)} │ {name}" if parts else name

    def _refresh_item_texts(self) -> None:
        if self._session is None or self._group_key is None:
            return
        self.files_list.blockSignals(True)
        try:
            for row in range(self.files_list.count()):
                item = self.files_list.item(row)
                if item is None:
                    continue
                file = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(file, DecisionFile):
                    item.setText(self._item_text(file))
                    item.setSizeHint(QSize(0, file_item_height(self.files_list, item.text())))
        finally:
            self.files_list.blockSignals(False)

    def _selected_file(self) -> DecisionFile | None:
        item = self.files_list.currentItem()
        if item is None:
            return None
        file = item.data(Qt.ItemDataRole.UserRole)
        return file if isinstance(file, DecisionFile) else None

    def _refresh_controls(self) -> None:
        t = self._t
        selected = self._selected_file()
        if self._session is None or self._group_key is None or selected is None:
            self.primary_button.setEnabled(False)
            self.primary_button.setToolTip(t("decision.select_hint"))
            self.mark_combo.setEnabled(False)
            self.mark_combo.setToolTip(t("decision.mark_tooltip"))
            self.unrelated_button.setEnabled(False)
            self.selection_label.setText(t("decision.select_hint"))
            self.group_status.setText("")
            return
        session = self._session
        key = self._group_key
        primary = session.primary(key)
        marks = session.marks(key)
        is_primary = selected.path == primary
        self.primary_button.setEnabled(not is_primary)
        self.primary_button.setToolTip(
            t("decision.primary_is_current") if is_primary else t("decision.primary_button")
        )
        self.unrelated_button.setEnabled(True)
        if is_primary:
            self.mark_combo.blockSignals(True)
            self.mark_combo.setCurrentIndex(0)
            self.mark_combo.blockSignals(False)
            self.mark_combo.setEnabled(False)
            self.mark_combo.setToolTip(t("decision.mark_primary_disabled"))
        else:
            self.mark_combo.blockSignals(True)
            index = self.mark_combo.findData(marks.get(selected.path, ""))
            self.mark_combo.setCurrentIndex(max(0, index))
            self.mark_combo.blockSignals(False)
            self.mark_combo.setEnabled(True)
            self.mark_combo.setToolTip(t("decision.mark_tooltip"))
        role = session.role_of(key, selected.path)
        name = selected.relative_path or Path(selected.path).name
        self.selection_label.setText(
            t("decision.selected_role", name=name, role=t(f"decision.badge.{role}"))
        )
        if not session.is_processed(key):
            self.group_status.setText(t("decision.status_unprocessed"))
            return
        duplicate = alternative = unrelated = unmarked = 0
        for file in session.files(key):
            if file.path == primary:
                continue
            mark = marks.get(file.path, "")
            if mark == MARK_DUPLICATE:
                duplicate += 1
            elif mark == MARK_ALTERNATIVE:
                alternative += 1
            elif mark == MARK_UNRELATED:
                unrelated += 1
            else:
                unmarked += 1
        primary_name = Path(primary).name if primary else t("decision.primary_unset")
        self.group_status.setText(
            t(
                "decision.status_processed",
                primary=primary_name,
                duplicate=duplicate,
                alternative=alternative,
                unrelated=unrelated,
                unmarked=unmarked,
            )
        )

    # ------------------------------------------------------------------ actions
    def _on_primary_clicked(self) -> None:
        selected = self._selected_file()
        if self._session is None or self._group_key is None or selected is None:
            return
        if self._session.set_primary(self._group_key, selected.path):
            self._after_change()

    def _on_mark_changed(self, index: int) -> None:
        if self._updating:
            return
        selected = self._selected_file()
        if self._session is None or self._group_key is None or selected is None:
            return
        mark = str(self.mark_combo.itemData(index) or "")
        try:
            changed = self._session.set_mark(self._group_key, selected.path, mark)
        except ValueError:
            self._refresh_controls()
            return
        if changed:
            self._after_change()
        else:
            self._refresh_controls()

    def _on_unrelated_clicked(self) -> None:
        if self._session is None or self._group_key is None:
            return
        if self._session.mark_group_unrelated(self._group_key):
            self._after_change()

    def _after_change(self) -> None:
        self._refresh_item_texts()
        self._refresh_controls()
        self.decisionsChanged.emit()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        checked = sum(
            1
            for row in range(self.files_list.count())
            if (row_item := self.files_list.item(row)) is not None
            and (row_item.flags() & Qt.ItemFlag.ItemIsUserCheckable)
            and row_item.checkState() == Qt.CheckState.Checked
        )
        if checked > MAX_COMPARE_IMAGES:
            self._updating = True
            self.files_list.blockSignals(True)
            try:
                item.setCheckState(Qt.CheckState.Unchecked)
            finally:
                self.files_list.blockSignals(False)
                self._updating = False
            self.files_title.setText(self._compare_limit)
        else:
            self.files_title.setText(self._default_files_title)
        self.checkedChanged.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        for row in range(self.files_list.count()):
            item = self.files_list.item(row)
            if item is not None:
                item.setSizeHint(QSize(0, file_item_height(self.files_list, item.text())))


class DecisionToolbar(QWidget):
    """Filter / undo / read-only list actions shared by both review dialogs."""

    filterToggled = Signal(bool)
    undoRequested = Signal()
    listRequested = Signal()

    def __init__(self, t, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = t
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.filter_button = ChamferButton(t("decision.filter_unprocessed", count=0), self)
        self.filter_button.setObjectName("filterChip")
        self.filter_button.setCheckable(True)
        self.filter_button.setAutoDefault(False)
        self.filter_button.setToolTip(t("decision.filter_tooltip"))
        self.filter_button.setAccessibleName(t("decision.filter_tooltip"))
        self.filter_button.toggled.connect(self.filterToggled.emit)
        layout.addWidget(self.filter_button)
        self.undo_button = ChamferButton(t("decision.undo_button"), self)
        self.undo_button.setObjectName("secondaryButton")
        self.undo_button.setAutoDefault(False)
        self.undo_button.setToolTip(t("decision.undo_tooltip"))
        self.undo_button.setAccessibleName(t("decision.undo_button"))
        self.undo_button.clicked.connect(lambda: self.undoRequested.emit())
        layout.addWidget(self.undo_button)
        self.list_button = ChamferButton(t("decision.list_action", count=0), self)
        self.list_button.setObjectName("secondaryButton")
        self.list_button.setAutoDefault(False)
        self.list_button.setToolTip(t("decision.list_tooltip"))
        self.list_button.setAccessibleName(t("decision.list_tooltip"))
        self.list_button.clicked.connect(lambda: self.listRequested.emit())
        layout.addWidget(self.list_button)
        layout.addStretch(1)

    def reset(self) -> None:
        self.filter_button.blockSignals(True)
        self.filter_button.setChecked(False)
        self.filter_button.blockSignals(False)

    def refresh(self, session: DecisionSession | None) -> None:
        t = self._t
        if session is None:
            self.filter_button.setText(t("decision.filter_unprocessed", count=0))
            self.filter_button.setEnabled(False)
            self.undo_button.setEnabled(False)
            self.list_button.setText(t("decision.list_action", count=0))
            self.list_button.setEnabled(False)
            return
        counts = session.counts()
        self.filter_button.setText(t("decision.filter_unprocessed", count=counts.unprocessed))
        self.filter_button.setEnabled(True)
        self.undo_button.setEnabled(session.can_undo)
        self.list_button.setText(t("decision.list_action", count=counts.duplicate))
        self.list_button.setEnabled(True)
