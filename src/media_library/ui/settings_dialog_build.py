"""Behavioural mixin extracted from SettingsDialog (settings_dialog.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..settings import MAX_API_KEY_LENGTH, ONLINE_METADATA_SOURCE_IDS, PROXY_MODES, THEMES
from .endfield_widgets import AccentTitle, CommandRail, Hairline
from .endfield_widgets import ChamferButton as QPushButton
from .settings_dialog_common import _SECTION_ORDER
from .widgets import LanguageComboBox


class SettingsBuildMixin(QDialog):
    """Methods of SettingsDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _about_guide_hint: Any
        _about_summary_label: Any
        _about_update_hint: Any
        _about_version_label: Any
        _auto_fingerprints_checkbox: Any
        _backup_button: Any
        _cache_label: Any
        _clear_cache_button: Any
        _clear_online_cache_button: Any
        _close_button: Any
        _context: Any
        _diagnostics_button: Any
        _disk_usage_hint: Any
        _disk_usage_panel: Any
        _disk_usage_title: Any
        _export_button: Any
        _export_portable_button: Any
        _footer_hint: Any
        _full_backup_button: Any
        _full_restore_button: Any
        _fulltext_cancel_button: Any
        _fulltext_checkbox: Any
        _fulltext_clear_button: Any
        _fulltext_message_label: Any
        _fulltext_progress: Any
        _fulltext_rebuild_button: Any
        _fulltext_start_button: Any
        _fulltext_status_label: Any
        _guide_button: Any
        _host: Any
        _import_metadata_button: Any
        _intro_label: Any
        _language_combo: Any
        _local_metadata_checkbox: Any
        _local_metadata_top_level_hint: Any
        _nav_buttons: dict[str, QPushButton]
        _nav_group: Any
        _nav_interface_button: Any
        _network_status_label: Any
        _new_button: Any
        _new_hint_label: Any
        _new_label: Any
        _new_section: Any
        _new_section_group: Any
        _on_auto_fingerprints_toggled: Any
        _on_backup_clicked: Any
        _on_backup_clicked_async: Any
        _on_clear_cache_clicked: Any
        _on_clear_online_cache_clicked: Any
        _on_export_clicked: Any
        _on_export_clicked_async: Any
        _on_export_diagnostics_clicked: Any
        _on_export_diagnostics_clicked_async: Any
        _on_export_portable_clicked: Any
        _on_export_portable_clicked_async: Any
        _on_full_backup_clicked: Any
        _on_full_backup_clicked_async: Any
        _on_full_restore_clicked: Any
        _on_full_restore_clicked_async: Any
        _on_fulltext_cancel_clicked: Any
        _on_fulltext_clear_clicked: Any
        _on_fulltext_rebuild_clicked: Any
        _on_fulltext_start_clicked: Any
        _on_fulltext_toggled: Any
        _on_import_metadata_clicked: Any
        _on_import_metadata_clicked_async: Any
        _on_language_combo_changed: Any
        _on_local_metadata_toggled: Any
        _on_proxy_mode_changed: Any
        _on_restore_clicked: Any
        _on_restore_clicked_async: Any
        _on_save_network_clicked: Any
        _on_save_sources_clicked: Any
        _on_show_api_key_toggled: Any
        _on_test_connection_clicked: Any
        _on_theme_button_clicked: Any
        _on_watch_toggled: Any
        _online_cache_label: Any
        _open_guide: Any
        _open_update_check: Any
        _page_title: Any
        _proxy_mode_combo: Any
        _proxy_mode_label: Any
        _proxy_password_edit: Any
        _proxy_password_label: Any
        _proxy_url_edit: Any
        _proxy_url_label: Any
        _proxy_username_edit: Any
        _proxy_username_label: Any
        _remember_window_checkbox: Any
        _restore_button: Any
        _save_network_button: Any
        _save_sources_button: Any
        _scroll: Any
        _section_frames: dict[str, QWidget]
        _show_api_key_checkbox: Any
        _show_section: Any
        _sidebar_title: Any
        _source_checkboxes: Any
        _sources_note_label: Any
        _sources_status_label: Any
        _storage_status_label: Any
        _sync_controls: Any
        _test_connection_button: Any
        _theme_buttons: dict[str, QPushButton]
        _theme_group: Any
        _tmdb_api_key_edit: Any
        _tmdb_api_key_label: Any
        _update_button: Any
        _version_label: Any
        _watch_checkbox: Any
        close: Any

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        root = QWidget(self)
        root.setObjectName("settingsRoot")
        outer.addWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar(root))
        layout.addWidget(self._build_scroll(root), 1)

    def _build_sidebar(self, root: QWidget) -> QFrame:
        sidebar = CommandRail(root)
        sidebar.setObjectName("settingsSidebar")
        sidebar.setFixedWidth(240)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(16, 24, 16, 24)
        sidebar_layout.setSpacing(8)
        self._sidebar_title = self._new_label(sidebar, "settingsSidebarTitle")
        sidebar_layout.addWidget(self._sidebar_title)
        sidebar_layout.addSpacing(16)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for key in _SECTION_ORDER:
            button = QPushButton(sidebar)
            button.setObjectName("settingsNavButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, value=key: self._show_section(value))
            self._nav_group.addButton(button)
            self._nav_buttons[key] = button
            sidebar_layout.addWidget(button)
            sidebar_layout.addSpacing(4)
        # The original single "interface" entry remains as an alias for tests
        # and callers that still reach for it.
        self._nav_interface_button = self._nav_buttons["interface"]
        sidebar_layout.addStretch(1)
        self._version_label = self._new_label(sidebar, "settingsVersionLabel")
        sidebar_layout.addWidget(self._version_label)
        return sidebar

    def _build_scroll(self, root: QWidget) -> QScrollArea:
        content = QWidget(root)
        content.setObjectName("settingsContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(12)
        self._page_title = AccentTitle(content)
        self._page_title.setObjectName("settingsPageTitle")
        header.addWidget(self._page_title, 1)
        self._close_button = self._new_button(content, "secondaryButton", self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        self._intro_label = self._new_label(content, "settingsIntro")
        self._intro_label.setWordWrap(True)
        layout.addSpacing(4)
        layout.addWidget(self._intro_label)
        layout.addSpacing(12)
        layout.addWidget(Hairline(content))
        layout.addSpacing(16)

        # One group of sections per catalogue entry; only the selected group
        # is visible, so the scroll area stays short and each page reads as a
        # flat list of fields separated by hairlines (no cut-corner cards).
        groups = (
            (
                "interface",
                (self._build_language_card, self._build_theme_card, self._build_session_card),
            ),
            ("network", (self._build_network_card,)),
            (
                "sources",
                (
                    self._build_local_metadata_card,
                    self._build_fulltext_card,
                    self._build_online_sources_card,
                ),
            ),
            ("storage", (self._build_storage_card,)),
            ("about", (self._build_about_card,)),
        )
        for key, builders in groups:
            frame = self._new_section_group(content, key, builders)
            self._section_frames[key] = frame
            layout.addWidget(frame)

        layout.addSpacing(16)
        layout.addWidget(Hairline(content))
        layout.addSpacing(12)
        self._footer_hint = self._new_label(content, "settingsHint")
        self._footer_hint.setWordWrap(True)
        layout.addWidget(self._footer_hint)
        layout.addStretch(1)

        scroll = QScrollArea(root)
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        self._scroll = scroll
        return scroll

    def _build_language_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_language_title", "_language_hint")
        self._language_combo = LanguageComboBox(card)
        self._language_combo.setObjectName("languageCombo")
        self._language_combo.setMinimumWidth(220)
        self._language_combo.setMaximumWidth(260)
        for language in self._context.translator.available_languages:
            self._language_combo.addItem(self._context.translator.native_name(language), language)
        self._language_combo.currentIndexChanged.connect(self._on_language_combo_changed)
        layout.addSpacing(4)
        layout.addWidget(self._language_combo, 0, Qt.AlignmentFlag.AlignLeft)
        return card

    def _build_theme_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_theme_title", "_theme_hint")
        layout.addSpacing(4)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(12)
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)
        for theme in THEMES:
            button = self._new_button(
                card,
                "themeChoiceButton",
                lambda checked=False, value=theme: self._on_theme_button_clicked(value),
            )
            button.setCheckable(True)
            button.setMinimumHeight(56)
            self._theme_group.addButton(button)
            self._theme_buttons[theme] = button
            theme_row.addWidget(button, 1)
        layout.addLayout(theme_row)
        return card

    def _on_remember_window_toggled(self, checked: bool) -> None:
        if checked == self._context.settings.remember_window_state:
            return
        if not self._host.set_remember_window_state(checked):
            self._sync_controls()

    def _build_session_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_session_title", "_session_hint")
        layout.addSpacing(4)
        self._remember_window_checkbox = QCheckBox(card)
        self._remember_window_checkbox.setObjectName("settingsCheck")
        self._remember_window_checkbox.toggled.connect(self._on_remember_window_toggled)
        layout.addWidget(self._remember_window_checkbox)
        return card

    def _build_network_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(
            content, "_network_title", "_network_hint", show_title=False
        )
        layout.addSpacing(4)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        self._proxy_mode_label = self._new_label(card, "settingsHint")
        self._proxy_mode_label.setMinimumWidth(88)
        self._proxy_mode_combo = QComboBox(card)
        self._proxy_mode_combo.setObjectName("languageCombo")
        self._proxy_mode_combo.setMinimumWidth(230)
        for mode in PROXY_MODES:
            self._proxy_mode_combo.addItem("", mode)
        self._proxy_mode_combo.currentIndexChanged.connect(self._on_proxy_mode_changed)
        mode_row.addWidget(self._proxy_mode_label)
        mode_row.addWidget(self._proxy_mode_combo)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        url_row = QHBoxLayout()
        url_row.setSpacing(12)
        self._proxy_url_label = self._new_label(card, "settingsHint")
        self._proxy_url_label.setMinimumWidth(88)
        self._proxy_url_edit = QLineEdit(card)
        self._proxy_url_edit.setObjectName("metadataInput")
        self._proxy_url_edit.setMinimumWidth(300)
        self._proxy_url_edit.setMaximumWidth(430)
        url_row.addWidget(self._proxy_url_label)
        url_row.addWidget(self._proxy_url_edit)
        url_row.addStretch(1)
        layout.addLayout(url_row)

        username_row = QHBoxLayout()
        username_row.setSpacing(12)
        self._proxy_username_label = self._new_label(card, "settingsHint")
        self._proxy_username_label.setMinimumWidth(88)
        self._proxy_username_edit = QLineEdit(card)
        self._proxy_username_edit.setObjectName("metadataInput")
        self._proxy_username_edit.setMinimumWidth(300)
        self._proxy_username_edit.setMaximumWidth(430)
        username_row.addWidget(self._proxy_username_label)
        username_row.addWidget(self._proxy_username_edit)
        username_row.addStretch(1)
        layout.addLayout(username_row)

        password_row = QHBoxLayout()
        password_row.setSpacing(12)
        self._proxy_password_label = self._new_label(card, "settingsHint")
        self._proxy_password_label.setMinimumWidth(88)
        self._proxy_password_edit = QLineEdit(card)
        self._proxy_password_edit.setObjectName("metadataInput")
        self._proxy_password_edit.setMinimumWidth(300)
        self._proxy_password_edit.setMaximumWidth(430)
        self._proxy_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        password_row.addWidget(self._proxy_password_label)
        password_row.addWidget(self._proxy_password_edit)
        password_row.addStretch(1)
        layout.addLayout(password_row)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        self._test_connection_button = self._new_button(
            card, "secondaryButton", self._on_test_connection_clicked
        )
        self._save_network_button = self._new_button(
            card, "primaryButton", self._on_save_network_clicked
        )
        actions.addWidget(self._test_connection_button)
        actions.addWidget(self._save_network_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self._network_status_label = self._new_label(card, "settingsHint")
        self._network_status_label.setWordWrap(True)
        layout.addWidget(self._network_status_label)

        cache_row = QHBoxLayout()
        cache_row.setSpacing(12)
        self._cache_label = self._new_label(card, "settingsHint")
        self._cache_label.setWordWrap(True)
        self._clear_cache_button = self._new_button(
            card, "secondaryButton", self._on_clear_cache_clicked
        )
        cache_row.addWidget(self._cache_label, 1)
        cache_row.addWidget(self._clear_cache_button, 0)
        layout.addLayout(cache_row)
        online_cache_row = QHBoxLayout()
        online_cache_row.setSpacing(12)
        self._online_cache_label = self._new_label(card, "settingsHint")
        self._online_cache_label.setWordWrap(True)
        self._clear_online_cache_button = self._new_button(
            card, "secondaryButton", self._on_clear_online_cache_clicked
        )
        online_cache_row.addWidget(self._online_cache_label, 1)
        online_cache_row.addWidget(self._clear_online_cache_button, 0)
        layout.addLayout(online_cache_row)
        self._watch_checkbox = QCheckBox(card)
        self._watch_checkbox.setObjectName("settingsCheck")
        self._watch_checkbox.toggled.connect(self._on_watch_toggled)
        layout.addSpacing(4)
        layout.addWidget(self._watch_checkbox)
        return card

    def _build_local_metadata_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_local_metadata_title", "_local_metadata_hint")
        layout.addSpacing(4)
        self._local_metadata_checkbox = QCheckBox(card)
        self._local_metadata_checkbox.setObjectName("settingsCheck")
        self._local_metadata_checkbox.toggled.connect(self._on_local_metadata_toggled)
        layout.addWidget(self._local_metadata_checkbox)
        self._local_metadata_top_level_hint = self._new_hint_label(card)
        layout.addWidget(self._local_metadata_top_level_hint)
        return card

    def _build_fulltext_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_fulltext_title", "_fulltext_hint")
        layout.addSpacing(4)
        self._fulltext_checkbox = QCheckBox(card)
        self._fulltext_checkbox.setObjectName("settingsCheck")
        self._fulltext_checkbox.toggled.connect(self._on_fulltext_toggled)
        layout.addWidget(self._fulltext_checkbox)
        self._fulltext_status_label = self._new_label(card, "settingsHint")
        self._fulltext_status_label.setWordWrap(True)
        layout.addWidget(self._fulltext_status_label)
        self._fulltext_progress = QProgressBar(card)
        self._fulltext_progress.setObjectName("fulltextProgress")
        self._fulltext_progress.setTextVisible(False)
        self._fulltext_progress.setFixedHeight(8)
        self._fulltext_progress.setMinimumWidth(180)
        self._fulltext_progress.setRange(0, 1)
        self._fulltext_progress.setValue(0)
        self._fulltext_progress.hide()
        layout.addWidget(self._fulltext_progress)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self._fulltext_start_button = self._new_button(
            card, "primaryButton", self._on_fulltext_start_clicked
        )
        self._fulltext_cancel_button = self._new_button(
            card, "secondaryButton", self._on_fulltext_cancel_clicked
        )
        self._fulltext_clear_button = self._new_button(
            card, "secondaryButton", self._on_fulltext_clear_clicked
        )
        self._fulltext_rebuild_button = self._new_button(
            card, "secondaryButton", self._on_fulltext_rebuild_clicked
        )
        actions.addWidget(self._fulltext_start_button)
        actions.addWidget(self._fulltext_cancel_button)
        actions.addWidget(self._fulltext_clear_button)
        actions.addWidget(self._fulltext_rebuild_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self._fulltext_message_label = self._new_label(card, "settingsHint")
        self._fulltext_message_label.setWordWrap(True)
        self._fulltext_message_label.hide()
        layout.addWidget(self._fulltext_message_label)
        return card

    def _build_online_sources_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_sources_title", "_sources_hint")
        layout.addSpacing(4)
        source_row = QHBoxLayout()
        source_row.setSpacing(16)
        self._source_checkboxes: dict[str, QCheckBox] = {}
        for source in ONLINE_METADATA_SOURCE_IDS:
            checkbox = QCheckBox(card)
            checkbox.setObjectName("settingsCheck")
            checkbox.setAccessibleName(source)
            self._source_checkboxes[source] = checkbox
            source_row.addWidget(checkbox)
        source_row.addStretch(1)
        layout.addLayout(source_row)
        layout.addSpacing(8)

        key_row = QHBoxLayout()
        key_row.setSpacing(12)
        self._tmdb_api_key_label = self._new_label(card, "settingsHint")
        self._tmdb_api_key_label.setMinimumWidth(156)
        # RV-17: the English label ("TMDB API Key / Access Token", ~195 px)
        # was clipped to 156 px in the narrow settings layout; let it wrap
        # onto a second line instead of cutting the text.
        self._tmdb_api_key_label.setWordWrap(True)
        self._tmdb_api_key_edit = QLineEdit(card)
        self._tmdb_api_key_edit.setObjectName("metadataInput")
        self._tmdb_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._tmdb_api_key_edit.setMaxLength(MAX_API_KEY_LENGTH)
        self._tmdb_api_key_edit.setMinimumWidth(240)
        self._tmdb_api_key_edit.setMaximumWidth(430)
        self._show_api_key_checkbox = QCheckBox(card)
        self._show_api_key_checkbox.setObjectName("settingsCheck")
        self._show_api_key_checkbox.toggled.connect(self._on_show_api_key_toggled)
        key_row.addWidget(self._tmdb_api_key_label)
        key_row.addWidget(self._tmdb_api_key_edit)
        key_row.addWidget(self._show_api_key_checkbox)
        key_row.addStretch(1)
        layout.addLayout(key_row)
        layout.addSpacing(4)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        self._save_sources_button = self._new_button(
            card, "primaryButton", self._on_save_sources_clicked
        )
        actions.addWidget(self._save_sources_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self._sources_status_label = self._new_label(card, "settingsHint")
        self._sources_status_label.setWordWrap(True)
        layout.addWidget(self._sources_status_label)
        self._sources_note_label = self._new_label(card, "settingsHint")
        self._sources_note_label.setWordWrap(True)
        layout.addWidget(self._sources_note_label)
        return card

    def _build_storage_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(
            content, "_storage_title", "_storage_hint", show_title=False
        )
        self._auto_fingerprints_checkbox = QCheckBox(card)
        self._auto_fingerprints_checkbox.setObjectName("settingsCheck")
        self._auto_fingerprints_checkbox.toggled.connect(self._on_auto_fingerprints_toggled)
        layout.addWidget(self._auto_fingerprints_checkbox)
        actions = QGridLayout()
        actions.setHorizontalSpacing(12)
        actions.setVerticalSpacing(8)
        self._backup_button = self._new_button(
            card, "secondaryButton", self._on_backup_clicked_async
        )
        self._full_backup_button = self._new_button(
            card, "secondaryButton", self._on_full_backup_clicked_async
        )
        self._restore_button = self._new_button(
            card, "secondaryButton", self._on_restore_clicked_async
        )
        self._full_restore_button = self._new_button(
            card, "secondaryButton", self._on_full_restore_clicked_async
        )
        self._export_button = self._new_button(
            card, "secondaryButton", self._on_export_clicked_async
        )
        self._export_portable_button = self._new_button(
            card, "secondaryButton", self._on_export_portable_clicked_async
        )
        self._import_metadata_button = self._new_button(
            card, "secondaryButton", self._on_import_metadata_clicked_async
        )
        self._diagnostics_button = self._new_button(
            card, "secondaryButton", self._on_export_diagnostics_clicked_async
        )
        actions.addWidget(self._backup_button, 0, 0)
        actions.addWidget(self._full_backup_button, 0, 1)
        actions.addWidget(self._restore_button, 1, 0)
        actions.addWidget(self._full_restore_button, 1, 1)
        actions.addWidget(self._export_button, 2, 0)
        actions.addWidget(self._import_metadata_button, 2, 1)
        actions.addWidget(self._export_portable_button, 3, 0)
        actions.addWidget(self._diagnostics_button, 3, 1)
        actions.setColumnStretch(0, 1)
        actions.setColumnStretch(1, 1)
        layout.addSpacing(4)
        layout.addLayout(actions)
        self._storage_status_label = self._new_label(card, "settingsHint")
        self._storage_status_label.setWordWrap(True)
        self._storage_status_label.hide()
        layout.addWidget(self._storage_status_label)
        # Disk usage is shown inline in the lower half; no extra dialog button.
        layout.addSpacing(16)
        layout.addWidget(Hairline(card))
        layout.addSpacing(16)
        self._disk_usage_title = self._new_label(card, "settingsSectionTitle")
        layout.addWidget(self._disk_usage_title)
        self._disk_usage_hint = self._new_label(card, "settingsHint")
        self._disk_usage_hint.setWordWrap(True)
        layout.addWidget(self._disk_usage_hint)
        from .features.storage import DiskUsagePanel

        self._disk_usage_panel = DiskUsagePanel(self._context, card)
        layout.addWidget(self._disk_usage_panel)
        return card

    def _build_about_card(self, content: QWidget) -> QWidget:
        card, layout = self._new_section(content, "_about_title", None)
        self._about_version_label = self._new_label(card, "aboutVersionLabel")
        layout.addWidget(self._about_version_label)
        self._about_summary_label = self._new_hint_label(card)
        layout.addWidget(self._about_summary_label)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self._guide_button = self._new_button(card, "primaryButton", self._open_guide)
        actions.addWidget(self._guide_button)
        self._update_button = self._new_button(card, "secondaryButton", self._open_update_check)
        actions.addWidget(self._update_button)
        actions.addStretch(1)
        layout.addSpacing(4)
        layout.addLayout(actions)
        self._about_guide_hint = self._new_hint_label(card)
        layout.addWidget(self._about_guide_hint)
        self._about_update_hint = self._new_hint_label(card)
        layout.addWidget(self._about_update_hint)
        return card
