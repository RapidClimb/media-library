"""Steam-style settings page: appearance, language, network, and cache."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..diagnostics import build_diagnostic_bundle, write_diagnostic_bundle
from ..settings import (
    MAX_API_KEY_LENGTH,
    ONLINE_METADATA_SOURCE_IDS,
    PROXY_MODES,
    SETTINGS_SCHEMA_VERSION,
    THEMES,
    normalize_api_key,
    normalize_proxy_url,
)
from .dialog_base import fit_dialog_to_screen
from .dialog_scaffold import WrappedLabel
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import AccentTitle, CommandRail, Hairline
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_local_time
from .guide_dialog import GuideDialog
from .status_feedback import announce_status
from .update_check_dialog import UpdateCheckDialog
from .widgets import LanguageComboBox

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from ..app import AppContext
    from .main_window import MainWindow

# Catalogue of the settings page: the sidebar lists these five sections and
# exactly one group of fields is shown on the right at a time. Labels and
# eyebrow text come from the locale catalogues.
_SECTION_ORDER: tuple[str, ...] = ("interface", "network", "sources", "storage", "about")


class SettingsDialog(QDialog):
    """Settings page opened from the main window's top-right button."""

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
        fit_dialog_to_screen(self)
        context.translator.language_changed.connect(self._on_external_language)
        signal = getattr(host, "text_index_changed", None)
        if signal is not None:
            signal.connect(self._on_text_index_changed)
        self.finished.connect(self._detach_translator)

    # ------------------------------------------------------------------ UI construction
    def _new_label(self, parent: QWidget, object_name: str, *, text: str = "") -> QLabel:
        label = QLabel(parent)
        label.setObjectName(object_name)
        if text:
            label.setText(text)
        return label

    def _new_hint_label(self, parent: QWidget) -> WrappedLabel:
        """Capped, word-wrapped helper copy whose height follows its real width."""
        label = WrappedLabel("", parent)
        label.setObjectName("settingsHint")
        return label

    def _new_button(self, parent: QWidget, object_name: str, handler) -> QPushButton:
        button = QPushButton(parent)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def _new_section(
        self,
        parent: QWidget,
        title_attr: str,
        hint_attr: str | None,
        *,
        show_title: bool = True,
    ) -> tuple[QWidget, QVBoxLayout]:
        """Create a flat settings section.

        ``show_title=False`` keeps the title label on the dialog (retranslation
        still updates it) but leaves it out of the layout, used when the
        section title would repeat the page title directly above it.
        """
        section, layout = self._make_section(parent)
        title = self._new_label(section, "settingsSectionTitle")
        setattr(self, title_attr, title)
        if show_title:
            layout.addWidget(title)
        else:
            title.setVisible(False)
        if hint_attr is not None:
            hint = self._new_label(section, "settingsHint")
            hint.setWordWrap(True)
            layout.addWidget(hint)
            setattr(self, hint_attr, hint)
        return section, layout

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

    def _new_section_group(self, parent: QWidget, key: str, builders) -> QWidget:
        """One catalogue group: running head eyebrow plus flat sections."""
        frame = QWidget(parent)
        frame.setObjectName("settingsGroup")
        frame.setProperty("sectionKey", key)
        group_layout = QVBoxLayout(frame)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(0)
        eyebrow = self._new_label(frame, "eyebrow", text=self._t(f"settings.eyebrow.{key}"))
        group_layout.addWidget(eyebrow)
        self._section_eyebrows[key] = eyebrow
        group_layout.addSpacing(8)
        for index, builder in enumerate(builders):
            if index:
                group_layout.addSpacing(16)
                group_layout.addWidget(Hairline(frame))
                group_layout.addSpacing(16)
            group_layout.addWidget(builder(frame))
        return frame

    def _show_section(self, section: str) -> None:
        """Show exactly one catalogue group and scroll it to the top."""
        if section not in self._section_frames:
            return
        self._current_section = section
        for key, frame in self._section_frames.items():
            frame.setVisible(key == section)
        button = self._nav_buttons.get(section)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        self._page_title.setText(self._section_label(section))
        if section == "storage":
            self._disk_usage_panel.ensure_refreshed()
        # The old intro sentence is specific to the interface options.
        self._intro_label.setVisible(section == "interface")
        scroll = getattr(self, "_scroll", None)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(0)

    def _section_label(self, section: str) -> str:
        return self._t(f"settings.nav.{section}")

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
        self._backup_button = self._new_button(card, "secondaryButton", self._on_backup_clicked)
        self._full_backup_button = self._new_button(
            card, "secondaryButton", self._on_full_backup_clicked
        )
        self._restore_button = self._new_button(card, "secondaryButton", self._on_restore_clicked)
        self._full_restore_button = self._new_button(
            card, "secondaryButton", self._on_full_restore_clicked
        )
        self._export_button = self._new_button(card, "secondaryButton", self._on_export_clicked)
        self._export_portable_button = self._new_button(
            card, "secondaryButton", self._on_export_portable_clicked
        )
        self._import_metadata_button = self._new_button(
            card, "secondaryButton", self._on_import_metadata_clicked
        )
        self._diagnostics_button = self._new_button(
            card, "secondaryButton", self._on_export_diagnostics_clicked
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

    def _make_section(self, parent: QWidget) -> tuple[QWidget, QVBoxLayout]:
        """A square, flat settings section (no cut-corner card, no fill)."""
        section = QWidget(parent)
        section.setObjectName("settingsSection")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(8)
        return section, section_layout

    # ------------------------------------------------------------------ state / events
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
        if theme != self._context.settings.theme and self._host.set_theme(theme):
            polish_endfield(self)
            for widget in self.findChildren(QWidget):
                widget.update()
        self._sync_controls()

    def _on_proxy_mode_changed(self, _index: int | None = None) -> None:
        mode = self._proxy_mode_combo.currentData()
        self._proxy_url_edit.setEnabled(mode == "custom")
        self._proxy_url_edit.setAccessibleName(self._t("settings.network.proxy_url"))
        self._proxy_mode_combo.setAccessibleName(self._t("settings.network.proxy_mode"))

    def _network_fields(self) -> tuple[str, str] | None:
        """Return the validated (mode, URL) pair, or show the error and return None."""
        mode = str(self._proxy_mode_combo.currentData() or "system")
        url = self._proxy_url_edit.text().strip() if mode == "custom" else ""
        if mode == "custom":
            try:
                url = normalize_proxy_url(url)
            except ValueError:
                announce_status(
                    self._network_status_label,
                    self._t("settings.network.invalid_proxy"),
                    transient=False,
                )
                return None
        return mode, url

    def _on_save_network_clicked(self) -> None:
        fields = self._network_fields()
        if fields is None:
            return
        mode, url = fields
        if self._host.set_network_settings(mode, url):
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
        mode, url = fields
        self._test_connection_button.setEnabled(False)
        announce_status(
            self._network_status_label, self._t("settings.network.testing"), transient=False
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            ok, detail = self._run_connection_test(mode, url)
        except Exception as exc:
            ok, detail = False, str(exc)
        finally:
            QApplication.restoreOverrideCursor()
            self._test_connection_button.setEnabled(True)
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
            status_text = t(
                "settings.fulltext.status.failed", detail=self._host.text_index_error() or ""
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

    def _set_storage_status(self, text: str) -> None:
        self._storage_status_label.setText(text)
        self._storage_status_label.show()

    def _on_backup_clicked(self) -> None:
        try:
            path = self._context.backup_service.backup_database()
        except Exception as exc:
            logger.exception("Could not create database backup")
            self._set_storage_status(self._t("settings.storage.backup_failed", detail=str(exc)))
            return
        self._set_storage_status(self._t("settings.storage.backup_done", path=str(path)))

    def _on_full_backup_clicked(self) -> None:
        try:
            path = self._context.backup_service.backup_full()
        except Exception as exc:
            logger.exception("Could not create full backup package")
            self._set_storage_status(
                self._t("settings.storage.full_backup_failed", detail=str(exc))
            )
            return
        self._set_storage_status(self._t("settings.storage.full_backup_done", path=str(path)))

    def _on_full_restore_clicked(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.full_restore_dialog_title"),
            str(self._context.backup_service.backups_dir),
            self._t("settings.storage.full_backup_filter"),
        )
        if selected:
            self._restore_full_from_path(Path(selected))

    def _restore_full_from_path(self, path: Path) -> bool:
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.full_restore_confirm_title"),
            self._t("settings.storage.full_restore_confirm", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            result = self._context.backup_service.restore_full_backup(path)
        except Exception as exc:
            logger.exception("Could not restore full backup package")
            self._set_storage_status(
                self._t("settings.storage.full_restore_failed", detail=str(exc))
            )
            return False
        volumes = getattr(self._context, "playback_volumes", None)
        if volumes is not None and hasattr(volumes, "reload"):
            volumes.reload()
        self._set_storage_status(
            self._t("settings.storage.full_restore_done", path=str(result.restored_from))
        )
        self._refresh_cache_label()
        QMessageBox.information(
            self,
            self._t("settings.storage.full_restore_confirm_title"),
            self._t("settings.storage.full_restore_restart", safety=str(result.safety_backup)),
        )
        return True

    def _on_import_metadata_clicked(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.import_metadata_dialog_title"),
            str(self._context.backup_service.exports_dir),
            self._t("settings.storage.import_metadata_filter"),
        )
        if selected:
            self._import_metadata_from_path(Path(selected))

    def _import_metadata_from_path(self, path: Path) -> bool:
        try:
            preview = self._context.backup_service.preview_metadata_import(path)
        except Exception as exc:
            logger.exception("Could not preview metadata JSON import")
            self._set_storage_status(
                self._t("settings.storage.import_metadata_failed", detail=str(exc))
            )
            return False
        if preview.conflicts:
            lines = [
                self._t(
                    "settings.storage.import_metadata_conflict_line",
                    name=conflict.item_name,
                    field=conflict.field,
                    current=conflict.current_value,
                    incoming=conflict.incoming_value,
                )
                for conflict in preview.conflicts[:8]
            ]
            if len(preview.conflicts) > 8:
                lines.append("…")
            conflicts_text = "\n".join(lines)
        else:
            conflicts_text = self._t("settings.storage.import_metadata_no_conflicts")
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.import_metadata_preview_title"),
            self._t(
                "settings.storage.import_metadata_preview",
                matched=preview.matched_items,
                unmatched=preview.unmatched_items,
                new=preview.new_fields,
                updated=preview.updated_fields,
                unchanged=preview.unchanged_fields,
                conflicts=len(preview.conflicts),
                conflicts_text=conflicts_text,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            result = self._context.backup_service.import_metadata(path)
        except Exception as exc:
            logger.exception("Could not import metadata JSON")
            self._set_storage_status(
                self._t("settings.storage.import_metadata_failed", detail=str(exc))
            )
            return False
        self._set_storage_status(
            self._t(
                "settings.storage.import_metadata_done",
                applied=result.applied_fields,
                conflicts=result.skipped_conflicts,
            )
        )
        return True

    def _on_export_clicked(self) -> None:
        try:
            path = self._context.backup_service.export_metadata()
        except Exception as exc:
            logger.exception("Could not export metadata JSON")
            self._set_storage_status(self._t("settings.storage.export_failed", detail=str(exc)))
            return
        self._set_storage_status(self._t("settings.storage.export_done", path=str(path)))

    def _on_export_portable_clicked(self) -> None:
        try:
            result = self._context.backup_service.export_portable_metadata(archive=True)
        except Exception as exc:
            logger.exception("Could not export portable metadata package")
            self._set_storage_status(
                self._t("settings.storage.export_portable_failed", detail=str(exc))
            )
            return
        self._set_storage_status(
            self._t(
                "settings.storage.export_portable_done",
                path=str(result.package),
                items=result.sidecars,
                skipped=result.skipped,
            )
        )

    def _on_export_diagnostics_clicked(self) -> None:
        try:
            bundle = build_diagnostic_bundle(self._context)
        except Exception as exc:
            logger.exception("Could not collect diagnostics")
            self._set_storage_status(
                self._t("settings.storage.diagnostics_failed", detail=str(exc))
            )
            return
        entries = "\n".join(
            f"• {entry.name} ({len(entry.data)} B) — {self._t(entry.description_key)}"
            for entry in bundle.files
        )
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.diagnostics_preview_title"),
            self._t(
                "settings.storage.diagnostics_preview",
                version=bundle.version,
                files=entries,
                size=bundle.total_bytes,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            path = write_diagnostic_bundle(bundle, self._context.backup_service.exports_dir)
        except Exception as exc:
            logger.exception("Could not write the diagnostic bundle")
            self._set_storage_status(
                self._t("settings.storage.diagnostics_failed", detail=str(exc))
            )
            return
        self._set_storage_status(self._t("settings.storage.diagnostics_done", path=str(path)))

    def _on_restore_clicked(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.restore_dialog_title"),
            str(self._context.backup_service.backups_dir),
            self._t("settings.storage.db_filter"),
        )
        if selected:
            self._restore_from_path(Path(selected))

    def _restore_from_path(self, path: Path) -> bool:
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.restore_confirm_title"),
            self._t("settings.storage.restore_confirm", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            result = self._context.backup_service.restore_database(path)
        except Exception as exc:
            logger.exception("Could not restore database backup")
            self._set_storage_status(self._t("settings.storage.restore_failed", detail=str(exc)))
            return False
        self._set_storage_status(
            self._t("settings.storage.restore_done", path=str(result.restored_from))
        )
        self._refresh_cache_label()
        QMessageBox.information(
            self,
            self._t("settings.storage.restore_title"),
            self._t("settings.storage.restore_restart", safety=str(result.safety_backup)),
        )
        return True

    def _open_guide(self) -> None:
        dialog = GuideDialog(self._context, self)
        exec_and_release(dialog)

    def _open_update_check(self) -> None:
        dialog = UpdateCheckDialog(self._context, self)
        exec_and_release(dialog)

    def _on_external_language(self, _language: str | None = None) -> None:
        if self._closed:
            return
        self._retranslate()
        self._sync_controls()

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

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._detach_translator()
        self._disk_usage_panel.shutdown()
        super().closeEvent(event)

    def _detach_translator(self, _result: int = 0) -> None:
        """Disconnect the translator on close, accept, reject and destruction."""
        if self._closed:
            return
        self._closed = True
        try:
            self._context.translator.language_changed.disconnect(self._on_external_language)
        except (RuntimeError, TypeError):
            pass
        signal = getattr(self._host, "text_index_changed", None)
        if signal is not None:
            try:
                signal.disconnect(self._on_text_index_changed)
            except (RuntimeError, TypeError):
                pass
