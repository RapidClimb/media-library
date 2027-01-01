"""Endfield-flavoured industrial UI tokens.

Design rules (inspired by clean industrial sci-fi, not using any game assets):
warm archive paper / ink, one acid-yellow signal used as a fill, thin rules
and real numbers. Both light and dark are complete themes. This is the
standard variant's "archive" branch: yellow / warm / standard / contours /
compact / calm.

U3: the token tables now belong to immutable ``ThemeSpec`` definitions in
``ui/features/theme/spec.py``; this module keeps the legacy read API and the
module-level ``END_LIGHT`` / ``END_DARK`` aliases for existing callers.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache

from .features.theme import (
    DARK_THEME_NAME,
    DEFAULT_THEME_REGISTRY,
    LIGHT_THEME_NAME,
    ThemeSpec,
)

END_LIGHT: Mapping[str, str] = DEFAULT_THEME_REGISTRY.spec(LIGHT_THEME_NAME).colors
END_DARK: Mapping[str, str] = DEFAULT_THEME_REGISTRY.spec(DARK_THEME_NAME).colors


def is_theme_name(value: object) -> bool:
    """Return whether *value* is a registered production theme name."""
    return DEFAULT_THEME_REGISTRY.contains(value)


def theme_spec(theme: str | None = None) -> ThemeSpec:
    """Resolve *theme* through the registry; unknown/None falls back to active."""
    if is_theme_name(theme):
        return DEFAULT_THEME_REGISTRY.spec(str(theme))
    from .theme import active_theme

    return DEFAULT_THEME_REGISTRY.spec(active_theme())


def endfield_tokens(theme: str | None = None) -> Mapping[str, str]:
    """Return the read-only token table for *theme* / the active theme."""
    return theme_spec(theme).colors


def token_color(key: str, theme: str | None = None) -> str:
    return theme_spec(theme).color(key)


@lru_cache(maxsize=4)
def _card_palette_for(theme_name: str) -> dict[str, str]:
    """Build one read-only card palette per theme (shared by the delegate)."""
    t = DEFAULT_THEME_REGISTRY.spec(theme_name).colors
    return {
        "card_bg": t["panel"],
        "card_border": t["rule"],
        "hover_bg": t["chip"],
        "hover_border": t["ink"],
        "selected_bg": t["signal"],
        "selected_border": t["trace"],
        "title_selected": t["on_signal"],
        "title_available": t["ink"],
        "title_unavailable": t["ink2"],
        "label_text": t["command_text"],
        "meta_text": t["ink2"],
        "offline_bg": t["chip"],
        "offline_text": t["ink2"],
        "missing_bg": t["signal"],
        "missing_text": t["on_signal"],
        "cover_bg": t["chip"],
        "cover_ink": t["ink2"],
    }


def endfield_card_palette(theme: str | None = None) -> dict[str, str]:
    return _card_palette_for(theme_spec(theme).name)


def clear_theme_caches() -> None:
    """Drop theme-derived caches after active theme change (U12)."""
    _card_palette_for.cache_clear()
