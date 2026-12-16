"""Custom-painted Endfield controls: cut-corner buttons, command rail and panels.

QSS cannot express polygon cuts, brushed states keyed on real text metrics, or
subtle contour/hatch layers. These widgets paint the primary shell chrome
directly with QPainter while leaving the existing widget hierarchy and click
behaviour untouched.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QWidget

from .endfield import token_color as _global_token_color

_UI_FAMILIES = ["Saira", "Segoe UI", "Microsoft YaHei UI"]


def _widget_token(widget: QWidget, key: str) -> str:
    """Resolve a token using an optional per-window forced theme."""
    window = widget.window()
    forced = window.property("endfieldTheme") if window is not None else None
    if forced in {"default", "dark"}:
        return _global_token_color(key, str(forced))
    return _global_token_color(key)


def _font(pixel_size: int, weight: int = 600) -> QFont:
    font = QFont()
    font.setFamilies(_UI_FAMILIES)
    font.setPixelSize(pixel_size)
    font.setWeight(QFont.Weight(weight))
    return font


def _cut_path(rect: QRectF, cut: float, *, corner: str = "bottom-right") -> QPainterPath:
    path = QPainterPath()
    cut = max(0.0, min(cut, rect.width() / 3.0, rect.height() / 3.0))
    if corner == "top-right":
        path.moveTo(rect.left(), rect.top())
        path.lineTo(rect.right() - cut, rect.top())
        path.lineTo(rect.right(), rect.top() + cut)
        path.lineTo(rect.right(), rect.bottom())
        path.lineTo(rect.left(), rect.bottom())
    else:
        path.moveTo(rect.left(), rect.top())
        path.lineTo(rect.right(), rect.top())
        path.lineTo(rect.right(), rect.bottom() - cut)
        path.lineTo(rect.right() - cut, rect.bottom())
        path.lineTo(rect.left(), rect.bottom())
    path.closeSubpath()
    return path


class ChamferButton(QPushButton):
    """Button painted as a cut-corner block; style is chosen by objectName.

    It intentionally ignores QSS backgrounds: the base stylesheets keep their
    typography and fallback widgets, while every button in the main shell and
    settings is drawn from the Endfield token palette.
    """

    _NAV = {"navButton", "settingsSidebarButton", "settingsNavButton"}
    _CHOICE = {"themeChoiceButton"}

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ------------------------------------------------------------------ metrics
    def _kind(self) -> str:
        name = self.objectName()
        if name in self._NAV:
            return "nav"
        if name in self._CHOICE:
            return "choice"
        if name == "primaryButton":
            return "primary"
        if name == "miniButton":
            return "mini"
        return "secondary"

    def _measure_font(self) -> QFont:
        kind = self._kind()
        if kind == "nav":
            return _font(13, 700)
        if kind == "choice":
            return _font(13, 700)
        if kind == "mini":
            return _font(11, 600)
        return _font(13, 700)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        kind = self._kind()
        if kind == "nav":
            return QSize(196, 42 if self.objectName() != "navButton" else 44)
        if kind == "choice":
            return QSize(200, 52)
        text = self.text().replace("&&", "&")
        width = QFontMetrics(self._measure_font()).horizontalAdvance(text) + 34
        width = max(width, 58)
        if kind == "primary":
            return QSize(width + 4, 38)
        if kind == "mini":
            return QSize(width, 29)
        return QSize(width, 34)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        kind = self._kind()
        hovered = self.underMouse()
        pressed = self.isDown()
        checked = self.isChecked()
        enabled = self.isEnabled()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        if kind == "nav":
            self._paint_nav(painter, rect, hovered=hovered, pressed=pressed, checked=checked)
            painter.end()
            return
        if kind == "primary":
            if not enabled:
                background, foreground, border = (
                    _widget_token(self, "chip"),
                    _widget_token(self, "ink2"),
                    _widget_token(self, "chip"),
                )
            elif pressed:
                background, foreground, border = (
                    _widget_token(self, "ink"),
                    _widget_token(self, "paper"),
                    _widget_token(self, "ink"),
                )
            elif hovered:
                background, foreground, border = (
                    _widget_token(self, "signal"),
                    _widget_token(self, "on_signal"),
                    _widget_token(self, "signal"),
                )
            else:
                background, foreground, border = (
                    _widget_token(self, "ink"),
                    _widget_token(self, "paper"),
                    _widget_token(self, "ink"),
                )
            cut = 8.0
        elif kind == "choice":
            if not enabled:
                background, foreground, border = (
                    _widget_token(self, "chip"),
                    _widget_token(self, "ink2"),
                    _widget_token(self, "rule"),
                )
            elif checked:
                background, foreground, border = (
                    _widget_token(self, "signal"),
                    _widget_token(self, "on_signal"),
                    _widget_token(self, "signal"),
                )
            elif hovered:
                background, foreground, border = (
                    _widget_token(self, "chip"),
                    _widget_token(self, "ink"),
                    _widget_token(self, "ink"),
                )
            else:
                background, foreground, border = (
                    _widget_token(self, "paper"),
                    _widget_token(self, "ink"),
                    _widget_token(self, "rule"),
                )
            cut = 8.0
        else:
            if not enabled:
                background, foreground, border = (
                    _widget_token(self, "paper"),
                    _widget_token(self, "ink2"),
                    _widget_token(self, "rule"),
                )
            elif checked:
                background, foreground, border = (
                    _widget_token(self, "signal"),
                    _widget_token(self, "on_signal"),
                    _widget_token(self, "signal"),
                )
            elif pressed:
                background, foreground, border = (
                    _widget_token(self, "ink"),
                    _widget_token(self, "paper"),
                    _widget_token(self, "ink"),
                )
            elif hovered:
                background, foreground, border = (
                    _widget_token(self, "signal"),
                    _widget_token(self, "on_signal"),
                    _widget_token(self, "signal"),
                )
            else:
                background, foreground, border = (
                    _widget_token(self, "chip"),
                    _widget_token(self, "ink"),
                    _widget_token(self, "rule"),
                )
            cut = 7.0 if kind == "secondary" else 5.0

        if self.objectName() == "secondaryButton" and self.isCheckable() and checked:
            background, foreground, border = (
                _widget_token(self, "signal"),
                _widget_token(self, "on_signal"),
                _widget_token(self, "signal"),
            )
        path = _cut_path(rect, cut, corner="bottom-right")
        painter.fillPath(path, QColor(background))
        painter.setPen(QPen(QColor(border), 1.0))
        painter.drawPath(path)

        text = self.text().replace("&&", "&")
        font = self._measure_font()
        if kind == "choice":
            font = _font(14, 700)
        elif kind == "primary":
            font = _font(13, 800)
        painter.setFont(font)
        painter.setPen(QColor(foreground))
        if kind == "choice":
            painter.drawText(
                QRectF(rect.left() + 16, rect.top(), rect.width() - 24, rect.height()),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                QFontMetrics(font).elidedText(
                    text, Qt.TextElideMode.ElideRight, int(rect.width() - 30)
                ),
            )
        else:
            painter.drawText(
                QRectF(rect.left(), rect.top(), rect.width(), rect.height()),
                int(Qt.AlignmentFlag.AlignCenter),
                text,
            )
        if self.hasFocus():
            pen = QPen(QColor(foreground), 1.0, Qt.PenStyle.DotLine)
            painter.setPen(pen)
            painter.drawRect(rect.adjusted(2.5, 2.5, -2.5, -2.5))
        painter.end()

    def _paint_nav(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        hovered: bool,
        pressed: bool,
        checked: bool,
    ) -> None:
        del pressed
        command = _widget_token(self, "command")
        if checked:
            background, foreground, border = (
                _widget_token(self, "signal"),
                _widget_token(self, "on_signal"),
                _widget_token(self, "signal"),
            )
        elif hovered:
            background, foreground, border = (
                _widget_token(self, "command_hover"),
                _widget_token(self, "command_text"),
                _widget_token(self, "command_line"),
            )
        else:
            background, foreground, border = (
                command,
                _widget_token(self, "command_text"),
                command,
            )
        path = _cut_path(rect, 8.0, corner="bottom-right")
        # Explicit fill keeps the cut transparent to the parent rail.
        painter.fillPath(path, QColor(background))
        painter.setPen(QPen(QColor(border), 1.0))
        painter.drawPath(path)

        raw = self.text().strip()
        code = ""
        label = raw
        if self.objectName() == "navButton":
            parts = raw.split(None, 1)
            if len(parts) == 2 and parts[0].isdigit():
                code, label = parts[0], parts[1]
        elif self.objectName() == "settingsSidebarButton":
            code = "CFG"
        elif self.objectName() == "settingsNavButton":
            code = "UI"
        label = label.replace("&&", "&")
        code_font = _font(11, 600)
        label_font = _font(13, 800 if checked else 600)
        painter.setFont(code_font)
        code_color = QColor(foreground)
        code_color.setAlpha(170 if not checked else 210)
        painter.setPen(code_color)
        left = rect.left() + 14
        code_width = 34
        painter.drawText(
            QRectF(left, rect.top(), code_width, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            code,
        )
        painter.setFont(label_font)
        painter.setPen(QColor(foreground))
        label_rect = QRectF(
            left + code_width + 6,
            rect.top(),
            rect.width() - (left + code_width + 6) - 12,
            rect.height(),
        )
        painter.drawText(
            label_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            QFontMetrics(label_font).elidedText(
                label, Qt.TextElideMode.ElideRight, int(label_rect.width())
            ),
        )
        # a small chevron for the current record
        if checked:
            pen = QPen(QColor(foreground), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            painter.setPen(pen)
            y = rect.center().y()
            x = rect.right() - 16
            painter.drawLine(QPointF(x - 4, y - 4), QPointF(x, y))
            painter.drawLine(QPointF(x, y), QPointF(x - 4, y + 4))


class CommandRail(QFrame):
    """Dark sidebar chrome with a restrained hatch texture."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor(_widget_token(self, "command")))
        painter.setPen(QPen(QColor(_widget_token(self, "command_line")), 1.0))
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        # subtle 45-degree hatch in the lower part of the rail, clipped to a band
        painter.save()
        band = QRectF(0, rect.height() - 132, rect.width(), 132)
        painter.setClipRect(band)
        painter.setPen(QPen(QColor(237, 237, 237, 13), 1.0))
        for offset in range(-int(band.height()), int(band.width() + band.height()), 9):
            painter.drawLine(
                QPointF(offset, band.bottom()),
                QPointF(offset + band.height(), band.top()),
            )
        painter.restore()
        painter.end()


