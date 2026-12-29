"""D1: ignored entries are hidden without losing catalog data or history."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from media_library.collections import CollectionService
from media_library.database import MIGRATIONS, Database, apply_migrations
from media_library.library import LibraryService
from media_library.mixed import MixedCollectionService
from media_library.paths import AppPaths
from media_library.reading_lists import ReadingListsService
from media_library.search_index import search_entity_ids_for_database, sync_items
from media_library.tagging import TagService
from media_library.text_index import FullTextIndex
from media_library.unavailable import UnavailableService

NOW = "2026-12-28T00:00:00+00:00"


def _write(path: Path, text: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_service(tmp_path: Path, resolver_class):
    volume = tmp_path / "volume"
    volume.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = resolver_class({"VOL1": volume, "LOCAL1": tmp_path})
    return LibraryService(database, paths, resolver), paths, database, volume


def _row_counts(database: Database) -> dict[str, int]:
    tables = (
        "library_items",
        "item_tags",
        "item_metadata_fields",
        "playback_positions",
        "reading_positions",
        "collection_items",
        "mixed_nodes",
        "reading_list_items",
        "game_progress",
    )
    with closing(database.connect()) as connection:
        return {
            table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }


def _seed_related(
    database: Database,
    paths: AppPaths,
    service: LibraryService,
    item_id: int,
    mixed_item_id: int,
    root_id: int,
):
    tags = TagService(database)
    tag = tags.create_tag("Favorite", kind="highlights")
    tags.set_manual_tags(item_id, [tag.id])
    service.set_rating(item_id, 5)
    service.set_favorite(item_id, True)

    collections = CollectionService(database)
    collection = collections.create_collection("Picks")
    collections.add_items(collection.id, [item_id])

    mixed = MixedCollectionService(database, paths, service)
    mixed_collection = mixed.create_collection("Mixed Picks")
    mixed.add_library_items(mixed_collection.id, [mixed_item_id])

    lists = ReadingListsService(database)
    reading_list = lists.create_list("Queue")
    lists.add_items(reading_list.id, [item_id])

    with closing(database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO item_metadata_fields (item_id, field, origin, value, updated_at)
            VALUES (?, 'title', 'manual', 'Secret Custom', ?)
            """,
            (item_id, NOW),
        )
        connection.execute(
            """
            INSERT INTO playback_positions (
                item_id, media_relative_path, position_seconds, duration_seconds, updated_at
            ) VALUES (?, 'Secret/inside.mp4', 12.0, 100.0, ?)
            """,
            (item_id, NOW),
        )
        connection.execute(
            """
            INSERT INTO reading_positions (
                path_key, locator, percent, updated_at, item_id, relative_path
            ) VALUES (?, 'loc', 0.5, ?, ?, 'Secret/book.txt')
            """,
            (f"item:{item_id}:Secret/book.txt", NOW, item_id),
        )
        connection.execute(
            """
            INSERT INTO game_progress (item_id, status, updated_at)
            VALUES (?, 'in_progress', ?)
            """,
            (item_id, NOW),
        )
        sync_items(connection, [item_id])
        connection.commit()
    return tag, collection, mixed_collection, reading_list, mixed_item_id, root_id


def test_restored_ignored_item_syncs_search_once(
    tmp_path: Path, resolver_class, monkeypatch
) -> None:
    import media_library.library.service as service_module

    service, _paths, _database, volume = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Secret" / "inside.mp4")
    root = service.add_root("games", volume / "games")
    service.scan(root_ids=[root.id])
    item = service.list_items("games")[0]
    service.set_scan_rules(root.id, {"ignore_names": ["Secret"]})
    service.scan(root_ids=[root.id])
    calls: list[list[int]] = []
    original = service_module.sync_items

    def spy(connection, item_ids):
        calls.append(list(item_ids))
        return original(connection, item_ids)

    monkeypatch.setattr(service_module, "sync_items", spy)
    service.set_scan_rules(root.id, {"ignore_names": []})
    service.scan(root_ids=[root.id])
    flattened = [item_id for batch in calls for item_id in batch]
    assert flattened.count(item.id) == 1


