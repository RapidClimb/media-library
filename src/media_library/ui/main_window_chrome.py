"""Shell construction for :class:`~media_library.ui.main_window.MainWindow`.

The main window used to build its sidebar, header, telemetry, toolbar, grid
and detail dossier in the same module that owns scanning and dialog
orchestration (2,100+ lines). This mixin keeps the widget construction - and
only the construction - in one focused place. All widgets remain attributes
of the window so existing behaviour and tests are unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QGridLayout,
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
from .branding import BRAND_MARK_SIZE, BrandMark
from .dialog_scaffold import WrappedLabel
from .endfield_menu import EndfieldMenu
from .endfield_widgets import (
    AccentTitle,
    BadgeLabel,
    ChamferButton,
    CommandRail,
    CornerPanel,
    CoverLabel,
    ElidedLabel,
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
from .filter_chips import FilterChipsBar
from .library_view import CELL_HEIGHT, CELL_WIDTH, LibraryGridView, LibraryTableView
from .paint_kit import SPACE_SCALE as S
from .paint_kit import text_width, ui_font
from .receipt_bar import ReceiptBar
from .selection_bar import SelectionActionBar
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from PySide6.QtCore import QItemSelection, QModelIndex

    from .library_view import LibraryCardDelegate, LibraryListModel

ALL_VIEW = "all"
BOOKMARKS = "bookmarks"
MIXED_VIEW = "mixed"
NAV_BROWSE: tuple[str, ...] = (ALL_VIEW, *FOLDER_CATEGORIES, BOOKMARKS)
NAV_ORGANIZE: tuple[str, ...] = (MIXED_VIEW, INBOX_CATEGORY)
NAV_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("browse", NAV_BROWSE),
    ("organize", NAV_ORGANIZE),
)
NAV_ENTRIES: tuple[str, ...] = NAV_BROWSE + NAV_ORGANIZE
# Collections now own a workspace with virtual / mixed tabs; its label stays
# in the navigation registry while legacy category keys remain unchanged.
NAV_LABEL_KEYS: dict[str, str] = {MIXED_VIEW: "nav.collections"}
TOOLS_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ingest", ("manage", "import_preview")),
    ("maintain", ("maintenance", "tag_manager", "metadata_health")),
    ("find", ("reader", "fulltext_search", "duplicates", "similar_images")),
)
COVER_KEYS = {category: f"library.cover.{category}" for category in FOLDER_CATEGORIES}
# Reserved heading width (covers the longest localized category title at the
# page-title font). Keeping it fixed stops the telemetry band from moving when
# the category changes.
HEADER_TITLE_WIDTH = 288
# Fixed heading height covers eyebrow (15) + gap (4) + page title (51) = 70.
# With the compact inline telemetry row (28 px) this is the header row height,
# so it cannot vary with the title's font fallback or the readout.
# Eyebrow (17px) + 4px gap + page title (60px line box at 38px Saira /
# CJK fallback) = 81px.  70px looked fine only when a probe missed the
# app font bootstrap and measured a 51px title line box; RV-17's label-fit
# guard caught the 49px title column squeezing the title in all languages.
HEADER_TITLE_HEIGHT = 82
# The detail key column grows with the active language's longest key label
# (RV-9): 68 px fits zh_CN, English keys need ~84 px and the Japanese
# "ライブラリフォルダー" needs ~110 px.  The column is capped so the value
# still gets a usable measure inside the 332 px dossier.
DETAIL_KEY_MIN_WIDTH = 68
DETAIL_KEY_MAX_WIDTH = 132

SIDEBAR_WIDTH = 248
# Text column left of the brand tile: width - horizontal margins - tile - gap.
SIDEBAR_BRAND_TEXT_WIDTH = SIDEBAR_WIDTH - 2 * S["xl"] - BRAND_MARK_SIZE - S["md"]
# Copy area inside RailNote: width - horizontal margins - note padding.
SIDEBAR_NOTE_TEXT_WIDTH = SIDEBAR_WIDTH - 2 * S["xl"] - S["lg"] - S["md"]
# Brand title sizes tried, largest first, when the localized name is too wide
# for the 140 px column (ja "メディアライブラリ" is 162 px at 18 px).
BRAND_TITLE_SIZES = (18, 15, 13, 11)


class MainWindowChromeMixin:
    """Builds the painted Endfield shell; mixed into ``MainWindow``."""

    if TYPE_CHECKING:
        _t: Any
        # MainWindow always supplies these attributes and callbacks; declaring
        # them here only for the type checker keeps this construction mixin
        # independent of window orchestration at runtime.
        _current_category: str
        _nav_buttons: dict[str, ChamferButton]
        _last_receipt: Any
        _receipt_retry: Any
        _model: LibraryListModel
        _delegate: LibraryCardDelegate
        _detail_field_widgets: dict[str, QWidget]
        _detail_key_labels: dict[str, QLabel]
        _detail_values: dict[str, QLabel]

        def setCentralWidget(self, widget: QWidget) -> None: ...
        def _open_settings(self) -> None: ...
        def _on_category_clicked(self, category: str) -> None: ...
        def _on_search_changed(self, text: str) -> None: ...
        def _open_roots_dialog(self) -> None: ...
        def _open_maintenance_dialog(self) -> None: ...
        def _open_import_preview_dialog(
            self, *args: Any, initial_source: Any = None, **kwargs: Any
        ) -> None: ...
        def _position_drop_hint(self) -> None: ...
        def _hide_drop_hint(self) -> None: ...
        def _open_activity_panel(self) -> None: ...
        def _open_collections_dialog(self, initial_collection_id: int | None = None) -> None: ...
        def _open_fulltext_search(self, initial_query: str = "") -> None: ...
        def _open_fulltext_search_from_search(self) -> None: ...
        def cancel_text_index(self) -> bool: ...
        def _open_continue_watching_dialog(self) -> None: ...
        def _open_continue_reading_dialog(self) -> None: ...
        def _show_continue_menu(self) -> None: ...
        def _update_continue_controls(self) -> None: ...
        def _run_empty_state_action(self) -> None: ...
        def _open_reader_dialog(self) -> None: ...
        def _open_duplicates(self) -> None: ...
        def _open_similar_images(self) -> None: ...
        def _start_scan(self) -> None: ...
        def _open_metadata_batch_dialog(self) -> None: ...
        def _open_metadata_health_dialog(self) -> None: ...
        def _open_add_to_collection_dialog(self) -> None: ...
        def _toggle_selected_completion(self) -> None: ...
        def _clear_selection(self) -> None: ...
        def _set_catalog_view_mode(self, mode: str) -> None: ...
        def _on_table_sort_requested(self, column: int) -> None: ...
        def _remove_filter_chip(self, key: str) -> None: ...
        def _on_search_submitted(self) -> None: ...
        def _open_fulltext_index_dialog(self) -> None: ...
        def _position_selection_bar(self) -> None: ...
        def _position_receipt_bar(self) -> None: ...
        def _undo_last_operation(self) -> None: ...
        def _retry_receipt(self) -> None: ...
        def _dismiss_receipt(self) -> None: ...
        def _fetch_new_metadata(self) -> None: ...
        def _fetch_all_metadata(self, parent: Any = None) -> None: ...
        def _retry_failed_metadata(self) -> None: ...
        def _toggle_detail_panel(self) -> None: ...
        def _open_tag_filter_dialog(self) -> None: ...
        def _open_bulk_tags_dialog(self) -> None: ...
        def _open_tag_manager(self) -> None: ...
        def _open_new_bookmark_dialog(self) -> None: ...
        def _delete_selected_bookmarks(self) -> None: ...
        def _show_saved_filters_menu(self) -> None: ...
        def _on_favorites_only_toggled(self, checked: bool) -> None: ...
        def _on_sort_changed(self, *_args: object) -> None: ...
        def _clear_tag_filter(self) -> None: ...
        def _on_current_changed(self, current: QModelIndex, previous: QModelIndex) -> None: ...
        def _on_selection_changed(
            self, selected: QItemSelection, deselected: QItemSelection
        ) -> None: ...
        def _on_item_double_clicked(self, index: QModelIndex) -> None: ...
        def _open_bookmark_edit_dialog(self) -> None: ...
        def _open_item_tags_dialog(self) -> None: ...
        def _open_metadata_dialog(self) -> None: ...
        def _refetch_current_metadata(self) -> None: ...
        def _open_current_media(self) -> None: ...
        def _open_current_reader(self) -> None: ...
        def _toggle_favorite(self) -> None: ...
        def _toggle_completion(self) -> None: ...
        def _choose_game_executable_clicked(self) -> None: ...
        def _open_game_actions(self) -> None: ...
        def _open_game_history(self) -> None: ...
        def _open_current_item_folder(self) -> None: ...
        def _on_membership_link_activated(self, link: str) -> None: ...
        def _show_detail_path_menu(self, position) -> None: ...
        def _build_tools_menu_from_registry(self, parent: QWidget) -> Any: ...
        def _show_card_context_menu(self, view: Any, position: Any) -> None: ...
        def _show_detail_more_menu(self) -> None: ...
        def _show_hidden_mixed_items(self) -> None: ...
        def _open_move_history(self) -> None: ...

    # ------------------------------------------------------------------ small factories
    def _is_empty_state_showing(self) -> bool:
        return (
            hasattr(self, "_stack")
            and hasattr(self, "_empty_state")
            and self._stack.currentWidget() is self._empty_state
        )

    def _new_button(self, parent: QWidget, object_name: str = "secondaryButton", *, handler=None):
        button = ChamferButton(parent)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if handler is not None:
            button.clicked.connect(handler)
        return button

    def _new_tool_action(self, parent: QWidget, handler) -> QAction:
        """Create a toolbar-menu action that triggers one of the window handlers."""
        action = QAction(parent)
        action.triggered.connect(lambda _checked=False, callback=handler: callback())
        return action

    def _show_tools_menu(self) -> None:
        """Open the compact tools menu directly below its toolbar button."""
        if not self._tools_button.isEnabled():
            return
        self._tools_menu.popup(
            self._tools_button.mapToGlobal(self._tools_button.rect().bottomLeft())
        )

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
        content = self._build_content(root)
        root_layout.addWidget(content, 1)
        self._root_widget = root
        self._content_widget = content
        self._drop_hint_frame = ToneFrame(root, alert=True)
        self._drop_hint_frame.setObjectName("dropHintFrame")
        self._drop_hint_frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        drop_hint_layout = QHBoxLayout(self._drop_hint_frame)
        drop_hint_layout.setContentsMargins(16, 12, 16, 12)
        drop_hint_layout.setSpacing(0)
        self._drop_hint_label = QLabel(self._drop_hint_frame)
        self._drop_hint_label.setObjectName("dropHintLabel")
        self._drop_hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_hint_label.setWordWrap(True)
        self._drop_hint_label.setMaximumWidth(460)
        self._drop_hint_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        drop_hint_layout.addWidget(self._drop_hint_label)
        self._drop_hint_frame.hide()

    # ------------------------------------------------------------------ command rail
    def _build_sidebar(self, parent: QWidget) -> QFrame:
        sidebar = CommandRail(parent)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        layout.setSpacing(0)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(S["md"])
        brand_row.addWidget(BrandMark(sidebar), 0, Qt.AlignmentFlag.AlignTop)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(S["xs"])
        self._brand_title = QLabel(sidebar)
        self._brand_title.setObjectName("brandTitle")
        # WrappedLabel clamps heightForWidth to the column width so the second
        # line of the tagline is never clipped in font-fallback languages.
        self._brand_tagline = WrappedLabel("", sidebar, max_width=SIDEBAR_BRAND_TEXT_WIDTH)
        self._brand_tagline.setObjectName("brandTagline")
        brand_text.addWidget(self._brand_title)
        brand_text.addWidget(self._brand_tagline)
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)
        layout.addSpacing(S["lg"])

        layout.addWidget(Hairline(sidebar))
        layout.addSpacing(S["lg"])

        self._section_label = QLabel(sidebar)
        self._section_label.setObjectName("sectionLabel")
        self._sidebar_group_labels: dict[str, QLabel] = {"browse": self._section_label}
        layout.addWidget(self._section_label)
        layout.addSpacing(S["sm"])

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        for group_key, entries in NAV_GROUPS:
            if group_key != "browse":
                layout.addSpacing(S["sm"])
                organize_label = QLabel(sidebar)
                organize_label.setObjectName("sectionLabel")
                self._sidebar_group_labels[group_key] = organize_label
                layout.addWidget(organize_label)
                layout.addSpacing(S["xs"])
            for category in entries:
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
                layout.addSpacing(S["xs"])
        self._nav_buttons[self._current_category].setChecked(True)

        layout.addStretch(1)

        note = RailNote(sidebar)
        note.setObjectName("sidebarNote")
        self._sidebar_note = note
        note_layout = QVBoxLayout(note)
        note_layout.setContentsMargins(S["lg"], S["md"], S["md"], S["md"])
        note_layout.setSpacing(S["xs"])
        self._note_title = QLabel(note)
        self._note_title.setObjectName("sidebarNoteTitle")
        self._note_body = WrappedLabel("", note, max_width=SIDEBAR_NOTE_TEXT_WIDTH)
        self._note_body.setObjectName("sidebarNoteBody")
        note_layout.addWidget(self._note_title)
        note_layout.addWidget(self._note_body)
        layout.addWidget(note)
        layout.addSpacing(S["md"])

        self._settings_button = self._new_button(
            sidebar, "settingsSidebarButton", handler=self._open_settings
        )
        layout.addWidget(self._settings_button)
        layout.addSpacing(S["xs"])

        self._sidebar_stage = QLabel(sidebar)
        self._sidebar_stage.setObjectName("sidebarStage")
        layout.addWidget(self._sidebar_stage)
        layout.addSpacing(S["sm"])
        self._sidebar_index_button = self._new_button(
            sidebar, "miniButton", handler=self._open_fulltext_index_dialog
        )
        self._sidebar_index_button.setAutoDefault(False)
        layout.addWidget(self._sidebar_index_button)
        return sidebar

    # ------------------------------------------------------------------ content deck
    def _build_content(self, parent: QWidget) -> QWidget:
        content = TechBackdrop(parent)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(S["xxl"], S["lg"], S["xxl"], S["lg"])
        layout.setSpacing(0)

        self._signal_bar = SignalBar(content)
        layout.addWidget(self._signal_bar)
        layout.addSpacing(S["sm"])

        # Header: eyebrow + title on the left, telemetry strip on the right.
        header = QHBoxLayout()
        header.setSpacing(S["lg"])
        self._title_column = QWidget(content)
        self._title_column.setObjectName("titleColumn")
        self._title_column.setFixedWidth(HEADER_TITLE_WIDTH)
        self._title_column.setFixedHeight(HEADER_TITLE_HEIGHT)
        heading = QVBoxLayout(self._title_column)
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(4)
        self._eyebrow = QLabel(self._title_column)
        self._eyebrow.setObjectName("eyebrow")
        self._page_title = AccentTitle(self._title_column)
        self._page_title.setObjectName("pageTitle")
        self._page_title.setMaximumWidth(HEADER_TITLE_WIDTH)
        heading.addWidget(self._eyebrow)
        heading.addWidget(self._page_title)
        header.addWidget(self._title_column, 0)
        self._telemetry_bar = TelemetryBar(content)
        # The remaining header width is always allocated to the telemetry bar;
        # its geometry therefore depends on the window, never on the title.
        # The one-line readout sits bottom-aligned with the page-title baseline.
        header.addWidget(self._telemetry_bar, 1, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(header)
        layout.addSpacing(S["sm"])

        # Compact toolbar: elastic search, the one frequent action (continue
        # watching), the tools menu, and the single primary action (scan).
        toolbar = QHBoxLayout()
        toolbar.setSpacing(S["sm"])
        self._search_input = SearchLineEdit(content)
        self._search_input.setObjectName("searchInput")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setMaxLength(160)
        self._search_input.textChanged.connect(self._on_search_changed)
        # Enter only confirms the in-view filter; full-text search has its own
        # explicit button beside the field.
        self._search_input.returnPressed.connect(self._on_search_submitted)
        toolbar.addWidget(self._search_input, 1)
        self._fulltext_search_button = self._new_button(
            content, handler=self._open_fulltext_search_from_search
        )
        self._fulltext_search_button.setAutoDefault(False)
        toolbar.addWidget(self._fulltext_search_button)
        self._continue_button = self._new_button(content, handler=self._show_continue_menu)
        toolbar.addWidget(self._continue_button)
        self._continue_menu = EndfieldMenu(content)
        self._continue_menu.setObjectName("continueMenu")
        self._continue_menu.setToolTipsVisible(True)
        self._continue_watching_action = self._new_tool_action(
            content, self._open_continue_watching_dialog
        )
        self._continue_reading_action = self._new_tool_action(
            content, self._open_continue_reading_dialog
        )
        self._continue_menu.addAction(self._continue_watching_action)
        self._continue_menu.addAction(self._continue_reading_action)
        self._tools_button = self._new_button(content, handler=self._show_tools_menu)
        toolbar.addWidget(self._tools_button)
        self._build_tools_menu(content)
        # RV-11: the permanent toolbar scan is a secondary action.  When the
        # library has nothing to show, the empty-state button carries the one
        # primary emphasis (scan or add folders), so "扫描媒体库" is never
        # printed twice as a primary button on the same screen.
        self._scan_button = self._new_button(content, "secondaryButton", handler=self._start_scan)
        toolbar.addWidget(self._scan_button)
        layout.addLayout(toolbar)
        layout.addSpacing(S["sm"])

        self._library_controls = self._build_view_controls(content)
        layout.addWidget(self._library_controls)

        self._filter_chips_bar = FilterChipsBar(self._t, content)
        self._filter_chips_bar.remove_requested.connect(self._remove_filter_chip)
        self._filter_chips_bar.clear_requested.connect(self._clear_tag_filter)
        layout.addWidget(self._filter_chips_bar)
        layout.addSpacing(S["sm"])

        layout.addWidget(Hairline(content))
        layout.addSpacing(S["sm"])
        info_row = QHBoxLayout()
        info_row.setSpacing(S["md"])
        self._results_label = QLabel(content)
        self._results_label.setObjectName("resultsLabel")
        self._hidden_mixed_button = self._new_button(
            content, "miniButton", handler=self._show_hidden_mixed_items
        )
        self._hidden_mixed_button.setObjectName("hiddenMixedButton")
        self._hidden_mixed_button.hide()
        self._move_history_button = self._new_button(
            content, "miniButton", handler=self._open_move_history
        )
        self._move_history_button.setObjectName("moveHistoryButton")
        self._move_history_button.hide()
        self._new_bookmark_button = self._new_button(
            content, "miniButton", handler=self._open_new_bookmark_dialog
        )
        self._new_bookmark_button.setAutoDefault(False)
        self._new_bookmark_button.hide()
        self._activity_button = self._new_button(
            content, "miniButton", handler=self._open_activity_panel
        )
        self._activity_button.setProperty("activityEntry", True)
        self._activity_button.hide()
        self._detail_toggle_button = self._new_button(
            content, "miniButton", handler=self._toggle_detail_panel
        )
        self._detail_toggle_button.setObjectName("detailToggleButton")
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
        self._scan_status_label.hide()
        info_row.addWidget(self._results_label)
        info_row.addWidget(self._hidden_mixed_button)
        info_row.addWidget(self._move_history_button)
        info_row.addWidget(self._new_bookmark_button)
        info_row.addWidget(self._activity_button)
        info_row.addWidget(self._detail_toggle_button)
        info_row.addStretch(1)
        info_row.addWidget(self._game_status_label)
        info_row.addWidget(self._scan_status_label)
        layout.addLayout(info_row)
        layout.addSpacing(S["sm"])

        # Running metadata sync surfaces as a compact status strip; idle states
        # stay silent so the grid header carries the only standing summary.
        self._metadata_strip = ToneFrame(content, alert=True)
        self._metadata_strip.setObjectName("metadataStatusStrip")
        progress_layout = QHBoxLayout(self._metadata_strip)
        progress_layout.setContentsMargins(S["lg"], S["sm"], S["md"], S["sm"])
        progress_layout.setSpacing(S["md"])
        self._metadata_progress_label = QLabel(self._metadata_strip)
        self._metadata_progress_label.setObjectName("metadataProgressLabel")
        progress_layout.addWidget(self._metadata_progress_label, 1)
        self._metadata_progress = QProgressBar(self._metadata_strip)
        self._metadata_progress.setObjectName("metadataProgress")
        self._metadata_progress.setTextVisible(False)
        self._metadata_progress.setFixedHeight(8)
        self._metadata_progress.setMinimumWidth(180)
        self._metadata_progress.setRange(0, 1)
        self._metadata_progress.setValue(0)
        progress_layout.addWidget(self._metadata_progress)
        self._metadata_strip.hide()
        layout.addWidget(self._metadata_strip)

        self._text_index_strip = ToneFrame(content)
        self._text_index_strip.setObjectName("textIndexStatusStrip")
        text_progress_layout = QHBoxLayout(self._text_index_strip)
        text_progress_layout.setContentsMargins(S["lg"], S["sm"], S["md"], S["sm"])
        text_progress_layout.setSpacing(S["md"])
        self._text_index_strip_label = QLabel(self._text_index_strip)
        self._text_index_strip_label.setObjectName("textIndexStatus")
        self._text_index_strip_label.setMinimumWidth(0)
        self._text_index_strip_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        text_progress_layout.addWidget(self._text_index_strip_label, 1)
        self._text_index_cancel_button = self._new_button(
            self._text_index_strip, "miniButton", handler=self.cancel_text_index
        )
        self._text_index_cancel_button.setAutoDefault(False)
        text_progress_layout.addWidget(self._text_index_cancel_button)
        self._text_index_strip.hide()
        layout.addWidget(self._text_index_strip)

        body = QHBoxLayout()
        body.setSpacing(S["lg"])
        body.addLayout(self._build_library_stack(content), 1)
        self._detail_panel = self._build_detail_panel(content)
        self._detail_collapsed = False
        body.addWidget(self._detail_panel)
        layout.addLayout(body, 1)

        # Anchored over the bottom of the library stack so selecting items
        # never reflows the grid or covers the detail dossier.
        self._selection_bar = SelectionActionBar(self._t, self._stack)
        self._selection_bar.tags_requested.connect(self._open_bulk_tags_dialog)
        self._selection_bar.collections_requested.connect(self._open_add_to_collection_dialog)
        self._selection_bar.metadata_requested.connect(self._open_metadata_batch_dialog)
        self._selection_bar.complete_requested.connect(self._toggle_selected_completion)
        self._selection_bar.clear_requested.connect(self._clear_selection)
        self._last_receipt = None
        self._receipt_retry = None
        self._receipt_bar = ReceiptBar(self._t, self._stack)
        self._receipt_bar.undo_requested.connect(self._undo_last_operation)
        self._receipt_bar.retry_requested.connect(self._retry_receipt)
        self._receipt_bar.dismiss_requested.connect(self._dismiss_receipt)
        self._receipt_bar.layout_changed.connect(self._position_receipt_bar)
        self._stack.installEventFilter(self)
        return content

    def _build_tools_menu(self, parent: QWidget) -> None:
        """One Endfield menu for the secondary tools, grouped by task."""
        menu = self._build_tools_menu_from_registry(parent)
        self._tools_menu = menu

    # ------------------------------------------------------------------ toolbar / controls
    def _build_view_controls(self, parent: QWidget) -> QWidget:
        """Second toolbar row: filter, favorites, saved filters and sort only."""
        controls = QWidget(parent)
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(S["sm"])

        def add_button(handler, object_name: str = "secondaryButton") -> ChamferButton:
            button = self._new_button(controls, object_name, handler=handler)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.setAutoDefault(False)
            row.addWidget(button)
            return button

        self._tag_filter_button = add_button(self._open_tag_filter_dialog)
        self._favorites_only_button = add_button(self._on_favorites_only_toggled)
        self._favorites_only_button.setCheckable(True)
        row.addStretch(1)
        self._saved_filters_button = add_button(self._show_saved_filters_menu)
        self._sort_label = QLabel(controls)
        self._sort_label.setObjectName("sortLabel")
        row.addWidget(self._sort_label)
        self._sort_combo = LanguageComboBox(controls)
        self._sort_combo.setObjectName("categoryCombo")
        self._sort_combo.setMinimumWidth(128)
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        row.addWidget(self._sort_combo)
        self._view_mode_group = QButtonGroup(controls)
        self._view_mode_group.setExclusive(True)
        self._view_cards_button = add_button(
            lambda _checked=False: self._set_catalog_view_mode("cards")
        )
        self._view_compact_button = add_button(
            lambda _checked=False: self._set_catalog_view_mode("compact")
        )
        for button in (self._view_cards_button, self._view_compact_button):
            button.setCheckable(True)
            self._view_mode_group.addButton(button)
        controls.hide()
        return controls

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
        self._list_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list_view.customContextMenuRequested.connect(
            lambda position: self._show_card_context_menu(self._list_view, position)
        )
        self._list_view.selectionModel().currentChanged.connect(self._on_current_changed)
        self._list_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self._list_view.doubleClicked.connect(self._on_item_double_clicked)
        self._stack.addWidget(self._list_view)

        self._table_view = LibraryTableView(self._stack)
        self._table_view.setObjectName("libraryTableView")
        self._table_view.setModel(self._model)
        self._table_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table_view.customContextMenuRequested.connect(
            lambda position: self._show_card_context_menu(self._table_view, position)
        )
        self._table_view.selectionModel().currentChanged.connect(self._on_current_changed)
        self._table_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self._table_view.doubleClicked.connect(self._on_item_double_clicked)
        self._table_view.sort_requested.connect(self._on_table_sort_requested)
        self._stack.addWidget(self._table_view)

        self._empty_state = EmptyCanvas(self._stack)
        self._empty_state.setObjectName("emptyState")
        empty_layout = QVBoxLayout(self._empty_state)
        empty_layout.setContentsMargins(32, 32, 32, 32)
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
        empty_layout.addSpacing(8)
        empty_layout.addWidget(self._empty_description, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(24)
        empty_layout.addWidget(self._empty_roots_heading)
        empty_layout.addSpacing(8)
        empty_layout.addWidget(self._empty_roots, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(24)
        self._empty_action_button = self._new_button(
            self._empty_state, "primaryButton", handler=self._run_empty_state_action
        )
        self._empty_action_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._empty_action_button.hide()
        empty_layout.addWidget(self._empty_action_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(S["md"])
        self._empty_secondary_button = self._new_button(
            self._empty_state, handler=self._open_roots_dialog
        )
        self._empty_secondary_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._empty_secondary_button.hide()
        empty_layout.addWidget(self._empty_secondary_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)
        self._stack.addWidget(self._empty_state)
        column.addWidget(self._stack, 1)
        self._stack.setCurrentWidget(self._empty_state)
        return column

    def _fit_sidebar_brand(self) -> None:
        """Step the brand title down TYPE_SCALE sizes until it fits the rail.

        polish_endfield() resets every label to its role font (18 / 800 for
        brandTitle), so this runs after polish passes.  In zh_CN and en the
        name fits at 18 px; the Japanese "メディアライブラリ" needs 15 px.
        """
        text = self._brand_title.text()
        chosen = ui_font(BRAND_TITLE_SIZES[-1], 800)
        for size in BRAND_TITLE_SIZES:
            font = ui_font(size, 800)
            if text_width(text, font) <= SIDEBAR_BRAND_TEXT_WIDTH:
                chosen = font
                break
        self._brand_title.setFont(chosen)

    # ------------------------------------------------------------------ detail dossier
    def _build_detail_panel(self, parent: QWidget) -> QFrame:
        panel = CornerPanel(parent, cut=18.0)
        panel.setObjectName("itemDetailPanel")
        panel.setFixedWidth(332)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(0)
        self._detail_stack = QStackedWidget(panel)
        self._detail_stack.setObjectName("detailStack")
        layout.addWidget(self._detail_stack)

        empty_page = QWidget(self._detail_stack)
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(12, 12, 12, 12)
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
        empty_layout.addSpacing(8)
        empty_layout.addWidget(self._detail_empty_text)
        empty_layout.addStretch(1)
        self._detail_stack.addWidget(empty_page)

        detail_view = QWidget(self._detail_stack)
        detail_view.setObjectName("detailView")
        detail_view_layout = QVBoxLayout(detail_view)
        detail_view_layout.setContentsMargins(0, 0, 0, 0)
        detail_view_layout.setSpacing(4)
        detail_scroll = QScrollArea(detail_view)
        detail_scroll.setObjectName("detailScroll")
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail_view_layout.addWidget(detail_scroll, 1)
        self._detail_scroll = detail_scroll
        detail_page = QWidget()
        detail_layout = QVBoxLayout(detail_page)
        detail_layout.setContentsMargins(0, 0, 4, 0)
        detail_layout.setSpacing(0)

        self._detail_cover = CoverLabel(detail_page)
        self._detail_cover.setObjectName("detailCover")
        self._detail_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail_cover.setFixedHeight(132)
        detail_layout.addWidget(self._detail_cover)
        detail_layout.addSpacing(16)

        self._detail_title = QLabel(detail_page)
        self._detail_title.setObjectName("detailTitle")
        self._detail_title.setWordWrap(True)
        self._detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_layout.addWidget(self._detail_title)
        self._detail_signal_bar = SignalBar(detail_page)
        self._detail_signal_bar.setObjectName("detailSignalBar")
        self._detail_signal_bar.setFixedHeight(3)
        detail_layout.addSpacing(4)
        detail_layout.addWidget(self._detail_signal_bar)
        detail_layout.addSpacing(8)

        self._rating_row_widget = QWidget(detail_page)
        rating_row = QHBoxLayout(self._rating_row_widget)
        rating_row.setContentsMargins(0, 0, 0, 0)
        rating_row.setSpacing(12)
        self._rating_label = QLabel(self._rating_row_widget)
        self._rating_label.setObjectName("detailKey")
        rating_row.addWidget(self._rating_label)
        self._rating_widget = StarRating(self._rating_row_widget)
        rating_row.addWidget(self._rating_widget)
        rating_row.addStretch(1)
        detail_layout.addWidget(self._rating_row_widget)
        detail_layout.addSpacing(12)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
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
        self._delete_bookmark_button = self._new_button(
            detail_page, "dangerButton", handler=self._delete_selected_bookmarks
        )
        self._delete_bookmark_button.hide()
        badge_row.addWidget(self._delete_bookmark_button)
        detail_layout.addLayout(badge_row)
        detail_layout.addSpacing(8)

        tool_row = QHBoxLayout()
        tool_row.setSpacing(8)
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
        self._more_button = self._new_button(
            detail_page, "miniButton", handler=self._show_detail_more_menu
        )
        self._more_button.setObjectName("miniButton")
        tool_row.addWidget(self._item_tags_button)
        tool_row.addWidget(self._metadata_button)
        tool_row.addWidget(self._refetch_metadata_button)
        tool_row.addWidget(self._more_button)
        tool_row.addStretch(1)
        detail_layout.addLayout(tool_row)
        detail_layout.addSpacing(12)

        detail_layout.addWidget(Hairline(detail_page))
        detail_layout.addSpacing(12)

        specs = (
            ("category", "library.detail.category"),
            ("meta", "library.detail.meta"),
            ("membership", "library.detail.membership"),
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
        # Each spec row is a two-column grid: the key column is sized per
        # language in DetailMixin._update_detail_key_column_width(); row
        # actions of the fields below sit on their own line under the value
        # so long labels ("Open folder" / "フォルダーを開く") never squeeze
        # the value or get clipped (RV-9).
        action_fields = {"executable", "game_activity", "root"}
        action_layouts: dict[str, QHBoxLayout] = {}
        action_widgets: dict[str, QWidget] = {}
        for index, (field, key) in enumerate(specs):
            field_widget = QWidget(detail_page)
            field_layout = QGridLayout(field_widget)
            field_layout.setContentsMargins(0, 0, 0, 0)
            field_layout.setHorizontalSpacing(S["md"])
            field_layout.setVerticalSpacing(S["sm"])
            key_label = QLabel(field_widget)
            key_label.setObjectName("detailKey")
            key_label.setProperty("translation_key", key)
            key_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            key_label.setFixedWidth(DETAIL_KEY_MIN_WIDTH)
            is_path = field in {"root", "location"}
            value_label = ElidedLabel(field_widget) if is_path else QLabel(field_widget)
            value_label.setObjectName("detailValue")
            if is_path:
                value_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            else:
                value_label.setWordWrap(True)
                value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field_layout.addWidget(key_label, 0, 0, Qt.AlignmentFlag.AlignTop)
            field_layout.addWidget(value_label, 0, 1)
            field_layout.setColumnStretch(1, 1)
            if field in action_fields:
                action_widget = QWidget(field_widget)
                action_row = QHBoxLayout(action_widget)
                action_row.setContentsMargins(0, 0, 0, 0)
                action_row.setSpacing(8)
                action_widget.hide()
                field_layout.addWidget(action_widget, 1, 1)
                action_widgets[field] = action_widget
                action_layouts[field] = action_row
            detail_layout.addWidget(field_widget)
            self._detail_field_widgets[field] = field_widget
            self._detail_key_labels[field] = key_label
            self._detail_values[field] = value_label
            if index < len(specs) - 1:
                detail_layout.addSpacing(8)

        for field in (
            "activity",
            "metadata",
            "tags",
            "description",
            "executable",
            "game_activity",
            "membership",
            "location",
        ):
            self._detail_field_widgets[field].hide()
        self._choose_exe_button = self._new_button(
            action_widgets["executable"],
            "miniButton",
            handler=self._choose_game_executable_clicked,
        )
        self._game_actions_button = self._new_button(
            action_widgets["executable"],
            "miniButton",
            handler=self._open_game_actions,
        )
        self._game_actions_button.hide()
        self._game_history_button = self._new_button(
            action_widgets["game_activity"],
            "miniButton",
            handler=self._open_game_history,
        )
        self._open_folder_button = self._new_button(
            action_widgets["root"],
            "miniButton",
            handler=self._open_current_item_folder,
        )
        self._open_folder_button.hide()
        self._detail_action_widgets = action_widgets
        self._detail_action_buttons: dict[str, list[QWidget]] = {
            "executable": [self._choose_exe_button, self._game_actions_button],
            "game_activity": [self._game_history_button],
            "root": [self._open_folder_button],
        }
        for field, action_row in action_layouts.items():
            for button in self._detail_action_buttons[field]:
                action_row.addWidget(button)
            action_row.addStretch(1)
        membership_label = self._detail_values["membership"]
        membership_label.setTextFormat(Qt.TextFormat.RichText)
        membership_label.setOpenExternalLinks(False)
        membership_label.linkActivated.connect(self._on_membership_link_activated)
        root_value_label = self._detail_values["root"]
        root_value_label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        root_value_label.customContextMenuRequested.connect(self._show_detail_path_menu)
        detail_layout.addStretch(1)
        detail_scroll.setWidget(detail_page)

        detail_footer = QWidget(detail_view)
        detail_footer.setObjectName("detailFooter")
        action_row = QHBoxLayout(detail_footer)
        action_row.setContentsMargins(0, 0, 4, 0)
        action_row.setSpacing(8)
        self._read_button = self._new_button(
            detail_footer, "primaryButton", handler=self._open_current_reader
        )
        self._read_button.hide()
        self._play_button = self._new_button(
            detail_footer, "primaryButton", handler=self._open_current_media
        )
        self._play_button.hide()
        self._favorite_button = self._new_button(
            detail_footer, "favoriteButton", handler=self._toggle_favorite
        )
        self._favorite_button.setCheckable(True)
        action_row.addWidget(self._read_button, 1)
        action_row.addWidget(self._play_button, 1)
        action_row.addWidget(self._favorite_button, 0)
        self._completion_button = self._new_button(
            detail_footer, "miniButton", handler=self._toggle_completion
        )
        self._completion_button.hide()
        action_row.addWidget(self._completion_button, 0)
        detail_view_layout.addWidget(Hairline(detail_view))
        detail_view_layout.addWidget(detail_footer)
        self._detail_footer = detail_footer
        self._detail_stack.addWidget(detail_view)
        self._detail_stack.setCurrentIndex(0)
        return panel
