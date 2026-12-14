"""SQLite connections and versioned schema migrations."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


class SchemaVersionError(RuntimeError):
    """Raised when the database is newer than this application understands."""


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        name="baseline",
        statements=(
            """
            CREATE TABLE app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """,
        ),
    ),
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    """Owns the database path; callers receive short-lived migrated connections."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA journal_mode = WAL")
            apply_migrations(connection, MIGRATIONS)
        except Exception:
            connection.close()
            raise
        return connection

    def initialize(self) -> int:
        """Create/migrate the database and return the current schema version."""
        with self.connect() as connection:
            version = self.schema_version(connection)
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
