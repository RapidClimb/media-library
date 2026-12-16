"""Steam-style settings page: appearance, language, network, and cache."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..settings import PROXY_MODES, SETTINGS_SCHEMA_VERSION, THEMES, normalize_proxy_url
from .endfield_polish import polish_endfield
from .endfield_widgets import AccentTitle, CommandRail, CornerPanel
from .endfield_widgets import ChamferButton as QPushButton
from .guide_dialog import GuideDialog
from .widgets import LanguageComboBox

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from ..app import AppContext
    from .main_window import MainWindow


class SettingsDialog(QDialog):
    """Settings page opened from the main window's top-right button."""

    def __init__(
        self, context: AppContext, host: MainWindow, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent if parent is not None else host)
        self._context = context
        self._host = host
        self._t = context.translator.tr
        self._closed = False
        self._theme_buttons: dict[str, QPushButton] = {}
        self.setObjectName("settingsDialog")
        self.setModal(True)
        self.setMinimumSize(860, 720)
        self.resize(940, 860)
        self._build_ui()
        polish_endfield(self)
        self._retranslate()
        self._sync_controls()
        context.translator.language_changed.connect(self._on_external_language)

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        root = QWidget(self)
        root.setObjectName("settingsRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = CommandRail(root)
        sidebar.setObjectName("settingsSidebar")
        sidebar.setFixedWidth(188)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(18, 22, 16, 20)
        sidebar_layout.setSpacing(8)
        self._sidebar_title = QLabel(sidebar)
        self._sidebar_title.setObjectName("settingsSidebarTitle")
        sidebar_layout.addWidget(self._sidebar_title)
        sidebar_layout.addSpacing(14)
        self._nav_interface_button = QPushButton(sidebar)
        self._nav_interface_button.setObjectName("settingsNavButton")
        self._nav_interface_button.setCheckable(True)
        self._nav_interface_button.setChecked(True)
        self._nav_interface_button.setCursor(Qt.CursorShape.PointingHandCursor)
        sidebar_layout.addWidget(self._nav_interface_button)
        sidebar_layout.addStretch(1)
        self._version_label = QLabel(sidebar)
        self._version_label.setObjectName("settingsVersionLabel")
        sidebar_layout.addWidget(self._version_label)
        layout.addWidget(sidebar)

        content = QWidget(root)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(32, 26, 32, 26)
        content_layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        self._page_title = AccentTitle(content)
        self._page_title.setObjectName("settingsPageTitle")
        header.addWidget(self._page_title, 1)
        self._close_button = QPushButton(content)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        content_layout.addLayout(header)
        self._intro_label = QLabel(content)
        self._intro_label.setObjectName("settingsIntro")
        self._intro_label.setWordWrap(True)
        content_layout.addWidget(self._intro_label)
        content_layout.addSpacing(6)

        language_card, language_layout = self._make_card(content)
        self._language_title = QLabel(language_card)
        self._language_title.setObjectName("settingsSectionTitle")
        language_layout.addWidget(self._language_title)
        self._language_hint = QLabel(language_card)
        self._language_hint.setObjectName("settingsHint")
        self._language_hint.setWordWrap(True)
        language_layout.addWidget(self._language_hint)
        self._language_combo = LanguageComboBox(language_card)
        self._language_combo.setObjectName("languageCombo")
        self._language_combo.setMinimumWidth(220)
        self._language_combo.setMaximumWidth(260)
        for language in self._context.translator.available_languages:
            self._language_combo.addItem(self._context.translator.native_name(language), language)
        self._language_combo.currentIndexChanged.connect(self._on_language_combo_changed)
        language_layout.addSpacing(4)
        language_layout.addWidget(self._language_combo, 0, Qt.AlignmentFlag.AlignLeft)
        content_layout.addWidget(language_card)

        theme_card, theme_layout = self._make_card(content)
        self._theme_title = QLabel(theme_card)
        self._theme_title.setObjectName("settingsSectionTitle")
        theme_layout.addWidget(self._theme_title)
        self._theme_hint = QLabel(theme_card)
        self._theme_hint.setObjectName("settingsHint")
        self._theme_hint.setWordWrap(True)
        theme_layout.addWidget(self._theme_hint)
        theme_layout.addSpacing(4)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(12)
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)
        for theme in THEMES:
            button = QPushButton(theme_card)
            button.setObjectName("themeChoiceButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(56)
            button.clicked.connect(
                lambda checked=False, value=theme: self._on_theme_button_clicked(value)
            )
            self._theme_group.addButton(button)
            self._theme_buttons[theme] = button
            theme_row.addWidget(button, 1)
        theme_layout.addLayout(theme_row)
        content_layout.addWidget(theme_card)

        network_card, network_layout = self._make_card(content)
        self._network_title = QLabel(network_card)
        self._network_title.setObjectName("settingsSectionTitle")
        network_layout.addWidget(self._network_title)
        self._network_hint = QLabel(network_card)
        self._network_hint.setObjectName("settingsHint")
        self._network_hint.setWordWrap(True)
        network_layout.addWidget(self._network_hint)
        network_layout.addSpacing(4)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        self._proxy_mode_label = QLabel(network_card)
        self._proxy_mode_label.setObjectName("settingsHint")
        self._proxy_mode_label.setMinimumWidth(88)
        self._proxy_mode_combo = QComboBox(network_card)
        self._proxy_mode_combo.setObjectName("languageCombo")
        self._proxy_mode_combo.setMinimumWidth(230)
        for mode in PROXY_MODES:
            self._proxy_mode_combo.addItem("", mode)
        self._proxy_mode_combo.currentIndexChanged.connect(self._on_proxy_mode_changed)
        mode_row.addWidget(self._proxy_mode_label)
        mode_row.addWidget(self._proxy_mode_combo)
        mode_row.addStretch(1)
        network_layout.addLayout(mode_row)

        url_row = QHBoxLayout()
        url_row.setSpacing(10)
        self._proxy_url_label = QLabel(network_card)
        self._proxy_url_label.setObjectName("settingsHint")
        self._proxy_url_label.setMinimumWidth(88)
        self._proxy_url_edit = QLineEdit(network_card)
        self._proxy_url_edit.setObjectName("metadataInput")
        self._proxy_url_edit.setMinimumWidth(300)
        self._proxy_url_edit.setMaximumWidth(430)
        url_row.addWidget(self._proxy_url_label)
        url_row.addWidget(self._proxy_url_edit)
        url_row.addStretch(1)
        network_layout.addLayout(url_row)

        network_actions = QHBoxLayout()
        network_actions.setSpacing(10)
        self._test_connection_button = QPushButton(network_card)
        self._test_connection_button.setObjectName("secondaryButton")
        self._test_connection_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_connection_button.clicked.connect(self._on_test_connection_clicked)
        self._save_network_button = QPushButton(network_card)
        self._save_network_button.setObjectName("primaryButton")
        self._save_network_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_network_button.clicked.connect(self._on_save_network_clicked)
        network_actions.addWidget(self._test_connection_button)
        network_actions.addWidget(self._save_network_button)
        network_actions.addStretch(1)
        network_layout.addLayout(network_actions)
        self._network_status_label = QLabel(network_card)
        self._network_status_label.setObjectName("settingsHint")
        self._network_status_label.setWordWrap(True)
        network_layout.addWidget(self._network_status_label)

        cache_row = QHBoxLayout()
        cache_row.setSpacing(10)
        self._cache_label = QLabel(network_card)
        self._cache_label.setObjectName("settingsHint")
        self._cache_label.setWordWrap(True)
        self._clear_cache_button = QPushButton(network_card)
        self._clear_cache_button.setObjectName("secondaryButton")
        self._clear_cache_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_cache_button.clicked.connect(self._on_clear_cache_clicked)
        cache_row.addWidget(self._cache_label, 1)
        cache_row.addWidget(self._clear_cache_button, 0)
        network_layout.addLayout(cache_row)
        self._watch_checkbox = QCheckBox(network_card)
        self._watch_checkbox.setObjectName("settingsCheck")
        self._watch_checkbox.toggled.connect(self._on_watch_toggled)
        network_layout.addSpacing(4)
        network_layout.addWidget(self._watch_checkbox)
        content_layout.addWidget(network_card)

        storage_card, storage_layout = self._make_card(content)
        self._storage_title = QLabel(storage_card)
        self._storage_title.setObjectName("settingsSectionTitle")
        storage_layout.addWidget(self._storage_title)
        self._storage_hint = QLabel(storage_card)
        self._storage_hint.setObjectName("settingsHint")
        self._storage_hint.setWordWrap(True)
        storage_layout.addWidget(self._storage_hint)
        storage_actions = QHBoxLayout()
        storage_actions.setSpacing(10)
        self._backup_button = QPushButton(storage_card)
        self._backup_button.setObjectName("secondaryButton")
        self._backup_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._backup_button.clicked.connect(self._on_backup_clicked)
        self._export_button = QPushButton(storage_card)
        self._export_button.setObjectName("secondaryButton")
        self._export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._export_button.clicked.connect(self._on_export_clicked)
        self._restore_button = QPushButton(storage_card)
        self._restore_button.setObjectName("secondaryButton")
        self._restore_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restore_button.clicked.connect(self._on_restore_clicked)
        storage_actions.addWidget(self._backup_button)
        storage_actions.addWidget(self._export_button)
        storage_actions.addWidget(self._restore_button)
        storage_actions.addStretch(1)
        storage_layout.addSpacing(4)
        storage_layout.addLayout(storage_actions)
        self._storage_status_label = QLabel(storage_card)
        self._storage_status_label.setObjectName("settingsHint")
        self._storage_status_label.setWordWrap(True)
        self._storage_status_label.hide()
        storage_layout.addWidget(self._storage_status_label)
        content_layout.addWidget(storage_card)

        about_card, about_layout = self._make_card(content)
        self._about_title = QLabel(about_card)
        self._about_title.setObjectName("settingsSectionTitle")
        about_layout.addWidget(self._about_title)
        self._about_version_label = QLabel(about_card)
        self._about_version_label.setObjectName("aboutVersionLabel")
        about_layout.addWidget(self._about_version_label)
        self._about_summary_label = QLabel(about_card)
        self._about_summary_label.setObjectName("settingsHint")
        self._about_summary_label.setWordWrap(True)
        about_layout.addWidget(self._about_summary_label)
        about_actions = QHBoxLayout()
        about_actions.setSpacing(10)
        self._guide_button = QPushButton(about_card)
        self._guide_button.setObjectName("primaryButton")
        self._guide_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._guide_button.clicked.connect(self._open_guide)
        about_actions.addWidget(self._guide_button)
        about_actions.addStretch(1)
        about_layout.addSpacing(4)
        about_layout.addLayout(about_actions)
        self._about_guide_hint = QLabel(about_card)
        self._about_guide_hint.setObjectName("settingsHint")
        self._about_guide_hint.setWordWrap(True)
        about_layout.addWidget(self._about_guide_hint)
        content_layout.addWidget(about_card)

        self._footer_hint = QLabel(content)
        self._footer_hint.setObjectName("settingsHint")
        self._footer_hint.setWordWrap(True)
        content_layout.addWidget(self._footer_hint)
        content_layout.addStretch(1)
        scroll = QScrollArea(root)
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

    def _make_card(self, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        card = CornerPanel(parent, cut=12.0)
        card.setObjectName("settingsCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 14, 18, 16)
        card_layout.setSpacing(5)
        return card, card_layout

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
        self._refresh_cache_label()

    def _on_language_combo_changed(self, index: int) -> None:
        language = self._language_combo.itemData(index)
        if not isinstance(language, str):
            return
        if language != self._context.translator.language:
            self._host.set_language(language)
        self._sync_controls()

    def _on_theme_button_clicked(self, theme: str) -> None:
        if theme != self._context.settings.theme:
            if self._host.set_theme(theme):
                polish_endfield(self)
                for widget in self.findChildren(QWidget):
                    widget.update()
        self._sync_controls()

    def _on_proxy_mode_changed(self, _index: int | None = None) -> None:
        mode = self._proxy_mode_combo.currentData()
        self._proxy_url_edit.setEnabled(mode == "custom")
        self._proxy_url_edit.setAccessibleName(self._t("settings.network.proxy_url"))
        self._proxy_mode_combo.setAccessibleName(self._t("settings.network.proxy_mode"))

    def _on_save_network_clicked(self) -> None:
        mode = str(self._proxy_mode_combo.currentData() or "system")
        url = self._proxy_url_edit.text().strip() if mode == "custom" else ""
        if mode == "custom":
            try:
                url = normalize_proxy_url(url)
            except ValueError:
                self._network_status_label.setText(self._t("settings.network.invalid_proxy"))
                return
        if self._host.set_network_settings(mode, url):
            self._network_status_label.setText(self._t("settings.network.saved"))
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
        mode = str(self._proxy_mode_combo.currentData() or "system")
        url = self._proxy_url_edit.text().strip() if mode == "custom" else ""
        if mode == "custom":
            try:
                url = normalize_proxy_url(url)
            except ValueError:
                self._network_status_label.setText(self._t("settings.network.invalid_proxy"))
                return
        self._test_connection_button.setEnabled(False)
        self._network_status_label.setText(self._t("settings.network.testing"))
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
        self._network_status_label.setText(text)

    def _refresh_cache_label(self) -> None:
        sync = self._context.dlsite_sync
        if sync is None:
            self._cache_label.setText(self._t("settings.cache.disabled"))
            self._clear_cache_button.setEnabled(False)
            return
        stats = sync.cache.stats()
        self._cache_label.setText(
            self._t(
                "settings.cache.summary",
                cached=stats.cached,
                failed=stats.failed,
                total=stats.total,
            )
        )
        self._clear_cache_button.setEnabled(True)

    def _on_clear_cache_clicked(self) -> None:
        sync = self._context.dlsite_sync
        if sync is None:
            return
        sync.cache.clear()
        self._refresh_cache_label()
        self._network_status_label.setText(self._t("settings.cache.cleared"))

    def _on_watch_toggled(self, checked: bool) -> None:
        if checked == self._context.settings.watch_folders:
            return
        if not self._host.set_watch_folders(checked):
            self._sync_controls()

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

    def _on_export_clicked(self) -> None:
        try:
            path = self._context.backup_service.export_metadata()
        except Exception as exc:
            logger.exception("Could not export metadata JSON")
            self._set_storage_status(self._t("settings.storage.export_failed", detail=str(exc)))
            return
        self._set_storage_status(self._t("settings.storage.export_done", path=str(path)))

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
        dialog.exec()

    def _on_external_language(self, _language: str | None = None) -> None:
        if self._closed:
            return
        self._retranslate()
        self._sync_controls()

    def _retranslate(self) -> None:
        t = self._t
        self.setWindowTitle(t("settings.title"))
        self._sidebar_title.setText(t("settings.title"))
        self._nav_interface_button.setText(t("settings.nav.interface"))
        self._version_label.setText(f"v{__version__}")
        self._page_title.setText(t("settings.page.title"))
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
        self._watch_checkbox.setText(t("settings.watch.label"))
        self._watch_checkbox.setToolTip(t("settings.watch.hint"))
        if not self._network_status_label.text():
            self._network_status_label.setText(t("settings.network.env_note"))
        self._refresh_cache_label()
        self._storage_title.setText(t("settings.storage.title"))
        self._storage_hint.setText(t("settings.storage.hint"))
        self._backup_button.setText(t("settings.storage.backup"))
        self._export_button.setText(t("settings.storage.export"))
        self._restore_button.setText(t("settings.storage.restore"))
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
        self._footer_hint.setText(t("settings.footer_hint"))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._closed = True
        try:
            self._context.translator.language_changed.disconnect(self._on_external_language)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(event)
