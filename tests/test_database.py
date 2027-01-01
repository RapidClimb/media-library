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

    assert database.initialize() == 26
    assert database.path.is_file()
    assert database.initialize() == 26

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
            (13, "maintenance_fingerprints_scan_rules"),
            (14, "virtual_collections"),
            (15, "playback_completion"),
            (16, "reading_positions"),
            (17, "game_actions"),
            (18, "fingerprint_freshness"),
            (19, "mixed_collections_and_disk_snapshots"),
            (20, "local_metadata_sources_and_covers"),
            (21, "reading_positions_library_items"),
            (22, "fulltext_text_sources"),
            (23, "text_source_chunk_offsets"),
            (24, "recoverable_library_roots"),
            (25, "reading_profiles_lists_game_progress"),
            (26, "item_ignore_state_operation_journal"),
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
            "library_item_fingerprints",
            "maintenance_history",
            "root_scan_rules",
            "collections",
            "collection_items",
            "playback_completion",
            "reading_positions",
            "game_actions",
            "reader_profiles",
            "reading_lists",
            "reading_list_items",
            "game_progress",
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

        assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 26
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


def _seed_root_and_item(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO library_roots (
            id, category, volume_serial, volume_label, relative_path,
            last_known_path, is_default, created_at
        ) VALUES (1, 'games', 'serial', 'label', '游戏', 'C:/library/游戏', 1, 'now')
        """
    )
    connection.execute(
        """
        INSERT INTO library_items (
            id, root_id, relative_path, name, title, category, kind,
            size_bytes, modified_ns, indexed_at
        ) VALUES (
            1, 1, 'Old Game', 'Old Game', 'Old Game', 'games', 'folder',
            123, 456, 'now'
        )
        """
    )


def test_v13_migration_preserves_v12_data_and_adds_missing_at(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "library.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:12])
        assert Database.schema_version(connection) == 12
        _seed_root_and_item(connection)
        connection.execute(
            "UPDATE library_items SET favorite = 1, rating = 4, title = '自定义标题' WHERE id = 1"
        )
        connection.execute(
            """
            INSERT INTO tags (id, name, name_key, kind, color, created_at, updated_at)
            VALUES (1, 'Favorite', 'favorite', 'highlights', '#5ad5c6', 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO item_tags (item_id, tag_id, origin, created_at)
            VALUES (1, 1, 'manual', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
            VALUES (1, '2026-12-14T10:00:00+00:00', '2026-12-14T10:00:10+00:00', 10.0)
            """
        )
        connection.execute(
            """
            INSERT INTO item_metadata_fields (item_id, field, origin, value, updated_at)
            VALUES (1, 'description', 'manual', 'kept across v13', 'now')
            """
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)

        assert Database.schema_version(connection) == 26
        assert (
            connection.execute("SELECT name FROM schema_migrations WHERE version = 13").fetchone()[
                0
            ]
            == "maintenance_fingerprints_scan_rules"
        )
        item = connection.execute("SELECT * FROM library_items WHERE id = 1").fetchone()
        assert item["root_id"] == 1
        assert (item["relative_path"], item["name"], item["title"]) == (
            "Old Game",
            "Old Game",
            "自定义标题",
        )
        assert (item["category"], item["kind"], item["size_bytes"], item["modified_ns"]) == (
            "games",
            "folder",
            123,
            456,
        )
        assert (item["is_missing"], item["indexed_at"], item["favorite"], item["rating"]) == (
            0,
            "now",
            1,
            4,
        )
        assert item["missing_at"] is None
        assert connection.execute("SELECT COUNT(*) FROM library_roots").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 1
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT item_id, tag_id, origin FROM item_tags"
            ).fetchall()
        ] == [(1, 1, "manual")]
        assert connection.execute("SELECT COUNT(*) FROM playback_sessions").fetchone()[0] == 1
        assert (
            connection.execute(
                "SELECT value FROM item_metadata_fields WHERE item_id = 1 AND field = 'description'"
            ).fetchone()["value"]
            == "kept across v13"
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_v13_new_tables_and_fingerprint_value_index_exist(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26

    with closing(database.connect()) as connection:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "library_item_fingerprints",
            "maintenance_history",
            "root_scan_rules",
        } <= tables
        index = connection.execute(
            "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
            ("idx_item_fingerprints_value",),
        ).fetchone()
        assert index is not None
        assert index["tbl_name"] == "library_item_fingerprints"
        assert [
            row["name"]
            for row in connection.execute("PRAGMA index_info(idx_item_fingerprints_value)")
        ] == ["value"]
        assert "missing_at" in {
            row["name"] for row in connection.execute("PRAGMA table_info(library_items)")
        }


def test_v13_missing_at_defaults_to_null_and_accepts_a_timestamp(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()

    with closing(database.connect()) as connection:
        _seed_root_and_item(connection)
        connection.commit()
        assert (
            connection.execute("SELECT missing_at FROM library_items WHERE id = 1").fetchone()[
                "missing_at"
            ]
            is None
        )

        connection.execute(
            "UPDATE library_items SET missing_at = '2026-12-17T00:00:00+00:00' WHERE id = 1"
        )
        connection.commit()
        assert (
            connection.execute("SELECT missing_at FROM library_items WHERE id = 1").fetchone()[
                "missing_at"
            ]
            == "2026-12-17T00:00:00+00:00"
        )


def test_v13_new_tables_enforce_relations_and_history_kinds(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()

    with closing(database.connect()) as connection:
        _seed_root_and_item(connection)
        connection.execute(
            """
            INSERT INTO library_item_fingerprints
                (item_id, algo, value, file_count, total_bytes, computed_at)
            VALUES (1, 'file-v1', 'fingerprint', 1, 10, 'now')
            """
        )
        connection.execute(
            "INSERT INTO root_scan_rules (root_id, rules_json, updated_at) VALUES (1, '{}', 'now')"
        )
        connection.execute(
            """
            INSERT INTO maintenance_history
                (kind, target_id, before_json, after_json, created_at)
            VALUES ('item_relink', 1, '{}', '{}', 'now')
            """
        )
        connection.commit()

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO maintenance_history
                    (kind, target_id, before_json, after_json, created_at)
                VALUES ('unknown', 1, '{}', '{}', 'now')
                """
            )
        connection.rollback()

        connection.execute("DELETE FROM library_items WHERE id = 1")
        connection.commit()
        assert (
            connection.execute("SELECT COUNT(*) FROM library_item_fingerprints").fetchone()[0] == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM root_scan_rules").fetchone()[0] == 1
        connection.execute("DELETE FROM library_roots WHERE id = 1")
        connection.commit()
        assert connection.execute("SELECT COUNT(*) FROM root_scan_rules").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_repeated_initialize_is_idempotent(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26
    with closing(database.connect()) as connection:
        _seed_root_and_item(connection)
        connection.execute(
            """
            INSERT INTO library_item_fingerprints
                (item_id, algo, value, file_count, total_bytes, computed_at)
            VALUES (1, 'file-v1', 'fingerprint', 1, 10, 'now')
            """
        )
        connection.execute(
            "INSERT INTO root_scan_rules (root_id, rules_json, updated_at) VALUES (1, '{}', 'now')"
        )
        connection.commit()

    assert database.initialize() == 26
    assert database.initialize() == 26

    with closing(database.connect()) as connection:
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM library_roots").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM library_item_fingerprints").fetchone()[0] == 1
        )
        assert connection.execute("SELECT COUNT(*) FROM root_scan_rules").fetchone()[0] == 1
        assert (
            connection.execute("SELECT missing_at FROM library_items WHERE id = 1").fetchone()[
                "missing_at"
            ]
            is None
        )

        apply_migrations(connection, MIGRATIONS)
        apply_migrations(connection, MIGRATIONS)

        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM library_item_fingerprints").fetchone()[0] == 1
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_v14_migration_preserves_v13_data_and_adds_collection_tables(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "library.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:13])
        assert Database.schema_version(connection) == 13
        _seed_root_and_item(connection)
        connection.execute(
            """
            UPDATE library_items
            SET favorite = 1, rating = 3, missing_at = '2026-12-16T00:00:00+00:00'
            WHERE id = 1
            """
        )
        connection.execute(
            """
            INSERT INTO library_item_fingerprints
                (item_id, algo, value, file_count, total_bytes, computed_at)
            VALUES (1, 'file-v1', 'fingerprint', 1, 10, 'now')
            """
        )
        connection.execute(
            "INSERT INTO root_scan_rules (root_id, rules_json, updated_at) VALUES (1, '{}', 'now')"
        )
        connection.execute(
            """
            INSERT INTO maintenance_history
                (kind, target_id, before_json, after_json, created_at)
            VALUES ('root_relocate', 1, '{}', '{}', 'now')
            """
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)

        assert Database.schema_version(connection) == 26
        version_row = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 14"
        ).fetchone()
        assert version_row[0] == "virtual_collections"
        item = connection.execute("SELECT * FROM library_items WHERE id = 1").fetchone()
        assert (item["relative_path"], item["name"], item["title"]) == (
            "Old Game",
            "Old Game",
            "Old Game",
        )
        assert (item["favorite"], item["rating"], item["missing_at"]) == (
            1,
            3,
            "2026-12-16T00:00:00+00:00",
        )
        assert connection.execute("SELECT COUNT(*) FROM library_roots").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM library_item_fingerprints").fetchone()[0] == 1
        )
        assert connection.execute("SELECT COUNT(*) FROM root_scan_rules").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM maintenance_history").fetchone()[0] == 1
        for table in ("collections", "collection_items"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        apply_migrations(connection, MIGRATIONS)
        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_v14_collection_tables_enforce_defaults_constraints_and_foreign_keys(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26

    with closing(database.connect()) as connection:
        _seed_root_and_item(connection)
        connection.execute(
            """
            INSERT INTO library_items
                (id, root_id, relative_path, name, title, category, kind, indexed_at)
            VALUES (2, 1, 'Second Game', 'Second Game', 'Second Game', 'games', 'folder', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO collections
                (id, name, description, cover_item_id, rating, created_at, updated_at)
            VALUES (1, 'Favorites', 'picked', 1, 4, 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO collection_items (collection_id, item_id, added_at, sort_order)
            VALUES (1, 1, 'now', 0), (1, 2, 'now', 1)
            """
        )
        connection.execute(
            """
            INSERT INTO collections (id, name, created_at, updated_at)
            VALUES (2, 'Defaults', 'now', 'now')
            """
        )
        connection.commit()
        defaults = connection.execute("SELECT * FROM collections WHERE id = 2").fetchone()
        assert (defaults["description"], defaults["cover_item_id"], defaults["rating"]) == (
            "",
            None,
            0,
        )

        for bad_rating in (-1, 6):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO collections (name, rating, created_at, updated_at)
                    VALUES ('Bad', ?, 'now', 'now')
                    """,
                    (bad_rating,),
                )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO collections (name, rating, created_at, updated_at)
                VALUES ('No rating', NULL, 'now', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO collections (name, cover_item_id, created_at, updated_at)
                VALUES ('Bad cover', 999, 'now', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO collection_items (collection_id, item_id, added_at, sort_order)
                VALUES (999, 1, 'now', 0)
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO collection_items (collection_id, item_id, added_at, sort_order)
                VALUES (1, 999, 'now', 0)
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO collection_items (collection_id, item_id, added_at, sort_order)
                VALUES (1, 1, 'now', 2)
                """
            )
        connection.rollback()

        connection.execute("UPDATE collections SET cover_item_id = 1 WHERE id = 1")
        connection.commit()
        connection.execute("DELETE FROM library_items WHERE id = 1")
        connection.commit()
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM collection_items WHERE item_id = 1"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM collection_items WHERE collection_id = 1"
            ).fetchone()[0]
            == 1
        )
        collection = connection.execute("SELECT * FROM collections WHERE id = 1").fetchone()
        assert collection["cover_item_id"] is None
        assert collection["name"] == "Favorites"
        assert (
            connection.execute("SELECT COUNT(*) FROM library_items WHERE id = 2").fetchone()[0] == 1
        )

        connection.execute("DELETE FROM collections WHERE id = 1")
        connection.commit()
        assert (
            connection.execute("SELECT COUNT(*) FROM collections WHERE id = 1").fetchone()[0] == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM collection_items").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_v15_migration_preserves_v14_data_and_adds_playback_completion(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "library.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:14])
        assert Database.schema_version(connection) == 14
        _seed_root_and_item(connection)
        connection.execute(
            """
            INSERT INTO playback_positions
                (item_id, media_relative_path, position_seconds, duration_seconds, updated_at)
            VALUES (1, 'Old Game/ep1.mp4', 12.5, 100.0, '2026-12-16T00:00:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO collections (id, name, created_at, updated_at)
            VALUES (1, 'Keep', 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO collection_items (collection_id, item_id, added_at, sort_order)
            VALUES (1, 1, 'now', 0)
            """
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)

        assert Database.schema_version(connection) == 26
        version_row = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 15"
        ).fetchone()
        assert version_row[0] == "playback_completion"
        position = connection.execute(
            "SELECT * FROM playback_positions WHERE item_id = 1"
        ).fetchone()
        assert (
            position["media_relative_path"],
            position["position_seconds"],
            position["duration_seconds"],
        ) == ("Old Game/ep1.mp4", 12.5, 100.0)
        assert connection.execute("SELECT COUNT(*) FROM collections").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM collection_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM playback_completion").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        apply_migrations(connection, MIGRATIONS)
        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
    finally:
        connection.close()


