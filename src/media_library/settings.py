"""Validated, atomically written local application settings."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .filters import LibraryFilterState
from .i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)
SETTINGS_SCHEMA_VERSION = 4
THEME_DEFAULT = "default"
THEMES: tuple[str, ...] = ("default", "dark")
PROXY_MODES: tuple[str, ...] = ("system", "none", "custom")
DEFAULT_CACHE_TTL_DAYS = 30


def normalize_proxy_url(value: str) -> str:
    """Validate an HTTP(S) proxy URL; bare ``host:port`` gets an http:// prefix."""
    raw = value.strip()
    if not raw or any(character.isspace() for character in raw):
        raise ValueError("Proxy URL must not be empty or contain whitespace")
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Proxy URL must be an http:// or https:// URL")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Proxy URL has an invalid port") from exc
    return raw


@dataclass(frozen=True, slots=True)
class AppSettings:
    language: str = DEFAULT_LANGUAGE
    theme: str = THEME_DEFAULT
    proxy_mode: str = "system"
    proxy_url: str = ""
    metadata_cache_ttl_days: int = DEFAULT_CACHE_TTL_DAYS
    watch_folders: bool = False
    view_state: LibraryFilterState = field(default_factory=LibraryFilterState)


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
        proxy_mode = raw.get("proxy_mode", "system")
        if proxy_mode not in PROXY_MODES:
            logger.warning("Unknown proxy mode %r in settings; using system", proxy_mode)
            proxy_mode = "system"
        raw_proxy_url = raw.get("proxy_url", "")
        proxy_url = raw_proxy_url.strip() if isinstance(raw_proxy_url, str) else ""
        if proxy_url:
            try:
                proxy_url = normalize_proxy_url(proxy_url)
            except ValueError:
                logger.warning("Invalid proxy URL in settings; ignoring it")
                proxy_url = ""
        if proxy_mode == "custom" and not proxy_url:
            logger.warning("Custom proxy mode without a valid URL; using system proxy")
            proxy_mode = "system"
        cache_ttl = raw.get("metadata_cache_ttl_days", DEFAULT_CACHE_TTL_DAYS)
        if (
            isinstance(cache_ttl, bool)
            or not isinstance(cache_ttl, int)
            or not 1 <= cache_ttl <= 3650
        ):
            logger.warning("Invalid metadata cache TTL in settings; using default")
            cache_ttl = DEFAULT_CACHE_TTL_DAYS
        watch_folders = raw.get("watch_folders", False)
        if not isinstance(watch_folders, bool):
            logger.warning("Invalid watch_folders setting; using False")
            watch_folders = False
        return AppSettings(
            language=language,
            theme=theme,
            proxy_mode=proxy_mode,
            proxy_url=proxy_url,
            metadata_cache_ttl_days=cache_ttl,
            watch_folders=watch_folders,
            view_state=LibraryFilterState.from_dict(raw.get("view_state", {})),
        )

    def save(self, settings: AppSettings) -> None:
        if settings.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {settings.language}")
        if settings.theme not in THEMES:
            raise ValueError(f"Unsupported theme: {settings.theme}")
        if settings.proxy_mode not in PROXY_MODES:
            raise ValueError(f"Unsupported proxy mode: {settings.proxy_mode}")
        proxy_url = settings.proxy_url.strip()
        if settings.proxy_mode == "custom":
            proxy_url = normalize_proxy_url(proxy_url)
        elif proxy_url:
            proxy_url = normalize_proxy_url(proxy_url)
        if (
            isinstance(settings.metadata_cache_ttl_days, bool)
            or not isinstance(settings.metadata_cache_ttl_days, int)
            or not 1 <= settings.metadata_cache_ttl_days <= 3650
        ):
            raise ValueError("Metadata cache TTL must be between 1 and 3650 days")
        if not isinstance(settings.watch_folders, bool):
            raise ValueError("watch_folders must be a boolean")
        if not isinstance(settings.view_state, LibraryFilterState):
            raise ValueError("view_state must be a LibraryFilterState")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SETTINGS_SCHEMA_VERSION,
            "language": settings.language,
            "theme": settings.theme,
            "proxy_mode": settings.proxy_mode,
            "proxy_url": proxy_url,
            "metadata_cache_ttl_days": settings.metadata_cache_ttl_days,
            "watch_folders": settings.watch_folders,
            "view_state": settings.view_state.to_dict(),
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
