"""Behavioural mixin extracted from ImportPreviewDialog (import_preview_dialog.py)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
    RootProposal,
)
from ..library import FOLDER_CATEGORIES
from .dialog_base import ToolDialog
from .dialog_scaffold import EmptyState, WrappedLabel
from .endfield_polish import set_text_tone
from .paint_kit import text_width
from .widgets import LanguageComboBox


class ImportPreviewDialogBuildMixin(ToolDialog):
    """Methods of ImportPreviewDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _analysis_running: Any
        _analyze_button: Any
        _candidates_empty: Any
        _candidates_hint_label: Any
        _candidates_list: Any
        _candidates_stack: Any
        _category_combo: Any
        _category_label: Any
        _choose_button: Any
        _clear_preview: Any
        _close_button: Any
        _confirm_button: Any
        _context: Any
        _depth_label: Any
        _depth_spin: Any
        _exe_choices: dict[str, Path]
        _exe_combo: Any
        _exe_label: Any
        _exe_reason_label: Any
        _exe_row: Any
        _importing: Any
        _last_result: ImportCommitResult | None
        _new_button: Any
        _new_list: Any
        _new_section_heading: Any
        _on_analyze: Any
        _on_candidate_selected: Any
        _on_confirm_import: Any
        _on_exe_combo_changed: Any
        _on_root_item_changed: Any
        _on_root_selected: Any
        _on_select_all: Any
        _on_select_none: Any
        _preview: ImportPreview | None
        _roots_empty: Any
        _roots_list: Any
        _roots_stack: Any
        _select_all_button: Any
        _select_none_button: Any
        _selected_roots_label: Any
        _show_status: Any
        _source_edit: Any
        _source_label: Any
        _status_label: Any
        _summary_label: Any
        _t: Any
        _update_action_buttons: Any
        close: Any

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
        self._confirm_button = self._new_button("primaryButton", self._on_confirm_import)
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
