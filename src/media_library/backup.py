"""Consistent local database backups, metadata export, and safe restore."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import msvcrt
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .database import MIGRATIONS, Database, apply_migrations
from .errors import BackupError as BackupError
from .filesystem import directory_stat, regular_file_stat
from .json_store import write_json_atomic
from .operation_journal import OperationJournal
from .paths import AppPaths
from .portable_metadata import PortableExportResult, write_portable_package
from .search_index import sync_items
from .settings import split_proxy_url_credentials
from .user_data import (
    BackupInclusion,
    RestorePolicy,
    UserDataSpec,
    full_backup_specs,
    resolve_user_data_specs,
    user_data_spec,
)

logger = logging.getLogger(__name__)

_RESTORE_MARKER_VERSION = 1
_RESTORE_LOCK_NAME = ".restore.lock"
_RESTORE_PROCESS_MUTEX = threading.Lock()
_RESTORE_COMPLETE_RESOURCE = "apply-complete"
_ROLLBACK_MANIFEST_NAME = "state.json"
_ROLLBACK_MANIFEST_LIMIT = 16 * 1024 * 1024


def _is_windows_safe_manifest_segment(segment: str) -> bool:
    """Reject Windows device names, trailing dots/spaces and illegal characters."""
    if not segment or segment != segment.rstrip(" ."):
        return False
    if any(char in _WINDOWS_FORBIDDEN_NAME_CHARS or ord(char) < 32 for char in segment):
        return False
    stem = segment.split(".", 1)[0].rstrip(" ").upper()
    return stem not in _WINDOWS_RESERVED_NAMES


FULL_BACKUP_FORMAT = "media-library-full-backup"
FULL_BACKUP_VERSION = 2
SUPPORTED_FULL_BACKUP_VERSIONS = (1, 2)
FULL_BACKUP_SUFFIX = ".mlfull.zip"
ALLOWED_FULL_BACKUP_ENTRIES = frozenset(
    spec.relative_path
    for spec in full_backup_specs(FULL_BACKUP_VERSION)
    if spec.backup_inclusion is BackupInclusion.FILE
)
METADATA_EXPORT_FORMAT = "media-library-metadata"
METADATA_IMPORT_ORIGINS = frozenset({"manual", "local", "provider"})
MAX_FULL_BACKUP_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_FULL_BACKUP_ENTRIES = 50_000
MAX_FULL_BACKUP_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)
_WINDOWS_FORBIDDEN_NAME_CHARS = frozenset('<>"|?*')
MAX_METADATA_IMPORT_FILE_BYTES = 32 * 1024 * 1024
MAX_METADATA_IMPORT_TABLES = 64
MAX_METADATA_IMPORT_ROWS_PER_TABLE = 100_000
MAX_METADATA_IMPORT_TOTAL_ROWS = 500_000
MAX_METADATA_IMPORT_FIELDS_PER_ROW = 128
MAX_METADATA_IMPORT_DEPTH = 8
MAX_METADATA_IMPORT_TABLE_CHARS = 128
MAX_METADATA_IMPORT_KEY_CHARS = 128
MAX_METADATA_IMPORT_FIELD_CHARS = 128
MAX_METADATA_IMPORT_VALUE_CHARS = 65_536
_ZIP_COPY_CHUNK_BYTES = 1024 * 1024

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
    "reader_profiles",
    "reading_lists",
    "reading_list_items",
    "game_progress",
    "mixed_collections",
    "mixed_nodes",
    "mixed_ignored_paths",
    "move_history",
    "maintenance_history",
    "root_scan_rules",
)


@dataclass(frozen=True, slots=True)
class RestoreResult:
    restored_from: Path
    safety_backup: Path


@dataclass(frozen=True, slots=True)
class FullRestoreResult:
    restored_from: Path
    safety_backup: Path
    schema_version: int
    restored_files: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MetadataImportConflict:
    item_id: int
    item_name: str
    field: str
    current_origin: str
    current_value: str
    incoming_origin: str
    incoming_value: str


@dataclass(frozen=True, slots=True)
class MetadataImportPreview:
    source: Path
    matched_items: int
    unmatched_items: int
    new_fields: int
    updated_fields: int
    unchanged_fields: int
    conflicts: tuple[MetadataImportConflict, ...]


@dataclass(frozen=True, slots=True)
class MetadataImportResult:
    source: Path
    matched_items: int
    applied_fields: int
    skipped_conflicts: int
    changed_item_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _MetadataOperation:
    item_id: int
    field: str
    origin: str
    value: str
    provider_id: str | None
    source_detail: str | None
    updated_at: str
    is_new: bool


@dataclass(frozen=True, slots=True)
class _MetadataImportPlan:
    matched_items: int
    unmatched_items: int
    operations: tuple[_MetadataOperation, ...]
    unchanged_fields: int
    conflicts: tuple[MetadataImportConflict, ...]
    changed_item_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _RollbackFile:
    relative_path: str
    destination: Path
    snapshot: Path | None
    existed: bool
    sha256: str | None
    size: int


@dataclass(frozen=True, slots=True)
class _RollbackDirectory:
    relative_path: str
    destination: Path
    existed: bool
    files: dict[str, tuple[Path, str, int]]


@dataclass(frozen=True, slots=True)
class _RestoreRollbackState:
    database_snapshot: Path
    resources: dict[str, _RollbackFile | _RollbackDirectory]


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _update_digest_value(hasher: Any, value: object) -> None:
    if value is None:
        tag, data = b"n", b""
    elif isinstance(value, int):
        tag, data = b"i", str(value).encode("ascii")
    elif isinstance(value, float):
        tag, data = b"f", repr(value).encode("ascii")
    elif isinstance(value, str):
        tag, data = b"s", value.encode("utf-8")
    elif isinstance(value, bytes):
        tag, data = b"b", value
    else:  # pragma: no cover - SQLite only returns the types above
        tag, data = b"o", repr(value).encode("utf-8")
    hasher.update(tag + len(data).to_bytes(8, "big") + data)


def _connection_logical_digest(connection: sqlite3.Connection) -> str:
    outer = hashlib.sha256()
    tables = [
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]
    for table in tables:
        quoted_table = _quote_identifier(table)
        sql_row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        table_sql = str(sql_row[0] or "") if sql_row else ""
        if "WITHOUT ROWID" in table_sql.upper():
            pk_cols = [
                (int(row[0]), str(row[1]))
                for row in connection.execute(f"PRAGMA table_info({quoted_table})").fetchall()
                if int(row[5]) > 0
            ]
            pk_cols.sort(key=lambda item: item[0])
            order_sql = ", ".join(_quote_identifier(name) for _pk, name in pk_cols)
        else:
            order_sql = "rowid"
        query = f"SELECT * FROM {quoted_table} ORDER BY {order_sql}"
        cursor = connection.execute(query)
        table_hasher = hashlib.sha256()
        row_count = 0
        while True:
            batch = cursor.fetchmany(1000)
            if not batch:
                break
            for row in batch:
                row_hasher = hashlib.sha256()
                for value in row:
                    _update_digest_value(row_hasher, value)
                table_hasher.update(row_hasher.digest())
                row_count += 1
        cursor.close()
        _update_digest_value(outer, table)
        outer.update(table_hasher.digest() + row_count.to_bytes(8, "big"))
    return outer.hexdigest()


def _copy_snapshot_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def _copy_settings_snapshot_file(source: Path, destination: Path) -> None:
    """Copy settings for backup with legacy secrets stripped.

    The backup boundary must not trust that an earlier startup migration
    rewrote the live config: a legacy plaintext TMDB key or malformed proxy
    URL may still be on disk and must never enter a package.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, ValueError:
        _copy_snapshot_file(source, destination)
        return
    if not isinstance(raw, dict):
        _copy_snapshot_file(source, destination)
        return
    sanitized_settings = dict(raw)
    sanitized_settings.pop("tmdb_api_key", None)
    proxy_url = sanitized_settings.get("proxy_url")
    if isinstance(proxy_url, str) and proxy_url.strip():
        try:
            clean_url, _username, _password = split_proxy_url_credentials(proxy_url)
        except ValueError:
            # A malformed URL can still contain userinfo.  Dropping it from a
            # backup is safer than copying an unknown credential shape.
            sanitized_settings["proxy_url"] = ""
        else:
            sanitized_settings["proxy_url"] = clean_url
    write_json_atomic(destination, sanitized_settings)


def _verify_written_package(path: Path, manifest_bytes: bytes, manifest: dict[str, Any]) -> None:
    """Re-open a freshly written zip and verify entries, sizes and hashes."""
    files: dict[str, Any] = manifest["files"]
    expected_names = {"manifest.json", *files}
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_FULL_BACKUP_ENTRIES:
                raise BackupError("Full backup verification failed: too many entries")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or set(names) != expected_names:
                raise BackupError("Full backup verification failed: unexpected entries")
            with archive.open("manifest.json") as handle:
                stored_manifest = handle.read(MAX_FULL_BACKUP_MANIFEST_BYTES + 1)
            if stored_manifest != manifest_bytes:
                raise BackupError("Full backup verification failed: manifest mismatch")
            for name, info in files.items():
                expected_size = int(info["size"])
                expected_digest = str(info["sha256"]).lower()
                digest = hashlib.sha256()
                written = 0
                with archive.open(name) as member:
                    while True:
                        chunk = member.read(_ZIP_COPY_CHUNK_BYTES)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > expected_size:
                            raise BackupError(
                                f"Full backup verification failed: size mismatch for {name}"
                            )
                        digest.update(chunk)
                if written != expected_size or digest.hexdigest() != expected_digest:
                    raise BackupError(
                        f"Full backup verification failed: checksum mismatch for {name}"
                    )
    except BackupError:
        raise
    except (
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
        ValueError,
        EOFError,
        zlib.error,
    ) as exc:
        raise BackupError(f"Full backup verification failed: {exc}") from exc


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def _validate_metadata_extra_tree(value: Any, *, depth: int) -> None:
    if depth > MAX_METADATA_IMPORT_DEPTH:
        raise BackupError(
            f"Metadata export is nested too deeply (limit: {MAX_METADATA_IMPORT_DEPTH})",
            code="metadata_import_invalid_structure",
        )
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > MAX_METADATA_IMPORT_KEY_CHARS:
                raise BackupError(
                    "Metadata export has an invalid field name "
                    f"(limit: {MAX_METADATA_IMPORT_KEY_CHARS} characters)",
                    code="metadata_import_value_too_long",
                )
            _validate_metadata_extra_tree(item, depth=depth + 1)
        return
    if isinstance(value, list):
        if len(value) > MAX_METADATA_IMPORT_TOTAL_ROWS:
            raise BackupError(
                f"Metadata export has too many rows (limit: {MAX_METADATA_IMPORT_TOTAL_ROWS})",
                code="metadata_import_too_many_rows",
            )
        for item in value:
            _validate_metadata_extra_tree(item, depth=depth + 1)
        return
    if isinstance(value, str):
        if len(value) > MAX_METADATA_IMPORT_VALUE_CHARS:
            raise BackupError(
                "Metadata export contains a string value that is too long "
                f"(limit: {MAX_METADATA_IMPORT_VALUE_CHARS} characters)",
                code="metadata_import_value_too_long",
            )
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise BackupError(
                "Metadata export contains a non-finite number",
                code="metadata_import_invalid_structure",
            )
        return
    if value is None or isinstance(value, (bool, int)):
        return
    raise BackupError(
        "Metadata export contains an unsupported value type",
        code="metadata_import_invalid_structure",
    )


