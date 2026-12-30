"""Import preview dialog: choose a source, review proposed roots, then confirm.

The dialog wraps the read-only :func:`preview_import` service.  Analysis runs
through the dialog's ``TaskScope`` so a large source folder never blocks the UI;
the preview itself writes nothing to the catalog.  Only the explicit "confirm
import" action (after a default-No message box) calls :func:`apply_import` and
scans the selected roots.  Importing follows the normal scan semantics: every
direct child of a selected root becomes an item, not just the previewed
candidates.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from PySide6.QtCore import QObject, QRect, QRunnable, QSize, Qt, Signal, Slot
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QListWidgetItem,
    QWidget,
)

from ..errors import to_app_error
from ..import_preview import (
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
from ..tasks.boundary import TaskScope, require_background_thread
from ..tasks.jobs import JobContext, JobManager, JobSpec
from .dialog_base import ToolDialog
from .endfield_polish import polish_endfield
from .features.common.error_presenter import ErrorPresenter, ErrorScope
from .import_preview_dialog_build import ImportPreviewDialogBuildMixin

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

__all__ = ["ImportCommitWorker", "ImportPreviewDialog", "ImportPreviewWorker"]


class _CancelEventLike(Protocol):
    def is_set(self) -> bool: ...

    def set(self) -> None: ...


class _CancelBridge:
    """Let a worker's ``cancel_event`` respond to both local and JobSpec cancels."""

    def __init__(self) -> None:
        self._local = threading.Event()
        self._token_cancelled: Callable[[], bool] | None = None

    def bind_token(self, is_cancelled: Callable[[], bool]) -> None:
        self._token_cancelled = is_cancelled

    def is_set(self) -> bool:
        return self._local.is_set() or (
            self._token_cancelled is not None and self._token_cancelled()
        )

    def set(self) -> None:
        self._local.set()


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
        cancel_event: _CancelEventLike | None = None,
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
        signal: Any
        args: tuple[Any, ...]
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
            signal, args = self.signals.cancelled, ()
        except ImportPreviewError as exc:
            app_error = to_app_error(exc)
            logger.warning(
                "Import preview rejected its input (%s): %s",
                app_error.code,
                app_error.detail or type(exc).__name__,
            )
            signal, args = self.signals.failed, (app_error.detail or type(exc).__name__,)
        except Exception as exc:  # never let a worker exception escape the pool
            app_error = to_app_error(exc)
            logger.warning(
                "Import preview worker failed (%s): %s",
                app_error.code,
                app_error.detail or type(exc).__name__,
            )
            signal, args = self.signals.failed, (app_error.detail or type(exc).__name__,)
        else:
            signal, args = self.signals.finished, (preview,)
        try:
            signal.emit(*args)
        except RuntimeError:
            pass  # the dialog or signal source was already destroyed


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
        cancel_event: _CancelEventLike | None = None,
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
            app_error = to_app_error(exc)
            detail = app_error.detail or type(exc).__name__
            logger.warning("Could not apply the import preview (%s): %s", app_error.code, detail)
            try:
                self.signals.failed.emit(detail)
            except RuntimeError:
                pass
            return
        try:
            self.signals.applied.emit(result)
        except RuntimeError:
            return  # dialog already destroyed; the write itself has completed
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
            app_error = to_app_error(exc)
            detail = app_error.detail or type(exc).__name__
            logger.warning(
                "Could not refresh the import preview after importing (%s): %s",
                app_error.code,
                detail,
            )
            refresh_error = detail
        try:
            self.signals.finished.emit(result, refreshed, refresh_error)
        except RuntimeError:
            pass


