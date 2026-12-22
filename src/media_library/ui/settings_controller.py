"""Persistence and application of user settings; no Qt widgets live here."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

from ..filters import LibraryFilterState
from ..settings import (
    LIBRARY_VIEW_MODES,
    PROXY_MODES,
    THEMES,
    AppSettings,
    normalize_api_key,
    normalize_online_metadata_sources,
    normalize_proxy_url,
)

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class SettingsController(QObject):
    """Atomically validates, saves, and applies language / theme / network settings."""

    theme_changed = Signal(str)

    def __init__(self, context: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self.store = context.settings_store
        self._settings = context.settings
        self.last_error_key: str | None = None

    @property
    def settings(self) -> AppSettings:
        return self._settings

    def _save(self, candidate: AppSettings, error_key: str) -> bool:
        self.last_error_key = None
        try:
            self.store.save(candidate)
        except (OSError, ValueError):
            logger.exception("Could not save settings (%s)", error_key)
            self.last_error_key = error_key
            return False
        self._settings = candidate
        self._context.settings = candidate
        return True

    def set_language(self, language: str) -> bool:
        translator = self._context.translator
        if language not in translator.available_languages:
            raise ValueError(f"Unsupported language: {language}")
        if language == translator.language:
            return True
        candidate = replace(self._settings, language=language)
        if not self._save(candidate, "error.save_settings"):
            return False
        translator.set_language(language)
        logger.info("Interface language changed to %s", language)
        return True

    def set_theme(self, theme: str) -> bool:
        if theme not in THEMES:
            raise ValueError(f"Unsupported theme: {theme}")
        if theme == self._settings.theme:
            self.theme_changed.emit(theme)
            return True
        candidate = replace(self._settings, theme=theme)
        if not self._save(candidate, "error.save_theme"):
            return False
        self.theme_changed.emit(theme)
        logger.info("Interface theme changed to %s", theme)
        return True

    def set_network_settings(self, proxy_mode: str, proxy_url: str = "") -> bool:
        if proxy_mode not in PROXY_MODES:
            raise ValueError(f"Unsupported proxy mode: {proxy_mode}")
        raw_url = proxy_url.strip()
        normalized_url = normalize_proxy_url(raw_url) if proxy_mode == "custom" or raw_url else ""
        candidate = replace(self._settings, proxy_mode=proxy_mode, proxy_url=normalized_url)
        old_settings = self._settings
        if candidate != self._settings and not self._save(candidate, "error.save_network"):
            return False
        sync = self._context.dlsite_sync
        if sync is not None:
            try:
                sync.set_network(proxy_mode, normalized_url)
            except Exception:
                logger.exception("Could not apply metadata network settings")
                self.last_error_key = "error.apply_network"
                # Keep the persisted config consistent with the running client.
                self._settings = old_settings
                self._context.settings = old_settings
                try:
                    self.store.save(old_settings)
                    if old_settings != candidate:
                        sync.set_network(old_settings.proxy_mode, old_settings.proxy_url)
                except Exception:
                    logger.exception("Could not roll back metadata network settings")
                return False
        self.last_error_key = None
        logger.info("Metadata network settings changed: proxy_mode=%s", proxy_mode)
        return True

    def set_watch_folders(self, enabled: bool) -> bool:
        if not isinstance(enabled, bool):
            raise ValueError("watch_folders must be a boolean")
        if enabled == self._settings.watch_folders:
            return True
        candidate = replace(self._settings, watch_folders=enabled)
        if not self._save(candidate, "error.save_watch"):
            return False
        logger.info("Folder watcher enabled=%s", enabled)
        return True

    def set_auto_build_fingerprints(self, enabled: bool) -> bool:
        """Persist whether scans should start the background fingerprint refresh."""
        if not isinstance(enabled, bool):
            raise ValueError("auto_build_fingerprints must be a boolean")
        if enabled == self._settings.auto_build_fingerprints:
            return True
        candidate = replace(self._settings, auto_build_fingerprints=enabled)
        if not self._save(candidate, "error.save_auto_fingerprints"):
            return False
        logger.info("Automatic fingerprint building enabled=%s", enabled)
        return True

    def set_local_metadata_enabled(self, enabled: bool) -> bool:
        """Persist whether local sidecar metadata and derivation rules are read."""
        if not isinstance(enabled, bool):
            raise ValueError("local_metadata_enabled must be a boolean")
        if enabled == self._settings.local_metadata_enabled:
            return True
        candidate = replace(self._settings, local_metadata_enabled=enabled)
        if not self._save(candidate, "error.save_local_metadata"):
            return False
        logger.info("Local metadata reading enabled=%s", enabled)
        return True

    def set_fulltext_search_enabled(self, enabled: bool) -> bool:
        """Persist whether the rebuildable full-text source cache is used."""
        if not isinstance(enabled, bool):
            raise ValueError("fulltext_search_enabled must be a boolean")
        if enabled == self._settings.fulltext_search_enabled:
            return True
        candidate = replace(self._settings, fulltext_search_enabled=enabled)
        if not self._save(candidate, "error.save_fulltext"):
            return False
        logger.info("Full-text search enabled=%s", enabled)
        return True

    def set_view_state(self, view_state: LibraryFilterState) -> bool:
        """Persist filter/sort/view state silently; failures keep the UI usable."""
        if not isinstance(view_state, LibraryFilterState):
            raise ValueError("view_state must be a LibraryFilterState")
        if view_state == self._settings.view_state:
            return True
        candidate = replace(self._settings, view_state=view_state)
        return self._save(candidate, "error.save_view_state")

    def set_remember_window_state(self, enabled: bool) -> bool:
        if not isinstance(enabled, bool):
            raise ValueError("remember_window_state must be a boolean")
        if enabled == self._settings.remember_window_state:
            return True
        candidate = replace(self._settings, remember_window_state=enabled)
        if not self._save(candidate, "error.save_remember_window_state"):
            return False
        logger.info("Remember window state enabled=%s", enabled)
        return True

    def set_library_view_mode(self, mode: str) -> bool:
        if mode not in LIBRARY_VIEW_MODES:
            raise ValueError(f"Unsupported library_view_mode: {mode}")
        if mode == self._settings.library_view_mode:
            return True
        candidate = replace(self._settings, library_view_mode=mode)
        if not self._save(candidate, "error.save_library_view_mode"):
            return False
        logger.info("Library view mode changed to %s", mode)
        return True

    def set_reader_comic_immersive(self, enabled: bool) -> bool:
        if not isinstance(enabled, bool):
            raise ValueError("reader_comic_immersive must be a boolean")
        if enabled == self._settings.reader_comic_immersive:
            return True
        candidate = replace(self._settings, reader_comic_immersive=enabled)
        if not self._save(candidate, "error.save_reader_comic_immersive"):
            return False
        logger.info("Comic immersive mode enabled=%s", enabled)
        return True

    def set_online_metadata_sources(
        self, enabled_sources: list[str] | tuple[str, ...], tmdb_api_key: str
    ) -> bool:
        """Persist which online sources are offered and the optional TMDB key/token."""
        try:
            sources = normalize_online_metadata_sources(enabled_sources)
            api_key = normalize_api_key(tmdb_api_key)
        except ValueError:
            self.last_error_key = "error.save_metadata_sources"
            return False
        candidate = replace(
            self._settings,
            online_metadata_sources=sources,
            tmdb_api_key=api_key,
        )
        if candidate == self._settings:
            self.last_error_key = None
            return True
        if not self._save(candidate, "error.save_metadata_sources"):
            return False
        logger.info("Online metadata sources changed: %s", ",".join(sources) or "none")
        return True
