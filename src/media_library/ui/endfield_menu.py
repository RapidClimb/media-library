"""Endfield-styled menu widget built from the shared command registry."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu, QWidget

from .command_registry import CommandContext, CommandRegistry, CommandSpec
from .paint_kit import ui_font


class EndfieldMenu(QMenu):
    """QMenu painted by :class:`EndfieldStyle` with registry-backed actions.

    The menu never applies style sheets.  Group headings, shortcut labels,
    checked marks, disabled reasons and focus brackets are painted by the
    application style, so every menu shares the same visual language.
    """

    def __init__(self, parent: QWidget | None = None, title: str = "") -> None:
        super().__init__(parent)
        if title:
            self.setTitle(title)
        self.setObjectName("endfieldMenu")
        self.setToolTipsVisible(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFont(ui_font(13, 500))

    def add_header(self, text: str) -> QAction:
        """Add a group heading (rendered as a muted section label, not a row)."""
        return self.addSection(text)

    def add_command(
        self,
        registry: CommandRegistry,
        spec: CommandSpec,
        *,
        context: CommandContext | None = None,
        show_shortcut: bool = True,
    ) -> QAction:
        resolved = registry.resolve(spec, context)
        action = QAction(resolved.title, self)
        action.setData(spec.id)
        if show_shortcut and spec.shortcut:
            action.setShortcut(QKeySequence(spec.shortcut))
        if spec.checked is not None:
            action.setCheckable(True)
            action.setChecked(resolved.checked)
        if spec.enabled is not None:
            action.setEnabled(resolved.enabled)
        if not resolved.enabled:
            action.setToolTip(resolved.reason)
            action.setStatusTip(resolved.reason)
        if spec.action is not None:
            ctx = context if context is not None else CommandContext()
            action.triggered.connect(
                lambda _checked=False, callback=spec.action, command_ctx=ctx: callback(command_ctx)
            )
        self.addAction(action)
        return action

    def add_disabled_note(self, text: str) -> QAction:
        action = self.addAction(text)
        action.setEnabled(False)
        return action
