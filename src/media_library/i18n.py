"""Small catalog-based translation layer with live Qt notifications."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "zh_CN"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("zh_CN", "en", "ja")
LANGUAGE_NATIVE_NAMES: dict[str, str] = {
    "zh_CN": "简体中文",
    "en": "English",
    "ja": "日本語",
}


def load_catalogs(locales_dir: Path | None = None) -> dict[str, dict[str, str]]:
    """Load every supported JSON catalog, failing early on malformed data."""
    directory = locales_dir or Path(__file__).resolve().parent / "locales"
    catalogs: dict[str, dict[str, str]] = {}
    for language in SUPPORTED_LANGUAGES:
        path = directory / f"{language}.json"
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in data.items()
        ):
            raise ValueError(f"Translation catalog must map strings to strings: {path}")
        catalogs[language] = data
    return catalogs


class Translator(QObject):
    """Resolve interface strings and notify the UI when the language changes."""

    language_changed = Signal(str)

    def __init__(self, language: str = DEFAULT_LANGUAGE, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._catalogs = load_catalogs()
        self._language = language if language in self._catalogs else DEFAULT_LANGUAGE

    @property
    def language(self) -> str:
        return self._language

    @property
    def available_languages(self) -> tuple[str, ...]:
        return tuple(self._catalogs)

    @staticmethod
    def native_name(language: str) -> str:
        return LANGUAGE_NATIVE_NAMES.get(language, language)

    # Catalog lookup intentionally uses named placeholders instead of QObject.tr's
    # positional (source, disambiguation, n) signature.
    def tr(self, key: str, **values: Any) -> str:  # type: ignore[override]
        template = self._catalogs[self._language].get(key)
        if template is None:
            template = self._catalogs[DEFAULT_LANGUAGE].get(key, key)
            if self._language != DEFAULT_LANGUAGE:
                logger.warning("Missing translation key %r for %s", key, self._language)
        if not values:
            return template
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            logger.exception("Bad translation placeholder for key %r", key)
            return template

    def set_language(self, language: str) -> None:
        if language not in self._catalogs:
            raise ValueError(f"Unsupported language: {language}")
        if language == self._language:
            return
        self._language = language
        self.language_changed.emit(language)
