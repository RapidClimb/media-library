"""Reusable custom widgets for the shell."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QComboBox, QWidget

from .endfield import token_color


class LanguageComboBox(QComboBox):
    """Combo box whose chevron stays visible on the custom dark theme."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)  # type: ignore[arg-type]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(token_color("ink")), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        center_y = self.height() / 2
        right = self.width() - 13
        painter.drawPolyline(
            QPolygonF(
                [
                    QPointF(right - 10, center_y - 2),
                    QPointF(right - 5, center_y + 3),
                    QPointF(right, center_y - 2),
                ]
            )
        )
        painter.end()
