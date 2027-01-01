"""Theme specification feature slice (U3/U10).

Exports the immutable ThemeSpec / ThemeRegistry contract and expanded layout,
breakpoint and motion tokens.  Business pages keep using the legacy helpers in
``media_library.ui.endfield`` / ``ui.theme`` or ``ui.paint_kit.widget_token``.
"""

from __future__ import annotations

from .manager import ThemeManager
from .spec import (
    COLOR_ROLES,
    DARK_THEME_NAME,
    DEFAULT_BREAKPOINTS,
    DEFAULT_LAYOUT_SPEC,
    DEFAULT_THEME_LAYOUT,
    DEFAULT_THEME_MOTION,
    DEFAULT_THEME_REGISTRY,
    LIGHT_THEME_NAME,
    SPACE_SCALE_KEYS,
    TYPE_SCALE_KEYS,
    BreakpointSpec,
    LayoutSpec,
    ThemeLayout,
    ThemeMotion,
    ThemeRegistry,
    ThemeSpec,
    theme_registry,
)

__all__ = [
    "BreakpointSpec",
    "COLOR_ROLES",
    "DARK_THEME_NAME",
    "DEFAULT_BREAKPOINTS",
    "DEFAULT_LAYOUT_SPEC",
    "DEFAULT_THEME_LAYOUT",
    "DEFAULT_THEME_MOTION",
    "DEFAULT_THEME_REGISTRY",
    "LIGHT_THEME_NAME",
    "LayoutSpec",
    "SPACE_SCALE_KEYS",
    "TYPE_SCALE_KEYS",
    "ThemeManager",
    "ThemeLayout",
    "ThemeMotion",
    "ThemeRegistry",
    "ThemeSpec",
    "theme_registry",
]