def _validate_metadata_import_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("format") != METADATA_EXPORT_FORMAT:
        raise BackupError(
            "This file is not a Media Library metadata export",
            code="metadata_import_invalid_structure",
        )
    version = payload.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version not in (1, 2):
        raise BackupError(
            f"Unsupported metadata export version: {version!r}",
            code="metadata_import_invalid_structure",
        )
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        raise BackupError(
            "Metadata export has no tables mapping",
            code="metadata_import_invalid_structure",
        )
    if len(tables) > MAX_METADATA_IMPORT_TABLES:
        raise BackupError(
            f"Metadata export has too many tables (limit: {MAX_METADATA_IMPORT_TABLES})",
            code="metadata_import_invalid_structure",
        )
    if not isinstance(tables.get("library_items"), list):
        raise BackupError(
            "Metadata export has no library_items table",
            code="metadata_import_invalid_structure",
        )
    for optional in ("item_metadata_fields", "library_roots"):
        if optional in tables and not isinstance(tables[optional], list):
            raise BackupError(
                f"Metadata export has an invalid {optional} table",
                code="metadata_import_invalid_structure",
            )

    total_rows = 0
    for table_name, rows in tables.items():
        if (
            not isinstance(table_name, str)
            or not table_name
            or len(table_name) > MAX_METADATA_IMPORT_TABLE_CHARS
        ):
            raise BackupError(
                "Metadata export has an invalid table name",
                code="metadata_import_invalid_structure",
            )
        if not isinstance(rows, list):
            raise BackupError(
                f"Metadata export table {table_name} is not a list",
                code="metadata_import_invalid_structure",
            )
        if len(rows) > MAX_METADATA_IMPORT_ROWS_PER_TABLE:
            raise BackupError(
                f"Metadata export table {table_name} has too many rows "
                f"(limit: {MAX_METADATA_IMPORT_ROWS_PER_TABLE})",
                code="metadata_import_too_many_rows",
            )
        total_rows += len(rows)
        if total_rows > MAX_METADATA_IMPORT_TOTAL_ROWS:
            raise BackupError(
                f"Metadata export has too many rows (limit: {MAX_METADATA_IMPORT_TOTAL_ROWS})",
                code="metadata_import_too_many_rows",
            )
        for row in rows:
            if not isinstance(row, dict):
                raise BackupError(
                    f"Metadata export table {table_name} contains a non-object row",
                    code="metadata_import_invalid_structure",
                )
            if len(row) > MAX_METADATA_IMPORT_FIELDS_PER_ROW:
                raise BackupError(
                    f"Metadata export row in {table_name} has too many fields "
                    f"(limit: {MAX_METADATA_IMPORT_FIELDS_PER_ROW})",
                    code="metadata_import_invalid_structure",
                )
            for key, value in row.items():
                if not isinstance(key, str) or len(key) > MAX_METADATA_IMPORT_KEY_CHARS:
                    raise BackupError(
                        "Metadata export has an invalid field name "
                        f"(limit: {MAX_METADATA_IMPORT_KEY_CHARS} characters)",
                        code="metadata_import_value_too_long",
                    )
                if not (
                    value is None
                    or isinstance(value, (str, int, bool))
                    or (isinstance(value, float) and math.isfinite(value))
                ):
                    raise BackupError(
                        f"Metadata export row in {table_name} has an invalid value type",
                        code="metadata_import_invalid_structure",
                    )
                if isinstance(value, str) and len(value) > MAX_METADATA_IMPORT_VALUE_CHARS:
                    raise BackupError(
                        "Metadata export contains a string value that is too long "
                        f"(limit: {MAX_METADATA_IMPORT_VALUE_CHARS} characters)",
                        code="metadata_import_value_too_long",
                    )
                if (
                    table_name == "item_metadata_fields"
                    and key == "field"
                    and isinstance(value, str)
                    and len(value) > MAX_METADATA_IMPORT_FIELD_CHARS
                ):
                    raise BackupError(
                        "Metadata export contains a metadata field name that is too long "
                        f"(limit: {MAX_METADATA_IMPORT_FIELD_CHARS} characters)",
                        code="metadata_import_value_too_long",
                    )

    for key, value in payload.items():
        if key == "tables":
            continue
        if not isinstance(key, str) or len(key) > MAX_METADATA_IMPORT_KEY_CHARS:
            raise BackupError(
                "Metadata export has an invalid top-level field name",
                code="metadata_import_value_too_long",
            )
        if isinstance(value, str) and len(value) > MAX_METADATA_IMPORT_VALUE_CHARS:
            raise BackupError(
                "Metadata export contains a string value that is too long "
                f"(limit: {MAX_METADATA_IMPORT_VALUE_CHARS} characters)",
                code="metadata_import_value_too_long",
            )
        if isinstance(value, (dict, list)):
            _validate_metadata_extra_tree(value, depth=1)
    return payload


