"""The bilingual library window: folder scanning, grid, search, and details."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..library import FOLDER_CATEGORIES, LibraryItem, LibraryService, ScanReport
from ..media_files import (
    TRACKED_CATEGORIES,
    discover_media_files,
    is_item_action_available,
    media_action,
)
from .branding import BrandMark, make_app_icon
from .formatting import format_clock, format_local_time, format_size
from .image_viewer import ImageViewerDialog
from .library_view import (
    CATEGORY_GRADIENTS,
    CELL_HEIGHT,
    CELL_WIDTH,
    FALLBACK_GRADIENT,
    LibraryCardDelegate,
    LibraryListModel,
)
from .player_dialog import PlayerDialog
from .roots_dialog import RootsDialog
from .theme import APP_STYLE
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

ALL_VIEW = "all"
BOOKMARKS = "bookmarks"
NAV_ENTRIES: tuple[str, ...] = (ALL_VIEW, *FOLDER_CATEGORIES, BOOKMARKS)
COVER_KEYS = {category: f"library.cover.{category}" for category in FOLDER_CATEGORIES}


class _ScanSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _ScanWorker(QRunnable):
    """Run a top-level scan off the UI thread using short-lived SQLite connections."""

    def __init__(self, service: LibraryService, signals: _ScanSignals) -> None:
        super().__init__()
        self._service = service
        self._signals = signals
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            report = self._service.scan(FOLDER_CATEGORIES)
        except Exception as exc:  # pragma: no cover - defensive UI guard
            logger.exception("Unexpected library scan failure")
            try:
                self._signals.failed.emit(str(exc))
            except RuntimeError:
                pass
            return
        try:
            self._signals.finished.emit(report)
        except RuntimeError:
            pass


class MainWindow(QMainWindow):
    """Top-level library window with live language switching and search."""

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self._context = context
        self._paths = context.paths
        self._library = context.library
        self._translator = context.translator
        self._settings_store = context.settings_store
        self._settings = context.settings
        self._t = context.translator.tr

        self._current_category = ALL_VIEW
        self._current_item: LibraryItem | None = None
        self._scanning = False
        self._scan_started_once = False
        self._pending_rescan = False
        self._scan_error: str | None = None
        self._last_scan_report: ScanReport | None = None
        self._scan_signals: _ScanSignals | None = None
        self._scan_worker: _ScanWorker | None = None
        self._nav_buttons: dict[str, QPushButton] = {}
        self._detail_key_labels: dict[str, QLabel] = {}
        self._detail_values: dict[str, QLabel] = {}
        self._detail_field_widgets: dict[str, QWidget] = {}
        self._selection_sync_pending = False
        self._model = LibraryListModel(self)
        self._delegate = LibraryCardDelegate(self)

        self.setWindowIcon(make_app_icon())
        self.setStyleSheet(APP_STYLE)
        self.setMinimumSize(1120, 800)
        self.resize(1380, 860)
        self._build_ui()
        self._translator.language_changed.connect(self._retranslate_ui)
        self._retranslate_ui()
        self._center_on_screen()
        QTimer.singleShot(0, self._start_scan)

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
        layout.addSpacing(30)

        self._section_label = QLabel(sidebar)
        self._section_label.setObjectName("sectionLabel")
        layout.addWidget(self._section_label)
        layout.addSpacing(10)

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        for _index, category in enumerate(NAV_ENTRIES):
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
            layout.addSpacing(3)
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
        layout.setContentsMargins(36, 28, 36, 26)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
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
        layout.addSpacing(16)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(9)
        self._search_input = QLineEdit(content)
        self._search_input.setObjectName("searchInput")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setMaxLength(160)
        self._search_input.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self._search_input, 1)
        self._manage_button = QPushButton(content)
        self._manage_button.setObjectName("secondaryButton")
        self._manage_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._manage_button.clicked.connect(self._open_roots_dialog)
        toolbar.addWidget(self._manage_button)
        self._scan_button = QPushButton(content)
        self._scan_button.setObjectName("primaryButton")
        self._scan_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_button.clicked.connect(self._start_scan)
        toolbar.addWidget(self._scan_button)
        layout.addLayout(toolbar)
        layout.addSpacing(12)

        info_row = QHBoxLayout()
        info_row.setSpacing(12)
        self._results_label = QLabel(content)
        self._results_label.setObjectName("resultsLabel")
        self._scan_status_label = QLabel(content)
        self._scan_status_label.setObjectName("scanStatus")
        self._scan_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        info_row.addWidget(self._results_label)
        info_row.addStretch(1)
        info_row.addWidget(self._scan_status_label)
        layout.addLayout(info_row)
        layout.addSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(18)
        body.addLayout(self._build_library_stack(content), 1)
        body.addWidget(self._build_detail_panel(content))
        layout.addLayout(body, 1)
        return content

    def _build_library_stack(self, parent: QWidget) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(0)
        self._stack = QStackedWidget(parent)
        self._stack.setObjectName("libraryStack")

        self._list_view = QListView(self._stack)
        self._list_view.setObjectName("libraryView")
        self._list_view.setModel(self._model)
        self._list_view.setItemDelegate(self._delegate)
        self._list_view.setViewMode(QListView.ViewMode.IconMode)
        self._list_view.setFlow(QListView.Flow.LeftToRight)
        self._list_view.setWrapping(True)
        self._list_view.setResizeMode(QListView.ResizeMode.Adjust)
        self._list_view.setMovement(QListView.Movement.Static)
        self._list_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._list_view.setUniformItemSizes(True)
        self._list_view.setSpacing(0)
        self._list_view.setGridSize(QSize(CELL_WIDTH, CELL_HEIGHT))
        self._list_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list_view.setMouseTracking(True)
        self._list_view.setFrameShape(QFrame.Shape.NoFrame)
        self._list_view.selectionModel().currentChanged.connect(self._on_current_changed)
        self._list_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self._list_view.doubleClicked.connect(self._on_item_double_clicked)
        self._stack.addWidget(self._list_view)

        self._empty_state = QFrame(self._stack)
        self._empty_state.setObjectName("emptyState")
        empty_layout = QVBoxLayout(self._empty_state)
        empty_layout.setContentsMargins(34, 28, 34, 28)
        empty_layout.setSpacing(0)
        empty_layout.addStretch(1)
        self._empty_title = QLabel(self._empty_state)
        self._empty_title.setObjectName("emptyTitle")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._empty_title.setWordWrap(True)
        self._empty_description = QLabel(self._empty_state)
        self._empty_description.setObjectName("emptyDescription")
        self._empty_description.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._empty_description.setWordWrap(True)
        self._empty_description.setMaximumWidth(580)
        self._empty_roots_heading = QLabel(self._empty_state)
        self._empty_roots_heading.setObjectName("emptyRootsHeading")
        self._empty_roots_heading.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._empty_roots = QLabel(self._empty_state)
        self._empty_roots.setObjectName("emptyRoots")
        self._empty_roots.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._empty_roots.setWordWrap(True)
        self._empty_roots.setMaximumWidth(600)
        self._empty_roots.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        empty_layout.addWidget(self._empty_title)
        empty_layout.addSpacing(9)
        empty_layout.addWidget(self._empty_description, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(20)
        empty_layout.addWidget(self._empty_roots_heading)
        empty_layout.addSpacing(7)
        empty_layout.addWidget(self._empty_roots, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)
        self._stack.addWidget(self._empty_state)
        column.addWidget(self._stack, 1)
        self._stack.setCurrentWidget(self._empty_state)
        return column

    def _build_detail_panel(self, parent: QWidget) -> QFrame:
        panel = QFrame(parent)
        panel.setObjectName("itemDetailPanel")
        panel.setFixedWidth(304)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(0)
        self._detail_stack = QStackedWidget(panel)
        self._detail_stack.setObjectName("detailStack")
        layout.addWidget(self._detail_stack)

        empty_page = QWidget(self._detail_stack)
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(10, 10, 10, 10)
        empty_layout.setSpacing(0)
        empty_layout.addStretch(1)
        self._detail_empty_title = QLabel(empty_page)
        self._detail_empty_title.setObjectName("detailEmptyTitle")
        self._detail_empty_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._detail_empty_title.setWordWrap(True)
        self._detail_empty_text = QLabel(empty_page)
        self._detail_empty_text.setObjectName("detailEmptyText")
        self._detail_empty_text.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._detail_empty_text.setWordWrap(True)
        empty_layout.addWidget(self._detail_empty_title)
        empty_layout.addSpacing(9)
        empty_layout.addWidget(self._detail_empty_text)
        empty_layout.addStretch(1)
        self._detail_stack.addWidget(empty_page)

        detail_page = QWidget(self._detail_stack)
        detail_layout = QVBoxLayout(detail_page)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(0)
        self._detail_cover = QLabel(detail_page)
        self._detail_cover.setObjectName("detailCover")
        self._detail_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail_cover.setFixedHeight(116)
        detail_layout.addWidget(self._detail_cover)
        detail_layout.addSpacing(12)
        self._detail_title = QLabel(detail_page)
        self._detail_title.setObjectName("detailTitle")
        self._detail_title.setWordWrap(True)
        self._detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_layout.addWidget(self._detail_title)
        detail_layout.addSpacing(8)
        badge_row = QHBoxLayout()
        badge_row.setSpacing(0)
        self._detail_status = QLabel(detail_page)
        self._detail_status.setObjectName("availabilityBadge")
        self._detail_status.setProperty("state", "available")
        self._detail_status.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        badge_row.addWidget(self._detail_status)
        badge_row.addStretch(1)
        detail_layout.addLayout(badge_row)
        detail_layout.addSpacing(10)
        self._play_button = QPushButton(detail_page)
        self._play_button.setObjectName("primaryButton")
        self._play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_button.clicked.connect(self._open_current_media)
        self._play_button.hide()
        detail_layout.addWidget(self._play_button)
        detail_layout.addSpacing(12)
        divider = QFrame(detail_page)
        divider.setObjectName("detailDivider")
        divider.setFixedHeight(1)
        detail_layout.addWidget(divider)
        detail_layout.addSpacing(11)
        specs = (
            ("category", "library.detail.category"),
            ("meta", "library.detail.meta"),
            ("location", "library.detail.location"),
            ("root", "library.detail.root"),
            ("indexed", "library.detail.indexed"),
            ("activity", "library.detail.activity"),
        )
        for index, (field, key) in enumerate(specs):
            field_widget = QWidget(detail_page)
            field_layout = QVBoxLayout(field_widget)
            field_layout.setContentsMargins(0, 0, 0, 0)
            field_layout.setSpacing(2)
            key_label = QLabel(field_widget)
            key_label.setObjectName("detailKey")
            key_label.setProperty("translation_key", key)
            value_label = QLabel(field_widget)
            value_label.setObjectName("detailValue")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field_layout.addWidget(key_label)
            field_layout.addWidget(value_label)
            detail_layout.addWidget(field_widget)
            self._detail_field_widgets[field] = field_widget
            self._detail_key_labels[field] = key_label
            self._detail_values[field] = value_label
            if index < len(specs) - 1:
                detail_layout.addSpacing(7)
        self._detail_field_widgets["activity"].hide()
        detail_layout.addStretch(1)
        self._detail_stack.addWidget(detail_page)
        self._detail_stack.setCurrentIndex(0)
        return panel

    # ------------------------------------------------------------------ language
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
        t = self._t
        self.setWindowTitle(t("app.name"))
        self._brand_title.setText(t("app.name"))
        self._brand_tagline.setText(t("app.tagline"))
        self._section_label.setText(t("nav.section"))
        for index, category in enumerate(NAV_ENTRIES):
            label = t(f"nav.{category}")
            button = self._nav_buttons[category]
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
        self._search_input.setPlaceholderText(t("library.search.placeholder"))
        self._search_input.setAccessibleName(t("library.search.accessible"))
        self._manage_button.setText(t("library.roots.button"))
        self._detail_empty_title.setText(t("library.detail.prompt_title"))
        self._detail_empty_text.setText(t("library.detail.prompt_text"))
        for _field, key_label in self._detail_key_labels.items():
            key_label.setText(t(str(key_label.property("translation_key"))))
        self._delegate.set_texts(
            category_labels={category: t(f"nav.{category}") for category in FOLDER_CATEGORIES},
            cover_labels={category: t(COVER_KEYS[category]) for category in FOLDER_CATEGORIES},
            status_labels={
                "offline": t("library.status.offline"),
                "missing": t("library.status.missing"),
            },
            folder_label=t("library.kind.folder"),
        )
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        self._reload_items(preserve_selection=True)

    # ------------------------------------------------------------------ scanning
    def _update_scan_button(self) -> None:
        t = self._t
        self._scan_button.setText(
            t("library.scan.scanning") if self._scanning else t("library.scan.button")
        )
        self._scan_button.setEnabled(not self._scanning)
        self._manage_button.setEnabled(not self._scanning)

    def _scan_status_text(self) -> str:
        t = self._t
        if self._scanning:
            return t("library.scan.scanning")
        if self._scan_error is not None:
            return t("library.scan.failed", detail=self._scan_error)
        report = self._last_scan_report
        if report is None:
            return ""
        if not report.roots:
            return t("library.scan.no_roots")
        parts = [t("library.scan.items", count=report.indexed_count)]
        if report.offline_count:
            parts.append(t("library.scan.offline", count=report.offline_count))
        if report.error_count:
            parts.append(t("library.scan.errors", count=report.error_count))
        return t("library.scan.prefix") + " · ".join(parts)

    def _start_scan(self) -> None:
        if self._scanning:
            self._pending_rescan = True
            return
        self._scanning = True
        self._scan_started_once = True
        self._pending_rescan = False
        self._scan_error = None
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        signals = _ScanSignals(self)
        signals.finished.connect(self._on_scan_finished)
        signals.failed.connect(self._on_scan_failed)
        worker = _ScanWorker(self._library, signals)
        self._scan_signals = signals
        self._scan_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_scan_finished(self, report: object) -> None:
        if not isinstance(report, ScanReport):
            self._on_scan_failed("Unexpected scan result")
            return
        self._scanning = False
        self._last_scan_report = report
        self._scan_error = None
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        self._reload_items(preserve_selection=True)
        if self._pending_rescan:
            self._pending_rescan = False
            self._start_scan()

    def _on_scan_failed(self, message: str) -> None:
        self._scanning = False
        self._scan_error = message
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if self._pending_rescan:
            self._pending_rescan = False
            self._start_scan()

    # ------------------------------------------------------------------ catalog display
    def _on_category_clicked(self, category: str) -> None:
        if category not in NAV_ENTRIES:
            return
        self._current_category = category
        self._retranslate_ui()

    def _on_search_changed(self, text: str) -> None:
        del text
        self._reload_items(preserve_selection=False)

    def _reload_items(self, *, preserve_selection: bool = False) -> None:
        t = self._t
        selected_id = self._current_item.id if preserve_selection and self._current_item else None
        if self._current_category == BOOKMARKS:
            items: list[LibraryItem] = []
        else:
            category = None if self._current_category == ALL_VIEW else self._current_category
            items = self._library.list_items(category, self._search_input.text())
        self._current_item = None
        self._model.set_items(items)

        if self._current_category == BOOKMARKS:
            self._results_label.setText("")
        else:
            query = self._search_input.text().strip()
            self._results_label.setText(
                t(
                    "library.results.filtered" if query else "library.results.total",
                    count=len(items),
                )
            )
        if self._current_category == BOOKMARKS:
            self._search_input.setEnabled(False)
        else:
            self._search_input.setEnabled(True)

        if not items:
            self._update_empty_state()
            self._stack.setCurrentWidget(self._empty_state)
            self._show_no_detail()
            return

        self._stack.setCurrentWidget(self._list_view)
        row = 0
        if selected_id is not None:
            for index, item in enumerate(items):
                if item.id == selected_id:
                    row = index
                    break
        target = self._model.index(row, 0)
        self._list_view.setCurrentIndex(target)
        self._on_current_changed(target, None)

    def _update_empty_state(self) -> None:
        t = self._t
        category = self._current_category
        query = self._search_input.text().strip()
        show_roots = True
        if category == BOOKMARKS:
            title_key, description_key = (
                "library.empty.bookmarks_title",
                "library.empty.bookmarks_description",
            )
            show_roots = False
        elif query:
            title_key, description_key = (
                "library.empty.search_title",
                "library.empty.search_description",
            )
            show_roots = False
        elif self._scanning and self._last_scan_report is None:
            title_key, description_key = (
                "library.empty.scanning_title",
                "library.empty.scanning_description",
            )
            show_roots = False
        elif category == ALL_VIEW:
            title_key, description_key = (
                "library.empty.all_title",
                "library.empty.all_description",
            )
        else:
            title_key, description_key = "library.empty.title", "library.empty.description"
        self._empty_title.setText(t(title_key))
        self._empty_description.setText(t(description_key))

        roots_text = ""
        heading_visible = False
        if show_roots:
            roots = [
                root
                for root in self._library.list_roots()
                if category == ALL_VIEW or root.category == category
            ]
            if roots:
                lines: list[str] = []
                for root in roots:
                    path = (
                        str(root.resolved_root)
                        if root.online and root.resolved_root is not None
                        else root.last_known_path
                    )
                    suffix = "" if root.online else f"  ·  {t('library.status.offline')}"
                    if category == ALL_VIEW:
                        lines.append(f"{t(f'nav.{root.category}')}:  {path}{suffix}")
                    else:
                        lines.append(f"{path}{suffix}")
                roots_text = "\n".join(lines)
                self._empty_roots_heading.setText(t("library.roots.configured"))
                heading_visible = True
            else:
                roots_text = t("library.roots.none")
        self._empty_roots_heading.setVisible(heading_visible)
        self._empty_roots.setText(roots_text)
        self._empty_roots.setVisible(bool(roots_text))

    def _show_no_detail(self) -> None:
        self._current_item = None
        self._play_button.hide()
        self._detail_stack.setCurrentIndex(0)

    def _on_current_changed(self, current, previous) -> None:
        del previous
        if current is None or not current.isValid():
            self._show_no_detail()
            return
        item = self._model.item(current.row())
        if item is None:
            self._show_no_detail()
            return
        self._current_item = item
        self._populate_detail(item)

    def _on_selection_changed(self, selected, deselected) -> None:
        del selected, deselected
        if self._selection_sync_pending:
            return
        # Accessibility clients can select an item without changing the current
        # index. Defer the sync so we never re-enter a Windows UI Automation call.
        self._selection_sync_pending = True
        QTimer.singleShot(0, self._sync_current_with_selection)

    def _sync_current_with_selection(self) -> None:
        self._selection_sync_pending = False
        if not hasattr(self, "_list_view"):
            return
        selection_model = self._list_view.selectionModel()
        indexes = selection_model.selectedIndexes()
        if not indexes:
            return
        index = indexes[0]
        if index.isValid() and index != self._list_view.currentIndex():
            self._list_view.setCurrentIndex(index)

    def _populate_detail(self, item: LibraryItem) -> None:
        t = self._t
        self._detail_cover.setText(t(COVER_KEYS[item.category]))
        start, end = CATEGORY_GRADIENTS.get(item.category, FALLBACK_GRADIENT)
        self._detail_cover.setStyleSheet(
            "QLabel#detailCover {"
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {start}, "
            f"stop:1 {end});"
            "border-radius: 12px; color: rgba(255, 255, 255, 232);"
            "font-size: 22px; font-weight: 700;"
            "}"
        )
        self._detail_title.setText(item.title)
        self._detail_status.setText(t(f"library.status.{item.availability}"))
        self._detail_status.setProperty("state", item.availability)
        style = self._detail_status.style()
        style.unpolish(self._detail_status)
        style.polish(self._detail_status)
        self._detail_status.update()

        action = media_action(item.category)
        if action is None:
            self._play_button.hide()
        else:
            self._play_button.show()
            self._play_button.setText(t("action.view" if action == "view" else "action.play"))
            self._play_button.setEnabled(is_item_action_available(item))

        show_activity = item.category in TRACKED_CATEGORIES
        self._detail_field_widgets["activity"].setVisible(show_activity)
        if show_activity:
            stats = self._context.history.stats(item.id)
            last_played = (
                format_local_time(stats.last_played_at)
                if stats.last_played_at
                else t("library.detail.never_played")
            )
            self._detail_values["activity"].setText(
                "\n".join(
                    (
                        t("library.detail.last_played", value=last_played),
                        t(
                            "library.detail.total_played",
                            value=format_clock(stats.total_seconds),
                        ),
                    )
                )
            )
        else:
            self._detail_values["activity"].setText("")

        self._detail_values["category"].setText(t(f"nav.{item.category}"))
        if item.kind == "folder":
            kind_label = t("library.kind.folder")
        else:
            kind_label = t("library.kind.file", ext=item.kind.upper())
        size = format_size(item.size_bytes)
        self._detail_values["meta"].setText(f"{kind_label} · {size}" if size else kind_label)
        self._detail_values["location"].setText(item.full_path)
        self._detail_values["root"].setText(item.root_path)
        self._detail_values["indexed"].setText(format_local_time(item.indexed_at))
        self._detail_stack.setCurrentIndex(1)

    # ------------------------------------------------------------------ media viewing
    def _open_current_media(self) -> None:
        if self._current_item is not None:
            self._open_media_for_item(self._current_item)

    def _on_item_double_clicked(self, index) -> None:
        item = self._model.item(index.row())
        if item is not None:
            self._open_media_for_item(item)

    def _open_media_for_item(self, item: LibraryItem) -> None:
        t = self._t
        action = media_action(item.category)
        if action is None:
            return
        files = discover_media_files(item)
        if not files:
            QMessageBox.information(self, t("player.no_media_title"), t("player.no_media_message"))
            return
        try:
            if action == "view":
                dialog = ImageViewerDialog(self._context, item, files, self)
            else:
                dialog = PlayerDialog(self._context, item, files, self)
        except Exception as exc:
            logger.exception("Could not open media dialog for %s", item.full_path)
            QMessageBox.warning(
                self,
                t("player.no_media_title"),
                t("player.load_error", detail=str(exc)),
            )
            return
        dialog.exec()
        self._reload_items(preserve_selection=True)

    # ------------------------------------------------------------------ folders dialog
    def _open_roots_dialog(self) -> None:
        if self._scanning:
            return
        initial = self._current_category if self._current_category in FOLDER_CATEGORIES else "games"
        dialog = RootsDialog(self._library, self._translator, self, initial_category=initial)
        dialog.exec()
        if dialog.roots_changed:
            self._start_scan()

    # ------------------------------------------------------------------ geometry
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
