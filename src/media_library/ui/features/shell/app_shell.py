"""AppShell: renders an immutable ChromeModel for a page surface (U1).

The shell owns only presentation and action dispatch.  Pages build a
:class:`ChromeModel` from their state, render it through the shell and connect
the shell's ``actionTriggered`` signal (or inject a command dispatcher); pages
never reach into a window's private widgets.  Both the inline summary strip and
the stacked navigation bar layout are produced from the same model, so changing
the model / shell is enough to change the header and action layout.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ...endfield_buttons import ChamferButton
from ...endfield_labels import ElidedLabel
from ...endfield_polish import set_text_tone
from ...paint_kit import SPACE_SCALE as S
from ...service_contracts import TranslatorText
from ...theme import theme_manager
from .chrome_model import ChromeAction, ChromeModel

logger = logging.getLogger(__name__)

ActionButtonFactory = Callable[[QWidget], QPushButton]


def _default_button_factory(parent: QWidget) -> QPushButton:
    return ChamferButton(parent)


class AppShell(QWidget):
    """Renders one page's chrome from :class:`ChromeModel` and forwards actions."""

    actionTriggered = Signal(str)
    commandRequested = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        translator: TranslatorText,
        button_factory: ActionButtonFactory | None = None,
        preferred_action_object_name: str = "secondaryButton",
        elide_summary: bool = False,
        summary_tone: str = "",
        heading_object_name: str = "",
        shell_object_name: str = "",
    ) -> None:
        super().__init__(parent)
        self._translator = translator
        self._button_factory: ActionButtonFactory = button_factory or _default_button_factory
        self._preferred_action_object_name = preferred_action_object_name
        self._model: ChromeModel | None = None
        self._buttons: dict[str, QPushButton] = {}
        self._command_dispatcher: Callable[[str], None] | None = None
        self._theme_disposer: Callable[[], None] | None = theme_manager.register(
            self, self.apply_theme
        )
        if shell_object_name:
            self.setObjectName(shell_object_name)

        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(S["sm"])
        self._top_row = QHBoxLayout()
        self._top_row.setContentsMargins(0, 0, 0, 0)
        self._top_row.setSpacing(S["sm"])
        self._outer.addLayout(self._top_row)

        self._summary_label: ElidedLabel | QLabel
        if elide_summary:
            self._summary_label = ElidedLabel(self)
            self._summary_label.setMinimumWidth(0)
            self._summary_label.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
        else:
            self._summary_label = QLabel(self)
        if summary_tone:
            set_text_tone(self._summary_label, summary_tone)
        self._summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._outer.addWidget(self._summary_label)

        self._heading_label = QLabel(self)
        if heading_object_name:
            self._heading_label.setObjectName(heading_object_name)
        self._heading_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._heading_label.hide()
        self._summary_label.hide()

        language_changed = getattr(translator, "language_changed", None)
        connect = getattr(language_changed, "connect", None)
        if callable(connect):
            connect(self.retranslate)

    # ------------------------------------------------------------------ public state
    @property
    def model(self) -> ChromeModel | None:
        return self._model

    @property
    def state_id(self) -> str:
        """Stable surface id carried by the current model (never a widget index)."""
        return "" if self._model is None else self._model.surface_id

    @property
    def layout_kind(self) -> str:
        return "" if self._model is None else self._model.layout

    @property
    def summary_label(self) -> QLabel:
        return self._summary_label

    @property
    def heading_label(self) -> QLabel:
        return self._heading_label

    def set_command_dispatcher(self, dispatcher: Callable[[str], None] | None) -> None:
        self._command_dispatcher = dispatcher

    def button(self, action_id: str) -> QPushButton:
        try:
            return self._buttons[action_id]
        except KeyError:
            raise KeyError(f"No chrome action button: {action_id}") from None

    def visible_action_ids(self) -> tuple[str, ...]:
        if self._model is None:
            return ()
        layout_ids = self._ordered_action_ids(self._model)
        return tuple(
            action_id
            for action_id in layout_ids
            if (action := self._model.action(action_id)) is not None and action.visible
        )

    def action_ids(self) -> tuple[str, ...]:
        if self._model is None:
            return ()
        return self._ordered_action_ids(self._model)

    # ------------------------------------------------------------------ rendering
    def render_model(self, model: ChromeModel) -> None:
        if not isinstance(model, ChromeModel):
            raise TypeError("AppShell.render_model expects a ChromeModel.")
        self._model = model

        self._clear_top_row()
        self._outer.removeWidget(self._summary_label)
        self._hide_unused_action_buttons(model)

        leading, trailing = self._split_actions(model)
        for action in leading:
            button = self._sync_action_button(action)
            self._top_row.addWidget(button)

        summary_text = self._resolve_text(model.summary_key, model.summary, model.summary_args)
        self._summary_label.setText(summary_text)
        self._summary_label.setToolTip(summary_text)
        self._summary_label.setAccessibleName(summary_text)
        self._summary_label.setVisible(model.summary_visible)

        heading_text = self._resolve_text(model.heading_key, model.heading, ())
        self._heading_label.setText(heading_text)
        self._heading_label.setVisible(model.heading_visible)

        if model.layout == "inline":
            self._top_row.addWidget(self._summary_label, 1)
            self._top_row.addStretch(1)
            self._heading_label.hide()
        else:
            self._top_row.addWidget(self._heading_label)
            self._top_row.addStretch(1)
            if model.summary_visible:
                self._outer.addWidget(self._summary_label)

        for action in trailing:
            button = self._sync_action_button(action)
            self._top_row.addWidget(button)

        self.setVisible(model.visible)

    def retranslate(self, _language: str | None = None) -> None:
        if self._model is not None:
            self.render_model(self._model)

    def apply_theme(self) -> None:
        for widget in (self, self._summary_label, self._heading_label, *self._buttons.values()):
            widget.update()

    def dispose(self) -> None:
        self._command_dispatcher = None
        disposer = self._theme_disposer
        self._theme_disposer = None
        if disposer is not None:
            disposer()

    # ------------------------------------------------------------------ layout helpers
    @staticmethod
    def _split_actions(
        model: ChromeModel,
    ) -> tuple[tuple[ChromeAction, ...], tuple[ChromeAction, ...]]:
        leading = tuple(
            action
            for action in (*model.primary_actions, *model.secondary_actions)
            if action.placement == "leading"
        )
        trailing = tuple(
            action
            for action in (*model.primary_actions, *model.secondary_actions)
            if action.placement == "trailing"
        )
        return leading, trailing

    def _ordered_action_ids(self, model: ChromeModel) -> tuple[str, ...]:
        leading, trailing = self._split_actions(model)
        return tuple(action.action_id for action in (*leading, *trailing))

    def _clear_top_row(self) -> None:
        while self._top_row.count():
            self._top_row.takeAt(0)

    def _hide_unused_action_buttons(self, model: ChromeModel) -> None:
        active_ids = {action.action_id for action in model.actions}
        for action_id, button in self._buttons.items():
            if action_id not in active_ids:
                button.hide()

    def _sync_action_button(self, action: ChromeAction) -> QPushButton:
        button = self._buttons.get(action.action_id)
        if button is None:
            button = self._button_factory(self)
            object_name = self._action_object_name(action)
            button.setObjectName(object_name)
            button.setAutoDefault(False)
            button.clicked.connect(
                lambda _checked=False, action_id=action.action_id: self._trigger_action(action_id)
            )
            self._buttons[action.action_id] = button
        else:
            object_name = self._action_object_name(action)
            if button.objectName() != object_name:
                button.setObjectName(object_name)
        label = self._resolve_action_text(action)
        tooltip = self._resolve_optional_text(
            action.tooltip_key, action.tooltip_text, action.label_args
        )
        accessible = (
            self._resolve_optional_text(
                action.accessible_key, action.accessible_text, action.label_args
            )
            or label
        )
        button.setText(label)
        button.setToolTip(tooltip)
        button.setAccessibleName(accessible)
        button.setCheckable(action.checkable)
        if action.checkable:
            button.setChecked(action.checked)
        button.setEnabled(action.enabled)
        button.setVisible(action.visible)
        return button

    def _action_object_name(self, action: ChromeAction) -> str:
        if action.role == "primary":
            return "primaryButton"
        return self._preferred_action_object_name

    def _trigger_action(self, action_id: str) -> None:
        model = self._model
        if model is None:
            return
        action = model.action(action_id)
        if action is None:
            return
        if action.command_id:
            dispatcher = self._command_dispatcher
            if dispatcher is not None:
                try:
                    dispatcher(action.command_id)
                except Exception:
                    logger.exception("AppShell command dispatcher failed for %s", action.command_id)
            self.commandRequested.emit(action.command_id)
        self.actionTriggered.emit(action.action_id)

    # ------------------------------------------------------------------ translation
    def _translate(self, key: str, args: tuple[tuple[str, object], ...]) -> str:
        if not key:
            return ""
        if args:
            return self._translator.tr(key, **dict(args))
        return self._translator.tr(key)

    def _resolve_text(
        self,
        key: str,
        fallback: str,
        args: tuple[tuple[str, object], ...],
    ) -> str:
        if key:
            return self._translate(key, args)
        return fallback

    def _resolve_optional_text(
        self, key: str, fallback: str, args: tuple[tuple[str, object], ...]
    ) -> str:
        if fallback:
            return fallback
        if key:
            return self._translate(key, args)
        return ""

    def _resolve_action_text(self, action: ChromeAction) -> str:
        if action.label_text:
            return action.label_text
        if action.label_key:
            return self._translate(action.label_key, action.label_args)
        return action.command_id


__all__ = ["AppShell"]
