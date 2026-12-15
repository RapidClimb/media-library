"""Validated, atomically written local application settings."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from .i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)
SETTINGS_SCHEMA_VERSION = 1
THEME_DEFAULT = "default"
THEMES: tuple[str, ...] = ("default", "dark")


@dataclass(frozen=True, slots=True)
class AppSettings:
    language: str = DEFAULT_LANGUAGE
    theme: str = THEME_DEFAULT


class SettingsStore:
    """Load and save ``config.json`` inside the install data directory."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> AppSettings:
        if not self.path.exists():
            return AppSettings()
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, json.JSONDecodeError):
            logger.exception("Could not read settings at %s; using defaults", self.path)
            return AppSettings()
        if not isinstance(raw, dict):
            logger.warning("Ignoring settings file with unexpected root type: %s", self.path)
            return AppSettings()
        language = raw.get("language", DEFAULT_LANGUAGE)
        if language not in SUPPORTED_LANGUAGES:
            logger.warning("Unknown language %r in settings; using default", language)
            language = DEFAULT_LANGUAGE
        theme = raw.get("theme", THEME_DEFAULT)
        if theme not in THEMES:
            logger.warning("Unknown theme %r in settings; using default", theme)
            theme = THEME_DEFAULT
        return AppSettings(language=language, theme=theme)

    def save(self, settings: AppSettings) -> None:
        if settings.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {settings.language}")
        if settings.theme not in THEMES:
            raise ValueError(f"Unsupported theme: {settings.theme}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SETTINGS_SCHEMA_VERSION,
            "language": settings.language,
            "theme": settings.theme,
        }
        temporary = self.path.with_name(f"{self.path.name}.tmp")
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()
