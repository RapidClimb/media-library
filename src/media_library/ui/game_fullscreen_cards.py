"""Large painted game cards and responsive grid for the full-screen browser."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QGridLayout,
    QSizePolicy,
    QWidget,
)

from ..library import LibraryItem
from .features.theme import DEFAULT_BREAKPOINTS
from .features.theme import DEFAULT_LAYOUT_SPEC as LAYOUT
from .paint_kit import (
    cut_path,
    draw_focus_keyline,
    text_width,
    ui_font,
    widget_theme,
    widget_token,
)
from .rendering import (
    elide_text,
    fullscreen_badge_rect,
    fullscreen_badge_width,
    fullscreen_card_geometry,
)
from .theme import card_palette

MIN_FULLSCREEN_SIZE = (LAYOUT.min_fullscreen_width, LAYOUT.min_fullscreen_height)
CARD_MIN_WIDTH = LAYOUT.game_card_min_width
CARD_MIN_HEIGHT = LAYOUT.game_card_min_height


def responsive_columns(width: int) -> int:
    """Return the game-card column count for *width* from breakpoint tokens."""
    available = max(0, int(width))
    if available < DEFAULT_BREAKPOINTS.game_grid_single_max:
        return 1
    if available < DEFAULT_BREAKPOINTS.game_grid_double_max:
        return 2
    return 3


class GameFullscreenCard(QAbstractButton):
    """One painted large game card; Enter/Space selects without launching."""

    cardFocused = Signal(int)

    def __init__(
        self,
        index: int,
        item: LibraryItem,
        *,
        status_text: str,
        last_started_text: str,
        total_text: str,
        unavailable_text: str,
        accessible_text: str,
        active: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.index = index
        self.item = item
        self.status_text = status_text
        self.last_started_text = last_started_text
        self.total_text = total_text
        self.unavailable_text = unavailable_text
        self._active = active
        self._selected = False
        self._hovered = False
        self._cover = QPixmap(item.cover_path) if item.cover_path else QPixmap()
        self._cover_cache: QPixmap | None = None
        self._cover_cache_size: tuple[int, int] | None = None
        self.setCheckable(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumSize(CARD_MIN_WIDTH, CARD_MIN_HEIGHT)
        self.setAccessibleName(accessible_text)
        self.setAccessibleDescription(accessible_text)
        self.setToolTip(accessible_text)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def sizeHint(self) -> QSize:  # Qt override
        return QSize(CARD_MIN_WIDTH, CARD_MIN_HEIGHT)

    def minimumSizeHint(self) -> QSize:  # Qt override
        return QSize(CARD_MIN_WIDTH, CARD_MIN_HEIGHT)

    @property
    def selected(self) -> bool:
        return self._selected

    def set_selected(self, selected: bool) -> None:
        if self._selected == selected:
            return
        self._selected = selected
        self.update()

    def set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        self.update()

    def focusInEvent(self, event: Any) -> None:  # Qt override
        super().focusInEvent(event)
        self.cardFocused.emit(self.index)
        self.update()

    def focusOutEvent(self, event: Any) -> None:  # Qt override
        super().focusOutEvent(event)
        self.update()

    def enterEvent(self, event: Any) -> None:  # Qt override
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # Qt override
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def _cover_for(self, width: int, height: int) -> QPixmap:
        if self._cover.isNull() or width <= 0 or height <= 0:
            return QPixmap()
        if self._cover_cache_size != (width, height) or self._cover_cache is None:
            self._cover_cache = self._cover.scaled(
                width,
                height,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._cover_cache_size = (width, height)
        return self._cover_cache

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        palette = card_palette(widget_theme(self))
        geometry = fullscreen_card_geometry(self.width(), self.height())
        rect = geometry.rect
        cut = LAYOUT.cut_panel
        card_path = cut_path(rect, cut, corner="bottom-right")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setClipPath(card_path)

        background = QColor(palette["hover_bg"] if self._hovered else palette["card_bg"])
        painter.fillPath(card_path, background)

        width = int(rect.width())
        cover_height = int(geometry.cover.height())
        cover_rect = geometry.cover.toRect()
        painter.fillRect(cover_rect, QColor(palette["cover_bg"]))
        cover = self._cover_for(card_width := width, cover_height)
        if not cover.isNull():
            source_x = max(0, (cover.width() - card_width) // 2)
            source_y = max(0, (cover.height() - cover_height) // 2)
            painter.drawPixmap(
                cover_rect, cover, QRect(source_x, source_y, card_width, cover_height)
            )
        else:
            placeholder_font = ui_font(38, 800)
            painter.setFont(placeholder_font)
            painter.setPen(QColor(palette["cover_ink"]))
            initial = (self.item.effective_title or "?").strip()[:1].upper() or "?"
            painter.drawText(cover_rect, int(Qt.AlignmentFlag.AlignCenter), initial)
        text_width_available = int(geometry.title.width())
        badge_font = ui_font(11, 600)
        if self.unavailable_text:
            unavailable_rect = fullscreen_badge_rect(
                width=width,
                cover_height=cover_height,
                measured_text_width=text_width(self.unavailable_text, badge_font),
                kind="unavailable",
            )
            painter.fillPath(
                cut_path(unavailable_rect, LAYOUT.cut_overlay, corner="bottom-right"),
                QColor(palette["offline_bg"]),
            )
            painter.setFont(badge_font)
            painter.setPen(QColor(palette["offline_text"]))
            painter.drawText(
                unavailable_rect,
                int(Qt.AlignmentFlag.AlignCenter),
                elide_text(
                    self.unavailable_text,
                    unavailable_rect.width() - 8,
                    lambda value: text_width(value, badge_font),
                ),
            )
        status_rect = fullscreen_badge_rect(
            width=width,
            cover_height=cover_height,
            measured_text_width=text_width(self.status_text, badge_font),
            kind="status",
        )
        badge_bg = palette["selected_bg"] if self._active else palette["offline_bg"]
        badge_fg = palette["title_selected"] if self._active else palette["offline_text"]
        painter.fillPath(
            cut_path(status_rect, LAYOUT.cut_overlay, corner="bottom-right"), QColor(badge_bg)
        )
        painter.setFont(badge_font)
        painter.setPen(QColor(badge_fg))
        painter.drawText(
            status_rect,
            int(Qt.AlignmentFlag.AlignCenter),
            elide_text(
                self.status_text,
                status_rect.width() - 8,
                lambda value: text_width(value, badge_font),
            ),
        )

        title_font = ui_font(15, 700)
        meta_font = ui_font(13, 500)
        painter.setFont(title_font)
        painter.setPen(QColor(palette["title_available"]))
        painter.drawText(
            geometry.title,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide_text(
                self.item.effective_title,
                float(text_width_available),
                lambda value: text_width(value, title_font),
            ),
        )
        painter.setFont(meta_font)
        painter.setPen(QColor(palette["meta_text"]))
        for line, line_rect in zip(
            (self.last_started_text, self.total_text),
            geometry.meta_lines,
            strict=True,
        ):
            painter.drawText(
                line_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elide_text(
                    line,
                    float(text_width_available),
                    lambda value: text_width(value, meta_font),
                ),
            )

        border_color = QColor(
            palette["selected_border"]
            if self._selected
            else (palette["hover_border"] if self._hovered else palette["card_border"])
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(
            QPen(
                border_color,
                LAYOUT.selected_border_width if self._selected else LAYOUT.border_width,
            )
        )
        painter.drawPath(card_path)
        if self.hasFocus():
            draw_focus_keyline(
                painter,
                rect,
                cut=cut,
                color=widget_token(self, "trace"),
                inset=LAYOUT.focus_inset_large,
            )
        painter.end()

    @staticmethod
    def _badge_width(text: str, pixel_size: int) -> int:
        font = ui_font(pixel_size, 600)
        return fullscreen_badge_width(text_width(text, font))


class GameCardGrid(QWidget):
    """Responsive card grid (2 columns under 900 px, 3 above)."""

    def __init__(self, cards: Sequence[GameFullscreenCard], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cards = list(cards)
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(12)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._relayout()

    @property
    def columns(self) -> int:
        return self._columns or 1

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        parent = self.parentWidget()
        width = max(self.width(), parent.width() if parent is not None else 0)
        columns = responsive_columns(width)
        if columns == self._columns:
            return
        self._columns = columns
        for card in self._cards:
            self._grid.removeWidget(card)
        for index, card in enumerate(self._cards):
            self._grid.addWidget(card, index // columns, index % columns)
        for column in range(4):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)
