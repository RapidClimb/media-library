"""Consistent local database backups, metadata export, and safe restore."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .database import MIGRATIONS, Database, apply_migrations
from .paths import AppPaths

logger = logging.getLogger(__name__)

_REQUIRED_TABLES = {
    "schema_migrations",
    "library_roots",
    "library_items",
    "tags",
    "bookmarks",
}
_EXPORT_TABLES = (
    "library_roots",
    "library_items",
    "item_metadata_links",
    "item_metadata_fields",
    "tags",
    "item_tags",
    "bookmarks",
    "bookmark_tags",
    "game_targets",
    "playback_positions",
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
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        if destination is None:
            directory.mkdir(parents=True, exist_ok=True)
            destination = _unique_path(directory, f"library-{_timestamp()}", ".db")
        else:
            destination = Path(destination)
            if destination.exists():
                raise BackupError(f"Backup destination already exists: {destination}")
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        temporary.unlink(missing_ok=True)
        try:
            connection = self.database.connect()
            try:
                connection.execute("VACUUM INTO ?", (str(temporary),))
            finally:
                connection.close()
            self._validate_database(temporary)
            os.replace(temporary, destination)
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            if isinstance(exc, BackupError):
                raise
            raise BackupError(f"Could not create database backup: {exc}") from exc
        logger.info("Database backup created: %s", destination)
        return destination

    def export_metadata(self, destination: Path | None = None) -> Path:
        """Write metadata, tags, bookmarks, targets, and positions to JSON."""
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
            "version": 1,
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "tables": tables,
        }
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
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