def test_ignored_item_is_hidden_with_related_data_preserved_and_restored_by_same_id(
    tmp_path: Path, resolver_class
) -> None:
    service, paths, database, volume = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Keep Me" / "game.exe")
    _write(volume / "games" / "Secret" / "inside.mp4")
    _write(volume / "games" / "Mixed Only" / "game.exe")
    root = service.add_root("games", volume / "games")
    service.scan(root_ids=[root.id])
    items = {item.name: item for item in service.list_items("games")}
    secret = items["Secret"]
    mixed_item = items["Mixed Only"]
    item_id = secret.id
    mixed_item_id = mixed_item.id
    tag, collection, mixed_collection, reading_list, _seeded_mixed, root_id = _seed_related(
        database, paths, service, item_id, mixed_item_id, root.id
    )
    baseline_counts = _row_counts(database)
    mixed = MixedCollectionService(database, paths, service)
    # Mixed Only is hidden from its original category by mixed membership.
    assert service.counts_by_category()["games"] == 2
    assert service.count_items("games") == 2
    assert service.catalog_stats().total == 3
    assert service.get_items_by_ids([item_id]).keys() == {item_id}
    assert secret.id in {item.id for item in service.list_items("all", "Secret Custom")}

    service.set_scan_rules(root_id, {"ignore_names": ["Secret", "Mixed Only"]})
    report = service.scan(root_ids=[root_id])
    assert report.roots[0].status == "scanned"
    assert [item.name for item in service.list_items("games")] == ["Keep Me"]
    assert [item.name for item in service.list_items("all")] == ["Keep Me"]
    assert service.count_items("all") == 1
    assert service.counts_by_category()["games"] == 1
    assert service.catalog_stats().total == 1
    assert service.get_items_by_ids([item_id, mixed_item_id]) == {}
    assert service.list_items("all", "Secret") == []
    assert service.list_items("all", "Secret Custom") == []
    # Ignore state is not missing state.
    unavailable = UnavailableService(database, service)
    assert unavailable.counts().total == 0
    assert unavailable.snapshot().entries == ()
    assert report.roots[0].missing == 0
    assert _row_counts(database) == baseline_counts

    with closing(database.connect()) as connection:
        row = connection.execute(
            "SELECT id, is_ignored, is_missing, favorite, rating FROM library_items WHERE id = ?",
            (item_id,),
        ).fetchone()
        assert row is not None and int(row["id"]) == item_id
        assert int(row["is_ignored"]) == 1
        assert int(row["is_missing"]) == 0
        assert int(row["favorite"]) == 1 and int(row["rating"]) == 5
        item_search = connection.execute(
            "SELECT COUNT(*) FROM library_search WHERE entity_type = 'item' AND entity_id = ?",
            (str(item_id),),
        ).fetchone()[0]
        short_search = connection.execute(
            "SELECT COUNT(*) FROM library_search_short "
            "WHERE entity_type = 'item' AND entity_id = ?",
            (str(item_id),),
        ).fetchone()[0]
    assert item_search == 0 and short_search == 0
    assert TagService(database).get_tag(tag.id).total_count == 0
    assert CollectionService(database).get_collection(collection.id).item_count == 0
    assert CollectionService(database).list_members(collection.id) == []
    assert mixed.list_root_members(mixed_collection.id) == []
    assert mixed.get_collection(mixed_collection.id).member_count == 0
    assert ReadingListsService(database).list_lists()[0].item_count == 0
    assert ReadingListsService(database).list_members(reading_list.id) == []

    service.set_scan_rules(root_id, {"ignore_names": []})
    service.scan(root_ids=[root_id])
    restored = service.list_items("games")
    assert [item.name for item in restored] == ["Keep Me", "Secret"]
    restored_secret = next(item for item in restored if item.id == item_id)
    assert restored_secret.display_title == "Secret Custom"
    assert restored_secret.is_favorite is True and restored_secret.rating == 5
    assert service.counts_by_category()["games"] == 2
    assert service.count_items("games") == 2
    assert service.catalog_stats().total == 3
    assert service.get_items_by_ids([item_id, mixed_item_id]).keys() == {item_id, mixed_item_id}
    assert [item.id for item in service.list_items("all", "Secret Custom")] == [item_id]
    assert _row_counts(database) == baseline_counts
    with closing(database.connect()) as connection:
        assert (
            int(
                connection.execute(
                    "SELECT is_ignored FROM library_items WHERE id = ?", (item_id,)
                ).fetchone()[0]
            )
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM library_search WHERE entity_type = 'item' AND entity_id = ?",
                (str(item_id),),
            ).fetchone()[0]
            == 1
        )
    assert TagService(database).get_tag(tag.id).total_count == 1
    assert CollectionService(database).get_collection(collection.id).item_count == 1
    assert [
        member.item_id for member in CollectionService(database).list_members(collection.id)
    ] == [item_id]
    assert [member.library_item_id for member in mixed.list_root_members(mixed_collection.id)] == [
        mixed_item_id
    ]
    assert mixed.get_collection(mixed_collection.id).member_count == 1
    assert ReadingListsService(database).list_lists()[0].item_count == 1
    assert [
        member.item_id for member in ReadingListsService(database).list_members(reading_list.id)
    ] == [item_id]


