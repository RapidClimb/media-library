"""Tests for virtual collections (schema v14): CRUD, membership, ordering, cascades."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import media_library.collections as collections_module
from media_library.collections import (
    CollectionError,
    CollectionMember,
    CollectionRecord,
    CollectionService,
    CollectionStats,
)
from media_library.database import Database


def _execute(database: Database, sql: str, parameters: tuple = ()) -> None:
    connection = database.connect()
    try:
        connection.execute(sql, parameters)
        connection.commit()
    finally:
        connection.close()


def _scalar(database: Database, sql: str, parameters: tuple = ()) -> object:
    connection = database.connect()
    try:
        row = connection.execute(sql, parameters).fetchone()
        return row[0] if row is not None else None
    finally:
        connection.close()


def _rows(database: Database, sql: str, parameters: tuple = ()) -> list[tuple]:
    connection = database.connect()
    try:
        return [tuple(row) for row in connection.execute(sql, parameters).fetchall()]
    finally:
        connection.close()


def _insert_item(
    database: Database,
    item_id: int,
    *,
    name: str | None = None,
    title: str | None = None,
    category: str = "games",
    kind: str = "folder",
    relative_path: str | None = None,
    is_missing: int = 0,
    favorite: int = 0,
    rating: int = 0,
    size_bytes: int | None = None,
) -> None:
    item_name = name if name is not None else f"Item {item_id}"
    _execute(
        database,
        """
        INSERT INTO library_items (
            id, root_id, relative_path, name, title, category, kind, size_bytes,
            is_missing, indexed_at, favorite, rating
        ) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, '2026-12-17T00:00:00+00:00', ?, ?)
        """,
        (
            item_id,
            relative_path if relative_path is not None else item_name,
            item_name,
            title if title is not None else item_name,
            category,
            kind,
            size_bytes,
            is_missing,
            favorite,
            rating,
        ),
    )


def _library_rows(database: Database) -> list[tuple]:
    return _rows(
        database,
        """
        SELECT id, root_id, relative_path, name, title, category, kind, size_bytes,
               is_missing, indexed_at, favorite, rating, missing_at
        FROM library_items ORDER BY id
        """,
    )


def _insert_playback_session(
    database: Database,
    item_id: int,
    duration_seconds: float,
    started_at: str,
) -> None:
    _execute(
        database,
        """
        INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
        VALUES (?, ?, ?, ?)
        """,
        (item_id, started_at, started_at, float(duration_seconds)),
    )


def _insert_game_session(
    database: Database,
    item_id: int,
    duration_seconds: float,
    started_at: str,
) -> None:
    _execute(
        database,
        """
        INSERT INTO game_sessions (item_id, started_at, ended_at, duration_seconds)
        VALUES (?, ?, ?, ?)
        """,
        (item_id, started_at, started_at, float(duration_seconds)),
    )


def _mark_completed(database: Database, item_id: int, stamp: str) -> None:
    _execute(
        database,
        """
        INSERT INTO playback_completion (item_id, completed_at, updated_at)
        VALUES (?, ?, ?)
        """,
        (item_id, stamp, stamp),
    )


def _collection_items_rows(database: Database) -> list[tuple]:
    return _rows(
        database,
        """
        SELECT collection_id, item_id, added_at, sort_order
        FROM collection_items
        ORDER BY collection_id, sort_order, item_id
        """,
    )


def _assert_empty_stats(stats: CollectionStats) -> None:
    assert isinstance(stats, CollectionStats)
    assert (
        stats.member_count,
        stats.total_size_bytes,
        stats.view_count,
        stats.view_seconds,
        stats.game_count,
        stats.game_seconds,
        stats.completed_count,
    ) == (0, 0, 0, 0.0, 0, 0.0, 0)


@pytest.fixture
def env(tmp_path: Path) -> SimpleNamespace:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 19
    _execute(
        database,
        """
        INSERT INTO library_roots (
            id, category, volume_serial, volume_label, relative_path,
            last_known_path, is_default, created_at
        ) VALUES (1, 'games', 'serial', 'Volume', 'games', 'C:/library/games', 1, 'now')
        """,
    )
    for item_id in range(1, 6):
        _insert_item(database, item_id)
    return SimpleNamespace(database=database, service=CollectionService(database))


# ------------------------------------------------------------------ schema
def test_schema_v14_has_collection_tables_columns_keys_and_indexes(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 19

    with closing(database.connect()) as connection:
        assert Database.schema_version(connection) == 19
        latest = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone()
        assert tuple(latest) == (19, "mixed_collections_and_disk_snapshots")
        v14 = connection.execute("SELECT name FROM schema_migrations WHERE version = 14").fetchone()
        assert v14["name"] == "virtual_collections"
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"collections", "collection_items"} <= tables

        collection_columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(collections)")
        }
        assert list(collection_columns) == [
            "id",
            "name",
            "description",
            "cover_item_id",
            "rating",
            "created_at",
            "updated_at",
        ]
        assert collection_columns["id"]["pk"] == 1
        assert collection_columns["name"]["notnull"] == 1
        assert collection_columns["description"]["notnull"] == 1
        assert collection_columns["description"]["dflt_value"] == "''"
        assert collection_columns["cover_item_id"]["notnull"] == 0
        assert collection_columns["rating"]["notnull"] == 1
        assert collection_columns["rating"]["dflt_value"] == "0"
        assert collection_columns["created_at"]["notnull"] == 1
        assert collection_columns["updated_at"]["notnull"] == 1

        item_columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(collection_items)")
        }
        assert list(item_columns) == ["collection_id", "item_id", "added_at", "sort_order"]
        assert (item_columns["collection_id"]["pk"], item_columns["item_id"]["pk"]) == (1, 2)
        assert item_columns["added_at"]["notnull"] == 1
        assert item_columns["sort_order"]["notnull"] == 1

        collection_fks = {
            row["from"]: row for row in connection.execute("PRAGMA foreign_key_list(collections)")
        }
        assert set(collection_fks) == {"cover_item_id"}
        cover_fk = collection_fks["cover_item_id"]
        assert (cover_fk["table"], cover_fk["to"], cover_fk["on_delete"]) == (
            "library_items",
            "id",
            "SET NULL",
        )
        item_fks = {
            row["from"]: row
            for row in connection.execute("PRAGMA foreign_key_list(collection_items)")
        }
        assert set(item_fks) == {"collection_id", "item_id"}
        assert (
            item_fks["collection_id"]["table"],
            item_fks["collection_id"]["to"],
            item_fks["collection_id"]["on_delete"],
        ) == ("collections", "id", "CASCADE")
        assert (
            item_fks["item_id"]["table"],
            item_fks["item_id"]["to"],
            item_fks["item_id"]["on_delete"],
        ) == ("library_items", "id", "CASCADE")

        item_index = connection.execute(
            "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
            ("idx_collection_items_item",),
        ).fetchone()
        assert item_index is not None
        assert item_index["tbl_name"] == "collection_items"
        item_index_columns = connection.execute(
            "PRAGMA index_info(idx_collection_items_item)"
        ).fetchall()
        assert [row["name"] for row in item_index_columns] == ["item_id"]
        cover_index = connection.execute(
            "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
            ("idx_collections_cover_item",),
        ).fetchone()
        assert cover_index is not None
        assert cover_index["tbl_name"] == "collections"
        cover_index_columns = connection.execute(
            "PRAGMA index_info(idx_collections_cover_item)"
        ).fetchall()
        assert [row["name"] for row in cover_index_columns] == ["cover_item_id"]


def test_repeated_initialize_keeps_collections_and_members(env: SimpleNamespace) -> None:
    created = env.service.create_collection("Favorites", description="keep", rating=4)
    assert env.service.add_items(created.id, [1, 3]) == 2

    for _ in range(2):
        assert env.database.initialize() == 19

    loaded = env.service.get_collection(created.id)
    assert (loaded.name, loaded.description, loaded.rating, loaded.item_count) == (
        "Favorites",
        "keep",
        4,
        2,
    )
    assert [member.item_id for member in env.service.list_members(created.id)] == [1, 3]
    assert _scalar(env.database, "SELECT COUNT(*) FROM schema_migrations") == 19
    assert _scalar(env.database, "SELECT COUNT(*) FROM collection_items") == 2


# ------------------------------------------------------------------ CRUD
def test_create_get_and_list_collections(env: SimpleNamespace) -> None:
    first = env.service.create_collection("  Favorites  ", description="curated", rating=4)
    second = env.service.create_collection("alpha")

    assert isinstance(first, CollectionRecord)
    assert first.id > 0
    assert (first.name, first.description, first.cover_item_id, first.rating) == (
        "Favorites",
        "curated",
        None,
        4,
    )
    assert first.item_count == 0
    assert first.created_at == first.updated_at
    assert first.created_at.endswith("+00:00")
    assert (second.name, second.description, second.cover_item_id, second.rating) == (
        "alpha",
        "",
        None,
        0,
    )
    assert env.service.get_collection(first.id) == first
    assert env.service.get_collection(second.id) == second
    assert [record.id for record in env.service.list_collections()] == [second.id, first.id]


def test_create_validates_name_rating_description_and_cover(env: SimpleNamespace) -> None:
    for bad_name in ("", "   ", "\t\n", None, 7):
        with pytest.raises(CollectionError):
            env.service.create_collection(bad_name)
    for bad_rating in (-1, 6, 1.5, "3", True, False):
        with pytest.raises(CollectionError):
            env.service.create_collection("Valid", rating=bad_rating)
    with pytest.raises(CollectionError):
        env.service.create_collection("Valid", description=None)
    for bad_cover in (999, 0, -1, "1", True):
        with pytest.raises(CollectionError):
            env.service.create_collection("Valid", cover_item_id=bad_cover)
    assert env.service.list_collections() == []
    assert _scalar(env.database, "SELECT COUNT(*) FROM collections") == 0


def test_update_collection_changes_fields_and_bumps_updated_at(
    env: SimpleNamespace, monkeypatch
) -> None:
    stamps = iter(
        [
            "2026-12-17T10:00:00.000001+00:00",
            "2026-12-17T10:00:01.000002+00:00",
            "2026-12-17T10:00:02.000003+00:00",
        ]
    )
    monkeypatch.setattr(collections_module, "_utc_now", lambda: next(stamps))
    created = env.service.create_collection("Original", description="before", rating=1)
    assert (created.created_at, created.updated_at) == (
        "2026-12-17T10:00:00.000001+00:00",
        "2026-12-17T10:00:00.000001+00:00",
    )

    updated = env.service.update_collection(
        created.id, name="  Renamed  ", description="after", cover_item_id=2, rating=5
    )
    assert (updated.name, updated.description, updated.cover_item_id, updated.rating) == (
        "Renamed",
        "after",
        2,
        5,
    )
    assert updated.created_at == created.created_at
    assert updated.updated_at == "2026-12-17T10:00:01.000002+00:00"

    cleared = env.service.update_collection(created.id, cover_item_id=None)
    assert cleared.cover_item_id is None
    assert (cleared.name, cleared.description, cleared.rating) == ("Renamed", "after", 5)
    assert cleared.updated_at == "2026-12-17T10:00:02.000003+00:00"
    assert env.service.get_collection(created.id) == cleared


def test_update_collection_rejects_invalid_values_without_changing_anything(
    env: SimpleNamespace, monkeypatch
) -> None:
    monkeypatch.setattr(collections_module, "_utc_now", lambda: "2026-12-17T11:00:00.000000+00:00")
    created = env.service.create_collection("Original", description="before", rating=2)
    for bad_rating in (-1, 6, 2.5, True):
        with pytest.raises(CollectionError):
            env.service.update_collection(created.id, rating=bad_rating)
    for bad_name in ("   ", 5):
        with pytest.raises(CollectionError):
            env.service.update_collection(created.id, name=bad_name)
    with pytest.raises(CollectionError):
        env.service.update_collection(created.id, description=5)
    with pytest.raises(CollectionError):
        env.service.update_collection(created.id, cover_item_id=999)
    with pytest.raises(CollectionError):
        env.service.update_collection(created.id, cover_item_id="2")
    with pytest.raises(CollectionError):
        env.service.update_collection(999, name="Missing")
    assert env.service.get_collection(created.id) == created


def test_cover_is_an_optional_reference_to_an_existing_item(env: SimpleNamespace) -> None:
    collection = env.service.create_collection("Covered", cover_item_id=2, rating=3)
    assert collection.cover_item_id == 2
    assert collection.item_count == 0
    assert env.service.list_members(collection.id) == []

    changed = env.service.update_collection(collection.id, cover_item_id=4)
    assert changed.cover_item_id == 4
    claimed = env.service.update_collection(collection.id, cover_item_id=3)
    assert claimed.cover_item_id == 3
    renamed = env.service.update_collection(collection.id, name="Renamed")
    assert renamed.cover_item_id == 3
    cleared = env.service.update_collection(collection.id, cover_item_id=None)
    assert cleared.cover_item_id is None
    assert env.service.get_collection(collection.id).cover_item_id is None

    with pytest.raises(CollectionError):
        env.service.update_collection(collection.id, cover_item_id=999)
    assert env.service.get_collection(collection.id).cover_item_id is None


def test_missing_or_invalid_collection_ids_raise_collection_error(env: SimpleNamespace) -> None:
    for collection_id in (999, 0, -1, "1", None, True):
        with pytest.raises(CollectionError):
            env.service.get_collection(collection_id)
        with pytest.raises(CollectionError):
            env.service.update_collection(collection_id, name="Missing")
        with pytest.raises(CollectionError):
            env.service.delete_collection(collection_id)
        with pytest.raises(CollectionError):
            env.service.add_items(collection_id, [1])
        with pytest.raises(CollectionError):
            env.service.remove_items(collection_id, [1])
        with pytest.raises(CollectionError):
            env.service.list_members(collection_id)
        with pytest.raises(CollectionError):
            env.service.get_collection_stats(collection_id)


def test_delete_collection_removes_only_memberships_and_keeps_library_items(
    env: SimpleNamespace,
) -> None:
    items_before = _library_rows(env.database)
    doomed = env.service.create_collection("Doomed", cover_item_id=2, rating=3)
    kept = env.service.create_collection("Kept")
    assert env.service.add_items(doomed.id, [1, 2, 3]) == 3
    assert env.service.add_items(kept.id, [2]) == 1

    assert env.service.delete_collection(doomed.id) is None

    with pytest.raises(CollectionError):
        env.service.get_collection(doomed.id)
    with pytest.raises(CollectionError):
        env.service.list_members(doomed.id)
    with pytest.raises(CollectionError):
        env.service.delete_collection(doomed.id)
    assert [record.id for record in env.service.list_collections()] == [kept.id]
    assert [member.item_id for member in env.service.list_members(kept.id)] == [2]
    assert _rows(env.database, "SELECT item_id FROM collection_items") == [(2,)]
    assert _library_rows(env.database) == items_before


# ------------------------------------------------------------------ membership
def test_an_item_can_belong_to_several_collections(env: SimpleNamespace) -> None:
    first = env.service.create_collection("One")
    second = env.service.create_collection("Two")
    assert env.service.add_items(first.id, [1, 2]) == 2
    assert env.service.add_items(second.id, [2, 3]) == 2

    assert [member.item_id for member in env.service.list_members(first.id)] == [1, 2]
    assert [member.item_id for member in env.service.list_members(second.id)] == [2, 3]
    assert [record.id for record in env.service.list_collections_for_item(2)] == [
        first.id,
        second.id,
    ]
    assert [record.id for record in env.service.list_collections_for_item(1)] == [first.id]
    assert env.service.list_collections_for_item(4) == []
    assert env.service.list_item_collections(2) == env.service.list_collections_for_item(2)
    assert [record.item_count for record in env.service.list_collections_for_item(2)] == [2, 2]
    assert _scalar(env.database, "SELECT COUNT(*) FROM collection_items") == 4


def test_add_items_deduplicates_and_appends_stable_sort_order(
    env: SimpleNamespace, monkeypatch
) -> None:
    stamps = iter(
        [
            "2026-12-17T12:00:00.000001+00:00",
            "2026-12-17T12:00:01.000002+00:00",
            "2026-12-17T12:00:02.000003+00:00",
        ]
    )
    monkeypatch.setattr(collections_module, "_utc_now", lambda: next(stamps))
    collection = env.service.create_collection("Ordered")
    assert env.service.add_items(collection.id, [3, 1, 3]) == 2

    members = env.service.list_members(collection.id)
    assert [member.item_id for member in members] == [3, 1]
    assert [member.sort_order for member in members] == [0, 1]
    assert {member.added_at for member in members} == {"2026-12-17T12:00:01.000002+00:00"}
    assert (
        env.service.get_collection(collection.id).updated_at == "2026-12-17T12:00:01.000002+00:00"
    )

    # Existing members are not re-ordered, re-timestamped, or bumped.
    assert env.service.add_items(collection.id, [1, 3]) == 0
    assert (
        env.service.get_collection(collection.id).updated_at == "2026-12-17T12:00:01.000002+00:00"
    )
    assert [member.item_id for member in env.service.list_members(collection.id)] == [3, 1]

    assert env.service.add_items(collection.id, [2, 2]) == 1
    final = env.service.list_members(collection.id)
    assert [member.item_id for member in final] == [3, 1, 2]
    assert [member.sort_order for member in final] == [0, 1, 2]
    assert final[0].added_at == final[1].added_at == "2026-12-17T12:00:01.000002+00:00"
    assert final[2].added_at == "2026-12-17T12:00:02.000003+00:00"
    assert (
        env.service.get_collection(collection.id).updated_at == "2026-12-17T12:00:02.000003+00:00"
    )


def test_add_items_validates_all_ids_before_changing_memberships(
    env: SimpleNamespace,
) -> None:
    collection = env.service.create_collection("Guard")
    with pytest.raises(CollectionError):
        env.service.add_items(collection.id, [1, 999])
    with pytest.raises(CollectionError):
        env.service.add_items(collection.id, [1, 0])
    with pytest.raises(CollectionError):
        env.service.add_items(collection.id, [1, "2"])
    with pytest.raises(CollectionError):
        env.service.add_items(collection.id, [1, True])
    with pytest.raises(CollectionError):
        env.service.add_items(collection.id, None)
    with pytest.raises(CollectionError):
        env.service.add_items(collection.id, "12")
    assert env.service.list_members(collection.id) == []
    assert env.service.get_collection(collection.id).item_count == 0
    assert env.service.add_items(collection.id, []) == 0
    assert env.service.list_members(collection.id) == []
    assert env.service.add_items(collection.id, [1, 2]) == 2


def test_list_members_exposes_item_fields_for_the_ui(env: SimpleNamespace) -> None:
    database = env.database
    _execute(
        database,
        """
        UPDATE library_items
        SET title = 'Pretty Title', category = 'anime', kind = 'video',
            relative_path = 'Show/Episode 1.mkv', is_missing = 1, favorite = 1,
            rating = 3, size_bytes = 1234
        WHERE id = 2
        """,
    )
    _execute(
        database,
        """
        INSERT INTO item_metadata_fields (item_id, field, origin, value, updated_at)
        VALUES (2, 'title', 'provider', 'Provider Title', 'now'),
               (2, 'title', 'manual', 'Manual Title', 'now'),
               (3, 'title', 'provider', 'Provider Only', 'now')
        """,
    )
    collection = env.service.create_collection("Showcase")
    assert env.service.add_items(collection.id, [4, 2, 3]) == 3
    updated_collection = env.service.get_collection(collection.id)

    members = env.service.list_members(collection.id)
    assert [member.item_id for member in members] == [4, 2, 3]
    assert [member.sort_order for member in members] == [0, 1, 2]
    assert all(isinstance(member, CollectionMember) for member in members)
    assert all(member.added_at == updated_collection.updated_at for member in members)

    plain = members[0]
    assert (plain.name, plain.title, plain.relative_path, plain.category, plain.kind) == (
        "Item 4",
        "Item 4",
        "Item 4",
        "games",
        "folder",
    )
    assert plain.display_title is None
    assert plain.effective_title == "Item 4"
    assert (plain.is_missing, plain.is_favorite, plain.rating, plain.size_bytes) == (
        False,
        False,
        0,
        None,
    )
    assert plain.root_id == 1
    assert plain.indexed_at == "2026-12-17T00:00:00+00:00"

    manual = members[1]
    assert (manual.name, manual.title) == ("Item 2", "Pretty Title")
    assert (manual.category, manual.kind, manual.relative_path) == (
        "anime",
        "video",
        "Show/Episode 1.mkv",
    )
    assert manual.display_title == "Manual Title"
    assert manual.effective_title == "Manual Title"
    assert manual.is_missing is True
    assert manual.is_favorite is True
    assert (manual.rating, manual.size_bytes) == (3, 1234)

    provider_only = members[2]
    assert provider_only.display_title == "Provider Only"
    assert provider_only.effective_title == "Provider Only"


def test_list_members_orders_by_sort_order_then_added_at(env: SimpleNamespace) -> None:
    collection = env.service.create_collection("Ties")
    assert env.service.add_items(collection.id, [1, 2, 3]) == 3
    _execute(
        env.database,
        """
        UPDATE collection_items SET sort_order = 7, added_at = '2026-01-02T00:00:00+00:00'
        WHERE collection_id = ? AND item_id IN (1, 2)
        """,
        (collection.id,),
    )
    _execute(
        env.database,
        """
        UPDATE collection_items SET sort_order = 7, added_at = '2026-01-01T00:00:00+00:00'
        WHERE collection_id = ? AND item_id = 3
        """,
        (collection.id,),
    )
    assert [member.item_id for member in env.service.list_members(collection.id)] == [3, 1, 2]


def test_remove_items_updates_memberships_and_reappending_goes_to_the_end(
    env: SimpleNamespace, monkeypatch
) -> None:
    stamps = iter(
        [
            "2026-12-17T13:00:00.000001+00:00",
            "2026-12-17T13:00:01.000002+00:00",
            "2026-12-17T13:00:02.000003+00:00",
            "2026-12-17T13:00:03.000004+00:00",
        ]
    )
    monkeypatch.setattr(collections_module, "_utc_now", lambda: next(stamps))
    collection = env.service.create_collection("Mixed")
    assert env.service.add_items(collection.id, [1, 2, 3, 2]) == 3
    assert [member.sort_order for member in env.service.list_members(collection.id)] == [0, 1, 2]

    assert env.service.remove_items(collection.id, [2, 2]) == 1
    remaining = env.service.list_members(collection.id)
    assert [member.item_id for member in remaining] == [1, 3]
    assert [member.sort_order for member in remaining] == [0, 2]
    after_remove = env.service.get_collection(collection.id)
    assert after_remove.item_count == 2
    assert after_remove.updated_at == "2026-12-17T13:00:02.000003+00:00"

    # Item 2 exists but is no longer a member: removing it again is a no-op.
    assert env.service.remove_items(collection.id, [2]) == 0
    assert (
        env.service.get_collection(collection.id).updated_at == "2026-12-17T13:00:02.000003+00:00"
    )
    with pytest.raises(CollectionError):
        env.service.remove_items(collection.id, [1, 999])
    with pytest.raises(CollectionError):
        env.service.remove_items(collection.id, [1, "3"])
    with pytest.raises(CollectionError):
        env.service.remove_items(collection.id, None)
    assert env.service.remove_items(collection.id, []) == 0
    assert [member.item_id for member in env.service.list_members(collection.id)] == [1, 3]

    assert env.service.add_items(collection.id, [2]) == 1
    final = env.service.list_members(collection.id)
    assert [member.item_id for member in final] == [1, 3, 2]
    assert [member.sort_order for member in final] == [0, 2, 3]
    assert final[2].added_at == "2026-12-17T13:00:03.000004+00:00"
    assert (
        env.service.get_collection(collection.id).updated_at == "2026-12-17T13:00:03.000004+00:00"
    )


def test_deleting_a_library_item_cascades_memberships_and_clears_cover(
    env: SimpleNamespace,
) -> None:
    covered = env.service.create_collection("Covered", cover_item_id=1, rating=4)
    other = env.service.create_collection("Other")
    cover_only = env.service.create_collection("CoverOnly", cover_item_id=5)
    assert env.service.add_items(covered.id, [1, 2, 3]) == 3
    assert env.service.add_items(other.id, [1, 4]) == 2

    _execute(env.database, "DELETE FROM library_items WHERE id = 1")
    _execute(env.database, "DELETE FROM library_items WHERE id = 5")

    after_covered = env.service.get_collection(covered.id)
    assert after_covered.cover_item_id is None
    assert (after_covered.name, after_covered.rating, after_covered.item_count) == (
        "Covered",
        4,
        2,
    )
    assert [member.item_id for member in env.service.list_members(covered.id)] == [2, 3]
    assert [member.item_id for member in env.service.list_members(other.id)] == [4]
    assert env.service.get_collection(cover_only.id).cover_item_id is None
    assert [member.item_id for member in env.service.list_members(cover_only.id)] == []
    assert _rows(env.database, "SELECT item_id FROM collection_items ORDER BY item_id") == [
        (2,),
        (3,),
        (4,),
    ]
    assert _scalar(env.database, "SELECT COUNT(*) FROM library_items") == 3
    assert _scalar(env.database, "SELECT COUNT(*) FROM collections") == 3
    with pytest.raises(CollectionError):
        env.service.list_collections_for_item(1)
    assert _rows(env.database, "PRAGMA foreign_key_check") == []


def test_list_collections_for_item_reports_counts_and_rejects_unknown_items(
    env: SimpleNamespace,
) -> None:
    alpha = env.service.create_collection("Alpha")
    beta = env.service.create_collection("Beta")
    env.service.create_collection("Gamma")
    assert env.service.add_items(alpha.id, [1, 2, 3]) == 3
    assert env.service.add_items(beta.id, [2, 5]) == 2

    assert [(record.name, record.item_count) for record in env.service.list_collections()] == [
        ("Alpha", 3),
        ("Beta", 2),
        ("Gamma", 0),
    ]
    assert env.service.get_collection(alpha.id).item_count == 3
    listed = env.service.list_collections_for_item(2)
    assert [(record.name, record.item_count) for record in listed] == [
        ("Alpha", 3),
        ("Beta", 2),
    ]
    assert [record.name for record in env.service.list_collections_for_item(5)] == ["Beta"]
    assert env.service.list_collections_for_item(4) == []
    for bad_item in (999, 0, -1, "2", None, True):
        with pytest.raises(CollectionError):
            env.service.list_collections_for_item(bad_item)


# ------------------------------------------------------------------ statistics
def test_collection_stats_aggregate_members_and_keep_collections_independent(
    env: SimpleNamespace,
) -> None:
    database = env.database
    for item_id, size_bytes in ((1, 100), (2, 200), (4, 400), (5, 50)):
        _execute(
            database,
            "UPDATE library_items SET size_bytes = ? WHERE id = ?",
            (size_bytes, item_id),
        )
    series = env.service.create_collection("Series")
    shared = env.service.create_collection("Shared")
    empty = env.service.create_collection("Empty")
    assert env.service.add_items(series.id, [1, 2, 3]) == 3
    assert env.service.add_items(shared.id, [2, 4]) == 2

    # Item 1: two playback sessions and one game session.
    _insert_playback_session(database, 1, 61.5, "2026-12-10T10:00:00+00:00")
    _insert_playback_session(database, 1, 58.5, "2026-12-12T09:00:00+00:00")
    _insert_game_session(database, 1, 300.0, "2026-12-12T20:00:00+00:00")
    # Item 2 belongs to both collections: its records count in each.
    _insert_playback_session(database, 2, 200.25, "2026-12-11T08:00:00+00:00")
    # Item 3 has only a game session (and no known size).
    _insert_game_session(database, 3, 45.5, "2026-12-09T20:00:00+00:00")
    # Items 4 and 5 are not members of the Series collection.
    _insert_playback_session(database, 4, 999.0, "2026-12-13T08:00:00+00:00")
    _insert_game_session(database, 4, 500.0, "2026-12-15T20:00:00+00:00")
    _insert_playback_session(database, 5, 50.0, "2026-12-14T08:00:00+00:00")
    for item_id, stamp in (
        (1, "2026-12-12T10:00:00+00:00"),
        (2, "2026-12-12T11:00:00+00:00"),
        (4, "2026-12-13T12:00:00+00:00"),
        (5, "2026-12-16T12:00:00+00:00"),
    ):
        _mark_completed(database, item_id, stamp)

    library_before = _library_rows(database)
    members_before = _collection_items_rows(database)
    updated_before = [(record.id, record.updated_at) for record in env.service.list_collections()]

    series_stats = env.service.get_collection_stats(series.id)
    assert isinstance(series_stats, CollectionStats)
    assert series_stats.member_count == 3
    assert series_stats.total_size_bytes == 300  # NULL size of item 3 contributes 0
    assert series_stats.view_count == 3  # item 1 x2 + item 2 x1
    assert series_stats.view_seconds == pytest.approx(320.25)
    assert series_stats.game_count == 2  # items 1 and 3
    assert series_stats.game_seconds == pytest.approx(345.5)
    assert series_stats.completed_count == 2  # items 1 and 2
    assert series_stats.last_activity == "2026-12-12T20:00:00+00:00"
    assert series_stats.last_activity_at == series_stats.last_activity

    shared_stats = env.service.get_collection_stats(shared.id)
    assert shared_stats.member_count == 2
    assert shared_stats.total_size_bytes == 600
    assert shared_stats.view_count == 2  # item 2 + item 4, never item 1/3
    assert shared_stats.view_seconds == pytest.approx(1199.25)
    assert shared_stats.game_count == 1
    assert shared_stats.game_seconds == pytest.approx(500.0)
    assert shared_stats.completed_count == 2  # items 2 and 4
    assert shared_stats.last_activity == "2026-12-15T20:00:00+00:00"

    empty_stats = env.service.get_collection_stats(empty.id)
    _assert_empty_stats(empty_stats)
    assert empty_stats.last_activity is None

    # Statistics are read-only: library rows, memberships and their order are unchanged.
    assert _library_rows(database) == library_before
    assert _collection_items_rows(database) == members_before
    assert [
        (record.id, record.updated_at) for record in env.service.list_collections()
    ] == updated_before
    assert [member.item_id for member in env.service.list_members(series.id)] == [1, 2, 3]
    assert [member.item_id for member in env.service.list_members(shared.id)] == [2, 4]
    assert [member.sort_order for member in env.service.list_members(series.id)] == [0, 1, 2]
    assert env.service.list_members(empty.id) == []


def test_collection_stats_are_zero_without_member_records(env: SimpleNamespace) -> None:
    database = env.database
    _execute(database, "UPDATE library_items SET size_bytes = 10 WHERE id = 1")
    quiet = env.service.create_collection("Quiet")
    assert env.service.add_items(quiet.id, [1, 2]) == 2
    # Records exist only for item 5, which is not a member of this collection.
    _insert_playback_session(database, 5, 100.0, "2026-12-17T08:00:00+00:00")
    _insert_game_session(database, 5, 200.0, "2026-12-17T09:00:00+00:00")
    _mark_completed(database, 5, "2026-12-17T10:00:00+00:00")

    stats = env.service.get_collection_stats(quiet.id)
    assert stats.member_count == 2
    assert stats.total_size_bytes == 10  # NULL size of item 2 contributes 0
    assert stats.view_count == 0
    assert stats.view_seconds == 0.0
    assert stats.game_count == 0
    assert stats.game_seconds == 0.0
    assert stats.completed_count == 0
    assert stats.last_activity is None

    # An empty collection is all zeros even while other collections have records.
    empty = env.service.create_collection("Empty", cover_item_id=5)
    empty_stats = env.service.get_collection_stats(empty.id)
    _assert_empty_stats(empty_stats)
    assert empty_stats.last_activity is None

    # Removing members takes their records out of the aggregate immediately.
    assert env.service.remove_items(quiet.id, [1]) == 1
    stats_after = env.service.get_collection_stats(quiet.id)
    assert stats_after.member_count == 1
    assert stats_after.total_size_bytes == 0
    assert stats_after.view_count == 0
    assert stats_after.last_activity is None


def test_collection_stats_completed_count_and_last_activity_track_membership(
    env: SimpleNamespace,
) -> None:
    database = env.database
    collection = env.service.create_collection("Completion")
    assert env.service.add_items(collection.id, [1, 2, 3]) == 3
    _insert_playback_session(database, 1, 10.0, "2026-12-01T00:00:00+00:00")
    _insert_playback_session(database, 1, 20.0, "2026-12-02T00:00:00+00:00")
    _insert_playback_session(database, 1, 30.0, "2026-12-03T00:00:00+00:00")
    _insert_game_session(database, 2, 40.0, "2026-12-04T00:00:00+00:00")
    # One completion row each for items 1 and 2; item 4 is not a member.
    _mark_completed(database, 1, "2026-12-05T00:00:00+00:00")
    _mark_completed(database, 2, "2026-12-06T00:00:00+00:00")
    _mark_completed(database, 4, "2026-12-31T00:00:00+00:00")

    stats = env.service.get_collection_stats(collection.id)
    assert stats.completed_count == 2
    assert stats.view_count == 3
    assert stats.view_seconds == pytest.approx(60.0)
    assert stats.game_count == 1
    assert stats.game_seconds == pytest.approx(40.0)
    # Newest activity among members: completion of item 2, not the non-member item 4.
    assert stats.last_activity == "2026-12-06T00:00:00+00:00"

    # Completion without sessions still counts once, and drives last_activity.
    assert env.service.remove_items(collection.id, [1, 3]) == 2
    only_completion = env.service.get_collection_stats(collection.id)
    assert only_completion.member_count == 1
    assert only_completion.completed_count == 1
    assert only_completion.view_count == 0
    assert only_completion.view_seconds == 0.0
    assert only_completion.game_count == 1  # item 2 game session remains
    assert only_completion.last_activity == "2026-12-06T00:00:00+00:00"

    _execute(database, "DELETE FROM playback_completion WHERE item_id = 2")
    cleared = env.service.get_collection_stats(collection.id)
    assert cleared.completed_count == 0
    assert cleared.last_activity == "2026-12-04T00:00:00+00:00"

    _execute(database, "DELETE FROM game_sessions WHERE item_id = 2")
    nothing = env.service.get_collection_stats(collection.id)
    assert (nothing.view_count, nothing.game_count, nothing.completed_count) == (0, 0, 0)
    assert nothing.last_activity is None


def test_deleting_a_collection_removes_it_from_stats_but_not_other_collections(
    env: SimpleNamespace,
) -> None:
    database = env.database
    first = env.service.create_collection("First")
    second = env.service.create_collection("Second")
    env.service.add_items(first.id, [1, 2])
    env.service.add_items(second.id, [2])
    _insert_playback_session(database, 2, 75.0, "2026-12-17T12:00:00+00:00")
    library_before = _library_rows(database)

    assert env.service.get_collection_stats(first.id).view_seconds == pytest.approx(75.0)
    env.service.delete_collection(first.id)
    with pytest.raises(CollectionError):
        env.service.get_collection_stats(first.id)
    remaining = env.service.get_collection_stats(second.id)
    assert remaining.member_count == 1
    assert remaining.view_count == 1
    assert remaining.view_seconds == pytest.approx(75.0)
    # The session of the deleted collection's other member was never part of Second.
    assert _library_rows(database) == library_before
