"""The bilingual library window: folder scanning, grid, search, and details."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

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
from ..backup import MetadataImportResult
from ..bookmarks import Bookmark
from ..categories import category_label_key
from ..errors import ErrorInfo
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
from .collections_workspace import CollectionsWorkspacePage
from .command_registry import SURFACE_NAV, CommandContext, CommandRegistry
from .controllers import CatalogController, ScanController, SelectionController
from .cover_loader import CoverArtLoader
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_style import endfield_palette
from .endfield_widgets import ChamferButton
from .features.common.error_presenter import ErrorPresenter, ErrorScope
from .features.images import ImageBrowserWidget
from .features.mixed import MixedCollectionsPage
from .features.shell.surfaces import (
    DEFAULT_SURFACE_REGISTRY,
    IMAGES_VIEW,
    UNAVAILABLE_VIEW,
    SurfaceRegistry,
    SurfaceSpec,
)
from .features.theme import DEFAULT_LAYOUT_SPEC as LAYOUT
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
    nav_label_key,
)
from .main_window_commands import CommandMixin
from .main_window_detail import DetailMixin
from .main_window_drop import DropImportMixin
from .main_window_filters import FilterMixin
from .main_window_fulltext import FullTextMixin
from .main_window_game_progress import GameProgressMixin
from .main_window_games import GamesMixin, _ActiveGame
from .main_window_metadata import MetadataSyncMixin
from .main_window_onboarding import OnboardingMixin
from .main_window_scan import ScanMixin
from .main_window_session import SessionStateMixin
from .main_window_unavailable import UnavailableMixin
from .metadata_controller import MetadataController
from .paint_kit import text_width
from .settings_controller import SettingsController
from .settings_dialog import SettingsDialog
from .theme import theme_manager

if TYPE_CHECKING:
    from ..app import AppContext
    from .unavailable_page import UnavailablePage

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
    CommandMixin,
    DetailMixin,
    MetadataSyncMixin,
    ScanMixin,
    CatalogMixin,
    FilterMixin,
    FullTextMixin,
    GamesMixin,
    GameProgressMixin,
    ActionsMixin,
    SessionStateMixin,
    DropImportMixin,
    ActivityMixin,
    OnboardingMixin,
    UnavailableMixin,
    QMainWindow,
):
    """Top-level library window with live language switching and search."""

    text_index_changed = Signal()

    @property
    def _current_item(self) -> LibraryItem | None:
        return self._selection_ctl.current_item

    @_current_item.setter
    def _current_item(self, item: LibraryItem | None) -> None:
        self._selection_ctl.set_current_item(item)

    @property
    def _selection_sync_pending(self) -> bool:
        return self._selection_ctl.sync_pending

    @_selection_sync_pending.setter
    def _selection_sync_pending(self, pending: bool) -> None:
        self._selection_ctl.set_sync_pending(pending)

    def __init__(
        self,
        context: AppContext,
        *,
        surface_registry: SurfaceRegistry | None = None,
    ) -> None:
        super().__init__()
        self._context = context
        self._surfaces = DEFAULT_SURFACE_REGISTRY if surface_registry is None else surface_registry
        self._surface_pages: dict[str, QWidget] = {}
        self._surfaces_disposed = False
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
        self._scan_ctl = ScanController()
        self._selection_ctl: SelectionController[LibraryItem] = SelectionController()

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
        self._excluded_tag_ids: list[int] = []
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
        self._game_status_filter = "all"
        self._reader_last_dir: str | None = None
        self._saved_filters: list = []
        self._smart_collections: list = []
        self._smart_counts: dict[int, int] = {}
        self._smart_warnings: dict[int, tuple[str, ...]] = {}
        self._smart_nav_buttons: dict[int, ChamferButton] = {}
        self._active_smart_collection_id: int | None = None
        self._catalog_stats: LibraryStats | None = None
        self._category_counts: dict[str, int] | None = None
        self._stats_dirty = True
        self._active_games: dict[int, _ActiveGame] = {}
        self._restore_restart_requested = False
        self._model = LibraryListModel(self)
        self._delegate = LibraryCardDelegate(self)
        self._delegate.thumbnails = getattr(context, "thumbnails", None)
        self._detail_cover_loader = CoverArtLoader(parent=self)
        self._detail_cover_loader.thumbnails = getattr(context, "thumbnails", None)
        self._detail_cover_loader.changed.connect(self._on_detail_cover_ready)
        self._detail_cover_request: tuple[str, int, int, bool, float] | None = None
        self._detail_cover_placeholder = ""

        self.setWindowIcon(make_app_icon())
        theme_manager.set_theme(self._settings.theme)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setPalette(endfield_palette(theme_manager.current))
        self.setMinimumSize(LAYOUT.min_window_width, LAYOUT.min_window_height)
        self.resize(1380, 860)
        self._image_page_instance: ImageBrowserWidget | None = None
        self._mixed_page_instance: MixedCollectionsPage | None = None
        self._collections_workspace_instance: CollectionsWorkspacePage | None = None
        self._install_commands()
        self._init_session_state()
        self._build_ui()
        self._init_drop_import()
        self._init_activity_service()
        self._init_onboarding()
        self._init_unavailable_monitor()
        self._delegate.cover_ready.connect(self._list_view.viewport().update)
        self._restore_view_state()
        self._restore_session_state()
        self._rating_widget.valueChanged.connect(self._on_rating_changed)
        polish_endfield(self)
        self._theme_disposer: Callable[[], None] | None = theme_manager.register(
            self, self._refresh_theme_visuals
        )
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
        self._preload_eager_surfaces()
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
    def surface_registry(self) -> SurfaceRegistry:
        return self._surfaces

    @property
    def commands(self) -> CommandRegistry:
        return self._commands

    def navigation_button(self, surface_key: str) -> ChamferButton | None:
        return self._nav_buttons.get(surface_key)

    def surface_page(self, surface_key: str) -> QWidget | None:
        return self._surface_pages.get(surface_key)

    @property
    def _image_page(self) -> ImageBrowserWidget:
        """Build the image workspace only when it is first opened or restored."""
        page = self._ensure_surface_page(self._surfaces.require(IMAGES_VIEW))
        if page is None or not isinstance(page, ImageBrowserWidget):
            raise RuntimeError("The images surface did not produce an image workspace.")
        return page

    @property
    def _collections_workspace(self) -> CollectionsWorkspacePage:
        """Build the unified collections workspace only when first opened."""
        page = self._ensure_surface_page(self._surfaces.require(MIXED_VIEW))
        if page is None or not isinstance(page, CollectionsWorkspacePage):
            raise RuntimeError("The mixed surface did not produce a collections workspace.")
        return page

    @property
    def _mixed_page(self) -> MixedCollectionsPage:
        """The mixed-collections tab inside the unified collections workspace."""
        return self._collections_workspace.mixed_page

    def _ensure_surface_page(self, surface: SurfaceSpec) -> QWidget | None:
        """Create one page surface lazily through its registry factory."""
        cached = self._surface_pages.get(surface.key)
        if cached is not None:
            return cached
        if surface.factory is None or not hasattr(self, "_stack"):
            return None
        try:
            page = surface.factory(self._context, self)
        except Exception:
            logger.exception("Could not create surface page %r", surface.key)
            return None
        if not isinstance(page, QWidget):
            logger.error(
                "Surface %r factory returned %s (expected QWidget)",
                surface.key,
                type(page).__name__,
            )
            return None
        self._surface_pages[surface.key] = page
        self._stack.addWidget(page)
        self._wire_surface_signals(surface, page)
        polish_endfield(page)
        self._sync_surface_compat_attrs(surface.key, page)
        return page

    def _wire_surface_signals(self, surface: SurfaceSpec, page: QWidget) -> None:
        for signal_name, handler_name in surface.signals:
            signal = getattr(page, signal_name, None)
            handler = getattr(self, handler_name, None)
            connect = getattr(signal, "connect", None)
            if not callable(connect) or not callable(handler):
                logger.warning(
                    "Surface %r signal wiring skipped: %s -> %s",
                    surface.key,
                    signal_name,
                    handler_name,
                )
                continue
            try:
                connect(handler)
            except Exception:
                logger.exception(
                    "Could not wire surface %r signal %s to %s",
                    surface.key,
                    signal_name,
                    handler_name,
                )

    def _sync_surface_compat_attrs(self, surface_key: str, page: QWidget) -> None:
        """Keep the legacy page instance attributes for existing callers."""
        if surface_key == IMAGES_VIEW:
            self._image_page_instance = cast(ImageBrowserWidget, page)
        elif surface_key == MIXED_VIEW:
            self._collections_workspace_instance = cast(CollectionsWorkspacePage, page)
            mixed_page = getattr(page, "mixed_page", None)
            if isinstance(mixed_page, MixedCollectionsPage):
                self._mixed_page_instance = mixed_page
        elif surface_key == UNAVAILABLE_VIEW:
            self._unavailable_page_instance = cast("UnavailablePage", page)

    def _call_surface_hook(
        self,
        surface_key: str,
        page: object,
        hook: str,
        *args: object,
    ) -> object:
        """Invoke one optional page hook; page errors are logged, never fatal."""
        method = getattr(page, hook, None)
        if not callable(method):
            return None
        try:
            return method(*args)
        except Exception:
            logger.exception("Surface %r hook %s failed", surface_key, hook)
            return None

    def _preload_eager_surfaces(self) -> None:
        for surface in self._surfaces.all():
            if surface.factory is not None and not surface.lazy:
                self._ensure_surface_page(surface)

    def _dispose_theme_listener(self) -> None:
        disposer = getattr(self, "_theme_disposer", None)
        self._theme_disposer = None
        if disposer is not None:
            disposer()

    def _dispose_surface_pages(self) -> None:
        if self._surfaces_disposed:
            return
        self._surfaces_disposed = True
        for surface_key, page in list(self._surface_pages.items()):
            self._call_surface_hook(surface_key, page, "dispose")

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
        """Register window-local shortcuts from the shared command registry."""
        self._shortcuts: list[QShortcut] = []
        seen: set[str] = set()
        for spec in self._commands.specs(SURFACE_NAV):
            if not spec.shortcut or spec.shortcut in seen:
                continue
            seen.add(spec.shortcut)
            shortcut = QShortcut(QKeySequence(spec.shortcut), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(
                lambda _sequence=None, command_spec=spec: self._execute_command(
                    command_spec, CommandContext(source="shortcut")
                )
            )
            self._shortcuts.append(shortcut)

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
        workspace = getattr(self, "_collections_workspace_instance", None)
        if workspace is not None:
            workspace.queue_panel.refresh()
        if self._current_item is not None and hasattr(self, "_populate_detail_membership"):
            self._populate_detail_membership(
                self._current_item, self._current_category == BOOKMARKS
            )

    def eventFilter(self, watched, event) -> bool:  # Qt override
        if watched is getattr(self, "_stack", None) and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            self._position_selection_bar()
        return super().eventFilter(watched, event)

    def apply_metadata_import_result(self, result: object) -> bool:
        """Refresh the host after metadata import; zero work when nothing changed."""
        if not isinstance(result, MetadataImportResult) or not result.changed_item_ids:
            return False
        current = self._current_item
        current_id = current.id if current is not None else None
        self._reload_items(preserve_selection=True)
        if current_id is not None:
            refreshed = self._context.library.get_items_by_ids([current_id]).get(current_id)
            if refreshed is not None:
                self._selection_ctl.set_current_item(refreshed)
                self._populate_detail(refreshed)
        self._refresh_catalog_stats()
        return True

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self._context, self)
        dialog.metadataImported.connect(self.apply_metadata_import_result)
        exec_and_release(dialog)

    def _show_settings_error(self) -> None:
        key = self._settings_ctl.last_error_key or "error.title"
        ErrorPresenter(self._translator.tr).present(
            ErrorInfo(code="unexpected", message_key=key),
            scope=ErrorScope.DIALOG,
            parent=self,
            title=self._translator.tr("error.title"),
        )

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
        theme_manager.set_theme(theme)

    def _refresh_theme_visuals(self) -> None:
        theme = theme_manager.current
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setPalette(endfield_palette(theme))
        polish_endfield(self)
        for surface_key, page in list(self._surface_pages.items()):
            self._call_surface_hook(surface_key, page, "apply_theme")
        self._fit_sidebar_brand()
        # Painted chrome resolves its tokens at paint time; repaint everything.
        for widget in self.findChildren(QWidget):
            widget.update()
        if hasattr(self, "_list_view"):
            self._list_view.viewport().update()
        if self._current_item is not None:
            self._populate_detail(self._current_item)

    def set_network_settings(
        self,
        proxy_mode: str,
        proxy_url: str = "",
        *,
        proxy_username: str | None = None,
        proxy_password: str | None = None,
    ) -> bool:
        """Persist metadata proxy settings and apply them to the live client."""
        if not self._settings_ctl.set_network_settings(
            proxy_mode,
            proxy_url,
            proxy_username=proxy_username,
            proxy_password=proxy_password,
        ):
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
            from .theme import apply_app_language

            app = QApplication.instance()
            if isinstance(app, QApplication):
                apply_app_language(app, language)
            self._font_language = language
        self.setWindowTitle(t("app.name"))
        self._brand_title.setText(t("app.name"))
        self._brand_tagline.setText(t("app.tagline"))
        self._section_label.setText(t("nav.browse"))
        self._sidebar_group_labels["organize"].setText(t("nav.organize"))
        for index, surface in enumerate(self._surfaces.nav_surfaces(), start=1):
            label = t(surface.title_key)
            button = self._nav_buttons[surface.key]
            visible_label = label.replace("&", "&&")
            button.setText(f"{index:02d}     {visible_label}")
            button.setAccessibleName(label)
            command = self._commands.require(f"nav.{surface.key}")
            shortcut_text = command.shortcut.removeprefix("Ctrl+")
            if shortcut_text:
                tooltip = t("nav.shortcut_tooltip", label=label, shortcut=shortcut_text)
            else:
                tooltip = label
            if surface.tooltip_key:
                tooltip = f"{tooltip}\n{t(surface.tooltip_key)}"
            button.setToolTip(tooltip)
        self._note_title.setText(t("sidebar.note.title"))
        self._note_body.setText(t("sidebar.note.body"))
        self._sidebar_stage.setText(t("sidebar.stage", version=__version__))
        self._eyebrow.setText(t("stage.badge", version=__version__))
        active_smart = self._active_smart_collection()
        if active_smart is not None:
            self._page_title.setText(active_smart.name)
        else:
            current_surface = self._surfaces.get(self._current_category)
            title_key = (
                current_surface.title_key
                if current_surface is not None
                else nav_label_key(self._current_category)
            )
            self._page_title.setText(t(title_key))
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
        self._tools_button.setToolTip(f"{tools_label}\n{t('tools.button_tooltip')}")
        for group_key, section_action in self._tools_section_actions.items():
            section_action.setText(t(f"tools.group.{group_key}"))
        self._retranslate_tool_actions(t)
        self._more_button.setText(t("command.more"))
        self._more_button.setToolTip(t("command.more.accessible"))
        self._more_button.setAccessibleName(t("command.more.accessible"))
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
        self._sort_label.setMinimumWidth(
            text_width(self._sort_label.text(), self._sort_label.font()) + 4
        )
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
        self._update_detail_key_column_width()
        self._delegate.set_texts(
            category_labels={
                category: t(category_label_key(category))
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
                category: t(category_label_key(category))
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
        self._update_unavailable_entry()
        self._update_smart_nav_labels()
        self._update_scan_status_label()
        self._update_text_index_ui()
        if self._metadata_ctl.active:
            self._update_metadata_progress_label()
        self._update_game_status_label()
        self._refresh_game_progress_combo_texts()
        self._update_tag_filter_ui()
        if hasattr(self, "_tag_drop_bar"):
            self._tag_drop_bar.retranslate(t)
            self._sync_tag_drop_bar()
        scan_bar = getattr(self, "_scan_receipt_bar", None)
        if scan_bar is not None:
            scan_bar.retranslate(t)
            if not scan_bar.isHidden():
                self._position_scan_receipt_bar()
        wizard = getattr(self, "_first_run_wizard", None)
        if wizard is not None:
            wizard.retranslate()
        if self._last_receipt is not None and hasattr(self, "_receipt_bar"):
            self._receipt_bar.set_receipt(self._last_receipt, t)
            self._position_receipt_bar()
        for surface in self._surfaces.command_surfaces():
            page = self._surface_pages.get(surface.key)
            if page is not None:
                self._call_surface_hook(surface.key, page, "retranslate")
        if font_changed:
            from .endfield_polish import polish_endfield

            polish_endfield(self)
        # polish_endfield() resets brandTitle to 18/800; refit it to the rail.
        self._fit_sidebar_brand()
        self._update_sidebar_compact()
        self._reload_items(preserve_selection=True)

    def showEvent(self, event) -> None:  # Qt override
        super().showEvent(event)
        if self._startup_phase != 0:
            self._sync_unavailable_timer()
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
            self._maybe_show_first_run_wizard()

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

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        if self._active_games:
            if self._restore_restart_requested:
                self._game_timer.stop()
                for active in list(self._active_games.values()):
                    try:
                        active.process.close_tracking()
                    except Exception:
                        logger.exception("Could not close game tracking after restore")
                self._active_games.clear()
                self._update_game_status_label()
            else:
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
        self._close_onboarding_wizard()
        self._startup_timer.stop()
        self._unavailable_timer.stop()
        self._cancel_catalog_query()
        if hasattr(self, "_catalog_job_manager"):
            self._catalog_job_manager.shutdown(500)
        if not self._task_center.shutdown():
            retry = getattr(self, "_close_retry_timer", None)
            if retry is None:
                retry = QTimer(self)
                retry.setSingleShot(True)
                retry.timeout.connect(self._retry_close_after_tasks)
                self._close_retry_timer = retry
            retry.start(100)
            event.ignore()
            return
        retry = getattr(self, "_close_retry_timer", None)
        if retry is not None:
            retry.stop()
        self._flush_session_state_on_close()
        self._detail_cover_loader.shutdown()
        self._watcher.stop()
        self._dispose_theme_listener()
        self._dispose_surface_pages()
        super().closeEvent(event)

    def close_after_restore(self) -> None:
        """Close after a completed restore without recording pre-restore sessions."""
        self._restore_restart_requested = True
        timer = getattr(self, "_restore_quit_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._force_quit_after_restore)
            self._restore_quit_timer = timer
        # A cooperative shutdown should finish quickly; do not leave the stale
        # session running forever if a background task refuses to stop.
        timer.start(1500)
        self.close()

    def _force_quit_after_restore(self) -> None:
        if not self._restore_restart_requested or not self.isVisible():
            return
        app = QApplication.instance()
        if isinstance(app, QApplication):
            logger.warning("Quitting after restore because background tasks did not stop")
            app.quit()

    def _retry_close_after_tasks(self) -> None:
        """Retry closing after cooperative background work had time to stop."""
        self.close()
