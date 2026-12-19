"""The bilingual library window: folder scanning, grid, search, and details."""

from __future__ import annotations

import html
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QPixmap,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QWidget,
)

from .. import __version__
from ..bookmarks import Bookmark, BookmarkError
from ..filters import FilterError, LibraryFilterState, SavedFilterService
from ..fingerprint_index import FingerprintRefreshReport
from ..games import (
    DEFAULT_TRACKING_MODE,
    GameError,
    GameProcessSession,
    LaunchTarget,
    count_processes_by_name,
    count_processes_in_directory,
    is_game_launch_candidate,
    launch_game_process,
    list_processes,
)
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryItem, LibraryStats, ScanReport
from ..media_files import (
    TRACKED_CATEGORIES,
    discover_media_files,
    is_item_action_available,
    media_action,
)
from ..metadata import (
    DlsiteMetadataSync,
    DlsiteSyncReport,
    EffectiveMetadata,
)
from ..settings import DLSITE_SOURCE_ID
from ..tagging import TAG_KINDS, ItemTag
from ..tasks import LibraryWatcher, PendingTaskStore, TaskCenter
from ..tasks.jobs import JobEvent, JobSpec
from .bookmark_dialog import BookmarkDialog, bookmark_error_text
from .branding import make_app_icon
from .collections_dialog import CollectionsDialog
from .continue_watching_dialog import ContinueWatchingDialog
from .controllers import CatalogController
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_style import endfield_palette
from .endfield_widgets import ChamferButton
from .features.images import ImageBrowserWidget
from .features.mixed import MixedCollectionsPage
from .features.storage import DuplicatesDialog
from .formatting import format_clock, format_local_time, format_size
from .game_actions_dialog import GameActionsDialog
from .game_history_dialog import GameHistoryDialog
from .image_viewer import ImageViewerDialog
from .import_preview_dialog import ImportPreviewDialog
from .library_view import LibraryCardDelegate, LibraryListModel
from .main_window_chrome import (
    ALL_VIEW,
    BOOKMARKS,
    COVER_KEYS,
    MIXED_VIEW,
    NAV_ENTRIES,
    MainWindowChromeMixin,
)
from .maintenance_dialog import MaintenanceDialog
from .metadata_batch_dialog import MetadataBatchDialog
from .metadata_controller import MetadataController
from .metadata_dialog import MetadataDialog
from .metadata_health_dialog import MetadataHealthDialog
from .move_dialog import MoveDialog
from .move_history_dialog import MoveHistoryDialog
from .player_dialog import PlayerDialog
from .reader_dialog import ReaderDialog
from .roots_dialog import RootsDialog
from .settings_controller import SettingsController
from .settings_dialog import SettingsDialog
from .tag_manager_dialog import TagManagerDialog
from .tag_picker_dialog import TagAssignmentDialog, TagFilterDialog
from .theme import set_active_theme

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _ActiveGame:
    item_id: int
    title: str
    started_at: str
    started_monotonic: float
    executable_relative_path: str | None
    process: GameProcessSession
    tracking_mode: str = DEFAULT_TRACKING_MODE
    action_id: int | None = None
    action_name: str | None = None
    executable_name: str = ""
    tracking_directory: str | None = None

    def elapsed(self) -> float:
        return max(0.0, time.monotonic() - self.started_monotonic)