def test_ignore_rules_skip_new_entries_and_handle_missing_after_unignore(
    tmp_path: Path, resolver_class
) -> None:
    service, _paths, database, volume = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Keep Me" / "game.exe")
    _write(volume / "games" / "Secret" / "game.exe")
    root = service.add_root("games", volume / "games")
    service.scan(root_ids=[root.id])
    assert sorted(item.name for item in service.list_items("games")) == ["Keep Me", "Secret"]

    service.set_scan_rules(root.id, {"ignore_names": ["Secret"], "ignore_extensions": ["tmp"]})
    service.scan(root_ids=[root.id])
    assert [item.name for item in service.list_items("games")] == ["Keep Me"]

    _write(volume / "games" / "New Secret" / "game.exe")
    service.set_scan_rules(root.id, {"ignore_names": ["Secret", "New Secret"]})
    service.scan(root_ids=[root.id])
    with closing(database.connect()) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM library_items WHERE name = 'New Secret'"
            ).fetchone()[0]
            == 0
        )

    # Unignoring while the file is gone makes a visible missing item, not ignored.
    (volume / "games" / "Secret" / "game.exe").unlink()
    (volume / "games" / "Secret").rmdir()
    service.set_scan_rules(root.id, {"ignore_names": ["New Secret"]})
    service.scan(root_ids=[root.id])
    visible = next(item for item in service.list_items("games") if item.name == "Secret")
    assert visible.is_missing is True
    with closing(database.connect()) as connection:
        row = connection.execute(
            "SELECT is_ignored, is_missing FROM library_items WHERE id = ?", (visible.id,)
        ).fetchone()
    assert (int(row["is_ignored"]), int(row["is_missing"])) == (0, 1)


def test_fulltext_hits_and_entity_search_hide_and_restore_ignored_items(
    tmp_path: Path, resolver_class
) -> None:
    service, _paths, database, volume = _make_service(tmp_path, resolver_class)
    _write(volume / "videos" / "Secret" / "book.txt", "harbor lantern signal")
    root = service.add_root("videos", volume / "videos")
    service.scan(root_ids=[root.id])
    item = service.list_items("videos")[0]
    index = FullTextIndex(database, service)
    index.refresh()
    assert [hit.item_id for hit in index.search_hits("lantern")] == [item.id]
    assert search_entity_ids_for_database(database, "Secret", "item") == {item.id}

    service.set_scan_rules(root.id, {"ignore_names": ["Secret"]})
    service.scan(root_ids=[root.id])
    assert index.search_hits("lantern") == []
    assert service.list_items("all", "lantern") == []
    assert search_entity_ids_for_database(database, "Secret", "item") == set()
    index.refresh()
    with closing(database.connect()) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM text_sources WHERE item_id = ?", (item.id,)
            ).fetchone()[0]
            == 0
        )

    service.set_scan_rules(root.id, {"ignore_names": []})
    service.scan(root_ids=[root.id])
    index.refresh()
    assert [hit.item_id for hit in index.search_hits("lantern")] == [item.id]
    assert [found.id for found in service.list_items("all", "lantern")] == [item.id]
    assert search_entity_ids_for_database(database, "Secret", "item") == {item.id}


def test_schema_v26_migrates_v25_catalog_and_creates_operation_journal(tmp_path: Path) -> None:
    path = tmp_path / "v25.db"
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection, MIGRATIONS[:25])
        assert Database.schema_version(connection) == 25
        connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path, last_known_path,
                is_default, created_at
            ) VALUES ('games', 'VOL1', 'Vol', 'games', 'D:/games', 1, ?)
            """,
            (NOW,),
        )
        connection.execute(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind, size_bytes,
                modified_ns, is_missing, indexed_at
            ) VALUES (1, 'Old.exe', 'Old.exe', 'Old', 'games', 'exe', 5, 1, 0, ?)
            """,
            (NOW,),
        )
        connection.execute("UPDATE library_items SET favorite = 1, rating = 4 WHERE id = 1")
        connection.execute(
            """
            INSERT INTO tags (id, name, name_key, kind, color, created_at, updated_at)
            VALUES (1, 'Tag', 'tag', 'highlights', '#5ad5c6', ?, ?)
            """,
            (NOW, NOW),
        )
        connection.execute(
            "INSERT INTO item_tags (item_id, tag_id, origin, created_at) "
            "VALUES (1, 1, 'manual', ?)",
            (NOW,),
        )
        connection.commit()

        apply_migrations(connection, MIGRATIONS)
        assert Database.schema_version(connection) == 26
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 26
        item = connection.execute("SELECT * FROM library_items WHERE id = 1").fetchone()
        assert item is not None and int(item["is_ignored"]) == 0
        assert (int(item["favorite"]), int(item["rating"])) == (1, 4)
        assert connection.execute("SELECT COUNT(*) FROM item_tags").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "operations" in tables
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(operations)").fetchall()
        }
        assert {
            "id",
            "kind",
            "idempotency_key",
            "state",
            "payload_json",
            "last_error",
            "created_at",
            "updated_at",
        } <= columns
        connection.execute(
            """
            INSERT INTO operations (
                kind, idempotency_key, state, payload_json, created_at, updated_at
            ) VALUES ('move', 'key-1', 'intent', '{}', ?, ?)
            """,
            (NOW, NOW),
        )
        try:
            connection.execute(
                """
                INSERT INTO operations (
                    kind, idempotency_key, state, payload_json, created_at, updated_at
                ) VALUES ('move', 'key-1', 'intent', '{}', ?, ?)
                """,
                (NOW, NOW),
            )
        except sqlite3.IntegrityError:
            pass
        else:  # pragma: no cover - the unique key must reject duplicates
            raise AssertionError("duplicate idempotency keys must be rejected")
    finally:
        connection.close()
