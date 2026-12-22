"""The bilingual library window: folder scanning, grid, search, and details."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QWidget,
)

from .. import __version__
from ..bookmarks import Bookmark
from ..filters import SavedFilterService
from ..fingerprint_index import FingerprintRefreshReport
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryItem, LibraryStats, ScanReport
from ..metadata import (
    DlsiteMetadataSync,
)
from ..settings import DLSITE_SOURCE_ID, LIBRARY_VIEW_MODES
from ..tasks import LibraryWatcher, PendingTaskStore, TaskCenter
from ..undo import OperationReceipt
from .branding import make_app_icon
from .controllers import CatalogController
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_style import endfield_palette
from .endfield_widgets import ChamferButton
from .features.images import ImageBrowserWidget
from .features.mixed import MixedCollectionsPage
from .formatting import format_local_time, format_size
from .library_view import TABLE_COLUMNS, LibraryCardDelegate, LibraryListModel
from .main_window_actions import ActionsMixin
from .main_window_activity import ActivityMixin
from .main_window_catalog import CatalogMixin
from .main_window_chrome import (
    ALL_VIEW,
    BOOKMARKS,
    COVER_KEYS,
    MIXED_VIEW,
    NAV_ENTRIES,
    MainWindowChromeMixin,
)
from .main_window_detail import DetailMixin
from .main_window_drop import DropImportMixin
from .main_window_filters import FilterMixin
from .main_window_fulltext import FullTextMixin
from .main_window_games import GamesMixin, _ActiveGame
from .main_window_metadata import MetadataSyncMixin
from .main_window_scan import ScanMixin
from .main_window_session import SessionStateMixin
from .metadata_controller import MetadataController
from .settings_controller import SettingsController
from .settings_dialog import SettingsDialog
from .theme import set_active_theme

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)

__all__ = [
    "ALL_VIEW",
    "BOOKMARKS",
    "COVER_KEYS",
    "MIXED_VIEW",
    "NAV_ENTRIES",
    "MainWindow",
    "format_local_time",
    "format_size",
]


class MainWindow(
    MainWindowChromeMixin,
    DetailMixin,
    MetadataSyncMixin,
    ScanMixin,
    CatalogMixin,
    FilterMixin,
    FullTextMixin,
    GamesMixin,
    ActionsMixin,
    SessionStateMixin,
    DropImportMixin,
    ActivityMixin,
    QMainWindow,
):
    """Top-level library window with live language switching and search."""

    text_index_changed = Signal()

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self._context = context
        self._paths = context.paths
        self._library = context.library
        self._translator = context.translator
        self._settings_ctl = SettingsController(context, self)
        self._filter_service = SavedFilterService(context.database)
        self._t = context.translator.tr
        self._games = context.games
        self._metadata = context.metadata
        self._inbox = context.inbox
        self._tags = context.tags
        self._bookmarks = context.bookmarks
        self._fingerprints = context.fingerprints
        self._text_index = context.text_index
        self._catalog_ctl = CatalogController(context)

        self._current_category = ALL_VIEW
        self._current_item: LibraryItem | None = None
        self._scanning = False
        self._mixed_scanning = False
        self._last_mixed_report = None
        self._mixed_scan_error: str | None = None
        self._scan_started_once = False
        self._pending_rescan = False
        self._scan_error: str | None = None
        self._last_scan_report: ScanReport | None = None
        self._fingerprint_progress: tuple[int, int] | None = None
        self._last_fingerprint_report: FingerprintRefreshReport | None = None
        self._fingerprint_error: str | None = None
        self._auto_fingerprint_rerun = False
        self._text_index_running = False
        self._text_index_progress: tuple[int, int] | None = None
        self._text_index_progress_message = ""
        self._text_index_error: str | None = None
        self._text_index_cancelled = False
        self._text_index_report: object | None = None
        self._text_index_pending_after_scan = False
        self._text_index_pending_force = False
        self._dlsite_sync: DlsiteMetadataSync | None = getattr(context, "dlsite_sync", None)
        self._task_center = TaskCenter(self)
        self._watcher = LibraryWatcher(self)
        self._pending_task_store = PendingTaskStore(self._paths.data_dir / "pending_tasks.json")
        self._metadata_ctl = MetadataController(
            self._dlsite_sync, self._task_center, self._pending_task_store, self
        )
        self._nav_buttons: dict[str, ChamferButton] = {}
        self._detail_key_labels: dict[str, QLabel] = {}
        self._detail_values: dict[str, QLabel] = {}
        self._detail_field_widgets: dict[str, QWidget] = {}
        self._selection_sync_pending = False
        self._selected_tag_ids: list[int] = []
        self._tag_match_mode = "any"
        self._bookmark_map: dict[int, Bookmark] = {}
        self._favorites_only = False
        self._sort_key = "default"
        saved_view_mode = self._settings.library_view_mode
        self._catalog_view_mode = (
            saved_view_mode if saved_view_mode in LIBRARY_VIEW_MODES else "cards"
        )
        self._rating_min = 0
        self._year_from: int | None = None
        self._year_to: int | None = None
        self._creator_query = ""
        self._artists_query = ""
        self._voice_actors_query = ""
        self._availability_filter = "all"
        self._completion_filter = "all"
        self._reader_last_dir: str | None = None
        self._saved_filters: list = []
        self._catalog_stats: LibraryStats | None = None
        self._category_counts: dict[str, int] | None = None
        self._stats_dirty = True
        self._active_games: dict[int, _ActiveGame] = {}
        self._model = LibraryListModel(self)
        self._delegate = LibraryCardDelegate(self)
        self._delegate.thumbnails = getattr(context, "thumbnails", None)

        self.setWindowIcon(make_app_icon())
        set_active_theme(self._settings.theme)
        app = QApplication.instance()
        if app is not None:
            app.setPalette(endfield_palette(self._settings.theme))
        self.setMinimumSize(1120, 680)
        self.resize(1380, 860)
        self._image_page_instance: ImageBrowserWidget | None = None
        self._mixed_page_instance: MixedCollectionsPage | None = None
        self._init_session_state()
        self._build_ui()
        self._init_drop_import()
        self._init_activity_service()
        self._delegate.cover_ready.connect(self._list_view.viewport().update)
        self._restore_view_state()
        self._restore_session_state()
        self._rating_widget.valueChanged.connect(self._on_rating_changed)
        polish_endfield(self)
        self._settings_ctl.theme_changed.connect(self._apply_theme)
        self._task_center.scan_finished.connect(self._on_scan_finished)
        self._task_center.scan_failed.connect(self._on_scan_failed)
        self._task_center.scan_cancelled.connect(self._on_scan_cancelled)
        self._task_center.fingerprints_cancelled.connect(self._on_fingerprints_cancelled)
        self._task_center.fingerprints_started.connect(self._on_fingerprints_started)
        self._task_center.fingerprints_progress.connect(self._on_fingerprints_progress)
        self._task_center.fingerprints_finished.connect(self._on_fingerprints_finished)
        self._task_center.fingerprints_failed.connect(self._on_fingerprints_failed)
        self._task_center.job_event.connect(self._on_background_job_event)
        self._metadata_ctl.item_updated.connect(self._on_metadata_item_updated)
        self._metadata_ctl.progress_changed.connect(self._on_metadata_progress_changed)
        self._metadata_ctl.state_changed.connect(self._on_metadata_state_changed)
        self._metadata_ctl.finished.connect(self._on_metadata_sync_finished)
        self._watcher.changed.connect(self._start_scan)
        self._game_timer = QTimer(self)
        self._game_timer.setInterval(500)
        self._game_timer.timeout.connect(self._poll_games)
        self._translator.language_changed.connect(self._retranslate_ui)
        self._retranslate_ui()
        self._install_shortcuts()
        self._sync_library_watcher(force=True)
        self._context.startup_timing.setdefault("window_constructed", time.perf_counter())
        self._startup_phase = 0
        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self._advance_startup)

    @property
    def current_category(self) -> str:
        return self._current_category

    @property
    def _image_page(self) -> ImageBrowserWidget:
        """Build the image workspace only when it is first opened or restored."""
        page = self._image_page_instance
        if page is None:
            page = ImageBrowserWidget(self._context, self, defer_load=True)
            page.changed.connect(self._refresh_catalog_stats)
            page.detailItemChanged.connect(self._on_image_detail_item)
            self._stack.addWidget(page)
            polish_endfield(page)
            self._image_page_instance = page
        return page

    @property
    def _mixed_page(self) -> MixedCollectionsPage:
        """Build the mixed-collection workspace only when it is first opened."""
        page = self._mixed_page_instance
        if page is None:
            page = MixedCollectionsPage(self._context, self, defer_load=True)
            page.openLibraryItem.connect(self._open_item_action)
            page.scanRequested.connect(self._start_mixed_scan)
            self._stack.addWidget(page)
            polish_endfield(page)
            self._mixed_page_instance = page
        return page

    @property
    def _settings(self):
        return self._settings_ctl.settings

    @property
    def _settings_store(self):
        return self._settings_ctl.store

    @property
    def _metadata_sync_active(self) -> bool:
        return self._metadata_ctl.active

    @property
    def _metadata_sync_worker(self) -> object | None:
        return self._task_center.metadata_worker

    def _install_shortcuts(self) -> None:
        """Register window-local keyboard shortcuts for the main view."""
        self._shortcuts: list[QShortcut] = []

        def add(sequence: str, handler) -> None:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(lambda _sequence=None, callback=handler: callback())
            self._shortcuts.append(shortcut)

        add("Ctrl+F", self._focus_search)
        add("F5", self._start_scan)
        add("Ctrl+,", self._open_settings)
        for index, category in enumerate(NAV_ENTRIES, start=1):
            add(
                f"Ctrl+{index}",
                lambda _checked=False, value=category: self._on_category_clicked(value),
            )

    def _focus_search(self) -> None:
        self._search_input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._search_input.selectAll()

    def _show_receipt(
        self,
        receipt: OperationReceipt,
        retry: Callable[[], None] | None = None,
    ) -> None:
        if not hasattr(self, "_receipt_bar"):
            return
        self._last_receipt = receipt
        self._receipt_retry = retry
        self._receipt_bar.set_receipt(receipt, self._t)
        self._receipt_bar.show()
        self._position_receipt_bar()
        self._receipt_bar.raise_()

    def _dismiss_receipt(self) -> None:
        if hasattr(self, "_receipt_bar"):
            self._receipt_bar.hide()
        self._last_receipt = None
        self._receipt_retry = None

    def _retry_receipt(self) -> None:
        callback = self._receipt_retry
        if callback is None:
            return
        self._receipt_retry = None
        callback()

    def _undo_last_operation(self) -> None:
        outcome = self._context.undo.undo_latest()
        if not outcome.ok:
            if hasattr(self, "_receipt_bar"):
                self._receipt_bar.show_error(self._t(outcome.reason_key or "undo.error.changed"))
                self._position_receipt_bar()
            return
        self._dismiss_receipt()
        self._stats_dirty = True
        self._after_tag_change()
        if self._current_item is not None and hasattr(self, "_populate_detail_membership"):
            self._populate_detail_membership(
                self._current_item, self._current_category == BOOKMARKS
            )

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is getattr(self, "_stack", None) and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            self._position_selection_bar()
        return super().eventFilter(watched, event)

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self._context, self)
        exec_and_release(dialog)

    def _show_settings_error(self) -> None:
        key = self._settings_ctl.last_error_key or "error.title"
        QMessageBox.warning(self, self._translator.tr("error.title"), self._translator.tr(key))

    def set_language(self, language: str) -> bool:
        """Persist and apply a language; return False if saving failed."""
        if not self._settings_ctl.set_language(language):
            self._show_settings_error()
            return False
        return True

    def set_theme(self, theme: str) -> bool:
        """Persist and apply an appearance mode; return False if saving failed."""
        if not self._settings_ctl.set_theme(theme):
            self._show_settings_error()
            return False
        return True

    def _apply_theme(self, theme: str) -> None:
        set_active_theme(theme)
        app = QApplication.instance()
        if app is not None:
            app.setPalette(endfield_palette(theme))
        polish_endfield(self)
        # Painted chrome resolves its tokens at paint time; repaint everything.
        for widget in self.findChildren(QWidget):
            widget.update()
        if hasattr(self, "_list_view"):
            self._list_view.viewport().update()
        if self._current_item is not None:
            self._populate_detail(self._current_item)

    def set_network_settings(self, proxy_mode: str, proxy_url: str = "") -> bool:
        """Persist metadata proxy settings and apply them to the live client."""
        if not self._settings_ctl.set_network_settings(proxy_mode, proxy_url):
            self._show_settings_error()
            return False
        return True

    def set_watch_folders(self, enabled: bool) -> bool:
        if not self._settings_ctl.set_watch_folders(enabled):
            self._show_settings_error()
            return False
        self._sync_library_watcher(force=True)
        return True

    def set_auto_build_fingerprints(self, enabled: bool) -> bool:
        """Persist the automatic fingerprint preference and apply it immediately."""
        if not self._settings_ctl.set_auto_build_fingerprints(enabled):
            self._show_settings_error()
            return False
        if not enabled:
            self._auto_fingerprint_rerun = False
            self._task_center.cancel_fingerprints()
        elif not self._scanning:
            self._maybe_start_auto_fingerprints()
        return True

    def set_local_metadata_enabled(self, enabled: bool) -> bool:
        """Persist the local metadata switch; probes read it on every open."""
        if not self._settings_ctl.set_local_metadata_enabled(enabled):
            self._show_settings_error()
            return False
        return True

    def set_online_metadata_sources(
        self, enabled_sources: list[str] | tuple[str, ...], tmdb_api_key: str
    ) -> bool:
        """Persist online source switches and the TMDB credential."""
        if not self._settings_ctl.set_online_metadata_sources(enabled_sources, tmdb_api_key):
            self._show_settings_error()
            return False
        self._apply_dlsite_online_source_setting()
        return True

    def _dlsite_online_enabled(self) -> bool:
        """True while the DLsite switch allows online metadata fetching."""
        return DLSITE_SOURCE_ID in self._settings.online_metadata_sources

    def _apply_dlsite_online_source_setting(self) -> None:
        """Apply a saved DLsite switch: refresh buttons and stop an in-flight sync."""
        if not self._dlsite_online_enabled() and self._metadata_ctl.active:
            # Cooperative cancel: the worker stops at the next item boundary. The
            # HTTP request already in flight may finish, but no further target is
            # started and a late answer is not applied.
            self._metadata_ctl.cancel()
        self._update_metadata_action_buttons()

    def _retranslate_ui(self, _language: str | None = None) -> None:
        t = self._t
        language = self._translator.language
        font_changed = getattr(self, "_font_language", None) != language
        if font_changed:
            from PySide6.QtWidgets import QApplication

            from .theme import apply_app_language

            apply_app_language(QApplication.instance(), language)
            self._font_language = language
        self.setWindowTitle(t("app.name"))
        self._brand_title.setText(t("app.name"))
        self._brand_tagline.setText(t("app.tagline"))
        self._section_label.setText(t("nav.browse"))
        self._sidebar_group_labels["organize"].setText(t("nav.organize"))
        for index, category in enumerate(NAV_ENTRIES, start=1):
            label_key = {
                MIXED_VIEW: "nav.collections",
            }.get(category, f"nav.{category}")
            label = t(label_key)
            button = self._nav_buttons[category]
            visible_label = label.replace("&", "&&")
            button.setText(f"{index:02d}     {visible_label}")
            button.setAccessibleName(label)
            tooltip = t("nav.shortcut_tooltip", label=label, shortcut=index)
            if category == MIXED_VIEW:
                tooltip = f"{tooltip}\n{t('nav.collections_tooltip')}"
            button.setToolTip(tooltip)
        self._note_title.setText(t("sidebar.note.title"))
        self._note_body.setText(t("sidebar.note.body"))
        self._sidebar_stage.setText(t("sidebar.stage", version=__version__))
        self._eyebrow.setText(t("stage.badge", version=__version__))
        self._page_title.setText(t(f"nav.{self._current_category}"))
        self._settings_button.setText(t("settings.open_button"))
        self._settings_button.setAccessibleName(t("settings.open_button"))
        self._settings_button.setToolTip(t("settings.open_tooltip"))
        self._update_search_placeholder()
        self._search_input.setAccessibleName(t("library.search.accessible"))
        self._search_input.setToolTip(t("library.search.tooltip"))
        self._fulltext_search_button.setText(t("library.search.fulltext_button"))
        self._fulltext_search_button.setAccessibleName(t("library.search.fulltext_button"))
        self._fulltext_search_button.setToolTip(t("library.search.fulltext_button_tooltip"))
        self._sidebar_index_button.setText(t("sidebar.index.link"))
        self._sidebar_index_button.setAccessibleName(t("sidebar.index.link"))
        self._sidebar_index_button.setToolTip(t("sidebar.index.tooltip"))
        tools_label = t("tools.label")
        self._tools_button.setText(f"{tools_label} ▾")
        self._tools_button.setAccessibleName(tools_label)
        self._tools_button.setToolTip(tools_label)
        for group_key, section_action in self._tools_section_actions.items():
            section_action.setText(t(f"tools.group.{group_key}"))
        self._manage_action.setText(t("library.roots.button"))
        self._maintenance_action.setText(t("maintenance.button"))
        self._maintenance_action.setToolTip(t("maintenance.button_tooltip"))
        self._import_preview_action.setText(t("import_preview.button"))
        self._import_preview_action.setToolTip(t("import_preview.button_tooltip"))
        self._collections_action.setText(t("collections.button"))
        self._collections_action.setToolTip(t("collections.button_tooltip"))
        self._tag_manager_action.setText(t("tag.manage.button"))
        self._tag_manager_action.setToolTip(t("tag.manage.button"))
        self._metadata_health_action.setText(t("health.button"))
        self._metadata_health_action.setToolTip(t("health.button_tooltip"))
        self._reader_action.setText(t("reader.button"))
        self._reader_action.setToolTip(t("reader.button_tooltip"))
        self._fulltext_search_action.setText(t("fulltext.tool"))
        self._fulltext_search_action.setToolTip(t("fulltext.tool_tooltip"))
        self._duplicates_action.setText(t("tools.duplicates"))
        self._duplicates_action.setToolTip(t("tools.duplicates_tooltip"))
        self._similar_images_action.setText(t("tools.similar_images"))
        self._similar_images_action.setToolTip(t("tools.similar_images_tooltip"))
        self._update_continue_controls()
        self._read_button.setText(t("reader.open_button"))
        self._read_button.setToolTip(t("reader.open_tooltip"))
        self._read_button.setAccessibleName(t("reader.open_tooltip"))
        self._update_detail_toggle_text()
        self._new_bookmark_button.setText(t("bookmark.button.new"))
        self._new_bookmark_button.setAccessibleName(t("bookmark.button.new"))
        self._delete_bookmark_button.setText(t("bookmark.button.delete"))
        self._favorites_only_button.setText(t("favorite.filter.button"))
        self._favorites_only_button.setAccessibleName(t("favorite.filter.button"))
        self._favorites_only_button.setToolTip(t("favorite.filter.tooltip"))
        self._saved_filters_button.setText(t("filter.saved.button"))
        self._saved_filters_button.setAccessibleName(t("filter.saved.accessible"))
        self._saved_filters_button.setToolTip(
            t("filter.saved.tooltip", count=len(self._saved_filters))
        )
        self._sort_label.setText(t("sort.label"))
        self._sort_combo.setAccessibleName(t("sort.label"))
        self._view_cards_button.setText(t("library.view.cards"))
        self._view_cards_button.setAccessibleName(t("library.view.cards_accessible"))
        self._view_cards_button.setToolTip(t("library.view.cards_tooltip"))
        self._view_compact_button.setText(t("library.view.compact"))
        self._view_compact_button.setAccessibleName(t("library.view.compact_accessible"))
        self._view_compact_button.setToolTip(t("library.view.compact_tooltip"))
        self._sync_view_toggle()
        self._rating_label.setText(t("library.detail.rating"))
        self._rating_widget.setAccessibleName(t("library.detail.rating"))
        self._bookmark_edit_button.setText(t("bookmark.button.edit"))
        self._item_tags_button.setText(t("tag.assign.button"))
        self._detail_empty_title.setText(t("library.detail.prompt_title"))
        self._detail_empty_text.setText(t("library.detail.prompt_text"))
        self._metadata_button.setText(t("metadata.button"))
        for _field, key_label in self._detail_key_labels.items():
            key_label.setText(t(str(key_label.property("translation_key"))))
        self._delegate.set_texts(
            category_labels={
                category: t(f"nav.{category}")
                for category in (*FOLDER_CATEGORIES, MIXED_VIEW, BOOKMARKS, INBOX_CATEGORY)
            },
            cover_labels={
                **{category: t(COVER_KEYS[category]) for category in FOLDER_CATEGORIES},
                MIXED_VIEW: t("library.cover.mixed"),
                BOOKMARKS: t("bookmark.cover"),
                INBOX_CATEGORY: t("inbox.cover"),
            },
            status_labels={
                "offline": t("library.status.offline"),
                "missing": t("library.status.missing"),
            },
            folder_label=t("library.kind.folder"),
        )
        self._model.set_texts(
            headers=tuple(t(f"library.compact.col.{column}") for column in TABLE_COLUMNS),
            category_labels={
                category: t(f"nav.{category}")
                for category in (*FOLDER_CATEGORIES, MIXED_VIEW, BOOKMARKS, INBOX_CATEGORY)
            },
            status_labels={
                "available": t("library.status.available"),
                "offline": t("library.status.offline"),
                "missing": t("library.status.missing"),
            },
            favorite_accessible_yes=t("library.compact.favorite_yes"),
            favorite_accessible_no=t("library.compact.favorite_no"),
            unrated_accessible=t("library.compact.unrated"),
            sort_tooltip=t("library.compact.sort_tooltip"),
        )
        self._move_history_button.setText(t("inbox.history.button"))
        self._move_history_button.setToolTip(t("inbox.history.button"))
        self._update_scan_button()
        self._update_activity_entry()
        self._update_scan_status_label()
        self._update_text_index_ui()
        if self._metadata_ctl.active:
            self._update_metadata_progress_label()
        self._update_game_status_label()
        self._update_tag_filter_ui()
        if self._last_receipt is not None and hasattr(self, "_receipt_bar"):
            self._receipt_bar.set_receipt(self._last_receipt, t)
            self._position_receipt_bar()
        if font_changed:
            from .endfield_polish import polish_endfield

            polish_endfield(self)
        self._reload_items(preserve_selection=True)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._startup_phase != 0:
            return
        self._startup_phase = 1
        self._set_session_ready()
        self._context.startup_timing.setdefault("shown", time.perf_counter())
        self._startup_timer.start(0)

    def _advance_startup(self) -> None:
        if self._startup_phase == 1:
            self._startup_phase = 2
            self._context.startup_timing.setdefault("first_frame", time.perf_counter())
            self._log_startup_timing()
            # Let the first frame paint before heavy disk/index work begins.
            self._startup_timer.start(50)
            return
        if self._startup_phase == 2:
            self._startup_phase = 3
            self._context.startup_timing.setdefault("background_started", time.perf_counter())
            self._start_scan()
            self._start_mixed_scan()

    def _log_startup_timing(self) -> None:
        timing = self._context.startup_timing
        process = timing.get("process_started")
        if process is None:
            return
        bootstrap_done = timing.get("bootstrap_finished", process)
        window_done = timing.get("window_constructed", bootstrap_done)
        shown = timing.get("shown", window_done)
        first_frame = timing.get("first_frame", shown)
        logger.info(
            "Startup timing: process->bootstrap %.3fs, bootstrap->window %.3fs, "
            "window->show %.3fs, show->first_frame %.3fs, total %.3fs",
            bootstrap_done - process,
            window_done - bootstrap_done,
            shown - window_done,
            first_frame - shown,
            first_frame - process,
        )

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
        self._flush_session_state_on_close()
        self._startup_timer.stop()
        self._task_center.shutdown()
        self._watcher.stop()
        super().closeEvent(event)
