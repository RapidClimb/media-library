"""Import preview dialog: choose a source, review proposed roots, then confirm.

The dialog wraps the read-only :func:`preview_import` service.  Analysis runs on
a ``QThreadPool`` worker so a large source folder never blocks the UI; the
preview itself writes nothing to the catalog.  Only the explicit "confirm
import" action (after a default-No message box) calls :func:`apply_import` and
scans the selected roots.  Importing follows the normal scan semantics: every
direct child of a selected root becomes an item, not just the previewed
candidates.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRect, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QCloseEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..import_preview import (
    ENGINES,
    ImportCandidate,
    ImportCommitResult,
    ImportPreview,
    ImportPreviewCancelled,
    ImportPreviewError,
    RootProposal,
    apply_import,
    preview_import,
)
from ..library import FOLDER_CATEGORIES
from .dialog_base import ToolDialog
from .dialog_scaffold import EmptyState, WrappedLabel
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import set_button_role
from .paint_kit import text_width
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

__all__ = ["ImportCommitWorker", "ImportPreviewDialog", "ImportPreviewWorker"]


class _PreviewSignals(QObject):
    """Signals emitted from the preview analysis worker thread."""

    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()


class ImportPreviewWorker(QRunnable):
    """Run ``preview_import`` off the UI thread.

    The service is read-only and opens its own short-lived SQLite connections,
    so it is safe to call from the pool.  Any exception is reported through the
    ``failed`` signal instead of escaping into the thread pool.
    """

    def __init__(
        self,
        source_dir: str,
        category: str,
        library,
        *,
        container_depth: int = 1,
        cancel_event: threading.Event | None = None,
    ) -> None:
        super().__init__()
        self.signals = _PreviewSignals()
        self._source_dir = source_dir
        self._category = category
        self._library = library
        self._container_depth = container_depth
        self._cancel_event = cancel_event if cancel_event is not None else threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @Slot()
    def run(self) -> None:
        try:
            preview = preview_import(
                self._source_dir,
                self._category,
                self._library,
                container_depth=self._container_depth,
                cancel=self._cancel_event.is_set,
            )
        except ImportPreviewCancelled:
            logger.info("Import preview analysis cancelled")
            self.signals.cancelled.emit()
        except ImportPreviewError as exc:
            logger.info("Import preview rejected its input: %s", exc)
            self.signals.failed.emit(str(exc) or type(exc).__name__)
        except Exception as exc:  # never let a worker exception escape the pool
            logger.exception("Import preview worker failed")
            self.signals.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.signals.finished.emit(preview)


class _ImportSignals(QObject):
    """Signals emitted from the confirmed-import worker thread."""

    applied = Signal(object)
    finished = Signal(object, object, object)
    failed = Signal(str)


class ImportCommitWorker(QRunnable):
    """Apply a confirmed import and refresh its preview off the UI thread.

    ``apply_import`` still performs its catalog scan synchronously inside the
    pool, so once a confirmed import has started it runs to completion; the
    ``cancel`` event only stops the follow-up read-only preview refresh.  The
    ``applied`` signal fires as soon as the write and scan have returned, and
    ``finished`` carries ``(result, refreshed_preview_or_None, error_or_None)``.
    """

    def __init__(
        self,
        preview: ImportPreview,
        selected_root_paths: list[str],
        library,
        *,
        exe_choices: dict[str, Path] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        super().__init__()
        self.signals = _ImportSignals()
        self._preview = preview
        self._selected = tuple(selected_root_paths)
        self._library = library
        self._exe_choices = dict(exe_choices or {})
        self._cancel_event = cancel_event if cancel_event is not None else threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @Slot()
    def run(self) -> None:
        try:
            result = apply_import(
                self._preview,
                self._selected,
                self._library,
                exe_choices=self._exe_choices or None,
            )
        except Exception as exc:  # never let a worker exception escape the pool
            logger.warning("Could not apply the import preview: %s", exc)
            self.signals.failed.emit(str(exc) or type(exc).__name__)
            return
        self.signals.applied.emit(result)
        refreshed: ImportPreview | None = None
        refresh_error: str | None = None
        try:
            refreshed = preview_import(
                self._preview.source_dir,
                self._preview.category,
                self._library,
                container_depth=self._preview.container_depth,
                cancel=self._cancel_event.is_set,
            )
        except ImportPreviewCancelled:
            logger.info("Import preview refresh cancelled after importing")
        except Exception as exc:
            logger.warning("Could not refresh the import preview after importing: %s", exc)
            refresh_error = str(exc) or type(exc).__name__
        self.signals.finished.emit(result, refreshed, refresh_error)


class ImportPreviewDialog(ToolDialog):
    """Bilingual import preview: roots, candidates, and a confirmed import."""

    def __init__(
        self,
        context: AppContext,
        parent: QWidget | None = None,
        *,
        initial_source: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._library = context.library
        self._preview: ImportPreview | None = None
        self._last_result: ImportCommitResult | None = None
        self._analysis_running = False
        self._analysis_worker: ImportPreviewWorker | None = None
        self._importing = False
        self._import_worker: ImportCommitWorker | None = None
        self._import_applied = False
        self._pending_check_states: dict[str, Qt.CheckState] = {}
        self._pending_root_key: str | None = None
        self._pending_selected: list[str] = []
        self._exe_choices: dict[str, Path] = {}
        self._closing = False

        self.setObjectName("importPreviewDialog")
        self.setWindowTitle(self._t("import_preview.title"))
        self.setModal(True)
        self.setMinimumSize(1000, 640)
        self.resize(1260, 860)
        self._build_ui()
        polish_endfield(self)
        self._fit_field_labels()
        self._update_depth_enabled()
        self._update_action_buttons()
        self._update_summary()
        self._update_selected_count()
        self._center_on_parent(parent)
        self.fit_to_available_screen()
        if initial_source is not None:
            # Layout is complete here. Fill the source and start the regular
            # read-only preview worker; the user still has to confirm import.
            self._source_edit.setText(str(initial_source))
            self._on_analyze()

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setObjectName("importPreviewScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        content.setObjectName("importPreviewContent")
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(12)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        badge = QLabel(t("import_preview.badge"), self)
        badge.setObjectName("eyebrow")
        title = QLabel(t("import_preview.title"), self)
        title.setObjectName("dialogTitle")
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        self._close_button = self._new_button("secondaryButton", self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(8)

        description = WrappedLabel(t("import_preview.description"), self)
        description.setObjectName("dialogDescription")
        layout.addWidget(description)
        layout.addSpacing(8)

        semantics = WrappedLabel(t("import_preview.scan_semantics"), self)
        semantics.setObjectName("dialogHint")
        layout.addWidget(semantics)
        layout.addSpacing(12)

        # Source, category, depth and the analyze action.
        source_row = QHBoxLayout()
        source_row.setSpacing(8)
        self._source_label = QLabel(t("import_preview.source.label"), self)
        self._source_label.setObjectName("fieldLabel")
        source_row.addWidget(self._source_label)
        self._source_edit = QLineEdit(self)
        self._source_edit.setObjectName("importPreviewSourceEdit")
        self._source_edit.setPlaceholderText(t("import_preview.source.placeholder"))
        self._source_edit.setAccessibleName(t("import_preview.source.accessible"))
        self._source_edit.setClearButtonEnabled(True)
        self._source_edit.textChanged.connect(self._on_inputs_changed)
        source_row.addWidget(self._source_edit, 1)
        self._choose_button = self._new_button("secondaryButton", self._on_choose_source)
        source_row.addWidget(self._choose_button)
        layout.addLayout(source_row)
        layout.addSpacing(8)

        options_row = QHBoxLayout()
        options_row.setSpacing(8)
        self._category_label = QLabel(t("import_preview.category.label"), self)
        self._category_label.setObjectName("fieldLabel")
        options_row.addWidget(self._category_label)
        self._category_combo = LanguageComboBox(self)
        self._category_combo.setObjectName("importPreviewCategoryCombo")
        self._category_combo.setMinimumWidth(150)
        for category in FOLDER_CATEGORIES:
            self._category_combo.addItem(t(f"nav.{category}"), category)
        self._category_combo.currentIndexChanged.connect(self._on_inputs_changed)
        options_row.addWidget(self._category_combo)
        options_row.addSpacing(12)
        self._depth_label = QLabel(t("import_preview.depth.label"), self)
        self._depth_label.setObjectName("fieldLabel")
        options_row.addWidget(self._depth_label)
        self._depth_spin = QSpinBox(self)
        self._depth_spin.setObjectName("importPreviewDepthSpin")
        self._depth_spin.setFixedHeight(34)
        self._depth_spin.setMinimumWidth(76)
        self._depth_spin.setRange(0, 4)
        self._depth_spin.setValue(1)
        self._depth_spin.setToolTip(t("import_preview.depth.tooltip"))
        self._depth_spin.valueChanged.connect(self._on_inputs_changed)
        options_row.addWidget(self._depth_spin)
        options_row.addStretch(1)
        self._analyze_button = self._new_button("primaryButton", self._on_analyze)
        options_row.addWidget(self._analyze_button)
        layout.addLayout(options_row)
        layout.addSpacing(12)

        self._summary_label = QLabel(self)
        self._summary_label.setObjectName("importPreviewSummary")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(24)

        # Left column: proposed roots with checkable rows.
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(self._new_section_heading(t("import_preview.roots.heading")))
        roots_hint = QLabel(t("import_preview.roots.hint"), self)
        roots_hint.setObjectName("importPreviewRootsHint")
        roots_hint.setWordWrap(True)
        set_text_tone(roots_hint, "muted")
        left.addWidget(roots_hint)
        self._roots_list = self._new_list("importPreviewRootsList", 140)
        self._roots_list.currentRowChanged.connect(self._on_root_selected)
        self._roots_list.itemChanged.connect(self._on_root_item_changed)
        self._roots_empty = EmptyState(
            self._t("import_preview.roots.empty_title"),
            self._t("import_preview.roots.empty_body"),
            self,
        )
        self._roots_stack = QStackedWidget(self)
        self._roots_stack.setObjectName("importPreviewRootsStack")
        self._roots_stack.addWidget(self._roots_empty)
        self._roots_stack.addWidget(self._roots_list)
        self._roots_stack.setCurrentWidget(self._roots_empty)
        left.addWidget(self._roots_stack, 1)
        root_actions = QHBoxLayout()
        root_actions.setSpacing(8)
        self._select_all_button = self._new_button("secondaryButton", self._on_select_all)
        root_actions.addWidget(self._select_all_button)
        self._select_none_button = self._new_button("secondaryButton", self._on_select_none)
        root_actions.addWidget(self._select_none_button)
        root_actions.addStretch(1)
        self._selected_roots_label = QLabel(self)
        self._selected_roots_label.setObjectName("importPreviewSelectedRoots")
        left.addLayout(root_actions)
        left.addWidget(self._selected_roots_label, 0, Qt.AlignmentFlag.AlignRight)
        body.addLayout(left, 1)

        # Right column: candidates of the selected root.
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self._new_section_heading(t("import_preview.candidates.heading")))
        self._candidates_hint_label = QLabel(self)
        self._candidates_hint_label.setObjectName("importPreviewCandidatesHint")
        self._candidates_hint_label.setWordWrap(True)
        set_text_tone(self._candidates_hint_label, "muted")
        right.addWidget(self._candidates_hint_label)
        self._candidates_list = self._new_list("importPreviewCandidatesList", 140)
        self._candidates_list.currentRowChanged.connect(self._on_candidate_selected)
        self._candidates_empty = EmptyState(
            self._t("import_preview.candidates.empty_title"),
            self._t("import_preview.candidates.empty_body"),
            self,
        )
        self._candidates_stack = QStackedWidget(self)
        self._candidates_stack.setObjectName("importPreviewCandidatesStack")
        self._candidates_stack.addWidget(self._candidates_empty)
        self._candidates_stack.addWidget(self._candidates_list)
        self._candidates_stack.setCurrentWidget(self._candidates_empty)
        right.addWidget(self._candidates_stack, 1)
        self._exe_row = QWidget(self)
        exe_layout = QHBoxLayout(self._exe_row)
        exe_layout.setContentsMargins(0, 0, 0, 0)
        exe_layout.setSpacing(8)
        self._exe_label = QLabel(self._exe_row)
        self._exe_label.setObjectName("fieldLabel")
        exe_layout.addWidget(self._exe_label)
        self._exe_combo = LanguageComboBox(self._exe_row)
        self._exe_combo.setObjectName("importPreviewExeCombo")
        self._exe_combo.setMinimumWidth(200)
        self._exe_combo.currentIndexChanged.connect(self._on_exe_combo_changed)
        exe_layout.addWidget(self._exe_combo)
        exe_layout.addStretch(1)
        self._exe_reason_label = QLabel(self._exe_row)
        self._exe_reason_label.setObjectName("importPreviewExeReason")
        set_text_tone(self._exe_reason_label, "muted")
        exe_layout.addWidget(self._exe_reason_label)
        self._exe_row.hide()
        right.addWidget(self._exe_row)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        layout.addSpacing(8)

        self._status_label = QLabel(self)
        self._status_label.setObjectName("importPreviewStatus")
        self._status_label.setWordWrap(True)
        self._status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_text_tone(self._status_label, "muted")
        layout.addWidget(self._status_label)
        layout.addSpacing(4)
        hint = QLabel(t("import_preview.hint"), self)
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self._confirm_button = self._new_button("secondaryButton", self._on_confirm_import)
        footer.addWidget(self._confirm_button)
        layout.addLayout(footer)

        self._close_button.setText(t("import_preview.close"))
        self._choose_button.setText(t("import_preview.source.choose"))
        self._depth_label.setBuddy(self._depth_spin)
        self._select_all_button.setText(t("import_preview.roots.select_all"))
        self._select_none_button.setText(t("import_preview.roots.select_none"))
        self._confirm_button.setText(t("import_preview.confirm"))
        self._analyze_button.setText(t("import_preview.analyze"))
        self._candidates_hint_label.setText(t("import_preview.candidates.hint_none"))
        self._roots_list.setAccessibleName(t("import_preview.roots.heading"))
        self._candidates_list.setAccessibleName(t("import_preview.candidates.heading"))

    @staticmethod
    def _fit_label_width(label: QLabel) -> None:
        text = label.text()
        if text:
            label.setMinimumWidth(text_width(text, label.font()) + 4)

    def _fit_field_labels(self) -> None:
        for label in (self._source_label, self._category_label, self._depth_label):
            self._fit_label_width(label)

    # ------------------------------------------------------------------ preview state
    @property
    def preview(self) -> ImportPreview | None:
        """The current in-memory preview, or ``None`` before analyzing."""
        return self._preview

    @property
    def last_result(self) -> ImportCommitResult | None:
        """Outcome of the last confirmed import in this dialog."""
        return self._last_result

    def _root_display_name(self, root: RootProposal) -> str:
        return root.path.name or str(root.path)

    def _status_text(self, status: str) -> str:
        return self._t(f"import_preview.candidate.status.{status}")

    def _engine_text(self, engine: str) -> str:
        if engine in ENGINES:
            return self._t(f"import_preview.engine.{engine}")
        return engine

    def _root_text(self, root: RootProposal) -> str:
        root_state = (
            self._t("import_preview.roots.state.existing")
            if root.existing
            else self._t("import_preview.roots.state.new")
        )
        return self._t(
            "import_preview.roots.entry",
            name=self._root_display_name(root),
            root_state=root_state,
            candidates=root.candidate_count,
            new=root.new_candidate_count,
            existing=root.existing_candidate_count,
            path=str(root.path),
        )

    def _reason_texts(self, reasons: tuple[str, ...]) -> str:
        return " / ".join(self._t(f"import_preview.exe_reason.{reason}") for reason in reasons)

    def _chosen_exe(self, candidate: ImportCandidate) -> Path | None:
        return self._exe_choices.get(str(candidate.path)) or candidate.suggested_exe

    def _candidate_text(self, candidate: ImportCandidate, chosen_exe: Path | None = None) -> str:
        t = self._t
        lines = [
            t(
                "import_preview.candidate.title",
                name=candidate.name,
                status=self._status_text(candidate.status),
            ),
            t("import_preview.candidate.path", path=str(candidate.path)),
        ]
        kind = (
            t("import_preview.candidate.kind.folder")
            if candidate.kind == "folder"
            else candidate.kind
        )
        lines.append(t("import_preview.candidate.kind", kind=kind))
        if candidate.engine is not None:
            lines.append(
                t("import_preview.candidate.engine", engine=self._engine_text(candidate.engine))
            )
            if candidate.engine_markers:
                lines.append(
                    t(
                        "import_preview.candidate.markers",
                        markers=", ".join(candidate.engine_markers),
                    )
                )
        if candidate.engine is not None or candidate.exe_candidates:
            display_exe = chosen_exe or candidate.suggested_exe
            exe = (
                display_exe.name
                if display_exe is not None
                else t("import_preview.candidate.exe_none")
            )
            lines.append(t("import_preview.candidate.suggested_exe", exe=exe))
            if display_exe is not None:
                reasons = candidate.reasons_for_exe(display_exe)
                if reasons:
                    lines.append(
                        t(
                            "import_preview.candidate.exe_reasons",
                            reasons=self._reason_texts(reasons),
                        )
                    )
            if candidate.needs_exe_choice:
                lines.append(
                    t(
                        "import_preview.candidate.exe_choice",
                        count=len(candidate.exe_candidates),
                        names=", ".join(path.name for path in candidate.exe_candidates),
                    )
                )
            elif candidate.engine is not None and not candidate.exe_candidates:
                lines.append(t("import_preview.candidate.no_exe"))
        if candidate.is_archive:
            lines.append(t("import_preview.candidate.archive"))
        if candidate.existing:
            item_id = candidate.existing_item_id if candidate.existing_item_id is not None else "—"
            lines.append(t("import_preview.candidate.existing", item_id=item_id))
        if candidate.excluded_exes:
            lines.append(
                t(
                    "import_preview.candidate.excluded",
                    names=", ".join(path.name for path in candidate.excluded_exes),
                )
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------ input handling
    def _update_depth_enabled(self) -> None:
        busy = self._analysis_running or self._importing
        category = self._category_combo.currentData()
        is_games = category == "games"
        self._depth_spin.setEnabled(not busy and is_games)
        self._depth_label.setEnabled(not busy and is_games)

    def _on_choose_source(self) -> None:
        start = self._source_edit.text().strip()
        if not start or not Path(start).is_dir():
            home = getattr(self._context, "paths", None)
            start = str(home.home) if home is not None else str(Path.home())
        folder = QFileDialog.getExistingDirectory(
            self,
            self._t("import_preview.source.choose_title"),
            start,
            QFileDialog.Option.ShowDirsOnly,
        )
        if folder:
            self._source_edit.setText(folder)

    def _on_inputs_changed(self, *_args) -> None:
        if self._analysis_running or self._importing:
            return
        self._update_depth_enabled()
        had_preview = self._preview is not None
        had_result = self._last_result is not None
        if not had_preview and not had_result:
            self._update_action_buttons()
            return
        self._clear_preview()
        self._show_status(self._t("import_preview.inputs_changed"))

    def _sync_empty_states(self) -> None:
        """Show the designed empty state while a preview list has no rows."""
        if not hasattr(self, "_roots_stack"):
            return
        self._roots_stack.setCurrentWidget(
            self._roots_list if self._roots_list.count() else self._roots_empty
        )
        self._candidates_stack.setCurrentWidget(
            self._candidates_list if self._candidates_list.count() else self._candidates_empty
        )

    def _clear_preview(self, *, keep_result: bool = False) -> None:
        self._preview = None
        if not keep_result:
            self._last_result = None
        self._roots_list.blockSignals(True)
        self._roots_list.clear()
        self._roots_list.blockSignals(False)
        self._candidates_list.clear()
        self._exe_choices.clear()
        self._exe_row.hide()
        self._candidates_hint_label.setText(self._t("import_preview.candidates.hint_none"))
        self._summary_label.setText(self._t("import_preview.summary.none"))
        self._selected_roots_label.setText(
            self._t("import_preview.roots.selected", selected=0, total=0)
        )
        self._fit_label_width(self._selected_roots_label)
        self._sync_empty_states()
        self._update_action_buttons()

    # ------------------------------------------------------------------ analysis worker
    def _on_analyze(self) -> None:
        if self._analysis_running or self._importing:
            return
        t = self._t
        source = self._source_edit.text().strip()
        if not source:
            self._show_status(t("import_preview.need_source"), error=True)
            return
        category = self._category_combo.currentData()
        if not isinstance(category, str) or category not in FOLDER_CATEGORIES:
            return
        depth = int(self._depth_spin.value())
        self._clear_preview()
        self._analysis_running = True
        worker = ImportPreviewWorker(source, category, self._library, container_depth=depth)
        self._analysis_worker = worker
        worker.signals.finished.connect(self._on_analysis_finished)
        worker.signals.failed.connect(self._on_analysis_failed)
        worker.signals.cancelled.connect(self._on_analysis_cancelled)
        self._summary_label.setText(t("import_preview.analyzing"))
        self._show_status(t("import_preview.analyzing"))
        self._update_action_buttons()
        QThreadPool.globalInstance().start(worker)

    @Slot(object)
    def _on_analysis_finished(self, preview: object) -> None:
        self._analysis_worker = None
        self._analysis_running = False
        if self._closing or not self._alive():
            return
        t = self._t
        if not isinstance(preview, ImportPreview):
            self._summary_label.setText(t("import_preview.summary.none"))
            self._show_status(t("import_preview.analyze_failed_unexpected"), error=True)
            self._update_action_buttons()
            return
        self._preview = preview
        self._populate_roots()
        self._update_summary()
        self._update_action_buttons()
        if preview.roots:
            self._show_status(
                t(
                    "import_preview.analyzed",
                    roots=preview.root_count,
                    candidates=preview.candidate_count,
                )
            )
        else:
            self._show_status(t("import_preview.analyzed_empty"), error=True)

    @Slot(str)
    def _on_analysis_failed(self, message: str) -> None:
        self._analysis_worker = None
        self._analysis_running = False
        if self._closing or not self._alive():
            return
        self._summary_label.setText(self._t("import_preview.summary.none"))
        self._show_status(self._t("import_preview.analyze_failed", detail=message), error=True)
        self._update_action_buttons()

    @Slot()
    def _on_analysis_cancelled(self) -> None:
        self._analysis_worker = None
        self._analysis_running = False
        if self._closing or not self._alive():
            return
        self._summary_label.setText(self._t("import_preview.summary.none"))
        self._show_status(self._t("import_preview.summary.none"))
        self._update_action_buttons()

    # ------------------------------------------------------------------ populating lists
    def _wrapped_item_height(self, view, text: str) -> int:
        metrics = view.fontMetrics()
        width = max(160, view.viewport().width() - 32)
        height = 0
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        for paragraph in text.split("\n") or [""]:
            bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, paragraph)
            height += max(metrics.lineSpacing(), bounds.height())
        return height + 12

    def _apply_item_height(self, view, item: QListWidgetItem) -> None:
        item.setSizeHint(QSize(0, self._wrapped_item_height(view, item.text())))

    def _refresh_item_heights(self) -> None:
        for row in range(self._roots_list.count()):
            item = self._roots_list.item(row)
            if item is not None:
                self._apply_item_height(self._roots_list, item)
        for row in range(self._candidates_list.count()):
            item = self._candidates_list.item(row)
            if item is not None:
                self._apply_item_height(self._candidates_list, item)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if hasattr(self, "_roots_list"):
            self._refresh_item_heights()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if hasattr(self, "_roots_list"):
            self._refresh_item_heights()

    def _populate_roots(
        self,
        *,
        check_states: dict[str, Qt.CheckState] | None = None,
        select_key: str | None = None,
    ) -> None:
        preview = self._preview
        self._roots_list.blockSignals(True)
        self._roots_list.clear()
        row_to_select = -1
        if preview is not None:
            for index, root in enumerate(preview.roots):
                key = str(root.path)
                state = (
                    check_states.get(key, Qt.CheckState.Checked)
                    if check_states is not None
                    else Qt.CheckState.Checked
                )
                item = QListWidgetItem(self._root_text(root))
                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(str(root.path))
                item.setCheckState(state)
                self._apply_item_height(self._roots_list, item)
                self._roots_list.addItem(item)
                if select_key is not None and key == select_key:
                    row_to_select = index
        self._roots_list.blockSignals(False)
        if row_to_select < 0:
            row_to_select = 0 if self._roots_list.count() else -1
        row = row_to_select
        self._roots_list.setCurrentRow(row)
        if row < 0:
            self._on_root_selected(-1)
        self._sync_empty_states()
        self._update_selected_count()
        self._update_action_buttons()

    def _on_root_selected(self, _row: int) -> None:
        root = self._selected_root()
        if root is None:
            self._candidates_list.clear()
            self._candidates_hint_label.setText(self._t("import_preview.candidates.hint_none"))
            self._sync_empty_states()
            return
        self._populate_candidates(root)

    def _populate_candidates(self, root: RootProposal) -> None:
        t = self._t
        self._candidates_list.blockSignals(True)
        self._candidates_list.clear()
        for candidate in root.candidates:
            item = QListWidgetItem(self._candidate_text(candidate, self._chosen_exe(candidate)))
            item.setData(Qt.ItemDataRole.UserRole, candidate.relative_path)
            item.setToolTip(str(candidate.path))
            self._apply_item_height(self._candidates_list, item)
            self._candidates_list.addItem(item)
        self._candidates_list.blockSignals(False)
        self._sync_empty_states()
        self._on_candidate_selected(-1)
        if root.candidates:
            self._candidates_hint_label.setText(
                t(
                    "import_preview.candidates.hint",
                    name=self._root_display_name(root),
                    count=root.candidate_count,
                    new=root.new_candidate_count,
                    existing=root.existing_candidate_count,
                )
            )
        else:
            self._candidates_hint_label.setText(t("import_preview.candidates.empty"))

    def _on_candidate_selected(self, row: int) -> None:
        root = self._selected_root()
        if root is None or not 0 <= row < len(root.candidates):
            self._exe_row.hide()
            return
        candidate = root.candidates[row]
        if not candidate.exe_candidates:
            self._exe_row.hide()
            return
        self._exe_label.setText(self._t("import_preview.candidate.choose_exe"))
        self._fit_label_width(self._exe_label)
        self._exe_combo.blockSignals(True)
        self._exe_combo.clear()
        selected_index = 0
        chosen = self._chosen_exe(candidate)
        for index, executable in enumerate(candidate.exe_candidates):
            self._exe_combo.addItem(executable.name, str(executable))
            if chosen is not None and executable == chosen:
                selected_index = index
        self._exe_combo.setCurrentIndex(selected_index)
        self._exe_combo.setAccessibleName(self._t("import_preview.candidate.choose_exe"))
        self._exe_combo.setToolTip(self._t("import_preview.candidate.choose_exe_tooltip"))
        self._exe_combo.blockSignals(False)
        self._update_exe_reason(candidate, candidate.exe_candidates[selected_index])
        self._exe_row.show()

    def _update_exe_reason(self, candidate: ImportCandidate, executable: Path) -> None:
        reasons = candidate.reasons_for_exe(executable)
        self._exe_reason_label.setText(
            self._t("import_preview.candidate.exe_reasons", reasons=self._reason_texts(reasons))
            if reasons
            else ""
        )

    def _on_exe_combo_changed(self, index: int) -> None:
        root = self._selected_root()
        row = self._candidates_list.currentRow()
        if root is None or not 0 <= row < len(root.candidates):
            return
        candidate = root.candidates[row]
        data = self._exe_combo.itemData(index)
        if not isinstance(data, str):
            return
        executable = Path(data)
        self._exe_choices[str(candidate.path)] = executable
        item = self._candidates_list.item(row)
        if item is not None:
            item.setText(self._candidate_text(candidate, executable))
            self._apply_item_height(self._candidates_list, item)
        self._update_exe_reason(candidate, executable)

    def _on_root_item_changed(self, _item: QListWidgetItem) -> None:
        self._update_selected_count()

    def _selected_root(self) -> RootProposal | None:
        item = self._roots_list.currentItem()
        if item is None or self._preview is None:
            return None
        key = item.data(Qt.ItemDataRole.UserRole)
        return next((root for root in self._preview.roots if str(root.path) == key), None)

    def _selected_root_paths(self) -> list[str]:
        paths: list[str] = []
        for row in range(self._roots_list.count()):
            item = self._roots_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                key = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(key, str):
                    paths.append(key)
        return paths

    def _on_select_all(self) -> None:
        self._set_all_roots_checked(True)

    def _on_select_none(self) -> None:
        self._set_all_roots_checked(False)

    def _set_all_roots_checked(self, checked: bool) -> None:
        if self._analysis_running or self._importing:
            return
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self._roots_list.blockSignals(True)
        for row in range(self._roots_list.count()):
            self._roots_list.item(row).setCheckState(state)
        self._roots_list.blockSignals(False)
        self._update_selected_count()

    def _update_selected_count(self) -> None:
        total = self._preview.root_count if self._preview is not None else 0
        self._selected_roots_label.setText(
            self._t(
                "import_preview.roots.selected",
                selected=len(self._selected_root_paths()),
                total=total,
            )
        )
        self._fit_label_width(self._selected_roots_label)

    def _update_summary(self) -> None:
        t = self._t
        preview = self._preview
        if preview is None:
            self._summary_label.setText(t("import_preview.summary.none"))
            return
        self._summary_label.setText(
            t(
                "import_preview.summary",
                roots=preview.root_count,
                new_roots=preview.new_root_count,
                existing_roots=preview.existing_root_count,
                candidates=preview.candidate_count,
                new_candidates=preview.new_candidate_count,
                existing_candidates=preview.existing_candidate_count,
                needs_choice=preview.needs_exe_choice_count,
                no_exe=preview.no_exe_count,
            )
        )

    def _update_action_buttons(self) -> None:
        busy = self._analysis_running or self._importing
        for widget in (self._source_edit, self._choose_button, self._category_combo):
            widget.setEnabled(not busy)
        self._update_depth_enabled()
        self._analyze_button.setEnabled(not busy)
        self._analyze_button.setText(
            self._t("import_preview.analyzing")
            if self._analysis_running
            else self._t("import_preview.analyze")
        )
        has_preview = self._preview is not None and bool(self._preview.roots)
        self._select_all_button.setEnabled(not busy and has_preview)
        self._select_none_button.setEnabled(not busy and has_preview)
        self._confirm_button.setEnabled(not busy and has_preview)
        # RV-11: one primary per dialog.  分析预览 owns it until a preview
        # exists; 确认导入 then becomes the single primary action.
        set_button_role(self._analyze_button, "secondaryButton" if has_preview else "primaryButton")
        set_button_role(self._confirm_button, "primaryButton" if has_preview else "secondaryButton")
        # Closing stays possible during analysis (it cancels the worker).  While
        # a confirmed import is being written it is refused until ``applied``;
        # afterwards it only cancels the read-only refresh.
        self._close_button.setEnabled(not self._importing or self._import_applied)

    # ------------------------------------------------------------------ import
    def _on_confirm_import(self) -> None:
        if self._analysis_running or self._importing:
            return
        t = self._t
        preview = self._preview
        if preview is None:
            self._show_status(t("import_preview.need_preview"), error=True)
            return
        selected = self._selected_root_paths()
        if not selected:
            self._show_status(t("import_preview.need_selection"), error=True)
            return
        selected_set = set(selected)
        chosen = [root for root in preview.roots if str(root.path) in selected_set]
        if not chosen:
            self._show_status(t("import_preview.need_selection"), error=True)
            return
        new_roots = sum(1 for root in chosen if not root.existing)
        existing_roots = len(chosen) - new_roots
        root_list = "\n".join(f" / {root.path}" for root in chosen)
        candidates = sum(root.candidate_count for root in chosen)
        if not self._confirm(
            t("import_preview.confirm.title"),
            t(
                "import_preview.confirm.text",
                category=t(f"nav.{preview.category}"),
                roots=len(chosen),
                new_roots=new_roots,
                existing_roots=existing_roots,
                candidates=candidates,
                root_list=root_list,
            ),
        ):
            self._show_status(t("import_preview.confirm.declined"))
            return
        self._pending_check_states = self._root_check_states()
        self._pending_root_key = self._current_root_key()
        self._pending_selected = list(selected)
        self._last_result = None
        self._import_applied = False
        self._importing = True
        worker = ImportCommitWorker(
            preview, selected, self._library, exe_choices=dict(self._exe_choices)
        )
        self._import_worker = worker
        worker.signals.applied.connect(self._on_import_applied)
        worker.signals.finished.connect(self._on_import_finished)
        worker.signals.failed.connect(self._on_import_failed)
        self._update_action_buttons()
        self._show_status(t("import_preview.importing"))
        QThreadPool.globalInstance().start(worker)

    def _root_check_states(self) -> dict[str, Qt.CheckState]:
        states: dict[str, Qt.CheckState] = {}
        for row in range(self._roots_list.count()):
            item = self._roots_list.item(row)
            key = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(key, str):
                states[key] = item.checkState()
        return states

    def _current_root_key(self) -> str | None:
        item = self._roots_list.currentItem()
        if item is None:
            return None
        key = item.data(Qt.ItemDataRole.UserRole)
        return key if isinstance(key, str) else None

    def _reset_import_context(self) -> None:
        self._pending_check_states = {}
        self._pending_root_key = None
        self._pending_selected = []

    @Slot(object)
    def _on_import_applied(self, result: object) -> None:
        """The catalog write and scan returned; only the refresh is still running."""
        if self._closing or not self._alive():
            return
        if not isinstance(result, ImportCommitResult):
            return
        self._import_applied = True
        self._last_result = result
        self._update_action_buttons()

    @Slot(object, object, object)
    def _on_import_finished(self, result: object, preview: object, refresh_error: object) -> None:
        self._import_worker = None
        self._importing = False
        self._import_applied = False
        if self._closing or not self._alive():
            self._reset_import_context()
            return
        previous_check_states = self._pending_check_states
        current_root_key = self._pending_root_key
        selected_set = set(self._pending_selected)
        self._reset_import_context()
        if not isinstance(result, ImportCommitResult):
            self._update_action_buttons()
            self._show_status(
                self._t("import_preview.import_failed", detail="Unexpected result"), error=True
            )
            return
        self._last_result = result
        t = self._t
        if isinstance(preview, ImportPreview):
            self._preview = preview
            # Keep what the user unticked before importing; only roots that were
            # both selected and are now existing become Unchecked.
            check_states = {
                str(root.path): (
                    Qt.CheckState.Unchecked
                    if str(root.path) in selected_set and root.existing
                    else previous_check_states.get(str(root.path), Qt.CheckState.Checked)
                )
                for root in preview.roots
            }
            self._populate_roots(check_states=check_states, select_key=current_root_key)
            self._update_summary()
            self._update_action_buttons()
            if not preview.roots:
                self._summary_label.setText(t("import_preview.analyzed_empty"))
        else:
            # The write succeeded but the preview could not be refreshed (or the
            # refresh was cancelled on close): drop the stale preview, keep the
            # import outcome until the user changes an input.
            self._clear_preview(keep_result=True)
        self._update_action_buttons()
        self._show_result(result)

    @Slot(str)
    def _on_import_failed(self, message: str) -> None:
        self._import_worker = None
        self._importing = False
        self._import_applied = False
        self._reset_import_context()
        if self._closing or not self._alive():
            return
        self._last_result = None
        self._update_action_buttons()
        self._show_status(self._t("import_preview.import_failed", detail=message), error=True)

    def _show_result(self, result: ImportCommitResult) -> None:
        t = self._t
        lines = [
            t(
                "import_preview.done",
                added_roots=result.added_roots,
                reused_roots=result.reused_roots,
                added_items=result.added_items,
                existing_items=result.existing_items,
                indexed_items=result.indexed_items,
                failed_roots=result.failed_roots,
                skipped_roots=result.skipped_roots,
            )
        ]
        if result.game_actions_created:
            lines.append(t("import_preview.done.game_actions", count=result.game_actions_created))
        lines.extend(
            t(
                "import_preview.failure.detail",
                path=failure.root_path or "—",
                message=failure.message,
            )
            for failure in result.failures
        )
        self._show_status("\n".join(lines), error=bool(result.failures))

    # ------------------------------------------------------------------ closing
    def _cancel_background_work(self) -> None:
        worker = self._analysis_worker
        if worker is not None:
            worker.cancel()
        commit_worker = self._import_worker
        if commit_worker is not None:
            commit_worker.cancel()

    def reject(self) -> None:
        if self._importing and not self._import_applied:
            self._show_status(self._t("import_preview.importing"))
            return
        self._closing = True
        self._cancel_background_work()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        if self._importing and not self._import_applied:
            self._show_status(self._t("import_preview.importing"))
            event.ignore()
            return
        self._closing = True
        self._cancel_background_work()
        super().closeEvent(event)
