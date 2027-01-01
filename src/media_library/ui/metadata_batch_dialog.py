"""Batch multi-source metadata matching with explicit per-item confirmation."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ..metadata import MetadataCandidate, MetadataQuery, MetadataValidationError
from ..metadata.providers import provider_available
from ..tasks.boundary import TaskScope, require_background_thread
from ..tasks.jobs import JobContext, JobManager, JobSpec
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .paint_kit import text_width

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)
MAX_BATCH_ITEMS = 30
ALL_ONLINE_SOURCE = "__all_online__"


class MetadataBatchDialog(CenteredDialog):
    """Query several items, compare candidates and bind only what the user confirms."""

    batch_item_started = Signal(int)
    batch_item_finished = Signal(int, object, str)
    batch_finished = Signal()

    def __init__(
        self,
        context: AppContext,
        items: list[LibraryItem],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._matcher = context.metadata_matcher
        self._items = list(items)[:MAX_BATCH_ITEMS]
        self._queries: dict[int, str] = {
            index: (item.effective_title or item.title or item.name)
            for index, item in enumerate(self._items)
        }
        self._results: dict[int, list[MetadataCandidate]] = {}
        self._errors: dict[int, str] = {}
        self._statuses: dict[int, str] = dict.fromkeys(range(len(self._items)), "pending")
        self._bound: set[int] = set()
        self._binding_outcomes: dict[int, str] = {}
        self._running = False
        self._finished_count = 0
        self._pending_count = 0
        self._cancel_event = threading.Event()
        self._provider_names: dict[str, str] = {
            status.provider_id: status.display_name for status in self._matcher.registry.statuses()
        }
        self._online = [
            provider
            for provider in self._matcher.registry.providers()
            if provider.online_lookup_enabled and provider_available(provider)
        ]
        self.setObjectName("metadataBatchDialog")
        self.setWindowTitle(self._t("metadata.batch.title"))
        self.setModal(True)
        self.setMinimumSize(900, 640)
        self.resize(1020, 740)
        self._build_ui()
        polish_endfield(self)
        self._source_label.setMinimumWidth(
            text_width(self._source_label.text(), self._source_label.font()) + 4
        )
        self.batch_item_started.connect(self._on_item_started)
        self.batch_item_finished.connect(self._on_item_finished)
        self.batch_finished.connect(self._on_batch_finished)
        self._batch_scope = TaskScope(JobManager(self), self)
        self._batch_scope.succeeded.connect(self._on_batch_scope_done)
        self._batch_scope.cancelled.connect(self._on_batch_scope_cancelled)
        if self._items:
            self._item_list.setCurrentRow(0)
        self._on_current_item_changed()
        self.register_cleanup(self._shutdown_batch_scope, name="metadata_batch.cancel")

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(0)
        intro_text = t("metadata.batch.intro", limit=MAX_BATCH_ITEMS)
        self._header = DialogHeader(
            self,
            eyebrow=t("metadata.batch.badge"),
            title=t("metadata.batch.title"),
            description=intro_text,
        )
        self._header.add_to(outer)
        outer.addSpacing(12)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self._source_label = QLabel(t("metadata.batch.source"), self)
        self._source_label.setObjectName("detailKey")
        controls.addWidget(self._source_label)
        self._source_combo = QComboBox(self)
        self._source_combo.setObjectName("categoryCombo")
        if self._online:
            self._source_combo.addItem(t("metadata.source.all_online"), ALL_ONLINE_SOURCE)
        else:
            self._source_combo.addItem(t("metadata.batch.no_source"), ALL_ONLINE_SOURCE)
        for provider in self._online:
            self._source_combo.addItem(
                self._provider_names.get(provider.provider_id, provider.provider_id),
                provider.provider_id,
            )
        controls.addWidget(self._source_combo)
        self._start_button = QPushButton(t("metadata.batch.start"), self)
        self._start_button.setObjectName("primaryButton")
        self._start_button.clicked.connect(self._start_batch)
        controls.addWidget(self._start_button)
        self._stop_button = QPushButton(t("metadata.batch.stop"), self)
        self._stop_button.setObjectName("secondaryButton")
        self._stop_button.setEnabled(False)
        self._stop_button.clicked.connect(self._stop_batch)
        controls.addWidget(self._stop_button)
        controls.addStretch(1)
        outer.addLayout(controls)
        outer.addSpacing(8)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(12)
        self._progress_label = QLabel(t("metadata.batch.progress_idle"), self)
        self._progress_label.setObjectName("metadataProgressLabel")
        progress_row.addWidget(self._progress_label, 1)
        self._progress = QProgressBar(self)
        self._progress.setObjectName("metadataProgress")
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(8)
        self._progress.setMinimumWidth(200)
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setVisible(False)
        progress_row.addWidget(self._progress)
        outer.addLayout(progress_row)
        outer.addSpacing(8)

        body = QHBoxLayout()
        body.setSpacing(16)
        self._item_list = QListWidget(self)
        self._item_list.setObjectName("candidateList")
        self._item_list.setFixedWidth(300)
        self._item_list.setWordWrap(True)
        for index, item in enumerate(self._items):
            entry = QListWidgetItem(self._row_text(index))
            entry.setData(Qt.ItemDataRole.UserRole, index)
            entry.setToolTip(item.full_path)
            self._item_list.addItem(entry)
        self._item_list.currentRowChanged.connect(self._on_current_item_changed)
        body.addWidget(self._item_list)

        right = QVBoxLayout()
        right.setSpacing(8)
        query_label = QLabel(t("metadata.batch.query"), self)
        query_label.setObjectName("detailKey")
        right.addWidget(query_label)
        self._query_edit = QLineEdit(self)
        self._query_edit.setObjectName("metadataLookupInput")
        self._query_edit.setMaxLength(300)
        self._query_edit.textEdited.connect(self._on_query_edited)
        right.addWidget(self._query_edit)
        self._status_label = QLabel("", self)
        self._status_label.setObjectName("metadataStatus")
        self._status_label.setWordWrap(True)
        right.addWidget(self._status_label)
        right.addSpacing(4)
        self._candidate_list = QListWidget(self)
        self._candidate_list.setObjectName("candidateList")
        self._candidate_list.setWordWrap(True)
        self._candidate_list.currentRowChanged.connect(self._update_bind_button)
        right.addWidget(self._candidate_list, 1)
        bind_row = QHBoxLayout()
        bind_row.setSpacing(8)
        self._bind_button = QPushButton(t("metadata.batch.bind"), self)
        self._bind_button.setObjectName("primaryButton")
        self._bind_button.setEnabled(False)
        self._bind_button.clicked.connect(self._bind_selected_candidate)
        bind_row.addWidget(self._bind_button)
        self._retry_button = QPushButton(t("metadata.batch.requery_current"), self)
        self._retry_button.setObjectName("secondaryButton")
        self._retry_button.clicked.connect(self._requery_current)
        bind_row.addWidget(self._retry_button)
        bind_row.addStretch(1)
        right.addLayout(bind_row)
        self._hint_label = QLabel(t("metadata.batch.bind_hint"), self)
        self._hint_label.setObjectName("metadataHint")
        self._hint_label.setWordWrap(True)
        right.addWidget(self._hint_label)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        outer.addSpacing(8)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self._close_button = QPushButton(t("metadata.batch.close"), self)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.clicked.connect(self.accept)
        footer.addWidget(self._close_button)
        outer.addLayout(footer)

    # ------------------------------------------------------------------ status helpers
    def _status_text(self, index: int) -> str:
        t = self._t
        status = self._statuses.get(index, "pending")
        if status == "running":
            return t("metadata.batch.status.running")
        if status == "error":
            return t("metadata.batch.status.error")
        if status == "empty":
            return t("metadata.batch.status.empty")
        if status in {"done", "bound"}:
            suffix = t("metadata.batch.status.bound") if status == "bound" else ""
            count = len(self._results.get(index, []))
            return t("metadata.batch.status.found", count=count) + suffix
        return t("metadata.batch.status.pending")

    def _row_text(self, index: int) -> str:
        if index < 0 or index >= len(self._items):
            return ""
        item = self._items[index]
        marker = "✓" if index in self._bound else "•"
        return f"{marker} {item.effective_title} — {self._status_text(index)}"

    def _refresh_row(self, index: int) -> None:
        entry = self._item_list.item(index)
        if entry is not None:
            entry.setText(self._row_text(index))

    def _update_bind_button(self, *_args) -> None:
        index = self._item_list.currentRow()
        row = self._candidate_list.currentRow()
        candidates = self._results.get(index, [])
        self._bind_button.setEnabled(
            not self._running
            and 0 <= index < len(self._items)
            and index not in self._bound
            and 0 <= row < len(candidates)
        )

    def _candidate_text(self, candidate: MetadataCandidate) -> str:
        name = self._provider_names.get(candidate.provider_id, candidate.provider_id)
        lines = [f"{name} | {candidate.provider_item_id} | {candidate.confidence}%"]
        preview = [
            value
            for value in (
                candidate.title,
                candidate.creator,
                candidate.artists,
                candidate.voice_actors,
                candidate.release_date,
            )
            if value
        ]
        if preview:
            lines.append(" | ".join(preview))
        if candidate.description:
            collapsed = " ".join(candidate.description.split())
            lines.append(collapsed[:160] + ("…" if len(collapsed) > 160 else ""))
        if candidate.cover_url:
            lines.append(self._t("metadata.batch.has_cover"))
        return "\n".join(lines)

    # ------------------------------------------------------------------ selection / query state
    def _on_query_edited(self, text: str) -> None:
        index = self._item_list.currentRow()
        if 0 <= index < len(self._items):
            self._queries[index] = text

    def _on_current_item_changed(self, *_args) -> None:
        index = self._item_list.currentRow()
        if not 0 <= index < len(self._items):
            self._query_edit.clear()
            self._query_edit.setEnabled(False)
            self._candidate_list.clear()
            self._status_label.clear()
            self._update_bind_button()
            return
        self._query_edit.setEnabled(not self._running and index not in self._bound)
        self._query_edit.blockSignals(True)
        self._query_edit.setText(self._queries.get(index, ""))
        self._query_edit.blockSignals(False)
        self._show_item_results(index)

    def _show_item_results(self, index: int) -> None:
        self._candidate_list.blockSignals(True)
        self._candidate_list.clear()
        for candidate in self._results.get(index, []):
            entry = QListWidgetItem(self._candidate_text(candidate))
            if candidate.source_url:
                entry.setToolTip(candidate.source_url)
            self._candidate_list.addItem(entry)
        self._candidate_list.blockSignals(False)
        if self._candidate_list.count():
            self._candidate_list.setCurrentRow(0)
        error = self._errors.get(index)
        status = self._statuses.get(index, "pending")
        if status == "error" and error:
            self._status_label.setText(self._t("metadata.batch.error_prefix", detail=error))
        elif error:
            self._status_label.setText(
                self._t(
                    "metadata.batch.partial_error",
                    found=len(self._results.get(index, [])),
                    detail=error,
                )
            )
        else:
            self._status_label.setText(self._status_text(index))
        self._update_bind_button()

    # ------------------------------------------------------------------ background batch
    def _start_batch(self) -> None:
        indices = [index for index in range(len(self._items)) if index not in self._bound]
        if not indices:
            self._progress_label.setText(self._t("metadata.batch.nothing_to_query"))
            self._progress.setVisible(False)
            return
        self._start_worker(indices)

    def _requery_current(self) -> None:
        if self._running:
            return
        index = self._item_list.currentRow()
        if not 0 <= index < len(self._items):
            return
        if index in self._bound:
            self._bound.discard(index)
        self._start_worker([index])

    def _start_worker(self, indices: list[int]) -> None:
        if self._running or not indices:
            return
        source = str(self._source_combo.currentData() or ALL_ONLINE_SOURCE)
        if source == ALL_ONLINE_SOURCE:
            ids = [provider.provider_id for provider in self._online]
        else:
            ids = [source]
        if not ids:
            self._progress_label.setText(self._t("metadata.batch.no_source"))
            self._progress.setVisible(False)
            return
        self._running = True
        self._cancel_event.clear()
        self._finished_count = 0
        self._pending_count = len(indices)
        for index in indices:
            self._statuses[index] = "pending"
            self._errors.pop(index, None)
            self._refresh_row(index)
        self._progress.setRange(0, max(1, self._pending_count))
        self._progress.setValue(0)
        self._progress.setVisible(True)
        self._progress_label.setText(
            self._t("metadata.batch.progress", done=0, total=self._pending_count)
        )
        self._start_button.setEnabled(False)
        self._stop_button.setEnabled(True)
        self._source_combo.setEnabled(False)
        self._close_button.setEnabled(False)
        self._query_edit.setEnabled(False)
        self._retry_button.setEnabled(False)
        self._update_bind_button()
        name_map = dict(self._provider_names)
        all_online = source == ALL_ONLINE_SOURCE

        def runner(ctx: JobContext) -> None:
            require_background_thread("metadata_batch")
            self._run_batch(indices, ids, all_online, name_map, ctx=ctx)

        if not self._batch_scope.submit(
            JobSpec("metadata.batch", "metadata_batch", runner, group="metadata")
        ):
            self._running = False
            self._restore_buttons_after_batch()

    def _shutdown_batch_scope(self) -> None:
        self._cancel_event.set()
        self._batch_scope.close(cancel=True)

    def _on_batch_scope_done(self, _key: str, _result: object) -> None:
        if not self._batch_scope.closed:
            self.batch_finished.emit()

    def _on_batch_scope_cancelled(self, _key: str, _reason: str) -> None:
        if not self._batch_scope.closed:
            self.batch_finished.emit()

    def _run_batch(
        self,
        indices: list[int],
        provider_ids: list[str],
        all_online: bool,
        name_map: dict[str, str],
        *,
        ctx: JobContext | None = None,
    ) -> None:
        for index in indices:
            if self._cancel_event.is_set() or (ctx is not None and ctx.is_cancelled()):
                break
            try:
                self.batch_item_started.emit(index)
            except RuntimeError:
                return  # the dialog was already destroyed while the worker ran
            item = self._items[index]
            text = self._queries.get(index, "").strip() or item.effective_title
            query = MetadataQuery(
                item_title=item.title,
                item_name=item.name,
                text=text,
                category=item.category,
                language=getattr(self._context.settings, "language", ""),
            )
            try:
                found, errors = self._matcher.search_partial(query, provider_ids=provider_ids)
            except Exception as exc:  # defensive: search_partial should not raise
                logger.exception("Batch metadata search failed for %s", item.full_path)
                found, errors = [], {"batch": f"{type(exc).__name__}: {exc}"}
            error = "; ".join(
                f"{name_map.get(provider_id, provider_id)}: {message}"
                for provider_id, message in errors.items()
            )
            try:
                if (not all_online and error) or (errors and not found):
                    self.batch_item_finished.emit(index, [], error)
                else:
                    self.batch_item_finished.emit(index, list(found), error)
            except RuntimeError:
                return

    def _on_item_started(self, index: int) -> None:
        self._statuses[index] = "running"
        self._refresh_row(index)
        if self._item_list.currentRow() == index:
            self._status_label.setText(self._t("metadata.batch.status.running"))

    def _on_item_finished(self, index: int, candidates: object, error: str) -> None:
        found = list(candidates) if isinstance(candidates, list) else []
        self._results[index] = found
        self._errors[index] = error
        if found:
            self._statuses[index] = "done"
        elif error:
            self._statuses[index] = "error"
        else:
            self._statuses[index] = "empty"
        self._refresh_row(index)
        self._finished_count += 1
        self._progress.setValue(self._finished_count)
        self._progress_label.setText(
            self._t(
                "metadata.batch.progress",
                done=self._finished_count,
                total=self._pending_count,
            )
        )
        if self._item_list.currentRow() == index:
            self._show_item_results(index)

    def _restore_buttons_after_batch(self) -> None:
        self._start_button.setEnabled(True)
        self._stop_button.setEnabled(False)
        self._source_combo.setEnabled(True)
        self._close_button.setEnabled(True)
        self._query_edit.setEnabled(self._item_list.currentRow() not in self._bound)
        self._retry_button.setEnabled(True)

    def _on_batch_finished(self) -> None:
        self._running = False
        self._restore_buttons_after_batch()
        if self._cancel_event.is_set():
            self._progress_label.setText(
                self._t(
                    "metadata.batch.stopped",
                    done=self._finished_count,
                    total=self._pending_count,
                )
            )
        else:
            self._progress_label.setText(
                self._t(
                    "metadata.batch.complete",
                    total=self._pending_count,
                )
            )
        self._show_item_results(self._item_list.currentRow())

    def _stop_batch(self) -> None:
        if self._running:
            self._cancel_event.set()
            self._batch_scope.cancel()
            self._stop_button.setEnabled(False)
            self._progress_label.setText(self._t("metadata.batch.stopping"))

    # ------------------------------------------------------------------ binding
    def _bind_selected_candidate(self) -> None:
        if self._running:
            return
        index = self._item_list.currentRow()
        row = self._candidate_list.currentRow()
        candidates = self._results.get(index, [])
        if not 0 <= index < len(self._items) or not 0 <= row < len(candidates):
            return
        item = self._items[index]
        candidate = candidates[row]
        try:
            self._context.metadata.apply_candidate(item.id, candidate)
        except MetadataValidationError:
            self._binding_outcomes[item.id] = "failed"
            QMessageBox.warning(
                self,
                self._t("metadata.apply.failed_title"),
                self._t("metadata.apply.failed"),
            )
            return
        except Exception:
            logger.exception("Could not bind candidate for item %s", item.id)
            self._binding_outcomes[item.id] = "failed"
            QMessageBox.warning(
                self,
                self._t("metadata.apply.failed_title"),
                self._t("metadata.apply.failed"),
            )
            return
        provider = self._matcher.registry.get(candidate.provider_id)
        if provider is not None and hasattr(provider, "cache_cover"):
            try:
                provider.cache_cover(candidate, self._context.paths.covers_dir)
            except Exception:
                logger.exception("Could not cache cover for %s", candidate.provider_item_id)
        self._bound.add(index)
        self._binding_outcomes[item.id] = "bound"
        self._statuses[index] = "bound"
        self._refresh_row(index)
        refreshed = self._context.library.list_items()
        updated = next((entry for entry in refreshed if entry.id == item.id), None)
        if updated is not None:
            self._items[index] = updated
            self._queries[index] = updated.effective_title or updated.title or updated.name
            self._query_edit.blockSignals(True)
            self._query_edit.setText(self._queries[index])
            self._query_edit.blockSignals(False)
        self._query_edit.setEnabled(False)
        self._status_label.setText(self._t("metadata.batch.bound_status"))
        self._update_bind_button()

    # ------------------------------------------------------------------ closing
    @property
    def bound_item_ids(self) -> list[int]:
        return [item.id for item in self._items if self._binding_outcomes.get(item.id) == "bound"]

    @property
    def failed_item_ids(self) -> list[int]:
        return [item.id for item in self._items if self._binding_outcomes.get(item.id) == "failed"]

    @property
    def unbound_item_ids(self) -> list[int]:
        return [item.id for item in self._items if self._binding_outcomes.get(item.id) != "bound"]

    @property
    def failure_groups(self) -> dict[str, int]:
        failed = len(self.failed_item_ids)
        return {"metadata.apply.failed": failed} if failed else {}

    def reject(self) -> None:
        if self._running:
            self._stop_batch()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # Qt override
        if self._running:
            self._stop_batch()
            event.ignore()
            return
        super().closeEvent(event)
