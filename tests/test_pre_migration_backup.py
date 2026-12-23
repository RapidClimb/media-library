"""Automatic safety snapshots before pending schema migrations (v18+)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library.backup import BackupError, BackupService
from media_library.database import MIGRATIONS, Database, SchemaVersionError, apply_migrations
from media_library.paths import AppPaths

NOW = "2026-12-18T00:00:00+00:00"
LATEST = max(migration.version for migration in MIGRATIONS)
PREVIOUS = LATEST - 1


def _migrations_until(version: int) -> tuple:
    return tuple(migration for migration in MIGRATIONS if migration.version <= version)


def _make_previous_schema_database(home: Path) -> Path:
    """Create a real catalog at the schema just before the newest migration."""
    data_dir = home / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "library.db"
    connection = sqlite3.connect(str(path))
    try:
        apply_migrations(connection, _migrations_until(PREVIOUS))
        connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path, last_known_path,
                is_default, created_at
            ) VALUES ('games', 'VOL1', 'Fake VOL1', 'games', 'D:/games', 1, ?)
            """,
            (NOW,),
        )
        connection.execute(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind, size_bytes,
                modified_ns, is_missing, indexed_at
            ) VALUES (1, 'Old.exe', 'Old.exe', 'Old', 'games', 'exe', 5, 123, 0, ?)
            """,
            (NOW,),
        )
        connection.execute(
            """
            INSERT INTO library_item_fingerprints (
                item_id, algo, value, file_count, total_bytes, computed_at
            ) VALUES (1, 'file-v1', 'abc123', 1, 5, ?)
            """,
            (NOW,),
        )
        connection.execute(
            """
            INSERT INTO bookmarks (url, title, description, favorite, created_at, updated_at)
            VALUES ('https://example.org/', 'Example', '', 0, ?, ?)
            """,
            (NOW, NOW),
        )
        connection.commit()
    finally:
        connection.close()
    return path


def _schema_version(path: Path) -> int:
    with closing(sqlite3.connect(str(path))) as connection:
        row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        return int(row[0]) if row and row[0] is not None else 0


def test_backup_before_migration_snapshots_pending_upgrade_without_touching_live_db(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    path = _make_previous_schema_database(home)
    assert _schema_version(path) == PREVIOUS
    service = BackupService(Database(path), AppPaths.for_home(home))

    backup = service.backup_before_migration()

    assert backup is not None
    assert backup.parent == home / "data" / "backups"
    assert backup.name.startswith(
        f"library-pre-migration-v{PREVIOUS}-to-v{LATEST}-"
    ) and backup.name.endswith(".db")
    assert _schema_version(backup) == PREVIOUS
    assert _schema_version(path) == PREVIOUS  # the method itself never migrates
    with closing(sqlite3.connect(str(backup))) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 1
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM library_item_fingerprints WHERE value = 'abc123'"
            ).fetchone()[0]
            == 1
        )
        assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == (
            PREVIOUS
        )
    # The v24 snapshot has removed_at, but not the v25 reading / game tables
    # or the new smart-collection saved_filters columns.
    with closing(sqlite3.connect(str(backup))) as connection:
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        old_columns = [row[1] for row in connection.execute("PRAGMA table_info(reading_positions)")]
        old_indexes = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        old_text_columns = [row[1] for row in connection.execute("PRAGMA table_info(text_sources)")]
        old_root_columns = [
            row[1] for row in connection.execute("PRAGMA table_info(library_roots)")
        ]
        old_filter_columns = [
            row[1] for row in connection.execute("PRAGMA table_info(saved_filters)")
        ]
    assert "item_manual_covers" in tables
    assert "item_local_covers" in tables
    assert "metadata_derivation_rules" in tables
    assert {"mixed_collections", "mixed_nodes", "disk_usage_snapshots"} <= tables
    assert {"reader_profiles", "reading_lists", "reading_list_items", "game_progress"}.isdisjoint(
        tables
    )
    assert old_columns == [
        "path_key",
        "locator",
        "percent",
        "updated_at",
        "item_id",
        "relative_path",
    ]
    assert "idx_reading_positions_item_path" in old_indexes
    assert "text_sources" in tables
    assert "library_text_search" in tables
    assert "chunk_offsets_json" in old_text_columns
    assert "removed_at" in old_root_columns
    assert {"is_smart", "sort_order", "icon"}.isdisjoint(old_filter_columns)

    # Now the real migration runs and keeps every row.
    assert Database(path).initialize() == LATEST
    with closing(sqlite3.connect(str(path))) as connection:
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM library_item_fingerprints").fetchone()[0] == 1
        )
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "mixed_collections",
            "mixed_nodes",
            "disk_usage_snapshots",
            "item_manual_covers",
            "item_local_covers",
            "metadata_derivation_rules",
            "text_sources",
            "library_text_search",
            "reader_profiles",
            "reading_lists",
            "reading_list_items",
            "game_progress",
        } <= tables
        new_text_columns = [row[1] for row in connection.execute("PRAGMA table_info(text_sources)")]
        assert "chunk_offsets_json" in new_text_columns
        new_root_columns = [
            row[1] for row in connection.execute("PRAGMA table_info(library_roots)")
        ]
        assert "removed_at" in new_root_columns
        new_filter_columns = [
            row[1] for row in connection.execute("PRAGMA table_info(saved_filters)")
        ]
        assert {"is_smart", "sort_order", "icon"} <= set(new_filter_columns)
        assert (
            connection.execute("SELECT removed_at FROM library_roots WHERE id = 1").fetchone()[0]
            is None
        )
    # Nothing is pending anymore: no second backup.
    assert service.backup_before_migration() is None


def test_backup_before_migration_is_a_noop_when_nothing_is_pending(tmp_path: Path) -> None:
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    database = Database(paths.database_path)
    service = BackupService(database, paths)

    # No database yet: the first start creates it directly at the latest schema.
    assert service.backup_before_migration() is None
    assert not paths.database_path.exists()
    assert database.initialize() == LATEST
    assert service.backup_before_migration() is None
    assert not service.backups_dir.exists()

    # A database from a newer application is never snapshotted or migrated here.
    with closing(sqlite3.connect(str(paths.database_path))) as connection:
        connection.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (999, 'future', ?)",
            (NOW,),
        )
        connection.commit()
    assert service.backup_before_migration() is None
    with pytest.raises(SchemaVersionError):
        database.connect()
    assert _schema_version(paths.database_path) == 999

    # An empty file (for example a just-created placeholder) needs no backup either.
    empty_home = tmp_path / "empty-home"
    empty_path = empty_home / "data" / "library.db"
    empty_path.parent.mkdir(parents=True)
    empty_path.write_bytes(b"")
    empty_database = Database(empty_path)
    assert BackupService(
        empty_database, AppPaths.for_home(empty_home)
    ).backup_before_migration() is (None)
    assert empty_database.initialize() == LATEST


def test_backup_before_migration_failure_raises_and_keeps_previous_schema(tmp_path: Path) -> None:
    home = tmp_path / "home"
    path = _make_previous_schema_database(home)
    # Occupy the backups directory path with a file so the snapshot cannot be written.
    blocking = home / "data" / "backups"
    blocking.write_text("not a directory", encoding="utf-8")
    service = BackupService(Database(path), AppPaths.for_home(home))

    with pytest.raises(BackupError):
        service.backup_before_migration()

    assert _schema_version(path) == PREVIOUS
    assert blocking.is_file()
    # No half-written snapshot may be left behind anywhere.
    leftovers = [entry for entry in (home / "data").iterdir() if entry.name != "backups"]
    assert leftovers == [path] or all(entry.suffix == ".db" for entry in leftovers)
    assert not list((home / "data").glob("**/*.tmp"))


def test_bootstrap_backs_up_before_migrating_an_existing_catalog(tmp_path: Path) -> None:
    from media_library.app import bootstrap

    home = tmp_path / "home"
    path = _make_previous_schema_database(home)
    context = bootstrap(home, console_log=False)

    backup = context.pre_migration_backup
    assert backup is not None
    assert backup.is_file()
    assert backup.parent == home / "data" / "backups"
    assert backup.name.startswith(f"library-pre-migration-v{PREVIOUS}-to-v{LATEST}-")
    assert context.schema_version == LATEST
    assert _schema_version(backup) == PREVIOUS
    assert _schema_version(path) == LATEST
    with closing(sqlite3.connect(str(backup))) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 1
    with closing(sqlite3.connect(str(path))) as connection:
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 1
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM library_item_fingerprints WHERE value = 'abc123'"
            ).fetchone()[0]
            == 1
        )

    # The next start is already current: no extra snapshot is created.
    backups = sorted((home / "data" / "backups").glob("*.db"))
    again = bootstrap(home, console_log=False)
    assert again.pre_migration_backup is None
    assert sorted((home / "data" / "backups").glob("*.db")) == backups

    # A brand-new library is created directly at the latest schema (no backup).
    fresh_home = tmp_path / "fresh"
    fresh = bootstrap(fresh_home, console_log=False)
    assert fresh.pre_migration_backup is None
    assert not (fresh_home / "data" / "backups").exists()


def test_bootstrap_aborts_before_migration_when_the_backup_cannot_be_written(
    tmp_path: Path,
) -> None:
    from media_library.app import bootstrap

    home = tmp_path / "home"
    path = _make_previous_schema_database(home)
    blocking = home / "data" / "backups"
    blocking.write_text("not a directory", encoding="utf-8")

    with pytest.raises(BackupError):
        bootstrap(home, console_log=False)

    # Nothing was migrated or rewritten; the catalog can be retried later.
    assert _schema_version(path) == PREVIOUS
    with closing(sqlite3.connect(str(path))) as connection:
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 1
    assert blocking.is_file()

    blocking.unlink()
    context = bootstrap(home, console_log=False)
    assert context.schema_version == LATEST
    assert context.pre_migration_backup is not None
    assert context.pre_migration_backup.is_file()
    assert _schema_version(context.pre_migration_backup) == PREVIOUS
