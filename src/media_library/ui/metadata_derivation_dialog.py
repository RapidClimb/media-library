"""Editable filename / directory regex derivation rules with live preview."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..metadata import METADATA_FIELDS, MetadataValidationError
from ..metadata.derivation import DerivationRule, DerivationRuleError
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .paint_kit import LABEL_WIDTH, text_width, ui_font
from .status_feedback import announce_status

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem


class MetadataDerivationDialog(CenteredDialog):
    """Manage regex derivation rules and preview them on the current item."""

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._item = item
        self._t = context.translator.tr
        self._rule_service = context.derivation_rules
        self._rules: list[DerivationRule] = []
        self._editing_id: int | None = None
        self._effective = context.metadata.effective(item.id)
        self._item_stem = (
            item.name if item.kind == "folder" else (Path(item.name).stem or item.name)
        )
        self.setObjectName("metadataDerivationDialog")
        self.setWindowTitle(self._t("derivation.title"))
        self.setModal(True)
        self.setMinimumSize(1040, 720)
        self.resize(1160, 800)
        self._build_ui()
        polish_endfield(self)
        self._refresh_rules()
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(0)
        close_button = QPushButton(t("derivation.close"), self)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.accept)
        self._header = DialogHeader(
            self,
            eyebrow=t("derivation.badge"),
            title=t("derivation.title"),
            description=t("derivation.intro"),
            trailing=close_button,
        )
        self._header.add_to(outer)
        outer.addSpacing(16)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self._build_rule_column(), 0)
        columns.addWidget(self._build_editor_panel(), 1)
        outer.addLayout(columns, 1)
        outer.addSpacing(12)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._status_label = QLabel("", self)
        self._status_label.setObjectName("metadataStatus")
        self._status_label.setWordWrap(True)
        footer.addWidget(self._status_label, 1)
        outer.addLayout(footer)

    def _build_rule_column(self) -> QWidget:
        t = self._t
        panel = QWidget(self)
        panel.setFixedWidth(320)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        heading = QLabel(t("derivation.list.heading"), panel)
        heading.setObjectName("sectionHeading")
        layout.addWidget(heading)

        self._rule_list = QListWidget(panel)
        self._rule_list.setObjectName("candidateList")
        self._rule_list.setWordWrap(True)
        self._rule_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._rule_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rule_list.currentRowChanged.connect(self._on_rule_selected)
        layout.addWidget(self._rule_list, 1)

        self._rule_empty = EmptyState(
            t("derivation.no_rules"), t("derivation.no_rules_hint"), panel
        )
        self._rule_empty.setVisible(False)
        layout.addWidget(self._rule_empty, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._new_button = QPushButton(t("derivation.new.button"), panel)
        self._new_button.setObjectName("secondaryButton")
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self._start_new_rule)
        actions.addWidget(self._new_button)
        self._delete_button = QPushButton(t("derivation.delete.button"), panel)
        self._delete_button.setObjectName("dangerButton")
        self._delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_button.setEnabled(False)
        self._delete_button.clicked.connect(self._delete_current_rule)
        actions.addWidget(self._delete_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self._restore_button = QPushButton(t("derivation.restore.button"), panel)
        self._restore_button.setObjectName("secondaryButton")
        self._restore_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restore_button.clicked.connect(self._restore_builtin_rules)
        layout.addWidget(self._restore_button, 0, Qt.AlignmentFlag.AlignLeft)
        return panel

    def _build_editor_panel(self) -> QWidget:
        t = self._t
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        editor_heading = QLabel(t("derivation.editor.heading"), panel)
        editor_heading.setObjectName("sectionHeading")
        layout.addWidget(editor_heading)

        # RV-17: the key column used to be a hard 96 px; "Regular expression"
        # in English needs 99 px and was clipped.  Widen it for the longest
        # localized key label in this language instead.
        key_font = ui_font(11, 700, width=LABEL_WIDTH)
        key_width = max(
            [96]
            + [
                text_width(t(key), key_font) + 2
                for key in (
                    "derivation.name.label",
                    "derivation.target.label",
                    "derivation.pattern.label",
                )
            ]
        )

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_label = QLabel(t("derivation.name.label"), panel)
        name_label.setObjectName("detailKey")
        name_label.setFixedWidth(key_width)
        self._name_edit = QLineEdit(panel)
        self._name_edit.setObjectName("metadataInput")
        self._name_edit.setMaxLength(100)
        self._name_edit.textChanged.connect(self._update_preview)
        name_row.addWidget(name_label)
        name_row.addWidget(self._name_edit, 1)
        layout.addLayout(name_row)

        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        target_label = QLabel(t("derivation.target.label"), panel)
        target_label.setObjectName("detailKey")
        target_label.setFixedWidth(key_width)
        self._target_combo = QComboBox(panel)
        self._target_combo.setObjectName("categoryCombo")
        self._target_combo.addItem(t("derivation.target.stem"), "stem")
        self._target_combo.addItem(t("derivation.target.name"), "name")
        self._target_combo.currentIndexChanged.connect(self._update_preview)
        priority_label = QLabel(t("derivation.priority.label"), panel)
        priority_label.setObjectName("detailKey")
        self._priority_spin = QSpinBox(panel)
        self._priority_spin.setRange(0, 10_000)
        self._priority_spin.setValue(100)
        self._priority_spin.setFixedHeight(34)
        self._priority_spin.setMinimumWidth(76)
        self._priority_spin.valueChanged.connect(self._update_preview)
        target_row.addWidget(target_label)
        target_row.addWidget(self._target_combo)
        target_row.addSpacing(8)
        target_row.addWidget(priority_label)
        target_row.addWidget(self._priority_spin)
        target_row.addStretch(1)
        layout.addLayout(target_row)

        pattern_row = QHBoxLayout()
        pattern_row.setSpacing(8)
        pattern_label = QLabel(t("derivation.pattern.label"), panel)
        pattern_label.setObjectName("detailKey")
        pattern_label.setFixedWidth(key_width)
        self._pattern_edit = QLineEdit(panel)
        self._pattern_edit.setObjectName("metadataInput")
        self._pattern_edit.setMaxLength(500)
        self._pattern_edit.setPlaceholderText(t("derivation.pattern.placeholder"))
        self._pattern_edit.textChanged.connect(self._update_preview)
        pattern_row.addWidget(pattern_label)
        pattern_row.addWidget(self._pattern_edit, 1)
        layout.addLayout(pattern_row)

        templates_label = QLabel(t("derivation.templates.label"), panel)
        templates_label.setObjectName("detailKey")
        templates_label.setWordWrap(True)
        layout.addWidget(templates_label)

        self._template_edits: dict[str, QLineEdit] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for index, field_name in enumerate(METADATA_FIELDS):
            cell = QWidget(panel)
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(8)
            field_label = QLabel(t(f"metadata.field.{field_name}"), cell)
            field_label.setObjectName("detailKey")
            field_label.setMinimumWidth(96)
            edit = QLineEdit(cell)
            edit.setObjectName("metadataInput")
            edit.setMaxLength(300)
            edit.setPlaceholderText(t("derivation.template.placeholder"))
            edit.textChanged.connect(self._update_preview)
            cell_layout.addWidget(field_label)
            cell_layout.addWidget(edit, 1)
            self._template_edits[field_name] = edit
            grid.addWidget(cell, index // 2, index % 2)
        layout.addLayout(grid)

        self._enabled_checkbox = QCheckBox(t("derivation.enabled.label"), panel)
        self._enabled_checkbox.setObjectName("settingsCheck")
        self._enabled_checkbox.setChecked(True)
        self._enabled_checkbox.toggled.connect(self._update_preview)
        layout.addWidget(self._enabled_checkbox)

        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        self._save_button = QPushButton(t("derivation.save.button"), panel)
        self._save_button.setObjectName("primaryButton")
        self._save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_button.clicked.connect(self._save_rule)
        save_row.addWidget(self._save_button)
        save_row.addStretch(1)
        layout.addLayout(save_row)

        layout.addSpacing(8)
        preview_heading = QLabel(t("derivation.preview.heading"), panel)
        preview_heading.setObjectName("sectionHeading")
        layout.addWidget(preview_heading)
        self._preview_label = QLabel("", panel)
        self._preview_label.setObjectName("metadataStatus")
        self._preview_label.setWordWrap(True)
        self._preview_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._preview_label.setMinimumHeight(88)
        layout.addWidget(self._preview_label)
        layout.addStretch(1)
        return panel

    # ------------------------------------------------------------------ state
    def _set_status(self, text: str, *, error: bool = False) -> None:
        announce_status(self._status_label, text, transient=not error)
        set_text_tone(self._status_label, "attention" if error else "ink")

    def _language(self) -> str:
        return self._context.translator.language

    def _rule_text(self, rule: DerivationRule) -> str:
        kind = self._t("derivation.builtin_tag" if rule.builtin_key else "derivation.custom_tag")
        disabled = f" [{self._t('derivation.disabled_tag')}]" if not rule.enabled else ""
        display_name = self._rule_service.localized_name(rule, self._language())
        return f"{display_name} / {kind}{disabled}\n{rule.pattern}"

    def _fit_rule_heights(self) -> None:
        if not hasattr(self, "_rule_list"):
            return
        metrics = self._rule_list.fontMetrics()
        width = self._rule_list.viewport().width()
        avail = max(120, (width if width >= 120 else 320) - 24)
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        for row in range(self._rule_list.count()):
            item = self._rule_list.item(row)
            if item is None:
                continue
            bounds = metrics.boundingRect(QRect(0, 0, avail, 10000), wrap_flags, item.text())
            item.setSizeHint(QSize(0, max(58, bounds.height() + 16)))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_rule_heights()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._fit_rule_heights()

    def _refresh_rules(self, select_id: int | None = None) -> None:
        self._rules = self._rule_service.list_rules()
        self._rule_list.blockSignals(True)
        self._rule_list.clear()
        for rule in self._rules:
            item = QListWidgetItem(self._rule_text(rule))
            item.setSizeHint(QSize(0, 58))
            item.setData(Qt.ItemDataRole.UserRole, rule.id)
            if rule.id is not None:
                item.setToolTip(rule.pattern)
            self._rule_list.addItem(item)
        self._fit_rule_heights()
        self._rule_list.blockSignals(False)
        has_rules = bool(self._rules)
        self._rule_list.setVisible(has_rules)
        self._rule_empty.setVisible(not has_rules)
        if not has_rules:
            self._start_new_rule()
            return
        target_row = 0
        if select_id is not None:
            for index, rule in enumerate(self._rules):
                if rule.id == select_id:
                    target_row = index
                    break
        self._rule_list.setCurrentRow(target_row)
        self._on_rule_selected(target_row)

    def _load_rule(self, rule: DerivationRule) -> None:
        self._editing_id = rule.id
        self._name_edit.setText(self._rule_service.localized_name(rule, self._language()))
        target_index = self._target_combo.findData(rule.target)
        if target_index >= 0:
            self._target_combo.setCurrentIndex(target_index)
        self._priority_spin.setValue(rule.priority)
        self._pattern_edit.setText(rule.pattern)
        for field_name, edit in self._template_edits.items():
            edit.setText(rule.fields.get(field_name, ""))
        self._enabled_checkbox.setChecked(rule.enabled)
        self._delete_button.setEnabled(rule.id is not None)
        self._update_preview()

    def _on_rule_selected(self, row: int) -> None:
        if not 0 <= row < len(self._rules):
            return
        self._load_rule(self._rules[row])

    def _start_new_rule(self) -> None:
        self._editing_id = None
        self._rule_list.clearSelection()
        self._rule_list.setCurrentRow(-1)
        self._name_edit.setText("")
        self._target_combo.setCurrentIndex(self._target_combo.findData("stem"))
        self._priority_spin.setValue(100)
        self._pattern_edit.setText("")
        for edit in self._template_edits.values():
            edit.setText("")
        self._enabled_checkbox.setChecked(True)
        self._delete_button.setEnabled(False)
        self._set_status("")
        self._update_preview()

    def _form_values(self) -> tuple[str, str, str, dict[str, str], int]:
        target = str(self._target_combo.currentData() or "stem")
        fields = {
            field_name: edit.text().strip()
            for field_name, edit in self._template_edits.items()
            if edit.text().strip()
        }
        return (
            self._name_edit.text().strip(),
            target,
            self._pattern_edit.text().strip(),
            fields,
            int(self._priority_spin.value()),
        )

    def _update_preview(self, *_args) -> None:
        name, target, pattern, fields, priority = self._form_values()
        if not pattern:
            self._preview_label.setText(self._t("derivation.preview.hint"))
            return
        input_text = self._item_stem if target == "stem" else self._item.name
        rule = DerivationRule(
            id=self._editing_id,
            name=name or self._t("derivation.new.title"),
            target=target,
            pattern=pattern,
            fields=fields,
            priority=priority,
            enabled=True,
        )
        try:
            candidate = rule.preview(item_name=self._item.name, item_stem=self._item_stem)
        except (DerivationRuleError, MetadataValidationError) as exc:
            self._preview_label.setText(self._t("derivation.preview.invalid", detail=str(exc)))
            return
        lines = [self._t("derivation.preview.input", text=input_text)]
        if candidate is None:
            lines.append(self._t("derivation.preview.no_match"))
            self._preview_label.setText("\n".join(lines))
            return
        lines.append(self._t("derivation.preview.match", count=len(candidate.fields)))
        for field_name in METADATA_FIELDS:
            value = candidate.fields.get(field_name)
            if not value:
                continue
            lines.append(
                self._t(
                    "derivation.preview.field",
                    field=self._t(f"metadata.field.{field_name}"),
                    value=value,
                )
            )
            current = self._effective.fields.get(field_name, "")
            origin = self._effective.origins.get(field_name, "")
            origin_text = self._t(f"metadata.origin.{origin}") if origin else ""
            if not current:
                lines.append(self._t("derivation.preview.empty"))
            elif origin == "manual":
                lines.append(self._t("derivation.preview.manual", value=current))
            elif current == value:
                lines.append(
                    self._t(
                        "derivation.preview.same",
                        value=current,
                        origin=origin_text,
                    )
                )
            else:
                lines.append(
                    self._t(
                        "derivation.preview.current",
                        value=current,
                        origin=origin_text,
                    )
                )
        self._preview_label.setText("\n".join(lines))

    # ------------------------------------------------------------------ actions
    def _save_rule(self) -> None:
        name, target, pattern, fields, priority = self._form_values()
        try:
            if self._editing_id is None:
                saved = self._rule_service.create_rule(
                    name=name,
                    target=target,
                    pattern=pattern,
                    fields=fields,
                    priority=priority,
                    enabled=self._enabled_checkbox.isChecked(),
                )
            else:
                saved = self._rule_service.update_rule(
                    self._editing_id,
                    name=name,
                    target=target,
                    pattern=pattern,
                    fields=fields,
                    priority=priority,
                    enabled=self._enabled_checkbox.isChecked(),
                )
        except MetadataValidationError as exc:
            self._set_status(self._t("derivation.status.invalid", detail=str(exc)), error=True)
            return
        self._set_status(self._t("derivation.status.saved"))
        self._refresh_rules(select_id=saved.id)

    def _delete_current_rule(self) -> None:
        if self._editing_id is None:
            return
        rule = next((item for item in self._rules if item.id == self._editing_id), None)
        if rule is None:
            return
        answer = QMessageBox.question(
            self,
            self._t("derivation.delete.title"),
            self._t(
                "derivation.delete.confirm",
                name=self._rule_service.localized_name(rule, self._language()),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._rule_service.delete_rule(int(rule.id or 0))
        self._set_status(self._t("derivation.status.deleted"))
        self._refresh_rules()

    def _restore_builtin_rules(self) -> None:
        answer = QMessageBox.question(
            self,
            self._t("derivation.restore.title"),
            self._t("derivation.restore.confirm"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._rule_service.restore_builtin_rules(self._context.translator.language)
        self._set_status(self._t("derivation.status.restored"))
        self._refresh_rules()


__all__ = ["MetadataDerivationDialog"]
