"""Dialog for adding and removing library folders per category."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..categories import category_label_key
from ..i18n import Translator
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryService
from .dialog_scaffold import DialogHeader
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .list_rows import apply_two_line_row
from .paint_kit import widget_token
from .scan_rules_dialog import ScanRulesDialog
from .widgets import LanguageComboBox

logger = logging.getLogger(__name__)


class RootsDialog(QDialog):
    """Manage one or more local folders for each folder-based category."""

    def __init__(
        self,
        service: LibraryService,
        translator: Translator,
        parent: QWidget | None = None,
        *,
        initial_category: str = "games",
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._translator = translator
        self._t = translator.tr
        self._changed = False
        self._rules_changed = False
        self._current_category = (
            initial_category if initial_category in FOLDER_CATEGORIES else FOLDER_CATEGORIES[0]
        )
        self.setObjectName("rootsDialog")
        self.setWindowTitle(self._t("settings.roots.title"))
        self.setModal(True)
        self.setMinimumSize(700, 500)
        self.resize(820, 580)
        self._build_ui()
        polish_endfield(self)
        self._category_combo.setCurrentIndex(FOLDER_CATEGORIES.index(self._current_category))
        self._reload_roots()

    @property
    def roots_changed(self) -> bool:
        return self._changed

    @property
    def rules_changed(self) -> bool:
        return self._rules_changed

    @property
    def current_category(self) -> str:
        return self._current_category

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._header = DialogHeader(
            self,
            eyebrow=t("settings.roots.eyebrow"),
            title=t("settings.roots.title"),
            description=t("settings.roots.description"),
        )
        self._header.add_to(layout)
        layout.addSpacing(24)

        selector_row = QHBoxLayout()
        selector_row.setSpacing(12)
        category_label = QLabel(t("settings.roots.category_label"), self)
        category_label.setObjectName("fieldLabel")
        self._category_combo = LanguageComboBox(self)
        self._category_combo.setObjectName("categoryCombo")
        self._category_combo.setMinimumWidth(190)
        for category in FOLDER_CATEGORIES:
            self._category_combo.addItem(t(category_label_key(category)), category)
        self._category_combo.currentIndexChanged.connect(self._on_category_changed)
        selector_row.addWidget(category_label)
        selector_row.addWidget(self._category_combo)
        selector_row.addStretch(1)
        layout.addLayout(selector_row)
        layout.addSpacing(16)

        roots_heading = QLabel(t("settings.roots.list_heading"), self)
        roots_heading.setObjectName("sectionHeading")
        layout.addWidget(roots_heading)
        layout.addSpacing(8)
        self._roots_list = QListWidget(self)
        self._roots_list.setObjectName("rootsList")
        self._roots_list.setMinimumHeight(215)
        self._roots_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._roots_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._roots_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._roots_list.currentRowChanged.connect(self._update_remove_enabled)
        layout.addWidget(self._roots_list, 1)
        layout.addSpacing(12)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        self._add_button = QPushButton(t("settings.roots.add"), self)
        self._add_button.setObjectName("primaryButton")
        self._add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_button.clicked.connect(self._on_add_folder)
        self._remove_button = QPushButton(t("settings.roots.remove"), self)
        self._remove_button.setObjectName("dangerButton")
        self._remove_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_button.clicked.connect(self._on_remove_folder)
        self._remove_button.setEnabled(False)
        self._rules_button = QPushButton(t("settings.roots.rules"), self)
        self._rules_button.setObjectName("secondaryButton")
        self._rules_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rules_button.clicked.connect(self._on_scan_rules)
        self._rules_button.setEnabled(False)
        self._done_button = QPushButton(t("settings.roots.done"), self)
        self._done_button.setObjectName("secondaryButton")
        self._done_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._done_button.clicked.connect(self.accept)
        button_row.addWidget(self._add_button)
        button_row.addWidget(self._remove_button)
        button_row.addWidget(self._rules_button)
        button_row.addStretch(1)
        button_row.addWidget(self._done_button)
        layout.addLayout(button_row)
        layout.addSpacing(16)

        hint = QLabel(t("settings.roots.hint"), self)
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _on_category_changed(self, index: int) -> None:
        category = self._category_combo.itemData(index)
        if isinstance(category, str) and category in FOLDER_CATEGORIES:
            self._current_category = category
            self._reload_roots()

    def _reload_roots(self, select_root_id: int | None = None) -> None:
        t = self._t
        self._roots_list.blockSignals(True)
        self._roots_list.clear()
        roots = self._service.list_roots(self._current_category)
        row_to_select = 0 if roots else -1
        for index, root in enumerate(roots):
            online_text = t("library.status.online") if root.online else t("library.status.offline")
            path_text = (
                str(root.resolved_root)
                if root.online and root.resolved_root is not None
                else root.last_known_path
            )
            text = f"{online_text} / {path_text}"
            primary_text = online_text
            if root.is_default:
                default_text = t("settings.roots.default")
                text += f" / {default_text}"
                primary_text += f" / {default_text}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, root.id)
            item.setToolTip(path_text)
            if not root.online:
                item.setForeground(QBrush(widget_token(self, "ink2")))
            self._roots_list.addItem(item)
            apply_two_line_row(self._roots_list, item, primary=primary_text, secondary=path_text)
            if root.id == select_root_id:
                row_to_select = index
        if roots:
            self._roots_list.setCurrentRow(row_to_select)
        self._roots_list.blockSignals(False)
        self._update_remove_enabled(self._roots_list.currentRow())

    def _update_remove_enabled(self, row: int) -> None:
        self._remove_button.setEnabled(row >= 0)
        self._rules_button.setEnabled(row >= 0)

    def _on_scan_rules(self) -> None:
        root_id = self.selected_root_id()
        if root_id is None:
            return
        dialog = ScanRulesDialog(self._service, self._translator, root_id, self)
        exec_and_release(dialog)
        if dialog.changed:
            self._rules_changed = True

    def _on_add_folder(self) -> None:
        t = self._t
        start_dir = self._service.paths.home
        current = self._roots_list.currentItem()
        if current is not None:
            candidate = current.toolTip()
            if candidate and Path(candidate).is_dir():
                start_dir = Path(candidate)
        folder = QFileDialog.getExistingDirectory(
            self,
            t("settings.roots.choose_title"),
            str(start_dir),
            QFileDialog.Option.ShowDirsOnly,
        )
        if not folder:
            return
        try:
            root = self._service.add_root(self._current_category, folder)
        except LibraryError as exc:
            logger.warning("Could not add library folder %s: %s", folder, exc)
            QMessageBox.warning(
                self,
                t("settings.roots.error_title"),
                t("settings.roots.error_add", detail=str(exc)),
            )
            return
        self._changed = True
        self._reload_roots(select_root_id=root.id)

    def _on_remove_folder(self) -> None:
        item = self._roots_list.currentItem()
        if item is None:
            return
        root_id = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(root_id, int):
            return
        t = self._t
        answer = QMessageBox.question(
            self,
            t("settings.roots.remove_title"),
            t("settings.roots.remove_confirm", path=item.toolTip()),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._service.remove_root(root_id)
        self._changed = True
        self._reload_roots()

    def selected_root_id(self) -> int | None:
        item = self._roots_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, int) else None