class TechBackdrop(QWidget):
    """Paper canvas with faint contour curves and a short hatch corner."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        painter.fillRect(self.rect(), QColor(_widget_token(self, "paper")))
        # open contour lines, top-right corner only
        ink = QColor(_widget_token(self, "ink"))
        ink.setAlpha(22)
        painter.setPen(QPen(ink, 1.0))
        for index in range(6):
            path = QPainterPath()
            offset = 18.0 * index
            path.moveTo(w * 0.58 + offset * 0.8, -6)
            path.cubicTo(
                w * 0.74 + offset * 0.6,
                h * 0.09 + offset,
                w * 0.86,
                h * 0.2 + offset * 0.6,
                w + 12,
                h * 0.27 + offset * 0.9,
            )
            painter.drawPath(path)
        # hatch block, lower-left near the empty edge
        hatch_ink = QColor(_widget_token(self, "ink"))
        hatch_ink.setAlpha(20)
        painter.setPen(QPen(hatch_ink, 1.0))
        hatch = QRectF(26, h - 72, 170, 46)
        if hatch.top() > h * 0.45:
            painter.save()
            painter.setClipRect(hatch)
            for offset in range(-60, 240, 8):
                painter.drawLine(
                    QPointF(hatch.left() + offset, hatch.bottom()),
                    QPointF(hatch.left() + offset + 46, hatch.top()),
                )
            painter.restore()
        painter.end()


class CornerPanel(QFrame):
    """A flat paper/panel surface with one cut corner and thin border."""

    def __init__(self, parent: QWidget | None = None, *, cut: float = 14.0) -> None:
        super().__init__(parent)
        self._cut = cut
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, self._cut, corner="bottom-right")
        painter.fillPath(path, QColor(_widget_token(self, "panel")))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawPath(path)
        if self.objectName() == "itemDetailPanel":
            # heavy tab rule along the top edge (does not cross the cut corner)
            painter.setPen(QPen(QColor(_widget_token(self, "ink")), 5.0))
            painter.drawLine(
                rect.left() + 1,
                rect.top() + 1,
                rect.right() - self._cut - 1,
                rect.top() + 1,
            )
        painter.end()


class RailNote(QFrame):
    """Small outlined card on the dark command rail."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _cut_path(rect, 9.0, corner="bottom-right")
        painter.fillPath(path, QColor(_widget_token(self, "command_hover")))
        painter.setPen(QPen(QColor(_widget_token(self, "command_line")), 1.0))
        painter.drawPath(path)
        painter.end()


