"""Application bootstrap and GUI entry point."""

from __future__ import annotations

import logging
import os
import sqlite3
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .backup import BackupService
from .bookmarks import BookmarkService
from .collections import CollectionService
from .database import Database
from .fingerprint_index import FingerprintIndex
from .game_progress import GameProgressService
from .games import GameService
from .i18n import Translator
from .image_plugins import register_image_plugins
from .images import ImageCatalogService
from .inbox import InboxService
from .library import LibraryService, VolumeResolver
from .logging_setup import LOGGER_NAME, configure_logging
from .metadata import (
    CoverService,
    DlsiteMetadataSync,
    LocalMetadataService,
    MetadataMatcher,
    MetadataRuleService,
    MetadataService,
    online_registry,
)
from .mixed import MixedCollectionService
from .moving import MoveService
from .online_cache import OnlineSearchCache
from .operation_journal import OperationJournal, OperationJournalError
from .paths import AppPaths
from .playback.completion import PlaybackCompletion
from .playback.history import PlaybackHistory
from .playback.positions import PlaybackPositions
from .playback.volumes import PlaybackVolumeStore
from .reading_lists import ReadingListsService
from .settings import AppSettings, SettingsStore
from .storage import (
    DiskUsageService,
    DuplicateFinder,
    SimilarImageFinder,
    StorageInventory,
)
from .tagging import TagService
from .text_index import FullTextIndex
from .thumbnails import ThumbnailCache
from .ui.main_window import MainWindow
from .ui.theme import apply_app_style
from .undo import UndoService
from .update_check import UpdateChecker

logger = logging.getLogger(__name__)
# Local-only startup timing anchor (no telemetry); UI logs the segment splits.
PROCESS_STARTED_AT = time.perf_counter()
_APP_INSTANCE_LOCK: QLockFile | None = None


class AppInstanceError(RuntimeError):
    """Raised when another GUI instance already owns the same data directory."""


@dataclass(slots=True)
class AppContext:
    """Objects shared by the UI; keeps startup logic testable without ``exec``."""

    paths: AppPaths
    settings_store: SettingsStore
    settings: AppSettings
    translator: Translator
    database: Database
    library: LibraryService
    history: PlaybackHistory
    playback_positions: PlaybackPositions
    playback_completion: PlaybackCompletion
    backup_service: BackupService
    thumbnails: ThumbnailCache
    games: GameService
    game_progress: GameProgressService
    metadata: MetadataService
    metadata_covers: CoverService
    derivation_rules: MetadataRuleService
    local_metadata: LocalMetadataService
    metadata_matcher: MetadataMatcher
    inbox: InboxService
    mover: MoveService
    tags: TagService
    bookmarks: BookmarkService
    collections: CollectionService
    reading_lists: ReadingListsService
    images: ImageCatalogService
    storage_inventory: StorageInventory
    disk_usage: DiskUsageService
    duplicates: DuplicateFinder
    similar_images: SimilarImageFinder
    schema_version: int
    fingerprints: FingerprintIndex
    mixed: MixedCollectionService
    text_index: FullTextIndex
    undo: UndoService = field(default_factory=UndoService)
    dlsite_sync: DlsiteMetadataSync | None = None
    online_cache: OnlineSearchCache | None = None
    pre_migration_backup: Path | None = None
    playback_volumes: PlaybackVolumeStore | None = None
    update_checker: UpdateChecker | None = None
    startup_timing: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _CoreWiring:
    paths: AppPaths
    database: Database
    backup_service: BackupService
    pre_migration_backup: Path | None
    schema_version: int
    settings_store: SettingsStore
    settings: AppSettings
    translator: Translator


@dataclass(frozen=True, slots=True)
class _LibraryWiring:
    library: LibraryService
    mixed: MixedCollectionService
    fingerprints: FingerprintIndex
    thumbnails: ThumbnailCache
    games: GameService
    game_progress: GameProgressService


