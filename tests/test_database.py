from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from media_library.database import (
    MIGRATIONS,
    Database,
    Migration,
    SchemaVersionError,
    apply_migrations,
)


def test_initialize_creates_and_migrates_database(tmp_path: Path) -> None:
    database = Database(tmp_path / "data" / "library.db")

    assert database.initialize() == 8
    assert database.path.is_file()
    assert database.initialize() == 8

    with database.connect() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        rows = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall()
        assert [tuple(row) for row in rows] == [
            (1, "baseline"),
            (2, "library_catalog"),
            (3, "playback_history"),
            (4, "game_launching"),
            (5, "item_metadata"),
            (6, "inbox_moves"),
            (7, "tags_and_filters"),
            (8, "bookmarks_and_favorites"),
        ]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "schema_migrations",
            "app_meta",
            "library_roots",
            "library_items",
            "playback_sessions",
            "game_targets",
            "game_sessions",
            "item_metadata_links",
            "item_metadata_fields",
            "move_history",
            "tags",
            "item_tags",
            "bookmarks",
            "bookmark_tags",
        } <= tables


def test_newer_schema_is_rejected_without_changing_it(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()
    raw = sqlite3.connect(database.path)
    raw.execute(
        "INSERT INTO schema_migrations (version, name, applied_at) VALUES (999, 'future', 'now')"
    )
    raw.commit()
    raw.close()

    with pytest.raises(SchemaVersionError):
        database.connect()


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    raw = sqlite3.connect(tmp_path / "library.db")
    raw.row_factory = sqlite3.Row
    baseline = Migration(1, "baseline", ("CREATE TABLE kept (id INTEGER PRIMARY KEY)",))
    apply_migrations(raw, (baseline,))
    broken = Migration(
        2,
        "broken",
        ("CREATE TABLE must_not_survive (id INTEGER PRIMARY KEY)", "NOT VALID SQL"),
    )

    with pytest.raises(sqlite3.Error):
        apply_migrations(raw, (baseline, broken))

    assert Database.schema_version(raw) == 1
    assert (
        raw.execute("SELECT name FROM sqlite_master WHERE name = 'must_not_survive'").fetchone()
        is None
    )
    raw.close()


def test_all_migrations_have_unique_increasing_versions() -> None:
    versions = [migration.version for migration in MIGRATIONS]
    assert versions == sorted(set(versions))
    assert versions[0] == 1
