"""Behavioural mixin extracted from SettingsDialog (settings_dialog.py)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit

from ..errors import ErrorInfo
from ..settings import (
    ONLINE_METADATA_SOURCE_IDS,
    build_proxy_url_with_credentials,
    normalize_api_key,
    normalize_proxy_url,
    split_proxy_url_credentials,
)
from .endfield_widgets import ChamferButton as QPushButton
from .features.common.error_presenter import ErrorPresenter, ErrorScope
from .formatting import format_local_time
from .status_feedback import announce_status


class SettingsActionsMixin(QDialog):
    """Methods of SettingsDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _auto_fingerprints_checkbox: Any
        _cache_label: Any
        _clear_cache_button: Any
        _clear_online_cache_button: Any
        _closed: Any
        _context: Any
        _fulltext_cancel_button: Any
        _fulltext_checkbox: Any
        _fulltext_clear_button: Any
        _fulltext_message_key: Any
        _fulltext_message_label: Any
        _fulltext_progress: Any
        _fulltext_rebuild_button: Any
        _fulltext_start_button: Any
        _fulltext_status_label: Any
        _host: Any
        _language_combo: Any
        _local_metadata_checkbox: Any
        _network_status_label: Any
        _online_cache_label: Any
        _proxy_mode_combo: Any
        _proxy_password_edit: Any
        _proxy_url_edit: Any
        _proxy_username_edit: Any
        _remember_window_checkbox: Any
        _show_api_key_checkbox: Any
        _source_checkboxes: Any
        _sources_status_key: Any
        _sources_status_label: Any
        _t: Any
        _test_connection_button: Any
        _theme_buttons: dict[str, QPushButton]
        _tmdb_api_key_edit: Any
        _watch_checkbox: Any
        findChildren: Any

    def _sync_controls(self) -> None:
        language = self._context.translator.language
        index = self._language_combo.findData(language)
        if index >= 0:
            self._language_combo.blockSignals(True)
            self._language_combo.setCurrentIndex(index)
            self._language_combo.blockSignals(False)
        theme = self._context.settings.theme
        for key, button in self._theme_buttons.items():
            button.setChecked(key == theme)
        self._remember_window_checkbox.blockSignals(True)
        self._remember_window_checkbox.setChecked(self._context.settings.remember_window_state)
        self._remember_window_checkbox.blockSignals(False)
        mode = self._context.settings.proxy_mode
        mode_index = self._proxy_mode_combo.findData(mode)
        if mode_index >= 0:
            self._proxy_mode_combo.blockSignals(True)
            self._proxy_mode_combo.setCurrentIndex(mode_index)
            self._proxy_mode_combo.blockSignals(False)
        self._proxy_url_edit.setText(self._context.settings.proxy_url)
        self._proxy_username_edit.setText(self._context.settings.proxy_username)
        self._proxy_password_edit.clear()
        self._on_proxy_mode_changed()
        self._watch_checkbox.blockSignals(True)
        self._watch_checkbox.setChecked(self._context.settings.watch_folders)
        self._watch_checkbox.blockSignals(False)
        self._auto_fingerprints_checkbox.blockSignals(True)
        self._auto_fingerprints_checkbox.setChecked(self._context.settings.auto_build_fingerprints)
        self._auto_fingerprints_checkbox.blockSignals(False)
        self._local_metadata_checkbox.blockSignals(True)
        self._local_metadata_checkbox.setChecked(self._context.settings.local_metadata_enabled)
        self._local_metadata_checkbox.blockSignals(False)
        enabled_sources = set(self._context.settings.online_metadata_sources)
        for source, checkbox in self._source_checkboxes.items():
            checkbox.blockSignals(True)
            checkbox.setChecked(source in enabled_sources)
            checkbox.blockSignals(False)
        self._tmdb_api_key_edit.setText(self._context.settings.tmdb_api_key)
        self._show_api_key_checkbox.blockSignals(True)
        self._show_api_key_checkbox.setChecked(False)
        self._show_api_key_checkbox.blockSignals(False)
        self._tmdb_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._refresh_cache_label()
        self._refresh_fulltext_ui()

    def _on_language_combo_changed(self, index: int) -> None:
        language = self._language_combo.itemData(index)
        if not isinstance(language, str):
            return
        if language != self._context.translator.language:
            self._host.set_language(language)
        self._sync_controls()

    def _on_theme_button_clicked(self, theme: str) -> None:
        if theme != self._context.settings.theme:
            self._host.set_theme(theme)
        self._sync_controls()

    def _on_proxy_mode_changed(self, _index: int | None = None) -> None:
        mode = self._proxy_mode_combo.currentData()
        enabled = mode == "custom"
        self._proxy_url_edit.setEnabled(enabled)
        self._proxy_username_edit.setEnabled(enabled)
        self._proxy_password_edit.setEnabled(enabled)
        self._proxy_url_edit.setAccessibleName(self._t("settings.network.proxy_url"))
        self._proxy_username_edit.setAccessibleName(self._t("settings.network.proxy_username"))
        self._proxy_password_edit.setAccessibleName(self._t("settings.network.proxy_password"))
        self._proxy_mode_combo.setAccessibleName(self._t("settings.network.proxy_mode"))

    def _network_fields(self) -> tuple[str, str, str, str] | None:
        """Return validated (mode, URL, username, password), or show the error."""
        mode = str(self._proxy_mode_combo.currentData() or "system")
        url = self._proxy_url_edit.text().strip() if mode == "custom" else ""
        username = ""
        password = ""
        if mode == "custom":
            try:
                normalized = normalize_proxy_url(url)
            except ValueError:
                announce_status(
                    self._network_status_label,
                    self._t("settings.network.invalid_proxy"),
                    transient=False,
                )
                return None
            url, inline_username, inline_password = split_proxy_url_credentials(normalized)
            if inline_username or inline_password:
                username, password = inline_username, inline_password
            else:
                username = self._proxy_username_edit.text().strip()
                password = self._proxy_password_edit.text()
        return mode, url, username, password

    def _on_save_network_clicked(self) -> None:
        fields = self._network_fields()
        if fields is None:
            return
        mode, url, username, password = fields
        if self._host.set_network_settings(
            mode,
            url,
            proxy_username=username,
            proxy_password=password,
        ):
            announce_status(self._network_status_label, self._t("settings.network.saved"))
            self._sync_controls()

    def _on_show_api_key_toggled(self, checked: bool) -> None:
        self._tmdb_api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _set_sources_status(self, key: str = "") -> None:
        self._sources_status_key = key
        self._sources_status_label.setText(self._t(key) if key else "")

    def _on_save_sources_clicked(self) -> None:
        enabled = [
            source
            for source in ONLINE_METADATA_SOURCE_IDS
            if self._source_checkboxes[source].isChecked()
        ]
        key = self._tmdb_api_key_edit.text().strip()
        try:
            key = normalize_api_key(key)
        except ValueError:
            self._set_sources_status("settings.sources.invalid_key")
            return
        if self._host.set_online_metadata_sources(enabled, key):
            self._set_sources_status("settings.sources.saved")
            self._sync_controls()

    def _run_connection_test(self, mode: str, url: str) -> tuple[bool, str]:
        from ..metadata.dlsite_online import DlsiteOnlineClient

        client = DlsiteOnlineClient(
            timeout=8.0,
            min_interval=0.0,
            proxy_mode=mode,
            proxy_url=url,
        )
        return client.check_connection()

    def _on_test_connection_clicked(self) -> None:
        fields = self._network_fields()
        if fields is None:
            return
        mode, url, username, password = fields
        test_url = (
            build_proxy_url_with_credentials(url, username, password)
            if url and (username or password)
            else url
        )
        self._test_connection_button.setEnabled(False)
        announce_status(
            self._network_status_label, self._t("settings.network.testing"), transient=False
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        failure: BaseException | None = None
        try:
            ok, detail = self._run_connection_test(mode, test_url)
        except Exception as exc:
            ok, detail = False, ""
            failure = exc
        finally:
            QApplication.restoreOverrideCursor()
            self._test_connection_button.setEnabled(True)
        if failure is not None:
            ErrorPresenter(self._t).present(
                failure,
                scope=ErrorScope.STATUS,
                target=self._network_status_label,
                message_key="settings.network.test_failed",
            )
            return
        if ok:
            text = self._t("settings.network.test_ok", detail=detail)
        else:
            text = self._t("settings.network.test_failed", detail=detail)
        announce_status(self._network_status_label, text, transient=False)

    def _refresh_cache_label(self) -> None:
        self._refresh_online_cache_label()
        sync = self._context.dlsite_sync
        if sync is None:
            self._cache_label.setText(self._t("settings.cache.disabled"))
            self._clear_cache_button.setEnabled(False)
            return
        try:
            stats = sync.cache.stats()
        except Exception:
            logger.exception("Could not read the DLsite metadata cache statistics")
            self._cache_label.setText(self._t("settings.cache.unavailable"))
            self._clear_cache_button.setEnabled(False)
            return
        self._cache_label.setText(
            self._t(
                "settings.cache.summary",
                cached=stats.cached,
                failed=stats.failed,
                total=stats.total,
            )
        )
        self._clear_cache_button.setEnabled(True)

    def _refresh_online_cache_label(self) -> None:
        cache = getattr(self._context, "online_cache", None)
        if cache is None:
            self._online_cache_label.setText(self._t("settings.cache.online_disabled"))
            self._clear_online_cache_button.setEnabled(False)
            return
        try:
            stats = cache.stats()
        except Exception:
            logger.exception("Could not read the online metadata cache statistics")
            self._online_cache_label.setText(self._t("settings.cache.online_unavailable"))
            self._clear_online_cache_button.setEnabled(False)
            return
        self._online_cache_label.setText(
            self._t(
                "settings.cache.online_summary",
                fresh=stats.fresh,
                total=stats.total,
            )
        )
        self._clear_online_cache_button.setEnabled(stats.total > 0)

    def _on_clear_online_cache_clicked(self) -> None:
        cache = getattr(self._context, "online_cache", None)
        if cache is None:
            return
        try:
            cache.clear()
        except Exception:
            logger.exception("Could not clear the online metadata cache")
            announce_status(
                self._network_status_label,
                self._t("settings.cache.online_clear_failed"),
                transient=False,
            )
            self._refresh_online_cache_label()
            return
        self._refresh_online_cache_label()
        announce_status(self._network_status_label, self._t("settings.cache.online_cleared"))

    def _on_clear_cache_clicked(self) -> None:
        sync = self._context.dlsite_sync
        if sync is None:
            return
        try:
            sync.cache.clear()
        except Exception:
            logger.exception("Could not clear the DLsite metadata cache")
            announce_status(
                self._network_status_label,
                self._t("settings.cache.clear_failed"),
                transient=False,
            )
            self._refresh_cache_label()
            return
        self._refresh_cache_label()
        announce_status(self._network_status_label, self._t("settings.cache.cleared"))

    def _on_watch_toggled(self, checked: bool) -> None:
        if checked == self._context.settings.watch_folders:
            return
        if not self._host.set_watch_folders(checked):
            self._sync_controls()

    def _on_auto_fingerprints_toggled(self, checked: bool) -> None:
        if checked == self._context.settings.auto_build_fingerprints:
            return
        if not self._host.set_auto_build_fingerprints(checked):
            self._sync_controls()

    def _on_local_metadata_toggled(self, checked: bool) -> None:
        if checked == self._context.settings.local_metadata_enabled:
            return
        if not self._host.set_local_metadata_enabled(checked):
            self._sync_controls()

    def _on_fulltext_toggled(self, checked: bool) -> None:
        self._fulltext_message_key = ""
        if checked == self._context.settings.fulltext_search_enabled:
            self._refresh_fulltext_ui()
            return
        if not self._host.set_fulltext_search_enabled(checked):
            self._sync_controls()
            return
        self._refresh_fulltext_ui()

    def _on_fulltext_start_clicked(self) -> None:
        if self._host.start_text_index():
            self._fulltext_message_key = "settings.fulltext.started"
        elif self._host.text_index_active():
            self._fulltext_message_key = ""
        else:
            self._fulltext_message_key = "settings.fulltext.start_pending"
        self._refresh_fulltext_ui()

    def _on_fulltext_cancel_clicked(self) -> None:
        if self._host.cancel_text_index():
            self._fulltext_message_key = "settings.fulltext.cancelling"
        self._refresh_fulltext_ui()

    def _on_fulltext_rebuild_clicked(self) -> None:
        if self._host.start_text_index(force=True):
            self._fulltext_message_key = "settings.fulltext.rebuild_started"
        else:
            self._fulltext_message_key = "settings.fulltext.start_pending"
        self._refresh_fulltext_ui()

    def _on_fulltext_clear_clicked(self) -> None:
        if self._host.clear_text_index():
            self._fulltext_message_key = "settings.fulltext.cleared"
        else:
            self._fulltext_message_key = "settings.fulltext.clear_failed"
        self._refresh_fulltext_ui()

    def _on_text_index_changed(self) -> None:
        if not self._closed:
            self._refresh_fulltext_ui()

    def _refresh_fulltext_ui(self) -> None:
        if not hasattr(self, "_fulltext_checkbox"):
            return
        t = self._t
        enabled = bool(self._context.settings.fulltext_search_enabled)
        self._fulltext_checkbox.blockSignals(True)
        self._fulltext_checkbox.setChecked(enabled)
        self._fulltext_checkbox.blockSignals(False)
        active = bool(self._host.text_index_active())
        try:
            stats = self._context.text_index.stats()
        except Exception:
            logger.exception("Could not read full-text index statistics")
            stats = None
        progress = self._host.text_index_progress() or (0, 0)
        done, total = int(progress[0]), int(progress[1])
        show_progress = enabled and active and total > 0
        self._fulltext_progress.setVisible(show_progress)
        if show_progress:
            self._fulltext_progress.setRange(0, max(1, total))
            self._fulltext_progress.setValue(min(max(0, done), max(1, total)))
        if not enabled:
            status_text = t("settings.fulltext.status.disabled")
            tooltip = ""
        elif active:
            if total > 0:
                status_text = t("settings.fulltext.status.running", done=done, total=total)
            else:
                status_text = t("settings.fulltext.status.preparing")
            tooltip = self._host.text_index_progress_message()
        elif self._host.text_index_error() is not None:
            status_text = (
                ErrorPresenter(t)
                .describe(
                    ErrorInfo(
                        code="unexpected",
                        message_key="error.app.unexpected",
                        detail=self._host.text_index_error() or "",
                    ),
                    message_key="settings.fulltext.status.failed",
                )
                .message
            )
            tooltip = ""
        elif self._host.text_index_was_cancelled():
            status_text = t("settings.fulltext.status.cancelled")
            tooltip = ""
        elif stats is None:
            status_text = t("settings.fulltext.status.unavailable")
            tooltip = ""
        elif stats.total == 0 and stats.last_indexed_at is None:
            status_text = t("settings.fulltext.status.empty")
            tooltip = ""
        else:
            last_time = format_local_time(stats.last_indexed_at) if stats.last_indexed_at else ""
            status_text = t(
                "settings.fulltext.status.ready",
                total=stats.total,
                indexed=stats.indexed,
                chunks=stats.chunks,
                skipped=stats.skipped,
                time=last_time,
            )
            tooltip = t("settings.fulltext.last_indexed", time=last_time) if last_time else ""
        self._fulltext_status_label.setText(status_text)
        self._fulltext_status_label.setToolTip(tooltip)
        self._fulltext_start_button.setEnabled(enabled and not active)
        self._fulltext_cancel_button.setVisible(active)
        self._fulltext_cancel_button.setEnabled(active)
        has_cache = bool(stats is not None and (stats.total > 0 or stats.chunks > 0))
        self._fulltext_clear_button.setEnabled(not active and has_cache)
        self._fulltext_rebuild_button.setEnabled(enabled and not active)
        if self._fulltext_message_key:
            self._fulltext_message_label.setText(t(self._fulltext_message_key))
            self._fulltext_message_label.show()
        else:
            self._fulltext_message_label.setText("")
            self._fulltext_message_label.hide()


logger = logging.getLogger(__name__)