def test_v15_playback_completion_enforces_keys_and_cascades(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26

    with closing(database.connect()) as connection:
        _seed_root_and_item(connection)
        connection.execute(
            """
            INSERT INTO playback_completion (item_id, completed_at, updated_at)
            VALUES (1, '2026-12-17T00:00:00+00:00', '2026-12-17T00:00:00+00:00')
            """
        )
        connection.commit()

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO playback_completion (item_id, completed_at, updated_at)
                VALUES (1, 'later', 'later')
                """
            )
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO playback_completion (item_id, completed_at, updated_at)
                VALUES (999, 'now', 'now')
                """
            )
        connection.rollback()
        for sql in (
            """
            INSERT INTO playback_completion (item_id, completed_at, updated_at)
            VALUES (1, NULL, 'now')
            ON CONFLICT(item_id) DO UPDATE SET completed_at = excluded.completed_at
            """,
            """
            INSERT INTO playback_completion (item_id, completed_at, updated_at)
            VALUES (1, 'now', NULL)
            ON CONFLICT(item_id) DO UPDATE SET updated_at = excluded.updated_at
            """,
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(sql)
            connection.rollback()

        connection.execute("DELETE FROM library_items WHERE id = 1")
        connection.commit()
        assert connection.execute("SELECT COUNT(*) FROM playback_completion").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_v16_migration_preserves_v15_data_and_adds_reading_positions(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "library.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:15])
        assert Database.schema_version(connection) == 15
        _seed_root_and_item(connection)
        connection.execute(
            """
            INSERT INTO playback_completion (item_id, completed_at, updated_at)
            VALUES (1, '2026-12-17T00:00:00+00:00', '2026-12-17T00:00:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO playback_positions
                (item_id, media_relative_path, position_seconds, duration_seconds, updated_at)
            VALUES (1, 'Old Game/ep1.mp4', 12.5, 100.0, '2026-12-16T00:00:00+00:00')
            """
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS[:16])

        assert Database.schema_version(connection) == 16
        version_row = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 16"
        ).fetchone()
        assert version_row[0] == "reading_positions"
        assert connection.execute("SELECT COUNT(*) FROM reading_positions").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM playback_completion").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM playback_positions").fetchone()[0] == 1
        columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(reading_positions)")
        }
        assert list(columns) == ["path_key", "locator", "percent", "updated_at"]
        assert columns["path_key"]["pk"] == 1
        assert columns["path_key"]["notnull"] == 0
        assert columns["locator"]["notnull"] == 1
        assert columns["percent"]["notnull"] == 1
        assert columns["percent"]["dflt_value"] == "0"
        assert columns["updated_at"]["notnull"] == 1
        index = connection.execute(
            """
            SELECT tbl_name FROM sqlite_master
            WHERE type = 'index' AND name = 'idx_reading_positions_updated_at'
            """
        ).fetchone()
        assert index is not None and index["tbl_name"] == "reading_positions"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        apply_migrations(connection, MIGRATIONS)
        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        v21_columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(reading_positions)")
        }
        assert list(v21_columns) == [
            "path_key",
            "locator",
            "percent",
            "updated_at",
            "item_id",
            "relative_path",
        ]
        assert v21_columns["item_id"]["notnull"] == 0
        assert v21_columns["item_id"]["dflt_value"] is None
        assert v21_columns["relative_path"]["notnull"] == 1
        assert v21_columns["relative_path"]["dflt_value"] == "''"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_v16_reading_positions_enforce_primary_key_not_null_and_percent_range(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26

    with closing(database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO reading_positions (path_key, locator, updated_at)
            VALUES ('c:/books/novel.txt', '{"char": 10}', '2026-12-17T00:00:00+00:00')
            """
        )
        connection.commit()
        row = connection.execute("SELECT * FROM reading_positions").fetchone()
        assert (row["path_key"], row["locator"], row["percent"], row["updated_at"]) == (
            "c:/books/novel.txt",
            '{"char": 10}',
            0.0,
            "2026-12-17T00:00:00+00:00",
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reading_positions (path_key, locator, updated_at)
                VALUES ('c:/books/novel.txt', 'duplicate', 'now')
                """
            )
        connection.rollback()

        for sql in (
            """
            INSERT INTO reading_positions (path_key, locator, percent, updated_at)
            VALUES ('p1', 'x', -0.1, 'now')
            """,
            """
            INSERT INTO reading_positions (path_key, locator, percent, updated_at)
            VALUES ('p2', 'x', 100.1, 'now')
            """,
            """
            INSERT INTO reading_positions (path_key, locator, percent, updated_at)
            VALUES ('p3', NULL, 0, 'now')
            """,
            """
            INSERT INTO reading_positions (path_key, locator, percent, updated_at)
            VALUES ('p4', 'x', 0, NULL)
            """,
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(sql)
            connection.rollback()

        connection.execute(
            """
            INSERT INTO reading_positions (path_key, locator, percent, updated_at)
            VALUES ('p5', 'x', 100, 'now'), ('p6', 'y', 0, 'now')
            """
        )
        connection.commit()
        assert connection.execute("SELECT COUNT(*) FROM reading_positions").fetchone()[0] == 3


def test_all_migrations_have_unique_increasing_versions() -> None:
    versions = [migration.version for migration in MIGRATIONS]
    assert versions == sorted(set(versions))
    assert versions[0] == 1
    assert versions == list(range(1, len(MIGRATIONS) + 1))


def test_v18_migration_preserves_v17_data_and_adds_fingerprint_freshness_columns(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(tmp_path / "library.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:17])
        assert Database.schema_version(connection) == 17
        _seed_root_and_item(connection)
        connection.execute("UPDATE library_items SET favorite = 1, rating = 4 WHERE id = 1")
        connection.execute(
            """
            INSERT INTO tags (id, name, name_key, kind, color, created_at, updated_at)
            VALUES (1, 'Keep', 'keep', 'highlights', '#5ad5c6', 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO item_tags (item_id, tag_id, origin, created_at)
            VALUES (1, 1, 'manual', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO library_item_fingerprints
                (item_id, algo, value, file_count, total_bytes, computed_at)
            VALUES (1, 'tree-v1', 'fingerprint', 3, 10, 'now')
            """
        )
        connection.execute(
            "INSERT INTO game_actions (item_id, name, executable_relative_path, "
            "is_default, created_at, updated_at) VALUES (1, 'Play', 'Game.exe', 1, 'now', 'now')"
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)

        assert Database.schema_version(connection) == 26
        version_row = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 18"
        ).fetchone()
        assert version_row["name"] == "fingerprint_freshness"
        item = connection.execute("SELECT * FROM library_items WHERE id = 1").fetchone()
        assert (item["name"], item["favorite"], item["rating"]) == ("Old Game", 1, 4)
        assert connection.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM item_tags").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM game_actions").fetchone()[0] == 1
        fingerprint = connection.execute(
            "SELECT * FROM library_item_fingerprints WHERE item_id = 1"
        ).fetchone()
        assert (
            fingerprint["algo"],
            fingerprint["value"],
            fingerprint["file_count"],
            fingerprint["total_bytes"],
            fingerprint["computed_at"],
        ) == ("tree-v1", "fingerprint", 3, 10, "now")
        assert fingerprint["source_size_bytes"] is None
        assert fingerprint["source_modified_ns"] is None
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(library_item_fingerprints)")
        }
        assert {"source_size_bytes", "source_modified_ns"} <= columns
        assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        apply_migrations(connection, MIGRATIONS)
        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert (
            connection.execute("SELECT COUNT(*) FROM library_item_fingerprints").fetchone()[0] == 1
        )
        fingerprint = connection.execute(
            "SELECT * FROM library_item_fingerprints WHERE item_id = 1"
        ).fetchone()
        assert fingerprint["source_size_bytes"] is None
        assert fingerprint["source_modified_ns"] is None
    finally:
        connection.close()


def test_v24_recoverable_library_roots_migration(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "v23.db", isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        apply_migrations(connection, MIGRATIONS[:23])
        connection.execute(
            """
            INSERT INTO library_roots (
                id, category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES (1, 'games', 'serial', 'label', '游戏', 'C:/library/游戏', 1, 'now')
            """
        )

        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert (
            connection.execute("SELECT name FROM schema_migrations WHERE version = 24").fetchone()[
                "name"
            ]
            == "recoverable_library_roots"
        )

        row = connection.execute(
            "SELECT removed_at, is_default FROM library_roots WHERE id = 1"
        ).fetchone()
        assert row["removed_at"] is None
        assert row["is_default"] == 1

        index = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_library_roots_identity'"
        ).fetchone()
        assert index is not None
        assert "WHERE removed_at IS NULL" in index["sql"]
        assert "UNIQUE" in index["sql"].upper()

        # Only one active root per identity; a removed row may coexist with a
        # new active row of the same identity until it is restored.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO library_roots (
                    category, volume_serial, volume_label, relative_path,
                    last_known_path, is_default, created_at
                ) VALUES ('games', 'serial', 'label', '游戏', 'C:/library/游戏', 0, 'now')
                """
            )
        connection.execute("UPDATE library_roots SET removed_at = 'now' WHERE id = 1")
        cursor = connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES ('games', 'serial', 'label', '游戏', 'C:/library/游戏', 0, 'now')
            """
        )
        assert cursor.lastrowid == 2
    finally:
        connection.close()


