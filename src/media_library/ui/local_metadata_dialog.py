"""Review local-file metadata candidates and confirm fields as local origin."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..metadata import (
    METADATA_FIELD_MAX_LENGTHS,
    METADATA_FIELDS,
    LocalMetadataCandidate,
    MetadataValidationError,
)
from ..metadata.local_service import LocalProbeResult
from ..tasks.boundary import TaskScope, require_background_thread
from ..tasks.jobs import JobManager, JobSpec
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, EmptyState, WrappedLabel
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .metadata_derivation_dialog import MetadataDerivationDialog
from .status_feedback import announce_status

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


class LocalMetadataDialog(CenteredDialog):
    """Show read-only local candidates, compare conflicts, and apply on confirm."""

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        parent: QWidget | None = None,
        *,
        background_probe: bool = True,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._item = item
        self._t = context.translator.tr
        self._background_probe = background_probe
        self._probe: LocalProbeResult | None = None
        self._probe_ready = False
        self._probe_key = f"local_metadata.probe:{item.id}"
        self._scope = TaskScope(JobManager(self), self)
        self._scope.succeeded.connect(self._on_probe_succeeded)
        self._scope.failed.connect(self._on_probe_failed)
        self._effective = context.metadata.effective(item.id)
        self._candidates: list[LocalMetadataCandidate] = []
        self._applied = False
        self.setObjectName("localMetadataDialog")
        self.setWindowTitle(self._t("local.title"))
        self.setModal(True)
        self.setMinimumSize(960, 640)
        self.resize(1080, 720)
        self._build_ui()
        polish_endfield(self)
        if background_probe:
            self._schedule_probe()
        else:
            self._probe = context.local_metadata.probe(item)
            self._probe_ready = True
            self._apply_probe()
        self.finished.connect(self._shutdown_probe)
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(0)
        self._header = DialogHeader(
            self,
            eyebrow=t("local.badge"),
            title=self._item.effective_title,
            description=t("local.intro"),
        )
        self._header.add_to(outer)
        outer.addSpacing(8)
        self._top_level_hint = WrappedLabel(t("local_metadata.top_level_hint"), self)
        self._top_level_hint.setObjectName("metadataHint")
        outer.addWidget(self._top_level_hint)
        outer.addSpacing(12)

        self._summary_label = QLabel("", self)
        self._summary_label.setObjectName("metadataStatus")
        self._summary_label.setWordWrap(True)
        outer.addWidget(self._summary_label)
        outer.addSpacing(12)

        self._stack = QStackedWidget(self)
        self._content_page = self._build_content_page()
        self._empty_state = EmptyState("", "", self)
        self._stack.addWidget(self._content_page)
        self._stack.addWidget(self._empty_state)
        outer.addWidget(self._stack, 1)
        outer.addSpacing(12)

        self._status_label = QLabel("", self)
        self._status_label.setObjectName("metadataStatus")
        self._status_label.setWordWrap(True)
        outer.addWidget(self._status_label)
        outer.addSpacing(8)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self._rules_button = QPushButton(t("local.rules.button"), self)
        self._rules_button.setObjectName("secondaryButton")
        self._rules_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rules_button.clicked.connect(self._open_rules)
        buttons.addWidget(self._rules_button)
        self._apply_button = QPushButton(t("local.apply.button"), self)
        self._apply_button.setObjectName("primaryButton")
        self._apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_button.setEnabled(False)
        self._apply_button.clicked.connect(self._apply_checked_fields)
        buttons.addWidget(self._apply_button)
        buttons.addStretch(1)
        self._close_button = QPushButton(t("local.close.button"), self)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.accept)
        buttons.addWidget(self._close_button)
        outer.addLayout(buttons)

    def _build_content_page(self) -> QWidget:
        t = self._t
        page = QWidget(self)
        columns = QHBoxLayout(page)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(16)

        left = QWidget(page)
        left.setFixedWidth(320)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        candidates_heading = QLabel(t("local.candidates.heading"), left)
        candidates_heading.setObjectName("sectionHeading")
        left_layout.addWidget(candidates_heading)
        self._candidate_list = QListWidget(left)
        self._candidate_list.setObjectName("candidateList")
        self._candidate_list.setWordWrap(True)
        self._candidate_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._candidate_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._candidate_list.currentRowChanged.connect(self._on_candidate_changed)
        left_layout.addWidget(self._candidate_list, 1)

        right = QWidget(page)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        fields_heading = QLabel(t("local.fields.heading"), right)
        fields_heading.setObjectName("sectionHeading")
        right_layout.addWidget(fields_heading)
        fields_hint = QLabel(t("local.fields.hint"), right)
        fields_hint.setObjectName("metadataHint")
        fields_hint.setWordWrap(True)
        right_layout.addWidget(fields_hint)
        self._field_list = QListWidget(right)
        self._field_list.setObjectName("localFieldList")
        self._field_list.setWordWrap(True)
        self._field_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._field_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._field_list.itemChanged.connect(self._on_field_changed)
        right_layout.addWidget(self._field_list, 1)

        columns.addWidget(left)
        columns.addWidget(right, 1)
        return page

    # ------------------------------------------------------------------ probe task
    def _schedule_probe(self) -> bool:
        scope = self._scope
        if scope.closed:
            return False
        self._probe_ready = False
        self._show_loading()
        service = self._context.local_metadata
        item = self._item

        def runner(_context) -> LocalProbeResult:
            require_background_thread("local_metadata_probe")
            return service.probe(item)

        return scope.submit(JobSpec(self._probe_key, "local_metadata_probe", runner))

    def _show_loading(self) -> None:
        self._summary_label.setText("")
        self._show_empty(self._t("local.loading.title"), self._t("local.loading.hint"))
        self._rules_button.setEnabled(False)
        self._apply_button.setEnabled(False)

    def _on_probe_succeeded(self, _key: str, result: object) -> None:
        if not isinstance(result, LocalProbeResult):
            return
        self._probe = result
        self._effective = self._context.metadata.effective(self._item.id)
        self._apply_probe()
        self._probe_ready = True

    def _on_probe_failed(self, _key: str, error: str) -> None:
        logger.error("Could not probe local metadata for item %s: %s", self._item.id, error)
        self._probe = None
        self._summary_label.setText("")
        self._show_empty(self._t("local.probe_failed.title"), self._t("local.probe_failed.hint"))
        self._rules_button.setEnabled(True)
        self._apply_button.setEnabled(False)
        self._probe_ready = True

    def _shutdown_probe(self, _result: int = 0) -> None:
        self._scope.close(cancel=True)

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        self._shutdown_probe()
        super().closeEvent(event)

    # ------------------------------------------------------------------ probe rendering
    def _apply_probe(self) -> None:
        t = self._t
        probe = self._probe
        if probe is None:
            self._show_loading()
            return
        if not probe.enabled:
            self._summary_label.setText("")
            self._show_empty(t("local.disabled.title"), t("local.disabled.hint"))
            self._rules_button.setEnabled(False)
            self._apply_button.setEnabled(False)
            return
        if probe.availability == "offline":
            self._summary_label.setText("")
            self._show_empty(t("local.offline.title"), t("local.offline.hint"))
            self._rules_button.setEnabled(True)
            self._apply_button.setEnabled(False)
            return
        if probe.availability != "ok":
            self._summary_label.setText("")
            self._show_empty(t("local.missing.title"), t("local.missing.hint"))
            self._rules_button.setEnabled(True)
            self._apply_button.setEnabled(False)
            return
        if probe.cover_relative:
            self._summary_label.setText(t("local.cover.summary", file=probe.cover_relative))
        else:
            self._summary_label.setText(t("local.cover.none"))
        self._summary_label.setVisible(True)
        self._rules_button.setEnabled(True)
        if not probe.candidates:
            self._show_empty(t("local.empty.title"), t("local.empty.hint"))
            self._apply_button.setEnabled(False)
            return
        self._stack.setCurrentWidget(self._content_page)
        self._candidates = list(probe.candidates)
        self._candidate_list.blockSignals(True)
        self._candidate_list.clear()
        for candidate in self._candidates:
            item = QListWidgetItem(self._candidate_text(candidate))
            tooltip = "\n".join(
                f"{self._t(f'metadata.field.{field_name}')}: {value}"
                for field_name, value in candidate.field_values().items()
            )
            item.setSizeHint(QSize(0, 68))
            item.setToolTip(tooltip)
            self._candidate_list.addItem(item)
        self._candidate_list.blockSignals(False)
        self._candidate_list.setCurrentRow(0)
        self._on_candidate_changed(0)

    def _show_empty(self, title: str, description: str) -> None:
        self._candidates = []
        self._empty_state.set_text(title, description)
        self._stack.setCurrentWidget(self._empty_state)
        self._field_list.blockSignals(True)
        self._field_list.clear()
        self._field_list.blockSignals(False)

    def _source_label(self, source_id: str) -> str:
        key = f"local.source.{source_id}"
        text = self._t(key)
        return source_id if text == key else text

    def _candidate_text(self, candidate: LocalMetadataCandidate) -> str:
        lines = [f"{self._source_label(candidate.source_id)} / {candidate.source_ref}"]
        preview: list[str] = []
        for field_name, value in candidate.field_values().items():
            short = " ".join(value.split())
            if len(short) > 36:
                short = short[:35] + "…"
            preview.append(f"{self._t(f'metadata.field.{field_name}')}: {short}")
            if len(preview) == 3:
                break
        if preview:
            lines.append(" / ".join(preview))
        return "\n".join(lines)

    def _current_candidate(self) -> LocalMetadataCandidate | None:
        row = self._candidate_list.currentRow()
        if 0 <= row < len(self._candidates):
            return self._candidates[row]
        return None

    def _on_candidate_changed(self, row: int) -> None:
        if not 0 <= row < len(self._candidates):
            self._field_list.blockSignals(True)
            self._field_list.clear()
            self._field_list.blockSignals(False)
            self._update_apply_button()
            return
        candidate = self._candidates[row]
        self._field_list.blockSignals(True)
        self._field_list.clear()
        for field_name in METADATA_FIELDS:
            value = candidate.fields.get(field_name)
            if not value:
                continue
            current = self._effective.fields.get(field_name, "")
            origin = self._effective.origins.get(field_name, "")
            origin_text = self._t(f"metadata.origin.{origin}") if origin else ""
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 60))
            item.setData(Qt.ItemDataRole.UserRole, field_name)
            item.setToolTip(f"{self._t(f'metadata.field.{field_name}')}: {value}")
            headline = f"{self._t(f'metadata.field.{field_name}')} → {value}"
            if origin == "manual":
                item.setText(f"{headline}\n{self._t('local.field.manual', value=current)}")
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            elif not current:
                item.setText(f"{headline}\n{self._t('local.field.empty')}")
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(Qt.CheckState.Checked)
            elif current == value:
                item.setText(
                    f"{headline}\n" + self._t("local.field.same", value=current, origin=origin_text)
                )
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(Qt.CheckState.Unchecked)
            else:
                item.setText(
                    f"{headline}\n"
                    + self._t("local.field.conflict", value=current, origin=origin_text)
                )
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(Qt.CheckState.Unchecked)
            self._field_list.addItem(item)
        self._field_list.blockSignals(False)
        self._update_apply_button()

    def _checked_fields(self) -> dict[str, str]:
        candidate = self._current_candidate()
        if candidate is None:
            return {}
        selected: dict[str, str] = {}
        for row in range(self._field_list.count()):
            item = self._field_list.item(row)
            if not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                continue
            if item.checkState() != Qt.CheckState.Checked:
                continue
            field_name = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(field_name, str) and field_name in candidate.fields:
                selected[field_name] = candidate.fields[field_name]
        return selected

    def _on_field_changed(self, *_args) -> None:
        self._update_apply_button()

    def _update_apply_button(self) -> None:
        count = len(self._checked_fields())
        self._apply_button.setEnabled(count > 0)
        if count:
            self._apply_button.setText(self._t("local.apply.button_count", count=count))
        else:
            self._apply_button.setText(self._t("local.apply.button"))

    # ------------------------------------------------------------------ actions
    def _open_rules(self) -> None:
        dialog = MetadataDerivationDialog(self._context, self._item, self)
        exec_and_release(dialog)
        self._effective = self._context.metadata.effective(self._item.id)
        if self._background_probe:
            if not self._schedule_probe():
                self._probe = self._context.local_metadata.probe(self._item)
                self._apply_probe()
                self._probe_ready = True
        else:
            self._probe = self._context.local_metadata.probe(self._item)
            self._apply_probe()
            self._probe_ready = True

    def _apply_checked_fields(self) -> None:
        candidate = self._current_candidate()
        if candidate is None:
            return
        selected = self._checked_fields()
        if not selected:
            announce_status(self._status_label, self._t("local.apply.none"), transient=False)
            return
        for field_name, value in selected.items():
            maximum = METADATA_FIELD_MAX_LENGTHS[field_name]
            if len(value) > maximum:
                announce_status(self._status_label, self._t("local.apply.failed"), transient=False)
                return
        try:
            result = self._context.local_metadata.apply_candidate(
                self._item.id, candidate, fields=selected, overwrite=True
            )
        except MetadataValidationError:
            announce_status(self._status_label, self._t("local.apply.failed"), transient=False)
            return
        except Exception:
            announce_status(self._status_label, self._t("local.apply.failed"), transient=False)
            return
        self._applied = True
        self._effective = self._context.metadata.effective(self._item.id)
        announce_status(
            self._status_label,
            self._t("local.apply.success", count=len(result.applied_fields)),
        )
        self._on_candidate_changed(self._candidate_list.currentRow())


__all__ = ["LocalMetadataDialog"]
