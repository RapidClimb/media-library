"""Consistent local database backups, metadata export, and safe restore."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .database import MIGRATIONS, Database, apply_migrations
from .json_store import write_json_atomic
from .paths import AppPaths

logger = logging.getLogger(__name__)

_REQUIRED_TABLES = {
    "schema_migrations",
    "library_roots",
    "library_items",
    "tags",
    "bookmarks",
}
# User-facing state only: rebuildable caches (metadata/search caches, disk
# snapshots, app flags) stay out of the readable export.  Order follows the
# dependency direction of the tables (parents before children).
_EXPORT_TABLES = (
    "library_roots",
    "library_items",
    "library_item_fingerprints",
    "item_metadata_links",
    "item_metadata_fields",
    "item_manual_covers",
    "item_local_covers",
    "metadata_derivation_rules",
    "tags",
    "tag_aliases",
    "item_tags",
    "saved_filters",
    "bookmarks",
    "bookmark_tags",
    "game_targets",
    "game_actions",
    "game_sessions",
    "playback_positions",
    "playback_completion",
    "playback_sessions",
    "collections",
    "collection_items",
    "reading_positions",
    "mixed_collections",
    "mixed_nodes",
    "mixed_ignored_paths",
    "move_history",
    "maintenance_history",
    "root_scan_rules",
)


class BackupError(RuntimeError):
    """A backup / restore / export operation could not be completed safely."""


@dataclass(frozen=True, slots=True)
class RestoreResult:
    restored_from: Path
    safety_backup: Path


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


class BackupService:
    """Create verified SQLite snapshots and export user-facing metadata as JSON."""

    def __init__(self, database: Database, paths: AppPaths) -> None:
        self.database = database
        self.paths = paths

    @property
    def backups_dir(self) -> Path:
        return self.paths.data_dir / "backups"

    @property
    def exports_dir(self) -> Path:
        return self.paths.data_dir / "exports"

    def backup_database(self, destination: Path | None = None) -> Path:
        """Write a consistent snapshot using ``VACUUM INTO`` and verify it."""
        directory = self.backups_dir if destination is None else Path(destination).parent
        directory.mkdir(parents=True, exist_ok=True)
        if destination is None:
            destination = _unique_path(directory, f"library-{_timestamp()}", ".db")
        else:
            destination = Path(destination)
            if destination.exists():
                raise BackupError(f"Backup destination already exists: {destination}")
        connection = self.database.connect()
        try:
            self._write_verified_snapshot(connection, destination)
        finally:
            connection.close()
        logger.info("Database backup created: %s", destination)
        return destination

    def backup_before_migration(self) -> Path | None:
        """Snapshot an existing database before pending schema migrations run.

        Must be called *before* ``Database.connect()`` / ``Database.initialize()``
        applies migrations: the raw connection opened here never migrates, so
        the snapshot keeps the last pre-upgrade schema. Returns the backup path,
        or ``None`` when there is nothing to protect (no database yet, an empty
        database, or one that is already at the latest schema). A newer-than-
        supported schema is left alone so ``apply_migrations`` can reject it.

        Raises :class:`BackupError` when a backup is needed but cannot be
        written or verified. Callers must not migrate in that case.
        """
        database_path = Path(self.database.path)
        try:
            if not database_path.is_file() or database_path.stat().st_size == 0:
                return None
        except OSError as exc:
            raise BackupError(
                f"Could not inspect the database before migration: {exc}. "
                "The database was not migrated."
            ) from exc
        latest = max(migration.version for migration in MIGRATIONS)
        connection: sqlite3.Connection | None = None
        try:
            # Deliberately not Database.connect(): that would migrate first and
            # the pre-migration state would be lost.
            connection = sqlite3.connect(str(database_path), timeout=5.0)
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            if "schema_migrations" not in tables:
                return None
            versions = {
                int(row[0])
                for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
            }
            if not versions:
                return None
            current = max(versions)
            if current >= latest:
                return None
            self.backups_dir.mkdir(parents=True, exist_ok=True)
            destination = _unique_path(
                self.backups_dir,
                f"library-pre-migration-v{current}-to-v{latest}-{_timestamp()}",
                ".db",
            )
            self._write_verified_snapshot(connection, destination, expected_version=current)
        except BackupError as exc:
            raise BackupError(
                f"Could not create the pre-migration backup; the database was not migrated. {exc}"
            ) from exc
        except (OSError, sqlite3.Error) as exc:
            raise BackupError(
                f"Could not create the pre-migration backup; the database was not migrated. {exc}"
            ) from exc
        finally:
            if connection is not None:
                connection.close()
        logger.info(
            "Pre-migration backup created (schema v%s -> v%s): %s", current, latest, destination
        )
        return destination

    def _write_verified_snapshot(
        self,
        connection: sqlite3.Connection,
        destination: Path,
        *,
        expected_version: int | None = None,
    ) -> None:
        """Write ``VACUUM INTO`` through a temporary file, verify, then replace."""
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        try:
            temporary.unlink(missing_ok=True)
            connection.execute("VACUUM INTO ?", (str(temporary),))
            self._validate_database(temporary)
            if expected_version is not None:
                snapshot_version = BackupService._schema_version(temporary)
                if snapshot_version != expected_version:
                    raise BackupError(
                        "The pre-migration backup has schema "
                        f"v{snapshot_version} instead of v{expected_version}"
                    )
            os.replace(temporary, destination)
        except Exception as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            if isinstance(exc, BackupError):
                raise
            raise BackupError(f"Could not create database backup: {exc}") from exc

    @staticmethod
    def _schema_version(path: Path) -> int:
        connection = sqlite3.connect(str(path))
        try:
            row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            return int(row[0]) if row and row[0] is not None else 0
        finally:
            connection.close()

    def export_metadata(self, destination: Path | None = None) -> Path:
        """Write metadata, tags, bookmarks, collections, and playback/reading state to JSON."""
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        if destination is None:
            destination = _unique_path(self.exports_dir, f"metadata-{_timestamp()}", ".json")
        else:
            destination = Path(destination)
            if destination.exists():
                raise BackupError(f"Export destination already exists: {destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
        connection = self.database.connect()
        try:
            # One explicit read transaction gives every table the same
            # snapshot, even while the watcher or a metadata sync writes.
            connection.execute("BEGIN")
            tables: dict[str, list[dict[str, object]]] = {}
            for table in _EXPORT_TABLES:
                rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
                tables[table] = [dict(row) for row in rows]
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        payload = {
            "format": "media-library-metadata",
            "version": 2,
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "tables": tables,
        }
        try:
            write_json_atomic(destination, payload)
        except OSError as exc:
            raise BackupError(f"Could not export metadata: {exc}") from exc
        logger.info("Metadata exported: %s", destination)
        return destination

    def restore_database(self, source: Path) -> RestoreResult:
        """Validate ``source``, make a safety snapshot, then restore it into the live DB."""
        source_path = Path(source).expanduser().resolve()
        if not source_path.is_file():
            raise BackupError(f"Backup file does not exist: {source_path}")
        self._validate_database(source_path)
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        safety = self.backup_database(
            _unique_path(self.backups_dir, f"library-pre-restore-{_timestamp()}", ".db")
        )
        try:
            source_connection = sqlite3.connect(str(source_path))
            try:
                destination = self.database.connect()
                try:
                    source_connection.backup(destination)
                    apply_migrations(destination, MIGRATIONS)
                finally:
                    destination.close()
            finally:
                source_connection.close()
        except Exception as exc:
            logger.exception("Database restore failed; safety backup: %s", safety)
            raise BackupError(
                f"Could not restore database. Safety backup: {safety}. Error: {exc}"
            ) from exc
        logger.info("Database restored from %s (safety backup %s)", source_path, safety)
        return RestoreResult(restored_from=source_path, safety_backup=safety)

    @staticmethod
    def _validate_database(path: Path) -> None:
        try:
            connection = sqlite3.connect(str(path))
            try:
                check = connection.execute("PRAGMA integrity_check").fetchone()
                if check is None or check[0] != "ok":
                    raise BackupError("SQLite integrity check failed")
                tables = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
                if not _REQUIRED_TABLES <= tables:
                    raise BackupError("This file is not a Media Library database")
                row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
                version = int(row[0]) if row and row[0] is not None else 0
                latest = max(migration.version for migration in MIGRATIONS)
                if version > latest:
                    raise BackupError(f"Backup schema v{version} is newer than supported v{latest}")
            finally:
                connection.close()
        except BackupError:
            raise
        except sqlite3.Error as exc:
            raise BackupError(f"Not a readable SQLite database: {exc}") from exc
