"""The bilingual library window: folder scanning, grid, search, and details."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..bookmarks import Bookmark, BookmarkError
from ..games import (
    GameError,
    GameProcessSession,
    LaunchTarget,
    is_game_launch_candidate,
    launch_game_process,
)
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryItem, LibraryService, ScanReport
from ..media_files import (
    TRACKED_CATEGORIES,
    discover_media_files,
    is_item_action_available,
    media_action,
)
from ..metadata import (
    DlsiteMetadataSync,
    DlsiteSyncReport,
    DlsiteSyncTarget,
    EffectiveMetadata,
)
from ..settings import PROXY_MODES, normalize_proxy_url
from ..tagging import TAG_KINDS, ItemTag
from .bookmark_dialog import BookmarkDialog, bookmark_error_text
from .branding import BrandMark, make_app_icon
from .formatting import format_clock, format_local_time, format_size
from .game_history_dialog import GameHistoryDialog
from .image_viewer import ImageViewerDialog
from .library_view import (
    CATEGORY_GRADIENTS,
    CELL_HEIGHT,
    CELL_WIDTH,
    FALLBACK_GRADIENT,
    LibraryCardDelegate,
    LibraryListModel,
)
from .metadata_dialog import MetadataDialog
from .move_dialog import MoveDialog
from .move_history_dialog import MoveHistoryDialog
from .player_dialog import PlayerDialog
from .roots_dialog import RootsDialog
from .settings_dialog import SettingsDialog
from .tag_manager_dialog import TagManagerDialog
from .tag_picker_dialog import TagAssignmentDialog, TagFilterDialog
from .theme import THEMES, set_active_theme, style_for, theme_color
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

ALL_VIEW = "all"
BOOKMARKS = "bookmarks"
NAV_ENTRIES: tuple[str, ...] = (ALL_VIEW, *FOLDER_CATEGORIES, INBOX_CATEGORY, BOOKMARKS)
COVER_KEYS = {category: f"library.cover.{category}" for category in FOLDER_CATEGORIES}


@dataclass(slots=True)
class _ActiveGame:
    item_id: int
    title: str
    started_at: str
    started_monotonic: float
    executable_relative_path: str | None
    process: GameProcessSession

    def elapsed(self) -> float:
        return max(0.0, time.monotonic() - self.started_monotonic)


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


class _MetadataSyncSignals(QObject):
    item_updated = Signal(int)
    item_started = Signal(str)
    progress = Signal(int, int)
    finished = Signal(object)


class _MetadataSyncWorker(QRunnable):
    """Run one user-requested DLsite metadata fetch off the UI thread."""

    def __init__(
        self,
        sync: DlsiteMetadataSync,
        targets: list[DlsiteSyncTarget],
        cancel_event: threading.Event,
        signals: _MetadataSyncSignals,
        *,
        prefer_cache: bool = False,
    ) -> None:
        super().__init__()
        self._sync = sync
        self._targets = targets
        self._cancel_event = cancel_event
        self._signals = signals
        self._prefer_cache = prefer_cache
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            report = self._sync.sync(
                self._targets,
                force=True,
                prefer_cache=self._prefer_cache,
                cancel_event=self._cancel_event,
                on_updated=self._signals.item_updated.emit,
                on_progress=self._signals.progress.emit,
                on_started=lambda target: self._signals.item_started.emit(target.rj_code),
            )
        except Exception as exc:  # pragma: no cover - defensive UI guard
            logger.exception("Unexpected DLsite metadata sync failure")
            report = DlsiteSyncReport(
                total=len(self._targets),
                stop_reason=f"error: {type(exc).__name__}: {exc}",
            )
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
        self._games = context.games
        self._metadata = context.metadata
        self._inbox = context.inbox
        self._mover = context.mover
        self._tags = context.tags
        self._bookmarks = context.bookmarks

        self._current_category = ALL_VIEW
        self._current_item: LibraryItem | None = None
        self._scanning = False
        self._scan_started_once = False
        self._pending_rescan = False
        self._scan_error: str | None = None
        self._last_scan_report: ScanReport | None = None
        self._scan_signals: _ScanSignals | None = None
        self._scan_worker: _ScanWorker | None = None
        self._dlsite_sync: DlsiteMetadataSync | None = getattr(context, "dlsite_sync", None)
        self._metadata_sync_active = False
        self._metadata_sync_worker: _MetadataSyncWorker | None = None
        self._metadata_sync_signals: _MetadataSyncSignals | None = None
        self._metadata_sync_cancel: threading.Event | None = None
        self._metadata_sync_total = 0
        self._metadata_sync_done = 0
        self._metadata_sync_updated = 0
        self._metadata_sync_failed = 0
        self._metadata_sync_stop_reason: str | None = None
        self._metadata_sync_summary_visible = False
        self._metadata_current_rj = ""
        self._nav_buttons: dict[str, QPushButton] = {}
        self._detail_key_labels: dict[str, QLabel] = {}
        self._detail_values: dict[str, QLabel] = {}
        self._detail_field_widgets: dict[str, QWidget] = {}
        self._detail_field_layouts: dict[str, QVBoxLayout] = {}
        self._selection_sync_pending = False
        self._selected_tag_ids: list[int] = []
        self._tag_match_mode = "any"
        self._bookmark_map: dict[int, Bookmark] = {}
        self._favorites_only = False
        self._sort_key = "default"
        self._active_games: dict[int, _ActiveGame] = {}
        self._model = LibraryListModel(self)
        self._delegate = LibraryCardDelegate(self)

        self.setWindowIcon(make_app_icon())
        set_active_theme(self._settings.theme)
        self.setStyleSheet(style_for("app"))
        self.setMinimumSize(1120, 800)
        self.resize(1380, 860)
        self._build_ui()
        self._game_timer = QTimer(self)
        self._game_timer.setInterval(500)
        self._game_timer.timeout.connect(self._poll_games)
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
        layout.addSpacing(10)

        self._settings_button = QPushButton(sidebar)
        self._settings_button.setObjectName("settingsSidebarButton")
        self._settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_button.clicked.connect(self._open_settings)
        layout.addWidget(self._settings_button)
        layout.addSpacing(6)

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
        self._move_history_button = QPushButton(content)
        self._move_history_button.setObjectName("secondaryButton")
        self._move_history_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._move_history_button.clicked.connect(self._open_move_history)
        self._move_history_button.hide()
        toolbar.addWidget(self._move_history_button)
        self._fetch_new_metadata_button = QPushButton(content)
        self._fetch_new_metadata_button.setObjectName("secondaryButton")
        self._fetch_new_metadata_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fetch_new_metadata_button.clicked.connect(self._fetch_new_metadata)
        self._fetch_new_metadata_button.hide()
        toolbar.addWidget(self._fetch_new_metadata_button)
        self._fetch_all_metadata_button = QPushButton(content)
        self._fetch_all_metadata_button.setObjectName("secondaryButton")
        self._fetch_all_metadata_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fetch_all_metadata_button.clicked.connect(self._fetch_all_metadata)
        self._fetch_all_metadata_button.hide()
        toolbar.addWidget(self._fetch_all_metadata_button)
        self._scan_button = QPushButton(content)
        self._scan_button.setObjectName("primaryButton")
        self._scan_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_button.clicked.connect(self._start_scan)
        toolbar.addWidget(self._scan_button)
        layout.addLayout(toolbar)
        layout.addSpacing(9)
        self._library_controls = self._build_view_controls(content)
        layout.addWidget(self._library_controls)
        layout.addSpacing(11)

        info_row = QHBoxLayout()
        info_row.setSpacing(12)
        self._results_label = QLabel(content)
        self._results_label.setObjectName("resultsLabel")
        self._game_status_label = QLabel(content)
        self._game_status_label.setObjectName("gameStatus")
        self._game_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._game_status_label.hide()
        self._scan_status_label = QLabel(content)
        self._scan_status_label.setObjectName("scanStatus")
        self._scan_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        info_row.addWidget(self._results_label)
        info_row.addStretch(1)
        info_row.addWidget(self._game_status_label)
        info_row.addWidget(self._scan_status_label)
        layout.addLayout(info_row)
        layout.addSpacing(10)
        self._metadata_progress_panel = QFrame(content)
        self._metadata_progress_panel.setObjectName("metadataProgressPanel")
        self._metadata_progress_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        progress_layout = QHBoxLayout(self._metadata_progress_panel)
        progress_layout.setContentsMargins(12, 8, 12, 8)
        progress_layout.setSpacing(12)
        self._metadata_progress_label = QLabel(self._metadata_progress_panel)
        self._metadata_progress_label.setObjectName("metadataProgressLabel")
        progress_layout.addWidget(self._metadata_progress_label, 1)
        self._metadata_progress = QProgressBar(self._metadata_progress_panel)
        self._metadata_progress.setObjectName("metadataProgress")
        self._metadata_progress.setTextVisible(False)
        self._metadata_progress.setFixedHeight(8)
        self._metadata_progress.setMinimumWidth(180)
        self._metadata_progress.setRange(0, 1)
        self._metadata_progress.setValue(0)
        progress_layout.addWidget(self._metadata_progress)
        self._metadata_progress_panel.hide()
        layout.addWidget(self._metadata_progress_panel)
        layout.addSpacing(10)
        self._active_tag_filter_bar = self._build_tag_filter_bar(content)
        layout.addWidget(self._active_tag_filter_bar)
        layout.addSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(18)
        body.addLayout(self._build_library_stack(content), 1)
        body.addWidget(self._build_detail_panel(content))
        layout.addLayout(body, 1)
        return content

    def _build_view_controls(self, parent: QWidget) -> QWidget:
        controls = QWidget(parent)
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        def add_button(text: str, handler, object_name: str = "secondaryButton") -> QPushButton:
            button = QPushButton(text, controls)
            button.setObjectName(object_name)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.clicked.connect(handler)
            row.addWidget(button)
            return button

        self._tag_filter_button = add_button("", self._open_tag_filter_dialog)
        self._bulk_tags_button = add_button("", self._open_bulk_tags_dialog)
        self._tag_manager_button = add_button("", self._open_tag_manager)
        self._new_bookmark_button = add_button("", self._open_new_bookmark_dialog)
        self._delete_bookmark_button = add_button("", self._delete_selected_bookmarks)
        row.addStretch(1)
        self._favorites_only_button = QPushButton(controls)
        self._favorites_only_button.setObjectName("secondaryButton")
        self._favorites_only_button.setCheckable(True)
        self._favorites_only_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._favorites_only_button.clicked.connect(self._on_favorites_only_toggled)
        row.addWidget(self._favorites_only_button)
        self._sort_label = QLabel(controls)
        self._sort_label.setObjectName("sortLabel")
        row.addWidget(self._sort_label)
        self._sort_combo = LanguageComboBox(controls)
        self._sort_combo.setObjectName("categoryCombo")
        self._sort_combo.setMinimumWidth(148)
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        row.addWidget(self._sort_combo)
        controls.hide()
        return controls

    def _build_tag_filter_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("tagFilterBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(12, 7, 8, 7)
        bar_layout.setSpacing(8)
        self._tag_filter_summary_label = QLabel(bar)
        self._tag_filter_summary_label.setObjectName("tagFilterSummary")
        self._tag_filter_summary_label.setWordWrap(False)
        bar_layout.addWidget(self._tag_filter_summary_label, 1)
        self._tag_filter_change_button = QPushButton(bar)
        self._tag_filter_change_button.setObjectName("miniButton")
        self._tag_filter_change_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tag_filter_change_button.clicked.connect(self._open_tag_filter_dialog)
        bar_layout.addWidget(self._tag_filter_change_button)
        self._tag_filter_clear_button = QPushButton(bar)
        self._tag_filter_clear_button.setObjectName("miniButton")
        self._tag_filter_clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tag_filter_clear_button.clicked.connect(self._clear_tag_filter)
        bar_layout.addWidget(self._tag_filter_clear_button)
        bar.hide()
        return bar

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
        self._list_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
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

        detail_scroll = QScrollArea(self._detail_stack)
        detail_scroll.setObjectName("detailScroll")
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail_page = QWidget()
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
        self._bookmark_edit_button = QPushButton(detail_page)
        self._bookmark_edit_button.setObjectName("miniButton")
        self._bookmark_edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bookmark_edit_button.clicked.connect(self._open_bookmark_edit_dialog)
        badge_row.addWidget(self._bookmark_edit_button)
        self._item_tags_button = QPushButton(detail_page)
        self._item_tags_button.setObjectName("miniButton")
        self._item_tags_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._item_tags_button.clicked.connect(self._open_item_tags_dialog)
        badge_row.addWidget(self._item_tags_button)
        self._metadata_button = QPushButton(detail_page)
        self._metadata_button.setObjectName("miniButton")
        self._metadata_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._metadata_button.clicked.connect(self._open_metadata_dialog)
        badge_row.addWidget(self._metadata_button)
        self._refetch_metadata_button = QPushButton(detail_page)
        self._refetch_metadata_button.setObjectName("miniButton")
        self._refetch_metadata_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refetch_metadata_button.clicked.connect(self._refetch_current_metadata)
        self._refetch_metadata_button.hide()
        badge_row.addWidget(self._refetch_metadata_button)
        detail_layout.addLayout(badge_row)
        detail_layout.addSpacing(7)
        favorite_row = QHBoxLayout()
        self._favorite_button = QPushButton(detail_page)
        self._favorite_button.setObjectName("favoriteButton")
        self._favorite_button.setCheckable(True)
        self._favorite_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._favorite_button.clicked.connect(self._toggle_favorite)
        favorite_row.addWidget(self._favorite_button)
        favorite_row.addStretch(1)
        detail_layout.addLayout(favorite_row)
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
            ("description", "bookmark.description"),
            ("root", "library.detail.root"),
            ("indexed", "library.detail.indexed"),
            ("metadata", "metadata.summary.key"),
            ("tags", "library.detail.tags"),
            ("activity", "library.detail.activity"),
            ("executable", "game.executable.key"),
            ("game_activity", "game.activity.key"),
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
            self._detail_field_layouts[field] = field_layout
            self._detail_key_labels[field] = key_label
            self._detail_values[field] = value_label
            if index < len(specs) - 1:
                detail_layout.addSpacing(7)
        self._detail_field_widgets["activity"].hide()
        self._detail_field_widgets["metadata"].hide()
        self._detail_field_widgets["tags"].hide()
        self._detail_field_widgets["description"].hide()
        self._detail_field_widgets["executable"].hide()
        self._detail_field_widgets["game_activity"].hide()
        self._choose_exe_button = QPushButton(self._detail_field_widgets["executable"])
        self._choose_exe_button.setObjectName("miniButton")
        self._choose_exe_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._choose_exe_button.clicked.connect(self._choose_game_executable_clicked)
        self._game_history_button = QPushButton(self._detail_field_widgets["game_activity"])
        self._game_history_button.setObjectName("miniButton")
        self._game_history_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._game_history_button.clicked.connect(self._open_game_history)
        for field, button in (
            ("executable", self._choose_exe_button),
            ("game_activity", self._game_history_button),
        ):
            field_layout = self._detail_field_layouts[field]
            key_label = self._detail_key_labels[field]
            value_label = self._detail_values[field]
            field_layout.removeWidget(key_label)
            field_layout.removeWidget(value_label)
            field_layout.addWidget(key_label)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            row.addWidget(value_label, 1)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
            field_layout.addLayout(row)
        detail_layout.addStretch(1)
        detail_scroll.setWidget(detail_page)
        self._detail_stack.addWidget(detail_scroll)
        self._detail_stack.setCurrentIndex(0)
        return panel

    # ------------------------------------------------------------------ settings
    def _open_settings(self) -> None:
        dialog = SettingsDialog(self._context, self)
        dialog.exec()

    def set_language(self, language: str) -> bool:
        """Persist and apply a language; return False if saving failed."""
        if language not in self._translator.available_languages:
            raise ValueError(f"Unsupported language: {language}")
        if language == self._translator.language:
            return True
        candidate = replace(self._settings, language=language)
        try:
            self._settings_store.save(candidate)
        except OSError:
            logger.exception("Could not save language setting")
            QMessageBox.warning(
                self,
                self._translator.tr("error.title"),
                self._translator.tr("error.save_settings"),
            )
            return False
        self._settings = candidate
        self._context.settings = candidate
        self._translator.set_language(language)
        logger.info("Interface language changed to %s", language)
        return True

    def set_theme(self, theme: str) -> bool:
        """Persist and apply an appearance mode; return False if saving failed."""
        if theme not in THEMES:
            raise ValueError(f"Unsupported theme: {theme}")
        if theme == self._settings.theme:
            self._apply_theme(theme)
            return True
        candidate = replace(self._settings, theme=theme)
        try:
            self._settings_store.save(candidate)
        except OSError:
            logger.exception("Could not save theme setting")
            QMessageBox.warning(
                self,
                self._translator.tr("error.title"),
                self._translator.tr("error.save_theme"),
            )
            return False
        self._settings = candidate
        self._context.settings = candidate
        self._apply_theme(theme)
        logger.info("Interface theme changed to %s", theme)
        return True

    def _apply_theme(self, theme: str) -> None:
        set_active_theme(theme)
        self.setStyleSheet(style_for("app"))
        if hasattr(self, "_list_view"):
            self._list_view.viewport().update()
        if self._current_item is not None:
            self._populate_detail(self._current_item)

    def set_network_settings(self, proxy_mode: str, proxy_url: str = "") -> bool:
        """Persist metadata proxy settings and apply them to the live client."""
        if proxy_mode not in PROXY_MODES:
            raise ValueError(f"Unsupported proxy mode: {proxy_mode}")
        raw_url = proxy_url.strip()
        if proxy_mode == "custom":
            normalized_url = normalize_proxy_url(raw_url)
        else:
            normalized_url = normalize_proxy_url(raw_url) if raw_url else ""
        candidate = replace(self._settings, proxy_mode=proxy_mode, proxy_url=normalized_url)
        if candidate != self._settings:
            try:
                self._settings_store.save(candidate)
            except (OSError, ValueError):
                logger.exception("Could not save metadata network settings")
                QMessageBox.warning(
                    self,
                    self._translator.tr("error.title"),
                    self._translator.tr("error.save_network"),
                )
                return False
            self._settings = candidate
            self._context.settings = candidate
        sync = self._dlsite_sync
        if sync is not None:
            try:
                sync.set_network(proxy_mode, normalized_url)
            except Exception:
                logger.exception("Could not apply metadata network settings")
                return False
        logger.info("Metadata network settings changed: proxy_mode=%s", proxy_mode)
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
        self._sidebar_stage.setText(t("sidebar.stage", version=__version__))
        self._eyebrow.setText(t("stage.badge", version=__version__))
        self._page_title.setText(t(f"nav.{self._current_category}"))
        self._settings_button.setText(t("settings.open_button"))
        self._settings_button.setAccessibleName(t("settings.open_button"))
        self._search_input.setPlaceholderText(t("library.search.placeholder"))
        self._search_input.setAccessibleName(t("library.search.accessible"))
        self._manage_button.setText(t("library.roots.button"))
        self._move_history_button.setText(t("inbox.history.button"))
        self._move_history_button.setVisible(self._current_category == INBOX_CATEGORY)
        self._tag_manager_button.setText(t("tag.manage.button"))
        self._bulk_tags_button.setToolTip(t("tag.bulk.tooltip"))
        self._new_bookmark_button.setText(t("bookmark.button.new"))
        self._delete_bookmark_button.setText(t("bookmark.button.delete"))
        self._favorites_only_button.setText(t("favorite.filter.button"))
        self._favorites_only_button.setToolTip(t("favorite.filter.tooltip"))
        self._sort_label.setText(t("sort.label"))
        self._sort_combo.setAccessibleName(t("sort.label"))
        self._bookmark_edit_button.setText(t("bookmark.button.edit"))
        self._tag_filter_change_button.setText(t("tag.filter.change_button"))
        self._tag_filter_clear_button.setText(t("tag.filter.clear_button"))
        self._item_tags_button.setText(t("tag.assign.button"))
        self._detail_empty_title.setText(t("library.detail.prompt_title"))
        self._detail_empty_text.setText(t("library.detail.prompt_text"))
        self._metadata_button.setText(t("metadata.button"))
        for _field, key_label in self._detail_key_labels.items():
            key_label.setText(t(str(key_label.property("translation_key"))))
        self._delegate.set_texts(
            category_labels={
                category: t(f"nav.{category}")
                for category in (*FOLDER_CATEGORIES, INBOX_CATEGORY, BOOKMARKS)
            },
            cover_labels={
                **{category: t(COVER_KEYS[category]) for category in FOLDER_CATEGORIES},
                INBOX_CATEGORY: t("inbox.cover"),
                BOOKMARKS: t("bookmark.cover"),
            },
            status_labels={
                "offline": t("library.status.offline"),
                "missing": t("library.status.missing"),
            },
            folder_label=t("library.kind.folder"),
        )
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        self._update_game_status_label()
        self._update_tag_filter_ui()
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
        if self._metadata_sync_active:
            parts.append(
                t(
                    "library.scan.metadata_progress",
                    done=self._metadata_sync_done,
                    total=self._metadata_sync_total,
                )
            )
        elif self._metadata_sync_summary_visible:
            summary_key = (
                "library.scan.metadata_stopped"
                if self._metadata_sync_stop_reason in {"rate_limited", "blocked"}
                else "library.scan.metadata_done"
            )
            parts.append(
                t(
                    summary_key,
                    updated=self._metadata_sync_updated,
                    failed=self._metadata_sync_failed,
                )
            )
        return t("library.scan.prefix") + " · ".join(parts)

    def _start_scan(self) -> None:
        if self._scanning:
            self._pending_rescan = True
            return
        self._scanning = True
        self._scan_started_once = True
        self._pending_rescan = False
        self._scan_error = None
        if not self._metadata_sync_active:
            self._metadata_sync_summary_visible = False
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
        self._update_metadata_action_buttons()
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

    # ------------------------------------------------------------------ DLsite metadata actions
    def _update_metadata_action_buttons(self) -> None:
        if not hasattr(self, "_fetch_new_metadata_button"):
            return
        sync = self._dlsite_sync
        if sync is None or not self._is_library_view():
            self._fetch_new_metadata_button.hide()
            self._fetch_all_metadata_button.hide()
            self._update_refetch_button()
            return
        try:
            new_count = len(sync.new_media_targets())
            all_count = len(sync.full_targets())
        except Exception:
            logger.exception("Could not count DLsite metadata targets")
            new_count = all_count = 0
        t = self._t
        self._fetch_new_metadata_button.setText(t("metadata.fetch.new_button", count=new_count))
        self._fetch_new_metadata_button.setToolTip(t("metadata.fetch.new_tooltip"))
        self._fetch_new_metadata_button.setEnabled(not self._metadata_sync_active and new_count > 0)
        self._fetch_all_metadata_button.setText(t("metadata.fetch.all_button", count=all_count))
        self._fetch_all_metadata_button.setToolTip(t("metadata.fetch.all_tooltip"))
        self._fetch_all_metadata_button.setEnabled(not self._metadata_sync_active and all_count > 0)
        self._fetch_new_metadata_button.show()
        self._fetch_all_metadata_button.show()
        self._update_refetch_button()

    def _update_refetch_button(self) -> None:
        if not hasattr(self, "_refetch_metadata_button"):
            return
        item = self._current_item
        sync = self._dlsite_sync
        eligible = False
        if item is not None and sync is not None and self._is_library_view():
            try:
                eligible = sync.target_for_item(item.id) is not None
            except Exception:
                logger.exception("Could not check DLsite refetch eligibility")
        self._refetch_metadata_button.setVisible(eligible)
        self._refetch_metadata_button.setEnabled(eligible and not self._metadata_sync_active)
        if eligible:
            self._refetch_metadata_button.setText(self._t("metadata.refetch.button"))
            self._refetch_metadata_button.setToolTip(self._t("metadata.refetch.tooltip"))

    def _fetch_new_metadata(self) -> None:
        sync = self._dlsite_sync
        if sync is None or self._metadata_sync_active:
            return
        try:
            targets = sync.new_media_targets()
        except Exception:
            logger.exception("Could not determine new-media DLsite targets")
            return
        if targets:
            self._start_metadata_sync(targets, prefer_cache=True)

    def _fetch_all_metadata(self) -> None:
        sync = self._dlsite_sync
        if sync is None or self._metadata_sync_active:
            return
        try:
            targets = sync.full_targets()
        except Exception:
            logger.exception("Could not determine full DLsite metadata targets")
            return
        if not targets:
            return
        answer = QMessageBox.question(
            self,
            self._t("metadata.fetch.all_confirm_title"),
            self._t("metadata.fetch.all_confirm", count=len(targets)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_metadata_sync(targets)

    def _refetch_current_metadata(self) -> None:
        sync = self._dlsite_sync
        item = self._current_item
        if sync is None or item is None or self._metadata_sync_active:
            return
        try:
            target = sync.target_for_item(item.id)
        except Exception:
            logger.exception("Could not prepare DLsite refetch")
            return
        if target is not None:
            self._start_metadata_sync([target])

    def _start_metadata_sync(
        self, targets: list[DlsiteSyncTarget], *, prefer_cache: bool = False
    ) -> None:
        sync = self._dlsite_sync
        if sync is None or not targets or self._metadata_sync_active:
            return
        self._metadata_sync_active = True
        self._metadata_sync_cancel = threading.Event()
        self._metadata_sync_total = len(targets)
        self._metadata_sync_done = 0
        self._metadata_sync_updated = 0
        self._metadata_sync_failed = 0
        self._metadata_sync_stop_reason = None
        self._metadata_sync_summary_visible = False
        self._metadata_current_rj = ""
        signals = _MetadataSyncSignals(self)
        signals.item_updated.connect(self._on_metadata_item_updated)
        signals.item_started.connect(self._on_metadata_item_started)
        signals.progress.connect(self._on_metadata_sync_progress)
        signals.finished.connect(self._on_metadata_sync_finished)
        worker = _MetadataSyncWorker(
            sync,
            targets,
            self._metadata_sync_cancel,
            signals,
            prefer_cache=prefer_cache,
        )
        self._metadata_sync_signals = signals
        self._metadata_sync_worker = worker
        self._metadata_progress.setRange(0, len(targets))
        self._metadata_progress.setValue(0)
        self._update_metadata_progress_label()
        self._metadata_progress_panel.show()
        self._update_metadata_action_buttons()
        self._scan_status_label.setText(self._scan_status_text())
        QThreadPool.globalInstance().start(worker)

    def _update_metadata_progress_label(self) -> None:
        if not hasattr(self, "_metadata_progress_label"):
            return
        if self._metadata_current_rj:
            text = self._t(
                "metadata.fetch.progress_label",
                rj=self._metadata_current_rj,
                done=self._metadata_sync_done,
                total=self._metadata_sync_total,
            )
        else:
            text = self._t(
                "metadata.fetch.progress_start",
                total=self._metadata_sync_total,
            )
        self._metadata_progress_label.setText(text)

    def _on_metadata_item_started(self, rj_code: str) -> None:
        self._metadata_current_rj = rj_code
        self._update_metadata_progress_label()

    def _on_metadata_item_updated(self, item_id: int) -> None:
        logger.info("DLsite metadata updated; refreshing item %s", item_id)
        if self._metadata_sync_active:
            self._metadata_sync_updated += 1
        self._reload_items(preserve_selection=True)

    def _on_metadata_sync_progress(self, done: int, total: int) -> None:
        if not self._metadata_sync_active:
            return
        self._metadata_sync_done = done
        self._metadata_sync_total = total
        self._metadata_progress.setRange(0, total)
        self._metadata_progress.setValue(done)
        self._update_metadata_progress_label()
        self._scan_status_label.setText(self._scan_status_text())

    def _on_metadata_sync_finished(self, report: object) -> None:
        self._metadata_sync_active = False
        self._metadata_sync_worker = None
        self._metadata_sync_signals = None
        self._metadata_sync_cancel = None
        self._metadata_current_rj = ""
        self._metadata_sync_done = self._metadata_sync_total
        self._metadata_progress_panel.hide()
        if isinstance(report, DlsiteSyncReport):
            self._metadata_sync_updated = len(report.updated)
            self._metadata_sync_failed = len(report.failed)
            self._metadata_sync_stop_reason = report.stop_reason
            for failure in report.failed:
                logger.warning(
                    "DLsite metadata failed: item=%s code=%s message=%s",
                    failure.item_id,
                    failure.code,
                    failure.message,
                )
            self._metadata_sync_summary_visible = bool(
                report.updated or report.failed or report.stop_reason
            )
            if report.updated:
                self._reload_items(preserve_selection=True)
        else:
            logger.warning("Unexpected DLsite metadata sync result: %r", report)
            self._metadata_sync_stop_reason = "error"
            self._metadata_sync_summary_visible = True
        self._update_metadata_action_buttons()
        self._scan_status_label.setText(self._scan_status_text())

    def _cancel_metadata_sync(self) -> None:
        if self._metadata_sync_cancel is not None:
            self._metadata_sync_cancel.set()

    # ------------------------------------------------------------------ catalog display
    def _on_category_clicked(self, category: str) -> None:
        if category not in NAV_ENTRIES:
            return
        self._current_category = category
        self._retranslate_ui()

    def _on_search_changed(self, text: str) -> None:
        del text
        self._reload_items(preserve_selection=False)

    # ------------------------------------------------------------------ tags & filters
    def _is_library_view(self) -> bool:
        return self._current_category not in (BOOKMARKS, INBOX_CATEGORY)

    def _is_filter_view(self) -> bool:
        return self._current_category != INBOX_CATEGORY

    def _selected_items(self) -> list[LibraryItem]:
        if not hasattr(self, "_list_view"):
            return []
        items: list[LibraryItem] = []
        seen: set[int] = set()
        for index in self._list_view.selectionModel().selectedIndexes():
            item = self._model.item(index.row())
            if item is not None and item.id not in seen:
                seen.add(item.id)
                items.append(item)
        return items

    def _update_bulk_tags_button(self) -> None:
        if not hasattr(self, "_bulk_tags_button"):
            return
        count = len(self._selected_items()) if self._is_library_view() else 0
        self._bulk_tags_button.setText(
            self._t("tag.bulk.button_active", count=count) if count else self._t("tag.bulk.button")
        )
        self._bulk_tags_button.setEnabled(self._is_library_view() and count > 0)
        if hasattr(self, "_delete_bookmark_button"):
            self._delete_bookmark_button.setEnabled(
                self._current_category == BOOKMARKS and bool(self._selected_items())
            )

    def _update_tag_filter_ui(self) -> None:
        t = self._t
        tags = self._tags.list_tags()
        valid = {tag.id: tag for tag in tags}
        self._selected_tag_ids = [tag_id for tag_id in self._selected_tag_ids if tag_id in valid]
        library_view = self._is_library_view()
        bookmark_view = self._current_category == BOOKMARKS
        filter_view = self._is_filter_view()
        self._library_controls.setVisible(filter_view)
        self._tag_filter_button.setVisible(filter_view)
        self._bulk_tags_button.setVisible(library_view)
        self._tag_manager_button.setVisible(library_view)
        self._new_bookmark_button.setVisible(bookmark_view)
        self._delete_bookmark_button.setVisible(bookmark_view)
        self._favorites_only_button.setVisible(filter_view)
        self._favorites_only_button.setChecked(self._favorites_only)
        self._sort_label.setVisible(filter_view)
        self._sort_combo.setVisible(filter_view)
        active = filter_view and bool(self._selected_tag_ids)
        self._active_tag_filter_bar.setVisible(active)
        count = len(self._selected_tag_ids) if filter_view else 0
        self._tag_filter_button.setText(
            t("tag.filter.button_active", count=count) if count else t("tag.filter.button")
        )
        if active:
            summary = t(
                "tag.filter.active_summary",
                mode=t(f"tag.filter.match_{self._tag_match_mode}"),
                tags=", ".join(valid[tag_id].name for tag_id in self._selected_tag_ids),
            )
            self._tag_filter_summary_label.setText(summary)
            self._tag_filter_summary_label.setToolTip(summary)
        options = (
            ("default", "title", "recent", "modified", "favorite_first")
            if bookmark_view
            else ("default", "title", "recent", "modified", "size", "favorite_first")
        )
        if self._sort_key not in options:
            self._sort_key = "default"
        self._sort_combo.blockSignals(True)
        self._sort_combo.clear()
        for key in options:
            self._sort_combo.addItem(t(f"sort.{key}"), key)
        index = self._sort_combo.findData(self._sort_key)
        self._sort_combo.setCurrentIndex(index if index >= 0 else 0)
        self._sort_combo.blockSignals(False)
        self._update_bulk_tags_button()
        self._update_metadata_action_buttons()

    def _on_favorites_only_toggled(self, checked: bool) -> None:
        self._favorites_only = bool(checked)
        self._reload_items(preserve_selection=True)

    def _on_sort_changed(self, *_args) -> None:
        key = self._sort_combo.currentData()
        if isinstance(key, str) and key != self._sort_key:
            self._sort_key = key
            self._reload_items(preserve_selection=True)

    def _bookmark_sort_key(self) -> str:
        return (
            self._sort_key
            if self._sort_key
            in (
                "default",
                "title",
                "recent",
                "modified",
                "favorite_first",
            )
            else "default"
        )

    def _clear_tag_filter(self) -> None:
        if not self._selected_tag_ids:
            return
        self._selected_tag_ids = []
        self._after_tag_change()

    def _after_tag_change(self) -> None:
        self._update_tag_filter_ui()
        self._reload_items(preserve_selection=True)

    def _open_tag_manager(self) -> None:
        dialog = TagManagerDialog(self._context, self)
        dialog.exec()
        self._after_tag_change()

    def _open_tag_filter_dialog(self) -> None:
        dialog = TagFilterDialog(
            self._context,
            selected_ids=self._selected_tag_ids,
            match_mode=self._tag_match_mode,
            parent=self,
        )
        if dialog.exec():
            self._selected_tag_ids = list(dialog.selected_tag_ids)
            self._tag_match_mode = dialog.match_mode
            self._after_tag_change()

    def _open_bulk_tags_dialog(self) -> None:
        if not self._is_library_view():
            return
        items = self._selected_items()
        if not items:
            return
        dialog = TagAssignmentDialog(self._context, items, self)
        if dialog.exec():
            self._after_tag_change()

    def _open_item_tags_dialog(self) -> None:
        if self._current_item is None or not self._is_library_view():
            return
        dialog = TagAssignmentDialog(self._context, [self._current_item], self)
        if dialog.exec():
            self._after_tag_change()

    # ------------------------------------------------------------------ bookmarks & favorites
    def _bookmark_to_item(self, bookmark: Bookmark) -> LibraryItem:
        icon = self._bookmarks.icon_path(bookmark.icon_filename)
        return LibraryItem(
            id=-bookmark.id,
            root_id=0,
            category=BOOKMARKS,
            relative_path=str(bookmark.id),
            name=bookmark.title,
            title=bookmark.title,
            kind="bookmark",
            size_bytes=None,
            modified_ns=None,
            indexed_at=bookmark.created_at,
            is_missing=False,
            availability="available",
            root_path="",
            full_path=bookmark.url,
            is_favorite=bookmark.favorite,
            icon_path=str(icon) if icon is not None and icon.is_file() else None,
        )

    def _open_bookmark_item(self, item: LibraryItem) -> None:
        bookmark = self._bookmark_map.get(item.id)
        if bookmark is not None:
            QDesktopServices.openUrl(QUrl(bookmark.url))

    def _open_new_bookmark_dialog(self) -> None:
        dialog = BookmarkDialog(self._context, None, self)
        if dialog.exec() and dialog.saved_bookmark is not None:
            self._reload_items(preserve_selection=False)

    def _open_bookmark_edit_dialog(self) -> None:
        if self._current_item is None:
            return
        bookmark = self._bookmark_map.get(self._current_item.id)
        if bookmark is None:
            return
        dialog = BookmarkDialog(self._context, bookmark, self)
        if dialog.exec() and dialog.saved_bookmark is not None:
            self._reload_items(preserve_selection=True)

    def _delete_selected_bookmarks(self) -> None:
        if self._current_category != BOOKMARKS:
            return
        bookmarks = [
            self._bookmark_map[item.id]
            for item in self._selected_items()
            if item.id in self._bookmark_map
        ]
        if not bookmarks:
            return
        answer = QMessageBox.question(
            self,
            self._t("bookmark.delete_confirm_title"),
            self._t("bookmark.delete_confirm", count=len(bookmarks)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            for bookmark in bookmarks:
                self._bookmarks.delete_bookmark(bookmark.id)
        except BookmarkError as exc:
            QMessageBox.warning(
                self,
                self._t("bookmark.delete_confirm_title"),
                bookmark_error_text(self._context, exc),
            )
        self._reload_items(preserve_selection=False)

    def _toggle_favorite(self) -> None:
        item = self._current_item
        if item is None or self._current_category == INBOX_CATEGORY:
            return
        try:
            if self._current_category == BOOKMARKS:
                bookmark = self._bookmark_map.get(item.id)
                if bookmark is None:
                    return
                self._bookmarks.set_favorite(bookmark.id, not bookmark.favorite)
            else:
                self._library.set_favorite(item.id, not item.is_favorite)
        except BookmarkError as exc:
            QMessageBox.warning(
                self,
                self._t("app.name"),
                bookmark_error_text(self._context, exc),
            )
            return
        except LibraryError as exc:
            QMessageBox.warning(self, self._t("app.name"), str(exc))
            return
        self._reload_items(preserve_selection=True)

    def _reload_items(self, *, preserve_selection: bool = False) -> None:
        t = self._t
        selected_id = self._current_item.id if preserve_selection and self._current_item else None
        filter_view = self._is_filter_view()
        tag_ids = self._selected_tag_ids if filter_view else []
        query_text = self._search_input.text()
        if self._current_category == INBOX_CATEGORY:
            items = self._inbox.library_items(query_text)
            self._bookmark_map = {}
        elif self._current_category == BOOKMARKS:
            bookmarks = self._bookmarks.list_bookmarks(
                query_text,
                tag_ids=tag_ids,
                tag_match=self._tag_match_mode,
                favorites_only=self._favorites_only,
                sort=self._bookmark_sort_key(),
            )
            self._bookmark_map = {-bookmark.id: bookmark for bookmark in bookmarks}
            items = [self._bookmark_to_item(bookmark) for bookmark in bookmarks]
        else:
            category = None if self._current_category == ALL_VIEW else self._current_category
            items = self._library.list_items(
                category,
                query_text,
                tag_ids=tag_ids,
                tag_match=self._tag_match_mode,
                favorites_only=self._favorites_only,
                sort=self._sort_key,
            )
            self._bookmark_map = {}
        self._current_item = None
        self._model.set_items(items)

        query = query_text.strip()
        has_tag_filter = filter_view and bool(tag_ids)
        favorites_active = filter_view and self._favorites_only
        self._results_label.setText(
            t(
                "library.results.filtered"
                if query or has_tag_filter or favorites_active
                else "library.results.total",
                count=len(items),
            )
        )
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
        self._update_bulk_tags_button()

    def _update_empty_state(self) -> None:
        t = self._t
        category = self._current_category
        query = self._search_input.text().strip()
        filter_view = self._is_filter_view()
        tag_filter_active = filter_view and bool(self._selected_tag_ids)
        favorites_active = filter_view and self._favorites_only
        show_roots = True
        description_kwargs: dict[str, object] = {}
        if tag_filter_active:
            title_key, description_key = (
                "library.empty.tag_filter_title",
                "library.empty.tag_filter_description",
            )
            show_roots = False
        elif query:
            title_key, description_key = (
                "library.empty.search_title",
                "library.empty.search_description",
            )
            show_roots = False
        elif favorites_active:
            title_key, description_key = (
                "library.empty.favorite_title",
                "library.empty.favorite_description",
            )
            show_roots = False
        elif self._scanning and self._last_scan_report is None:
            title_key, description_key = (
                "library.empty.scanning_title",
                "library.empty.scanning_description",
            )
            show_roots = False
        elif category == INBOX_CATEGORY:
            title_key, description_key = (
                "library.empty.inbox_title",
                "library.empty.inbox_description",
            )
            description_kwargs = {"path": str(self._inbox.directory)}
            show_roots = False
        elif category == BOOKMARKS:
            title_key, description_key = (
                "library.empty.bookmarks_title",
                "library.empty.bookmarks_description",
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
        self._empty_description.setText(t(description_key, **description_kwargs))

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
        if hasattr(self, "_bulk_tags_button"):
            self._update_bulk_tags_button()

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
        if hasattr(self, "_bulk_tags_button"):
            self._update_bulk_tags_button()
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
        if len(indexes) != 1:
            return
        index = indexes[0]
        if index.isValid() and index != self._list_view.currentIndex():
            self._list_view.setCurrentIndex(index)

    def _populate_detail(self, item: LibraryItem) -> None:
        t = self._t
        is_inbox = item.category == INBOX_CATEGORY
        is_bookmark = item.category == BOOKMARKS
        bookmark = self._bookmark_map.get(item.id) if is_bookmark else None
        cover_key = (
            "bookmark.cover"
            if is_bookmark
            else ("inbox.cover" if is_inbox else COVER_KEYS[item.category])
        )
        self._detail_cover.setPixmap(QPixmap())
        self._detail_cover.setText(t(cover_key))
        start, end = CATEGORY_GRADIENTS.get(item.category, FALLBACK_GRADIENT)
        self._detail_cover.setStyleSheet(
            "QLabel#detailCover {"
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {start}, "
            f"stop:1 {end});"
            "border-radius: 12px; color: rgba(255, 255, 255, 232);"
            "font-size: 22px; font-weight: 700;"
            "}"
        )
        if is_bookmark and bookmark is not None:
            icon_path = self._bookmarks.icon_path(bookmark.icon_filename)
            icon_pixmap = (
                QPixmap(str(icon_path))
                if icon_path is not None and icon_path.is_file()
                else QPixmap()
            )
            if not icon_pixmap.isNull():
                self._detail_cover.setText("")
                self._detail_cover.setPixmap(
                    icon_pixmap.scaled(
                        96,
                        96,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
        elif not is_inbox and item.cover_path:
            cover_pixmap = QPixmap(item.cover_path)
            if not cover_pixmap.isNull():
                self._detail_cover.setText("")
                self._detail_cover.setStyleSheet(
                    "QLabel#detailCover { background-color: "
                    f"{theme_color('#0b1621')}; border-radius: 12px; }}"
                )
                self._detail_cover.setPixmap(
                    cover_pixmap.scaled(
                        max(280, self._detail_cover.width()),
                        116,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
        self._detail_title.setText(item.effective_title)
        status_state = "staged" if is_inbox else ("bookmark" if is_bookmark else item.availability)
        status_key = (
            "library.status.staged"
            if is_inbox
            else ("bookmark.status" if is_bookmark else f"library.status.{item.availability}")
        )
        self._detail_status.setText(t(status_key))
        self._detail_status.setProperty("state", status_state)
        style = self._detail_status.style()
        style.unpolish(self._detail_status)
        style.polish(self._detail_status)
        self._detail_status.update()

        if is_inbox:
            self._detail_field_widgets["metadata"].setVisible(False)
            self._detail_values["metadata"].setText("")
            self._metadata_button.hide()
            self._detail_field_widgets["tags"].setVisible(False)
            self._detail_values["tags"].setText("")
            self._item_tags_button.hide()
            self._bookmark_edit_button.hide()
        elif is_bookmark:
            self._detail_field_widgets["metadata"].setVisible(False)
            self._detail_values["metadata"].setText("")
            self._metadata_button.hide()
            self._item_tags_button.hide()
            self._bookmark_edit_button.setText(t("bookmark.button.edit"))
            self._bookmark_edit_button.show()
            tag_lines = self._item_tag_summary_lines(
                list(bookmark.tags) if bookmark is not None else []
            )
            self._detail_values["tags"].setText("\n".join(tag_lines))
            self._detail_field_widgets["tags"].setVisible(True)
        else:
            metadata = self._metadata.effective(item.id)
            metadata_lines = self._metadata_summary_lines(metadata)
            self._detail_values["metadata"].setText("\n".join(metadata_lines))
            self._detail_field_widgets["metadata"].setVisible(bool(metadata_lines))
            self._metadata_button.setText(t("metadata.button"))
            self._metadata_button.show()
            tag_lines = self._item_tag_summary_lines(self._tags.tags_for_item(item.id))
            self._detail_values["tags"].setText("\n".join(tag_lines))
            self._detail_field_widgets["tags"].setVisible(True)
            self._item_tags_button.setText(t("tag.assign.button"))
            self._item_tags_button.show()
            self._bookmark_edit_button.hide()

        if is_inbox:
            self._favorite_button.hide()
        else:
            favorite = (
                bookmark.favorite if is_bookmark and bookmark is not None else item.is_favorite
            )
            self._favorite_button.show()
            self._favorite_button.setChecked(favorite)
            self._favorite_button.setText(
                t("favorite.button.saved" if favorite else "favorite.button.add")
            )
            self._favorite_button.setToolTip(
                t("favorite.tooltip.remove" if favorite else "favorite.tooltip.add")
            )

        is_game = item.category == "games"
        if is_inbox:
            self._play_button.show()
            self._play_button.setText(t("inbox.move.button"))
            self._play_button.setEnabled(True)
        elif is_bookmark:
            self._play_button.show()
            self._play_button.setText(t("bookmark.open"))
            self._play_button.setEnabled(True)
        elif is_game:
            if not is_game_launch_candidate(item):
                self._play_button.hide()
            else:
                self._play_button.show()
                active = self._active_games.get(item.id)
                if active is not None:
                    self._play_button.setText(t("game.launch.running"))
                    self._play_button.setEnabled(False)
                else:
                    self._play_button.setText(t("game.launch.button"))
                    self._play_button.setEnabled(item.availability == "available")
        else:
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

        show_executable = is_game and (
            item.kind == "folder" or Path(item.name).suffix.casefold() == ".exe"
        )
        self._detail_field_widgets["executable"].setVisible(show_executable)
        self._detail_field_widgets["game_activity"].setVisible(is_game)
        if is_game:
            if show_executable:
                target = (
                    self._games.target_for_item(item) if item.availability == "available" else None
                )
                if item.kind == "folder":
                    self._detail_values["executable"].setText(
                        target.relative_path if target is not None else t("game.executable.none")
                    )
                    self._choose_exe_button.setVisible(True)
                    self._choose_exe_button.setEnabled(item.availability == "available")
                    self._choose_exe_button.setText(
                        t("game.choose.change" if target is not None else "game.choose.button")
                    )
                else:
                    self._detail_values["executable"].setText(item.name)
                    self._choose_exe_button.setVisible(False)
            else:
                self._detail_values["executable"].setText("")
                self._choose_exe_button.setVisible(False)
            self._detail_values["game_activity"].setText(self._game_activity_text(item))
            stats = self._games.stats(item.id)
            self._game_history_button.setVisible(True)
            self._game_history_button.setEnabled(stats.session_count > 0)
            self._game_history_button.setText(t("game.history.button"))
        else:
            self._choose_exe_button.hide()
            self._game_history_button.hide()
            self._detail_values["executable"].setText("")
            self._detail_values["game_activity"].setText("")

        self._detail_values["category"].setText(t(f"nav.{item.category}"))
        if is_bookmark:
            self._detail_key_labels["meta"].setText(t("bookmark.meta_label"))
            self._detail_key_labels["location"].setText(t("bookmark.url_label"))
            self._detail_values["meta"].setText(
                t("bookmark.meta", value=format_local_time(bookmark.created_at))
                if bookmark is not None
                else ""
            )
            self._detail_values["location"].setText(bookmark.url if bookmark else "")
            self._detail_values["description"].setText(
                bookmark.description
                if bookmark is not None and bookmark.description
                else t("bookmark.no_description")
            )
            self._detail_field_widgets["description"].setVisible(True)
            self._detail_field_widgets["root"].setVisible(False)
            self._detail_field_widgets["indexed"].setVisible(False)
            self._detail_values["root"].setText("")
            self._detail_values["indexed"].setText("")
        else:
            self._detail_key_labels["meta"].setText(t("library.detail.meta"))
            self._detail_key_labels["location"].setText(t("library.detail.location"))
            self._detail_field_widgets["description"].setVisible(False)
            self._detail_field_widgets["root"].setVisible(True)
            if item.kind == "folder":
                kind_label = t("library.kind.folder")
            else:
                kind_label = t("library.kind.file", ext=item.kind.upper())
            size = format_size(item.size_bytes)
            self._detail_values["meta"].setText(f"{kind_label} · {size}" if size else kind_label)
            self._detail_values["location"].setText(item.full_path)
            self._detail_values["root"].setText(item.root_path)
            self._detail_values["indexed"].setText(format_local_time(item.indexed_at))
            self._detail_field_widgets["indexed"].setVisible(not is_inbox)
        self._update_refetch_button()
        self._detail_stack.setCurrentIndex(1)

    def _metadata_provider_name(self, provider_id: str) -> str:
        provider = self._context.metadata_matcher.registry.get(provider_id)
        return provider.display_name if provider is not None else provider_id

    def _item_tag_summary_lines(self, item_tags: list[ItemTag]) -> list[str]:
        t = self._t
        if not item_tags:
            return [t("library.detail.no_tags")]
        grouped: dict[str, list[str]] = {}
        for tag in item_tags:
            suffix = ""
            if tag.is_metadata and tag.is_manual:
                suffix = t("library.detail.tags_both_suffix")
            elif tag.is_metadata:
                suffix = t("library.detail.tags_metadata_suffix")
            grouped.setdefault(tag.kind, []).append(tag.name + suffix)
        lines = []
        for kind in TAG_KINDS:
            if kind in grouped:
                lines.append(f"{t(f'tag.kind.{kind}')}: {', '.join(grouped[kind])}")
        return lines or [t("library.detail.no_tags")]

    def _metadata_summary_lines(self, metadata: EffectiveMetadata) -> list[str]:
        t = self._t
        lines: list[str] = []
        original_title = metadata.fields.get("original_title")
        if original_title:
            lines.append(t("metadata.summary.original_title", value=original_title))
        creator = metadata.fields.get("creator")
        if creator:
            lines.append(t("metadata.summary.creator", value=creator))
        release_date = metadata.fields.get("release_date")
        if release_date:
            lines.append(t("metadata.summary.release_date", value=release_date))
        description = metadata.fields.get("description")
        if description:
            collapsed = " ".join(description.split())
            if len(collapsed) > 110:
                collapsed = collapsed[:109] + "…"
            lines.append(t("metadata.summary.description", value=collapsed))
        if metadata.link is not None:
            lines.append(
                t(
                    "metadata.summary.source",
                    source=self._metadata_provider_name(metadata.link.provider_id),
                    id=metadata.link.provider_item_id,
                    confidence=metadata.link.confidence,
                )
            )
        return lines

    def _open_metadata_dialog(self) -> None:
        if self._current_item is None:
            return
        dialog = MetadataDialog(self._context, self._current_item, self)
        dialog.exec()
        self._reload_items(preserve_selection=True)

    def _open_move_dialog(self, item: LibraryItem) -> None:
        if item.category != INBOX_CATEGORY:
            return
        try:
            dialog = MoveDialog(self._context, Path(item.full_path), self)
        except Exception as exc:
            logger.exception("Could not open move dialog for %s", item.full_path)
            QMessageBox.warning(
                self,
                self._t("inbox.move.badge"),
                self._t("inbox.move.plan_failed", detail=str(exc)),
            )
            return
        dialog.exec()
        if dialog.moved:
            self._reload_items(preserve_selection=False)
            self._start_scan()

    def _open_move_history(self) -> None:
        dialog = MoveHistoryDialog(self._context, self)
        dialog.exec()

    # ------------------------------------------------------------------ game launching
    def _game_activity_text(self, item: LibraryItem) -> str:
        t = self._t
        stats = self._games.stats(item.id)
        active = self._active_games.get(item.id)
        lines: list[str] = []
        elapsed = active.elapsed() if active is not None else 0.0
        if active is not None:
            lines.append(t("game.activity.running", value=format_clock(elapsed)))
        if active is not None:
            last_started = format_local_time(active.started_at)
        elif stats.last_started_at:
            last_started = format_local_time(stats.last_started_at)
        else:
            last_started = t("game.never")
        lines.append(t("game.last_started", value=last_started))
        lines.append(
            t(
                "game.total_played",
                value=format_clock(stats.total_seconds + elapsed),
            )
        )
        return "\n".join(lines)

    def _update_game_status_label(self) -> None:
        active_games = list(self._active_games.values())
        if not active_games:
            self._game_status_label.clear()
            self._game_status_label.hide()
            return
        if len(active_games) == 1:
            game = active_games[0]
            text = self._t(
                "game.status.running_one",
                title=game.title,
                elapsed=format_clock(game.elapsed()),
            )
        else:
            longest = max(game.elapsed() for game in active_games)
            text = self._t(
                "game.status.running_many",
                count=len(active_games),
                elapsed=format_clock(longest),
            )
        self._game_status_label.setText(text)
        self._game_status_label.show()

    def _choose_game_executable_clicked(self) -> None:
        if self._current_item is not None:
            self._choose_game_executable(self._current_item)

    def _choose_game_executable(self, item: LibraryItem) -> LaunchTarget | None:
        t = self._t
        if item.category != "games" or item.kind != "folder" or item.availability != "available":
            return None
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            t("game.choose.title"),
            item.full_path,
            t("game.choose.filter"),
        )
        if not selected:
            return None
        try:
            target = self._games.set_target(item, Path(selected))
        except GameError:
            logger.exception("Could not set game executable for %s", item.full_path)
            QMessageBox.warning(self, t("game.choose.title"), t("game.choose.invalid"))
            return None
        self._reload_items(preserve_selection=True)
        return target

    def _launch_game_item(self, item: LibraryItem) -> None:
        t = self._t
        if item.category != "games" or item.id in self._active_games:
            return
        target = self._games.target_for_item(item)
        if target is None and item.kind == "folder":
            target = self._choose_game_executable(item)
            if target is None:
                return
        if target is None:
            if is_game_launch_candidate(item):
                QMessageBox.warning(self, t("game.launch.failed_title"), t("game.choose.invalid"))
            return
        try:
            process = launch_game_process(target.path)
        except Exception as exc:
            logger.exception("Could not launch game %s", target.path)
            QMessageBox.warning(
                self,
                t("game.launch.failed_title"),
                t("game.launch.failed_message", detail=str(exc)),
            )
            return
        active = _ActiveGame(
            item_id=item.id,
            title=item.effective_title,
            started_at=datetime.now(UTC).isoformat(timespec="microseconds"),
            started_monotonic=time.monotonic(),
            executable_relative_path=target.relative_path,
            process=process,
        )
        self._active_games[item.id] = active
        logger.info(
            "Game launched: item=%s title=%s pid=%s executable=%s",
            item.id,
            item.effective_title,
            process.pid,
            target.path,
        )
        if not self._game_timer.isActive():
            self._game_timer.start()
        self._update_game_status_label()
        self._reload_items(preserve_selection=True)

    def _finish_game_session(
        self,
        active: _ActiveGame,
        *,
        now_monotonic: float | None = None,
        now_utc: datetime | None = None,
    ) -> None:
        if active.item_id not in self._active_games:
            return
        now_mono = time.monotonic() if now_monotonic is None else now_monotonic
        now_dt = datetime.now(UTC) if now_utc is None else now_utc
        duration = max(0.0, now_mono - active.started_monotonic)
        ended_at = now_dt.isoformat(timespec="microseconds")
        try:
            exit_code = active.process.exit_code()
        except Exception:
            logger.exception("Could not read exit code for game '%s'", active.title)
            exit_code = None
        try:
            self._games.record_session(
                active.item_id,
                active.started_at,
                ended_at,
                duration,
                active.executable_relative_path,
                exit_code,
            )
        except Exception:
            logger.exception("Could not record game session for '%s'", active.title)
        finally:
            self._active_games.pop(active.item_id, None)
            try:
                active.process.close_tracking()
            except Exception:
                logger.exception("Could not close game tracking for '%s'", active.title)
        logger.info(
            "Game session ended: title=%s duration=%.3fs exit_code=%s",
            active.title,
            duration,
            exit_code,
        )

    def _poll_games(self) -> None:
        if not self._active_games:
            self._game_timer.stop()
            self._update_game_status_label()
            return
        now_monotonic = time.monotonic()
        now_utc = datetime.now(UTC)
        finished = False
        for active in list(self._active_games.values()):
            try:
                remaining = active.process.active_process_count()
            except Exception:
                logger.exception("Could not query process tree for game '%s'", active.title)
                remaining = 0
            if remaining <= 0:
                self._finish_game_session(active, now_monotonic=now_monotonic, now_utc=now_utc)
                finished = True
        if not self._active_games:
            self._game_timer.stop()
        self._update_game_status_label()
        if finished:
            self._reload_items(preserve_selection=True)
        elif (
            self._current_item is not None
            and self._current_item.category == "games"
            and self._current_item.id in self._active_games
        ):
            self._detail_values["game_activity"].setText(
                self._game_activity_text(self._current_item)
            )

    def _open_game_history(self) -> None:
        item = self._current_item
        if item is None or item.category != "games":
            return
        dialog = GameHistoryDialog(self._games, item, self._translator, self)
        dialog.exec()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        if self._active_games:
            answer = QMessageBox.question(
                self,
                self._t("game.close.confirm_title"),
                self._t("game.close.confirm_message", count=len(self._active_games)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            now_mono = time.monotonic()
            now_dt = datetime.now(UTC)
            for active in list(self._active_games.values()):
                self._finish_game_session(active, now_monotonic=now_mono, now_utc=now_dt)
            self._game_timer.stop()
            self._update_game_status_label()
        self._cancel_metadata_sync()
        super().closeEvent(event)

    # ------------------------------------------------------------------ media viewing
    def _open_current_media(self) -> None:
        if self._current_item is not None:
            self._open_item_action(self._current_item)

    def _on_item_double_clicked(self, index) -> None:
        item = self._model.item(index.row())
        if item is not None:
            self._open_item_action(item)

    def _open_item_action(self, item: LibraryItem) -> None:
        if item.category == BOOKMARKS:
            self._open_bookmark_item(item)
        elif item.category == INBOX_CATEGORY:
            self._open_move_dialog(item)
        elif item.category == "games":
            self._launch_game_item(item)
        else:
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
