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


def bootstrap(
    home: Path | str | None = None,
    *,
    console_log: bool = True,
    volume_resolver: VolumeResolver | None = None,
    online_metadata: bool | None = None,
) -> AppContext:
    """Prepare runtime folders, logging, database, settings, and translations."""
    paths = AppPaths.for_home(home) if home is not None else AppPaths.discover()
    paths.ensure_writable()
    configure_logging(paths.logs_dir, console=console_log)
    logger = logging.getLogger(LOGGER_NAME)
    register_image_plugins()
    database = Database(paths.database_path)
    backup_service = BackupService(database, paths)
    # Protect an existing catalog before this version changes its schema. The
    # snapshot is verified first; if it cannot be written, startup stops and
    # the database is left at its previous schema.
    pre_migration_backup = backup_service.backup_before_migration()
    if pre_migration_backup is not None:
        logger.info("Pre-migration backup ready: %s", pre_migration_backup)
    schema_version = database.initialize()
    try:
        journal_report = OperationJournal(database).reconcile()
        if journal_report.changed:
            logger.warning(
                "Operation journal reconciled: %d finalized, %d failed, %d need attention",
                len(journal_report.finalized),
                len(journal_report.failed),
                len(journal_report.attention),
            )
    except OperationJournalError, sqlite3.Error:
        logger.exception("Could not reconcile unfinished operations during startup")
    settings_store = SettingsStore(paths.settings_path)
    settings = settings_store.load()
    translator = Translator(settings.language)
    library = LibraryService(database, paths, resolver=volume_resolver)
    library.ensure_default_library()
    mixed = MixedCollectionService(database, paths, library)
    mixed.ensure_root()
    fingerprints = FingerprintIndex(database, library=library, resolver=library.resolver)
    history = PlaybackHistory(database)
    playback_positions = PlaybackPositions(database)
    playback_completion = PlaybackCompletion(database)
    playback_volumes = PlaybackVolumeStore(paths.playback_volumes_path)
    thumbnails = ThumbnailCache(paths.thumbs_dir)
    games = GameService(database)
    game_progress = GameProgressService(database)
    metadata = MetadataService(database)
    metadata_covers = CoverService(database, paths)
    derivation_rules = MetadataRuleService(database)
    derivation_rules.ensure_seeded(settings.language)
    local_metadata = LocalMetadataService(
        database,
        paths,
        derivation_rules,
        metadata,
        settings_supplier=settings_store.load,
    )
    online_cache = OnlineSearchCache(database)
    metadata_matcher = MetadataMatcher(
        online_registry(settings_supplier=settings_store.load, cache_store=online_cache)
    )
    inbox = InboxService(paths)
    inbox.ensure_inbox()
    mover = MoveService(database, paths.inbox_dir)
    tags = TagService(database)
    bookmarks = BookmarkService(database, paths, tags)
    collections = CollectionService(database)
    reading_lists = ReadingListsService(database)
    text_index = FullTextIndex(database, library)
    images = ImageCatalogService(library, collections)
    storage_inventory = StorageInventory(library, paths)
    disk_usage = DiskUsageService(database, paths, library, inventory=storage_inventory)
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
            database,
            metadata,
            tags,
            paths,
            proxy_mode=settings.proxy_mode,
            proxy_url=settings.runtime_proxy_url(),
            cache_ttl_days=settings.metadata_cache_ttl_days,
        )
        if online_metadata
        else None
    )
    logger.info(
        "Media Library %s initialized | home=%s | schema=v%s | language=%s",
        __version__,
        paths.home,
        schema_version,
        translator.language,
    )
    return AppContext(
        paths=paths,
        settings_store=settings_store,
        settings=settings,
        translator=translator,
        database=database,
        library=library,
        history=history,
        playback_positions=playback_positions,
        playback_completion=playback_completion,
        backup_service=backup_service,
        thumbnails=thumbnails,
        games=games,
        game_progress=game_progress,
        metadata=metadata,
        metadata_covers=metadata_covers,
        derivation_rules=derivation_rules,
        local_metadata=local_metadata,
        metadata_matcher=metadata_matcher,
        inbox=inbox,
        mover=mover,
        tags=tags,
        bookmarks=bookmarks,
        collections=collections,
        reading_lists=reading_lists,
        images=images,
        storage_inventory=storage_inventory,
        disk_usage=disk_usage,
        duplicates=duplicates,
        similar_images=similar_images,
        schema_version=schema_version,
        fingerprints=fingerprints,
        mixed=mixed,
        text_index=text_index,
        dlsite_sync=dlsite_sync,
        online_cache=online_cache,
        pre_migration_backup=pre_migration_backup,
        playback_volumes=playback_volumes,
        update_checker=UpdateChecker(settings_supplier=settings_store.load),
        startup_timing={
            "process_started": PROCESS_STARTED_AT,
            "bootstrap_finished": time.perf_counter(),
        },
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Start the desktop application and return its exit code."""
    qt_argv = list(sys.argv if argv is None else argv)
    if "--self-check" in qt_argv:
        from .selfcheck import run_self_check

        return run_self_check()
    app = QApplication(qt_argv)
    app.setApplicationName("MediaLibrary")
    app.setOrganizationName("MediaLibrary")
    app.setApplicationVersion(__version__)
    apply_app_style(app)

    try:
        context = bootstrap()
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
    logger.info("Media Library exited with code %s", exit_code)
    return exit_code
