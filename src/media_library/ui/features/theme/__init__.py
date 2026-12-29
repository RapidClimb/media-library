"""Theme specification feature slice (U3).

Exports the immutable ThemeSpec / ThemeRegistry contract.  Business pages keep
using the legacy helpers in ``media_library.ui.endfield`` / ``ui.theme`` or
``ui.paint_kit.widget_token``.
"""

from __future__ import annotations

from .spec import (
    COLOR_ROLES,
    DARK_THEME_NAME,
    DEFAULT_THEME_LAYOUT,
    DEFAULT_THEME_MOTION,
    DEFAULT_THEME_REGISTRY,
    LIGHT_THEME_NAME,
    SPACE_SCALE_KEYS,
    TYPE_SCALE_KEYS,
    ThemeLayout,
    ThemeMotion,
    ThemeRegistry,
    ThemeSpec,
    theme_registry,
)

__all__ = [
    "COLOR_ROLES",
    "DARK_THEME_NAME",
    "DEFAULT_THEME_LAYOUT",
    "DEFAULT_THEME_MOTION",
    "DEFAULT_THEME_REGISTRY",
    "LIGHT_THEME_NAME",
    "SPACE_SCALE_KEYS",
    "TYPE_SCALE_KEYS",
    "ThemeLayout",
    "ThemeMotion",
    "ThemeRegistry",
    "ThemeSpec",
    "theme_registry",
]
