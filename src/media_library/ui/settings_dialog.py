"""Steam-style settings page: interface language and appearance mode."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..settings import THEMES
from .theme import style_for
from .widgets import LanguageComboBox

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
        self.setMinimumSize(820, 540)
        self.resize(900, 600)
        self.setStyleSheet(style_for("metadata"))
        self._build_ui()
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

        sidebar = QFrame(root)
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
        self._page_title = QLabel(content)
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

        self._footer_hint = QLabel(content)
        self._footer_hint.setObjectName("settingsHint")
        self._footer_hint.setWordWrap(True)
        content_layout.addWidget(self._footer_hint)
        content_layout.addStretch(1)
        layout.addWidget(content, 1)

    def _make_card(self, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(parent)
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
                self.setStyleSheet(style_for("metadata"))
        self._sync_controls()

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
        self._footer_hint.setText(t("settings.footer_hint"))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._closed = True
        try:
            self._context.translator.language_changed.disconnect(self._on_external_language)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(event)
