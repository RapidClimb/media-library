"""Launch-action editor for one game: multiple commands, arguments, and tracking modes.

The dialog only edits catalog rows through :class:`~media_library.games.GameService`.
It never moves, renames, or deletes game files. Choosing an executable is limited
to ``.exe`` files inside the game item's own folder; the service re-validates every
path on save, and validation errors are shown inline without closing the dialog.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..games import DEFAULT_TRACKING_MODE, TRACKING_MODES, GameAction, GameError
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton

if TYPE_CHECKING:
    from ..games import GameService
    from ..i18n import Translator
    from ..library import LibraryItem

logger = logging.getLogger(__name__)

_ERRORS = (GameError, sqlite3.Error)

__all__ = ["GameActionsDialog"]


class GameActionsDialog(QDialog):
    """List, create, edit, delete, and pick the default launch action of one game."""

    def __init__(
        self,
        games: GameService,
        item: LibraryItem,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._games = games
        self._item = item
        self._t = translator.tr
        self._actions: list[GameAction] = []
        self._editing_id: int | None = None
        self._executable_path = ""
        self.changed = False

        self.setObjectName("gameActionsDialog")
        self.setWindowTitle(self._t("game.actions.window_title", title=item.effective_title))
        self.setModal(True)
        self.setMinimumSize(760, 580)
        self.resize(900, 660)
        self._build_ui()
        polish_endfield(self)
        self._reload_actions()
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ UI construction
    def _new_button(self, object_name: str, handler) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def _new_label(self, key: str, parent: QWidget) -> QLabel:
        label = QLabel(self._t(key), parent)
        label.setObjectName("fieldLabel")
        return label

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        heading = QVBoxLayout()
        heading.setSpacing(2)
        badge = QLabel(t("game.actions.badge"), self)
        badge.setObjectName("eyebrow")
        title = QLabel(self._item.effective_title, self)
        title.setObjectName("dialogTitle")
        title.setWordWrap(True)
        heading.addWidget(badge)
        heading.addWidget(title)
        layout.addLayout(heading)
        layout.addSpacing(6)

        description = QLabel(t("game.actions.description"), self)
        description.setObjectName("dialogDescription")
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(18)

        # Left column: stored actions.
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self._new_label("game.actions.list_title", self))
        self._actions_list = QListWidget(self)
        self._actions_list.setObjectName("gameActionsList")
        self._actions_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._actions_list.setMinimumWidth(250)
        self._actions_list.setAlternatingRowColors(False)
        self._actions_list.currentRowChanged.connect(self._on_row_changed)
        left.addWidget(self._actions_list, 1)
        self._new_button_widget = self._new_button("primaryButton", self._on_new_action)
        self._new_button_widget.setText(t("game.actions.new"))
        left.addWidget(self._new_button_widget)
        body.addLayout(left, 0)

        # Right column: the action editor.
        right = QVBoxLayout()
        right.setSpacing(8)
        self._editor_title = QLabel(self)
        self._editor_title.setObjectName("sectionHeading")
        right.addWidget(self._editor_title)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)

        self._name_edit = QLineEdit(self)
        self._name_edit.setObjectName("gameActionNameEdit")
        self._name_edit.setPlaceholderText(t("game.actions.name.placeholder"))
        self._name_edit.setClearButtonEnabled(True)
        self._name_label = self._new_label("game.actions.name.label", self)
        self._name_label.setBuddy(self._name_edit)
        form.addRow(self._name_label, self._name_edit)

        executable_row = QHBoxLayout()
        executable_row.setSpacing(8)
        self._executable_edit = QLineEdit(self)
        self._executable_edit.setObjectName("gameActionExecutableEdit")
        self._executable_edit.setReadOnly(True)
        self._executable_edit.setPlaceholderText(t("game.actions.executable.placeholder"))
        executable_row.addWidget(self._executable_edit, 1)
        self._browse_button = self._new_button("secondaryButton", self._on_browse)
        self._browse_button.setText(t("game.actions.browse"))
        executable_row.addWidget(self._browse_button, 0)
        self._executable_label = self._new_label("game.actions.executable.label", self)
        self._executable_label.setBuddy(self._executable_edit)
        form.addRow(self._executable_label, executable_row)

        self._arguments_edit = QLineEdit(self)
        self._arguments_edit.setObjectName("gameActionArgumentsEdit")
        self._arguments_edit.setPlaceholderText(t("game.actions.arguments.placeholder"))
        self._arguments_label = self._new_label("game.actions.arguments.label", self)
        self._arguments_label.setBuddy(self._arguments_edit)
        form.addRow(self._arguments_label, self._arguments_edit)

        self._working_directory_edit = QLineEdit(self)
        self._working_directory_edit.setObjectName("gameActionWorkingDirectoryEdit")
        self._working_directory_edit.setPlaceholderText(
            t("game.actions.working_directory.placeholder")
        )
        self._working_directory_label = self._new_label(
            "game.actions.working_directory.label", self
        )
        self._working_directory_label.setBuddy(self._working_directory_edit)
        form.addRow(self._working_directory_label, self._working_directory_edit)

        self._tracking_combo = QComboBox(self)
        self._tracking_combo.setObjectName("gameActionTrackingCombo")
        for mode in TRACKING_MODES:
            self._tracking_combo.addItem(t(f"game.actions.tracking.{mode}"), mode)
        self._tracking_combo.currentIndexChanged.connect(self._update_tracking_hint)
        self._tracking_label = self._new_label("game.actions.tracking.label", self)
        self._tracking_label.setBuddy(self._tracking_combo)
        form.addRow(self._tracking_label, self._tracking_combo)
        right.addLayout(form)

        self._tracking_hint_label = QLabel(self)
        self._tracking_hint_label.setObjectName("gameActionTrackingHint")
        self._tracking_hint_label.setWordWrap(True)
        set_text_tone(self._tracking_hint_label, "muted")
        right.addWidget(self._tracking_hint_label)
        right.addSpacing(4)

        editor_buttons = QHBoxLayout()
        editor_buttons.setSpacing(8)
        self._save_button = self._new_button("primaryButton", self._on_save)
        self._save_button.setText(t("game.actions.save"))
        editor_buttons.addWidget(self._save_button)
        self._default_button = self._new_button("secondaryButton", self._on_set_default)
        self._default_button.setText(t("game.actions.set_default"))
        editor_buttons.addWidget(self._default_button)
        self._delete_button = self._new_button("secondaryButton", self._on_delete)
        self._delete_button.setText(t("game.actions.delete"))
        editor_buttons.addWidget(self._delete_button)
        editor_buttons.addStretch(1)
        right.addLayout(editor_buttons)
        right.addStretch(1)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        layout.addSpacing(8)

        self._status_label = QLabel(self)
        self._status_label.setObjectName("gameActionsStatus")
        self._status_label.setWordWrap(True)
        self._status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_text_tone(self._status_label, "muted")
        layout.addWidget(self._status_label)
        layout.addSpacing(4)

        hint = QLabel(t("game.actions.hint"), self)
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(8)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self._close_button = self._new_button("secondaryButton", self.close)
        self._close_button.setText(t("game.actions.close"))
        footer.addWidget(self._close_button)
        layout.addLayout(footer)

    # ------------------------------------------------------------------ state and refresh
    def _selected_action(self) -> GameAction | None:
        row = self._actions_list.currentRow()
        if 0 <= row < len(self._actions):
            return self._actions[row]
        return None

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self._status_label.setText(text)
        set_text_tone(self._status_label, "attention" if error else "ink")

    def _reload_actions(self, *, select_id: int | None = None) -> None:
        error_text: str | None = None
        try:
            actions = list(self._games.list_actions(self._item.id))
        except _ERRORS as exc:
            logger.warning("Could not list launch actions for item %s: %s", self._item.id, exc)
            actions = []
            error_text = self._t("game.actions.error.load", detail=str(exc))
        self._actions = actions
        self._actions_list.blockSignals(True)
        self._actions_list.clear()
        for action in actions:
            text = self._t(
                "game.actions.list.entry",
                name=action.name,
                executable=action.executable_relative_path,
            )
            if action.is_default:
                text = f"{text}  ·  {self._t('game.actions.default_mark')}"
            entry = QListWidgetItem(text)
            entry.setData(Qt.ItemDataRole.UserRole, action.id)
            entry.setToolTip(
                self._t(f"game.actions.tracking.{action.tracking_mode}")
                + f"\n{action.executable_relative_path}"
            )
            self._actions_list.addItem(entry)
        self._actions_list.blockSignals(False)
        if not actions:
            self._reset_form()
            if error_text is not None:
                self._show_status(error_text, error=True)
            else:
                self._show_status(self._t("game.actions.empty"))
            self._update_action_state()
            return
        wanted = select_id if select_id is not None else self._editing_id
        row = next(
            (index for index, action in enumerate(actions) if action.id == wanted),
            0,
        )
        self._actions_list.setCurrentRow(row)
        self._load_action(actions[row])
        self._update_action_state()

    def _load_action(self, action: GameAction) -> None:
        self._editing_id = action.id
        self._editor_title.setText(self._t("game.actions.editor.edit_title"))
        self._name_edit.setText(action.name)
        self._executable_path = str(Path(self._item.full_path) / action.executable_relative_path)
        self._executable_edit.setText(action.executable_relative_path)
        self._arguments_edit.setText(action.arguments)
        self._working_directory_edit.setText(action.working_directory)
        index = self._tracking_combo.findData(action.tracking_mode)
        self._tracking_combo.setCurrentIndex(index if index >= 0 else 0)
        self._update_tracking_hint()
        self._status_label.clear()
        self._update_action_state()

    def _reset_form(self) -> None:
        self._editing_id = None
        self._executable_path = ""
        self._editor_title.setText(self._t("game.actions.editor.new_title"))
        self._name_edit.clear()
        self._executable_edit.clear()
        self._arguments_edit.clear()
        self._working_directory_edit.clear()
        index = self._tracking_combo.findData(DEFAULT_TRACKING_MODE)
        self._tracking_combo.setCurrentIndex(index if index >= 0 else 0)
        self._update_tracking_hint()
        self._status_label.clear()

    def _update_action_state(self) -> None:
        action = self._selected_action()
        self._delete_button.setEnabled(action is not None)
        self._default_button.setEnabled(action is not None and not action.is_default)

    def _update_tracking_hint(self) -> None:
        mode = self._tracking_combo.currentData() or DEFAULT_TRACKING_MODE
        self._tracking_hint_label.setText(self._t(f"game.actions.tracking.{mode}.hint"))

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._actions):
            self._load_action(self._actions[row])

    # ------------------------------------------------------------------ handlers
    def _on_new_action(self) -> None:
        self._actions_list.blockSignals(True)
        self._actions_list.setCurrentRow(-1)
        self._actions_list.clearSelection()
        self._actions_list.blockSignals(False)
        self._reset_form()
        self._update_action_state()
        self._name_edit.setFocus()

    def _on_browse(self) -> None:
        start_dir = self._item.full_path
        if self._executable_path:
            candidate = Path(self._executable_path)
            if candidate.parent.is_dir():
                start_dir = str(candidate.parent)
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("game.actions.browse.title"),
            start_dir,
            self._t("game.choose.filter"),
        )
        if not selected:
            return
        root = Path(self._item.full_path).resolve()
        candidate = Path(selected).resolve()
        try:
            relative = candidate.relative_to(root)
        except ValueError:
            self._show_status(self._t("game.actions.error.executable"), error=True)
            return
        if candidate.suffix.casefold() != ".exe" or not candidate.is_file():
            self._show_status(self._t("game.actions.error.executable"), error=True)
            return
        self._executable_path = str(candidate)
        self._executable_edit.setText(relative.as_posix())
        self._status_label.clear()

    def _on_save(self) -> None:
        executable = self._executable_path
        if not executable:
            self._show_status(self._t("game.actions.error.executable"), error=True)
            return
        arguments = self._arguments_edit.text()
        working_directory = self._working_directory_edit.text()
        tracking_mode = self._tracking_combo.currentData() or DEFAULT_TRACKING_MODE
        try:
            if self._editing_id is None:
                saved = self._games.create_action(
                    self._item,
                    name=self._name_edit.text(),
                    executable_path=executable,
                    arguments=arguments,
                    working_directory=working_directory,
                    tracking_mode=tracking_mode,
                )
            else:
                saved = self._games.update_action(
                    self._item,
                    self._editing_id,
                    name=self._name_edit.text(),
                    executable_path=executable,
                    arguments=arguments,
                    working_directory=working_directory,
                    tracking_mode=tracking_mode,
                )
        except _ERRORS as exc:
            logger.warning("Could not save launch action for item %s: %s", self._item.id, exc)
            self._show_status(self._t("game.actions.error.save", detail=str(exc)), error=True)
            return
        self.changed = True
        self._reload_actions(select_id=saved.id)
        self._show_status(self._t("game.actions.saved"))

    def _on_delete(self) -> None:
        action = self._selected_action()
        if action is None or self._editing_id is None:
            return
        answer = QMessageBox.question(
            self,
            self._t("game.actions.confirm_delete_title"),
            self._t("game.actions.confirm_delete_message", name=action.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._games.delete_action(self._item.id, action.id)
        except _ERRORS as exc:
            logger.warning("Could not delete launch action %s: %s", action.id, exc)
            self._show_status(self._t("game.actions.error.delete", detail=str(exc)), error=True)
            return
        self.changed = True
        self._editing_id = None
        self._reload_actions()
        self._show_status(self._t("game.actions.deleted"))

    def _on_set_default(self) -> None:
        action = self._selected_action()
        if action is None or self._editing_id is None:
            return
        try:
            self._games.set_default_action(self._item.id, action.id)
        except _ERRORS as exc:
            logger.warning("Could not set default launch action %s: %s", action.id, exc)
            self._show_status(self._t("game.actions.error.default", detail=str(exc)), error=True)
            return
        self.changed = True
        self._reload_actions(select_id=action.id)
        self._show_status(self._t("game.actions.default_set"))

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())