def test_v25_migration_preserves_v24_data_and_adds_v25_structures(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "v24.db", isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        apply_migrations(connection, MIGRATIONS[:24])
        assert Database.schema_version(connection) == 24
        connection.execute(
            """
            INSERT INTO library_roots (
                id, category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES (1, 'games', 'vol', 'Vol', 'games', 'D:/games', 1, 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO library_items (
                id, root_id, relative_path, name, title, category, kind,
                size_bytes, modified_ns, is_missing, indexed_at
            ) VALUES (1, 1, 'Game.exe', 'Game.exe', 'Old Game', 'games', 'exe', 10, 123, 0, 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO saved_filters (id, name, name_key, payload_json, created_at, updated_at)
            VALUES (1, 'Old filter', 'old filter', '{"query":"old"}', 'now', 'now')
            """
        )

        apply_migrations(connection, MIGRATIONS)

        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert (
            connection.execute("SELECT name FROM schema_migrations WHERE version = 25").fetchone()[
                "name"
            ]
            == "reading_profiles_lists_game_progress"
        )
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "reader_profiles",
            "reading_lists",
            "reading_list_items",
            "game_progress",
        } <= tables
        item = connection.execute("SELECT * FROM library_items WHERE id = 1").fetchone()
        assert (item["name"], item["title"], item["rating"]) == ("Game.exe", "Old Game", 0)
        saved = connection.execute("SELECT * FROM saved_filters WHERE id = 1").fetchone()
        assert (
            saved["name"],
            saved["payload_json"],
            saved["is_smart"],
            saved["sort_order"],
            saved["icon"],
        ) == ("Old filter", '{"query":"old"}', 0, 0, "")

        indexes = {
            row["name"]: row["sql"]
            for row in connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        assert {
            "idx_reader_profiles_item",
            "idx_reader_profiles_series",
            "idx_reading_list_items_item",
            "idx_reading_list_items_order",
            "idx_game_progress_status",
        } <= set(indexes)
        assert "UNIQUE" in indexes["idx_reader_profiles_item"].upper()
        assert "WHERE item_id IS NOT NULL" in indexes["idx_reader_profiles_item"]
        assert "UNIQUE" in indexes["idx_reader_profiles_series"].upper()
        assert "WHERE item_id IS NULL" in indexes["idx_reader_profiles_series"]
        assert "list_id, sort_order, item_id" in indexes["idx_reading_list_items_order"]
        assert "status, updated_at" in indexes["idx_game_progress_status"]

        apply_migrations(connection, MIGRATIONS)
        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_v25_migration_failure_rolls_back_saved_filters_changes(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "v24-fail.db", isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        apply_migrations(connection, MIGRATIONS[:24])
        connection.execute(
            """
            INSERT INTO saved_filters (id, name, name_key, payload_json, created_at, updated_at)
            VALUES (1, 'Old filter', 'old filter', '{"query":"old"}', 'now', 'now')
            """
        )
        v25 = next(migration for migration in MIGRATIONS if migration.version == 25)
        broken = Migration(
            version=v25.version,
            name=v25.name,
            statements=(*v25.statements, "SELECT * FROM missing_v25_failure_table"),
        )

        with pytest.raises(sqlite3.OperationalError):
            apply_migrations(connection, (*MIGRATIONS[:24], broken))

        assert Database.schema_version(connection) == 24
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM schema_migrations WHERE version = 25"
            ).fetchone()[0]
            == 0
        )
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "reader_profiles",
            "reading_lists",
            "reading_list_items",
            "game_progress",
        }.isdisjoint(tables)
        columns = [
            row["name"] for row in connection.execute("PRAGMA table_info(saved_filters)").fetchall()
        ]
        assert {"is_smart", "sort_order", "icon"}.isdisjoint(columns)
        saved = connection.execute("SELECT * FROM saved_filters WHERE id = 1").fetchone()
        assert (saved["name"], saved["payload_json"]) == ("Old filter", '{"query":"old"}')
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_v25_constraints_validate_profiles_lists_and_game_progress(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 26
    with closing(database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO library_roots (
                id, category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES (1, 'games', 'vol', 'Vol', 'games', 'D:/games', 1, 'now')
            """
        )
        for item_id, name in ((1, "One.exe"), (2, "Two.exe")):
            connection.execute(
                """
                INSERT INTO library_items (
                    id, root_id, relative_path, name, title, category, kind,
                    size_bytes, modified_ns, is_missing, indexed_at
                ) VALUES (?, 1, ?, ?, ?, 'games', 'exe', 5, 1, 0, 'now')
                """,
                (item_id, name, name, name),
            )

        connection.execute(
            """
            INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
            VALUES (1, NULL, '{"mode":"rtl"}', 'now')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
                VALUES (1, NULL, '{}', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
                VALUES (2, 'Series A', '{}', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
                VALUES (NULL, NULL, '{}', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
                VALUES (NULL, '   ', '{}', 'now')
                """
            )
        connection.execute(
            """
            INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
            VALUES (NULL, 'Series A', '{}', 'now')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
                VALUES (NULL, 'series a', '{}', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at)
                VALUES (999, NULL, '{}', 'now')
                """
            )

        connection.execute(
            """
            INSERT INTO saved_filters (id, name, name_key, payload_json, created_at, updated_at)
            VALUES (10, 'Plain filter', 'plain filter', '{}', 'now', 'now')
            """
        )
        saved = connection.execute("SELECT * FROM saved_filters WHERE id = 10").fetchone()
        assert (saved["is_smart"], saved["sort_order"], saved["icon"]) == (0, 0, "")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO saved_filters (
                    name, name_key, payload_json, created_at, updated_at, is_smart
                ) VALUES ('Bad smart', 'bad smart', '{}', 'now', 'now', 2)
                """
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reading_lists (name, name_key, created_at, updated_at)
                VALUES ('   ', 'blank', 'now', 'now')
                """
            )
        connection.execute(
            """
            INSERT INTO reading_lists (id, name, name_key, created_at, updated_at)
            VALUES (10, 'Queue', 'queue', 'now', 'now')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reading_lists (name, name_key, created_at, updated_at)
                VALUES ('Queue duplicate', 'queue', 'now', 'now')
                """
            )
        connection.execute(
            """
            INSERT INTO reading_lists (id, name, name_key, created_at, updated_at)
            VALUES (11, 'Queue 2', 'queue 2', 'now', 'now')
            """
        )
        connection.execute(
            """
            INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
            VALUES (10, 1, 'now', 2)
            """
        )
        connection.execute(
            """
            INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
            VALUES (10, 2, 'now', 1)
            """
        )
        connection.execute(
            """
            INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
            VALUES (11, 1, 'now', 0)
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
                VALUES (10, 1, 'now', 3)
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
                VALUES (999, 1, 'now', 0)
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO reading_list_items (list_id, item_id, added_at, sort_order)
                VALUES (10, 999, 'now', 0)
                """
            )
        connection.execute("DELETE FROM reading_lists WHERE id = 10")
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM reading_list_items WHERE list_id = 10"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM reading_list_items WHERE list_id = 11"
            ).fetchone()[0]
            == 1
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO game_progress (item_id, status, updated_at)
                VALUES (1, 'playing', 'now')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO game_progress (item_id, status, updated_at)
                VALUES (999, 'planned', 'now')
                """
            )
        connection.execute(
            "INSERT INTO game_progress (item_id, status, updated_at) VALUES (1, 'cleared', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO game_progress (item_id, status, updated_at)
                VALUES (1, 'planned', 'now')
                """
            )
        connection.execute(
            "UPDATE game_progress SET status = 'completed', updated_at = 'later' WHERE item_id = 1"
        )
        connection.execute(
            "INSERT INTO game_progress (item_id, status, updated_at) VALUES (2, 'planned', 'now')"
        )

        connection.execute("DELETE FROM library_items WHERE id = 1")
        assert (
            connection.execute("SELECT COUNT(*) FROM reader_profiles WHERE item_id = 1").fetchone()[
                0
            ]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM reader_profiles WHERE series_key = 'Series A'"
            ).fetchone()[0]
            == 1
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM reading_list_items WHERE item_id = 1"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM reading_list_items WHERE item_id = 2"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM game_progress WHERE item_id = 1").fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM game_progress WHERE item_id = 2").fetchone()[0]
            == 1
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        connection.commit()
