"""Theme activation, fonts and compatibility helpers.

All Qt Style Sheets were removed in v1.13.0. Controls use the painted
``EndfieldStyle`` / custom widgets, and per-widget roles are applied by
``endfield_polish``. This module only keeps the public theme API, the bundled
Saira font and card colour helpers used by the library delegate.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from .branding import make_app_icon
from .endfield import endfield_card_palette, token_color
from .endfield_style import EndfieldStyle, endfield_palette
from .paint_kit import configure_font

THEMES: tuple[str, ...] = ("default", "dark")
_active_theme = "default"


def set_active_theme(theme: str) -> None:
    global _active_theme
    _active_theme = theme if theme in THEMES else "default"


def active_theme() -> str:
    return _active_theme


def card_palette(theme: str | None = None) -> dict[str, str]:
    return endfield_card_palette(theme or _active_theme)


def apply_app_style(app: QApplication, theme: str | None = None) -> None:
    """Install the painted style, palette and bundled UI font."""
    if theme is not None:
        set_active_theme(theme)
    app.setStyle(EndfieldStyle())
    app.setPalette(endfield_palette(active_theme()))
    font_path = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Saira.ttf"
    if font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))
    # Saira (SIL OFL) gives the wide geometric Latin labels; CJK falls to YaHei.
    font = QFont()
    font.setFamilies(["Saira", "Segoe UI", "Microsoft YaHei UI"])
    font.setPointSize(10)
    configure_font(font)
    app.setFont(font)
    app.setWindowIcon(make_app_icon())


# Kept only for callers that prefer to read tokens from theme.py.
__all__ = [
    "THEMES",
    "active_theme",
    "apply_app_style",
    "card_palette",
    "set_active_theme",
    "token_color",
]
