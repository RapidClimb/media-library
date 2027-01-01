"""U6 rendering layer: pure card/row geometry, text fitting and state style."""

from __future__ import annotations

from PySide6.QtCore import QRectF

from media_library.ui.features.theme import DEFAULT_LAYOUT_SPEC as LAYOUT
from media_library.ui.rendering import (
    CardVisualState,
    elide_text,
    fullscreen_badge_rect,
    fullscreen_badge_width,
    fullscreen_card_geometry,
    grid_badge_layout,
    grid_card_geometry,
    grid_surface_style,
    status_pill_rect,
    table_row_geometry,
)


def _measure_ascii(text: str) -> float:
    return len(text) * 10.0


def test_elide_text_preserves_fit_and_ellipsizes_without_overshoot() -> None:
    assert elide_text("abc", 30, _measure_ascii) == "abc"
    assert elide_text("abcdef", 45, _measure_ascii) == "abc…"
    assert elide_text("abcdef", 5, _measure_ascii) == ""
    assert elide_text("", 0, _measure_ascii) == ""


def test_grid_card_geometry_matches_layout_tokens() -> None:
    geometry = grid_card_geometry(
        QRectF(0, 0, 200, 300),
        progress=0.5,
        border_width=1.0,
        cover_height=160.0,
        active_bar_width=4.0,
    )
    assert geometry.card == QRectF(4, 4, 192, 292)
    assert geometry.cover == QRectF(5, 5, 190, 160)
    assert geometry.title == QRectF(15, 174, 170, 20)
    assert geometry.meta == QRectF(15, 195, 170, 15)
    assert geometry.selected_bar == QRectF(6, 292, 94, 4)
    assert geometry.focus_rect == QRectF(1.2, 1.2, 197.6, 297.6)


def test_grid_surface_style_prioritizes_selection_then_hover() -> None:
    palette = {
        "card_bg": "#paper",
        "hover_bg": "#hover",
        "card_border": "#border",
        "hover_border": "#hover-border",
        "selected_border": "#signal",
    }
    kwargs = {
        "palette": palette,
        "border_width": LAYOUT.border_width,
        "selected_border_width": LAYOUT.selected_border_width,
    }
    assert grid_surface_style(CardVisualState(selected=True, hovered=True), **kwargs) == (
        "#paper",
        "#signal",
        2.0,
    )
    assert grid_surface_style(CardVisualState(hovered=True), **kwargs) == (
        "#hover",
        "#hover-border",
        1.0,
    )
    assert grid_surface_style(CardVisualState(), **kwargs) == ("#paper", "#border", 1.0)


def test_grid_badge_layout_clamps_width_and_stops_near_right_edge() -> None:
    cover = QRectF(0, 0, 120, 160)
    layout = grid_badge_layout(
        cover,
        ["long-badge-name", "second", "third"],
        lambda text: len(text) * 10.0,
    )
    assert layout == [("long-badge-name", QRectF(8, 8, 104, 20))]

    wide_layout = grid_badge_layout(
        QRectF(0, 0, 200, 160),
        ["first", "second", "third"],
        _measure_ascii,
    )
    assert [(text, rect) for text, rect in wide_layout] == [
        ("first", QRectF(8, 8, 64, 20)),
        ("second", QRectF(77, 8, 74, 20)),
    ]
    # Empty badges produce no layout at all.
    assert grid_badge_layout(cover, [], _measure_ascii) == []


def test_status_pill_is_centered_on_cover() -> None:
    pill = status_pill_rect(QRectF(10, 20, 100, 80), 40.0)
    assert pill == QRectF(27, 47, 66, 26)


def test_fullscreen_card_geometry_and_badges() -> None:
    geometry = fullscreen_card_geometry(240, 300)
    assert geometry.rect == QRectF(0.5, 0.5, 239, 299)
    assert geometry.cover == QRectF(0, 0, 239, 164)
    assert geometry.title == QRectF(12, 176, 215, 24)
    assert geometry.meta_lines == (
        QRectF(12, 204, 215, 20),
        QRectF(12, 224, 215, 20),
    )
    assert fullscreen_badge_width(10) == 44
    assert fullscreen_badge_width(100) == 108
    assert fullscreen_badge_width(300) == 180
    assert fullscreen_badge_rect(
        width=239, cover_height=164, measured_text_width=100, kind="unavailable"
    ) == QRectF(12, 12, 124, 24)
    assert fullscreen_badge_rect(
        width=239, cover_height=164, measured_text_width=100, kind="status"
    ) == QRectF(103, 130, 124, 24)


def test_table_row_geometry_selection_rule_and_focus() -> None:
    selected = table_row_geometry(QRectF(0, 0, 300, 30), selected=True, column=0, cell_pad=8.0)
    assert selected.selection_bar == QRectF(0, 0, 4, 30)
    assert selected.rule == QRectF(0, 30, 300, 1)
    assert selected.text == QRectF(12, 0, 280, 30)
    assert selected.focus_rect == QRectF(2, 2, 296, 26)

    normal = table_row_geometry(QRectF(0, 0, 300, 30), selected=False, column=1, cell_pad=8.0)
    assert normal.text == QRectF(8, 0, 284, 30)
