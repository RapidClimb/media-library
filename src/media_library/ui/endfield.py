"""Endfield-flavoured industrial UI tokens.

Design rules (inspired by clean industrial sci-fi, not using any game assets):
off-white paper / ink, one acid-yellow signal used as a fill, thin rules and
real numbers. Both light and dark are complete themes.
"""

from __future__ import annotations

END_LIGHT: dict[str, str] = {
    "paper": "#F4F4F2",
    "panel": "#FFFFFF",
    "ink": "#161616",
    "ink2": "#5C5C5C",
    "rule": "#D9D9D6",
    "chip": "#E4E4E0",
    "signal": "#FFFA00",
    "on_signal": "#161616",
    "trace": "#161616",
    "danger": "#B3261E",
    "command": "#161616",
    "command_text": "#EDEDED",
    "command_muted": "#A3A3A3",
    "command_line": "#353535",
    "command_hover": "#2A2A2A",
    "tri_a": "#FF00F0",
    "tri_b": "#FFFA00",
    "tri_c": "#00FFA2",
}

END_DARK: dict[str, str] = {
    "paper": "#191919",
    "panel": "#222222",
    "ink": "#EDEDED",
    "ink2": "#A3A3A3",
    "rule": "#353535",
    "chip": "#2E2E2E",
    "signal": "#FFFA00",
    "on_signal": "#161616",
    "trace": "#FFFA00",
    "danger": "#FF8A7A",
    "command": "#111111",
    "command_text": "#EDEDED",
    "command_muted": "#A3A3A3",
    "command_line": "#353535",
    "command_hover": "#242424",
    "tri_a": "#FF00F0",
    "tri_b": "#FFFA00",
    "tri_c": "#00FFA2",
}


def endfield_tokens(theme: str | None = None) -> dict[str, str]:
    if theme not in {"default", "dark"}:
        from .theme import active_theme

        theme = active_theme()
    name = "dark" if theme == "dark" else "default"
    return dict(END_DARK if name == "dark" else END_LIGHT)


def token_color(key: str, theme: str | None = None) -> str:
    return endfield_tokens(theme).get(key, "#161616")


def endfield_card_palette(theme: str | None = None) -> dict[str, str]:
    t = endfield_tokens(theme)
    return {
        "card_bg": t["panel"],
        "card_border": t["rule"],
        "hover_bg": t["chip"],
        "hover_border": t["ink"],
        "selected_bg": t["signal"],
        "selected_border": t["signal"],
        "title_selected": t["on_signal"],
        "title_available": t["ink"],
        "title_unavailable": t["ink2"],
        "meta_text": t["ink2"],
        "offline_bg": t["chip"],
        "offline_text": t["ink2"],
        "missing_bg": t["signal"],
        "missing_text": t["on_signal"],
        "cover_bg": t["chip"],
        "cover_ink": t["ink2"],
    }
