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
    split_proxy_url_credentials,
)

if TYPE_CHECKING:
    from .service_contracts import SettingsContext

logger = logging.getLogger(__name__)


class SettingsController(QObject):
    """Atomically validates, saves, and applies language / theme / network settings."""

    theme_changed = Signal(str)

    def __init__(self, context: SettingsContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self.store = context.settings_store
        self._settings = context.settings
        self.last_error_key: str | None = None

    @property
    def settings(self) -> AppSettings:
        return self._settings

    def _save(
        self,
        candidate: AppSettings,
        error_key: str,
        *,
        delete_missing_proxy_credentials: bool = False,
        delete_missing_tmdb_credential: bool = False,
    ) -> bool:
        self.last_error_key = None
        try:
            clear_options: dict[str, bool] = {}
            if delete_missing_proxy_credentials:
                clear_options["delete_missing_proxy_credentials"] = True
            if delete_missing_tmdb_credential:
                clear_options["delete_missing_tmdb_credential"] = True
            if clear_options:
                self.store.save(candidate, **clear_options)
            else:
                self.store.save(candidate)
        except OSError, ValueError:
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

    def set_network_settings(
        self,
        proxy_mode: str,
        proxy_url: str = "",
        *,
        proxy_username: str | None = None,
        proxy_password: str | None = None,
    ) -> bool:
        if proxy_mode not in PROXY_MODES:
            raise ValueError(f"Unsupported proxy mode: {proxy_mode}")
        old_settings = self._settings
        raw_url = proxy_url.strip()
        normalized_url = normalize_proxy_url(raw_url) if proxy_mode == "custom" or raw_url else ""
        sanitized_url = ""
        inline_username = ""
        inline_password = ""
        if normalized_url:
            sanitized_url, inline_username, inline_password = split_proxy_url_credentials(
                normalized_url
            )
        same_endpoint = bool(sanitized_url) and sanitized_url == old_settings.proxy_url
        if inline_username or inline_password:
            username, password = inline_username, inline_password
        else:
            if proxy_username is None:
                username = old_settings.proxy_username if same_endpoint else ""
            else:
                username = proxy_username
            if proxy_password:
                password = proxy_password
            elif same_endpoint and username == old_settings.proxy_username:
                # Leaving the password field blank keeps the stored secret only
                # when the endpoint and account did not change.
                password = old_settings.proxy_password
            else:
                password = ""
        if sanitized_url and username and not password:
            # A previous credential-store read may have failed (for example at
            # startup).  Recover the matching saved password before building
            # the candidate so both the live session and persisted settings get
            # the same secret instead of an empty password.
            read_stored = getattr(self.store, "stored_proxy_credentials", None)
            if callable(read_stored):
                try:
                    stored_username, stored_password = read_stored()
                except OSError:
                    stored_username, stored_password = "", ""
                if stored_password and stored_username == username:
                    password = stored_password
        if not sanitized_url:
            username, password = "", ""
        candidate = replace(
            self._settings,
            proxy_mode=proxy_mode,
            proxy_url=sanitized_url,
            proxy_username=username,
            proxy_password=password,
        )
        if candidate != self._settings and not self._save(
            candidate,
            "error.save_network",
            delete_missing_proxy_credentials=not (
                candidate.proxy_username or candidate.proxy_password
            ),
        ):
            return False
        sync = self._context.dlsite_sync
        if sync is not None:
            try:
                sync.set_network(proxy_mode, candidate.runtime_proxy_url())
            except Exception:
                logger.exception("Could not apply metadata network settings")
                self.last_error_key = "error.apply_network"
                # Keep the persisted config consistent with the running client.
                self._settings = old_settings
                self._context.settings = old_settings
                try:
                    if old_settings.proxy_username or old_settings.proxy_password:
                        self.store.save(old_settings)
                    else:
                        self.store.save(old_settings, delete_missing_proxy_credentials=True)
                    if old_settings != candidate:
                        sync.set_network(old_settings.proxy_mode, old_settings.runtime_proxy_url())
                except Exception:
                    logger.exception("Could not roll back metadata network settings")
                return False
        self.last_error_key = None
        logger.info("Metadata network settings changed: proxy_mode=%s", proxy_mode)
        return True

    def _commit_bool(self, field: str, label: str, enabled: bool, error_key: str) -> bool:
        if not isinstance(enabled, bool):
            raise ValueError(f"{field} must be a boolean")
        if enabled == getattr(self._settings, field):
            return True
        match field:
            case "watch_folders":
                candidate = replace(self._settings, watch_folders=enabled)
            case "auto_build_fingerprints":
                candidate = replace(self._settings, auto_build_fingerprints=enabled)
            case "local_metadata_enabled":
                candidate = replace(self._settings, local_metadata_enabled=enabled)
            case "fulltext_search_enabled":
                candidate = replace(self._settings, fulltext_search_enabled=enabled)
            case "remember_window_state":
                candidate = replace(self._settings, remember_window_state=enabled)
            case "reader_comic_immersive":
                candidate = replace(self._settings, reader_comic_immersive=enabled)
            case _:
                raise ValueError(f"Unknown boolean setting: {field}")
        if not self._save(candidate, error_key):
            return False
        logger.info("%s enabled=%s", label, enabled)
        return True

    def set_watch_folders(self, enabled: bool) -> bool:
        return self._commit_bool("watch_folders", "Folder watcher", enabled, "error.save_watch")

    def set_auto_build_fingerprints(self, enabled: bool) -> bool:
        """Persist whether scans should start the background fingerprint refresh."""
        return self._commit_bool(
            "auto_build_fingerprints",
            "Automatic fingerprint building",
            enabled,
            "error.save_auto_fingerprints",
        )

    def set_local_metadata_enabled(self, enabled: bool) -> bool:
        """Persist whether local sidecar metadata and derivation rules are read."""
        return self._commit_bool(
            "local_metadata_enabled",
            "Local metadata reading",
            enabled,
            "error.save_local_metadata",
        )

    def set_fulltext_search_enabled(self, enabled: bool) -> bool:
        """Persist whether the rebuildable full-text source cache is used."""
        return self._commit_bool(
            "fulltext_search_enabled",
            "Full-text search",
            enabled,
            "error.save_fulltext",
        )

    def set_view_state(self, view_state: LibraryFilterState) -> bool:
        """Persist filter/sort/view state silently; failures keep the UI usable."""
        if not isinstance(view_state, LibraryFilterState):
            raise ValueError("view_state must be a LibraryFilterState")
        if view_state == self._settings.view_state:
            return True
        candidate = replace(self._settings, view_state=view_state)
        return self._save(candidate, "error.save_view_state")

    def set_remember_window_state(self, enabled: bool) -> bool:
        return self._commit_bool(
            "remember_window_state",
            "Remember window state",
            enabled,
            "error.save_remember_window_state",
        )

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
        return self._commit_bool(
            "reader_comic_immersive",
            "Comic immersive mode",
            enabled,
            "error.save_reader_comic_immersive",
        )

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
        if not self._save(
            candidate,
            "error.save_metadata_sources",
            delete_missing_tmdb_credential=bool(self._settings.tmdb_api_key) and not api_key,
        ):
            return False
        logger.info("Online metadata sources changed: %s", ",".join(sources) or "none")
        return True
