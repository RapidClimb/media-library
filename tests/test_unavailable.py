"""Tests for the N-14 unavailable buffer (root states, snapshot, recovery).

Covers: offline -> recovery full flow with controllable root/volume mocks,
startup-offline must not report catalog items as missing/deleted, collection
statistics excluding and restoring unavailable members, in-flight moves,
read-only guarantees, and metadata/history preservation.
"""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.collections import CollectionError, CollectionService
from media_library.database import Database
from media_library.library import LibraryService
from media_library.library.models import (
    ROOT_STATE_ONLINE,
    ROOT_STATE_PATH_MISSING,
    ROOT_STATE_VOLUME_OFFLINE,
)
from media_library.moving import MoveError, MoveService
from media_library.paths import AppPaths
from media_library.unavailable import (
    REASON_ITEM_MISSING,
    REASON_MOVING,
    REASON_ROOT_MISSING,
    REASON_VOLUME_OFFLINE,
    UNAVAILABLE_REASONS,
    UnavailableCounts,
    UnavailableService,
)

STAMP = "2026-12-01T00:00:00+00:00"


def _write(path: Path, data: bytes = b"data") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    drive_a = tmp_path / "drive_a"
    drive_b = tmp_path / "drive_b"
    drive_a.mkdir()
    drive_b.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 25
    resolver = resolver_class({"VOL1": drive_a, "VOL2": drive_b})
    library = LibraryService(database, paths, resolver)
    collections = CollectionService(database)
    mover = MoveService(database, paths.inbox_dir)
    unavailable = UnavailableService(database, library, mover)
    return SimpleNamespace(
        tmp_path=tmp_path,
        paths=paths,
        home=tmp_path / "home",
        database=database,
        resolver=resolver,
        library=library,
        collections=collections,
        mover=mover,
        unavailable=unavailable,
        drive_a=drive_a,
        drive_b=drive_b,
    )


def _scan(env: SimpleNamespace):
    return env.library.scan()


def _items(env: SimpleNamespace, category: str | None = None):
    return env.library.list_items(category, include_mixed_hidden=True)


def _item_rows(database: Database) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute("SELECT * FROM library_items ORDER BY id").fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _count(database: Database, table: str) -> int:
    connection = database.connect()
    try:
        row = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return int(row[0]) if row is not None else 0
    finally:
        connection.close()


