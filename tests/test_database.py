from __future__ import annotations

import sqlite3
from contextlib import closing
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

    assert database.initialize() == 12
    assert database.path.is_file()
    assert database.initialize() == 12

    with closing(database.connect()) as connection:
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
            (9, "dlsite_metadata_genres"),
            (10, "metadata_cache"),
            (11, "playback_positions"),
            (12, "ratings_hierarchy_filters_search_cache"),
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
            "tag_aliases",
            "saved_filters",
            "online_metadata_cache",
            "library_search",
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


def test_v9_tag_kind_migration_preserves_item_and_bookmark_tag_links(tmp_path: Path) -> None:
    path = tmp_path / "library.db"
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:8])
        connection.execute(
            """
            INSERT INTO library_roots (
                id, category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES (1, 'voice', 'serial', 'label', '音声', 'C:/library/音声', 1, 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO library_items (
                id, root_id, relative_path, name, title, category, kind, indexed_at
            ) VALUES (1, 1, 'RJ01234567.mp3', 'RJ01234567.mp3', 'RJ01234567', 'voice',
                      'mp3', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO tags (id, name, name_key, kind, color, created_at, updated_at)
            VALUES (1, 'ASMR', 'asmr', 'highlights', '#5ad5c6', 'now', 'now'),
                   (2, '耳かき', '耳かき', 'situations', '#7fc8ff', 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO item_tags (item_id, tag_id, origin, created_at)
            VALUES (1, 1, 'manual', 'now'), (1, 2, 'metadata', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO bookmarks (id, url, title, created_at, updated_at)
            VALUES (1, 'https://example.org/bookmark', 'Bookmark', 'now', 'now')
            """
        )
        connection.execute(
            "INSERT INTO bookmark_tags (bookmark_id, tag_id, created_at) VALUES (1, 1, 'now')"
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)

        assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 12
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT item_id, tag_id, origin FROM item_tags ORDER BY tag_id, origin"
            ).fetchall()
        ] == [(1, 1, "manual"), (1, 2, "metadata")]
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT bookmark_id, tag_id FROM bookmark_tags"
            ).fetchall()
        ] == [(1, 1)]
        connection.execute(
            """
            INSERT INTO tags (name, name_key, kind, color, created_at, updated_at)
            VALUES ('癒し', '癒し', 'dlsite_genres', '#7fc8ff', 'now', 'now')
            """
        )
        assert (
            connection.execute("SELECT id, kind FROM tags WHERE name = '癒し'").fetchone()["id"]
            == 3
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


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