class ImportPreviewDialog(ImportPreviewDialogBuildMixin, ToolDialog):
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
        self._task_scope = TaskScope(JobManager(self), self)

        self.setObjectName("importPreviewDialog")
        self.setWindowTitle(self._t("import_preview.title"))
        self.setModal(True)
        self.setMinimumSize(1000, 640)
        self.resize(1260, 860)
        self._build_ui()
        self.register_cleanup(
            lambda: self._task_scope.close(cancel=False), name="import_preview.task_scope"
        )
        self.register_cleanup(self._mark_closing, name="import_preview.closing")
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

    @property
    def preview(self) -> ImportPreview | None:
        """The current in-memory preview, or ``None`` before analyzing."""
        return self._preview

    @property
    def last_result(self) -> ImportCommitResult | None:
        """Outcome of the last confirmed import in this dialog."""
        return self._last_result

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
        bridge = _CancelBridge()
        worker = ImportPreviewWorker(
            source, category, self._library, container_depth=depth, cancel_event=bridge
        )
        self._analysis_worker = worker
        worker.signals.finished.connect(self._on_analysis_finished)
        worker.signals.failed.connect(self._on_analysis_failed)
        worker.signals.cancelled.connect(self._on_analysis_cancelled)
        self._summary_label.setText(t("import_preview.analyzing"))
        self._show_status(t("import_preview.analyzing"))
        self._update_action_buttons()

        def runner(ctx: JobContext) -> None:
            require_background_thread("import_preview_commit")
            bridge.bind_token(ctx.is_cancelled)
            worker.run()

        if not self._task_scope.submit(
            JobSpec("import_preview.analyze", "import_preview_analyze", runner)
        ):
            self._analysis_worker = None
            self._analysis_running = False
            self._on_analysis_cancelled()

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
        ErrorPresenter(self._t).present(
            message,
            scope=ErrorScope.INLINE,
            target=lambda text: self._show_status(text, error=True),
            message_key="import_preview.analyze_failed",
        )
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

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        if hasattr(self, "_roots_list"):
            self._refresh_item_heights()

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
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
        # Closing stays possible during analysis (it cancels the worker).  While
        # a confirmed import is being written it is refused until ``applied``;
        # afterwards it only cancels the read-only refresh.
        self._close_button.setEnabled(not self._importing or self._import_applied)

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
        bridge = _CancelBridge()
        worker = ImportCommitWorker(
            preview,
            selected,
            self._library,
            exe_choices=dict(self._exe_choices),
            cancel_event=bridge,
        )
        self._import_worker = worker
        worker.signals.applied.connect(self._on_import_applied)
        worker.signals.finished.connect(self._on_import_finished)
        worker.signals.failed.connect(self._on_import_failed)
        self._update_action_buttons()
        self._show_status(t("import_preview.importing"))

        def runner(ctx: JobContext) -> None:
            require_background_thread("import_preview_commit")
            bridge.bind_token(ctx.is_cancelled)
            worker.run()

        if not self._task_scope.submit(
            JobSpec(
                "import_preview.commit",
                "import_preview_commit",
                runner,
                preserve_result_on_cancel=True,
            )
        ):
            self._import_worker = None
            self._importing = False
            self._import_applied = False
            self._update_action_buttons()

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
        ErrorPresenter(self._t).present(
            message,
            scope=ErrorScope.INLINE,
            target=lambda text: self._show_status(text, error=True),
            message_key="import_preview.import_failed",
        )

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

    def _cancel_background_work(self) -> None:
        worker = self._analysis_worker
        if worker is not None:
            worker.cancel()
        commit_worker = self._import_worker
        if commit_worker is not None:
            commit_worker.cancel()
        self._task_scope.close(cancel=True)

    def _mark_closing(self) -> None:
        self._closing = True

    def reject(self) -> None:
        if self._importing and not self._import_applied:
            self._show_status(self._t("import_preview.importing"))
            return
        self._closing = True
        self._cancel_background_work()
        super().reject()

    def closeEvent(self, event) -> None:  # Qt override
        if self._importing and not self._import_applied:
            self._show_status(self._t("import_preview.importing"))
            event.ignore()
            return
        self._closing = True
        self._cancel_background_work()
        super().closeEvent(event)