def _insert_tag(database: Database, item_id: int, name: str) -> int:
    connection = database.connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO tags (name, name_key, kind, color, created_at, updated_at)
            VALUES (?, ?, 'items', '#888888', ?, ?)
            """,
            (name, name.casefold(), STAMP, STAMP),
        )
        tag_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO item_tags (item_id, tag_id, origin, created_at) "
            "VALUES (?, ?, 'manual', ?)",
            (item_id, tag_id, STAMP),
        )
        connection.commit()
        return tag_id
    finally:
        connection.close()


def _insert_playback(database: Database, item_id: int, seconds: float) -> None:
    connection = database.connect()
    try:
        connection.execute(
            """
            INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
            VALUES (?, ?, ?, ?)
            """,
            (item_id, STAMP, STAMP, float(seconds)),
        )
        connection.commit()
    finally:
        connection.close()


def _build_two_root_library(env: SimpleNamespace) -> SimpleNamespace:
    """games on VOL1 (one item) and anime on VOL2 (one item), both scanned."""
    _write(env.drive_a / "Games" / "Alpha" / "readme.txt")
    _write(env.drive_b / "Anime" / "Beta" / "readme.txt")
    games_root = env.library.add_root("games", env.drive_a / "Games")
    anime_root = env.library.add_root("anime", env.drive_b / "Anime")
    report = _scan(env)
    assert report.error_count == 0
    games_item = _items(env, "games")[0]
    anime_item = _items(env, "anime")[0]
    return SimpleNamespace(
        games_root=games_root,
        anime_root=anime_root,
        games_item=games_item,
        anime_item=anime_item,
    )


# ------------------------------------------------------------------ root states
def test_root_state_distinguishes_volume_offline_and_path_missing(tmp_path, resolver_class) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    assert built.games_root.state == ROOT_STATE_ONLINE
    assert built.games_root.volume_mounted is True

    # Volume unplugged: the root record is still resolved against the volume table.
    env.resolver.remove("VOL1")
    offline = {root.id: root for root in env.library.list_roots()}[built.games_root.id]
    assert offline.online is False
    assert offline.volume_mounted is False
    assert offline.state == ROOT_STATE_VOLUME_OFFLINE
    assert offline.volume_label == "Fake VOL1"
    assert offline.volume_serial == "VOL1"

    # Volume mounted again under a different drive letter, folder still missing.
    shifted = tmp_path / "shifted"
    shifted.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (env.drive_a / "Games").rename(elsewhere / "Games")
    env.resolver.register("VOL1", shifted)
    path_missing = {root.id: root for root in env.library.list_roots()}[built.games_root.id]
    assert path_missing.online is False
    assert path_missing.volume_mounted is True
    assert path_missing.state == ROOT_STATE_PATH_MISSING

    # Folder back (even on the new mount point) -> online, with no rescan needed to know.
    (elsewhere / "Games").rename(shifted / "Games")
    back = {root.id: root for root in env.library.list_roots()}[built.games_root.id]
    assert back.state == ROOT_STATE_ONLINE
    assert back.resolved_root is not None
    assert back.resolved_root.parent == shifted.resolve()


# ------------------------------------------------------------------ snapshot groups
def test_snapshot_groups_offline_missing_and_keeps_metadata(tmp_path, resolver_class) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    games_id = built.games_item.id
    anime_id = built.anime_item.id

    env.library.set_rating(games_id, 4)
    env.library.set_favorite(games_id, True)
    _insert_tag(env.database, games_id, "RPG")
    _insert_tag(env.database, games_id, "长篇")
    collection = env.collections.create_collection("周末清单")
    env.collections.add_items(collection.id, [games_id, anime_id])

    # One item goes missing on an online root; then the other root's volume disappears.
    shutil.rmtree(env.drive_b / "Anime" / "Beta")
    _scan(env)
    env.resolver.remove("VOL1")

    snapshot = env.unavailable.snapshot()
    assert snapshot.is_empty is False
    assert snapshot.total == 2
    assert snapshot.counts == {
        REASON_VOLUME_OFFLINE: 1,
        REASON_ROOT_MISSING: 0,
        REASON_ITEM_MISSING: 1,
        REASON_MOVING: 0,
    }
    assert [reason for reason in UNAVAILABLE_REASONS] == [
        REASON_VOLUME_OFFLINE,
        REASON_ROOT_MISSING,
        REASON_ITEM_MISSING,
        REASON_MOVING,
    ]

    # Groups stay in display order regardless of category order.
    assert [entry.reason for entry in snapshot.entries] == [
        REASON_VOLUME_OFFLINE,
        REASON_ITEM_MISSING,
    ]
    offline_entry, missing_entry = snapshot.entries
    assert offline_entry.item_id == games_id
    assert offline_entry.root_id == built.games_root.id
    assert offline_entry.category == "games"
    assert offline_entry.display_title == "Alpha"
    assert offline_entry.full_path == str(env.drive_a.resolve() / "Games" / "Alpha")
    assert offline_entry.root_path == str(env.drive_a.resolve() / "Games")
    assert offline_entry.volume_label == "Fake VOL1"
    assert offline_entry.volume_serial == "VOL1"
    assert offline_entry.last_seen_at
    assert offline_entry.rating == 4
    assert offline_entry.tags == ("RPG", "长篇")
    assert offline_entry.collections == ("周末清单",)

    assert missing_entry.item_id == anime_id
    assert missing_entry.root_id == built.anime_root.id
    assert missing_entry.category == "anime"
    assert missing_entry.volume_serial == "VOL2"
    assert missing_entry.last_seen_at
    assert missing_entry.tags == ()
    assert missing_entry.collections == ("周末清单",)

    # Root section carries the root / volume identity for the offline root only.
    assert [root.root_id for root in snapshot.roots] == [built.games_root.id]
    root_info = snapshot.roots[0]
    assert root_info.state == REASON_VOLUME_OFFLINE
    assert root_info.volume_label == "Fake VOL1"
    assert root_info.item_count == 1
    assert root_info.last_seen_at
    assert snapshot.roots_for(REASON_VOLUME_OFFLINE) == (root_info,)
    assert snapshot.roots_for(REASON_ROOT_MISSING) == ()
    assert snapshot.root_by_id(built.games_root.id) == root_info

    counts = env.unavailable.counts()
    assert counts == UnavailableCounts(
        volume_offline_items=1,
        path_missing_items=0,
        missing_items=1,
        moving_items=0,
    )
    assert counts.total == 2


def test_offline_root_without_items_still_reports_root(tmp_path, resolver_class) -> None:
    env = _env(tmp_path, resolver_class)
    (env.drive_a / "Empty").mkdir()
    root = env.library.add_root("videos", env.drive_a / "Empty")
    _scan(env)
    env.resolver.remove("VOL1")

    snapshot = env.unavailable.snapshot()
    assert snapshot.entries == ()
    assert snapshot.total == 0
    assert snapshot.is_empty is False
    assert snapshot.roots == (snapshot.roots[0],)
    assert snapshot.roots[0].root_id == root.id
    assert snapshot.roots[0].item_count == 0
    assert snapshot.roots[0].state == REASON_VOLUME_OFFLINE
    assert env.unavailable.counts().total == 0


def test_path_missing_root_lists_its_items_as_root_missing(tmp_path, resolver_class) -> None:
    env = _env(tmp_path, resolver_class)
    _write(env.drive_a / "Games" / "Alpha" / "readme.txt")
    root = env.library.add_root("games", env.drive_a / "Games")
    _scan(env)
    (env.drive_a / "Games").rename(env.drive_a / "Games-renamed")

    snapshot = env.unavailable.snapshot()
    assert snapshot.counts[REASON_ROOT_MISSING] == 1
    assert snapshot.roots_for(REASON_ROOT_MISSING)[0].root_id == root.id
    assert snapshot.roots_for(REASON_ROOT_MISSING)[0].known_path == str(
        env.drive_a.resolve() / "Games"
    )
    entry = snapshot.entries[0]
    assert entry.reason == REASON_ROOT_MISSING
    assert entry.root_id == root.id
    assert entry.volume_label == "Fake VOL1"
    counts = env.unavailable.counts()
    assert counts.path_missing_items == 1
    assert counts.volume_offline_items == 0


# ------------------------------------------------------------------ recovery full flow
def test_volume_offline_then_recovery_preserves_data_and_collections(
    tmp_path, resolver_class
) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    games_id = built.games_item.id
    anime_id = built.anime_item.id

    env.library.set_rating(games_id, 5)
    env.library.set_favorite(games_id, True)
    _insert_tag(env.database, games_id, "RPG")
    _insert_playback(env.database, games_id, 125.0)
    collection = env.collections.create_collection("清单", cover_item_id=games_id)
    env.collections.add_items(collection.id, [games_id, anime_id])

    before_stats = env.library.catalog_stats()
    before_items = _item_rows(env.database)
    before_members = [
        (m.item_id, m.sort_order) for m in env.collections.list_members(collection.id)
    ]
    before_collection_stats = env.collections.get_collection_stats(collection.id)
    assert before_collection_stats.member_count == 2
    assert before_collection_stats.unavailable_count == 0
    assert before_collection_stats.view_count == 1
    assert before_collection_stats.view_seconds == 125.0

    # --- offline: volume removed, scan runs (startup-like) ---
    env.resolver.remove("VOL1")
    report = _scan(env)
    assert report.offline_count == 1
    assert report.error_count == 0
    after_items = {row["id"]: row for row in _item_rows(env.database)}
    # Offline scan touched nothing: same row, not marked missing.
    assert after_items[games_id] == next(r for r in before_items if r["id"] == games_id)
    assert after_items[games_id]["is_missing"] == 0
    assert after_items[games_id]["missing_at"] is None

    stats = env.library.catalog_stats()
    assert stats.total == before_stats.total
    assert stats.offline == 1
    assert stats.missing == 0
    assert stats.available == before_stats.available - 1
    assert stats.favorites == before_stats.favorites
    assert [item.id for item in env.library.list_items("games", availability="available")] == []
    assert [item.id for item in env.library.list_items("games", availability="offline")] == [
        games_id
    ]
    assert [item.id for item in env.library.list_items("games", availability="missing")] == []

    offline_root_ids = [root.id for root in env.library.list_roots() if not root.online]
    assert offline_root_ids == [built.games_root.id]
    partial_stats = env.collections.get_collection_stats(
        collection.id, offline_root_ids=offline_root_ids
    )
    assert partial_stats.member_count == 1
    assert partial_stats.unavailable_count == 1
    assert partial_stats.total_size_bytes == before_collection_stats.total_size_bytes - (
        built.games_item.size_bytes or 0
    )
    # Playback history of the unavailable member is excluded from the aggregate.
    assert partial_stats.view_count == 0
    assert partial_stats.view_seconds == 0.0
    # Membership itself is untouched and the item stays in the collection list.
    assert [(m.item_id, m.sort_order) for m in env.collections.list_members(collection.id)] == (
        before_members
    )
    assert env.collections.get_collection(collection.id).cover_item_id == games_id

    # Snapshot exposes the item with its metadata and both actions' targets.
    snapshot = env.unavailable.snapshot()
    entry = snapshot.entries[0]
    assert entry.reason == REASON_VOLUME_OFFLINE
    assert entry.item_id == games_id
    assert entry.rating == 5
    assert entry.tags == ("RPG",)
    assert entry.collections == ("清单",)
    assert snapshot.roots[0].root_id == built.games_root.id

    # --- recovery: volume back at another drive letter, rescan ---
    new_mount = tmp_path / "drive_c"
    new_mount.mkdir()
    (env.drive_a / "Games").rename(new_mount / "Games")
    env.resolver.register("VOL1", new_mount)
    assert env.unavailable.recovered_root_ids({built.games_root.id: ROOT_STATE_VOLUME_OFFLINE}) == (
        built.games_root.id,
    )
    report = _scan(env)
    assert report.offline_count == 0
    assert report.error_count == 0

    recovered_stats = env.library.catalog_stats()
    assert recovered_stats.available == before_stats.available
    assert recovered_stats.offline == 0
    assert recovered_stats.total == before_stats.total
    assert recovered_stats.missing == before_stats.missing
    assert recovered_stats.favorites == before_stats.favorites
    assert recovered_stats.size_bytes == before_stats.size_bytes
    assert env.unavailable.snapshot().entries == ()
    assert env.unavailable.counts().total == 0

    restored = {row["id"]: row for row in _item_rows(env.database)}[games_id]
    assert restored["is_missing"] == 0
    assert restored["missing_at"] is None
    assert restored["rating"] == 5
    assert restored["favorite"] == 1
    assert restored["id"] == games_id
    assert restored["indexed_at"]

    full_stats = env.collections.get_collection_stats(
        collection.id,
        offline_root_ids=[root.id for root in env.library.list_roots() if not root.online],
    )
    assert full_stats.member_count == 2
    assert full_stats.unavailable_count == 0
    assert full_stats.total_size_bytes == before_collection_stats.total_size_bytes
    assert full_stats.view_count == 1
    assert full_stats.view_seconds == 125.0
    assert [(m.item_id, m.sort_order) for m in env.collections.list_members(collection.id)] == (
        before_members
    )
    # Tag link and playback history rows survived the whole cycle.
    assert _count(env.database, "item_tags") == 1
    assert _count(env.database, "playback_sessions") == 1
    assert _count(env.database, "collection_items") == 2


# ------------------------------------------------------------------ startup offline
def test_startup_with_volume_offline_does_not_report_items_as_deleted(
    tmp_path, resolver_class
) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    games_id = built.games_item.id
    env.library.set_rating(games_id, 3)
    collection = env.collections.create_collection("清单")
    env.collections.add_items(collection.id, [games_id])

    # Simulate an app restart while VOL1 is unplugged: new resolver table lacks it.
    restarted_resolver = resolver_class({"VOL2": env.drive_b})
    restarted = LibraryService(env.database, env.paths, restarted_resolver)
    restarted_collections = CollectionService(env.database)
    restarted_unavailable = UnavailableService(env.database, restarted)
    report = restarted.scan()
    assert report.offline_count == 1
    assert report.error_count == 0

    row = next(item for item in _item_rows(env.database) if item["id"] == games_id)
    assert row["is_missing"] == 0
    assert row["missing_at"] is None
    stats = restarted.catalog_stats()
    assert stats.total == 2
    assert stats.missing == 0
    assert stats.offline == 1
    assert stats.available == 1
    assert [item.id for item in restarted.list_items("games", availability="missing")] == []
    assert [item.id for item in restarted.list_items("games", availability="offline")] == [games_id]
    assert (
        restarted_collections.get_collection_stats(
            collection.id, offline_root_ids=[built.games_root.id]
        ).unavailable_count
        == 1
    )
    snapshot = restarted_unavailable.snapshot()
    assert [(entry.reason, entry.item_id) for entry in snapshot.entries] == [
        (REASON_VOLUME_OFFLINE, games_id)
    ]
    assert snapshot.roots[0].state == REASON_VOLUME_OFFLINE

    # Plugging the volume back and scanning restores the item, not a duplicate.
    restarted_resolver.register("VOL1", env.drive_a)
    report = restarted.scan()
    assert report.offline_count == 0
    assert report.error_count == 0
    rows = [item for item in _item_rows(env.database) if item["category"] == "games"]
    assert len(rows) == 1
    assert rows[0]["id"] == games_id
    assert rows[0]["rating"] == 3
    assert len(restarted.list_items("games", availability="available")) == 1
    assert restarted_unavailable.snapshot().entries == ()


def test_snapshot_and_collection_stats_do_not_report_missing_at_startup_when_online(
    tmp_path, resolver_class
) -> None:
    """A healthy startup scan keeps everything available (control case)."""
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    restarted = LibraryService(
        env.database, env.paths, resolver_class({"VOL1": env.drive_a, "VOL2": env.drive_b})
    )
    _scan_report = restarted.scan()
    assert _scan_report.offline_count == 0
    assert UnavailableService(env.database, restarted).snapshot().is_empty is True
    assert restarted.list_items("games", availability="missing") == []
    assert built.anime_item.id in {item.id for item in restarted.list_items("anime")}


# ------------------------------------------------------------------ missing items
def test_missing_item_returns_to_collection_stats_after_file_restored(
    tmp_path, resolver_class
) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    anime_id = built.anime_item.id
    collection = env.collections.create_collection("清单")
    env.collections.add_items(collection.id, [anime_id])

    data = (env.drive_b / "Anime" / "Beta" / "readme.txt").read_bytes()
    shutil.rmtree(env.drive_b / "Anime" / "Beta")
    _scan(env)

    missing_stats = env.collections.get_collection_stats(collection.id)
    assert missing_stats.member_count == 0
    assert missing_stats.unavailable_count == 1
    assert missing_stats.total_size_bytes == 0
    snapshot = env.unavailable.snapshot()
    assert [(entry.reason, entry.item_id) for entry in snapshot.entries] == [
        (REASON_ITEM_MISSING, anime_id)
    ]
    # A missing item keeps its row, tags/rating/collection memberships and history.
    assert env.unavailable.counts().missing_items == 1
    assert env.library.catalog_stats().missing == 1

    _write(env.drive_b / "Anime" / "Beta" / "readme.txt", data)
    _scan(env)
    recovered = env.collections.get_collection_stats(collection.id)
    assert recovered.member_count == 1
    assert recovered.unavailable_count == 0
    assert recovered.total_size_bytes == (built.anime_item.size_bytes or 0)
    assert env.unavailable.snapshot().entries == ()
    assert env.library.catalog_stats().missing == 0


# ------------------------------------------------------------------ recovered_root_ids
def test_recovered_root_ids_detects_only_unavailable_to_online_transitions(
    tmp_path, resolver_class
) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    service = env.unavailable
    initial = service.root_states()
    assert initial == {
        built.games_root.id: ROOT_STATE_ONLINE,
        built.anime_root.id: ROOT_STATE_ONLINE,
    }
    assert service.recovered_root_ids(initial) == ()

    env.resolver.remove("VOL1")
    offline_states = service.root_states()
    assert offline_states[built.games_root.id] == ROOT_STATE_VOLUME_OFFLINE
    assert offline_states[built.anime_root.id] == ROOT_STATE_ONLINE
    assert service.recovered_root_ids(offline_states) == ()

    env.resolver.register("VOL1", env.drive_a)
    assert service.recovered_root_ids(offline_states) == (built.games_root.id,)
    # Already-online roots never count as recovered; unknown ids are ignored.
    assert service.recovered_root_ids({999: ROOT_STATE_ONLINE}) == ()
    assert service.recovered_root_ids(
        {built.games_root.id: ROOT_STATE_PATH_MISSING, 999: ROOT_STATE_VOLUME_OFFLINE}
    ) == (built.games_root.id,)


# ------------------------------------------------------------------ moving items
def test_in_flight_move_is_listed_while_running_and_removed_afterwards(
    tmp_path, resolver_class, monkeypatch
) -> None:
    env = _env(tmp_path, resolver_class)
    source = env.paths.inbox_dir / "Clip.mp4"
    _write(source, b"hello")
    destination_dir = env.home / "videos"
    destination_dir.mkdir(parents=True)
    plan = env.mover.plan_move(source, destination_dir, "videos")
    snapshots = []
    real_rename = os.rename

    def fake_rename(src, dst):
        snapshots.append(env.unavailable.snapshot())
        return real_rename(src, dst)

    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    result = env.mover.execute_move(plan)
    assert result.status == "completed"
    assert env.mover.active_moves() == ()

    assert len(snapshots) == 1
    during = snapshots[0]
    assert len(during.entries) == 1
    moving = during.entries[0]
    assert moving.reason == REASON_MOVING
    assert moving.operation == "move"
    assert moving.category == "videos"
    assert moving.name == "Clip.mp4"
    assert moving.full_path == str(plan.source)
    assert moving.destination_path == str(plan.destination)
    assert moving.last_seen_at

    assert env.unavailable.snapshot().entries == ()
    assert env.unavailable.counts().moving_items == 0


def test_cross_device_move_updates_method_and_clears_active_move_on_failure(
    tmp_path, resolver_class, monkeypatch
) -> None:
    env = _env(tmp_path, resolver_class)
    source = env.paths.inbox_dir / "Cross.bin"
    _write(source, b"abc")
    (env.home / "videos").mkdir(parents=True)
    plan = env.mover.plan_move(source, env.home / "videos", "videos")
    real_rename = os.rename
    seen_methods: list[str] = []

    def fake_rename(src, dst):
        active = env.mover.active_moves()
        if active:
            seen_methods.append(active[0].method)
        if Path(src) == plan.source:
            raise OSError(errno.EXDEV, "simulated cross-device link")
        return real_rename(src, dst)

    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    result = env.mover.execute_move(plan)
    assert result.status == "completed"
    assert result.method == "copy_verify_delete"
    assert seen_methods[0] == "rename"
    assert seen_methods[-1] == "copy_verify_delete"
    assert env.mover.active_moves() == ()

    # A failing move must also drop its in-flight registration.
    def failing_rename(src, dst):
        raise OSError(errno.EACCES, "denied")

    source2 = env.paths.inbox_dir / "Fail.bin"
    _write(source2, b"zzz")
    plan2 = env.mover.plan_move(source2, env.home / "videos", "videos")
    monkeypatch.setattr("media_library.moving.os.rename", failing_rename)
    with pytest.raises(MoveError):
        env.mover.execute_move(plan2)
    assert source2.exists()
    assert env.mover.active_moves() == ()
    assert env.unavailable.counts().moving_items == 0
    assert env.unavailable.snapshot().entries == ()


def test_in_flight_undo_is_listed_as_moving(tmp_path, resolver_class, monkeypatch) -> None:
    env = _env(tmp_path, resolver_class)
    source = env.paths.inbox_dir / "Undo.bin"
    _write(source, b"undo-me")
    (env.home / "videos").mkdir(parents=True)
    plan = env.mover.plan_move(source, env.home / "videos", "videos")
    result = env.mover.execute_move(plan)
    assert result.record_id is not None
    seen: list[tuple[str, str, str]] = []
    real_rename = os.rename

    def fake_rename(src, dst):
        active = env.mover.active_moves()
        if active:
            seen.append((active[0].operation, active[0].final_name, active[0].method))
        return real_rename(src, dst)

    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    undo = env.mover.undo_move(result.record_id)
    assert undo.restored_path == source.resolve()
    assert seen and seen[0][0] == "undo"
    assert seen[0][1] == "Undo.bin"
    assert seen[0][2] == "rename"
    assert env.mover.active_moves() == ()


# ------------------------------------------------------------------ read-only guarantees
def test_snapshot_is_read_only_and_does_not_touch_catalog_or_history(
    tmp_path, resolver_class
) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    games_id = built.games_item.id
    _insert_tag(env.database, games_id, "RPG")
    collection = env.collections.create_collection("清单")
    env.collections.add_items(collection.id, [games_id])
    env.resolver.remove("VOL1")
    _scan(env)

    before_items = _item_rows(env.database)
    before_roots = [
        tuple(row) for row in _fetchall(env.database, "SELECT * FROM library_roots ORDER BY id")
    ]
    before_members = [
        tuple(row)
        for row in _fetchall(
            env.database, "SELECT * FROM collection_items ORDER BY collection_id, item_id"
        )
    ]
    before_collection = [
        tuple(row) for row in _fetchall(env.database, "SELECT * FROM collections ORDER BY id")
    ]
    before_history = _count(env.database, "maintenance_history")
    before_prefix_state = env.collections.revision
    files_before = _tree_snapshot(env)

    for _ in range(3):
        snapshot = env.unavailable.snapshot()
        counts = env.unavailable.counts()
        env.collections.get_collection_stats(collection.id, offline_root_ids=[built.games_root.id])
    assert snapshot.total == 1
    assert counts.total == 1

    assert _item_rows(env.database) == before_items
    assert [
        tuple(row) for row in _fetchall(env.database, "SELECT * FROM library_roots ORDER BY id")
    ] == before_roots
    assert [
        tuple(row)
        for row in _fetchall(
            env.database, "SELECT * FROM collection_items ORDER BY collection_id, item_id"
        )
    ] == before_members
    assert [
        tuple(row) for row in _fetchall(env.database, "SELECT * FROM collections ORDER BY id")
    ] == before_collection
    assert _count(env.database, "maintenance_history") == before_history
    assert env.collections.revision == before_prefix_state
    assert _tree_snapshot(env) == files_before


def _tree_snapshot(env: SimpleNamespace) -> list[tuple[str, bytes]]:
    roots = [env.drive_a, env.drive_b, env.paths.inbox_dir, env.home / "videos"]
    result: list[tuple[str, bytes]] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.is_file():
                result.append((str(path), path.read_bytes()))
    return sorted(result)


def _fetchall(database: Database, sql: str) -> list[tuple]:
    connection = database.connect()
    try:
        return [tuple(row) for row in connection.execute(sql).fetchall()]
    finally:
        connection.close()


def test_collection_stats_zero_unavailable_keeps_legacy_shape(tmp_path, resolver_class) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    collection = env.collections.create_collection("清单")
    env.collections.add_items(collection.id, [built.games_item.id, built.anime_item.id])
    stats = env.collections.get_collection_stats(collection.id)
    assert stats.member_count == 2
    assert stats.unavailable_count == 0
    # Passing an empty offline set is identical to omitting it.
    same = env.collections.get_collection_stats(collection.id, offline_root_ids=[])
    assert same == stats


# ------------------------------------------------------------------ chunked metadata
def test_snapshot_metadata_handles_many_items(tmp_path, resolver_class) -> None:
    env = _env(tmp_path, resolver_class)
    for index in range(310):
        _write(env.drive_a / "Games" / f"Item{index:03d}" / "a.txt")
    root = env.library.add_root("games", env.drive_a / "Games")
    _scan(env)
    items = _items(env, "games")
    assert len(items) == 310
    _insert_tag(env.database, items[0].id, "first")
    _insert_tag(env.database, items[-1].id, "last")
    collection = env.collections.create_collection("大清单")
    env.collections.add_items(collection.id, [items[0].id, items[-1].id])
    env.resolver.remove("VOL1")

    snapshot = env.unavailable.snapshot()
    assert snapshot.total == 310
    assert snapshot.roots[0].root_id == root.id
    assert snapshot.roots[0].item_count == 310
    by_id = {entry.item_id: entry for entry in snapshot.entries}
    assert by_id[items[0].id].tags == ("first",)
    assert by_id[items[-1].id].tags == ("last",)
    assert by_id[items[0].id].collections == ("大清单",)
    assert by_id[items[0].id].rating == 0
    assert env.unavailable.counts().volume_offline_items == 310


@pytest.mark.parametrize("bad_id", ["x", 1.5, True, None])
def test_collection_stats_rejects_invalid_offline_root_ids(
    tmp_path, resolver_class, bad_id
) -> None:
    env = _env(tmp_path, resolver_class)
    built = _build_two_root_library(env)
    collection = env.collections.create_collection("清单")
    with pytest.raises(CollectionError):
        env.collections.get_collection_stats(
            collection.id,
            offline_root_ids=[bad_id],  # type: ignore[list-item]
        )
    assert built.games_item.id