class AccentTitle(QLabel):
    """A label with the signature yellow block at its left edge."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        if isinstance(text, QWidget) and parent is None:
            parent = text
            text = ""
        super().__init__(text, parent)
        self.setIndent(18)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.fillRect(2, 3, 7, max(0, self.height() - 6), QColor(_widget_token(self, "signal")))
        painter.end()
        super().paintEvent(event)


class BadgeLabel(QLabel):
    """Small painted status badge (replaces QSS dynamic-property rules)."""

    _ALERT_STATES = {
        "offline",
        "missing",
        "staged",
        "bookmark",
        "paused",
        "ended",
        "error",
    }

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        metrics = QFontMetrics(self.font())
        return QSize(max(36, metrics.horizontalAdvance(self.text()) + 20), 24)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0, 0, -0.5, -1)
        state = str(self.property("state") or "")
        if state in self._ALERT_STATES:
            background, foreground = _widget_token(self, "signal"), _widget_token(self, "on_signal")
        else:
            background, foreground = _widget_token(self, "chip"), _widget_token(self, "ink2")
        path = _cut_path(rect, 5.0, corner="bottom-right")
        painter.fillPath(path, QColor(background))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawPath(path)
        painter.setFont(self.font())
        painter.setPen(QColor(foreground))
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self.text())
        painter.end()


class CoverLabel(QLabel):
    """Label that draws a flat chip surface before its pixmap/placeholder text."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.fillRect(rect, QColor(_widget_token(self, "chip")))
        painter.setPen(QPen(QColor(_widget_token(self, "rule")), 1.0))
        painter.drawRect(rect)
        painter.end()
        super().paintEvent(event)


class ThemedFrame(QFrame):
    """Flat surface frame for the player; role comes from its objectName."""

    _SURFACES: dict[str, tuple[str, str | None, str | None]] = {
        "playerControls": ("command", "top", "rule"),
        "playlistPanel": ("panel", "left", "rule"),
        "playlistFooter": ("paper", "top", "rule"),
        "playbackOptions": ("paper", "top", "rule"),
        "transportBar": ("panel", "top", "rule"),
        "sidePanel": ("panel", "left", "rule"),
    }

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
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
        painter.end()


class VideoSurface(QWidget):
    """Always-black viewing surface behind the native mpv window."""

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0d0d0d"))
        painter.end()
