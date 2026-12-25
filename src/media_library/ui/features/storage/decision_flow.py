"""Shared decision controls for the duplicate / similar review dialogs (N-13).

``GroupDecisionPanel`` renders one review group (its files, the primary choice
and per-file marks) and keeps every change in the in-memory
:class:`~media_library.storage.decisions.DecisionSession`.  It never writes,
deletes or moves files.  ``DecisionToolbar`` holds the filter / undo / read-only
list actions that sit above the group list in both dialogs.
``DecisionDialogBase`` owns the shared scan / report / decision lifecycle.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ....media_files import MediaFile
from ....storage.decisions import (
    MARK_ALTERNATIVE,
    MARK_DUPLICATE,
    MARK_UNRELATED,
    ROLE_UNMARKED,
    DecisionFile,
    DecisionSession,
)
from ....tasks.jobs import JobEvent, JobManager, JobSpec
from ...dialog_scaffold import DialogHeader, EmptyState
from ...dialog_utils import exec_and_release
from ...endfield_polish import polish_endfield, set_text_tone
from ...endfield_widgets import ChamferButton
from ...image_compare import MAX_COMPARE_IMAGES, MIN_COMPARE_IMAGES, ImageCompareDialog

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

    def resizeEvent(self, event) -> None:  # Qt override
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


class DecisionDialogBase(QDialog):
    """Shared scan / report / per-group decision flow for both review dialogs."""

    I18N_PREFIX: str
    OBJECT_PREFIX: str
    DIALOG_OBJECT_NAME: str
    JOB_KEY: str
    JOB_KIND: str
    REPORT_CLASS: type[Any]
    GROUP_ROW_MIN_HEIGHT: int
    GROUP_ICON_SPACE: int = 0
    HAS_EMPTY_STATE: bool = False
    FOOTER_ORDER: tuple[str, ...]

    def __init__(self, context: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service = self._create_service()
        self._jobs = JobManager(self)
        self._jobs.event.connect(self._on_job_event)
        self._report: Any = None
        self._session: DecisionSession | None = None
        self._group_keys: list[str] = []
        self._filter_unprocessed = False
        self.setObjectName(self.DIALOG_OBJECT_NAME)
        self.setWindowTitle(self._t(f"{self.I18N_PREFIX}.dialog_title"))
        self.setModal(True)
        self.resize(1020, 720)
        self.setMinimumSize(840, 580)
        self._build_ui()
        polish_endfield(self)

    # ------------------------------------------------------------------ properties
    @property
    def session(self) -> DecisionSession | None:
        return self._session

    @property
    def group_keys(self) -> list[str]:
        return list(self._group_keys)

    # ------------------------------------------------------------------ subclass hooks
    def _create_service(self) -> Any:
        raise NotImplementedError

    def _build_session(self, report: Any) -> DecisionSession:
        raise NotImplementedError

    def _summary_text(self, report: Any) -> str:
        raise NotImplementedError

    def _build_group_item(self, index: int, group: Any) -> QListWidgetItem:
        raise NotImplementedError

    def _configure_results_list(self, view: QListWidget) -> None:
        """Hook for list-specific setup (for example a thumbnail icon size)."""

    def _decision_panel_options(self) -> dict[str, Any]:
        return {}

    def _after_build_ui(self) -> None:
        """Hook for subclass-only attributes after the shared layout exists."""

    def _on_scan_started(self) -> None:
        """Hook called after a new scan resets the shared report widgets."""

    def _show_empty_report(self) -> None:
        self.toolbar.setVisible(False)
        self.results_list.clear()

    def _show_results_report(self) -> None:
        """Hook called before a non-empty report list is populated."""

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        prefix = self.I18N_PREFIX
        obj = self.OBJECT_PREFIX
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(8)
        self._header = DialogHeader(
            self,
            eyebrow=t(f"{prefix}.badge"),
            title=t(f"{prefix}.dialog_title"),
            description=t(f"{prefix}.description"),
        )
        self._header.add_to(layout)
        self.status_label = QLabel(t(f"{prefix}.idle"), self)
        self.status_label.setObjectName(f"{obj}Status")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress = QProgressBar(self)
        self.progress.setObjectName(f"{obj}Progress")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName(f"{obj}Summary")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.toolbar = DecisionToolbar(t, self)
        self.toolbar.setVisible(False)
        self.toolbar.filterToggled.connect(self._on_filter_toggled)
        self.toolbar.undoRequested.connect(self._undo_last)
        self.toolbar.listRequested.connect(self._open_cleanup_list)
        layout.addWidget(self.toolbar)

        self.results_container = QWidget(self)
        results_row = QHBoxLayout(self.results_container)
        results_row.setContentsMargins(0, 0, 0, 0)
        results_row.setSpacing(12)
        self.results_list = QListWidget(self.results_container)
        self.results_list.setObjectName(f"{obj}Results")
        self.results_list.setWordWrap(True)
        self._configure_results_list(self.results_list)
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.itemSelectionChanged.connect(self._on_group_selected)
        self.results_list.viewport().installEventFilter(self)
        results_row.addWidget(self.results_list, 3)
        self.decision_panel = GroupDecisionPanel(
            t,
            files_title=t(f"{prefix}.files_title"),
            compare_limit=t(f"{prefix}.compare_limit"),
            **self._decision_panel_options(),
            parent=self.results_container,
        )
        self.decision_panel.setVisible(False)
        self.decision_panel.checkedChanged.connect(self._update_compare_button)
        self.decision_panel.decisionsChanged.connect(self._on_decisions_changed)
        results_row.addWidget(self.decision_panel, 2)
        layout.addWidget(self.results_container, 1)

        self.empty_state: EmptyState | None = None
        if self.HAS_EMPTY_STATE:
            self.empty_state = EmptyState(t(f"{prefix}.empty_title"), t(f"{prefix}.idle"), self)
            layout.addWidget(self.empty_state, 1)

        self.errors_label = QLabel("", self)
        self.errors_label.setObjectName(f"{obj}Errors")
        self.errors_label.setWordWrap(True)
        set_text_tone(self.errors_label, "attention")
        layout.addWidget(self.errors_label)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        for name in self.FOOTER_ORDER:
            footer.addWidget(self._build_footer_button(name))
        layout.addLayout(footer)
        self._after_build_ui()

    def _build_footer_button(self, name: str) -> ChamferButton:
        t = self._t
        prefix = self.I18N_PREFIX
        button = ChamferButton("", self)
        if name == "compare":
            button.setText(t("compare.action"))
            button.setObjectName("secondaryButton")
            button.setAutoDefault(False)
            button.setEnabled(False)
            button.setToolTip(t("compare.action_need"))
            button.clicked.connect(self._open_compare_selected)
            self.compare_button = button
        elif name == "scan":
            button.setText(t(f"{prefix}.scan"))
            button.setObjectName("primaryButton")
            button.clicked.connect(self.start_scan)
            self.scan_button = button
        elif name == "cancel":
            button.setText(t(f"{prefix}.cancel"))
            button.setObjectName("secondaryButton")
            button.setAutoDefault(False)
            button.setEnabled(False)
            button.clicked.connect(lambda: self._jobs.cancel(self.JOB_KEY))
            self.cancel_button = button
        elif name == "close":
            button.setText(t(f"{prefix}.close"))
            button.setObjectName("secondaryButton")
            button.setAutoDefault(False)
            button.clicked.connect(self.accept)
            self.close_button = button
        else:
            raise ValueError(f"Unknown footer button: {name}")
        return button

    # ------------------------------------------------------------------ scan lifecycle
    def start_scan(self) -> None:
        if self._jobs.is_active(self.JOB_KEY):
            return
        self.results_list.clear()
        self._session = None
        self._report = None
        self._group_keys = []
        self._filter_unprocessed = False
        self.toolbar.reset()
        self.toolbar.setVisible(False)
        self.toolbar.refresh(None)
        self.decision_panel.bind_session(None)
        self.decision_panel.setVisible(False)
        self._on_scan_started()
        self.summary_label.setText("")
        self.errors_label.setText("")
        self.scan_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status_label.setText(self._t(f"{self.I18N_PREFIX}.scanning"))
        set_text_tone(self.status_label, "muted")
        if not self._jobs.start(
            JobSpec(self.JOB_KEY, self.JOB_KIND, self._run_scan, group="heavy_disk")
        ):
            self._finish_controls()

    def _run_scan(self, ctx: Any) -> Any:
        return self._service.find(is_cancelled=ctx.is_cancelled, progress=ctx.report_progress)

    def _finish_controls(self) -> None:
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.progress.setVisible(False)

    def _progress_text(self, event: JobEvent) -> str:
        return self._t(f"{self.I18N_PREFIX}.progress", done=event.done, total=event.total)

    def _on_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.key != self.JOB_KEY:
            return
        if event.event == "progress":
            total = max(1, event.total)
            self.progress.setRange(0, total)
            self.progress.setValue(min(event.done, total))
            self.status_label.setText(self._progress_text(event))
        elif event.event == "finished":
            self._finish_controls()
            report = event.result
            if isinstance(report, self.REPORT_CLASS):
                self._report = report
                self._render_report(report)
        elif event.event in ("failed", "cancelled"):
            self._finish_controls()
            prefix = self.I18N_PREFIX
            if event.event == "cancelled":
                self.status_label.setText(self._t(f"{prefix}.cancelled"))
            else:
                self.status_label.setText(self._t(f"{prefix}.failed", detail=event.error or ""))
                set_text_tone(self.status_label, "attention")

    # ------------------------------------------------------------------ report rendering
    def _render_report(self, report: Any) -> None:
        t = self._t
        prefix = self.I18N_PREFIX
        self._report = report
        if report.cancelled:
            self.status_label.setText(t(f"{prefix}.cancelled"))
            return
        self._session = self._build_session(report)
        self._group_keys = list(self._session.group_keys())
        self._filter_unprocessed = False
        self.toolbar.reset()
        self.decision_panel.bind_session(self._session)
        self.status_label.setText(t(f"{prefix}.done"))
        set_text_tone(self.status_label, "muted")
        self.summary_label.setText(self._summary_text(report))
        self.errors_label.setText(
            t(f"{prefix}.errors", count=len(report.errors)) if report.errors else ""
        )
        if not report.groups:
            self._show_empty_report()
            self._populate_group_files(-1)
            self.toolbar.refresh(self._session)
            return
        self.toolbar.setVisible(True)
        self._show_results_report()
        self._repopulate_group_list(fallback_first=False)
        self.toolbar.refresh(self._session)

    def _repopulate_group_list(
        self, select_key: str | None = None, *, fallback_first: bool = True
    ) -> None:
        report = self._report
        session = self._session
        if report is None or session is None:
            return
        current = self._current_group_key()
        had_previous = select_key is not None or current is not None
        previous = select_key or current
        self.results_list.blockSignals(True)
        try:
            self.results_list.clear()
            target_row = -1
            for index, group in enumerate(report.groups):
                key = self._group_keys[index]
                if self._filter_unprocessed and session.is_processed(key):
                    continue
                self.results_list.addItem(self._build_group_item(index, group))
                if key == previous and target_row < 0:
                    target_row = self.results_list.count() - 1
            if target_row < 0 and fallback_first and had_previous and self.results_list.count() > 0:
                target_row = 0
            if target_row >= 0:
                self.results_list.setCurrentRow(target_row)
        finally:
            self.results_list.blockSignals(False)
        self._on_group_selected()

    def _current_group_key(self) -> str | None:
        item = self.results_list.currentItem()
        if item is None:
            return None
        key = item.data(Qt.ItemDataRole.UserRole)
        return key if isinstance(key, str) else None

    def _on_group_selected(self) -> None:
        self._populate_group_files(self.results_list.currentRow())

    def _populate_group_files(self, row: int) -> None:
        item = self.results_list.item(row) if 0 <= row < self.results_list.count() else None
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self.decision_panel.load_group(key if isinstance(key, str) else None)
        self.decision_panel.setVisible(isinstance(key, str))
        self._update_compare_button()

    def _refresh_group_item(self, key: str) -> None:
        if self._report is None or self._session is None:
            return
        try:
            index = self._group_keys.index(key)
        except ValueError:
            return
        if index >= len(self._report.groups):
            return
        group = self._report.groups[index]
        for row in range(self.results_list.count()):
            item = self.results_list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == key:
                fresh = self._build_group_item(index, group)
                item.setText(fresh.text())
                item.setSizeHint(fresh.sizeHint())
                item.setToolTip(fresh.toolTip())
                return

    # ------------------------------------------------------------------ decisions
    def _on_decisions_changed(self) -> None:
        session = self._session
        if session is None:
            return
        key = self._current_group_key()
        if key is not None:
            if self._filter_unprocessed and session.is_processed(key):
                self._repopulate_group_list()
            else:
                self._refresh_group_item(key)
        self.toolbar.refresh(session)

    def _undo_last(self) -> None:
        session = self._session
        if session is None:
            return
        key = session.undo()
        if key is None:
            return
        self.toolbar.refresh(session)
        if self._filter_unprocessed:
            visible_key = key if not session.is_processed(key) else None
            self._repopulate_group_list(select_key=visible_key)
            return
        if self._current_group_key() == key:
            self.decision_panel.refresh()
        self._refresh_group_item(key)

    def _on_filter_toggled(self, checked: bool) -> None:
        self._filter_unprocessed = bool(checked)
        self._repopulate_group_list()
        self.toolbar.refresh(self._session)

    def _exec_dialog(self, dialog: QDialog) -> None:
        exec_and_release(dialog)

    def _open_cleanup_list(self) -> None:
        if self._session is None:
            return
        from .cleanup_list_dialog import CleanupListDialog

        self._exec_dialog(CleanupListDialog(self._context, self._session, self))

    # ------------------------------------------------------------------ compare entry (N-10)
    def _update_compare_button(self) -> None:
        count = len(self.decision_panel.checked_files())
        enabled = MIN_COMPARE_IMAGES <= count <= MAX_COMPARE_IMAGES
        self.compare_button.setEnabled(enabled)
        self.compare_button.setToolTip(
            self._t("compare.action_tooltip") if enabled else self._t("compare.action_need")
        )

    def _open_compare_selected(self) -> None:
        checked: list[DecisionFile] = self.decision_panel.checked_files()
        if not MIN_COMPARE_IMAGES <= len(checked) <= MAX_COMPARE_IMAGES:
            return
        files = [
            MediaFile(
                path=Path(file.path),
                relative_path=file.relative_path or Path(file.path).name,
            )
            for file in checked
        ]
        self._exec_dialog(ImageCompareDialog(self._context, files, self))

    # ------------------------------------------------------------------ Qt events
    def _refresh_item_heights(self) -> None:
        if not hasattr(self, "results_list"):
            return
        refresh_wrapped_heights(
            self.results_list,
            min_height=self.GROUP_ROW_MIN_HEIGHT,
            icon_space=self.GROUP_ICON_SPACE,
        )

    def eventFilter(self, watched, event) -> bool:  # Qt override
        if watched is self.results_list.viewport() and event.type() == QEvent.Type.Resize:
            self._refresh_item_heights()
        return super().eventFilter(watched, event)

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._refresh_item_heights()

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self._refresh_item_heights()

    def closeEvent(self, event) -> None:  # Qt override
        self._jobs.shutdown(500)
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._jobs.shutdown(500)
        super().done(result)
