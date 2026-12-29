"""Shared QPainter building blocks for the programmatic Endfield UI.

Everything in the UI is painted from the token palette (no Qt style sheets).
Keeping the font, token lookup and cut-corner geometry here gives the custom
widgets, the proxy style and the library delegate one source of truth.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from PySide6.QtCore import QLine, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .endfield import is_theme_name, theme_spec
from .features.theme import DEFAULT_LAYOUT_SPEC, DEFAULT_THEME_LAYOUT

UI_FAMILIES = ["Saira", "Segoe UI", "Microsoft YaHei UI"]
_UI_FAMILY_STACKS: dict[str, tuple[str, ...]] = {
    "zh_CN": tuple(UI_FAMILIES),
    "en": tuple(UI_FAMILIES),
    "ja": ("Saira", "Segoe UI", "Yu Gothic UI", "Meiryo UI", "Microsoft YaHei UI"),
}
_ui_families: tuple[str, ...] = _UI_FAMILY_STACKS["zh_CN"]
UI_BASE_WIDTH = 112.0
LABEL_WIDTH = 125.0
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# One compact desktop scale shared by painted chrome, roles and labels.
# Values are logical pixels; do not add one-off sizes outside this table.
# U3/U10: the canonical values live on DEFAULT_THEME_LAYOUT / LayoutSpec;
# these public aliases keep the existing import surface compatible.
LAYOUT_TOKENS = DEFAULT_LAYOUT_SPEC
TYPE_SCALE: dict[str, int] = dict(DEFAULT_THEME_LAYOUT.type_scale)
SPACE_SCALE: dict[str, int] = dict(DEFAULT_THEME_LAYOUT.space_scale)

# Dialog shell rhythm. Every dialog uses these aliases instead of one-off
# 26/22/20/18/14/10 literals so the whole tool-window family shares one scale.
DIALOG_PAD_X = LAYOUT_TOKENS.dialog_pad_x  # 24: outer left/right margin
DIALOG_PAD_Y = LAYOUT_TOKENS.dialog_pad_y  # 24: outer top/bottom margin
DIALOG_SECTION_GAP = LAYOUT_TOKENS.dialog_section_gap  # 24: between major blocks
DIALOG_FIELD_GAP = LAYOUT_TOKENS.dialog_field_gap  # 16: between fields / rows
DIALOG_INLINE_GAP = LAYOUT_TOKENS.dialog_inline_gap  # 8: between controls on one row
DIALOG_TIGHT_GAP = LAYOUT_TOKENS.dialog_tight_gap  # 4: eyebrow-to-title and similar pairs
DIALOG_MARGINS = (DIALOG_PAD_X, DIALOG_PAD_Y, DIALOG_PAD_X, DIALOG_PAD_Y)
# Reading measure for helper copy inside dialogs (~40 CJK glyphs at 16px).
DIALOG_DESCRIPTION_WIDTH = LAYOUT_TOKENS.dialog_description_width
FOCUS_INSET = LAYOUT_TOKENS.focus_inset
FOCUS_WIDTH = LAYOUT_TOKENS.focus_width


def ui_families(language: str | None = None) -> list[str]:
    """Return a copy of the font stack for *language* (or the active stack)."""
    stack = _UI_FAMILY_STACKS.get(language or "", _ui_families)
    return list(stack)


def set_ui_language(language: str) -> None:
    """Switch the CJK fallback stack used by all subsequent font lookups."""
    global _ui_families
    stack = _UI_FAMILY_STACKS.get(language, _UI_FAMILY_STACKS["zh_CN"])
    if stack != _ui_families:
        _ui_families = stack
        ui_font.cache_clear()


def configure_font(font: QFont, *, width: float = UI_BASE_WIDTH, tabular: bool = True) -> QFont:
    """Apply the Saira variable width axis and tabular figures when supported.

    Saira is bundled as a variable font (wght 100-900, wdth 50-125). The UI
    uses ``wdth`` 112 for fields/values and 125 for uppercase labels; digits
    use tabular figures so counts and dates align while they change. Older
    Qt versions without variable-axis support fall back to a fixed stretch;
    non-Saira fallback glyphs (CJK) are unaffected by the width axis.
    """
    tag = getattr(QFont, "Tag", None)
    if tag is not None and hasattr(font, "setVariableAxis"):
        font.setVariableAxis(tag("wdth"), float(width))
    else:  # pragma: no cover - older Qt without variable-axis support
        font.setStretch(int(round(width)))
    if tabular and tag is not None and hasattr(font, "setFeature"):
        font.setFeature(tag("tnum"), 1)
    return font


@lru_cache(maxsize=128)
def ui_font(
    pixel_size: int,
    weight: int = 600,
    *,
    width: float = UI_BASE_WIDTH,
    tabular: bool = True,
) -> QFont:
    """Return the bundled UI font stack at an exact pixel size.

    Results are immutable by convention and cached: the delegate and custom
    painters ask for the same handful of fonts on every repaint.
    """
    font = QFont()
    font.setFamilies(list(_ui_families))
    font.setPixelSize(pixel_size)
    font.setWeight(QFont.Weight(weight))
    return configure_font(font, width=width, tabular=tabular)


def contains_cjk(text: str) -> bool:
    """Return True when *text* contains CJK ideographs."""
    return bool(_CJK_RE.search(text))


def button_font(
    text: str,
    *,
    size: int = 13,
    weight: int = 700,
    cjk_weight: int = 500,
) -> QFont:
    """Font for a push-button label.

    Microsoft YaHei UI only offers Regular and Bold faces on Windows, and the
    13px Bold face crowds/merges strokes in dense Chinese characters (for
    example 管 in 管理目录). Latin-only button labels keep the heavier Saira
    weight; labels containing CJK use the regular 500 weight for legibility.
    """
    return ui_font(size, cjk_weight if contains_cjk(text) else weight)


def widget_theme(widget: QWidget | None) -> str:
    """Resolve the theme for a widget, honouring a forced window theme.

    Walking the QObject parent chain (not only ``window()``) matters for
    combo-box popups: their view lives in a separate popup window whose
    ancestors include the owning combo and the forced-dark player dialog.
    """
    current: QObject | None = widget
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        forced = current.property("endfieldTheme")
        if is_theme_name(forced):
            return str(forced)
        current = current.parent()
    if widget is not None:
        window = widget.window()
        if window is not None and id(window) not in visited:
            forced = window.property("endfieldTheme")
            if is_theme_name(forced):
                return str(forced)
    from .theme import active_theme

    return active_theme()


def widget_token(widget: QWidget | None, key: str) -> QColor:
    return QColor(theme_spec(widget_theme(widget)).color(key))


def cut_path(rect: QRectF, cut: float, *, corner: str = "bottom-right") -> QPainterPath:
    """A rectangle with one 45-degree clipped corner."""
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


def text_width(text: str, font: QFont) -> int:
    """Measure text including CJK glyphs whose fallback metrics can under-report.

    Qt's offscreen/Windows font engine may measure East Asian fallback glyphs
    at roughly half their painted width when the primary family is Saira.
    Wide/full-width characters are therefore estimated from the font's pixel
    size while narrow characters use the real font metrics.
    """
    wide = sum(1 for ch in text if unicodedata.east_asian_width(ch) in {"W", "F"})
    narrow = "".join(ch for ch in text if unicodedata.east_asian_width(ch) not in {"W", "F"})
    pixel = font.pixelSize()
    if pixel <= 0:
        pixel = max(10, round(font.pointSizeF() * 96 / 72)) if font.pointSizeF() > 0 else 13
    return QFontMetrics(font).horizontalAdvance(narrow) + wide * pixel


def elide(text: str, font: QFont, width: float) -> str:
    """Elide to a pixel width using :func:`text_width` (CJK-aware)."""
    available = max(0.0, float(width))
    if text_width(text, font) <= available:
        return text
    ellipsis = "…"
    if text_width(ellipsis, font) > available:
        return ""
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if text_width(text[:mid] + ellipsis, font) <= available:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ellipsis


def elide_middle(text: str, font: QFont, width: float) -> str:
    """Elide the middle of *text* using :func:`text_width` (CJK-aware).

    Unlike Qt's ``QFontMetrics.elidedText`` under the Saira-first font stack,
    this measures fallback CJK glyphs correctly. Keeping both ends is useful
    for long relative paths where the directory start and the file name
    both carry meaning.
    """
    available = max(0.0, float(width))
    if text_width(text, font) <= available:
        return text
    ellipsis = "…"
    ellipsis_width = text_width(ellipsis, font)
    if ellipsis_width > available:
        return ""
    budget = available - ellipsis_width

    def largest_prefix(limit: int, room: float) -> int:
        low, high = 0, limit
        while low < high:
            mid = (low + high + 1) // 2
            if text_width(text[:mid], font) <= room:
                low = mid
            else:
                high = mid - 1
        return low

    def largest_suffix(limit: int, room: float) -> int:
        low, high = 0, limit
        while low < high:
            mid = (low + high + 1) // 2
            if text_width(text[len(text) - mid :], font) <= room:
                low = mid
            else:
                high = mid - 1
        return low

    # Split the available room between both ends. The tail (typically the
    # file name) gets at least half, and may use any prefix-side leftover.
    prefix_len = largest_prefix(len(text), budget / 2.0)
    prefix = text[:prefix_len].rstrip()
    suffix_len = largest_suffix(len(text) - len(prefix), budget - text_width(prefix, font))
    suffix = text[len(text) - suffix_len :] if suffix_len else ""
    return prefix + ellipsis + suffix


def button_text(text: str) -> str:
    """Strip Qt mnemonic markers while keeping an escaped ``&&`` literal."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