@dataclass(frozen=True, slots=True)
class _PlaybackReadingWiring:
    history: PlaybackHistory
    playback_positions: PlaybackPositions
    playback_completion: PlaybackCompletion
    playback_volumes: PlaybackVolumeStore


@dataclass(frozen=True, slots=True)
class _MetadataWiring:
    metadata: MetadataService
    metadata_covers: CoverService
    derivation_rules: MetadataRuleService
    local_metadata: LocalMetadataService
    online_cache: OnlineSearchCache
    metadata_matcher: MetadataMatcher


@dataclass(frozen=True, slots=True)
class _MaintenanceWiring:
    inbox: InboxService
    mover: MoveService
    tags: TagService
    bookmarks: BookmarkService
    collections: CollectionService
    reading_lists: ReadingListsService
    text_index: FullTextIndex
    images: ImageCatalogService
    storage_inventory: StorageInventory
    disk_usage: DiskUsageService
    duplicates: DuplicateFinder
    similar_images: SimilarImageFinder
    dlsite_sync: DlsiteMetadataSync | None
    update_checker: UpdateChecker


def _wire_core(
    home: Path | str | None,
    *,
    console_log: bool,
    single_instance: bool = False,
) -> _CoreWiring:
    """Prepare folders, logging, database migration, settings, and translations."""
    global _APP_INSTANCE_LOCK
    paths = AppPaths.for_home(home) if home is not None else AppPaths.discover()
    paths.ensure_writable()
    if single_instance:
        lock = QLockFile(str(paths.data_dir / ".instance.lock"))
        if not lock.tryLock(100):
            raise AppInstanceError(
                "Media Library is already running for this data folder. Close the other "
                "window and try again.\n\n媒体库已在该数据目录运行，请关闭另一个窗口后重试。"
            )
        _APP_INSTANCE_LOCK = lock
    configure_logging(paths.logs_dir, console=console_log)
    log = logging.getLogger(LOGGER_NAME)
    register_image_plugins()
    database = Database(paths.database_path)
    backup_service = BackupService(database, paths)
    if backup_service.recover_interrupted_restore():
        log.warning("Startup recovery restored the pre-restore snapshot before opening the catalog")
    # Protect an existing catalog before this version changes its schema. The
    # snapshot is verified first; if it cannot be written, startup stops and
    # the database is left at its previous schema.
    pre_migration_backup = backup_service.backup_before_migration()
    if pre_migration_backup is not None:
        log.info("Pre-migration backup ready: %s", pre_migration_backup)
    schema_version = database.initialize()
    try:
        journal_report = OperationJournal(database).reconcile()
        if journal_report.changed:
            log.warning(
                "Operation journal reconciled: %d finalized, %d failed, %d need attention",
                len(journal_report.finalized),
                len(journal_report.failed),
                len(journal_report.attention),
            )
    except OperationJournalError, sqlite3.Error:
        log.exception("Could not reconcile unfinished operations during startup")
    settings_store = SettingsStore(paths.settings_path)
    settings = settings_store.load()
    translator = Translator(settings.language)
    return _CoreWiring(
        paths=paths,
        database=database,
        backup_service=backup_service,
        pre_migration_backup=pre_migration_backup,
        schema_version=schema_version,
        settings_store=settings_store,
        settings=settings,
        translator=translator,
    )


def _wire_library(
    core: _CoreWiring,
    *,
    volume_resolver: VolumeResolver | None,
) -> _LibraryWiring:
    """Build catalog roots, mixed roots, fingerprints, thumbnails, and game services."""
    library = LibraryService(core.database, core.paths, resolver=volume_resolver)
    library.ensure_default_library()
    mixed = MixedCollectionService(core.database, core.paths, library)
    mixed.ensure_root()
    fingerprints = FingerprintIndex(core.database, library=library, resolver=library.resolver)
    thumbnails = ThumbnailCache(core.paths.thumbs_dir)
    games = GameService(core.database)
    game_progress = GameProgressService(core.database)
    return _LibraryWiring(
        library=library,
        mixed=mixed,
        fingerprints=fingerprints,
        thumbnails=thumbnails,
        games=games,
        game_progress=game_progress,
    )


