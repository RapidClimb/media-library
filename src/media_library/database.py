"""SQLite connections and versioned schema migrations."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .schema_migrations import MIGRATIONS, Migration

logger = logging.getLogger(__name__)


class SchemaVersionError(RuntimeError):
    """Raised when the database is newer than this application understands."""


_LATEST_SCHEMA_VERSION = max(migration.version for migration in MIGRATIONS)


def escape_like(value: str) -> str:
    """Escape LIKE wildcards for queries using ``ESCAPE '\\'``."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    """Owns the database path; callers receive short-lived migrated connections."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a short-lived connection and always close it (important on Windows)."""
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    def connect(self, *, force_migrate: bool = False) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            # Fast path: read the schema version only. DDL / commit on every
            # short-lived connection was a measurable cost for large catalogs
            # (and made every read take the migration write path). The full
            # migration path still runs on first connection, after upgrades,
            # when the schema is newer than this build, or when initialize()
            # explicitly requests a consistency pass.
            if not force_migrate:
                try:
                    row = connection.execute(
                        "SELECT MAX(version) AS version FROM schema_migrations"
                    ).fetchone()
                except sqlite3.OperationalError:
                    row = None
                current = (
                    int(row["version"]) if row is not None and row["version"] is not None else 0
                )
                if current == _LATEST_SCHEMA_VERSION:
                    # Search helpers register this SQL function once, when the
                    # connection is created. Python 3.12 / SQLite 3.49 rejects
                    # re-registering it after the FTS companion has been used.
                    from .search_index import register_sql_functions

                    register_sql_functions(connection)
                    return connection
            connection.execute("PRAGMA journal_mode = WAL")
            apply_migrations(connection, MIGRATIONS)
            from .search_index import register_sql_functions

            register_sql_functions(connection)
        except Exception:
            connection.close()
            raise
        return connection

    def initialize(self) -> int:
        """Create/migrate the database and return the current schema version."""
        connection = self.connect(force_migrate=True)
        try:
            version = self.schema_version(connection)
        finally:
            connection.close()
        logger.info("SQLite ready at %s (schema v%s)", self.path, version)
        return version

    @staticmethod
    def schema_version(connection: sqlite3.Connection) -> int:
        row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
        return int(row["version"]) if row and row["version"] is not None else 0


def apply_migrations(
    connection: sqlite3.Connection, migrations: Iterable[Migration] = MIGRATIONS
) -> None:
    """Apply pending migrations in order; each migration is one transaction."""
    ordered = tuple(migrations)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    connection.commit()
    applied = {
        int(row["version"])
        for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
    }
    latest_known = max((migration.version for migration in ordered), default=0)
    if applied and max(applied) > latest_known:
        raise SchemaVersionError(
            f"Database schema v{max(applied)} is newer than supported v{latest_known}"
        )
    for migration in ordered:
        if migration.version in applied:
            continue
        try:
            connection.execute("BEGIN IMMEDIATE")
            # Another connection may have applied this migration while this
            # one waited for the write lock; re-check before executing DDL.
            already_applied = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version = ?", (migration.version,)
            ).fetchone()
            if already_applied is not None:
                connection.commit()
                continue
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, _utc_now()),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        logger.info("Applied database migration v%s (%s)", migration.version, migration.name)
