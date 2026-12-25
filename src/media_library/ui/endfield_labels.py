"""Painted label widgets and media surfaces."""

from __future__ import annotations

from typing import ClassVar, overload

from PySide6.QtCore import (
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QWidget

from .paint_kit import (
    cut_path as _cut_path,
)
from .paint_kit import (
    elide,
    elide_middle,
    text_width,
)
from .paint_kit import widget_token as _widget_token


class AccentTitle(QLabel):
    """A plain page-title label (kept as a distinct type for object names).

    The decorative yellow block that used to sit at the left edge was removed
    with the P3 accent reduction: signal yellow is a fill for current/attention
    states, not an ornament beside headings.
    """

    @overload
    def __init__(self, text: str = "", parent: QWidget | None = None) -> None: ...

    @overload
    def __init__(self, text: QWidget, parent: None = None) -> None: ...

    def __init__(self, text: str | QWidget = "", parent: QWidget | None = None) -> None:
        if isinstance(text, QWidget):
            if parent is None:
                parent = text
            text = ""
        super().__init__(text, parent)


class BadgeLabel(QLabel):
    """Small painted status badge (replaces QSS dynamic-property rules)."""

    _FLAG_STATES: ClassVar[set[str]] = {"offline", "missing", "error"}
    _ALERT_STATES: ClassVar[set[str]] = {
        "offline",
        "missing",
        "staged",
        "bookmark",
        "paused",
        "ended",
        "error",
    }

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        extra = 14 if str(self.property("state") or "") in self._FLAG_STATES else 0
        return QSize(max(40, text_width(self.text(), self.font()) + 22 + extra), 24)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0, 0, -0.5, -1)
        state = str(self.property("state") or "")
        flagged = state in self._FLAG_STATES
        if flagged:
            background, foreground = _widget_token(self, "signal"), _widget_token(self, "on_signal")
        else:
            background, foreground = _widget_token(self, "chip"), _widget_token(self, "ink2")
        path = _cut_path(rect, 5.0, corner="bottom-right")
        painter.fillPath(path, background)
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawPath(path)
        painter.setFont(self.font())
        painter.setPen(foreground)
        text_rect = self.rect()
        if flagged:
            # Yellow flag only for true attention states; the flag shape means
            # the status is not conveyed by colour alone.
            left = rect.left() + 9.0
            top = rect.top() + 6.0
            painter.drawLine(QPointF(left, top), QPointF(left, rect.bottom() - 5.0))
            painter.setBrush(foreground)
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(left, top),
                        QPointF(left + 9.0, top + 2.5),
                        QPointF(left, top + 5.0),
                    ]
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            text_rect = self.rect().adjusted(13, 0, 0, 0)
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignCenter), self.text())
        painter.end()


class CoverLabel(QLabel):
    """Hatched chip surface drawn before its pixmap or placeholder text."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.fillRect(rect, QColor(_widget_token(self, "chip")))
        hatch = QColor(_widget_token(self, "rule"))
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(QPen(hatch, 1.0))
        step = 12
        for offset in range(-int(rect.height()), int(rect.width() + rect.height()), step):
            painter.drawLine(
                QPointF(rect.left() + offset, rect.bottom()),
                QPointF(rect.left() + offset + rect.height(), rect.top()),
            )
        painter.restore()
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawRect(rect)
        painter.end()
        super().paintEvent(event)


class ElidedLabel(QLabel):
    """Single-line label that middle-elides long paths without widening layouts.

    ``text()`` still returns the full source string, while the painted label
    uses the available width. Set the full value as tooltip or accessible name
    by the caller when the complete value should remain discoverable.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideMiddle,
    ) -> None:
        super().__init__(parent)
        self._full_text = ""
        self._elide_mode = mode
        self.setWordWrap(False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        self._full_text = str(text)
        self._apply_elision()

    def text(self) -> str:
        return self._full_text

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._apply_elision()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._apply_elision()

    def _apply_elision(self) -> None:
        width = max(0.0, float(self.contentsRect().width()))
        if self._elide_mode == Qt.TextElideMode.ElideMiddle:
            shown = elide_middle(self._full_text, self.font(), width)
        else:
            shown = elide(self._full_text, self.font(), width)
        QLabel.setText(self, shown)


class ThemedFrame(QFrame):
    """Flat surface frame for the player; role comes from its objectName."""

    _SURFACES: ClassVar[dict[str, tuple[str, str | None, str | None]]] = {
        "playerControls": ("command", "top", "rule"),
        "playlistPanel": ("panel", "left", "rule"),
        "nowPlayingBlock": ("paper", "bottom", "rule"),
        "playlistFooter": ("paper", "top", "rule"),
        "playbackOptions": ("paper", "top", "rule"),
        "chaptersPanel": ("panel", "top", "rule"),
        "transportBar": ("panel", "top", "rule"),
        "sidePanel": ("panel", "left", "rule"),
        "readerPaper": ("panel", "all", "rule"),
        "readerToc": ("panel", "right", "rule"),
    }

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        surface = self._SURFACES.get(self.objectName())
        if surface is None:
            super().paintEvent(event)
            return
        del event
        color_key, edge, edge_color_key = surface
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor(_widget_token(self, color_key)))
        if edge and edge_color_key:
            painter.setPen(QPen(QColor(_widget_token(self, edge_color_key)), 1.0))
            if edge == "top":
                painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())
            elif edge == "left":
                painter.drawLine(rect.left(), rect.top(), rect.left(), rect.bottom())
            elif edge == "right":
                painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
            elif edge == "all":
                pen = QPen(QColor(_widget_token(self, edge_color_key)), 1.0)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.end()


class VideoSurface(QWidget):
    """Always-black viewing surface behind the native mpv window."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), _widget_token(self, "command"))
        painter.end()
