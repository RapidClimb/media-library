"""The bilingual main window shell."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .branding import BrandMark, make_app_icon
from .theme import APP_STYLE
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

CATEGORIES: tuple[str, ...] = ("games", "anime", "videos", "images", "voice", "bookmarks")
STATUS_KEYS: tuple[str, ...] = ("status.language", "status.database", "status.storage")


class MainWindow(QMainWindow):
    """Top-level shell with category previews and live language switching."""

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self._context = context
        self._translator = context.translator
        self._settings_store = context.settings_store
        self._settings = context.settings
        self._current_category = CATEGORIES[0]
        self._nav_buttons: dict[str, QPushButton] = {}
        self._status_items: list[QLabel] = []

        self.setWindowIcon(make_app_icon())
        self.setStyleSheet(APP_STYLE)
        self.setMinimumSize(1060, 680)
        self.resize(1240, 800)
        self._build_ui()
        self._translator.language_changed.connect(self._retranslate_ui)
        self._retranslate_ui()
        self._center_on_screen()

    @property
    def current_category(self) -> str:
        return self._current_category

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(root)

        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_sidebar(root))
        root_layout.addWidget(self._build_content(root), 1)

    def _build_sidebar(self, parent: QWidget) -> QFrame:
        sidebar = QFrame(parent)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(248)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(22, 26, 22, 20)
        layout.setSpacing(0)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(12)
        brand_row.addWidget(BrandMark(sidebar), 0, Qt.AlignmentFlag.AlignTop)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(3)
        self._brand_title = QLabel(sidebar)
        self._brand_title.setObjectName("brandTitle")
        self._brand_tagline = QLabel(sidebar)
        self._brand_tagline.setObjectName("brandTagline")
        self._brand_tagline.setWordWrap(True)
        brand_text.addWidget(self._brand_title)
        brand_text.addWidget(self._brand_tagline)
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)
        layout.addSpacing(34)

        self._section_label = QLabel(sidebar)
        self._section_label.setObjectName("sectionLabel")
        layout.addWidget(self._section_label)
        layout.addSpacing(10)

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        for category in CATEGORIES:
            button = QPushButton(sidebar)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda checked=False, value=category: self._on_category_clicked(value)
            )
            self._button_group.addButton(button)
            self._nav_buttons[category] = button
            layout.addWidget(button)
            layout.addSpacing(4)
        self._nav_buttons[self._current_category].setChecked(True)

        layout.addStretch(1)

        note = QFrame(sidebar)
        note.setObjectName("sidebarNote")
        note_layout = QVBoxLayout(note)
        note_layout.setContentsMargins(16, 14, 16, 14)
        note_layout.setSpacing(4)
        self._note_title = QLabel(note)
        self._note_title.setObjectName("sidebarNoteTitle")
        self._note_body = QLabel(note)
        self._note_body.setObjectName("sidebarNoteBody")
        self._note_body.setWordWrap(True)
        note_layout.addWidget(self._note_title)
        note_layout.addWidget(self._note_body)
        layout.addWidget(note)
        layout.addSpacing(14)

        self._sidebar_stage = QLabel(sidebar)
        self._sidebar_stage.setObjectName("sidebarStage")
        layout.addWidget(self._sidebar_stage)
        return sidebar

    def _build_content(self, parent: QWidget) -> QWidget:
        content = QWidget(parent)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(42, 30, 42, 28)
        layout.setSpacing(0)

        # Header: stage badge, page title, language selector.
        header = QHBoxLayout()
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(5)
        self._eyebrow = QLabel(content)
        self._eyebrow.setObjectName("eyebrow")
        self._page_title = QLabel(content)
        self._page_title.setObjectName("pageTitle")
        heading.addWidget(self._eyebrow)
        heading.addWidget(self._page_title)
        header.addLayout(heading, 1)

        language_column = QVBoxLayout()
        language_column.setSpacing(6)
        self._language_label = QLabel(content)
        self._language_label.setObjectName("languageLabel")
        self._language_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._language_combo = LanguageComboBox(content)
        self._language_combo.setObjectName("languageCombo")
        self._language_combo.setMinimumWidth(138)
        for language in self._translator.available_languages:
            self._language_combo.addItem(self._translator.native_name(language), language)
        self._sync_language_combo()
        self._language_combo.currentIndexChanged.connect(self._on_language_combo_changed)
        language_column.addWidget(self._language_label)
        language_column.addWidget(self._language_combo, 0, Qt.AlignmentFlag.AlignRight)
        header.addLayout(language_column)
        layout.addLayout(header)
        layout.addSpacing(26)

        # Hero card: current category preview + real status of the foundation layer.
        hero = QFrame(content)
        hero.setObjectName("heroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(42, 38, 34, 38)
        hero_layout.setSpacing(18)

        hero_text = QVBoxLayout()
        hero_text.setSpacing(0)
        self._hero_eyebrow = QLabel(hero)
        self._hero_eyebrow.setObjectName("heroEyebrow")
        self._hero_title = QLabel(hero)
        self._hero_title.setObjectName("heroTitle")
        self._hero_title.setWordWrap(True)
        self._hero_description = QLabel(hero)
        self._hero_description.setObjectName("heroDescription")
        self._hero_description.setWordWrap(True)
        self._hero_description.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding
        )
        self._hero_description.setMaximumWidth(650)

        hero_text.addWidget(self._hero_eyebrow)
        hero_text.addSpacing(14)
        hero_text.addWidget(self._hero_title)
        hero_text.addSpacing(12)
        hero_text.addWidget(self._hero_description)
        hero_text.addSpacing(26)
        hero_text.addWidget(self._build_status_panel(hero))
        hero_layout.addLayout(hero_text, 1)

        self._hero_number = QLabel(hero)
        self._hero_number.setObjectName("heroNumber")
        self._hero_number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self._hero_number.setMinimumWidth(156)
        self._hero_number.setAccessibleName("")
        hero_layout.addWidget(self._hero_number, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(hero)

        layout.addSpacing(24)
        next_box = QVBoxLayout()
        next_box.setSpacing(5)
        self._next_label = QLabel(content)
        self._next_label.setObjectName("nextLabel")
        self._next_body = QLabel(content)
        self._next_body.setObjectName("nextBody")
        next_box.addWidget(self._next_label)
        next_box.addWidget(self._next_body)
        layout.addLayout(next_box)
        layout.addStretch(1)
        return content

    def _build_status_panel(self, parent: QWidget) -> QFrame:
        panel = QFrame(parent)
        panel.setObjectName("statusPanel")
        panel.setMaximumWidth(650)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 14, 18, 15)
        layout.setSpacing(8)
        self._status_heading = QLabel(panel)
        self._status_heading.setObjectName("statusHeading")
        layout.addWidget(self._status_heading)
        for _key in STATUS_KEYS:
            row = QHBoxLayout()
            row.setSpacing(9)
            check = QLabel("✓", panel)
            check.setObjectName("statusCheck")
            check.setFixedWidth(18)
            text = QLabel(panel)
            text.setObjectName("statusItem")
            text.setWordWrap(True)
            row.addWidget(check, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(text, 1)
            layout.addLayout(row)
            self._status_items.append(text)
        return panel

    # ------------------------------------------------------------------ behaviour
    def _on_category_clicked(self, category: str) -> None:
        if category not in CATEGORIES:
            return
        self._current_category = category
        self._retranslate_ui()

    def _on_language_combo_changed(self, index: int) -> None:
        language = self._language_combo.itemData(index)
        if isinstance(language, str):
            self.set_language(language)

    def _sync_language_combo(self) -> None:
        index = self._language_combo.findData(self._translator.language)
        if index < 0:
            return
        self._language_combo.blockSignals(True)
        self._language_combo.setCurrentIndex(index)
        self._language_combo.blockSignals(False)

    def set_language(self, language: str) -> bool:
        """Persist and apply a language; return False if saving failed."""
        if language not in self._translator.available_languages:
            raise ValueError(f"Unsupported language: {language}")
        if language == self._translator.language:
            self._sync_language_combo()
            return True
        candidate = replace(self._settings, language=language)
        try:
            self._settings_store.save(candidate)
        except OSError:
            logger.exception("Could not save language setting")
            self._sync_language_combo()
            QMessageBox.warning(
                self,
                self._translator.tr("error.title"),
                self._translator.tr("error.save_settings"),
            )
            return False
        self._settings = candidate
        self._translator.set_language(language)
        logger.info("Interface language changed to %s", language)
        return True

    def _retranslate_ui(self, _language: str | None = None) -> None:
        t = self._translator.tr
        self.setWindowTitle(t("app.name"))
        self._brand_title.setText(t("app.name"))
        self._brand_tagline.setText(t("app.tagline"))
        self._section_label.setText(t("nav.section"))
        for index, category in enumerate(CATEGORIES, start=1):
            label = t(f"nav.{category}")
            button = self._nav_buttons[category]
            # A single & is a Qt mnemonic marker; double it to display "&" literally.
            visible_label = label.replace("&", "&&")
            button.setText(f"{index:02d}     {visible_label}")
            button.setAccessibleName(label)
        self._note_title.setText(t("sidebar.note.title"))
        self._note_body.setText(t("sidebar.note.body"))
        self._sidebar_stage.setText(t("sidebar.stage"))

        self._eyebrow.setText(t("stage.badge"))
        self._page_title.setText(t(f"nav.{self._current_category}"))
        self._language_label.setText(t("language.label"))
        self._language_combo.setAccessibleName(t("language.label"))
        self._sync_language_combo()

        self._hero_eyebrow.setText(t("hero.eyebrow"))
        self._hero_title.setText(t(f"hero.{self._current_category}.title"))
        self._hero_description.setText(t(f"hero.{self._current_category}.description"))
        self._hero_number.setText(f"{CATEGORIES.index(self._current_category) + 1:02d}")
        self._status_heading.setText(t("status.heading"))
        for label, key in zip(self._status_items, STATUS_KEYS, strict=True):
            label.setText(t(key))
        self._next_label.setText(t("next.label"))
        self._next_body.setText(t("next.body"))

    def _center_on_screen(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        target_width = min(self.width(), available.width())
        target_height = min(self.height(), available.height())
        self.resize(
            max(self.minimumWidth(), target_width),
            max(self.minimumHeight(), target_height),
        )
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())
