"""Steam-style settings page: appearance, language, network, and cache."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QLabel,
    QWidget,
)

from .. import __version__
from ..settings import (
    PROXY_MODES,
    SETTINGS_SCHEMA_VERSION,
)
from .dialog_base import CenteredDialog, fit_dialog_to_screen
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .settings_dialog_actions import SettingsActionsMixin
from .settings_dialog_build import SettingsBuildMixin
from .settings_dialog_common import _SECTION_ORDER
from .settings_dialog_storage import SettingsStorageMixin
from .settings_dialog_widgets import SettingsWidgetsMixin
from .status_feedback import announce_status
from .theme import theme_manager

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from ..app import AppContext
    from .main_window import MainWindow

# Catalogue of the settings page: the sidebar lists these five sections and
# exactly one group of fields is shown on the right at a time. Labels and
# eyebrow text come from the locale catalogues.


class SettingsDialog(
    SettingsBuildMixin,
    SettingsWidgetsMixin,
    SettingsActionsMixin,
    SettingsStorageMixin,
    CenteredDialog,
):
    """Settings page opened from the main window's top-right button."""

    metadataImported = Signal(object)

    _language_title: QLabel
    _language_hint: QLabel
    _theme_title: QLabel
    _theme_hint: QLabel
    _session_title: QLabel
    _session_hint: QLabel
    _network_title: QLabel
    _network_hint: QLabel
    _local_metadata_title: QLabel
    _local_metadata_hint: QLabel
    _fulltext_title: QLabel
    _fulltext_hint: QLabel
    _sources_title: QLabel
    _sources_hint: QLabel
    _storage_title: QLabel
    _storage_hint: QLabel
    _about_title: QLabel

    def __init__(
        self, context: AppContext, host: MainWindow, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent if parent is not None else host)
        self._context = context
        self._host = host
        self._t = context.translator.tr
        self._closed = False
        self._theme_buttons: dict[str, QPushButton] = {}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._section_frames: dict[str, QWidget] = {}
        self._section_eyebrows: dict[str, QLabel] = {}
        self._current_section = "interface"
        self._sources_status_key = ""
        self._fulltext_message_key = ""
        self.setObjectName("settingsDialog")
        self.setModal(True)
        self.setMinimumSize(860, 640)
        self.resize(1000, 820)
        self._build_ui()
        polish_endfield(self)
        self._retranslate()
        self._sync_controls()
        self._show_section("interface")
        self._sync_restore_interaction_lock()
        fit_dialog_to_screen(self)
        context.translator.language_changed.connect(self._on_external_language)
        signal = getattr(host, "text_index_changed", None)
        if signal is not None:
            signal.connect(self._on_text_index_changed)
        self.finished.connect(self._on_restore_dialog_finished)
        self.register_cleanup(self._detach_translator, name="settings.detach_translator")
        self.register_cleanup(self._shutdown_storage_tasks, name="settings.storage_tasks")
        self.register_cleanup(self._disk_usage_panel.shutdown, name="settings.disk_usage")
        self._theme_disposer: Callable[[], None] | None = theme_manager.register(
            self, self._apply_dialog_theme
        )
        self.register_cleanup(self._detach_theme, name="settings.detach_theme")

    def _storage_close_blocked(self) -> bool:
        """A storage operation owns its result; do not detach while it runs."""
        return bool(getattr(self, "_storage_busy", False))

    def reject(self) -> None:
        if self._storage_close_blocked():
            return
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._storage_close_blocked():
            event.ignore()
            return
        super().closeEvent(event)

    def _apply_dialog_theme(self) -> None:
        polish_endfield(self)
        for widget in self.findChildren(QWidget):
            widget.update()

    def _detach_theme(self) -> None:
        disposer = getattr(self, "_theme_disposer", None)
        self._theme_disposer = None
        if disposer is not None:
            disposer()

    def _retranslate(self) -> None:
        t = self._t
        self.setWindowTitle(t("settings.title"))
        self._sidebar_title.setText(t("settings.title"))
        for index, key in enumerate(_SECTION_ORDER, start=1):
            label = self._section_label(key)
            button = self._nav_buttons[key]
            button.setText(f"{index:02d} {label}")
            button.setAccessibleName(label)
        for key, eyebrow in self._section_eyebrows.items():
            eyebrow.setText(t(f"settings.eyebrow.{key}"))
        self._version_label.setText(f"v{__version__}")
        self._page_title.setText(self._section_label(self._current_section))
        self._close_button.setText(t("settings.close"))
        self._intro_label.setText(t("settings.intro"))
        self._language_title.setText(t("settings.language.title"))
        self._language_hint.setText(t("settings.language.hint"))
        self._language_combo.setAccessibleName(t("settings.language.title"))
        self._theme_title.setText(t("settings.theme.title"))
        self._theme_hint.setText(t("settings.theme.hint"))
        for theme, button in self._theme_buttons.items():
            button.setText(t(f"settings.theme.{theme}"))
            button.setToolTip(t(f"settings.theme.{theme}_hint"))
        self._session_title.setText(t("settings.session.title"))
        self._session_hint.setText(t("settings.session.hint"))
        self._remember_window_checkbox.setText(t("settings.session.remember"))
        self._remember_window_checkbox.setToolTip(t("settings.session.remember_hint"))
        self._network_title.setText(t("settings.network.title"))
        self._network_hint.setText(t("settings.network.hint"))
        self._proxy_mode_label.setText(t("settings.network.proxy_mode"))
        for mode in PROXY_MODES:
            index = self._proxy_mode_combo.findData(mode)
            if index >= 0:
                self._proxy_mode_combo.setItemText(index, t(f"settings.network.mode.{mode}"))
        self._proxy_url_label.setText(t("settings.network.proxy_url"))
        self._proxy_url_edit.setPlaceholderText(t("settings.network.proxy_placeholder"))
        self._proxy_url_edit.setAccessibleName(t("settings.network.proxy_url"))
        self._proxy_username_label.setText(t("settings.network.proxy_username"))
        self._proxy_username_edit.setAccessibleName(t("settings.network.proxy_username"))
        self._proxy_password_label.setText(t("settings.network.proxy_password"))
        self._proxy_password_edit.setPlaceholderText(
            t("settings.network.proxy_password_placeholder")
        )
        self._proxy_password_edit.setAccessibleName(t("settings.network.proxy_password"))
        self._proxy_mode_combo.setAccessibleName(t("settings.network.proxy_mode"))
        self._test_connection_button.setText(t("settings.network.test"))
        self._save_network_button.setText(t("settings.network.save"))
        self._clear_cache_button.setText(t("settings.cache.clear"))
        self._clear_online_cache_button.setText(t("settings.cache.online_clear"))
        self._watch_checkbox.setText(t("settings.watch.label"))
        self._watch_checkbox.setToolTip(t("settings.watch.hint"))
        self._auto_fingerprints_checkbox.setText(t("settings.auto_fingerprints.label"))
        self._auto_fingerprints_checkbox.setToolTip(t("settings.auto_fingerprints.hint"))
        if not self._network_status_label.text():
            announce_status(
                self._network_status_label, t("settings.network.env_note"), transient=False
            )
        self._refresh_cache_label()
        self._local_metadata_title.setText(t("settings.local_metadata.title"))
        self._local_metadata_hint.setText(t("settings.local_metadata.hint"))
        self._local_metadata_checkbox.setText(t("settings.local_metadata.toggle"))
        self._local_metadata_checkbox.setToolTip(t("settings.local_metadata.toggle_hint"))
        self._local_metadata_top_level_hint.setText(t("settings.local_metadata.top_level_hint"))
        self._fulltext_title.setText(t("settings.fulltext.title"))
        self._fulltext_hint.setText(t("settings.fulltext.hint"))
        self._fulltext_checkbox.setText(t("settings.fulltext.toggle"))
        self._fulltext_checkbox.setToolTip(t("settings.fulltext.toggle_hint"))
        self._fulltext_start_button.setText(t("settings.fulltext.start"))
        self._fulltext_start_button.setToolTip(t("settings.fulltext.start_tooltip"))
        self._fulltext_cancel_button.setText(t("settings.fulltext.cancel"))
        self._fulltext_clear_button.setText(t("settings.fulltext.clear"))
        self._fulltext_clear_button.setToolTip(t("settings.fulltext.clear_tooltip"))
        self._fulltext_rebuild_button.setText(t("settings.fulltext.rebuild"))
        self._fulltext_rebuild_button.setToolTip(t("settings.fulltext.rebuild_tooltip"))
        self._refresh_fulltext_ui()
        self._sources_title.setText(t("settings.sources.title"))
        self._sources_hint.setText(t("settings.sources.hint"))
        for source, checkbox in self._source_checkboxes.items():
            label = t(f"settings.sources.source.{source}")
            checkbox.setText(label)
            checkbox.setAccessibleName(label)
            checkbox.setToolTip(t(f"settings.sources.hint.{source}"))
        self._tmdb_api_key_label.setText(t("settings.sources.api_key_label"))
        self._tmdb_api_key_edit.setPlaceholderText(t("settings.sources.api_key_placeholder"))
        self._tmdb_api_key_edit.setAccessibleName(t("settings.sources.api_key_label"))
        self._show_api_key_checkbox.setText(t("settings.sources.show_key"))
        self._save_sources_button.setText(t("settings.sources.save"))
        self._sources_note_label.setText(t("settings.sources.storage_note"))
        if self._sources_status_key:
            self._sources_status_label.setText(t(self._sources_status_key))
        self._storage_title.setText(t("settings.storage.title"))
        self._storage_hint.setText(t("settings.storage.hint"))
        self._backup_button.setText(t("settings.storage.backup"))
        self._full_backup_button.setText(t("settings.storage.full_backup"))
        self._export_button.setText(t("settings.storage.export"))
        self._export_portable_button.setText(t("settings.storage.export_portable"))
        self._export_portable_button.setToolTip(t("settings.storage.export_portable_tooltip"))
        self._import_metadata_button.setText(t("settings.storage.import_metadata"))
        self._restore_button.setText(t("settings.storage.restore"))
        self._full_restore_button.setText(t("settings.storage.full_restore"))
        self._diagnostics_button.setText(t("settings.storage.diagnostics"))
        self._disk_usage_title.setText(t("settings.storage.disk_title"))
        self._disk_usage_hint.setText(t("settings.storage.disk_hint"))
        if hasattr(self, "_disk_usage_panel"):
            self._disk_usage_panel.retranslate()
        self._about_title.setText(t("settings.about.title"))
        self._about_version_label.setText(t("settings.about.version", version=__version__))
        self._about_summary_label.setText(
            t(
                "settings.about.summary",
                version=__version__,
                schema=self._context.schema_version,
                settings_schema=SETTINGS_SCHEMA_VERSION,
            )
        )
        self._guide_button.setText(t("settings.about.guide_button"))
        self._about_guide_hint.setText(t("settings.about.guide_hint"))
        self._update_button.setText(t("settings.about.update_button"))
        self._about_update_hint.setText(t("settings.about.update_hint"))
        self._footer_hint.setText(t("settings.footer_hint"))

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)

    def _detach_translator(self, _result: int = 0) -> None:
        """Disconnect the translator on close, accept, reject and destruction."""
        if self._closed:
            return
        self._closed = True
        try:
            self._context.translator.language_changed.disconnect(self._on_external_language)
        except RuntimeError, TypeError:
            pass
        signal = getattr(self._host, "text_index_changed", None)
        if signal is not None:
            try:
                signal.disconnect(self._on_text_index_changed)
            except RuntimeError, TypeError:
                pass