class MainWindow(MainWindowChromeMixin, QMainWindow):
    """Top-level library window with live language switching and search."""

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
        self._build_ui()
        self._image_page = ImageBrowserWidget(context, self)
        self._image_page.changed.connect(self._refresh_catalog_stats)
        self._image_page.detailItemChanged.connect(self._on_image_detail_item)
        self._mixed_page = MixedCollectionsPage(context, self)
        self._mixed_page.openLibraryItem.connect(self._open_item_action)
        self._mixed_page.scanRequested.connect(self._start_mixed_scan)
        self._stack.addWidget(self._image_page)
        self._stack.addWidget(self._mixed_page)
        self._restore_view_state()
        self._rating_widget.valueChanged.connect(self._on_rating_changed)
        polish_endfield(self)
        self._settings_ctl.theme_changed.connect(self._apply_theme)
        self._task_center.scan_finished.connect(self._on_scan_finished)
        self._task_center.scan_failed.connect(self._on_scan_failed)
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
        self._center_on_screen()
        QTimer.singleShot(0, self._start_scan)
        QTimer.singleShot(0, self._start_mixed_scan)

    @property
    def current_category(self) -> str:
        return self._current_category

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

    # ------------------------------------------------------------------ settings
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

    # ------------------------------------------------------------------ view state / filters
    def _restore_view_state(self) -> None:
        state = self._settings.view_state
        if state.category in NAV_ENTRIES:
            self._current_category = state.category
        self._selected_tag_ids = list(state.tags)
        self._tag_match_mode = state.tag_match
        self._favorites_only = state.favorites_only
        self._rating_min = state.rating_min
        self._year_from = state.year_from
        self._year_to = state.year_to
        self._creator_query = state.creator
        self._artists_query = state.artists
        self._voice_actors_query = state.voice_actors
        self._availability_filter = state.availability
        self._completion_filter = state.completion
        self._sort_key = state.sort
        self._saved_filters = self._filter_service.list_filters()
        self._nav_buttons[self._current_category].setChecked(True)

    def _advanced_filter_active(self) -> bool:
        return bool(
            self._rating_min > 0
            or self._year_from is not None
            or self._year_to is not None
            or self._creator_query
            or self._artists_query
            or self._voice_actors_query
            or self._availability_filter != "all"
            or self._completion_filter != "all"
        )

    def _advanced_filter_count(self) -> int:
        return sum(
            (
                self._rating_min > 0,
                self._year_from is not None or self._year_to is not None,
                bool(self._creator_query),
                bool(self._artists_query),
                bool(self._voice_actors_query),
                self._availability_filter != "all",
                self._completion_filter != "all",
            )
        )

    def _current_filter_state(self) -> LibraryFilterState:
        return LibraryFilterState(
            category=self._current_category,
            tags=tuple(self._selected_tag_ids),
            tag_match=self._tag_match_mode,
            favorites_only=self._favorites_only,
            rating_min=self._rating_min,
            year_from=self._year_from,
            year_to=self._year_to,
            creator=self._creator_query,
            artists=self._artists_query,
            voice_actors=self._voice_actors_query,
            availability=self._availability_filter,
            completion=self._completion_filter,
            sort=self._sort_key,
        )

    def _persist_view_state(self) -> None:
        if not self._settings_ctl.set_view_state(self._current_filter_state()):
            logger.warning("Could not persist view state (%s)", self._settings_ctl.last_error_key)

    def _apply_filter_state(self, state: LibraryFilterState) -> None:
        state = LibraryFilterState.from_dict(state.to_dict())
        if state.category in NAV_ENTRIES:
            self._current_category = state.category
        valid_ids = {tag.id for tag in self._tags.list_tags()}
        self._selected_tag_ids = [tag_id for tag_id in state.tags if tag_id in valid_ids]
        self._tag_match_mode = state.tag_match
        self._favorites_only = state.favorites_only
        self._rating_min = state.rating_min
        self._year_from = state.year_from
        self._year_to = state.year_to
        self._creator_query = state.creator
        self._artists_query = state.artists
        self._voice_actors_query = state.voice_actors
        self._availability_filter = state.availability
        self._completion_filter = state.completion
        self._sort_key = state.sort
        self._nav_buttons[self._current_category].setChecked(True)
        self._retranslate_ui()
        self._persist_view_state()

    def _reload_saved_filters(self) -> None:
        try:
            self._saved_filters = self._filter_service.list_filters()
        except Exception:
            logger.exception("Could not list saved filters")
            self._saved_filters = []

    def _save_current_filter(self, name: str | None = None) -> object | None:
        if not self._is_filter_view():
            return None
        if name is None:
            name, accepted = QInputDialog.getText(
                self,
                self._t("filter.saved.save_title"),
                self._t("filter.saved.name_prompt"),
            )
            if not accepted:
                return None
        try:
            saved = self._filter_service.save_filter(name, self._current_filter_state())
        except FilterError as exc:
            QMessageBox.warning(self, self._t("filter.saved.save_title"), str(exc))
            return None
        self._reload_saved_filters()
        self._retranslate_ui()
        return saved

    def _load_saved_filter(self, filter_id: int) -> None:
        try:
            saved = self._filter_service.get_filter(filter_id)
        except FilterError:
            self._reload_saved_filters()
            self._retranslate_ui()
            return
        self._apply_filter_state(saved.state)

    def _delete_saved_filter(self, filter_id: int) -> None:
        self._filter_service.delete_filter(filter_id)
        self._reload_saved_filters()
        self._retranslate_ui()

    def _show_saved_filters_menu(self) -> None:
        self._reload_saved_filters()
        menu = QMenu(self)
        if not self._saved_filters:
            action = menu.addAction(self._t("filter.saved.empty"))
            action.setEnabled(False)
        else:
            for saved in self._saved_filters:
                action = menu.addAction(saved.name)
                action.triggered.connect(
                    lambda checked=False, filter_id=saved.id: self._load_saved_filter(filter_id)
                )
        menu.addSeparator()
        save_action = menu.addAction(self._t("filter.saved.save_current"))
        save_action.setEnabled(self._is_filter_view())
        save_action.triggered.connect(lambda: self._save_current_filter())
        if self._saved_filters:
            delete_menu = menu.addMenu(self._t("filter.saved.delete"))
            for saved in self._saved_filters:
                action = delete_menu.addAction(saved.name)
                action.triggered.connect(
                    lambda checked=False, filter_id=saved.id: self._delete_saved_filter(filter_id)
                )
        menu.exec(
            self._saved_filters_button.mapToGlobal(self._saved_filters_button.rect().bottomLeft())
        )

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
        tools_label = t("tools.label")
        self._tools_button.setText(f"{tools_label} ▾")
        self._tools_button.setAccessibleName(tools_label)
        self._tools_button.setToolTip(tools_label)
        self._manage_action.setText(t("library.roots.button"))
        self._maintenance_action.setText(t("maintenance.button"))
        self._maintenance_action.setToolTip(t("maintenance.button_tooltip"))
        self._import_preview_action.setText(t("import_preview.button"))
        self._import_preview_action.setToolTip(t("import_preview.button_tooltip"))
        self._collections_action.setText(t("collections.button"))
        self._collections_action.setToolTip(t("collections.button_tooltip"))
        self._reader_action.setText(t("reader.button"))
        self._reader_action.setToolTip(t("reader.button_tooltip"))
        self._duplicates_action.setText(t("tools.duplicates"))
        self._duplicates_action.setToolTip(t("tools.duplicates_tooltip"))
        self._continue_watching_button.setText(t("continue.watching.button"))
        self._continue_watching_button.setAccessibleName(t("continue.watching.button"))
        self._continue_watching_button.setToolTip(t("continue.watching.button_tooltip"))
        self._update_detail_toggle_text()
        self._tag_manager_button.setText(t("tag.manage.button"))
        self._bulk_tags_button.setToolTip(t("tag.bulk.tooltip"))
        self._new_bookmark_button.setText(t("bookmark.button.new"))
        self._delete_bookmark_button.setText(t("bookmark.button.delete"))
        self._favorites_only_button.setText(t("favorite.filter.button"))
        self._favorites_only_button.setToolTip(t("favorite.filter.tooltip"))
        self._saved_filters_button.setText(t("filter.saved.button"))
        self._saved_filters_button.setAccessibleName(t("filter.saved.accessible"))
        self._saved_filters_button.setToolTip(
            t("filter.saved.tooltip", count=len(self._saved_filters))
        )
        self._sort_label.setText(t("sort.label"))
        self._sort_combo.setAccessibleName(t("sort.label"))
        self._rating_label.setText(t("library.detail.rating"))
        self._rating_widget.setAccessibleName(t("library.detail.rating"))
        self._bookmark_edit_button.setText(t("bookmark.button.edit"))
        self._tag_filter_change_button.setText(t("tag.filter.change_button"))
        self._tag_filter_clear_button.setText(t("tag.filter.clear_button"))
        self._item_tags_button.setText(t("tag.assign.button"))
        self._detail_empty_title.setText(t("library.detail.prompt_title"))
        self._detail_empty_text.setText(t("library.detail.prompt_text"))
        self._metadata_button.setText(t("metadata.button"))
        self._metadata_group_label.setText(t("metadata.group"))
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
        self._move_history_button.setText(t("inbox.history.button"))
        self._move_history_button.setToolTip(t("inbox.history.button"))
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._metadata_ctl.active:
            self._update_metadata_progress_label()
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
        self._tools_button.setEnabled(not self._scanning)
        for action in self._tool_actions:
            action.setEnabled(not self._scanning)

    def _scan_status_text(self) -> str:
        t = self._t
        ctl = self._metadata_ctl
        if self._scanning:
            return t("library.scan.scanning")
        if self._scan_error is not None:
            return t("library.scan.failed", detail=self._scan_error)
        report = self._last_scan_report
        if report is None:
            if self._mixed_scanning:
                return t("library.scan.mixed_scanning")
            if self._mixed_scan_error is not None:
                return t("library.scan.mixed_failed", detail=self._mixed_scan_error)
            return ""
        if not report.roots:
            return t("library.scan.no_roots")
        parts = [t("library.scan.items", count=report.indexed_count)]
        if report.offline_count:
            parts.append(t("library.scan.offline", count=report.offline_count))
        if report.error_count:
            parts.append(t("library.scan.errors", count=report.error_count))
        if ctl.active:
            parts.append(
                t(
                    "library.scan.metadata_progress",
                    done=ctl.done,
                    total=ctl.total,
                )
            )
        elif ctl.summary_visible:
            summary_key = (
                "library.scan.metadata_stopped"
                if ctl.stop_reason in {"rate_limited", "blocked"}
                else "library.scan.metadata_done"
            )
            parts.append(
                t(
                    summary_key,
                    updated=ctl.updated,
                    failed=ctl.failed,
                )
            )
        if self._task_center.fingerprint_active:
            done, total = self._fingerprint_progress or (0, 0)
            parts.append(t("library.scan.fingerprints_progress", done=done, total=total))
        elif self._fingerprint_error is not None:
            parts.append(t("library.scan.fingerprints_failed"))
        elif self._last_fingerprint_report is not None and (
            self._last_fingerprint_report.succeeded or self._last_fingerprint_report.failed
        ):
            parts.append(
                t(
                    "library.scan.fingerprints_done",
                    succeeded=self._last_fingerprint_report.succeeded,
                    failed=self._last_fingerprint_report.failed,
                )
            )
        if self._mixed_scanning:
            parts.append(t("library.scan.mixed_scanning"))
        elif self._mixed_scan_error is not None:
            parts.append(t("library.scan.mixed_failed", detail=self._mixed_scan_error))
        if self._last_mixed_report is not None and self._last_mixed_report.changed:
            parts.append(
                t(
                    "library.scan.mixed_done",
                    created=self._last_mixed_report.created,
                    updated=self._last_mixed_report.updated,
                    removed=self._last_mixed_report.removed,
                )
            )
        return t("library.scan.prefix") + " / ".join(parts)

    def _sync_library_watcher(self, *, force: bool = False) -> None:
        if not hasattr(self, "_watcher"):
            return
        try:
            roots = self._library.list_roots()
        except Exception:
            logger.exception("Could not read library roots for the folder watcher")
            return
        paths = [root.resolved_root for root in roots if root.resolved_root is not None]
        self._watcher.set_enabled(self._settings.watch_folders, paths, force=force)

    def _start_scan(self) -> None:
        if self._scanning:
            self._pending_rescan = True
            return
        self._scanning = True
        self._scan_started_once = True
        self._pending_rescan = False
        self._scan_error = None
        if not self._metadata_ctl.active:
            self._metadata_ctl.clear_summary()
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if not self._task_center.start_scan(self._library):
            self._scanning = False
            self._update_scan_button()
            self._scan_status_label.setText(self._scan_status_text())
        self._start_mixed_scan()

    def _start_mixed_scan(self) -> None:
        if getattr(self, "_mixed_scanning", False):
            return
        self._mixed_scanning = True
        self._mixed_scan_error = None
        self._scan_status_label.setText(self._scan_status_text())

        def runner(ctx) -> object:
            return self._context.mixed.scan(is_cancelled=ctx.is_cancelled)

        if not self._task_center.start_job(
            JobSpec("scan:mixed", "mixed_scan", runner, group="heavy_disk")
        ):
            self._mixed_scanning = False
            self._scan_status_label.setText(self._scan_status_text())

    def _on_background_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.key != "scan:mixed":
            return
        if event.event == "finished":
            self._mixed_scanning = False
            self._last_mixed_report = event.result
            self._mixed_scan_error = None
            self._stats_dirty = True
            self._scan_status_label.setText(self._scan_status_text())
            self._apply_catalog_stats()
            if self._current_category == MIXED_VIEW:
                self._mixed_page.refresh(self._search_input.text())
            elif self._current_category == "images":
                self._image_page.refresh(self._search_input.text())
        elif event.event in ("failed", "cancelled"):
            self._mixed_scanning = False
            self._mixed_scan_error = (
                event.error if event.event == "failed" else self._t("library.scan.mixed_cancelled")
            )
            self._scan_status_label.setText(self._scan_status_text())

    def _on_scan_finished(self, report: object) -> None:
        if not isinstance(report, ScanReport):
            self._on_scan_failed("Unexpected scan result")
            return
        self._scanning = False
        self._last_scan_report = report
        self._scan_error = None
        self._stats_dirty = True
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        self._reload_items(preserve_selection=True)
        self._update_metadata_action_buttons()
        self._sync_library_watcher(force=True)
        if self._pending_rescan:
            self._pending_rescan = False
            self._start_scan()
            return
        self._maybe_start_auto_fingerprints()

    def _on_scan_failed(self, message: str) -> None:
        self._scanning = False
        self._scan_error = message
        self._stats_dirty = True
        self._update_scan_button()
        self._scan_status_label.setText(self._scan_status_text())
        if self._current_item is None:
            self._reload_items(preserve_selection=True)
        if self._pending_rescan:
            self._pending_rescan = False
            self._start_scan()

    # ------------------------------------------------------------------ automatic fingerprints
    def _maybe_start_auto_fingerprints(self) -> None:
        """Start a background fingerprint refresh after catalog data changed."""
        if not self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            return
        if not self._task_center.start_fingerprints(self._fingerprints):
            # Usually another fingerprint job is still running; retry once it ends.
            self._auto_fingerprint_rerun = True
            return
        self._auto_fingerprint_rerun = False

    def _on_fingerprints_started(self) -> None:
        self._fingerprint_progress = (0, 0)
        self._fingerprint_error = None
        self._last_fingerprint_report = None
        self._scan_status_label.setText(self._scan_status_text())

    def _on_fingerprints_progress(self, done: int, total: int) -> None:
        self._fingerprint_progress = (int(done), int(total))
        self._scan_status_label.setText(self._scan_status_text())

    def _on_fingerprints_finished(self, report: object) -> None:
        self._fingerprint_progress = None
        if isinstance(report, FingerprintRefreshReport):
            self._last_fingerprint_report = report
            self._fingerprint_error = None
        else:
            self._last_fingerprint_report = None
            self._fingerprint_error = "Unexpected fingerprint result"
            logger.warning("Unexpected automatic fingerprint refresh result: %r", report)
        self._scan_status_label.setText(self._scan_status_text())
        if self._auto_fingerprint_rerun and self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            self._maybe_start_auto_fingerprints()

    def _on_fingerprints_failed(self, message: str) -> None:
        self._fingerprint_progress = None
        self._fingerprint_error = message or "Fingerprint refresh failed"
        self._last_fingerprint_report = None
        logger.warning("Automatic fingerprint refresh failed: %s", message)
        self._scan_status_label.setText(self._scan_status_text())
        if self._auto_fingerprint_rerun and self._settings.auto_build_fingerprints:
            self._auto_fingerprint_rerun = False
            self._maybe_start_auto_fingerprints()

    # ------------------------------------------------------------------ DLsite metadata actions
    def _update_metadata_action_buttons(self) -> None:
        if not hasattr(self, "_fetch_new_metadata_button"):
            return
        sync = self._dlsite_sync
        ctl = self._metadata_ctl
        show_actions = self._is_library_view()
        self._metadata_actions_bar.setVisible(show_actions)
        self._batch_metadata_button.setVisible(show_actions)
        self._metadata_health_button.setVisible(show_actions)
        self._batch_metadata_button.setText(self._t("metadata.batch.button"))
        self._batch_metadata_button.setToolTip(self._t("metadata.batch.button_tooltip"))
        self._metadata_health_button.setText(self._t("health.button"))
        self._metadata_health_button.setToolTip(self._t("health.button_tooltip"))
        if not show_actions:
            self._fetch_new_metadata_button.hide()
            self._fetch_all_metadata_button.hide()
            self._retry_failed_metadata_button.hide()
            self._update_refetch_button()
            return
        if sync is None or not self._dlsite_online_enabled():
            # "Sync is not configured" and "the user switched DLsite online
            # fetching off" share the same quiet state; local RJ recognition
            # lives in the metadata dialog and is deliberately unaffected.
            self._fetch_new_metadata_button.hide()
            self._fetch_all_metadata_button.hide()
            self._retry_failed_metadata_button.hide()
            self._update_refetch_button()
            return
        try:
            new_count = len(ctl.new_targets())
            all_count = len(ctl.all_targets())
            pending_count = ctl.pending_count()
        except Exception:
            logger.exception("Could not count DLsite metadata targets")
            new_count = all_count = pending_count = 0
        t = self._t
        active = ctl.active
        self._fetch_new_metadata_button.setText(t("metadata.fetch.new_button", count=new_count))
        self._fetch_new_metadata_button.setToolTip(t("metadata.fetch.new_tooltip"))
        self._fetch_new_metadata_button.setEnabled(not active and new_count > 0)
        self._fetch_all_metadata_button.setText(t("metadata.fetch.all_button", count=all_count))
        self._fetch_all_metadata_button.setToolTip(t("metadata.fetch.all_tooltip"))
        self._fetch_all_metadata_button.setEnabled(not active and all_count > 0)
        self._fetch_new_metadata_button.show()
        self._fetch_all_metadata_button.show()
        self._retry_failed_metadata_button.setText(
            t("metadata.retry.pending_button", count=pending_count)
        )
        self._retry_failed_metadata_button.setToolTip(t("metadata.retry.pending_tooltip"))
        self._retry_failed_metadata_button.setEnabled(not active and pending_count > 0)
        self._retry_failed_metadata_button.setVisible(pending_count > 0)
        self._update_refetch_button()

    def _update_refetch_button(self) -> None:
        if not hasattr(self, "_refetch_metadata_button"):
            return
        item = self._current_item
        sync = self._dlsite_sync
        ctl = self._metadata_ctl
        eligible = False
        if (
            item is not None
            and sync is not None
            and self._dlsite_online_enabled()
            and self._is_library_view()
        ):
            try:
                eligible = ctl.target_for_item(item.id) is not None
            except Exception:
                logger.exception("Could not check DLsite refetch eligibility")
        self._refetch_metadata_button.setVisible(eligible)
        self._refetch_metadata_button.setEnabled(eligible and not ctl.active)
        if eligible:
            self._refetch_metadata_button.setText(self._t("metadata.refetch.button"))
            self._refetch_metadata_button.setToolTip(self._t("metadata.refetch.tooltip"))

    def _fetch_new_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        ctl.start_new()

    def _fetch_all_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        try:
            targets = ctl.all_targets()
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
        ctl.start(targets)

    def _refetch_current_metadata(self) -> None:
        ctl = self._metadata_ctl
        item = self._current_item
        if not self._dlsite_online_enabled() or ctl.sync is None or item is None or ctl.active:
            return
        try:
            target = ctl.target_for_item(item.id)
        except Exception:
            logger.exception("Could not prepare DLsite refetch")
            return
        if target is not None:
            ctl.start([target])

    def _retry_failed_metadata(self) -> None:
        ctl = self._metadata_ctl
        if not self._dlsite_online_enabled() or ctl.sync is None or ctl.active:
            return
        try:
            ctl.retry_pending()
        except Exception:
            logger.exception("Could not retry pending DLsite metadata tasks")

    def _update_metadata_progress_label(self) -> None:
        if not hasattr(self, "_metadata_progress_label"):
            return
        ctl = self._metadata_ctl
        if ctl.current_rj:
            text = self._t(
                "metadata.fetch.progress_label",
                rj=ctl.current_rj,
                done=ctl.done,
                total=ctl.total,
            )
        else:
            text = self._t("metadata.fetch.progress_start", total=ctl.total)
        self._metadata_progress_label.setText(text)

    def _on_metadata_progress_changed(self) -> None:
        if not hasattr(self, "_metadata_progress"):
            return
        ctl = self._metadata_ctl
        self._metadata_progress.setRange(0, max(1, ctl.total))
        self._metadata_progress.setValue(ctl.done)
        self._update_metadata_progress_label()
        if hasattr(self, "_scan_status_label"):
            self._scan_status_label.setText(self._scan_status_text())

    def _on_metadata_state_changed(self) -> None:
        ctl = self._metadata_ctl
        if ctl.active:
            self._metadata_progress.setRange(0, max(1, ctl.total))
            self._metadata_progress.setValue(ctl.done)
            self._update_metadata_progress_label()
            self._metadata_progress_panel.show()
        else:
            self._metadata_progress_panel.hide()
        self._update_metadata_action_buttons()
        self._scan_status_label.setText(self._scan_status_text())

    def _on_metadata_item_updated(self, item_id: int) -> None:
        logger.info("DLsite metadata updated; refreshing item %s", item_id)
        self._reload_items(preserve_selection=True)

    def _on_metadata_sync_finished(self, report: object) -> None:
        self._metadata_progress_panel.hide()
        if isinstance(report, DlsiteSyncReport):
            for failure in report.failed:
                logger.warning(
                    "DLsite metadata failed: item=%s code=%s message=%s",
                    failure.item_id,
                    failure.code,
                    failure.message,
                )
            if report.updated:
                self._reload_items(preserve_selection=True)
        else:
            logger.warning("Unexpected DLsite metadata sync result: %r", report)
        self._update_metadata_action_buttons()
        self._scan_status_label.setText(self._scan_status_text())

    # ------------------------------------------------------------------ catalog display
    def _on_category_clicked(self, category: str) -> None:
        if category not in NAV_ENTRIES:
            return
        self._current_category = category
        self._nav_buttons[category].setChecked(True)
        if category == MIXED_VIEW:
            self._start_mixed_scan()
        self._retranslate_ui()
        self._persist_view_state()

    def _on_search_changed(self, text: str) -> None:
        del text
        self._reload_items(preserve_selection=False)

    # ------------------------------------------------------------------ tags & filters
    def _is_library_view(self) -> bool:
        return self._current_category in (ALL_VIEW, *FOLDER_CATEGORIES)

    def _is_filter_view(self) -> bool:
        return self._current_category not in (INBOX_CATEGORY, MIXED_VIEW)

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

    def _advanced_filter_values(self) -> dict[str, object]:
        return {
            "rating_min": self._rating_min,
            "year_from": self._year_from,
            "year_to": self._year_to,
            "creator": self._creator_query,
            "artists": self._artists_query,
            "voice_actors": self._voice_actors_query,
            "availability": self._availability_filter,
            "completion": self._completion_filter,
        }

    def _advanced_summary(self) -> str:
        t = self._t
        parts: list[str] = []
        if self._rating_min > 0:
            parts.append(t("filter.summary.rating", value=self._rating_min))
        if self._year_from is not None and self._year_to is not None:
            parts.append(t("filter.summary.year_range", start=self._year_from, end=self._year_to))
        elif self._year_from is not None:
            parts.append(t("filter.summary.year_from", year=self._year_from))
        elif self._year_to is not None:
            parts.append(t("filter.summary.year_to", year=self._year_to))
        if self._creator_query:
            parts.append(t("filter.summary.creator", value=self._creator_query))
        if self._artists_query:
            parts.append(t("filter.summary.artists", value=self._artists_query))
        if self._voice_actors_query:
            parts.append(t("filter.summary.voice_actors", value=self._voice_actors_query))
        if self._availability_filter != "all":
            parts.append(
                t(
                    "filter.summary.availability",
                    value=t(f"filter.availability.{self._availability_filter}"),
                )
            )
        if self._completion_filter != "all":
            parts.append(
                t(
                    "filter.summary.completion",
                    value=t(f"filter.completion.{self._completion_filter}"),
                )
            )
        return " / ".join(parts)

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
        self._saved_filters_button.setVisible(filter_view)
        self._bulk_tags_button.setVisible(library_view)
        self._tag_manager_button.setVisible(library_view)
        self._new_bookmark_button.setVisible(bookmark_view)
        self._delete_bookmark_button.setVisible(bookmark_view)
        self._favorites_only_button.setVisible(filter_view)
        self._favorites_only_button.setChecked(self._favorites_only)
        self._sort_label.setVisible(filter_view)
        self._sort_combo.setVisible(filter_view)
        tag_filter_active = filter_view and bool(self._selected_tag_ids)
        advanced_active = library_view and self._advanced_filter_active()
        active = tag_filter_active or advanced_active
        self._active_tag_filter_bar.setVisible(active)
        tag_count = len(self._selected_tag_ids) if filter_view else 0
        if advanced_active:
            self._tag_filter_button.setText(
                t("filter.button_active", count=tag_count + self._advanced_filter_count())
            )
        else:
            self._tag_filter_button.setText(
                t("tag.filter.button_active", count=tag_count)
                if tag_count
                else t("tag.filter.button")
            )
        if active:
            parts: list[str] = []
            if tag_filter_active:
                parts.append(
                    t(
                        "tag.filter.active_summary",
                        mode=t(f"tag.filter.match_{self._tag_match_mode}"),
                        tags=", ".join(valid[tag_id].name for tag_id in self._selected_tag_ids),
                    )
                )
            if advanced_active:
                parts.append(t("filter.active_summary_advanced", summary=self._advanced_summary()))
            summary = " / ".join(parts)
            self._tag_filter_summary_label.setText(summary)
            self._tag_filter_summary_label.setToolTip(summary)
        options = (
            ("default", "title", "recent", "modified", "favorite_first")
            if bookmark_view
            else (
                "default",
                "title",
                "recent",
                "modified",
                "size",
                "favorite_first",
                "rating_desc",
                "rating_asc",
            )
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
        self._saved_filters_button.setToolTip(
            t("filter.saved.tooltip", count=len(self._saved_filters))
        )
        self._update_bulk_tags_button()
        self._update_metadata_action_buttons()

    def _on_favorites_only_toggled(self, checked: bool) -> None:
        self._favorites_only = bool(checked)
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _on_sort_changed(self, *_args) -> None:
        key = self._sort_combo.currentData()
        if isinstance(key, str) and key != self._sort_key:
            self._sort_key = key
            self._reload_items(preserve_selection=True)
            self._persist_view_state()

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
        if not self._selected_tag_ids and not self._advanced_filter_active():
            return
        self._selected_tag_ids = []
        self._reset_advanced_filters()
        self._after_tag_change()

    def _after_tag_change(self) -> None:
        self._update_tag_filter_ui()
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _reset_advanced_filters(self) -> None:
        self._rating_min = 0
        self._year_from = None
        self._year_to = None
        self._creator_query = ""
        self._artists_query = ""
        self._voice_actors_query = ""
        self._availability_filter = "all"
        self._completion_filter = "all"

    def _open_tag_manager(self) -> None:
        dialog = TagManagerDialog(self._context, self)
        exec_and_release(dialog)
        self._after_tag_change()

    def _open_tag_filter_dialog(self) -> None:
        dialog = TagFilterDialog(
            self._context,
            selected_ids=self._selected_tag_ids,
            match_mode=self._tag_match_mode,
            parent=self,
            advanced=self._advanced_filter_values(),
            advanced_enabled=self._is_library_view(),
        )
        if exec_and_release(dialog):
            self._selected_tag_ids = list(dialog.selected_tag_ids)
            self._tag_match_mode = dialog.match_mode
            if self._is_library_view():
                self._rating_min = dialog.rating_min
                self._year_from = dialog.year_from
                self._year_to = dialog.year_to
                self._creator_query = dialog.creator
                self._artists_query = dialog.artists
                self._voice_actors_query = dialog.voice_actors
                self._availability_filter = dialog.availability
                self._completion_filter = dialog.completion
            self._after_tag_change()

    def _open_bulk_tags_dialog(self) -> None:
        if not self._is_library_view():
            return
        items = self._selected_items()
        if not items:
            return
        dialog = TagAssignmentDialog(self._context, items, self)
        if exec_and_release(dialog):
            self._after_tag_change()

    def _open_item_tags_dialog(self) -> None:
        if self._current_item is None or not self._is_library_view():
            return
        dialog = TagAssignmentDialog(self._context, [self._current_item], self)
        if exec_and_release(dialog):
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
        if exec_and_release(dialog) and dialog.saved_bookmark is not None:
            self._stats_dirty = True
            self._reload_items(preserve_selection=False)

    def _open_bookmark_edit_dialog(self) -> None:
        if self._current_item is None:
            return
        bookmark = self._bookmark_map.get(self._current_item.id)
        if bookmark is None:
            return
        dialog = BookmarkDialog(self._context, bookmark, self)
        if exec_and_release(dialog) and dialog.saved_bookmark is not None:
            self._stats_dirty = True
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
        self._stats_dirty = True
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
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)

    def _on_rating_changed(self, value: int) -> None:
        """Persist a 0-5 star rating for the current media item (not bookmarks)."""
        item = self._current_item
        if item is None or item.category not in FOLDER_CATEGORIES:
            return
        try:
            self._library.set_rating(item.id, int(value))
        except LibraryError as exc:
            QMessageBox.warning(self, self._t("app.name"), str(exc))
            return
        self._reload_items(preserve_selection=True)

    def _refresh_catalog_stats(self) -> None:
        """Re-read sidebar counts and telemetry totals from the database.

        These are whole-library totals, independent of the current search,
        tag filter or category. A statistics failure must never break the
        grid, so it is logged and the previous read-out is kept. Scanning
        roots and the inbox is relatively expensive (drive probes + directory
        listing), so ``_reload_items`` uses the cached values via
        ``_apply_catalog_stats`` and only mutations mark the cache dirty.
        """
        try:
            stats = self._library.catalog_stats()
            counts = self._library.counts_by_category()
            counts[MIXED_VIEW] = len(self._context.mixed.list_visible_collections())
            counts[INBOX_CATEGORY] = len(self._inbox.entries())
            counts[BOOKMARKS] = self._bookmarks.count_bookmarks()
        except Exception:
            logger.exception("Could not read library statistics")
            return
        self._catalog_stats = stats
        self._category_counts = counts
        self._stats_dirty = False
        self._apply_catalog_stats()

    def _apply_catalog_stats(self) -> None:
        """Push cached totals to the sidebar badges and telemetry strip."""
        if self._stats_dirty or self._catalog_stats is None or self._category_counts is None:
            self._refresh_catalog_stats()
            return
        t = self._t
        stats = self._catalog_stats
        counts = self._category_counts
        for category, button in self._nav_buttons.items():
            button.set_nav_count(counts.get(category, 0))
        self._telemetry_bar.set_cells(
            (
                (t("library.stats.items"), f"{stats.total:03d}"),
                (t("library.stats.available"), f"{stats.available:03d}"),
                (t("library.stats.offline"), f"{stats.offline:03d}"),
                (t("library.stats.missing"), f"{stats.missing:03d}"),
                (t("library.stats.size"), format_size(stats.size_bytes) or "0 B"),
            )
        )

    def _reload_items(self, *, preserve_selection: bool = False) -> None:
        t = self._t
        selected_id = self._current_item.id if preserve_selection and self._current_item else None
        filter_view = self._is_filter_view()
        tag_ids = self._selected_tag_ids if filter_view else []
        query_text = self._search_input.text()
        self._move_history_button.setVisible(self._current_category == INBOX_CATEGORY)
        if self._current_category == "images":
            self._current_item = None
            self._model.set_items([])
            self._bookmark_map = {}
            self._image_page.refresh(query_text)
            self._stack.setCurrentWidget(self._image_page)
            self._apply_catalog_stats()
            self._results_label.setText(
                t("library.results.total", count=self._image_page.card_count)
            )
            self._hidden_mixed_button.hide()
            self._search_input.setEnabled(True)
            self._show_no_detail()
            return
        if self._current_category == MIXED_VIEW:
            self._current_item = None
            self._model.set_items([])
            self._bookmark_map = {}
            self._mixed_page.refresh(query_text)
            self._stack.setCurrentWidget(self._mixed_page)
            self._apply_catalog_stats()
            self._results_label.setText(
                t("library.results.total", count=self._mixed_page.card_count)
            )
            self._hidden_mixed_button.hide()
            self._search_input.setEnabled(True)
            self._show_no_detail()
            return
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
                rating_min=self._rating_min,
                year_from=self._year_from,
                year_to=self._year_to,
                creator=self._creator_query,
                artists=self._artists_query,
                voice_actors=self._voice_actors_query,
                availability=self._availability_filter,
                completion=self._completion_filter,
            )
            items = self._catalog_ctl.items_with_badges(items)
            self._bookmark_map = {}
        self._current_item = None
        self._model.set_items(items)
        self._apply_catalog_stats()
        self._schedule_thumbnail_prefetch(items)

        query = query_text.strip()
        has_tag_filter = filter_view and bool(tag_ids)
        favorites_active = filter_view and self._favorites_only
        advanced_active = self._is_library_view() and self._advanced_filter_active()
        self._results_label.setText(
            t(
                "library.results.filtered"
                if query or has_tag_filter or favorites_active or advanced_active
                else "library.results.total",
                count=len(items),
            )
        )
        self._update_hidden_mixed_button()
        self._search_input.setEnabled(True)

        if not items:
            self._update_empty_state()
            self._stack.setCurrentWidget(self._empty_state)
            self._fit_empty_state_text()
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
        self._update_bulk_tags_button()

    def _update_hidden_mixed_button(self) -> None:
        category = self._current_category
        count = self._catalog_ctl.hidden_count(category)
        self._hidden_mixed_button.setVisible(count > 0)
        if count > 0:
            self._hidden_mixed_button.setText(self._t("library.hidden_mixed", count=count))

    def _show_hidden_mixed_items(self) -> None:
        category = self._current_category
        if category not in FOLDER_CATEGORIES:
            return
        lines = [
            f"• {item.effective_title} → {mixed.name}"
            for item, mixed in self._catalog_ctl.hidden_mixed_items(category)
        ]
        QMessageBox.information(
            self,
            self._t("library.hidden_mixed_title"),
            "\n".join(lines) or self._t("library.hidden_mixed_empty"),
        )

    def _schedule_thumbnail_prefetch(self, items: list[LibraryItem]) -> None:
        cache = getattr(self._context, "thumbnails", None)
        if cache is None:
            return
        covers = [item.cover_path for item in items[:200] if item.cover_path]
        signature = tuple(covers)
        if not signature or signature == getattr(self, "_prefetch_signature", None):
            return
        self._prefetch_signature = signature
        self._task_center.prefetch_thumbnails(cache, covers)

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
        elif filter_view and self._is_library_view() and self._advanced_filter_active():
            title_key, description_key = (
                "library.empty.advanced_title",
                "library.empty.advanced_description",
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
                    suffix = "" if root.online else f" / {t('library.status.offline')}"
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
        self._fit_empty_state_text()

    def _fit_empty_state_text(self) -> None:
        """Size wrapped empty-state labels explicitly so long CJK copy never clips.

        Centred widgets get their sizeHint width from the layout rather than the
        available width; QLabel word-wrap height then lags behind text changes.
        Giving the copy a concrete width and re-running adjustSize keeps every
        wrapped line inside the card, including after navigation and resizing.
        """
        if not hasattr(self, "_empty_description") or not hasattr(self, "_empty_roots"):
            return
        available = self._empty_state.width() - 88
        if available < 120:
            return
        width = max(180, min(580, available))
        roots_width = max(180, min(600, available))
        for label, target in (
            (self._empty_description, width),
            (self._empty_roots, roots_width),
        ):
            if (
                label.width() != target
                or label.minimumWidth() != target
                or label.maximumWidth() != target
            ):
                label.setFixedWidth(target)
            label.adjustSize()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_empty_state_text()
        self._update_sidebar_compact()

    def _update_sidebar_compact(self) -> None:
        if hasattr(self, "_sidebar_note"):
            self._sidebar_note.setVisible(self.height() >= 720)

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

    def _update_detail_toggle_text(self) -> None:
        t = self._t
        key = "library.detail.show_panel" if self._detail_collapsed else "library.detail.hide_panel"
        text = t(key)
        self._detail_toggle_button.setText(text)
        self._detail_toggle_button.setAccessibleName(text)
        self._detail_toggle_button.setToolTip(t("library.detail.toggle_panel_tooltip"))

    def _toggle_detail_panel(self) -> None:
        self._set_detail_collapsed(not self._detail_collapsed)

    def _set_detail_collapsed(self, collapsed: bool) -> None:
        self._detail_collapsed = bool(collapsed)
        self._detail_panel.setVisible(not self._detail_collapsed)
        self._update_detail_toggle_text()

    def _on_image_detail_item(self, item: LibraryItem | None) -> None:
        """Show the selected image-page card in the shared right dossier."""
        if item is None:
            self._show_no_detail()
            return
        self._current_item = item
        self._populate_detail(item)
        if item.id >= 0:
            return
        # Images opened from a filesystem album can live outside the library
        # index. Keep their summary readable, but do not expose mutating
        # controls that require a database row.
        for widget in (
            self._favorite_button,
            self._completion_button,
            self._play_button,
            self._metadata_button,
            self._item_tags_button,
            self._bookmark_edit_button,
            self._rating_row_widget,
            self._refetch_metadata_button,
        ):
            widget.hide()
        for field in (
            "metadata",
            "tags",
            "activity",
            "executable",
            "game_activity",
            "membership",
        ):
            self._detail_field_widgets[field].hide()

    # ------------------------------------------------------------------ detail dossier
    def _populate_detail(self, item: LibraryItem) -> None:
        """Fill the dossier for one item; split into focused helper sections."""
        t = self._t
        is_inbox = item.category == INBOX_CATEGORY
        is_bookmark = item.category == BOOKMARKS
        bookmark = self._bookmark_map.get(item.id) if is_bookmark else None

        self._populate_detail_cover(item, is_inbox, is_bookmark, bookmark)
        self._detail_title.setText(item.effective_title)
        status_state = "staged" if is_inbox else ("bookmark" if is_bookmark else item.availability)
        status_key = (
            "library.status.staged"
            if is_inbox
            else ("bookmark.status" if is_bookmark else f"library.status.{item.availability}")
        )
        self._detail_status.setText(t(status_key))
        self._detail_status.setProperty("state", status_state)
        self._detail_status.update()

        self._populate_detail_surfaces(item, is_inbox, is_bookmark, bookmark)
        self._populate_detail_actions(item, is_inbox, is_bookmark, bookmark)
        self._populate_detail_activity(item)
        self._populate_detail_game_fields(item)
        self._populate_detail_identity(item, is_bookmark, bookmark)
        self._populate_detail_membership(item, is_bookmark)
        self._populate_detail_rating(item)
        self._update_refetch_button()
        self._detail_stack.setCurrentIndex(1)

    def _set_detail_value(self, field: str, text: str, visible: bool | None = None) -> None:
        self._detail_values[field].setText(text)
        if visible is not None:
            self._detail_field_widgets[field].setVisible(visible)

    def _populate_detail_cover(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
        cover_key = (
            "bookmark.cover"
            if is_bookmark
            else ("inbox.cover" if is_inbox else COVER_KEYS[item.category])
        )
        self._detail_cover.setPixmap(QPixmap())
        self._detail_cover.setText(t(cover_key))
        if is_bookmark and bookmark is not None:
            icon_path = self._bookmarks.icon_path(bookmark.icon_filename)
            if icon_path is not None and icon_path.is_file():
                icon_pixmap = QPixmap(str(icon_path))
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
                self._detail_cover.setPixmap(
                    cover_pixmap.scaled(
                        max(280, self._detail_cover.width()),
                        self._detail_cover.height(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )

    def _populate_detail_surfaces(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        """Metadata and tag surfaces differ for inbox, bookmarks and library items."""
        t = self._t
        if is_inbox:
            self._set_detail_value("metadata", "", False)
            self._metadata_button.hide()
            self._set_detail_value("tags", "", False)
            self._item_tags_button.hide()
            self._bookmark_edit_button.hide()
            return
        if is_bookmark:
            self._set_detail_value("metadata", "", False)
            self._metadata_button.hide()
            self._item_tags_button.hide()
            self._bookmark_edit_button.setText(t("bookmark.button.edit"))
            self._bookmark_edit_button.show()
            tag_lines = self._item_tag_summary_lines(
                list(bookmark.tags) if bookmark is not None else []
            )
            self._set_detail_value("tags", "\n".join(tag_lines), True)
            return
        metadata = self._metadata.effective(item.id)
        metadata_lines = self._metadata_summary_lines(metadata)
        self._set_detail_value("metadata", "\n".join(metadata_lines), bool(metadata_lines))
        self._metadata_button.setText(t("metadata.button"))
        self._metadata_button.show()
        tag_lines = self._item_tag_summary_lines(self._tags.tags_for_item(item.id))
        self._set_detail_value("tags", "\n".join(tag_lines), True)
        self._item_tags_button.setText(t("tag.assign.button"))
        self._item_tags_button.show()
        self._bookmark_edit_button.hide()

    def _populate_detail_actions(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
        show_completion = not is_inbox and not is_bookmark and item.category in TRACKED_CATEGORIES
        self._completion_button.setVisible(show_completion)
        if show_completion:
            completed = self._context.playback_completion.is_completed(item.id)
            self._completion_button.setText(
                t("library.completion.unmark" if completed else "library.completion.mark")
            )
            self._completion_button.setToolTip(
                t(
                    "library.completion.unmark_tooltip"
                    if completed
                    else "library.completion.mark_tooltip"
                )
            )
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

        if is_inbox:
            self._play_button.show()
            self._play_button.setText(t("inbox.move.button"))
            self._play_button.setEnabled(True)
        elif is_bookmark:
            self._play_button.show()
            self._play_button.setText(t("bookmark.open"))
            self._play_button.setEnabled(True)
        elif item.category == "games":
            if not is_game_launch_candidate(item):
                self._play_button.hide()
                return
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
                return
            self._play_button.show()
            self._play_button.setText(t("action.view" if action == "view" else "action.play"))
            self._play_button.setEnabled(is_item_action_available(item))

    def _populate_detail_activity(self, item: LibraryItem) -> None:
        t = self._t
        if item.category not in TRACKED_CATEGORIES:
            self._set_detail_value("activity", "", False)
            return
        stats = self._context.history.stats(item.id)
        last_played = (
            format_local_time(stats.last_played_at)
            if stats.last_played_at
            else t("library.detail.never_played")
        )
        lines = [
            t("library.detail.last_played", value=last_played),
            t("library.detail.total_played", value=format_clock(stats.total_seconds)),
        ]
        completion = self._context.playback_completion.get(item.id)
        if completion is not None:
            lines.append(
                t("library.detail.completed", time=format_local_time(completion.completed_at))
            )
        self._set_detail_value(
            "activity",
            "\n".join(lines),
            True,
        )

    def _populate_detail_game_fields(self, item: LibraryItem) -> None:
        t = self._t
        is_game = item.category == "games"
        show_executable = is_game and (
            item.kind == "folder" or Path(item.name).suffix.casefold() == ".exe"
        )
        self._detail_field_widgets["executable"].setVisible(show_executable)
        self._detail_field_widgets["game_activity"].setVisible(is_game)
        if not is_game:
            self._choose_exe_button.hide()
            self._game_actions_button.hide()
            self._game_history_button.hide()
            self._set_detail_value("executable", "")
            self._set_detail_value("game_activity", "")
            return
        self._game_actions_button.setText(t("game.actions.button"))
        self._game_actions_button.setToolTip(t("game.actions.tooltip"))
        if show_executable:
            target = self._games.target_for_item(item) if item.availability == "available" else None
            if item.kind == "folder":
                self._set_detail_value(
                    "executable",
                    target.relative_path if target is not None else t("game.executable.none"),
                )
                self._choose_exe_button.setVisible(True)
                self._choose_exe_button.setEnabled(item.availability == "available")
                self._choose_exe_button.setText(
                    t("game.choose.change" if target is not None else "game.choose.button")
                )
                self._game_actions_button.setVisible(True)
                self._game_actions_button.setEnabled(item.availability == "available")
            else:
                self._set_detail_value("executable", item.name)
                self._choose_exe_button.setVisible(False)
                self._game_actions_button.setVisible(False)
        else:
            self._set_detail_value("executable", "")
            self._choose_exe_button.setVisible(False)
            self._game_actions_button.setVisible(False)
        self._set_detail_value("game_activity", self._game_activity_text(item))
        stats = self._games.stats(item.id)
        self._game_history_button.setVisible(True)
        self._game_history_button.setEnabled(stats.session_count > 0)
        self._game_history_button.setText(t("game.history.button"))

    def _populate_detail_identity(
        self,
        item: LibraryItem,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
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
            self._set_detail_value("root", "", False)
            self._set_detail_value("indexed", "", False)
            self._open_folder_button.hide()
            return
        self._detail_key_labels["meta"].setText(t("library.detail.meta"))
        self._detail_key_labels["location"].setText(t("library.detail.location"))
        self._detail_field_widgets["description"].setVisible(False)
        self._detail_field_widgets["root"].setVisible(True)
        if item.kind == "folder":
            kind_label = t("library.kind.folder")
        else:
            kind_label = t("library.kind.file", ext=item.kind.upper())
        size = format_size(item.size_bytes)
        self._detail_values["meta"].setText(f"{kind_label} / {size}" if size else kind_label)
        self._detail_values["root"].setText(item.root_path)
        self._detail_values["root"].setToolTip(item.full_path)
        self._detail_values["indexed"].setText(format_local_time(item.indexed_at))
        self._detail_field_widgets["indexed"].setVisible(
            item.category != INBOX_CATEGORY and bool(item.indexed_at)
        )
        self._detail_field_widgets["location"].setVisible(False)
        self._open_folder_button.setText(t("library.detail.open_folder"))
        self._open_folder_button.setToolTip(t("library.detail.copy_path_hint"))
        self._open_folder_button.show()
        self._open_folder_button.setEnabled(
            item.availability == "available" and Path(item.full_path).exists()
        )

    def _populate_detail_membership(self, item: LibraryItem, is_bookmark: bool) -> None:
        if is_bookmark:
            self._set_detail_value("membership", "", False)
            return
        links = [
            f'<a href="{kind}:{collection_id}">{html.escape(name)}</a>'
            for kind, collection_id, name in self._catalog_ctl.membership_links(item)
        ]
        if links:
            self._set_detail_value("membership", " / ".join(links), True)
        else:
            self._set_detail_value("membership", "", False)

    def _on_membership_link_activated(self, link: str) -> None:
        try:
            kind, _, raw_id = link.partition(":")
            target_id = int(raw_id)
            if kind == "collection":
                dialog = CollectionsDialog(self._context, self, initial_collection_id=target_id)
                exec_and_release(dialog)
            elif kind == "mixed":
                if self._current_category != MIXED_VIEW:
                    self._on_category_clicked(MIXED_VIEW)
                self._mixed_page.open_collection(target_id)
        except Exception:
            logger.exception("Could not follow membership link %s", link)

    def _open_current_item_folder(self) -> None:
        item = self._current_item
        if item is None:
            return
        path = Path(item.full_path)
        target = path if path.is_dir() else path.parent
        if not target.exists():
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _show_detail_path_menu(self, position) -> None:
        item = self._current_item
        if item is None:
            return
        menu = QMenu(self)
        copy_action = menu.addAction(self._t("library.detail.copy_path"))
        copy_action.triggered.connect(lambda: QGuiApplication.clipboard().setText(item.full_path))
        open_action = menu.addAction(self._t("library.detail.open_folder"))
        open_action.triggered.connect(self._open_current_item_folder)
        label = self.sender()
        if isinstance(label, QWidget):
            menu.exec(label.mapToGlobal(position))

    def _populate_detail_rating(self, item: LibraryItem) -> None:
        show = item.category in FOLDER_CATEGORIES
        self._rating_row_widget.setVisible(show)
        if not show:
            return
        self._rating_widget.blockSignals(True)
        self._rating_widget.set_value(item.rating)
        self._rating_widget.blockSignals(False)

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
        artists = metadata.fields.get("artists")
        if artists:
            lines.append(t("metadata.summary.artists", value=artists))
        voice_actors = metadata.fields.get("voice_actors")
        if voice_actors:
            lines.append(t("metadata.summary.voice_actors", value=voice_actors))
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
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _open_metadata_batch_dialog(self) -> None:
        items = self._selected_items()
        if not items:
            QMessageBox.information(
                self,
                self._t("metadata.batch.title"),
                self._t("metadata.batch.select_hint"),
            )
            return
        dialog = MetadataBatchDialog(self._context, items[:30], self)
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _open_metadata_health_dialog(self) -> None:
        dialog = MetadataHealthDialog(self._context, self)
        exec_and_release(dialog)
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
        exec_and_release(dialog)
        if dialog.moved:
            self._stats_dirty = True
            self._reload_items(preserve_selection=False)
            self._start_scan()

    def _open_move_history(self) -> None:
        dialog = MoveHistoryDialog(self._context, self)
        exec_and_release(dialog)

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

    def _open_game_actions(self) -> None:
        item = self._current_item
        if item is None or item.category != "games" or item.kind != "folder":
            return
        dialog = GameActionsDialog(self._games, item, self._translator, self)
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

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
            process = launch_game_process(
                target.path,
                arguments=target.arguments,
                cwd=target.working_directory,
            )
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
            tracking_mode=target.tracking_mode,
            action_id=target.action_id,
            action_name=target.action_name or None,
            executable_name=target.path.name,
            # "directory" tracking watches the executable's own folder; the
            # working directory is only the launched process's cwd and may be
            # a subfolder that does not contain the executable.
            tracking_directory=str(target.path.parent),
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

    def _tracked_process_count(self, active: _ActiveGame) -> int:
        """Alive process count for one active game, per its action's tracking mode."""
        mode = active.tracking_mode
        if mode == "original_process":
            return 0 if active.process.exit_code() is not None else 1
        if mode == "directory":
            processes = list_processes()
            return count_processes_in_directory(active.tracking_directory or "", processes)
        if mode == "process_name":
            processes = list_processes()
            return count_processes_by_name(active.executable_name, processes)
        return active.process.active_process_count()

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
                remaining = self._tracked_process_count(active)
            except Exception:
                logger.exception("Could not query tracked processes for game '%s'", active.title)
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
        exec_and_release(dialog)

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
        self._task_center.shutdown()
        self._watcher.stop()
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
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _toggle_completion(self) -> None:
        """Manually mark the selected playback item finished or unfinished."""
        item = self._current_item
        if item is None or item.category not in TRACKED_CATEGORIES:
            return
        completion = self._context.playback_completion
        try:
            if completion.is_completed(item.id):
                completion.clear_completed(item.id)
            else:
                completion.mark_completed(item.id)
        except Exception:
            logger.exception("Could not change playback completion for item %s", item.id)
            return
        self._reload_items(preserve_selection=True)

    # ------------------------------------------------------------------ continue watching
    def _open_continue_watching_dialog(self) -> None:
        dialog = ContinueWatchingDialog(self._context, self)
        exec_and_release(dialog)
        if dialog.selected_item_id is not None:
            self.open_item_by_id(dialog.selected_item_id)

    def open_item_by_id(self, item_id: int) -> bool:
        """Reveal an item in the library, clearing filters that would hide it."""
        try:
            items = self._library.list_items(None)
        except Exception:
            logger.exception("Could not look up library item %s", item_id)
            return False
        item = next((candidate for candidate in items if candidate.id == int(item_id)), None)
        if item is None:
            return False
        self._current_category = item.category
        if item.category in self._nav_buttons:
            self._nav_buttons[item.category].setChecked(True)
        self._selected_tag_ids = []
        self._favorites_only = False
        self._reset_advanced_filters()
        self._search_input.blockSignals(True)
        self._search_input.clear()
        self._search_input.blockSignals(False)
        # Preserve-selection reload keeps this item selected after the reset.
        self._current_item = item
        self._retranslate_ui()
        self._persist_view_state()
        return self._current_item is not None and self._current_item.id == item.id

    # ------------------------------------------------------------------ reader
    def _open_reader_dialog(self) -> None:
        t = self._t
        filters = f"{t('reader.filter.books')};;{t('reader.filter.all')}"
        selected, _selected_filter = QFileDialog.getOpenFileName(
            self,
            t("reader.dialog_title"),
            self._reader_last_dir or str(self._paths.home),
            filters,
        )
        if not selected:
            return
        self._open_reader_path(selected)

    def _open_reader_path(self, path: str | Path) -> None:
        self._reader_last_dir = str(Path(path).parent)
        dialog = ReaderDialog(self._context, Path(path), self)
        exec_and_release(dialog)

    # ------------------------------------------------------------------ folders dialog
    def _open_import_preview_dialog(self) -> None:
        if self._scanning:
            return
        dialog = ImportPreviewDialog(self._context, self)
        exec_and_release(dialog)
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)
        self._sync_library_watcher(force=True)
        if not self._scanning:
            self._maybe_start_auto_fingerprints()

    def _open_maintenance_dialog(self) -> None:
        if self._scanning:
            return
        dialog = MaintenanceDialog(self._context, self)
        exec_and_release(dialog)
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)
        self._sync_library_watcher(force=True)
        if not self._scanning:
            self._maybe_start_auto_fingerprints()

    def _open_collections_dialog(self) -> None:
        if self._scanning:
            return
        dialog = CollectionsDialog(self._context, self)
        exec_and_release(dialog)
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)
        self._sync_library_watcher(force=True)

    def _open_duplicates(self) -> None:
        dialog = DuplicatesDialog(self._context, self)
        exec_and_release(dialog)

    def _open_roots_dialog(self) -> None:
        if self._scanning:
            return
        initial = self._current_category if self._current_category in FOLDER_CATEGORIES else "games"
        dialog = RootsDialog(self._library, self._translator, self, initial_category=initial)
        exec_and_release(dialog)
        if dialog.roots_changed:
            self._start_scan()

    # ------------------------------------------------------------------ geometry
    def _center_on_screen(self) -> None:
        # Before the first show the window is not assigned to a real screen;
        # the primary screen's work area is the available area in that case.
        screen = (self.screen() if self.isVisible() else None) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        if not available.isValid() or available.width() <= 0 or available.height() <= 0:
            return
        # Never grow past the screen's available area; the lowered minimum
        # height (680) is what lets the window fit a 768 px logical screen.
        # Leave room for the native frame as well (it is not part of width()).
        frame = self.frameGeometry()
        usable_width = max(1, available.width() - max(0, frame.width() - self.width()))
        usable_height = max(1, available.height() - max(0, frame.height() - self.height()))
        target_width = max(self.minimumWidth(), min(self.width(), usable_width))
        target_height = max(self.minimumHeight(), min(self.height(), usable_height))
        self.resize(target_width, target_height)
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        x = max(available.left(), min(frame.left(), available.right() - frame.width() + 1))
        y = max(available.top(), min(frame.top(), available.bottom() - frame.height() + 1))
        self.move(x, y)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        # Before the first show the native frame did not exist yet, so the
        # constructor's clamp could not account for its margins. Re-centre
        # once with the real frame and screen; later shows keep the user's
        # window size and position.
        if not getattr(self, "_screen_centered_on_show", False):
            self._screen_centered_on_show = True
            self._center_on_screen()
