"""Per-root scan rules editor: ignored top-level names and extensions."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..i18n import Translator
from ..library import LibraryError, LibraryService
from ..scan_rules import ScanRules, ScanRulesError
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, WrappedLabel
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ElidedLabel
from .status_feedback import announce_status

logger = logging.getLogger(__name__)

_MAX_NAME_LENGTH = 120
_MAX_EXTENSION_LENGTH = 32


class ScanRulesDialog(CenteredDialog):
    """Edit one library root's ignored top-level names and extensions."""

    def __init__(
        self,
        service: LibraryService,
        translator: Translator,
        root_id: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._translator = translator
        self._t = translator.tr
        self._root_id = int(root_id)
        self._rules = self._load_rules()
        self.changed = False
        self.saved_rules: ScanRules | None = None
        self._root_record = next(
            (root for root in self._service.list_roots() if root.id == self._root_id), None
        )
        self.setObjectName("scanRulesDialog")
        self.setWindowTitle(self._t("settings.scan_rules.title"))
        self.setModal(True)
        self.setMinimumSize(720, 560)
        self.resize(860, 700)
        self._build_ui()
        polish_endfield(self)
        self._reload_lists()
        self._center_on_parent(parent)

    @property
    def root_id(self) -> int:
        return self._root_id

    def _load_rules(self) -> ScanRules:
        try:
            return self._service.get_scan_rules(self._root_id)
        except Exception:
            logger.exception("Could not read scan rules for root %s", self._root_id)
            return ScanRules()

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("scanRulesScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        content = QWidget(self._scroll)
        content.setObjectName("scanRulesContent")
        self._scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._header = DialogHeader(
            content,
            eyebrow=t("settings.scan_rules.eyebrow"),
            title=t("settings.scan_rules.title"),
            description=t("settings.scan_rules.description"),
        )
        self._header.add_to(layout)
        layout.addSpacing(16)

        context_block = QWidget(content)
        context_layout = QVBoxLayout(context_block)
        context_layout.setContentsMargins(0, 0, 0, 0)
        context_layout.setSpacing(4)
        category_text = (
            t(f"nav.{self._root_record.category}") if self._root_record is not None else ""
        )
        path_text = ""
        if self._root_record is not None:
            if self._root_record.online and self._root_record.resolved_root is not None:
                path_text = str(self._root_record.resolved_root)
            else:
                path_text = self._root_record.last_known_path
        category_label = QLabel(t("settings.scan_rules.root_category"), context_block)
        category_label.setObjectName("detailKey")
        self._category_value = WrappedLabel(category_text, context_block)
        self._category_value.setObjectName("detailValue")
        path_label = QLabel(t("settings.scan_rules.root_path"), context_block)
        path_label.setObjectName("detailKey")
        self._path_value = ElidedLabel(context_block, mode=Qt.TextElideMode.ElideMiddle)
        self._path_value.setObjectName("detailValue")
        self._path_value.setText(path_text)
        self._path_value.setToolTip(path_text)
        self._path_value.setAccessibleName(t("settings.scan_rules.root_path"))
        context_layout.addWidget(category_label)
        context_layout.addWidget(self._category_value)
        context_layout.addSpacing(4)
        context_layout.addWidget(path_label)
        context_layout.addWidget(self._path_value)
        layout.addWidget(context_block)
        layout.addSpacing(16)

        (
            names_block,
            self._names_list,
            self._names_empty,
            self._names_input,
        ) = self._build_section(
            content,
            heading_key="settings.scan_rules.names_heading",
            hint_key="settings.scan_rules.names_hint",
            placeholder_key="settings.scan_rules.names_placeholder",
            empty_key="settings.scan_rules.names_empty",
            object_name="scanRulesNamesList",
            input_object_name="scanRulesNamesInput",
        )
        layout.addWidget(names_block)
        layout.addSpacing(16)

        (
            extensions_block,
            self._extensions_list,
            self._extensions_empty,
            self._extensions_input,
        ) = self._build_section(
            content,
            heading_key="settings.scan_rules.extensions_heading",
            hint_key="settings.scan_rules.extensions_hint",
            placeholder_key="settings.scan_rules.extensions_placeholder",
            empty_key="settings.scan_rules.extensions_empty",
            object_name="scanRulesExtensionsList",
            input_object_name="scanRulesExtensionsInput",
        )
        layout.addWidget(extensions_block)
        layout.addSpacing(16)

        self._import_block = self._build_import_block(content)
        layout.addWidget(self._import_block)
        if not self._import_block.isHidden():
            layout.addSpacing(16)

        self._status_label = WrappedLabel("", content)
        self._status_label.setObjectName("settingsHint")
        layout.addWidget(self._status_label)
        layout.addSpacing(12)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._reset_button = QPushButton(t("settings.scan_rules.reset"), content)
        self._reset_button.setObjectName("secondaryButton")
        self._reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_button.clicked.connect(self._reset_rules)
        footer.addWidget(self._reset_button)
        footer.addStretch(1)
        self._close_button = QPushButton(t("settings.scan_rules.close"), content)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.reject)
        footer.addWidget(self._close_button)
        self._save_button = QPushButton(t("settings.scan_rules.save"), content)
        self._save_button.setObjectName("primaryButton")
        self._save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_button.clicked.connect(self._save_rules)
        footer.addWidget(self._save_button)
        layout.addLayout(footer)

    def _build_section(
        self,
        parent: QWidget,
        *,
        heading_key: str,
        hint_key: str,
        placeholder_key: str,
        empty_key: str,
        object_name: str,
        input_object_name: str,
    ) -> tuple[QWidget, QListWidget, WrappedLabel, QLineEdit]:
        t = self._t
        block = QWidget(parent)
        block_layout = QVBoxLayout(block)
        block_layout.setContentsMargins(0, 0, 0, 0)
        block_layout.setSpacing(8)
        heading = QLabel(t(heading_key), block)
        heading.setObjectName("sectionHeading")
        hint = WrappedLabel(t(hint_key), block)
        hint.setObjectName("settingsHint")
        block_layout.addWidget(heading)
        block_layout.addWidget(hint)

        entries = QListWidget(block)
        entries.setObjectName(object_name)
        entries.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        entries.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        entries.setMinimumHeight(110)
        entries.setAccessibleName(t(heading_key))
        block_layout.addWidget(entries)

        empty = WrappedLabel(t(empty_key), block)
        empty.setObjectName("settingsHint")
        block_layout.addWidget(empty)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        line_edit = QLineEdit(block)
        line_edit.setObjectName(input_object_name)
        line_edit.setPlaceholderText(t(placeholder_key))
        line_edit.setMaxLength(_MAX_NAME_LENGTH)
        line_edit.setAccessibleName(t(placeholder_key))
        add_row.addWidget(line_edit, 1)
        add_button = QPushButton(t("settings.scan_rules.add"), block)
        add_button.setObjectName("secondaryButton")
        add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        remove_button = QPushButton(t("settings.scan_rules.remove"), block)
        remove_button.setObjectName("secondaryButton")
        remove_button.setCursor(Qt.CursorShape.PointingHandCursor)
        add_row.addWidget(add_button)
        add_row.addWidget(remove_button)
        block_layout.addLayout(add_row)

        is_extension = object_name == "scanRulesExtensionsList"
        if is_extension:
            self._extensions_add_button = add_button
            self._extensions_remove_button = remove_button
        else:
            self._names_add_button = add_button
            self._names_remove_button = remove_button
        line_edit.returnPressed.connect(
            lambda: self._add_entry(entries, line_edit, is_extension=is_extension)
        )
        add_button.clicked.connect(
            lambda: self._add_entry(entries, line_edit, is_extension=is_extension)
        )
        remove_button.clicked.connect(lambda: self._remove_selected(entries))
        entries.setProperty("isExtensionList", is_extension)
        return block, entries, empty, line_edit

    def _build_import_block(self, parent: QWidget) -> QWidget:
        t = self._t
        block = QWidget(parent)
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        import_block = self._rules.extra.get("import")
        if not isinstance(import_block, Mapping) or not import_block:
            block.hide()
            return block
        heading = QLabel(t("settings.scan_rules.import_heading"), block)
        heading.setObjectName("sectionHeading")
        hint = WrappedLabel(t("settings.scan_rules.import_hint"), block)
        hint.setObjectName("settingsHint")
        lines: list[str] = []
        for key, value in import_block.items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                shown = str(value)
            else:
                shown = json.dumps(value, ensure_ascii=False)
            lines.append(f"{key}: {shown}")
        self._import_value = WrappedLabel("\n".join(lines), block)
        self._import_value.setObjectName("detailValue")
        self._import_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(heading)
        layout.addWidget(hint)
        layout.addWidget(self._import_value)
        return block

    # ------------------------------------------------------------------ list state
    def _reload_lists(self) -> None:
        for widget, values in (
            (self._names_list, self._rules.ignore_names),
            (self._extensions_list, self._rules.ignore_extensions),
        ):
            widget.clear()
            for value in values:
                widget.addItem(value)
        self._refresh_empty_states()

    @staticmethod
    def _list_values(widget: QListWidget) -> list[str]:
        return [widget.item(row).text() for row in range(widget.count())]

    @staticmethod
    def _sort_list(widget: QListWidget, *, casefold: bool) -> None:
        values = [widget.takeItem(0).text() for _ in range(widget.count())]
        values.sort(key=str.casefold if casefold else None)
        for value in values:
            widget.addItem(value)

    def _refresh_empty_states(self) -> None:
        for entries, empty in (
            (self._names_list, self._names_empty),
            (self._extensions_list, self._extensions_empty),
        ):
            has_items = entries.count() > 0
            entries.setVisible(has_items)
            empty.setVisible(not has_items)

    def _set_status(self, key: str, *, error: bool = False, **kwargs: Any) -> None:
        announce_status(self._status_label, self._t(key, **kwargs), transient=not error)
        set_text_tone(self._status_label, "attention" if error else "ink")

    def _add_entry(
        self,
        entries: QListWidget,
        line_edit: QLineEdit,
        *,
        is_extension: bool,
    ) -> None:
        raw = line_edit.text().strip()
        if not raw:
            return
        if is_extension:
            value = raw.casefold().lstrip(".")
            if (
                not value
                or any(char in value for char in "/\\")
                or len(value) > _MAX_EXTENSION_LENGTH
            ):
                self._set_status("settings.scan_rules.error_extension", error=True)
                return
            existing = {item.casefold() for item in self._list_values(entries)}
            if value in existing:
                self._set_status("settings.scan_rules.duplicate")
                return
            entries.addItem(value)
            self._sort_list(entries, casefold=False)
        else:
            if raw in {".", ".."} or "/" in raw or "\\" in raw or len(raw) > _MAX_NAME_LENGTH:
                self._set_status("settings.scan_rules.error_name", error=True)
                return
            existing = {item.casefold() for item in self._list_values(entries)}
            if raw.casefold() in existing:
                self._set_status("settings.scan_rules.duplicate")
                return
            entries.addItem(raw)
            self._sort_list(entries, casefold=True)
        line_edit.clear()
        announce_status(self._status_label, "")
        self._refresh_empty_states()

    def _remove_selected(self, entries: QListWidget) -> None:
        row = entries.currentRow()
        if row < 0:
            return
        entries.takeItem(row)
        self._refresh_empty_states()
        announce_status(self._status_label, "")

    def _merged_payload(self, names: list[str], extensions: list[str]) -> dict[str, Any]:
        payload = self._rules.to_mapping()
        payload["ignore_names"] = names
        payload["ignore_extensions"] = extensions
        return payload

    # ------------------------------------------------------------------ actions
    def _save_rules(self) -> None:
        names = self._list_values(self._names_list)
        extensions = self._list_values(self._extensions_list)
        try:
            validated = ScanRules.from_mapping(self._merged_payload(names, extensions))
            saved = self._service.set_scan_rules(self._root_id, validated)
        except (ScanRulesError, LibraryError) as exc:
            self._set_status("settings.scan_rules.save_failed", error=True, detail=str(exc))
            return
        except Exception as exc:
            logger.exception("Could not save scan rules for root %s", self._root_id)
            self._set_status("settings.scan_rules.save_failed", error=True, detail=str(exc))
            return
        self._rules = saved
        self.saved_rules = saved
        self.changed = True
        self._set_status("settings.scan_rules.saved")

    def _reset_rules(self) -> None:
        try:
            validated = ScanRules.from_mapping(self._merged_payload([], []))
            saved = self._service.set_scan_rules(self._root_id, validated)
        except (ScanRulesError, LibraryError) as exc:
            self._set_status("settings.scan_rules.save_failed", error=True, detail=str(exc))
            return
        except Exception as exc:
            logger.exception("Could not reset scan rules for root %s", self._root_id)
            self._set_status("settings.scan_rules.save_failed", error=True, detail=str(exc))
            return
        self._rules = saved
        self.saved_rules = saved
        self.changed = True
        for widget in (self._names_list, self._extensions_list):
            widget.clear()
        self._refresh_empty_states()
        self._set_status("settings.scan_rules.reset_done")