class BackupService:
    """Create verified SQLite snapshots and export user-facing metadata as JSON."""

    def __init__(self, database: Database, paths: AppPaths) -> None:
        self.database = database
        self.paths = paths
        self.journal = OperationJournal(database)

    @property
    def backups_dir(self) -> Path:
        return self.paths.data_dir / "backups"

    @property
    def restore_rollback_dir(self) -> Path:
        return self.backups_dir / "restore-rollback"

    @property
    def active_restore_marker_path(self) -> Path:
        return self.backups_dir / "active-restore.json"

    @property
    def exports_dir(self) -> Path:
        return self.paths.data_dir / "exports"

    def backup_database(self, destination: Path | None = None) -> Path:
        """Write a database backup, serialized with restores and other backups."""
        with self._restore_process_lock() as acquired:
            if not acquired:
                raise BackupError(
                    "Another backup or restore operation is in progress; nothing was backed up."
                )
            return self._backup_database_locked(destination)

    def _backup_database_locked(self, destination: Path | None = None) -> Path:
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
        """Create a pre-migration snapshot while holding the backup/restore lock."""
        with self._restore_process_lock() as acquired:
            if not acquired:
                raise BackupError(
                    "Another backup or restore operation is in progress; the database was "
                    "not migrated."
                )
            return self._backup_before_migration_locked()

    def _backup_before_migration_locked(self) -> Path | None:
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
        op_key = f"metadata-export:{uuid.uuid4()}"
        op_id = self.journal.begin(
            "metadata-export",
            op_key,
            {
                "format": "metadata-json",
                "version": 2,
                "destination_path": str(destination),
            },
        )
        self.journal.mark_prepared(op_id)
        try:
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
        except Exception as exc:
            try:
                self.journal.mark_failed(op_id, f"{type(exc).__name__}: {exc}", retryable=True)
            except Exception:
                logger.exception("Could not record failed metadata export")
            raise
        try:
            self.journal.mark_applied(op_id, "export", detail=destination.name)
            self.journal.mark_done(op_id)
        except Exception:
            logger.exception("Could not finalize metadata export journal")
        logger.info("Metadata exported: %s", destination)
        return destination

    def export_portable_metadata(
        self, destination: Path | None = None, *, archive: bool = False
    ) -> PortableExportResult:
        """Write XMP sidecars under source-relative paths plus manifest.json."""
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        if destination is None:
            destination = _unique_path(
                self.exports_dir,
                f"metadata-package-{_timestamp()}",
                ".zip" if archive else "",
            )
        else:
            destination = Path(destination)
            if destination.exists():
                raise BackupError(f"Export destination already exists: {destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
        op_key = f"portable-export:{uuid.uuid4()}"
        op_id = self.journal.begin(
            "portable-export",
            op_key,
            {
                "format": "portable-metadata",
                "archive": bool(archive),
                "destination_path": str(destination),
            },
        )
        self.journal.mark_prepared(op_id)
        try:
            result = write_portable_package(self.database, destination, archive=archive)
        except Exception as exc:
            try:
                self.journal.mark_failed(op_id, f"{type(exc).__name__}: {exc}", retryable=True)
            except Exception:
                logger.exception("Could not record failed portable metadata export")
            raise
        try:
            self.journal.mark_applied(op_id, "export", detail="archive" if archive else "directory")
            self.journal.mark_done(op_id)
        except Exception:
            logger.exception("Could not finalize portable metadata export journal")
        logger.info(
            "Portable metadata exported: %s (%d sidecars, %d skipped)",
            result.package,
            result.sidecars,
            result.skipped,
        )
        return result

    def backup_full(
        self,
        destination: Path | None = None,
        *,
        specs: Sequence[UserDataSpec] | None = None,
    ) -> Path:
        """Write a full backup, serialized with restores and other backups."""
        with self._restore_process_lock() as acquired:
            if not acquired:
                raise BackupError(
                    "Another backup or restore operation is in progress; nothing was backed up."
                )
            return self._backup_full_locked(destination, specs=specs)

    def _backup_full_locked(
        self,
        destination: Path | None = None,
        *,
        specs: Sequence[UserDataSpec] | None = None,
    ) -> Path:
        """Write a portable zip package with the manifest's user assets."""
        resolved = resolve_user_data_specs(specs)
        library = user_data_spec("library", resolved)
        directory = self.backups_dir if destination is None else Path(destination).parent
        directory.mkdir(parents=True, exist_ok=True)
        if destination is None:
            destination = _unique_path(
                directory, f"media-library-full-{_timestamp()}", FULL_BACKUP_SUFFIX
            )
        else:
            destination = Path(destination)
            if destination.exists():
                raise BackupError(f"Backup destination already exists: {destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix="ml-full-backup-") as tmp:
                # Every source is copied into a private snapshot first; the
                # manifest hashes and the zip both read only those fixed copies
                # so concurrent live edits cannot produce an unrecoverable zip.
                snapshot_root = Path(tmp) / "snapshot"
                snapshot_root.mkdir(parents=True, exist_ok=True)
                snapshot = snapshot_root / library.relative_path
                connection = self.database.connect()
                try:
                    self._write_verified_snapshot(connection, snapshot)
                finally:
                    connection.close()
                entries: dict[str, Path] = {library.relative_path: snapshot}
                for spec in full_backup_specs(FULL_BACKUP_VERSION, resolved):
                    if spec.id == library.id:
                        continue
                    if spec.backup_inclusion is BackupInclusion.FILE:
                        source = spec.path_for(self.paths)
                        if regular_file_stat(source) is None:
                            continue
                        staged = snapshot_root / spec.relative_path
                        if spec.id == "settings":
                            _copy_settings_snapshot_file(source, staged)
                        else:
                            _copy_snapshot_file(source, staged)
                        self._validate_staged_optional_file(spec, staged)
                        entries[spec.relative_path] = staged
                    elif spec.backup_inclusion is BackupInclusion.DIRECTORY:
                        asset_dir = spec.path_for(self.paths)
                        if directory_stat(asset_dir) is None:
                            continue
                        for asset in sorted(asset_dir.iterdir()):
                            if (
                                not asset.name.startswith(".")
                                and regular_file_stat(asset) is not None
                            ):
                                name = f"{spec.relative_path}/{asset.name}"
                                staged = snapshot_root / name
                                _copy_snapshot_file(asset, staged)
                                entries[name] = staged
                manifest: dict[str, Any] = {
                    "format": FULL_BACKUP_FORMAT,
                    "version": FULL_BACKUP_VERSION,
                    "app_version": __version__,
                    "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "schema_version": self._schema_version(snapshot),
                    "files": {
                        name: {"size": path.stat().st_size, "sha256": _sha256_file(path)}
                        for name, path in entries.items()
                    },
                }
                # Refuse to create a package that restore_full_backup() would
                # reject. manifest.json itself also counts toward the zip limit.
                self._validate_full_manifest(manifest, specs=resolved)
                manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
                if len(manifest_bytes) > MAX_FULL_BACKUP_MANIFEST_BYTES:
                    raise BackupError("Full backup manifest is too large")
                declared_size = len(manifest_bytes) + sum(
                    int(info["size"]) for info in manifest["files"].values()
                )
                if declared_size > MAX_FULL_BACKUP_UNCOMPRESSED_BYTES:
                    raise BackupError("Full backup package is too large to restore")
                temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
                try:
                    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
                        archive.writestr("manifest.json", manifest_bytes)
                        for name, path in entries.items():
                            archive.write(path, name)
                    _verify_written_package(temporary, manifest_bytes, manifest)
                    os.replace(temporary, destination)
                finally:
                    temporary.unlink(missing_ok=True)
        except BackupError:
            raise
        except Exception as exc:
            raise BackupError(f"Could not create full backup: {exc}") from exc
        logger.info("Full backup created: %s", destination)
        return destination

    @staticmethod
    def _validate_staged_optional_file(spec: UserDataSpec, staged: Path) -> None:
        if spec.validator is None:
            return
        try:
            spec.validator(staged)
        except ValueError as exc:
            raise BackupError(f"Full backup {spec.relative_path} is invalid: {exc}") from exc

    @staticmethod
    def _validate_full_manifest(
        manifest: Any, *, specs: Sequence[UserDataSpec] | None = None
    ) -> dict[str, Any]:
        resolved = resolve_user_data_specs(specs)
        if not isinstance(manifest, dict):
            raise BackupError("Full backup manifest is not a JSON object")
        if manifest.get("format") != FULL_BACKUP_FORMAT:
            raise BackupError("This file is not a Media Library full backup package")
        version = manifest.get("version")
        if isinstance(version, bool) or not isinstance(version, int):
            raise BackupError("Full backup package has no valid version")
        if version not in SUPPORTED_FULL_BACKUP_VERSIONS:
            supported = ", ".join(f"v{value}" for value in SUPPORTED_FULL_BACKUP_VERSIONS)
            raise BackupError(
                f"Unsupported full backup package version v{version} (supported {supported})"
            )
        files = manifest.get("files")
        library_name = user_data_spec("library", resolved).relative_path
        if not isinstance(files, dict) or library_name not in files:
            raise BackupError(f"Full backup manifest is missing {library_name}")
        if len(files) + 1 > MAX_FULL_BACKUP_ENTRIES:
            raise BackupError("Full backup package has too many entries")
        included = full_backup_specs(version, resolved)
        file_entries = {
            spec.relative_path for spec in included if spec.backup_inclusion is BackupInclusion.FILE
        }
        directory_entries = {
            spec.relative_path
            for spec in included
            if spec.backup_inclusion is BackupInclusion.DIRECTORY
        }
        total_size = 0
        for name, info in files.items():
            if not isinstance(name, str) or not name:
                raise BackupError("Full backup manifest has an unsafe file name")
            normalized = name.replace("\\", "/")
            parts = normalized.split("/")
            if "\\" in name or ":" in name or any(part in ("", ".", "..") for part in parts):
                raise BackupError(f"Full backup manifest has an unsafe path: {name}")
            if any(not _is_windows_safe_manifest_segment(part) for part in parts):
                raise BackupError(f"Full backup manifest has an unsafe path: {name}")
            if name not in file_entries and not (len(parts) == 2 and parts[0] in directory_entries):
                raise BackupError(f"Full backup manifest has an unexpected path: {name}")
            if not isinstance(info, dict):
                raise BackupError(f"Full backup manifest entry is invalid: {name}")
            size = info.get("size")
            digest = info.get("sha256")
            if (
                isinstance(size, bool)
                or not isinstance(size, int)
                or size < 0
                or not isinstance(digest, str)
                or len(digest) != 64
                or any(char not in "0123456789abcdefABCDEF" for char in digest)
            ):
                raise BackupError(f"Full backup manifest entry is incomplete: {name}")
            total_size += size
            if total_size > MAX_FULL_BACKUP_UNCOMPRESSED_BYTES:
                raise BackupError("Full backup package is too large to restore")
        return manifest

    def _extract_full_package(
        self, source: Path, staging: Path, *, specs: Sequence[UserDataSpec] | None = None
    ) -> dict[str, Any]:
        resolved = resolve_user_data_specs(specs)
        library = user_data_spec("library", resolved)
        try:
            with zipfile.ZipFile(source) as archive:
                infos = archive.infolist()
                if len(infos) > MAX_FULL_BACKUP_ENTRIES:
                    raise BackupError("Full backup package has too many entries")
                names = {info.filename for info in infos}
                if "manifest.json" not in names:
                    raise BackupError("Full backup package is missing manifest.json")
                try:
                    with archive.open("manifest.json") as handle:
                        manifest_bytes = handle.read(MAX_FULL_BACKUP_MANIFEST_BYTES + 1)
                except (
                    zipfile.BadZipFile,
                    OSError,
                    RuntimeError,
                    NotImplementedError,
                    ValueError,
                    zlib.error,
                ) as exc:
                    raise BackupError(f"Full backup manifest could not be read: {exc}") from exc
                if len(manifest_bytes) > MAX_FULL_BACKUP_MANIFEST_BYTES:
                    raise BackupError("Full backup manifest is too large")
                try:
                    manifest = json.loads(manifest_bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise BackupError(f"Full backup manifest is not valid JSON: {exc}") from exc
                manifest = self._validate_full_manifest(manifest, specs=resolved)
                files: dict[str, Any] = manifest["files"]
                for name, info in files.items():
                    if name not in names:
                        raise BackupError(f"Full backup package is missing {name}")
                    expected_size = int(info["size"])
                    target = staging / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    digest = hashlib.sha256()
                    written = 0
                    try:
                        with archive.open(name) as member, target.open("wb") as output:
                            while True:
                                chunk = member.read(_ZIP_COPY_CHUNK_BYTES)
                                if not chunk:
                                    break
                                written += len(chunk)
                                if written > expected_size:
                                    raise BackupError(f"Full backup file size mismatch: {name}")
                                digest.update(chunk)
                                output.write(chunk)
                    except BackupError:
                        raise
                    except (
                        zipfile.BadZipFile,
                        OSError,
                        RuntimeError,
                        NotImplementedError,
                        ValueError,
                        EOFError,
                        zlib.error,
                    ) as exc:
                        raise BackupError(f"Full backup file is damaged: {name} ({exc})") from exc
                    if written != expected_size:
                        raise BackupError(f"Full backup file size mismatch: {name}")
                    if digest.hexdigest() != str(info["sha256"]).lower():
                        raise BackupError(f"Full backup file checksum mismatch: {name}")
            self._validate_database(staging / library.relative_path)
            for spec in full_backup_specs(int(manifest["version"]), resolved):
                if spec.id == library.id or spec.validator is None:
                    continue
                if spec.backup_inclusion is not BackupInclusion.FILE:
                    continue
                if spec.relative_path not in files:
                    continue
                staged = staging / spec.relative_path
                if not staged.is_file():
                    continue
                try:
                    spec.validator(staged)
                except ValueError as exc:
                    raise BackupError(
                        f"Full backup {spec.relative_path} is invalid: {exc}"
                    ) from exc
            return manifest
        except BackupError:
            raise
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, ValueError) as exc:
            raise BackupError(f"Not a readable full backup package: {exc}") from exc

    def _require_regular_restore_directory(self, path: Path, label: str) -> bool:
        """Return whether *path* exists as a real directory; reject links.

        Restore substitutes whole directories only after this check.  Opening
        a junction or symlink here would make ``iterdir``/``unlink``/copy
        operations retarget files outside the application's data directory.
        Transparent storage reparse points remain allowed through
        :func:`media_library.filesystem.directory_stat`.
        """
        data_dir = self.paths.data_dir
        if os.path.lexists(data_dir) and directory_stat(data_dir) is None:
            raise BackupError(
                f"Restore data directory is not a regular directory or link: {data_dir}"
            )
        if directory_stat(path) is not None:
            return True
        if os.path.lexists(path):
            raise BackupError(
                f"Restore target is not a regular directory (link or non-directory): {label}"
            )
        return False

    @staticmethod
    def _copy_atomic(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        try:
            shutil.copyfile(source, temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    def _capture_restore_rollback(
        self,
        manifest: dict[str, Any],
        resolved: Sequence[UserDataSpec],
        rollback_root: Path,
    ) -> _RestoreRollbackState:
        rollback_root.mkdir(parents=True, exist_ok=False)
        database_snapshot = rollback_root / "library.db"
        connection = self.database.connect()
        try:
            self._write_verified_snapshot(connection, database_snapshot)
        finally:
            connection.close()
        self._schema_version(database_snapshot)
        resources: dict[str, _RollbackFile | _RollbackDirectory] = {}
        library = user_data_spec("library", resolved)
        files = manifest["files"]
        for spec in full_backup_specs(int(manifest["version"]), resolved):
            if spec.id == library.id:
                continue
            if (
                spec.backup_inclusion is BackupInclusion.FILE
                and spec.restore_policy is RestorePolicy.REPLACE_FILE
                and spec.relative_path in files
            ):
                destination = spec.path_for(self.paths)
                if destination.is_file():
                    snapshot = rollback_root / spec.relative_path
                    _copy_snapshot_file(destination, snapshot)
                    resources[spec.id] = _RollbackFile(
                        relative_path=spec.relative_path,
                        destination=destination,
                        snapshot=snapshot,
                        existed=True,
                        sha256=_sha256_file(snapshot),
                        size=snapshot.stat().st_size,
                    )
                else:
                    resources[spec.id] = _RollbackFile(
                        relative_path=spec.relative_path,
                        destination=destination,
                        snapshot=None,
                        existed=False,
                        sha256=None,
                        size=0,
                    )
            elif (
                spec.backup_inclusion is BackupInclusion.DIRECTORY
                and spec.restore_policy is RestorePolicy.REPLACE_DIRECTORY
            ):
                destination = spec.path_for(self.paths)
                existed = self._require_regular_restore_directory(destination, spec.relative_path)
                captured: dict[str, tuple[Path, str, int]] = {}
                if existed:
                    for asset in sorted(destination.iterdir()):
                        if not asset.is_file() or asset.name.startswith("."):
                            continue
                        snapshot = rollback_root / spec.relative_path / asset.name
                        _copy_snapshot_file(asset, snapshot)
                        captured[asset.name] = (
                            snapshot,
                            _sha256_file(snapshot),
                            snapshot.stat().st_size,
                        )
                resources[spec.id] = _RollbackDirectory(
                    relative_path=spec.relative_path,
                    destination=destination,
                    existed=existed,
                    files=captured,
                )
        state = _RestoreRollbackState(
            database_snapshot=database_snapshot,
            resources=resources,
        )
        self._write_rollback_manifest(rollback_root, state, int(manifest["version"]))
        return state

    def _write_rollback_manifest(
        self,
        rollback_root: Path,
        state: _RestoreRollbackState,
        backup_format_version: int,
    ) -> None:
        resources: dict[str, Any] = {}
        for spec_id, entry in state.resources.items():
            if isinstance(entry, _RollbackFile):
                resources[spec_id] = {
                    "type": "file",
                    "relative_path": entry.relative_path,
                    "existed": entry.existed,
                    "sha256": entry.sha256,
                    "size": entry.size,
                }
            else:
                resources[spec_id] = {
                    "type": "directory",
                    "relative_path": entry.relative_path,
                    "existed": entry.existed,
                    "files": {
                        name: [digest, size] for name, (_path, digest, size) in entry.files.items()
                    },
                }
        write_json_atomic(
            rollback_root / _ROLLBACK_MANIFEST_NAME,
            {
                "version": 1,
                "backup_format_version": int(backup_format_version),
                "resources": resources,
            },
        )

    def _load_rollback_state(
        self,
        rollback_root: Path,
        *,
        specs: Sequence[UserDataSpec] | None = None,
    ) -> _RestoreRollbackState:
        if rollback_root.resolve().parent != self.restore_rollback_dir.resolve():
            raise BackupError("Rollback snapshot directory is outside the dedicated store.")
        manifest_path = rollback_root / _ROLLBACK_MANIFEST_NAME
        if not manifest_path.is_file() or manifest_path.stat().st_size > _ROLLBACK_MANIFEST_LIMIT:
            raise BackupError("Rollback manifest is missing or oversized.")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1:
            raise BackupError("Unsupported rollback manifest version.")
        backup_format_version = data.get("backup_format_version")
        raw_resources = data.get("resources")
        if isinstance(backup_format_version, bool) or not isinstance(backup_format_version, int):
            raise BackupError("Invalid rollback format version.")
        if not isinstance(raw_resources, dict):
            raise BackupError("Invalid rollback resource table.")

        database_snapshot = rollback_root / "library.db"
        if not database_snapshot.is_file():
            raise BackupError("Rollback database snapshot is missing.")

        resolved = resolve_user_data_specs(specs)
        known = {
            spec.id: spec
            for spec in full_backup_specs(int(backup_format_version), resolved)
            if spec.id != "library"
        }
        resources: dict[str, _RollbackFile | _RollbackDirectory] = {}
        for spec_id, raw in raw_resources.items():
            if spec_id not in known or not isinstance(raw, dict):
                continue
            spec = known[spec_id]
            if raw.get("relative_path") != spec.relative_path or not isinstance(
                raw.get("existed"), bool
            ):
                raise BackupError("Rollback resource metadata mismatch.")
            existed = bool(raw["existed"])
            if raw.get("type") == "file":
                if not spec.backup_inclusion == BackupInclusion.FILE:
                    raise BackupError("Rollback file resource type mismatch.")
                sha = raw.get("sha256")
                size = raw.get("size")
                if existed and (not isinstance(sha, str) or not sha):
                    raise BackupError("Rollback file digest is missing.")
                snapshot = (rollback_root / spec.relative_path) if existed else None
                resources[spec_id] = _RollbackFile(
                    relative_path=spec.relative_path,
                    destination=spec.path_for(self.paths),
                    snapshot=snapshot,
                    existed=existed,
                    sha256=sha if isinstance(sha, str) else None,
                    size=int(size) if isinstance(size, int) and not isinstance(size, bool) else 0,
                )
            elif raw.get("type") == "directory":
                raw_files = raw.get("files")
                if not isinstance(raw_files, dict):
                    raise BackupError("Rollback directory file list is invalid.")
                files: dict[str, tuple[Path, str, int]] = {}
                for name, item in raw_files.items():
                    if (
                        not isinstance(name, str)
                        or not name
                        or name.startswith(".")
                        or "/" in name
                        or "\\" in name
                        or not isinstance(item, list)
                        or len(item) != 2
                        or not isinstance(item[0], str)
                        or isinstance(item[1], bool)
                        or not isinstance(item[1], int)
                        or item[1] < 0
                    ):
                        raise BackupError("Invalid rollback directory entry.")
                    files[name] = (
                        rollback_root / spec.relative_path / name,
                        item[0],
                        int(item[1]),
                    )
                resources[spec_id] = _RollbackDirectory(
                    relative_path=spec.relative_path,
                    destination=spec.path_for(self.paths),
                    existed=existed,
                    files=files,
                )
        return _RestoreRollbackState(
            database_snapshot=database_snapshot,
            resources=resources,
        )

    @contextlib.contextmanager
    def _restore_process_lock(self, *, timeout: float = 2.0) -> Iterator[bool]:
        """Acquire the cross-process restore lock (released by the OS on process exit).

        Briefly retries so a lock left by a process that just exited can be released
        by the OS, while still rejecting a second instance during an active restore.
        """
        deadline = time.monotonic() + timeout
        while not _RESTORE_PROCESS_MUTEX.acquire(blocking=False):
            if time.monotonic() >= deadline:
                yield False
                return
            time.sleep(0.05)
        fd: int | None = None
        locked = False
        try:
            # Keep the lock next to the catalog rather than inside backups/: a
            # fresh home must not grow a backups directory before any backup is
            # requested, and an unwritable backups path must not block startup.
            try:
                self.paths.data_dir.mkdir(parents=True, exist_ok=True)
                fd = os.open(
                    str(self.paths.data_dir / _RESTORE_LOCK_NAME), os.O_CREAT | os.O_RDWR, 0o600
                )
            except OSError as exc:
                raise BackupError(
                    f"Could not open the restore lock; refusing to start or restore. {exc}"
                ) from exc
            while True:
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
            yield locked
        finally:
            if fd is not None:
                if locked:
                    os.lseek(fd, 0, os.SEEK_SET)
                    with contextlib.suppress(OSError):
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                os.close(fd)
            _RESTORE_PROCESS_MUTEX.release()

    def _write_active_restore_marker(
        self,
        kind: str,
        operation_key: str,
        rollback_root: Path,
        safety: Path,
    ) -> None:
        write_json_atomic(
            self.active_restore_marker_path,
            {
                "version": _RESTORE_MARKER_VERSION,
                "kind": kind,
                "operation_key": operation_key,
                # Store only the dedicated directory name, never an absolute
                # path: a portable home may be moved before the next start.
                "rollback_root": rollback_root.name,
                "safety_backup": safety.name,
                "status": "ready",
            },
        )

    @staticmethod
    def _resolve_marker_location(value: str, base: Path) -> Path:
        """Resolve a marker name under *base*, accepting legacy absolute paths."""
        candidate = Path(value)
        if not candidate.is_absolute() and candidate.name == value and value not in (".", ".."):
            return base / value
        return candidate

    def _set_restore_marker_status(self, status: str) -> bool:
        """Atomically advance the marker when it exists; absent is already clean."""
        marker_path = self.active_restore_marker_path
        if not marker_path.exists():
            return True
        try:
            raw = json.loads(marker_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                logger.warning("Could not advance restore recovery marker to %s", status)
                return False
            raw["status"] = status
            write_json_atomic(marker_path, raw)
            return True
        except OSError, ValueError:
            logger.warning("Could not advance restore recovery marker to %s", status)
            return False

    def _mark_restore_marker_applied(self) -> None:
        """Atomically record that apply committed before the Journal is finalized."""
        self._set_restore_marker_status("applied")

    def _mark_restore_marker_rolled_back(self) -> None:
        """Atomically record that the pre-restore snapshot was verified restored."""
        self._set_restore_marker_status("rolled-back")

    def _clear_restore_marker(self) -> bool:
        try:
            self.active_restore_marker_path.unlink(missing_ok=True)
            return True
        except OSError:
            logger.warning("Could not remove completed restore recovery marker")
            return False

    def _cleanup_orphan_rollback_snapshots(self) -> None:
        store = self.restore_rollback_dir
        try:
            if not store.is_dir() or store.is_symlink():
                return
            for child in sorted(store.iterdir()):
                try:
                    if (
                        child.is_dir()
                        and not child.is_symlink()
                        and child.name.startswith("rollback-")
                    ):
                        shutil.rmtree(child, ignore_errors=True)
                except OSError:
                    logger.warning("Could not remove orphan rollback snapshot directory")
            try:
                if not any(store.iterdir()):
                    store.rmdir()
            except OSError:
                pass
        except OSError:
            logger.warning("Could not scan for orphan rollback snapshots")

    def _restore_already_completed(self, marker: dict[str, Any], operation_key: str) -> bool:
        """Return True when apply committed and only post-commit cleanup remained."""
        if marker.get("status") == "applied":
            return True
        try:
            current = self.journal.get_by_key(operation_key)
        except Exception:
            logger.warning("Could not query restore Journal state during startup recovery")
            return False
        if current is None:
            return False
        if current.state == "done":
            return True
        if current.state != "applied" or current.kind not in (
            "full-restore",
            "database-restore",
        ):
            return False
        try:
            return any(
                resource.resource == _RESTORE_COMPLETE_RESOURCE
                for resource in self.journal.resources(current.id)
            )
        except Exception:
            logger.warning("Could not query restore Journal resources during startup recovery")
            return False

    def _rollback_already_completed(self, marker: dict[str, Any], operation_key: str) -> bool:
        """Return True when the Journal proves a verified rollback already finished."""
        if marker.get("status") == "rolled-back":
            return True
        try:
            current = self.journal.get_by_key(operation_key)
        except Exception:
            logger.warning("Could not query restore Journal state during startup recovery")
            return False
        if current is None or current.state != "failed":
            return False
        try:
            return any(
                resource.resource == "rollback" for resource in self.journal.resources(current.id)
            )
        except Exception:
            logger.warning("Could not query restore Journal resources during startup recovery")
            return False

    def _ensure_no_pending_restore_state(self) -> None:
        if self.active_restore_marker_path.exists():
            raise BackupError(
                "A previous restore left unfinished recovery state; restart the application "
                "before retrying the restore.",
                code="restore_recovery_pending",
            )

    def _finalize_completed_restore(self, operation_key: str) -> None:
        """Keep applied data and ensure the Journal reflects the completed commit."""
        try:
            current = self.journal.get_by_key(operation_key)
            if current is not None and current.state != "done":
                self.journal.mark_done(current.id)
        except Exception:
            logger.exception("Could not finalize completed restore Journal during recovery")

    def _finalize_rolled_back_restore(self, operation_key: str) -> None:
        """Ensure the Journal records an already completed startup rollback."""
        try:
            current = self.journal.get_by_key(operation_key)
            if current is not None and current.state in ("intent", "prepared", "applied"):
                self.journal.mark_failed(
                    current.id,
                    "The restore failed and its rollback completed; startup cleanup finished.",
                    retryable=True,
                )
        except Exception:
            logger.exception("Could not finalize rolled-back restore Journal during recovery")

    def _finish_restore_cleanup(self, rollback_root: Path | None) -> None:
        """Remove snapshots only once the marker durably records a terminal state.

        If the marker cannot be advanced or removed, the snapshot and marker stay
        paired so the next startup can retry cleanup without losing rollback data.
        """
        marker_path = self.active_restore_marker_path
        if marker_path.exists():
            try:
                marker = json.loads(marker_path.read_text(encoding="utf-8"))
            except OSError, ValueError:
                logger.warning("Could not read restore recovery marker during cleanup")
                return
            if not isinstance(marker, dict) or marker.get("status") not in (
                "applied",
                "rolled-back",
            ):
                logger.warning("Preserving rollback snapshot until the restore marker is terminal")
                return
        if not self._clear_restore_marker():
            return
        if rollback_root is None:
            return
        shutil.rmtree(rollback_root, ignore_errors=True)
        try:
            store = self.restore_rollback_dir
            if store.is_dir() and not any(store.iterdir()):
                store.rmdir()
        except OSError:
            pass

    def recover_interrupted_restore(self, *, specs: Sequence[UserDataSpec] | None = None) -> bool:
        """Roll back an interrupted restore using its persisted marker and snapshot.

        Must run before ``backup_before_migration()`` and ``database.initialize()``.
        Raises ``BackupError`` rather than opening a mixed or unrecoverable state.
        """
        with self._restore_process_lock() as acquired:
            if not acquired:
                raise BackupError(
                    "Another application instance holds the restore lock; refusing to run "
                    "concurrent startup restore recovery or open the catalog during a restore."
                )
            return self._recover_interrupted_restore_locked(specs=specs)

    def _recover_interrupted_restore_locked(
        self, *, specs: Sequence[UserDataSpec] | None = None
    ) -> bool:
        marker_path = self.active_restore_marker_path
        if not marker_path.is_file():
            self._cleanup_orphan_rollback_snapshots()
            return False
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BackupError(
                "The interrupted-restore marker is unreadable; refusing to start. "
                "Inspect the backups directory and safety backups."
            ) from exc
        if not isinstance(marker, dict) or marker.get("version") != _RESTORE_MARKER_VERSION:
            raise BackupError(
                "The interrupted-restore marker has an unsupported format; refusing to start."
            )
        kind = marker.get("kind")
        operation_key = marker.get("operation_key")
        safety_text = marker.get("safety_backup")
        rollback_text = marker.get("rollback_root")
        if (
            kind not in ("full-restore", "database-restore")
            or not isinstance(operation_key, str)
            or not operation_key
            or not isinstance(safety_text, str)
            or not isinstance(rollback_text, str)
        ):
            raise BackupError("The interrupted-restore marker is incomplete; refusing to start.")
        safety = self._resolve_marker_location(safety_text, self.backups_dir)
        if marker.get("status") == "rollback-failed":
            raise BackupError(
                "Automatic rollback of the interrupted restore already failed; manual "
                f"recovery from the safety backup is required: {safety}",
                code="restore_rollback_failed",
            )
        rollback_root = self._resolve_marker_location(rollback_text, self.restore_rollback_dir)
        valid_rollback_root = (
            not rollback_root.is_symlink()
            and rollback_root.resolve().parent == self.restore_rollback_dir.resolve()
        )
        # Marker status is authoritative for an already terminal outcome.  Do
        # not make cleanup depend on the snapshot path still resolving after a
        # portable home move or after an already verified rollback.
        if marker.get("status") == "applied" or self._restore_already_completed(
            marker, operation_key
        ):
            self._finalize_completed_restore(operation_key)
            self._set_restore_marker_status("applied")
            self._finish_restore_cleanup(rollback_root if valid_rollback_root else None)
            logger.info("Kept already-completed restore after restart and cleaned recovery state")
            return False
        if self._rollback_already_completed(marker, operation_key):
            self._finalize_rolled_back_restore(operation_key)
            self._set_restore_marker_status("rolled-back")
            self._finish_restore_cleanup(rollback_root if valid_rollback_root else None)
            logger.info("Cleaned up an already completed restore rollback after restart")
            return False
        failure_detail = ""
        try:
            if not valid_rollback_root:
                raise BackupError("Rollback root is outside the dedicated restore-rollback store.")
            state = self._load_rollback_state(rollback_root, specs=specs)
            ok, failure_detail = self._rollback_full_restore(
                state,
                list(state.resources.keys()) + ["database"],
                journal=self.journal,
                operation_key=operation_key,
                operation_payload={
                    "source_name": "interrupted-restore",
                    "safety_backup_name": safety.name,
                },
                safety=safety,
                failure_message=(
                    "The restore was interrupted before completion (process exit or crash); "
                    "startup recovery restored the pre-restore snapshot"
                ),
                kind=kind,
            )
        except Exception as exc:
            ok = False
            failure_detail = f"{type(exc).__name__}: {exc}"
            logger.exception("Startup rollback of an interrupted restore failed")
        if ok:
            self._finish_restore_cleanup(rollback_root)
            logger.warning(
                "Recovered an interrupted restore by rolling back to the pre-restore snapshot"
            )
            return True

        try:
            updated = dict(marker)
            updated["status"] = "rollback-failed"
            write_json_atomic(marker_path, updated)
        except OSError:
            logger.warning("Could not mark recovery marker as rollback-failed")
        raise BackupError(
            "Startup automatic rollback of the interrupted restore failed; manual recovery "
            f"from the safety backup is required: {safety}. Details: {failure_detail}",
            code="restore_rollback_failed",
        )

    @staticmethod
    def _rollback_copy_file(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{threading.get_ident()}.rollback.tmp"
        )
        try:
            shutil.copyfile(source, temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    def _restore_file_old(self, entry: _RollbackFile) -> None:
        destination = entry.destination
        if entry.existed:
            if entry.snapshot is None:
                raise BackupError(f"Missing rollback snapshot for {entry.relative_path}")
            self._rollback_copy_file(entry.snapshot, destination)
            return
        if destination.is_symlink() or destination.is_file():
            destination.unlink()
        elif destination.exists():
            raise BackupError(f"Rollback target is not a regular file: {entry.relative_path}")

    def _restore_directory_old(self, entry: _RollbackDirectory) -> None:
        destination = entry.destination
        exists_as_directory = self._require_regular_restore_directory(
            destination, entry.relative_path
        )
        if exists_as_directory:
            for existing in sorted(destination.iterdir()):
                if existing.is_file() and not existing.name.startswith("."):
                    existing.unlink()
        if not entry.existed:
            if exists_as_directory:
                try:
                    if not any(destination.iterdir()):
                        destination.rmdir()
                except OSError:
                    pass
            return
        destination.mkdir(parents=True, exist_ok=True)
        for name in sorted(entry.files):
            snapshot, _digest, _size = entry.files[name]
            self._rollback_copy_file(snapshot, destination / name)

    def _restore_database_old(self, snapshot: Path) -> None:
        self._validate_database(snapshot)
        source_connection = sqlite3.connect(str(snapshot))
        try:
            # Restore the exact pre-restore schema.  Startup initialization
            # runs migrations after recovery; doing them here would make an
            # older valid snapshot impossible to verify against its own copy.
            destination = sqlite3.connect(str(self.database.path), timeout=5.0)
            try:
                destination.row_factory = sqlite3.Row
                destination.execute("PRAGMA foreign_keys = ON")
                destination.execute("PRAGMA busy_timeout = 5000")
                source_connection.backup(destination)
            finally:
                destination.close()
        finally:
            source_connection.close()

    @staticmethod
    def _verify_file_old(entry: _RollbackFile) -> bool:
        destination = entry.destination
        if not entry.existed:
            return not destination.exists() and not destination.is_symlink()
        try:
            if not destination.is_file() or entry.sha256 is None:
                return False
            return (
                destination.stat().st_size == entry.size
                and _sha256_file(destination) == entry.sha256
            )
        except OSError:
            return False

    @staticmethod
    def _verify_directory_old(entry: _RollbackDirectory) -> bool:
        destination = entry.destination
        if not entry.existed and (destination.exists() or destination.is_symlink()):
            return False
        if entry.existed and not destination.is_dir():
            return False
        current: dict[str, tuple[int, str]] = {}
        try:
            if destination.is_dir():
                for asset in sorted(destination.iterdir()):
                    if asset.is_file() and not asset.name.startswith("."):
                        current[asset.name] = (asset.stat().st_size, _sha256_file(asset))
            elif destination.exists():
                return False
        except OSError:
            return False
        expected = {name: (size, digest) for name, (_snapshot, digest, size) in entry.files.items()}
        return current == expected

    def _verify_database_old(self, snapshot: Path) -> bool:
        try:
            live = Path(self.database.path)
            self._validate_database(live)
            if self._schema_version(live) != self._schema_version(snapshot):
                return False
            # Raw connections on both sides: Database.connect() would migrate
            # an older-than-current restored snapshot before the digest check.
            live_connection = sqlite3.connect(str(live), timeout=5.0)
            live_connection.row_factory = sqlite3.Row
            try:
                live_digest = _connection_logical_digest(live_connection)
            finally:
                live_connection.close()
            snapshot_connection = sqlite3.connect(str(snapshot))
            snapshot_connection.row_factory = sqlite3.Row
            try:
                snapshot_digest = _connection_logical_digest(snapshot_connection)
            finally:
                snapshot_connection.close()
            return live_digest == snapshot_digest
        except Exception:
            return False

    def _rollback_full_restore(
        self,
        state: _RestoreRollbackState,
        touched: Sequence[str],
        *,
        journal: OperationJournal,
        operation_key: str,
        operation_payload: dict[str, Any] | None,
        safety: Path,
        failure_message: str,
        kind: str = "full-restore",
    ) -> tuple[bool, str]:
        ordered: list[str] = []
        for resource in touched:
            if resource not in ordered:
                ordered.append(resource)
        issues: list[str] = []
        for resource in reversed(ordered):
            if resource == "database":
                continue
            entry = state.resources.get(resource)
            if entry is None:
                issues.append(f"{resource}: no pre-restore snapshot")
                continue
            try:
                if isinstance(entry, _RollbackFile):
                    self._restore_file_old(entry)
                else:
                    self._restore_directory_old(entry)
            except Exception as exc:
                logger.exception("Could not roll back restored resource %s", resource)
                issues.append(f"{resource}: {type(exc).__name__}: {str(exc)[:200]}")
        if "database" in ordered:
            try:
                self._restore_database_old(state.database_snapshot)
            except Exception as exc:
                logger.exception("Could not roll back database after failed full restore")
                issues.append(f"database: {type(exc).__name__}: {str(exc)[:200]}")
        for resource in ordered:
            if resource == "database":
                try:
                    verified = self._verify_database_old(state.database_snapshot)
                except Exception:
                    verified = False
                if not verified:
                    issues.append("database: integrity/schema verification failed after rollback")
                continue
            entry = state.resources.get(resource)
            if entry is None:
                continue
            try:
                verified = (
                    self._verify_file_old(entry)
                    if isinstance(entry, _RollbackFile)
                    else self._verify_directory_old(entry)
                )
            except Exception:
                verified = False
            if not verified:
                issues.append(f"{resource}: live state does not match pre-restore snapshot")
        ok = not issues
        if ok:
            # Persist the verified rollback before any cleanup.  If removing
            # the marker later fails, startup can safely finish cleanup from
            # this terminal status instead of treating the old marker as ready.
            self._mark_restore_marker_rolled_back()
        if ok:
            message = (
                "Could not restore full backup; it was rolled back to the pre-restore state. "
                f"Safety backup: {safety}. Error: {failure_message}"
            )
        else:
            detail = "; ".join(issues)
            message = (
                "Could not restore full backup and rollback failed; manual recovery is required "
                f"from the safety backup: {safety}. Rollback issues: {detail}. "
                f"Error: {failure_message}"
            )
        try:
            current = journal.get_by_key(operation_key)
            op_id = (
                current.id
                if current is not None
                else journal.begin(kind, operation_key, operation_payload or {})
            )
            if ok:
                for resource in ordered:
                    try:
                        journal.mark_applied(op_id, resource, detail="rolled back")
                    except Exception:
                        logger.exception("Could not record rolled back resource %s", resource)
                journal.mark_applied(op_id, "rollback", detail="pre-restore state verified")
                journal.mark_failed(op_id, message, retryable=True)
            else:
                journal.mark_needs_attention(op_id, message)
        except Exception:
            logger.exception("Could not record full restore rollback outcome in operation journal")
        return ok, message

    def _apply_full_restore(
        self,
        staging: Path,
        manifest: dict[str, Any],
        *,
        specs: Sequence[UserDataSpec] | None = None,
        journal: OperationJournal | None = None,
        operation_key: str | None = None,
        operation_payload: dict[str, Any] | None = None,
        progress: list[str] | None = None,
    ) -> None:
        resolved = resolve_user_data_specs(specs)
        library = user_data_spec("library", resolved)
        restored_op_id: int | None = None
        if progress is not None:
            progress.append("database")
        source_db = sqlite3.connect(str(staging / library.relative_path))
        try:
            destination = self.database.connect()
            try:
                source_db.backup(destination)
                apply_migrations(destination, MIGRATIONS)
                if journal is not None and operation_key is not None:
                    restored_op_id = journal.begin(
                        "full-restore",
                        operation_key,
                        operation_payload or {},
                        connection=destination,
                    )
                    journal.mark_prepared(restored_op_id, connection=destination)
                    journal.mark_applied(
                        restored_op_id,
                        "database",
                        detail=library.relative_path,
                        connection=destination,
                    )
                    destination.commit()
            finally:
                destination.close()
        finally:
            source_db.close()
        files = manifest["files"]
        for spec in full_backup_specs(int(manifest["version"]), resolved):
            if spec.id == library.id:
                continue
            if (
                spec.backup_inclusion is BackupInclusion.FILE
                and spec.restore_policy is RestorePolicy.REPLACE_FILE
                and spec.relative_path in files
            ):
                if progress is not None:
                    progress.append(spec.id)
                self._copy_atomic(staging / spec.relative_path, spec.path_for(self.paths))
                if journal is not None and restored_op_id is not None:
                    journal.mark_applied(restored_op_id, spec.id, detail=spec.relative_path)
            elif (
                spec.backup_inclusion is BackupInclusion.DIRECTORY
                and spec.restore_policy is RestorePolicy.REPLACE_DIRECTORY
            ):
                if progress is not None:
                    progress.append(spec.id)
                asset_dir = spec.path_for(self.paths)
                self._require_regular_restore_directory(asset_dir, spec.relative_path)
                asset_dir.mkdir(parents=True, exist_ok=True)
                for existing in sorted(asset_dir.iterdir()):
                    if existing.is_file() and not existing.name.startswith("."):
                        existing.unlink()
                prefix = f"{spec.relative_path}/"
                copied = 0
                for name in sorted(files):
                    if not name.startswith(prefix):
                        continue
                    self._copy_atomic(staging / name, asset_dir / name[len(prefix) :])
                    copied += 1
                if journal is not None and restored_op_id is not None:
                    journal.mark_applied(
                        restored_op_id,
                        spec.id,
                        detail=f"{spec.relative_path} ({copied} files)",
                    )
        if journal is not None and restored_op_id is not None:
            journal.mark_applied(
                restored_op_id,
                _RESTORE_COMPLETE_RESOURCE,
                detail="all restore resources applied",
            )

    def restore_full_backup(
        self, source: Path, *, specs: Sequence[UserDataSpec] | None = None
    ) -> FullRestoreResult:
        """Validate a full package completely, snapshot current data, then restore."""
        with self._restore_process_lock() as acquired:
            if not acquired:
                raise BackupError(
                    "Another restore operation is in progress in this or another instance; "
                    "nothing was restored."
                )
            return self._restore_full_backup_locked(source, specs=specs)

    def _restore_full_backup_locked(
        self, source: Path, *, specs: Sequence[UserDataSpec] | None = None
    ) -> FullRestoreResult:
        self._ensure_no_pending_restore_state()
        resolved = resolve_user_data_specs(specs)
        source_path = Path(source).expanduser().resolve()
        if not source_path.is_file():
            raise BackupError(f"Backup file does not exist: {source_path}")
        with tempfile.TemporaryDirectory(prefix="ml-full-restore-") as tmp:
            staging = Path(tmp) / "package"
            manifest = self._extract_full_package(source_path, staging, specs=resolved)
            self.backups_dir.mkdir(parents=True, exist_ok=True)
            try:
                safety = self._backup_full_locked(
                    _unique_path(
                        self.backups_dir, f"full-pre-restore-{_timestamp()}", FULL_BACKUP_SUFFIX
                    ),
                    specs=resolved,
                )
            except BackupError as exc:
                raise BackupError(
                    f"Could not create a safety backup; nothing was restored. {exc}"
                ) from exc
            op_key = f"full-restore:{uuid.uuid4()}"
            op_payload = {
                "source_name": source_path.name,
                "version": int(manifest["version"]),
                "safety_backup_name": safety.name,
                "files": len(manifest["files"]),
            }
            try:
                op_id = self.journal.begin("full-restore", op_key, op_payload)
                self.journal.mark_prepared(op_id)
            except Exception as exc:
                raise BackupError(
                    f"Could not record the restore operation; nothing was restored. {exc}"
                ) from exc
            persistent_store = self.restore_rollback_dir
            rollback_root = persistent_store / f"rollback-{uuid.uuid4().hex[:12]}"
            try:
                try:
                    rollback_state = self._capture_restore_rollback(
                        manifest, resolved, rollback_root
                    )
                    self._write_active_restore_marker("full-restore", op_key, rollback_root, safety)
                except Exception as exc:
                    logger.exception(
                        "Could not capture pre-restore rollback state; nothing was restored"
                    )
                    message = (
                        "Could not prepare restore rollback state; nothing was restored. "
                        f"Safety backup: {safety}. Error: {type(exc).__name__}: {exc}"
                    )
                    try:
                        self.journal.mark_failed(op_id, message, retryable=True)
                    except Exception:
                        logger.exception("Could not record restore rollback preparation failure")
                    raise BackupError(message) from exc
                touched: list[str] = []
                try:
                    self._apply_full_restore(
                        staging,
                        manifest,
                        specs=resolved,
                        journal=self.journal,
                        operation_key=op_key,
                        operation_payload=op_payload,
                        progress=touched,
                    )
                except Exception as exc:
                    failure_message = f"{type(exc).__name__}: {exc}"
                    logger.exception(
                        "Full backup restore failed; attempting rollback (safety backup: %s)",
                        safety,
                    )
                    rolled_back, outcome_message = self._rollback_full_restore(
                        rollback_state,
                        touched,
                        journal=self.journal,
                        operation_key=op_key,
                        operation_payload=op_payload,
                        safety=safety,
                        failure_message=failure_message,
                    )
                    if rolled_back:
                        logger.warning(
                            "Full backup restore rolled back to the pre-restore state: %s",
                            failure_message,
                        )
                    else:
                        logger.exception(
                            "Full backup restore rollback failed; manual recovery from safety "
                            "backup %s is required",
                            safety,
                        )
                    raise BackupError(
                        outcome_message,
                        code=None if rolled_back else "restore_rollback_failed",
                    ) from exc
                self._mark_restore_marker_applied()
                try:
                    current = self.journal.get_by_key(op_key)
                    if current is not None and current.state != "done":
                        self.journal.mark_done(current.id)
                except Exception:
                    logger.exception("Could not finalize full restore operation journal")
            finally:
                self._finish_restore_cleanup(rollback_root)
        logger.info("Full backup restored from %s (safety backup %s)", source_path, safety)
        return FullRestoreResult(
            restored_from=source_path,
            safety_backup=safety,
            schema_version=int(manifest.get("schema_version", 0)),
            restored_files=tuple(sorted(manifest["files"])),
        )

    def _read_metadata_export(self, source: Path) -> dict[str, Any]:
        source_path = Path(source).expanduser()
        try:
            with source_path.open("rb") as handle:
                raw = handle.read(MAX_METADATA_IMPORT_FILE_BYTES + 1)
        except OSError as exc:
            raise BackupError(
                f"Could not read metadata JSON: {exc}",
                code="metadata_import_read_failed",
            ) from exc
        if len(raw) > MAX_METADATA_IMPORT_FILE_BYTES:
            raise BackupError(
                "Metadata import file is too large "
                f"(limit: {MAX_METADATA_IMPORT_FILE_BYTES} bytes)",
                code="metadata_import_too_large",
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise BackupError(
                f"Could not read metadata JSON: {exc}",
                code="metadata_import_invalid_structure",
            ) from exc
        return _validate_metadata_import_payload(payload)

    @staticmethod
    def _norm_relative(value: Any) -> str:
        return str(value or "").replace("\\", "/").strip("/").casefold()

    @staticmethod
    def _parse_int(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            return int(value)
        except TypeError, ValueError:
            return None

    def _plan_metadata_import(
        self, connection: sqlite3.Connection, payload: dict[str, Any]
    ) -> _MetadataImportPlan:
        tables = payload["tables"]
        source_roots: dict[int, tuple[str, str, str]] = {}
        for row in tables.get("library_roots", []) or []:
            if not isinstance(row, dict):
                continue
            parsed_root_id = self._parse_int(row.get("id"))
            if parsed_root_id is None:
                continue
            source_roots[parsed_root_id] = (
                str(row.get("category") or ""),
                str(row.get("volume_serial") or "").upper(),
                self._norm_relative(row.get("relative_path")),
            )
        current_roots: dict[tuple[str, str, str], int] = {}
        current_roots_by_path: dict[tuple[str, str], list[int]] = {}
        for row in connection.execute(
            "SELECT id, category, volume_serial, relative_path FROM library_roots"
        ).fetchall():
            key = (
                str(row["category"] or ""),
                str(row["volume_serial"] or "").upper(),
                self._norm_relative(row["relative_path"]),
            )
            current_roots[key] = int(row["id"])
            current_roots_by_path.setdefault((key[0], key[2]), []).append(int(row["id"]))
        current_items: dict[int, sqlite3.Row] = {}
        items_by_root_rel: dict[tuple[int, str], int] = {}
        items_by_rel_name: dict[tuple[str, str], list[int]] = {}
        for row in connection.execute(
            "SELECT id, root_id, relative_path, name, category FROM library_items"
        ).fetchall():
            item_id = int(row["id"])
            current_items[item_id] = row
            relative = self._norm_relative(row["relative_path"])
            items_by_root_rel[(int(row["root_id"]), relative)] = item_id
            items_by_rel_name.setdefault((relative, str(row["name"] or "")), []).append(item_id)
        item_map: dict[int, int] = {}
        unmatched_items = 0
        for row in tables["library_items"]:
            if not isinstance(row, dict):
                continue
            source_id = self._parse_int(row.get("id"))
            if source_id is None:
                continue
            relative = self._norm_relative(row.get("relative_path"))
            name = str(row.get("name") or "")
            mapped: int | None = None
            source_root_id = self._parse_int(row.get("root_id"))
            if source_root_id is not None and source_root_id in source_roots:
                root_key = source_roots[source_root_id]
                root_id = current_roots.get(root_key)
                if root_id is None:
                    candidates = current_roots_by_path.get((root_key[0], root_key[2]), [])
                    if len(candidates) == 1:
                        root_id = candidates[0]
                if root_id is not None:
                    mapped = items_by_root_rel.get((root_id, relative))
            if mapped is None:
                direct = current_items.get(source_id)
                if (
                    direct is not None
                    and self._norm_relative(direct["relative_path"]) == relative
                    and str(direct["name"] or "") == name
                ):
                    mapped = source_id
            if mapped is None:
                candidates = items_by_rel_name.get((relative, name), [])
                if len(candidates) == 1:
                    mapped = candidates[0]
            if mapped is None:
                unmatched_items += 1
            else:
                item_map[source_id] = mapped
        matched_ids = sorted(set(item_map.values()))
        current_fields: dict[tuple[int, str, str], str] = {}
        manual_fields: dict[tuple[int, str], str] = {}
        if matched_ids:
            for offset in range(0, len(matched_ids), 500):
                chunk = matched_ids[offset : offset + 500]
                placeholders = ", ".join("?" for _ in chunk)
                for row in connection.execute(
                    f"SELECT item_id, field, origin, value FROM item_metadata_fields "
                    f"WHERE item_id IN ({placeholders})",
                    chunk,
                ).fetchall():
                    field_key = (int(row["item_id"]), str(row["field"]), str(row["origin"]))
                    stored_value = str(row["value"] or "")
                    current_fields[field_key] = stored_value
                    if field_key[2] == "manual":
                        manual_fields[(field_key[0], field_key[1])] = stored_value
        groups: dict[tuple[int, str], dict[str, dict[str, Any]]] = {}
        for incoming in tables.get("item_metadata_fields", []) or []:
            if not isinstance(incoming, dict):
                continue
            source_item_id = self._parse_int(incoming.get("item_id"))
            if source_item_id is None:
                continue
            mapped_id = item_map.get(source_item_id)
            incoming_field = incoming.get("field")
            incoming_origin = incoming.get("origin")
            incoming_value = incoming.get("value")
            if (
                mapped_id is None
                or not isinstance(incoming_field, str)
                or not incoming_field
                or incoming_origin not in METADATA_IMPORT_ORIGINS
                or not isinstance(incoming_value, str)
            ):
                continue
            groups.setdefault((mapped_id, incoming_field), {})[str(incoming_origin)] = incoming
        operations: list[_MetadataOperation] = []
        conflicts: list[MetadataImportConflict] = []
        unchanged = 0
        now = datetime.now(UTC).isoformat(timespec="seconds")
        for (item_id, field), incoming_by_origin in sorted(groups.items()):
            item_name = str(current_items[item_id]["name"] or "")
            current_manual = manual_fields.get((item_id, field))
            for origin in ("manual", "local", "provider"):
                incoming = incoming_by_origin.get(origin)
                if incoming is None:
                    continue
                incoming_value = str(incoming["value"])
                if current_manual is not None:
                    if incoming_value != current_manual:
                        conflicts.append(
                            MetadataImportConflict(
                                item_id=item_id,
                                item_name=item_name,
                                field=field,
                                current_origin="manual",
                                current_value=current_manual,
                                incoming_origin=origin,
                                incoming_value=incoming_value,
                            )
                        )
                        continue
                    if origin == "manual":
                        unchanged += 1
                        continue
                existing = current_fields.get((item_id, field, origin))
                if existing == incoming_value:
                    unchanged += 1
                    continue
                operations.append(
                    _MetadataOperation(
                        item_id=item_id,
                        field=field,
                        origin=origin,
                        value=incoming_value,
                        provider_id=(
                            str(incoming["provider_id"])
                            if incoming.get("provider_id") is not None
                            else None
                        ),
                        source_detail=(
                            str(incoming["source_detail"])
                            if incoming.get("source_detail") is not None
                            else None
                        ),
                        updated_at=str(incoming.get("updated_at") or now),
                        is_new=existing is None,
                    )
                )
        changed_ids = tuple(sorted({operation.item_id for operation in operations}))
        return _MetadataImportPlan(
            matched_items=len(matched_ids),
            unmatched_items=unmatched_items,
            operations=tuple(operations),
            unchanged_fields=unchanged,
            conflicts=tuple(conflicts),
            changed_item_ids=changed_ids,
        )

    def preview_metadata_import(self, source: Path) -> MetadataImportPreview:
        """Inspect what an exported metadata JSON would add, update, or conflict."""
        payload = self._read_metadata_export(source)
        connection = self.database.connect()
        try:
            plan = self._plan_metadata_import(connection, payload)
        finally:
            connection.close()
        new_fields = sum(1 for operation in plan.operations if operation.is_new)
        return MetadataImportPreview(
            source=Path(source).expanduser().resolve(),
            matched_items=plan.matched_items,
            unmatched_items=plan.unmatched_items,
            new_fields=new_fields,
            updated_fields=len(plan.operations) - new_fields,
            unchanged_fields=plan.unchanged_fields,
            conflicts=plan.conflicts,
        )

    def import_metadata(self, source: Path) -> MetadataImportResult:
        """Merge exported metadata fields; existing manual fields always win."""
        payload = self._read_metadata_export(source)
        op_key = f"metadata-import:{uuid.uuid4()}"
        op_id = self.journal.begin(
            "metadata-import",
            op_key,
            {"source_name": Path(source).name},
        )
        self.journal.mark_prepared(op_id)
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            plan = self._plan_metadata_import(connection, payload)
            for operation in plan.operations:
                connection.execute(
                    """
                    INSERT INTO item_metadata_fields (
                        item_id, field, origin, value, provider_id, source_detail, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(item_id, field, origin) DO UPDATE SET
                        value = excluded.value,
                        provider_id = excluded.provider_id,
                        source_detail = excluded.source_detail,
                        updated_at = excluded.updated_at
                    """,
                    (
                        operation.item_id,
                        operation.field,
                        operation.origin,
                        operation.value,
                        operation.provider_id,
                        operation.source_detail,
                        operation.updated_at,
                    ),
                )
            if plan.changed_item_ids:
                sync_items(connection, list(plan.changed_item_ids))
            self.journal.update_payload(
                op_id,
                {
                    "matched_items": plan.matched_items,
                    "applied_fields": len(plan.operations),
                    "skipped_conflicts": len(plan.conflicts),
                },
                connection=connection,
            )
            self.journal.mark_applied(
                op_id,
                "metadata",
                detail=f"{len(plan.operations)} fields",
                connection=connection,
            )
            self.journal.mark_done(op_id, connection=connection)
            connection.commit()
        except Exception as exc:
            connection.rollback()
            try:
                self.journal.mark_failed(op_id, f"{type(exc).__name__}: {exc}", retryable=True)
            except Exception:
                logger.exception("Could not record failed metadata import")
            raise
        finally:
            connection.close()
        logger.info("Metadata JSON imported: %s (%d fields)", source, len(plan.operations))
        return MetadataImportResult(
            source=Path(source).expanduser().resolve(),
            matched_items=plan.matched_items,
            applied_fields=len(plan.operations),
            skipped_conflicts=len(plan.conflicts),
            changed_item_ids=plan.changed_item_ids,
        )

    def _capture_database_rollback(self, rollback_root: Path) -> _RestoreRollbackState:
        rollback_root.mkdir(parents=True, exist_ok=False)
        database_snapshot = rollback_root / "library.db"
        connection = self.database.connect()
        try:
            self._write_verified_snapshot(connection, database_snapshot)
        finally:
            connection.close()
        self._schema_version(database_snapshot)
        state = _RestoreRollbackState(
            database_snapshot=database_snapshot,
            resources={},
        )
        self._write_rollback_manifest(rollback_root, state, FULL_BACKUP_VERSION)
        return state

    def _apply_database_restore(
        self,
        source_path: Path,
        *,
        journal: OperationJournal,
        operation_key: str,
        operation_payload: dict[str, Any],
    ) -> None:
        source_connection = sqlite3.connect(str(source_path))
        try:
            destination = self.database.connect()
            try:
                source_connection.backup(destination)
                apply_migrations(destination, MIGRATIONS)
                restored_op_id = journal.begin(
                    "database-restore",
                    operation_key,
                    operation_payload,
                    connection=destination,
                )
                journal.mark_prepared(restored_op_id, connection=destination)
                journal.mark_applied(
                    restored_op_id,
                    "database",
                    detail="database",
                    connection=destination,
                )
                journal.mark_applied(
                    restored_op_id,
                    _RESTORE_COMPLETE_RESOURCE,
                    detail="database restore committed",
                    connection=destination,
                )
                destination.commit()
            finally:
                destination.close()
        finally:
            source_connection.close()

    def restore_database(self, source: Path) -> RestoreResult:
        """Validate ``source``, journal the intent, snapshot and restore into the live DB."""
        with self._restore_process_lock() as acquired:
            if not acquired:
                raise BackupError(
                    "Another restore operation is in progress in this or another instance; "
                    "nothing was restored."
                )
            return self._restore_database_locked(source)

    def _restore_database_locked(self, source: Path) -> RestoreResult:
        self._ensure_no_pending_restore_state()
        source_path = Path(source).expanduser().resolve()
        if not source_path.is_file():
            raise BackupError(f"Backup file does not exist: {source_path}")
        self._validate_database(source_path)
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        try:
            safety = self._backup_database_locked(
                _unique_path(self.backups_dir, f"library-pre-restore-{_timestamp()}", ".db")
            )
        except BackupError as exc:
            raise BackupError(
                f"Could not create a safety backup; nothing was restored. {exc}"
            ) from exc

        op_key = f"database-restore:{uuid.uuid4()}"
        op_payload = {
            "source_name": source_path.name,
            "safety_backup_name": safety.name,
        }
        try:
            op_id = self.journal.begin("database-restore", op_key, op_payload)
            self.journal.mark_prepared(op_id)
        except Exception as exc:
            raise BackupError(
                f"Could not record the restore operation; nothing was restored. {exc}"
            ) from exc

        persistent_store = self.restore_rollback_dir
        rollback_root = persistent_store / f"rollback-{uuid.uuid4().hex[:12]}"
        try:
            try:
                rollback_state = self._capture_database_rollback(rollback_root)
                self._write_active_restore_marker("database-restore", op_key, rollback_root, safety)
            except Exception as exc:
                logger.exception("Could not prepare database rollback state; nothing was restored")
                message = (
                    "Could not prepare restore rollback state; nothing was restored. "
                    f"Safety backup: {safety}. Error: {type(exc).__name__}: {exc}"
                )
                try:
                    self.journal.mark_failed(op_id, message, retryable=True)
                except Exception:
                    logger.exception("Could not record restore preparation failure")
                raise BackupError(message) from exc
            try:
                self._apply_database_restore(
                    source_path,
                    journal=self.journal,
                    operation_key=op_key,
                    operation_payload=op_payload,
                )
            except Exception as exc:
                failure_message = f"{type(exc).__name__}: {exc}"
                logger.exception(
                    "Database restore failed; attempting rollback (safety backup: %s)", safety
                )
                rolled_back, outcome_message = self._rollback_full_restore(
                    rollback_state,
                    ["database"],
                    journal=self.journal,
                    operation_key=op_key,
                    operation_payload=op_payload,
                    safety=safety,
                    failure_message=failure_message,
                    kind="database-restore",
                )
                if not rolled_back:
                    logger.exception(
                        "Database restore rollback failed; manual recovery from safety "
                        "backup %s is required",
                        safety,
                    )
                raise BackupError(
                    outcome_message,
                    code=None if rolled_back else "restore_rollback_failed",
                ) from exc
            self._mark_restore_marker_applied()
            try:
                current = self.journal.get_by_key(op_key)
                if current is not None and current.state != "done":
                    self.journal.mark_done(current.id)
            except Exception:
                logger.exception("Could not finalize database restore operation journal")
        finally:
            self._finish_restore_cleanup(rollback_root)
        logger.info("Database restored from %s (safety backup %s)", source_path, safety)
        return RestoreResult(restored_from=source_path, safety_backup=safety)

    @staticmethod
    def _validate_database(path: Path) -> None:
        validator = user_data_spec("library").validator
        if validator is None:  # pragma: no cover - manifest contract
            raise BackupError("SQLite integrity check failed")
        try:
            validator(path)
        except ValueError as exc:
            raise BackupError(str(exc)) from exc