def _wire_playback_reading(core: _CoreWiring) -> _PlaybackReadingWiring:
    """Build playback history/positions/completion and per-file volume memory."""
    return _PlaybackReadingWiring(
        history=PlaybackHistory(core.database),
        playback_positions=PlaybackPositions(core.database),
        playback_completion=PlaybackCompletion(core.database),
        playback_volumes=PlaybackVolumeStore(core.paths.playback_volumes_path),
    )


def _wire_metadata(core: _CoreWiring) -> _MetadataWiring:
    """Build metadata, covers, derivation rules, local probes, and online matching."""
    metadata = MetadataService(core.database)
    metadata_covers = CoverService(core.database, core.paths)
    derivation_rules = MetadataRuleService(core.database)
    derivation_rules.ensure_seeded(core.settings.language)
    local_metadata = LocalMetadataService(
        core.database,
        core.paths,
        derivation_rules,
        metadata,
        settings_supplier=core.settings_store.load,
    )
    online_cache = OnlineSearchCache(core.database)
    metadata_matcher = MetadataMatcher(
        online_registry(settings_supplier=core.settings_store.load, cache_store=online_cache)
    )
    return _MetadataWiring(
        metadata=metadata,
        metadata_covers=metadata_covers,
        derivation_rules=derivation_rules,
        local_metadata=local_metadata,
        online_cache=online_cache,
        metadata_matcher=metadata_matcher,
    )


def _wire_maintenance(
    core: _CoreWiring,
    library: _LibraryWiring,
    metadata: _MetadataWiring,
    *,
    online_metadata: bool | None,
) -> _MaintenanceWiring:
    """Build inbox, moves, tags, collections, text index, storage, and update services."""
    inbox = InboxService(core.paths)
    inbox.ensure_inbox()
    mover = MoveService(core.database, core.paths.inbox_dir)
    tags = TagService(core.database)
    bookmarks = BookmarkService(core.database, core.paths, tags)
    collections = CollectionService(core.database)
    reading_lists = ReadingListsService(core.database)
    text_index = FullTextIndex(core.database, library.library)
    images = ImageCatalogService(library.library, collections)
    storage_inventory = StorageInventory(library.library, core.paths)
    disk_usage = DiskUsageService(
        core.database,
        core.paths,
        library.library,
        inventory=storage_inventory,
    )
    duplicates = DuplicateFinder(storage_inventory)
    similar_images = SimilarImageFinder(storage_inventory)
    if online_metadata is None:
        online_metadata = os.environ.get("MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE", "").strip() not in {
            "1",
            "true",
            "yes",
        }
    dlsite_sync = (
        DlsiteMetadataSync(
            core.database,
            metadata.metadata,
            tags,
            core.paths,
            proxy_mode=core.settings.proxy_mode,
            proxy_url=core.settings.runtime_proxy_url(),
            cache_ttl_days=core.settings.metadata_cache_ttl_days,
        )
        if online_metadata
        else None
    )
    return _MaintenanceWiring(
        inbox=inbox,
        mover=mover,
        tags=tags,
        bookmarks=bookmarks,
        collections=collections,
        reading_lists=reading_lists,
        text_index=text_index,
        images=images,
        storage_inventory=storage_inventory,
        disk_usage=disk_usage,
        duplicates=duplicates,
        similar_images=similar_images,
        dlsite_sync=dlsite_sync,
        update_checker=UpdateChecker(settings_supplier=core.settings_store.load),
    )