# Dropdown caret for push buttons ("筛选 ▾").  The trailing glyph is painted as
# a small triangle instead of relying on the font: the zh_CN stack falls back
# to Microsoft YaHei UI for CJK labels, which has no U+25BE glyph and rendered
# a tofu box on every "▾" button (RV-8).  Latin/Japanese labels get the same
# painted caret so the affordance is identical across all three languages.
CARET_TRAILING = "▾"
CARET_WIDTH = 6.0
CARET_HEIGHT = 4.0
CARET_GAP = 6.0


def split_button_caret(text: str) -> tuple[str, bool]:
    """Split a trailing ``▾`` off a push-button label."""
    stripped = text.rstrip(" " + CARET_TRAILING)
    if stripped != text and CARET_TRAILING in text[len(stripped) :]:
        return stripped, True
    return text, False


def button_caret_extra(text: str) -> float:
    """Extra width a button label needs for the painted caret (gap + triangle)."""
    _, has_caret = split_button_caret(text)
    return CARET_GAP + CARET_WIDTH if has_caret else 0.0


def draw_button_label(
    painter: QPainter,
    rect: QRectF,
    text: str,
    font: QFont,
    color: QColor,
) -> None:
    """Draw a centred push-button label, painting a trailing ``▾`` as a caret."""
    label, has_caret = split_button_caret(text)
    available = max(0.0, rect.width() - 12.0)
    label_width = float(text_width(label, font)) if label else 0.0
    if has_caret and label and label_width + CARET_GAP + CARET_WIDTH <= available:
        total = label_width + CARET_GAP + CARET_WIDTH
        start_x = rect.center().x() - total / 2.0
        painter.drawText(
            QRectF(start_x, rect.top(), label_width + 1.0, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            label,
        )
        cx = start_x + label_width + CARET_GAP
        cy = rect.center().y() - 1.0
        caret = QPainterPath()
        caret.moveTo(cx, cy - CARET_HEIGHT / 2.0)
        caret.lineTo(cx + CARET_WIDTH, cy - CARET_HEIGHT / 2.0)
        caret.lineTo(cx + CARET_WIDTH / 2.0, cy + CARET_HEIGHT / 2.0)
        caret.closeSubpath()
        painter.fillPath(caret, color)
        return
    painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), elide(label, font, available))


