"""Pure card/row rendering geometry and text fitting shared by UI delegates.

The rendering layer depends only on Qt geometry/font values and plain data.
It never imports widgets, services, databases or main-window modules, so
callers keep all business state and widget access in the control layer.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QRectF


@dataclass(frozen=True)
class CardVisualState:
    """Input visual flags shared by the painted card surfaces."""

    selected: bool = False
    hovered: bool = False
    focused: bool = False


@dataclass(frozen=True)
class GridCardGeometry:
    card: QRectF
    cover: QRectF
    title: QRectF
    meta: QRectF
    selected_bar: QRectF
    focus_rect: QRectF


@dataclass(frozen=True)
class FullscreenCardGeometry:
    rect: QRectF
    cover: QRectF
    title: QRectF
    meta_lines: tuple[QRectF, QRectF]


@dataclass(frozen=True)
class RowGeometry:
    selection_bar: QRectF
    rule: QRectF
    text: QRectF
    focus_rect: QRectF


def elide_text(text: str, width: float, measure: Callable[[str], float]) -> str:
    """Elide *text* to a pixel width using the caller's CJK-aware measurer."""
    available = max(0.0, float(width))
    if measure(text) <= available:
        return text
    ellipsis = "…"
    if measure(ellipsis) > available:
        return ""
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if measure(text[:mid] + ellipsis) <= available:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ellipsis


def grid_surface_style(
    state: CardVisualState,
    palette: dict[str, str],
    *,
    border_width: float,
    selected_border_width: float,
) -> tuple[str, str, float]:
    """Return background, border and border width for a grid card state."""
    if state.selected:
        return palette["card_bg"], palette["selected_border"], selected_border_width
    if state.hovered:
        return palette["hover_bg"], palette["hover_border"], border_width
    return palette["card_bg"], palette["card_border"], border_width


def grid_card_geometry(
    option_rect: QRectF,
    *,
    progress: float,
    border_width: float,
    cover_height: float,
    title_gap: float = 9.0,
    title_height: float = 20.0,
    meta_gap: float = 1.0,
    meta_height: float = 15.0,
    active_bar_width: float = 4.0,
) -> GridCardGeometry:
    """Compute the card, cover, title, meta and selection-bar rectangles."""
    card = QRectF(option_rect).adjusted(4.0, 4.0, -4.0, -4.0)
    cover = QRectF(
        card.left() + border_width,
        card.top() + border_width,
        card.width() - 2 * border_width,
        cover_height,
    )
    text_width = max(1.0, card.width() - 22.0)
    title = QRectF(card.left() + 11.0, cover.bottom() + title_gap, text_width, title_height)
    meta = QRectF(card.left() + 11.0, title.bottom() + meta_gap, text_width, meta_height)
    bar_height = active_bar_width
    bar_width = max(0.0, (card.width() - 4.0) * max(0.0, min(1.0, progress)))
    selected_bar = QRectF(
        card.left() + 2.0,
        card.bottom() - bar_height,
        bar_width,
        bar_height,
    )
    focus_rect = QRectF(option_rect).adjusted(1.2, 1.2, -1.2, -1.2)
    return GridCardGeometry(card, cover, title, meta, selected_bar, focus_rect)


def grid_badge_layout(
    cover: QRectF,
    badges: Sequence[str],
    measure: Callable[[str], float],
    *,
    max_badges: int = 2,
    inset: float = 8.0,
    badge_height: float = 20.0,
    badge_gap: float = 5.0,
    min_right_room: float = 40.0,
) -> list[tuple[str, QRectF]]:
    """Lay out compact badge chips along the cover's top-left edge."""
    result: list[tuple[str, QRectF]] = []
    x = cover.left() + inset
    y = cover.top() + inset
    for text in badges[:max_badges]:
        width = min(cover.width() - 2 * inset, measure(text) + 14.0)
        rect = QRectF(x, y, width, badge_height)
        result.append((text, rect))
        x += width + badge_gap
        if x >= cover.right() - min_right_room:
            break
    return result


def status_pill_rect(cover: QRectF, text_width: float, *, height: float = 26.0) -> QRectF:
    """Center a status pill inside the cover rectangle."""
    pill_width = text_width + 26.0
    return QRectF(
        cover.center().x() - pill_width / 2.0,
        cover.center().y() - height / 2.0,
        pill_width,
        height,
    )


def fullscreen_card_geometry(
    width: int,
    height: int,
) -> FullscreenCardGeometry:
    """Compute fullscreen game-card regions from the widget width/height."""
    rect = QRectF(0.0, 0.0, float(width), float(height)).adjusted(0.5, 0.5, -0.5, -0.5)
    inner_width = int(rect.width())
    inner_height = int(rect.height())
    cover_height = fullscreen_cover_height(inner_height)
    cover = QRectF(0.0, 0.0, float(inner_width), float(cover_height))
    text_width = max(0, inner_width - 24)
    title = QRectF(12.0, cover_height + 12.0, float(text_width), 24.0)
    meta_start = cover_height + 12.0 + 28.0
    meta_lines = (
        QRectF(12.0, meta_start, float(text_width), 20.0),
        QRectF(12.0, meta_start + 20.0, float(text_width), 20.0),
    )
    return FullscreenCardGeometry(rect, cover, title, meta_lines)


def fullscreen_badge_width(measured_text_width: float) -> int:
    """Clamp a fullscreen badge's measured text width to its visual bounds."""
    return min(180, max(44, int(measured_text_width + 8)))


def fullscreen_cover_height(height: int) -> int:
    return min(180, max(150, int(height * 0.55)))


def fullscreen_badge_rect(
    *,
    width: int,
    cover_height: int,
    measured_text_width: float,
    kind: str,
) -> QRectF:
    """Return the unavailable (top-left) or status (bottom-right) badge rect."""
    badge_width = fullscreen_badge_width(measured_text_width)
    if kind == "unavailable":
        return QRectF(12.0, 12.0, float(badge_width + 16), 24.0)
    if kind == "status":
        return QRectF(
            float(max(12, width - 12 - badge_width - 16)),
            float(cover_height - 34),
            float(badge_width + 16),
            24.0,
        )
    raise ValueError(f"unknown badge kind: {kind}")


def table_row_geometry(
    option_rect: QRectF,
    *,
    selected: bool,
    column: int,
    cell_pad: float,
    selection_bar_width: float = 4.0,
    selected_text_inset: float = 4.0,
    focus_inset: float = 2.0,
) -> RowGeometry:
    """Compute row selection bar, bottom rule, text and focus rectangles."""
    rect = QRectF(option_rect)
    selection_bar = QRectF(rect.left(), rect.top(), selection_bar_width, rect.height())
    rule = QRectF(rect.left(), rect.bottom(), rect.width(), 1.0)
    left_pad = cell_pad + (selected_text_inset if selected and column == 0 else 0.0)
    text = rect.adjusted(left_pad, 0.0, -cell_pad, 0.0)
    focus = rect.adjusted(focus_inset, focus_inset, -focus_inset, -focus_inset)
    return RowGeometry(selection_bar, rule, text, focus)