def bootstrap(
    home: Path | str | None = None,
    *,
    console_log: bool = True,
    volume_resolver: VolumeResolver | None = None,
    online_metadata: bool | None = None,
    single_instance: bool = False,
) -> AppContext:
    """Prepare runtime folders, logging, database, settings, and translations."""
    core = _wire_core(home, console_log=console_log, single_instance=single_instance)
    library = _wire_library(core, volume_resolver=volume_resolver)
    playback_reading = _wire_playback_reading(core)
    metadata = _wire_metadata(core)
    maintenance = _wire_maintenance(
        core,
        library,
        metadata,
        online_metadata=online_metadata,
    )
    logging.getLogger(LOGGER_NAME).info(
        "Media Library %s initialized | home=%s | schema=v%s | language=%s",
        __version__,
        core.paths.home,
        core.schema_version,
        core.translator.language,
    )
    return AppContext(
        paths=core.paths,
        settings_store=core.settings_store,
        settings=core.settings,
        translator=core.translator,
        database=core.database,
        library=library.library,
        history=playback_reading.history,
        playback_positions=playback_reading.playback_positions,
        playback_completion=playback_reading.playback_completion,
        backup_service=core.backup_service,
        thumbnails=library.thumbnails,
        games=library.games,
        game_progress=library.game_progress,
        metadata=metadata.metadata,
        metadata_covers=metadata.metadata_covers,
        derivation_rules=metadata.derivation_rules,
        local_metadata=metadata.local_metadata,
        metadata_matcher=metadata.metadata_matcher,
        inbox=maintenance.inbox,
        mover=maintenance.mover,
        tags=maintenance.tags,
        bookmarks=maintenance.bookmarks,
        collections=maintenance.collections,
        reading_lists=maintenance.reading_lists,
        images=maintenance.images,
        storage_inventory=maintenance.storage_inventory,
        disk_usage=maintenance.disk_usage,
        duplicates=maintenance.duplicates,
        similar_images=maintenance.similar_images,
        schema_version=core.schema_version,
        fingerprints=library.fingerprints,
        mixed=library.mixed,
        text_index=maintenance.text_index,
        dlsite_sync=maintenance.dlsite_sync,
        online_cache=metadata.online_cache,
        pre_migration_backup=core.pre_migration_backup,
        playback_volumes=playback_reading.playback_volumes,
        update_checker=maintenance.update_checker,
        startup_timing={
            "process_started": PROCESS_STARTED_AT,
            "bootstrap_finished": time.perf_counter(),
        },
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Start the desktop application and return its exit code."""
    qt_argv = list(sys.argv if argv is None else argv)
    if "--media-worker" in qt_argv:
        from .media_worker import main as worker_main

        return worker_main()
    if "--self-check" in qt_argv:
        from .selfcheck import run_self_check

        return run_self_check()
    app = QApplication(qt_argv)
    app.setApplicationName("MediaLibrary")
    app.setOrganizationName("MediaLibrary")
    app.setApplicationVersion(__version__)
    apply_app_style(app)

    try:
        context = bootstrap(single_instance=True)
    except AppInstanceError as exc:
        QMessageBox.information(None, "Media Library", str(exc))
        return 1
    except OSError as exc:
        logging.getLogger(__name__).exception("Application startup failed (writable folder)")
        QMessageBox.critical(
            None,
            "Media Library",
            "Media Library could not write its runtime data.\n\n"
            "无法写入运行数据目录。请把程序放到本机可写文件夹，或把 "
            "MEDIA_LIBRARY_HOME 指向可写目录；不要使用 Program Files、"
            "只读网络位置或受保护的系统目录。\n\n"
            f"{exc}",
        )
        return 1
    except Exception as exc:
        logging.getLogger(__name__).exception("Application startup failed")
        QMessageBox.critical(
            None,
            "Media Library",
            f"Media Library could not start.\n\n无法启动媒体库。\n\n{exc}",
        )
        return 1

    apply_app_style(app, context.settings.theme, context.settings.language)
    window = MainWindow(context)
    window.show()
    exit_code = app.exec()
    release_instance_lock()
    logger.info("Media Library exited with code %s", exit_code)
    return exit_code


def release_instance_lock() -> None:
    """Release the GUI single-instance lock (used by ``main`` and tests)."""
    global _APP_INSTANCE_LOCK
    lock = _APP_INSTANCE_LOCK
    _APP_INSTANCE_LOCK = None
    if lock is not None:
        lock.unlock()
