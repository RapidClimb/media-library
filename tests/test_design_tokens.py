"""U10: expanded layout, breakpoint and motion tokens."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from media_library.ui import (
    game_fullscreen_cards,
    library_grid_view,
    main_window_chrome,
    motion,
    paint_kit,
)
from media_library.ui.features.theme import (
    DEFAULT_BREAKPOINTS,
    DEFAULT_LAYOUT_SPEC,
    DEFAULT_THEME_LAYOUT,
    DEFAULT_THEME_MOTION,
    BreakpointSpec,
    LayoutSpec,
    ThemeMotion,
)

ROOT = Path(__file__).resolve().parents[1]


def test_layout_breakpoint_and_motion_specs_are_frozen_and_validated() -> None:
    layout = DEFAULT_LAYOUT_SPEC
    assert layout.min_window_width == 1120
    assert layout.min_window_height == 680
    assert layout.sidebar_width == 248
    assert layout.card_width == 240 and layout.card_height == 196
    assert layout.cut_card == 12.0 and layout.cut_control == 7.0
    assert layout.corner_radius == 0
    assert layout.shadow_blur == 0 and layout.shadow_offset_y == 0
    assert layout.border_width > 0 and layout.selected_border_width > 0
    assert layout.focus_width > 0 and layout.focus_inset > 0
    assert layout.hit_target > 0
    assert layout.density == "compact"
    assert layout.control_height > 0 and layout.row_height > 0
    assert DEFAULT_BREAKPOINTS.game_grid_single_max < DEFAULT_BREAKPOINTS.game_grid_double_max
    assert DEFAULT_BREAKPOINTS.narrow_window_width == layout.min_window_width

    with pytest.raises(FrozenInstanceError):
        layout.sidebar_width = 999
    with pytest.raises(ValueError):
        LayoutSpec(sidebar_width=0)
    with pytest.raises(ValueError):
        LayoutSpec(cut_card=-1.0)
    with pytest.raises(ValueError):
        LayoutSpec(density="")
    with pytest.raises(ValueError):
        BreakpointSpec(game_grid_single_max=900, game_grid_double_max=900)
    with pytest.raises(ValueError):
        BreakpointSpec(narrow_window_width=0)

    motion_spec = DEFAULT_THEME_MOTION
    assert motion_spec.curve_control1 == (0.7, 0.0)
    assert motion_spec.curve_control2 == (0.2, 1.0)
    assert 0.0 < motion_spec.fade_from < 1.0
    assert motion_spec.exit_min_ms > 0
    with pytest.raises(ValueError):
        ThemeMotion(exit_min_ms=0)
    with pytest.raises(ValueError):
        ThemeMotion(fade_from=1.0)


def test_theme_layout_references_expanded_tokens_and_preserves_legacy_scales() -> None:
    assert DEFAULT_THEME_LAYOUT.layout_spec is DEFAULT_LAYOUT_SPEC
    assert DEFAULT_THEME_LAYOUT.breakpoints is DEFAULT_BREAKPOINTS
    assert DEFAULT_THEME_LAYOUT.type_scale["body"] == 15
    assert DEFAULT_THEME_LAYOUT.space_scale["xl"] == 24
    assert DEFAULT_THEME_MOTION == ThemeMotion()


def test_paint_kit_and_migration_aliases_derive_from_layout_spec() -> None:
    layout = DEFAULT_LAYOUT_SPEC
    assert paint_kit.DIALOG_PAD_X == layout.dialog_pad_x
    assert paint_kit.DIALOG_PAD_Y == layout.dialog_pad_y
    assert paint_kit.DIALOG_SECTION_GAP == layout.dialog_section_gap
    assert paint_kit.DIALOG_FIELD_GAP == layout.dialog_field_gap
    assert paint_kit.DIALOG_INLINE_GAP == layout.dialog_inline_gap
    assert paint_kit.DIALOG_TIGHT_GAP == layout.dialog_tight_gap
    assert paint_kit.DIALOG_DESCRIPTION_WIDTH == layout.dialog_description_width
    assert paint_kit.FOCUS_INSET == layout.focus_inset
    assert paint_kit.FOCUS_WIDTH == layout.focus_width

    assert main_window_chrome.HEADER_TITLE_WIDTH == layout.header_title_width
    assert main_window_chrome.HEADER_TITLE_HEIGHT == layout.header_title_height
    assert main_window_chrome.SIDEBAR_WIDTH == layout.sidebar_width
    assert library_grid_view.CELL_WIDTH == layout.card_width
    assert library_grid_view.CELL_HEIGHT == layout.card_height
    assert library_grid_view.GRID_TARGET_WIDTH == layout.grid_target_width
    assert library_grid_view.GRID_MIN_WIDTH == layout.grid_min_width
    assert library_grid_view.GRID_SCROLL_RESERVE == layout.grid_scroll_reserve
    assert library_grid_view.WHEEL_SCROLL_STEP == layout.wheel_scroll_step
    assert game_fullscreen_cards.CARD_MIN_WIDTH == layout.game_card_min_width
    assert game_fullscreen_cards.CARD_MIN_HEIGHT == layout.game_card_min_height
    assert game_fullscreen_cards.MIN_FULLSCREEN_SIZE == (
        layout.min_fullscreen_width,
        layout.min_fullscreen_height,
    )

    # The pilot modules keep one token definition instead of duplicating the
    # former literal constants.
    assert "HEADER_TITLE_WIDTH = 288" not in Path(main_window_chrome.__file__).read_text(
        encoding="utf-8"
    )
    assert "CELL_WIDTH = 240" not in Path(library_grid_view.__file__).read_text(encoding="utf-8")
    assert "CARD_MIN_WIDTH = 260" not in Path(game_fullscreen_cards.__file__).read_text(
        encoding="utf-8"
    )


def test_responsive_breakpoints_and_motion_tokens_drive_behavior() -> None:
    single = DEFAULT_BREAKPOINTS.game_grid_single_max
    double = DEFAULT_BREAKPOINTS.game_grid_double_max
    assert game_fullscreen_cards.responsive_columns(single - 1) == 1
    assert game_fullscreen_cards.responsive_columns(single) == 2
    assert game_fullscreen_cards.responsive_columns(double - 1) == 2
    assert game_fullscreen_cards.responsive_columns(double) == 3

    spec = DEFAULT_THEME_MOTION
    assert motion.MOTION_CURVE_CONTROL1 == spec.curve_control1
    assert motion.MOTION_CURVE_CONTROL2 == spec.curve_control2
    assert motion.FADE_FROM == spec.fade_from
    assert motion.exit_duration(1) == spec.exit_min_ms


def test_component_catalog_records_layout_tokens_and_audits(tmp_path) -> None:
    output = tmp_path / "catalog"
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONUTF8"] = "1"
    env["MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "ui_component_catalog.py"),
            "--output",
            str(output),
            "--scales",
            "1",
            "--themes",
            "default",
            "--languages",
            "zh_CN",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["finding_count"] == 0
    tokens = manifest["layout_tokens"]
    assert tokens["card_width"] == DEFAULT_LAYOUT_SPEC.card_width
    assert tokens["card_height"] == DEFAULT_LAYOUT_SPEC.card_height
    assert tokens["cut_card"] == DEFAULT_LAYOUT_SPEC.cut_card
    assert tokens["focus_inset"] == DEFAULT_LAYOUT_SPEC.focus_inset
    assert tokens["density"] == DEFAULT_LAYOUT_SPEC.density
    assert tokens["game_grid_single_max"] == DEFAULT_BREAKPOINTS.game_grid_single_max
    assert tokens["game_grid_double_max"] == DEFAULT_BREAKPOINTS.game_grid_double_max
