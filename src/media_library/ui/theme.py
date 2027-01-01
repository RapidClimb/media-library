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
from .endfield import (
    clear_theme_caches,
    endfield_card_palette,
    endfield_tokens,
    token_color,
)
from .endfield_style import EndfieldStyle, endfield_palette
from .features.theme import DEFAULT_THEME_REGISTRY, ThemeManager, ThemeSpec
from .paint_kit import UI_FAMILIES, configure_font, set_ui_language, ui_families

THEMES: tuple[str, ...] = DEFAULT_THEME_REGISTRY.names()
theme_manager = ThemeManager(cache_invalidator=clear_theme_caches)


def set_active_theme(theme: str) -> None:
    """Compatibility entry point; all switches go through ThemeManager."""
    theme_manager.set_theme(theme)


def active_theme() -> str:
    return theme_manager.current


def active_theme_spec() -> ThemeSpec:
    return theme_manager.current_spec


def card_palette(theme: str | None = None) -> dict[str, str]:
    return endfield_card_palette(theme or theme_manager.current)


def apply_app_style(app: QApplication, theme: str | None = None, language: str = "zh_CN") -> None:
    """Install the painted style, palette and language-aware UI font stack."""
    if theme is not None:
        set_active_theme(theme)
    set_ui_language(language)
    app.setStyle(EndfieldStyle())
    app.setPalette(endfield_palette(active_theme()))
    font_path = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Saira.ttf"
    if font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))
    # Saira (SIL OFL) gives the wide geometric Latin labels; CJK falls to the
    # language-specific Windows UI face (YaHei for zh/en, Yu Gothic for ja).
    font = QFont()
    font.setFamilies(ui_families(language))
    font.setPointSize(10)
    configure_font(font)
    app.setFont(font)
    app.setWindowIcon(make_app_icon())


def apply_app_language(app: QApplication | None, language: str) -> None:
    """Switch fonts at runtime without rebuilding the application style."""
    set_ui_language(language)
    if app is None:
        return
    font = QFont()
    font.setFamilies(ui_families(language) or list(UI_FAMILIES))
    font.setPointSize(10)
    configure_font(font)
    app.setFont(font)


# Kept only for callers that prefer to read tokens from theme.py.
__all__ = [
    "THEMES",
    "ThemeManager",
    "active_theme",
    "active_theme_spec",
    "apply_app_language",
    "apply_app_style",
    "card_palette",
    "endfield_tokens",
    "set_active_theme",
    "theme_manager",
    "token_color",
]
