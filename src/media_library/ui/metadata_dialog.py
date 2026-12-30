"""Manual metadata editing, provider candidates, and source binding."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..metadata import (
    METADATA_FIELD_MAX_LENGTHS,
    METADATA_FIELDS,
    CoverError,
    MetadataCandidate,
    MetadataQuery,
    MetadataValidationError,
)
from ..metadata.local_service import LocalProbeResult
from ..metadata.providers import provider_available
from ..tasks.boundary import TaskScope, require_background_thread
from ..tasks.jobs import JobContext, JobManager, JobSpec
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, WrappedLabel
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_local_time
from .local_metadata_dialog import LocalMetadataDialog
from .paint_kit import text_width
from .status_feedback import announce_status

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)

_IDENTIFY_SOURCE = "__identify__"
_ALL_ONLINE_SOURCE = "__all_online__"
_REMOTE_PROVIDER_IDS = {"steam", "bangumi", "vndb", "tmdb"}


class MetadataDialog(CenteredDialog):
    """Edit manual overrides and optionally bind a provider candidate.

    Provider fields never replace manual fields. Manual values are written only
    after pressing save; candidate binding applies immediately after the user
    presses the bind button. Closing the dialog discards unsaved manual text.
    """

    search_finished = Signal(int, object, str)

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._metadata = context.metadata
        self._matcher = context.metadata_matcher
        self._item = item
        self._t = context.translator.tr
        self._manual = self._metadata.manual_fields(item.id)
        self._effective = self._metadata.effective(item.id)
        self._local_probe: LocalProbeResult | None = None
        self._probe_ready = False
        self._probe_key = f"metadata.local_probe:{item.id}"
        self._probe_scope = TaskScope(JobManager(self), self)
        self._probe_scope.succeeded.connect(self._on_probe_succeeded)
        self._probe_scope.failed.connect(self._on_probe_failed)
        self._search_scope = TaskScope(JobManager(self), self)
        self._search_scope.succeeded.connect(self._on_search_scope_succeeded)
        self._cover_state = context.metadata_covers.describe(item)
        self._candidates: list[MetadataCandidate] = []
        self._search_generation = 0
        self._inputs: dict[str, QLineEdit | QPlainTextEdit] = {}
        self.setObjectName("metadataDialog")
        self.setWindowTitle(self._t("metadata.window_title", title=item.effective_title))
        self.setModal(True)
        self.setMinimumSize(1040, 720)
        self.resize(1120, 800)
        self._build_ui()
        polish_endfield(self)
        self._source_label.setMinimumWidth(
            text_width(self._source_label.text(), self._source_label.font()) + 4
        )
        self.search_finished.connect(self._on_search_finished)
        self._load_manual_inputs()
        self._refresh_data_labels()
        self._search_candidates("")
        self._schedule_local_probe()
        self.register_cleanup(self._shutdown_probe, name="metadata.local_probe")
        self.register_cleanup(self._cancel_metadata_search, name="metadata.online_search")
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        trailing = QWidget(root)
        trailing_layout = QHBoxLayout(trailing)
        trailing_layout.setContentsMargins(0, 0, 0, 0)
        trailing_layout.setSpacing(8)
        self._local_button = QPushButton(trailing)
        self._local_button.setObjectName("secondaryButton")
        self._local_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._local_button.clicked.connect(self._open_local_metadata)
        trailing_layout.addWidget(self._local_button)
        self._cover_button = QPushButton(trailing)
        self._cover_button.setObjectName("secondaryButton")
        self._cover_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cover_button.clicked.connect(self._show_cover_menu)
        trailing_layout.addWidget(self._cover_button)
        close_button = QPushButton(t("metadata.close.button"), trailing)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.close)
        trailing_layout.addWidget(close_button)
        self._header = DialogHeader(
            root,
            eyebrow=t("metadata.badge"),
            title=self._item.effective_title,
            trailing=trailing,
        )
        self._title_label = self._header.title_label
        self._header.add_to(layout)
        layout.addSpacing(12)
        intro = WrappedLabel(t("metadata.intro"), root)
        intro.setObjectName("metadataHint")
        layout.addWidget(intro)
        layout.addSpacing(16)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self._build_manual_column(root), 1)
        columns.addWidget(self._build_candidate_panel(root))
        layout.addLayout(columns, 1)

    def _build_manual_column(self, parent: QWidget) -> QWidget:
        t = self._t
        column = QWidget(parent)
        outer = QVBoxLayout(column)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(column)
        scroll.setObjectName("metadataManualScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        content.setObjectName("root")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        fields = QVBoxLayout(content)
        fields.setContentsMargins(0, 0, 12, 0)
        fields.setSpacing(0)

        heading = QLabel(t("metadata.manual.heading"), content)
        heading.setObjectName("sectionHeading")
        fields.addWidget(heading)
        fields.addSpacing(4)
        hint = QLabel(t("metadata.manual.hint"), content)
        hint.setObjectName("metadataHint")
        hint.setWordWrap(True)
        fields.addWidget(hint)
        fields.addSpacing(12)

        for field_name in METADATA_FIELDS:
            label = QLabel(t(f"metadata.field.{field_name}"), content)
            label.setObjectName("detailKey")
            fields.addWidget(label)
            fields.addSpacing(4)
            widget: QLineEdit | QPlainTextEdit
            if field_name == "description":
                widget = QPlainTextEdit(content)
                widget.setObjectName("metadataDescription")
                widget.setFixedHeight(104)
                widget.setTabChangesFocus(True)
            else:
                widget = QLineEdit(content)
                widget.setObjectName("metadataInput")
                widget.setMaxLength(METADATA_FIELD_MAX_LENGTHS[field_name])
            self._inputs[field_name] = widget
            fields.addWidget(widget)
            fields.addSpacing(8)
        fields.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        outer.addSpacing(8)

        self._status_label = QLabel("", column)
        self._status_label.setObjectName("metadataStatus")
        self._status_label.setWordWrap(True)
        outer.addWidget(self._status_label)
        outer.addSpacing(8)
        self._save_button = QPushButton(t("metadata.save.button"), column)
        self._save_button.setObjectName("primaryButton")
        self._save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_button.clicked.connect(self._save_manual)
        outer.addWidget(self._save_button, 0, Qt.AlignmentFlag.AlignLeft)
        return column

    def _build_candidate_panel(self, parent: QWidget) -> QFrame:
        t = self._t
        panel = QFrame(parent)
        panel.setObjectName("metadataPanel")
        panel.setFixedWidth(410)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(0)
        heading = QLabel(t("metadata.right.heading"), panel)
        heading.setObjectName("sectionHeading")
        layout.addWidget(heading)
        layout.addSpacing(4)
        hint = QLabel(t("metadata.lookup.hint"), panel)
        hint.setObjectName("metadataHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(8)
        source_row = QHBoxLayout()
        source_row.setSpacing(8)
        self._source_label = QLabel(t("metadata.source.label"), panel)
        self._source_label.setObjectName("detailKey")
        self._source_combo = QComboBox(panel)
        self._source_combo.setObjectName("categoryCombo")
        providers = self._matcher.registry.providers()
        if any(provider.identify_only for provider in providers):
            self._source_combo.addItem(t("metadata.source.identify"), _IDENTIFY_SOURCE)
        remote_ids: list[str] = []
        for provider in providers:
            if provider.online_lookup_enabled and provider_available(provider):
                self._source_combo.addItem(provider.display_name, provider.provider_id)
                remote_ids.append(provider.provider_id)
        if len(remote_ids) > 1:
            self._source_combo.addItem(t("metadata.source.all_online"), _ALL_ONLINE_SOURCE)
        if self._source_combo.count() == 0:
            self._source_combo.addItem(t("metadata.source.identify"), _IDENTIFY_SOURCE)
        source_row.addWidget(self._source_label)
        source_row.addWidget(self._source_combo, 1)
        layout.addLayout(source_row)
        layout.addSpacing(8)
        lookup_row = QHBoxLayout()
        lookup_row.setSpacing(8)
        self._lookup_input = QLineEdit(panel)
        self._lookup_input.setObjectName("metadataLookupInput")
        self._lookup_input.setPlaceholderText(t("metadata.lookup.placeholder"))
        self._lookup_input.setClearButtonEnabled(True)
        self._lookup_input.returnPressed.connect(self._search_clicked)
        lookup_row.addWidget(self._lookup_input, 1)
        self._lookup_button = QPushButton(t("metadata.lookup.button"), panel)
        self._lookup_button.setObjectName("secondaryButton")
        self._lookup_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lookup_button.clicked.connect(self._search_clicked)
        lookup_row.addWidget(self._lookup_button)
        layout.addLayout(lookup_row)
        layout.addSpacing(8)
        candidates_heading = QLabel(t("metadata.candidates.heading"), panel)
        candidates_heading.setObjectName("sectionHeading")
        layout.addWidget(candidates_heading)
        layout.addSpacing(4)

        self._candidate_list = QListWidget(panel)
        self._candidate_list.setObjectName("candidateList")
        self._candidate_list.setWordWrap(True)
        self._candidate_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._candidate_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._candidate_list.setMinimumHeight(130)
        self._candidate_list.currentItemChanged.connect(self._on_candidate_changed)
        layout.addWidget(self._candidate_list, 1)
        self._candidate_empty_label = QLabel(t("metadata.candidates.empty"), panel)
        self._candidate_empty_label.setObjectName("metadataHint")
        self._candidate_empty_label.setWordWrap(True)
        layout.addWidget(self._candidate_empty_label, 1)
        layout.addSpacing(8)

        bind_row = QHBoxLayout()
        bind_row.setSpacing(8)
        self._bind_button = QPushButton(t("metadata.bind.button"), panel)
        self._bind_button.setObjectName("primaryButton")
        self._bind_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bind_button.setEnabled(False)
        self._bind_button.clicked.connect(self._bind_selected_candidate)
        bind_row.addWidget(self._bind_button)
        self._unbind_button = QPushButton(t("metadata.unbind.button"), panel)
        self._unbind_button.setObjectName("secondaryButton")
        self._unbind_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._unbind_button.setEnabled(False)
        self._unbind_button.clicked.connect(self._unbind)
        bind_row.addWidget(self._unbind_button)
        bind_row.addStretch(1)
        layout.addLayout(bind_row)
        layout.addSpacing(12)

        binding_heading = QLabel(t("metadata.binding.heading"), panel)
        binding_heading.setObjectName("sectionHeading")
        layout.addWidget(binding_heading)
        layout.addSpacing(4)
        self._binding_label = QLabel(panel)
        self._binding_label.setObjectName("metadataBinding")
        self._binding_label.setWordWrap(True)
        self._binding_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._binding_label)
        layout.addSpacing(12)

        self._providers_label = QLabel(panel)
        self._providers_label.setObjectName("metadataHint")
        self._providers_label.setWordWrap(True)
        self._providers_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        status_lines = [t("metadata.providers.heading")]
        for status in self._matcher.registry.statuses():
            if status.provider_id == "tmdb" and status.enabled and not status.configured:
                status_lines.append(
                    f"{status.display_name} — {t('metadata.provider.tmdb_unconfigured')}"
                )
            else:
                status_lines.append(
                    f"{status.display_name} — {t(f'metadata.provider.{status.state}')}"
                )
        self._providers_label.setText("\n".join(status_lines))
        layout.addWidget(self._providers_label)
        return panel

    # ------------------------------------------------------------------ state and labels
    def _provider_name(self, provider_id: str) -> str:
        provider = self._matcher.registry.get(provider_id)
        return provider.display_name if provider is not None else provider_id

    def _reason_text(self, reason: str) -> str:
        key = f"metadata.reason.{reason}"
        text = self._t(key)
        return reason if text == key else text

    def _load_manual_inputs(self) -> None:
        for field_name, widget in self._inputs.items():
            value = self._manual.get(field_name, "")
            if isinstance(widget, QPlainTextEdit):
                widget.setPlainText(value)
            else:
                widget.setText(value)

    def _refresh_title(self) -> None:
        title = self._effective.title or self._item.title
        self._title_label.setText(title)
        self.setWindowTitle(self._t("metadata.window_title", title=title))

    def _refresh_inherited_hints(self) -> None:
        for field_name, widget in self._inputs.items():
            if self._effective.origins.get(field_name) in {"provider", "local"}:
                inherited = self._effective.fields.get(field_name, "")
                if isinstance(widget, QPlainTextEdit) and len(inherited) > 200:
                    inherited = inherited[:199] + "…"
                placeholder = inherited
            elif field_name == "title":
                placeholder = self._t("metadata.placeholder.title", title=self._item.title)
            else:
                placeholder = self._t("metadata.placeholder.blank")
            widget.setPlaceholderText(placeholder)

    def _refresh_binding(self) -> None:
        link = self._effective.link
        if link is None:
            self._binding_label.setText(self._t("metadata.binding.empty"))
            self._unbind_button.setEnabled(False)
            return
        self._binding_label.setText(
            self._t(
                "metadata.binding.text",
                source=self._provider_name(link.provider_id),
                id=link.provider_item_id,
                confidence=link.confidence,
                url=link.source_url or "—",
                bound=format_local_time(link.bound_at),
            )
        )
        self._unbind_button.setEnabled(True)

    def _refresh_data_labels(self) -> None:
        self._refresh_title()
        self._refresh_inherited_hints()
        self._refresh_binding()
        self._refresh_local_button()
        self._refresh_cover_button()

    def _refresh_local_button(self) -> None:
        probe = self._local_probe
        count = len(probe.candidates) if probe is not None else 0
        if probe is not None and not probe.enabled:
            text = self._t("metadata.local.button")
        elif count:
            text = self._t("metadata.local.button_count", count=count)
        else:
            text = self._t("metadata.local.button")
        self._local_button.setText(text)
        self._local_button.setToolTip(self._t("metadata.local.button_tooltip"))

    def _refresh_cover_button(self) -> None:
        source = self._cover_state.source
        self._cover_button.setText(self._t(f"metadata.cover.button.{source}"))
        self._cover_button.setToolTip(
            self._t(f"metadata.cover.tooltip.{source}", detail=self._cover_state.detail or "—")
        )

    def _set_status(self, text: str, *, transient: bool = True) -> None:
        announce_status(self._status_label, text, transient=transient)

    # ------------------------------------------------------------------ local sources and cover
    def _schedule_local_probe(self) -> bool:
        scope = self._probe_scope
        if scope.closed:
            return False
        self._probe_ready = False
        self._local_probe = None
        self._refresh_local_button()
        service = self._context.local_metadata
        item = self._item

        def runner(_context) -> LocalProbeResult:
            require_background_thread("local_metadata_probe")
            return service.probe(item)

        return scope.submit(JobSpec(self._probe_key, "local_metadata_probe", runner))

    def _on_probe_succeeded(self, _key: str, result: object) -> None:
        if not isinstance(result, LocalProbeResult):
            return
        self._local_probe = result
        self._probe_ready = True
        self._refresh_local_button()

    def _on_probe_failed(self, _key: str, error: str) -> None:
        logger.error("Could not probe local metadata for item %s: %s", self._item.id, error)
        self._local_probe = None
        self._probe_ready = True
        self._refresh_local_button()

    def _shutdown_probe(self, _result: int = 0) -> None:
        self._probe_scope.close(cancel=True)

    def _cancel_metadata_search(self) -> None:
        self._search_generation += 1
        self._search_scope.close(cancel=True)

    def _on_search_scope_succeeded(self, _key: str, result: object) -> None:
        if self._search_scope.closed or not isinstance(result, tuple) or len(result) != 3:
            return
        generation, candidates, error = result
        if isinstance(generation, int) and isinstance(error, str):
            self.search_finished.emit(generation, candidates, error)

    def _open_local_metadata(self) -> None:
        dialog = LocalMetadataDialog(self._context, self._item, self)
        exec_and_release(dialog)
        self._effective = self._metadata.effective(self._item.id)
        self._cover_state = self._context.metadata_covers.describe(self._item)
        self._schedule_local_probe()
        self._refresh_data_labels()

    def _show_cover_menu(self) -> None:
        record = self._context.metadata_covers.manual_cover_record(self._item.id)
        menu = QMenu(self)
        choose_action = menu.addAction(self._t("metadata.cover.choose"))
        choose_action.triggered.connect(lambda _checked=False: self._choose_manual_cover())
        clear_action = menu.addAction(self._t("metadata.cover.clear"))
        clear_action.setEnabled(record is not None)
        clear_action.triggered.connect(lambda _checked=False: self._clear_manual_cover())
        menu.exec(self._cover_button.mapToGlobal(self._cover_button.rect().bottomLeft()))

    def _choose_manual_cover(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            self._t("metadata.cover.choose"),
            "",
            self._t("metadata.cover.filter"),
        )
        if not path:
            return
        try:
            self._context.metadata_covers.set_manual_cover(self._item.id, path)
        except CoverError, OSError:
            title = self._t("metadata.cover.failed_title")
            QMessageBox.warning(self, title, self._t("metadata.cover.failed"))
            return
        self._cover_state = self._context.metadata_covers.describe(self._item)
        self._refresh_cover_button()
        self._set_status(self._t("metadata.cover.success"))

    def _clear_manual_cover(self) -> None:
        if self._context.metadata_covers.manual_cover_record(self._item.id) is None:
            return
        answer = QMessageBox.question(
            self,
            self._t("metadata.cover.clear_title"),
            self._t("metadata.cover.clear_confirm"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._context.metadata_covers.clear_manual_cover(self._item.id)
        self._cover_state = self._context.metadata_covers.describe(self._item)
        self._refresh_cover_button()
        self._set_status(self._t("metadata.cover.cleared"))

    # ------------------------------------------------------------------ manual fields
    def _save_manual(self) -> None:
        values: dict[str, str] = {}
        for field_name, widget in self._inputs.items():
            if isinstance(widget, QPlainTextEdit):
                values[field_name] = widget.toPlainText()
            else:
                values[field_name] = widget.text()
        try:
            self._metadata.set_manual_fields(self._item.id, values)
        except MetadataValidationError:
            QMessageBox.warning(
                self,
                self._t("metadata.save.invalid_title"),
                self._t("metadata.save.invalid"),
            )
            return
        except Exception:
            logger.exception("Could not save manual metadata for item %s", self._item.id)
            QMessageBox.warning(
                self,
                self._t("metadata.save.invalid_title"),
                self._t("metadata.save.invalid"),
            )
            return
        self._manual = self._metadata.manual_fields(self._item.id)
        self._effective = self._metadata.effective(self._item.id)
        self._load_manual_inputs()
        self._refresh_data_labels()
        self._set_status(self._t("metadata.save.success"))

    # ------------------------------------------------------------------ candidates
    def _search_clicked(self) -> None:
        self._search_candidates(self._lookup_input.text())

    def _candidate_text(self, candidate: MetadataCandidate) -> str:
        lines = [
            f"{self._provider_name(candidate.provider_id)} | {candidate.provider_item_id} | "
            f"{self._t('metadata.confidence', value=candidate.confidence)}"
        ]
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
        lines.append(self._reason_text(candidate.reason))
        if not candidate.field_values():
            lines.append(self._t("metadata.candidate.id_only"))
        return "\n".join(lines)

    def _search_candidates(self, text: str) -> None:
        self._search_generation += 1
        self._search_scope.cancel()
        generation = self._search_generation
        query = MetadataQuery(
            item_title=self._item.title,
            item_name=self._item.name,
            text=text.strip(),
            category=self._item.category,
            language=getattr(self._context.settings, "language", ""),
        )
        source = str(self._source_combo.currentData() or _IDENTIFY_SOURCE)
        registry = self._matcher.registry
        if source == _IDENTIFY_SOURCE:
            ids = [
                provider.provider_id for provider in registry.providers() if provider.identify_only
            ]
        elif source == _ALL_ONLINE_SOURCE:
            ids = [
                provider.provider_id
                for provider in registry.providers()
                if provider.online_lookup_enabled and provider_available(provider)
            ]
        else:
            ids = [source]
        if source in _REMOTE_PROVIDER_IDS or source == _ALL_ONLINE_SOURCE:
            if not ids:
                self._apply_candidates([])
                self._lookup_button.setEnabled(True)
                return
            self._lookup_button.setEnabled(False)
            self._set_status(self._t("metadata.search.pending", source=self._source_name(source)))
            all_online = source == _ALL_ONLINE_SOURCE

            def runner(_ctx: JobContext) -> tuple[int, list[MetadataCandidate], str]:
                require_background_thread("metadata_search_remote")
                try:
                    if all_online:
                        found, errors = self._matcher.search_partial(query, provider_ids=ids)
                        error = "; ".join(
                            f"{self._provider_name(provider_id)}: {message}"
                            for provider_id, message in errors.items()
                        )
                    else:
                        found = self._matcher.search(query, provider_ids=ids, strict=True)
                        error = ""
                except Exception as exc:
                    logger.exception("Online metadata search failed")
                    return generation, [], str(exc)
                return generation, found, error

            self._search_scope.submit(
                JobSpec(
                    f"metadata.online_search.{generation}",
                    "metadata_search_remote",
                    runner,
                    group="metadata",
                )
            )
            return
        try:
            found = self._matcher.search(query, provider_ids=ids or None)
        except Exception:
            logger.exception("Metadata candidate search failed for item %s", self._item.id)
            found = []
        if generation == self._search_generation:
            self._apply_candidates(found)
            # A newer local search may have replaced the pending remote one;
            # its stale result is ignored, so re-enable here as well.
            self._lookup_button.setEnabled(True)

    def _source_name(self, source: str) -> str:
        if source == _IDENTIFY_SOURCE:
            return self._t("metadata.source.identify")
        if source == _ALL_ONLINE_SOURCE:
            return self._t("metadata.source.all_online")
        return self._provider_name(source)

    def _on_search_finished(self, generation: int, candidates: object, error: str) -> None:
        if generation != self._search_generation:
            return
        self._lookup_button.setEnabled(True)
        found = list(candidates) if isinstance(candidates, list) else []
        if error:
            if found:
                # Some sources failed but others returned usable candidates:
                # keep them bindable and make the partial failure visible.
                self._apply_candidates(found)
                self._set_status(
                    self._t("metadata.search.partial", count=len(found), detail=error),
                    transient=False,
                )
            else:
                self._apply_candidates([])
                self._set_status(
                    self._t(
                        "metadata.search.failed",
                        source=self._source_name(str(self._source_combo.currentData() or "")),
                    ),
                    transient=False,
                )
            return
        self._apply_candidates(found)
        if found:
            self._set_status(self._t("metadata.search.found", count=len(found)))
        else:
            self._set_status("")

    def _apply_candidates(self, candidates: list[MetadataCandidate]) -> None:
        self._candidates = list(candidates)
        self._candidate_list.blockSignals(True)
        self._candidate_list.clear()
        for candidate in self._candidates:
            item = QListWidgetItem(self._candidate_text(candidate))
            if candidate.source_url:
                item.setToolTip(candidate.source_url)
            self._candidate_list.addItem(item)
        self._candidate_list.setVisible(bool(self._candidates))
        self._candidate_empty_label.setVisible(not self._candidates)
        if self._candidates:
            self._candidate_list.setCurrentRow(0)
        self._candidate_list.blockSignals(False)
        self._update_candidate_buttons()

    def _on_candidate_changed(self, current, previous) -> None:
        del current, previous
        self._update_candidate_buttons()

    def _update_candidate_buttons(self) -> None:
        row = self._candidate_list.currentRow()
        self._bind_button.setEnabled(0 <= row < len(self._candidates))

    def _bind_selected_candidate(self) -> None:
        row = self._candidate_list.currentRow()
        if not 0 <= row < len(self._candidates):
            return
        candidate = self._candidates[row]
        try:
            self._metadata.apply_candidate(self._item.id, candidate)
        except MetadataValidationError:
            QMessageBox.warning(
                self,
                self._t("metadata.apply.failed_title"),
                self._t("metadata.apply.failed"),
            )
            return
        except Exception:
            logger.exception(
                "Could not apply metadata candidate %s for item %s",
                candidate.provider_item_id,
                self._item.id,
            )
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
                logger.exception(
                    "Could not cache cover for candidate %s", candidate.provider_item_id
                )
        self._effective = self._metadata.effective(self._item.id)
        self._cover_state = self._context.metadata_covers.describe(self._item)
        self._refresh_data_labels()
        self._set_status(
            self._t(
                "metadata.bind.success",
                source=self._provider_name(candidate.provider_id),
                id=candidate.provider_item_id,
            )
        )

    def _unbind(self) -> None:
        if self._effective.link is None:
            return
        answer = QMessageBox.question(
            self,
            self._t("metadata.unbind.title"),
            self._t("metadata.unbind.message"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._metadata.clear_binding(self._item.id)
        self._effective = self._metadata.effective(self._item.id)
        self._cover_state = self._context.metadata_covers.describe(self._item)
        self._refresh_data_labels()
        self._set_status(self._t("metadata.unbind.success"))