def draw_focus_keyline(
    painter: QPainter,
    rect: QRectF,
    *,
    cut: float,
    color: QColor,
    inset: float | None = None,
) -> None:
    """Draw the Endfield keyboard-focus ring: an inset cut-corner keyline.

    It follows the silhouette of the control instead of a dotted rectangle,
    so it stays legible on paper, yellow and dark command surfaces alike.
    """
    if inset is None:
        inset = FOCUS_INSET
    ring = QRectF(rect).adjusted(inset, inset, -inset, -inset)
    if ring.width() <= 4 or ring.height() <= 4:
        return
    path = cut_path(ring, max(2.0, cut - inset))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(color, FOCUS_WIDTH))
    painter.drawPath(path)
    painter.restore()


def draw_corner_brackets(
    painter: QPainter,
    rect: QRectF,
    *,
    color: QColor,
    length: float = 7.0,
    width: float = 1.6,
) -> None:
    """Four L-shaped registration marks used for list/field focus."""
    if rect.width() < length * 2 or rect.height() < length * 2:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setPen(pen)
    left, right = rect.left() + 0.8, rect.right() - 0.8
    top, bottom = rect.top() + 0.8, rect.bottom() - 0.8
    painter.drawLine(QLine(int(left), int(top), int(left + length), int(top)))
    painter.drawLine(QLine(int(left), int(top), int(left), int(top + length)))
    painter.drawLine(QLine(int(right), int(top), int(right - length), int(top)))
    painter.drawLine(QLine(int(right), int(top), int(right), int(top + length)))
    painter.drawLine(QLine(int(left), int(bottom), int(left + length), int(bottom)))
    painter.drawLine(QLine(int(left), int(bottom), int(left), int(bottom - length)))
    painter.drawLine(QLine(int(right), int(bottom), int(right - length), int(bottom)))
    painter.drawLine(QLine(int(right), int(bottom), int(right), int(bottom - length)))
    painter.restore()
