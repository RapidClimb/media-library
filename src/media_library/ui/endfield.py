"""Endfield-flavoured industrial UI tokens.

Design rules (inspired by clean industrial sci-fi, not using any game assets):
warm archive paper / ink, one acid-yellow signal used as a fill, thin rules
and real numbers. Both light and dark are complete themes. This is the
standard variant's "archive" branch: yellow / warm / standard / contours /
compact / calm.
"""

from __future__ import annotations

from functools import lru_cache

END_LIGHT: dict[str, str] = {
    "paper": "#F3F1EA",
    "panel": "#FFFEFA",
    "ink": "#161616",
    "ink2": "#5C5C5C",
    "rule": "#DCD8CC",
    "chip": "#E7E3D8",
    "signal": "#FFFA00",
    "on_signal": "#161616",
    "trace": "#161616",
    "danger": "#B3261E",
    "command": "#161616",
    "command_text": "#EDEDED",
    "command_muted": "#A3A3A3",
    "command_line": "#353535",
    "command_hover": "#2A2A2A",
}

END_DARK: dict[str, str] = {
    "paper": "#1B1A17",
    "panel": "#24221E",
    "ink": "#EDEDED",
    "ink2": "#A3A3A3",
    "rule": "#38352F",
    "chip": "#302D28",
    "signal": "#FFFA00",
    "on_signal": "#161616",
    "trace": "#FFFA00",
    "danger": "#FF8A7A",
    "command": "#111111",
    "command_text": "#EDEDED",
    "command_muted": "#A3A3A3",
    "command_line": "#353535",
    "command_hover": "#242424",
}


def endfield_tokens(theme: str | None = None) -> dict[str, str]:
    """Return the active token table (read-only; callers must not mutate it).

    The module-level tables are returned directly because ``token_color`` and
    ``widget_token`` read them on hot painting paths; copying the dict on every
    call was unnecessary allocation.
    """
    if theme not in {"default", "dark"}:
        from .theme import active_theme

        theme = active_theme()
    name = "dark" if theme == "dark" else "default"
    return END_DARK if name == "dark" else END_LIGHT


def token_color(key: str, theme: str | None = None) -> str:
    return endfield_tokens(theme).get(key, "#161616")


@lru_cache(maxsize=4)
def _card_palette_for(theme_name: str) -> dict[str, str]:
    """Build one read-only card palette per theme (shared by the delegate)."""
    t = endfield_tokens(theme_name)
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
    if theme not in {"default", "dark"}:
        from .theme import active_theme

        theme = active_theme()
    return _card_palette_for("dark" if theme == "dark" else "default")
