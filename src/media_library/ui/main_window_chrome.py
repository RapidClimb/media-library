"""Shell construction for :class:`~media_library.ui.main_window.MainWindow`.

The main window used to build its sidebar, header, telemetry, toolbar, grid
and detail dossier in the same module that owns scanning and dialog
orchestration (2,100+ lines). This mixin keeps the widget construction - and
only the construction - in one focused place. All widgets remain attributes
of the window so existing behaviour and tests are unchanged.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES
from .branding import BrandMark
from .endfield_widgets import (
    AccentTitle,
    BadgeLabel,
    ChamferButton,
    CommandRail,
    CornerPanel,
    CoverLabel,
    EmptyCanvas,
    Hairline,
    RailNote,
    SearchLineEdit,
    SignalBar,
    StarRating,
    TechBackdrop,
    TelemetryBar,
    ToneFrame,
)
from .library_view import CELL_HEIGHT, CELL_WIDTH, LibraryGridView
from .widgets import LanguageComboBox

ALL_VIEW = "all"
BOOKMARKS = "bookmarks"
NAV_ENTRIES: tuple[str, ...] = (ALL_VIEW, *FOLDER_CATEGORIES, BOOKMARKS, INBOX_CATEGORY)
COVER_KEYS = {category: f"library.cover.{category}" for category in FOLDER_CATEGORIES}


class MainWindowChromeMixin:
    """Builds the painted Endfield shell; mixed into ``MainWindow``."""

    # ------------------------------------------------------------------ small factories
    def _new_button(self, parent: QWidget, object_name: str = "secondaryButton", *, handler=None):
        button = ChamferButton(parent)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if handler is not None:
            button.clicked.connect(handler)
        return button

    # ------------------------------------------------------------------ top level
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

    # ------------------------------------------------------------------ command rail
    def _build_sidebar(self, parent: QWidget) -> QFrame:
        sidebar = CommandRail(parent)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(248)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(22, 24, 22, 18)
        layout.setSpacing(0)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(12)
        brand_row.addWidget(BrandMark(sidebar), 0, Qt.AlignmentFlag.AlignTop)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(2)
        self._brand_title = QLabel(sidebar)
        self._brand_title.setObjectName("brandTitle")
        self._brand_tagline = QLabel(sidebar)
        self._brand_tagline.setObjectName("brandTagline")
        self._brand_tagline.setWordWrap(True)
        brand_text.addWidget(self._brand_title)
        brand_text.addWidget(self._brand_tagline)
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)
        layout.addSpacing(16)

        layout.addWidget(Hairline(sidebar))
        layout.addSpacing(14)

        self._section_label = QLabel(sidebar)
        self._section_label.setObjectName("sectionLabel")
        layout.addWidget(self._section_label)
        layout.addSpacing(8)

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        for _index, category in enumerate(NAV_ENTRIES):
            button = ChamferButton(sidebar)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda checked=False, value=category: self._on_category_clicked(value)
            )
            self._button_group.addButton(button)
            self._nav_buttons[category] = button
            layout.addWidget(button)
            layout.addSpacing(2)
        self._nav_buttons[self._current_category].setChecked(True)

        layout.addStretch(1)

        note = RailNote(sidebar)
        note.setObjectName("sidebarNote")
        note_layout = QVBoxLayout(note)
        note_layout.setContentsMargins(16, 14, 14, 14)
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

        self._settings_button = self._new_button(
            sidebar, "settingsSidebarButton", handler=self._open_settings
        )
        layout.addWidget(self._settings_button)
        layout.addSpacing(5)

        self._sidebar_stage = QLabel(sidebar)
        self._sidebar_stage.setObjectName("sidebarStage")
        layout.addWidget(self._sidebar_stage)
        return sidebar

    # ------------------------------------------------------------------ content deck
    def _build_content(self, parent: QWidget) -> QWidget:
        content = TechBackdrop(parent)
        self._backdrop = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 22, 32, 22)
        layout.setSpacing(0)

        self._signal_bar = SignalBar(content)
        layout.addWidget(self._signal_bar)
        layout.addSpacing(12)

        # Header: eyebrow + title on the left, telemetry strip on the right.
        header = QHBoxLayout()
        header.setSpacing(18)
        heading = QVBoxLayout()
        heading.setSpacing(1)
        self._eyebrow = QLabel(content)
        self._eyebrow.setObjectName("eyebrow")
        self._page_title = AccentTitle(content)
        self._page_title.setObjectName("pageTitle")
        heading.addWidget(self._eyebrow)
        heading.addWidget(self._page_title)
        header.addLayout(heading, 0)
        self._telemetry_bar = TelemetryBar(content)
        header.addWidget(self._telemetry_bar, 1)
        layout.addLayout(header)
        layout.addSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self._search_input = SearchLineEdit(content)
        self._search_input.setObjectName("searchInput")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setMaxLength(160)
        self._search_input.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self._search_input, 1)
        self._manage_button = self._new_button(content, handler=self._open_roots_dialog)
        toolbar.addWidget(self._manage_button)
        self._move_history_button = self._new_button(content, handler=self._open_move_history)
        self._move_history_button.hide()
        toolbar.addWidget(self._move_history_button)
        self._scan_button = self._new_button(content, "primaryButton", handler=self._start_scan)
        toolbar.addWidget(self._scan_button)
        layout.addLayout(toolbar)
        layout.addSpacing(10)

        self._library_controls = self._build_view_controls(content)
        layout.addWidget(self._library_controls)
        layout.addSpacing(8)

        # Metadata actions live on their own command strip so the search row
        # never gets crushed when four or five actions are visible.
        self._metadata_actions_bar = self._build_metadata_actions_bar(content)
        layout.addWidget(self._metadata_actions_bar)
        layout.addSpacing(8)

        self._active_tag_filter_bar = self._build_tag_filter_bar(content)
        layout.addWidget(self._active_tag_filter_bar)
        layout.addSpacing(8)

        layout.addWidget(Hairline(content))
        layout.addSpacing(7)
        info_row = QHBoxLayout()
        info_row.setSpacing(12)
        self._results_label = QLabel(content)
        self._results_label.setObjectName("resultsLabel")
        self._game_status_label = QLabel(content)
        self._game_status_label.setObjectName("gameStatus")
        self._game_status_label.setMinimumWidth(0)
        self._game_status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._game_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._game_status_label.hide()
        self._scan_status_label = QLabel(content)
        self._scan_status_label.setObjectName("scanStatus")
        self._scan_status_label.setMinimumWidth(0)
        self._scan_status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._scan_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        info_row.addWidget(self._results_label)
        info_row.addStretch(1)
        info_row.addWidget(self._game_status_label)
        info_row.addWidget(self._scan_status_label)
        layout.addLayout(info_row)
        layout.addSpacing(8)

        self._metadata_progress_panel = ToneFrame(content)
        self._metadata_progress_panel.setObjectName("metadataProgressPanel")
        progress_layout = QHBoxLayout(self._metadata_progress_panel)
        progress_layout.setContentsMargins(16, 8, 12, 8)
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
        layout.addSpacing(8)

        body = QHBoxLayout()
        body.setSpacing(18)
        body.addLayout(self._build_library_stack(content), 1)
        body.addWidget(self._build_detail_panel(content))
        layout.addLayout(body, 1)
        return content

    # ------------------------------------------------------------------ toolbar / controls
    def _build_metadata_actions_bar(self, parent: QWidget) -> QFrame:
        bar = ToneFrame(parent)
        bar.setObjectName("metadataActionsBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 6, 10, 6)
        row.setSpacing(8)
        self._metadata_group_label = QLabel(bar)
        self._metadata_group_label.setObjectName("metadataGroupLabel")
        row.addWidget(self._metadata_group_label)
        row.addSpacing(4)
        self._batch_metadata_button = self._new_button(
            bar, handler=self._open_metadata_batch_dialog
        )
        self._metadata_health_button = self._new_button(
            bar, handler=self._open_metadata_health_dialog
        )
        row.addWidget(self._batch_metadata_button)
        row.addWidget(self._metadata_health_button)
        self._fetch_new_metadata_button = self._new_button(bar, handler=self._fetch_new_metadata)
        self._fetch_all_metadata_button = self._new_button(bar, handler=self._fetch_all_metadata)
        self._retry_failed_metadata_button = self._new_button(
            bar, handler=self._retry_failed_metadata
        )
        row.addWidget(self._fetch_new_metadata_button)
        row.addWidget(self._fetch_all_metadata_button)
        row.addWidget(self._retry_failed_metadata_button)
        row.addStretch(1)
        for button in (
            self._fetch_new_metadata_button,
            self._fetch_all_metadata_button,
            self._retry_failed_metadata_button,
        ):
            button.hide()
        bar.hide()
        return bar

    def _build_view_controls(self, parent: QWidget) -> QWidget:
        controls = QWidget(parent)
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        def add_button(handler, object_name: str = "secondaryButton") -> ChamferButton:
            button = self._new_button(controls, object_name, handler=handler)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            row.addWidget(button)
            return button

        self._tag_filter_button = add_button(self._open_tag_filter_dialog)
        self._bulk_tags_button = add_button(self._open_bulk_tags_dialog)
        self._tag_manager_button = add_button(self._open_tag_manager)
        self._new_bookmark_button = add_button(self._open_new_bookmark_dialog)
        self._delete_bookmark_button = add_button(self._delete_selected_bookmarks)
        row.addStretch(1)
        self._saved_filters_button = self._new_button(
            controls, handler=self._show_saved_filters_menu
        )
        row.addWidget(self._saved_filters_button)
        self._favorites_only_button = self._new_button(
            controls, handler=self._on_favorites_only_toggled
        )
        self._favorites_only_button.setCheckable(True)
        row.addWidget(self._favorites_only_button)
        self._sort_label = QLabel(controls)
        self._sort_label.setObjectName("sortLabel")
        row.addWidget(self._sort_label)
        self._sort_combo = LanguageComboBox(controls)
        self._sort_combo.setObjectName("categoryCombo")
        self._sort_combo.setMinimumWidth(132)
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        row.addWidget(self._sort_combo)
        controls.hide()
        return controls

    def _build_tag_filter_bar(self, parent: QWidget) -> QFrame:
        bar = ToneFrame(parent)
        bar.setObjectName("tagFilterBar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(16, 7, 8, 7)
        bar_layout.setSpacing(8)
        self._tag_filter_summary_label = QLabel(bar)
        self._tag_filter_summary_label.setObjectName("tagFilterSummary")
        self._tag_filter_summary_label.setWordWrap(False)
        # Long tag lists are elided/clipped visually and shown in full by the
        # tooltip; without an ignored horizontal size policy the label's full
        # text width would become the window's minimum width.
        self._tag_filter_summary_label.setMinimumWidth(0)
        self._tag_filter_summary_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        bar_layout.addWidget(self._tag_filter_summary_label, 1)
        self._tag_filter_change_button = self._new_button(
            bar, "miniButton", handler=self._open_tag_filter_dialog
        )
        bar_layout.addWidget(self._tag_filter_change_button)
        self._tag_filter_clear_button = self._new_button(
            bar, "miniButton", handler=self._clear_tag_filter
        )
        bar_layout.addWidget(self._tag_filter_clear_button)
        bar.hide()
        return bar

    # ------------------------------------------------------------------ grid + empty state
    def _build_library_stack(self, parent: QWidget) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(0)
        self._stack = QStackedWidget(parent)
        self._stack.setObjectName("libraryStack")

        self._list_view = LibraryGridView(self._stack)
        self._list_view.setObjectName("libraryView")
        self._list_view.setModel(self._model)
        self._list_view.setItemDelegate(self._delegate)
        self._list_view.setViewMode(LibraryGridView.ViewMode.IconMode)
        self._list_view.setFlow(LibraryGridView.Flow.LeftToRight)
        self._list_view.setWrapping(True)
        self._list_view.setResizeMode(LibraryGridView.ResizeMode.Adjust)
        self._list_view.setMovement(LibraryGridView.Movement.Static)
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

        self._empty_state = EmptyCanvas(self._stack)
        self._empty_state.setObjectName("emptyState")
        empty_layout = QVBoxLayout(self._empty_state)
        empty_layout.setContentsMargins(44, 38, 44, 38)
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

    # ------------------------------------------------------------------ detail dossier
    def _build_detail_panel(self, parent: QWidget) -> QFrame:
        panel = CornerPanel(parent, cut=18.0)
        panel.setObjectName("itemDetailPanel")
        panel.setFixedWidth(332)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 18, 16, 16)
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
        detail_layout.setContentsMargins(0, 0, 2, 0)
        detail_layout.setSpacing(0)

        self._detail_cover = CoverLabel(detail_page)
        self._detail_cover.setObjectName("detailCover")
        self._detail_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail_cover.setFixedHeight(132)
        detail_layout.addWidget(self._detail_cover)
        detail_layout.addSpacing(14)

        self._detail_title = QLabel(detail_page)
        self._detail_title.setObjectName("detailTitle")
        self._detail_title.setWordWrap(True)
        self._detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_layout.addWidget(self._detail_title)
        detail_layout.addSpacing(8)

        self._rating_row_widget = QWidget(detail_page)
        rating_row = QHBoxLayout(self._rating_row_widget)
        rating_row.setContentsMargins(0, 0, 0, 0)
        rating_row.setSpacing(10)
        self._rating_label = QLabel(self._rating_row_widget)
        self._rating_label.setObjectName("detailKey")
        rating_row.addWidget(self._rating_label)
        self._rating_widget = StarRating(self._rating_row_widget)
        rating_row.addWidget(self._rating_widget)
        rating_row.addStretch(1)
        detail_layout.addWidget(self._rating_row_widget)
        detail_layout.addSpacing(10)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        self._detail_status = BadgeLabel(detail_page)
        self._detail_status.setObjectName("availabilityBadge")
        self._detail_status.setProperty("state", "available")
        self._detail_status.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        badge_row.addWidget(self._detail_status)
        badge_row.addStretch(1)
        self._bookmark_edit_button = self._new_button(
            detail_page, "miniButton", handler=self._open_bookmark_edit_dialog
        )
        badge_row.addWidget(self._bookmark_edit_button)
        detail_layout.addLayout(badge_row)
        detail_layout.addSpacing(6)

        tool_row = QHBoxLayout()
        tool_row.setSpacing(6)
        self._item_tags_button = self._new_button(
            detail_page, "miniButton", handler=self._open_item_tags_dialog
        )
        self._metadata_button = self._new_button(
            detail_page, "miniButton", handler=self._open_metadata_dialog
        )
        self._refetch_metadata_button = self._new_button(
            detail_page, "miniButton", handler=self._refetch_current_metadata
        )
        self._refetch_metadata_button.hide()
        tool_row.addWidget(self._item_tags_button)
        tool_row.addWidget(self._metadata_button)
        tool_row.addWidget(self._refetch_metadata_button)
        tool_row.addStretch(1)
        detail_layout.addLayout(tool_row)
        detail_layout.addSpacing(10)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._play_button = self._new_button(
            detail_page, "primaryButton", handler=self._open_current_media
        )
        self._play_button.hide()
        self._favorite_button = self._new_button(
            detail_page, "favoriteButton", handler=self._toggle_favorite
        )
        self._favorite_button.setCheckable(True)
        action_row.addWidget(self._play_button, 1)
        action_row.addWidget(self._favorite_button, 0)
        detail_layout.addLayout(action_row)
        detail_layout.addSpacing(12)

        detail_layout.addWidget(Hairline(detail_page))
        detail_layout.addSpacing(10)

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
        field_layouts: dict[str, QHBoxLayout] = {}
        for index, (field, key) in enumerate(specs):
            field_widget = QWidget(detail_page)
            field_layout = QHBoxLayout(field_widget)
            field_layout.setContentsMargins(0, 0, 0, 0)
            field_layout.setSpacing(10)
            key_label = QLabel(field_widget)
            key_label.setObjectName("detailKey")
            key_label.setProperty("translation_key", key)
            key_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            key_label.setFixedWidth(68)
            value_label = QLabel(field_widget)
            value_label.setObjectName("detailValue")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field_layout.addWidget(key_label, 0, Qt.AlignmentFlag.AlignTop)
            field_layout.addWidget(value_label, 1)
            detail_layout.addWidget(field_widget)
            self._detail_field_widgets[field] = field_widget
            field_layouts[field] = field_layout
            self._detail_key_labels[field] = key_label
            self._detail_values[field] = value_label
            if index < len(specs) - 1:
                detail_layout.addSpacing(7)

        for field in (
            "activity",
            "metadata",
            "tags",
            "description",
            "executable",
            "game_activity",
        ):
            self._detail_field_widgets[field].hide()
        self._choose_exe_button = self._new_button(
            self._detail_field_widgets["executable"],
            "miniButton",
            handler=self._choose_game_executable_clicked,
        )
        self._game_history_button = self._new_button(
            self._detail_field_widgets["game_activity"],
            "miniButton",
            handler=self._open_game_history,
        )
        for field, button in (
            ("executable", self._choose_exe_button),
            ("game_activity", self._game_history_button),
        ):
            field_layouts[field].addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        detail_layout.addStretch(1)
        detail_scroll.setWidget(detail_page)
        self._detail_stack.addWidget(detail_scroll)
        self._detail_stack.setCurrentIndex(0)
        return panel
