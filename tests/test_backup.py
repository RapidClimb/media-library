from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.backup import BackupError


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "视频" / "Pack" / "ep 1.mp4", b"video")
    context = bootstrap(home, console_log=False)
    context.library.scan(["videos"])
    item = next(item for item in context.library.list_items("videos") if item.name == "Pack")
    tag = context.tags.create_tag("Favorite", "highlights")
    context.tags.set_manual_tags(item.id, [tag.id])
    context.bookmarks.create_bookmark("https://example.org/", "Example")
    context.playback_positions.save(item.id, "ep 1.mp4", 4.0, 60.0)
    return context, item


def test_backup_database_is_consistent_unique_and_restorable(tmp_path: Path) -> None:
    context, item = _context(tmp_path)
    service = context.backup_service
    first = service.backup_database()
    second = service.backup_database()
    assert first.is_file() and second.is_file() and first != second
    assert first.parent == context.paths.data_dir / "backups"
    # An explicit destination's missing parent directory is created too.
    explicit = service.backup_database(tmp_path / "exports" / "nested" / "snapshot.db")
    assert explicit == tmp_path / "exports" / "nested" / "snapshot.db"
    assert explicit.is_file()

    with closing(sqlite3.connect(first)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM playback_positions").fetchone()[0] == 1

    # Changes after the snapshot must not touch the backup; restore must bring them back.
    context.bookmarks.create_bookmark("https://after-backup.example/", "After")
    assert len(context.bookmarks.list_bookmarks()) == 2
    result = service.restore_database(first)
    assert result.restored_from == first.resolve()
    assert result.safety_backup.is_file()
    assert result.safety_backup.parent == service.backups_dir
    assert [bookmark.title for bookmark in context.bookmarks.list_bookmarks()] == ["Example"]
    assert context.playback_positions.get(item.id).position_seconds == 4.0
    with closing(sqlite3.connect(result.safety_backup)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0] == 2
    # The restored database has been migrated to the current schema before the connection closes.
    with closing(context.database.connect()) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 25


def test_export_metadata_json_contains_readable_tables(tmp_path: Path) -> None:
    context, item = _context(tmp_path)
    path = context.backup_service.export_metadata()
    assert path.is_file()
    assert path.parent == context.paths.data_dir / "exports"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["format"] == "media-library-metadata"
    assert payload["version"] == 2
    tables = payload["tables"]
    assert {
        "library_items",
        "item_metadata_links",
        "item_manual_covers",
        "item_local_covers",
        "metadata_derivation_rules",
        "library_item_fingerprints",
        "saved_filters",
        "tag_aliases",
        "game_sessions",
        "playback_sessions",
        "mixed_collections",
        "mixed_nodes",
        "mixed_ignored_paths",
        "move_history",
        "maintenance_history",
        "root_scan_rules",
        "tags",
        "item_tags",
        "bookmarks",
        "reader_profiles",
        "reading_lists",
        "reading_list_items",
        "game_progress",
    } <= set(tables)
    assert "metadata_cache" not in tables
    assert "disk_usage_snapshots" not in tables
    assert [row["title"] for row in tables["bookmarks"]] == ["Example"]
    assert [row["name"] for row in tables["tags"]] == ["Favorite"]
    assert next(row for row in tables["library_items"] if row["id"] == item.id)["name"] == "Pack"
    assert tables["playback_positions"][0]["position_seconds"] == 4.0


def test_export_metadata_includes_collections_completion_reading_and_game_actions(
    tmp_path: Path,
) -> None:
    from media_library.collections import CollectionService
    from media_library.reader import ReadingPositions

    context, item = _context(tmp_path)
    home = tmp_path / "home"
    _write(home / "游戏" / "Quest" / "Quest.exe", b"game")
    (home / "游戏" / "Quest" / "data").mkdir()
    context.library.scan(["games"])
    game_item = next(
        entry for entry in context.library.list_items("games") if entry.name == "Quest"
    )
    collections = CollectionService(context.database)
    collection = collections.create_collection(
        "Weekend", description="Backlog", cover_item_id=item.id, rating=4
    )
    collections.add_items(collection.id, [item.id, game_item.id])
    context.playback_completion.mark_completed(item.id)
    reader_path = home / "books" / "novel.txt"
    reading = ReadingPositions(context.database).save(
        reader_path, '{"kind":"text","chapter":3,"char":120}', 42.5
    )
    action = context.games.create_action(
        game_item,
        name="Windowed",
        executable_path=home / "游戏" / "Quest" / "Quest.exe",
        arguments="--windowed",
        working_directory="data",
        tracking_mode="directory",
    )

    path = context.backup_service.export_metadata()
    payload = json.loads(path.read_text(encoding="utf-8"))
    tables = payload["tables"]
    assert {
        "collections",
        "collection_items",
        "playback_completion",
        "reading_positions",
        "game_actions",
    } <= set(tables)

    [exported_collection] = tables["collections"]
    assert exported_collection["name"] == "Weekend"
    assert exported_collection["description"] == "Backlog"
    assert exported_collection["cover_item_id"] == item.id
    assert exported_collection["rating"] == 4
    assert exported_collection["created_at"] and exported_collection["updated_at"]
    assert {(row["collection_id"], row["item_id"]) for row in tables["collection_items"]} == {
        (collection.id, item.id),
        (collection.id, game_item.id),
    }

    [completion] = tables["playback_completion"]
    assert completion["item_id"] == item.id
    assert completion["completed_at"] and completion["updated_at"]

    [position] = tables["reading_positions"]
    assert position["path_key"] == reading.path_key
    assert position["locator"] == '{"kind":"text","chapter":3,"char":120}'
    assert position["percent"] == 42.5
    assert position["updated_at"]

    [exported_action] = tables["game_actions"]
    assert exported_action["id"] == action.id
    assert exported_action["item_id"] == game_item.id
    assert exported_action["name"] == "Windowed"
    assert exported_action["executable_relative_path"] == "Quest.exe"
    assert exported_action["arguments"] == "--windowed"
    assert exported_action["working_directory"] == "data"
    assert exported_action["tracking_mode"] == "directory"
    assert exported_action["is_default"] == 1


def test_restore_rejects_bad_files_and_newer_schema(tmp_path: Path) -> None:
    context, _item = _context(tmp_path)
    service = context.backup_service

    with pytest.raises(BackupError):
        service.restore_database(tmp_path / "missing.db")

    text_file = tmp_path / "not-a-backup.db"
    text_file.write_text("not sqlite", encoding="utf-8")
    with pytest.raises(BackupError):
        service.restore_database(text_file)

    unrelated = tmp_path / "unrelated.db"
    with closing(sqlite3.connect(unrelated)) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.commit()
    with pytest.raises(BackupError, match="not a Media Library database"):
        service.restore_database(unrelated)

    backup = service.backup_database()
    future = tmp_path / "future.db"
    future.write_bytes(backup.read_bytes())
    with closing(sqlite3.connect(future)) as connection:
        connection.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) "
            "VALUES (999, 'future', 'now')"
        )
        connection.commit()
    with pytest.raises(BackupError, match="newer than supported"):
        service.restore_database(future)

    # A backup destination that already exists is never overwritten silently.
    with pytest.raises(BackupError):
        service.backup_database(backup)
