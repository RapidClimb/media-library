"""Reusable custom widgets for the shell."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QWidget


class LanguageComboBox(QComboBox):
    """Combo box with a hand cursor; the painted style draws its chevron."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
