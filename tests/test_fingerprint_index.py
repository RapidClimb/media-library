"""Tests for persisted item fingerprints (schema v13, library_item_fingerprints)."""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.database import Database
from media_library.fingerprint_index import (
    FingerprintIndex,
    FingerprintIndexError,
    FingerprintRefreshReport,
    FingerprintStatus,
    StoredFingerprint,
)
from media_library.identity import Fingerprint, fingerprint_path
from media_library.library import LibraryService
from media_library.maintenance import MaintenanceError, MaintenanceService
from media_library.paths import AppPaths


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    volume = tmp_path / "volume"
    volume.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 25
    resolver = resolver_class({"VOL1": volume})
    library = LibraryService(database, paths, resolver)
    maintenance = MaintenanceService(database, resolver, library=library)
    return SimpleNamespace(
        database=database,
        resolver=resolver,
        library=library,
        maintenance=maintenance,
        volume=volume,
    )


def _scan_games(env: SimpleNamespace) -> list:
    root_dir = env.volume / "games"
    root_dir.mkdir(parents=True, exist_ok=True)
    env.library.add_root("games", root_dir)
    report = env.library.scan()
    assert report.error_count == 0
    return env.library.list_items("games")


def _fingerprint_rows(database: Database) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute(
            "SELECT * FROM library_item_fingerprints ORDER BY item_id"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


# ------------------------------------------------------------------ storage
def test_store_get_upsert_and_clear_fingerprint(tmp_path, resolver_class) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]

    assert env.maintenance.get_fingerprint(item.id) is None
    assert FingerprintIndex(env.database, library=env.library).get_fingerprint(item.id) is None

    first = env.maintenance.store_fingerprint(
        item.id,
        Fingerprint(algo="file-v1", value="abc123", file_count=1, total_bytes=4),
        computed_at="2026-01-01T00:00:00+00:00",
    )
    assert isinstance(first, StoredFingerprint)
    assert first == StoredFingerprint(
        item_id=item.id,
        algo="file-v1",
        value="abc123",
        file_count=1,
        total_bytes=4,
        computed_at="2026-01-01T00:00:00+00:00",
    )
    assert env.maintenance.get_fingerprint(item.id) == first
    assert len(_fingerprint_rows(env.database)) == 1

    # Storing again for the same item updates the single row in place (upsert).
    second = env.maintenance.store_fingerprint(
        item.id,
        Fingerprint(algo="tree-v1", value="def456", file_count=7, total_bytes=99),
        computed_at="2026-02-02T00:00:00+00:00",
    )
    assert second == StoredFingerprint(
        item_id=item.id,
        algo="tree-v1",
        value="def456",
        file_count=7,
        total_bytes=99,
        computed_at="2026-02-02T00:00:00+00:00",
    )
    assert env.maintenance.get_fingerprint(item.id) == second
    assert _fingerprint_rows(env.database) == [
        {
            "item_id": item.id,
            "algo": "tree-v1",
            "value": "def456",
            "file_count": 7,
            "total_bytes": 99,
            "computed_at": "2026-02-02T00:00:00+00:00",
            "source_size_bytes": item.size_bytes,
            "source_modified_ns": item.modified_ns,
        }
    ]

    assert env.maintenance.clear_fingerprint(item.id) is True
    assert env.maintenance.get_fingerprint(item.id) is None
    assert _fingerprint_rows(env.database) == []
    assert env.maintenance.clear_fingerprint(item.id) is False
    # Clearing an item that never had a fingerprint is a harmless no-op.
    assert env.maintenance.clear_fingerprint(999_999) is False


def test_store_fingerprint_rejects_missing_items_and_invalid_values(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]
    fingerprint = Fingerprint(algo="file-v1", value="abc123", file_count=1, total_bytes=4)
    index = FingerprintIndex(env.database)

    with pytest.raises(FingerprintIndexError):
        index.store_fingerprint(999_999, fingerprint)
    with pytest.raises(MaintenanceError):
        env.maintenance.store_fingerprint(999_999, fingerprint)

    with pytest.raises(FingerprintIndexError):
        index.store_fingerprint(item.id, "not a fingerprint")
    with pytest.raises(FingerprintIndexError):
        index.store_fingerprint(
            item.id, Fingerprint(algo="", value="abc", file_count=1, total_bytes=1)
        )
    with pytest.raises(FingerprintIndexError):
        index.store_fingerprint(
            item.id, Fingerprint(algo="file-v1", value="", file_count=1, total_bytes=1)
        )
    assert _fingerprint_rows(env.database) == []

    with pytest.raises(FingerprintIndexError):
        index.get_fingerprint("not-an-id")
    with pytest.raises(MaintenanceError):
        env.maintenance.get_fingerprint("not-an-id")


def test_fingerprint_storage_defaults_computed_at_and_accepts_null_counts(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]
    before = datetime.now(UTC).replace(microsecond=0)
    stored = FingerprintIndex(env.database).store_fingerprint(
        item.id, Fingerprint(algo="file-v1", value="xyz", file_count=None, total_bytes=None)
    )
    after = datetime.now(UTC)
    assert stored.file_count is None
    assert stored.total_bytes is None
    parsed = datetime.fromisoformat(stored.computed_at)
    assert parsed.utcoffset() is not None
    assert before <= parsed <= after


# ------------------------------------------------------------------ computing
def test_compute_fingerprint_uses_item_full_path_for_file_and_folder(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game Folder" / "Game.exe", b"single game exe")
    _write(env.volume / "games" / "Game Folder" / "data" / "level.bin", b"level data")
    _write(env.volume / "games" / "Loose.exe", b"loose exe content")
    items = {item.name: item for item in _scan_games(env)}

    for name, expected_algo in (("Game Folder", "tree-v1"), ("Loose.exe", "file-v1")):
        item = items[name]
        expected = fingerprint_path(item.full_path)
        assert expected.algo == expected_algo
        stored = env.maintenance.compute_fingerprint(item.id)
        assert stored.item_id == item.id
        assert stored.algo == expected.algo
        assert stored.value == expected.value
        assert stored.file_count == expected.file_count
        assert stored.total_bytes == expected.total_bytes
        assert datetime.fromisoformat(stored.computed_at).utcoffset() is not None
        assert env.maintenance.get_fingerprint(item.id) == stored

    assert len(_fingerprint_rows(env.database)) == 2
    assert env.maintenance.get_fingerprint(999_999) is None
    with pytest.raises(MaintenanceError):
        env.maintenance.compute_fingerprint(999_999)


def test_compute_fingerprint_works_through_index_and_without_a_library(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game Folder" / "Game.exe", b"single game exe")
    item = _scan_games(env)[0]
    expected = fingerprint_path(item.full_path)

    # The standalone index can use the same LibraryService full path.
    through_index = FingerprintIndex(env.database, library=env.library).compute_fingerprint(item.id)
    assert through_index.value == expected.value
    assert env.maintenance.get_fingerprint(item.id) == through_index

    # A service built without an explicit resolver reuses the library's resolver.
    env.maintenance.clear_fingerprint(item.id)
    library_only = MaintenanceService(env.database, library=env.library)
    via_library_only = library_only.compute_fingerprint(item.id)
    assert via_library_only.value == expected.value
    assert env.maintenance.get_fingerprint(item.id) == via_library_only

    # Without a library, the path is derived from the root row and resolver.
    env.maintenance.clear_fingerprint(item.id)
    bare = MaintenanceService(env.database, env.resolver)
    stored = bare.compute_fingerprint(item.id)
    assert stored.algo == expected.algo
    assert stored.value == expected.value
    assert stored.file_count == expected.file_count
    assert env.maintenance.get_fingerprint(item.id) == stored

    env.maintenance.clear_fingerprint(item.id)
    bare_index = FingerprintIndex(env.database, resolver=env.resolver)
    assert bare_index.item_full_path(item.id) == Path(item.full_path)
    assert bare_index.compute_fingerprint(item.id).value == expected.value


def test_compute_fingerprint_rejects_missing_item_and_stores_nothing(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]
    shutil.rmtree(env.volume / "games" / "Game A")
    env.library.scan()

    with pytest.raises(MaintenanceError):
        env.maintenance.compute_fingerprint(item.id)
    assert env.maintenance.get_fingerprint(item.id) is None
    assert _fingerprint_rows(env.database) == []
    index = FingerprintIndex(env.database, library=env.library)
    with pytest.raises(FingerprintIndexError):
        index.compute_fingerprint(item.id)
    with pytest.raises(FingerprintIndexError):
        index.item_full_path(item.id)

    # Even if something reappears at the old path before a rescan, a row that
    # is still marked missing must never be fingerprinted at that location.
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    with pytest.raises(MaintenanceError):
        env.maintenance.compute_fingerprint(item.id)
    assert env.maintenance.get_fingerprint(item.id) is None


def test_compute_fingerprint_rejects_offline_root_instead_of_using_last_known(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]
    # The volume disappeared from the system, but the old folder still exists
    # on disk. Hashing last_known_path would silently fingerprint it anyway.
    env.resolver.remove("VOL1")
    assert Path(item.full_path).is_dir()

    index = FingerprintIndex(env.database, library=env.library)
    with pytest.raises(FingerprintIndexError):
        index.item_full_path(item.id)
    with pytest.raises(FingerprintIndexError):
        index.compute_fingerprint(item.id)
    with pytest.raises(MaintenanceError):
        env.maintenance.compute_fingerprint(item.id)
    # The maintenance service without an explicit resolver reuses the library's.
    with pytest.raises(MaintenanceError):
        MaintenanceService(env.database, library=env.library).compute_fingerprint(item.id)
    assert _fingerprint_rows(env.database) == []
    assert {entry.availability for entry in env.library.list_items("games")} == {"offline"}

    # Reconnecting the same volume makes the fingerprint computable again.
    env.resolver.register("VOL1", env.volume)
    stored = env.maintenance.compute_fingerprint(item.id)
    assert stored.algo == "tree-v1"
    assert env.maintenance.get_fingerprint(item.id) == stored


def test_compute_fingerprint_rejects_root_whose_folder_is_missing(tmp_path, resolver_class) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]
    # The volume is still mounted, but the registered root folder moved away.
    (env.volume / "games").rename(env.volume / "games-renamed")

    index = FingerprintIndex(env.database, resolver=env.resolver)
    with pytest.raises(FingerprintIndexError):
        index.item_full_path(item.id)
    with pytest.raises(FingerprintIndexError):
        index.compute_fingerprint(item.id)
    with pytest.raises(MaintenanceError):
        env.maintenance.compute_fingerprint(item.id)
    assert _fingerprint_rows(env.database) == []


def test_fingerprint_survives_missing_scan_and_cascades_on_item_delete(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    _write(env.volume / "games" / "Game B" / "Game.exe", b"other")
    items = {item.name: item for item in _scan_games(env)}
    game_a = env.maintenance.compute_fingerprint(items["Game A"].id)
    env.maintenance.compute_fingerprint(items["Game B"].id)

    # Renaming a folder makes the old row missing; its fingerprint stays for matching.
    (env.volume / "games" / "Game A").rename(env.volume / "games" / "Game A Renamed")
    env.library.scan()
    assert env.maintenance.get_fingerprint(items["Game A"].id) == game_a
    assert env.maintenance.get_fingerprint(items["Game B"].id) is not None

    # Taking the root out of the library keeps items and fingerprints for restore.
    root = env.library.list_roots()[0]
    env.library.remove_root(root.id)
    assert env.maintenance.get_fingerprint(items["Game A"].id) == game_a
    assert env.maintenance.get_fingerprint(items["Game B"].id) is not None
    assert len(_fingerprint_rows(env.database)) == 2

    # A restored root still sees them; fingerprints cascade only with the hard item delete.
    env.library.add_root("games", env.volume / "games")
    assert env.maintenance.get_fingerprint(items["Game A"].id) == game_a
    with env.database.connection() as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (items["Game A"].id,))
        connection.commit()
    assert env.maintenance.get_fingerprint(items["Game A"].id) is None
    assert env.maintenance.get_fingerprint(items["Game B"].id) is not None
    assert len(_fingerprint_rows(env.database)) == 1


# ------------------------------------------------------------------ batch refresh
def test_refresh_missing_fingerprints_computes_only_missing_or_stale_rows(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    games = env.volume / "games"
    _write(games / "Folder Game" / "Game.exe", b"folder content")
    _write(games / "Loose.exe", b"loose content")
    _write(games / "Stale.exe", b"stale content")
    env.library.add_root("games", games)
    env.library.scan()
    items = {item.name: item for item in env.library.list_items("games")}

    stale_expected = fingerprint_path(items["Stale.exe"].full_path)
    env.maintenance.store_fingerprint(
        items["Stale.exe"].id, stale_expected, computed_at="2020-01-01T00:00:00+00:00"
    )
    # Same "v1 family" but the wrong algorithm for a file: must be recomputed.
    env.maintenance.store_fingerprint(
        items["Loose.exe"].id,
        Fingerprint(algo="tree-v0", value="legacy", file_count=1, total_bytes=1),
        computed_at="2020-01-01T00:00:00+00:00",
    )

    # Renaming the folder makes the old row missing and adds a new folder row
    # that needs a fingerprint; the missing row must never be hashed.
    (games / "Folder Game").rename(games / "Renamed Game")
    env.library.scan()
    items = {item.name: item for item in env.library.list_items("games")}
    missing_item = items["Folder Game"]
    renamed_item = items["Renamed Game"]
    assert missing_item.is_missing is True
    assert missing_item.missing_at is not None

    index = FingerprintIndex(env.database, resolver=env.resolver)
    report = index.refresh_missing_fingerprints()

    assert report == FingerprintRefreshReport(
        total=4,
        candidates=2,
        succeeded=2,
        failed=0,
        skipped=2,
        cancelled=False,
        failures=(),
    )
    folder_fp = index.get_fingerprint(renamed_item.id)
    assert folder_fp is not None
    assert folder_fp.algo == "tree-v1"
    assert folder_fp.value == fingerprint_path(renamed_item.full_path).value

    loose_fp = index.get_fingerprint(items["Loose.exe"].id)
    assert loose_fp is not None
    assert loose_fp.algo == "file-v1"
    assert loose_fp.value == fingerprint_path(items["Loose.exe"].full_path).value

    # A row that was already current is neither recomputed nor restamped.
    assert index.get_fingerprint(items["Stale.exe"].id) == StoredFingerprint(
        item_id=items["Stale.exe"].id,
        algo="file-v1",
        value=stale_expected.value,
        file_count=1,
        total_bytes=len(b"stale content"),
        computed_at="2020-01-01T00:00:00+00:00",
    )
    assert index.get_fingerprint(missing_item.id) is None

    # A second pass is idempotent: nothing is recomputed and timestamps stay.
    rows_before = _fingerprint_rows(env.database)
    again = index.refresh_missing_fingerprints()
    assert again == FingerprintRefreshReport(
        total=4, candidates=0, succeeded=0, failed=0, skipped=4
    )
    assert _fingerprint_rows(env.database) == rows_before


def test_refresh_missing_fingerprints_reports_progress_and_honours_cancel(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    for name in ("A.exe", "B.exe", "C.exe"):
        _write(env.volume / "games" / name, name.encode())
    ids = [item.id for item in sorted(_scan_games(env), key=lambda item: item.id)]
    index = FingerprintIndex(env.database, library=env.library)

    polls = 0

    def cancel_after_first_attempt() -> bool:
        nonlocal polls
        polls += 1
        return polls > 1

    first = index.refresh_missing_fingerprints(cancel=cancel_after_first_attempt)
    assert first == FingerprintRefreshReport(
        total=3,
        candidates=3,
        succeeded=1,
        failed=0,
        skipped=2,
        cancelled=True,
        failures=(),
    )
    assert index.get_fingerprint(ids[0]) is not None
    assert index.get_fingerprint(ids[1]) is None
    assert index.get_fingerprint(ids[2]) is None

    calls: list[tuple[int, int]] = []
    second = index.refresh_missing_fingerprints(
        progress=lambda done, total: calls.append((done, total)),
        cancel=lambda: False,
    )
    assert calls == [(0, 2), (1, 2), (2, 2)]
    assert second == FingerprintRefreshReport(
        total=3, candidates=2, succeeded=2, failed=0, skipped=1
    )

    # `item_ids` narrows the scope; the empty scope is a valid no-op.
    index.clear_fingerprint(ids[1])
    narrowed = index.refresh_missing_fingerprints(item_ids=[ids[1], ids[2]])
    assert narrowed == FingerprintRefreshReport(
        total=2, candidates=1, succeeded=1, failed=0, skipped=1
    )
    assert index.get_fingerprint(ids[1]) is not None
    assert index.refresh_missing_fingerprints(item_ids=[]) == FingerprintRefreshReport(
        total=0, candidates=0, succeeded=0, failed=0, skipped=0
    )


def test_refresh_missing_fingerprints_skips_unavailable_and_continues_after_failure(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    volume2 = tmp_path / "volume2"
    volume2.mkdir()
    env.resolver.register("VOL2", volume2)
    games1 = env.volume / "games"
    games2 = volume2 / "games"
    _write(games1 / "Good.exe", b"good")
    _write(games1 / "Broken.exe", b"broken")
    _write(games1 / "Gone.exe", b"gone")
    _write(games2 / "Offline.exe", b"offline")
    env.library.add_root("games", games1)
    env.library.add_root("games", games2)
    env.library.scan()

    # "Gone.exe" becomes a normally-missing row; "Broken.exe" stays marked
    # available but disappears from disk before it is fingerprinted (failure).
    (games1 / "Gone.exe").unlink()
    env.library.scan()
    (games1 / "Broken.exe").unlink()
    env.resolver.remove("VOL2")
    items = {item.name: item for item in env.library.list_items("games")}
    assert items["Gone.exe"].is_missing is True
    assert items["Broken.exe"].is_missing is False
    assert items["Broken.exe"].availability == "available"
    assert items["Offline.exe"].availability == "offline"

    report = env.maintenance.refresh_missing_fingerprints(item_ids=None)

    assert report.total == 4
    assert report.candidates == 2
    assert report.succeeded == 1
    assert report.failed == 1
    assert report.skipped == 2
    assert report.cancelled is False
    assert [failure.item_id for failure in report.failures] == [items["Broken.exe"].id]
    assert report.failures[0].error
    assert env.maintenance.get_fingerprint(items["Good.exe"].id) is not None
    assert env.maintenance.get_fingerprint(items["Broken.exe"].id) is None
    assert env.maintenance.get_fingerprint(items["Gone.exe"].id) is None
    assert env.maintenance.get_fingerprint(items["Offline.exe"].id) is None


def test_item_full_path_and_refresh_do_not_call_list_items(
    tmp_path, resolver_class, monkeypatch
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Game A" / "Game.exe", b"data")
    item = _scan_games(env)[0]
    expected = Path(item.full_path)

    def explode(*args, **kwargs):
        raise AssertionError("FingerprintIndex must not call LibraryService.list_items")

    monkeypatch.setattr(env.library, "list_items", explode)
    index = FingerprintIndex(env.database, library=env.library)
    assert index.item_full_path(item.id) == expected
    report = index.refresh_missing_fingerprints()
    assert report.total == 1
    assert report.succeeded == 1
    assert report.failed == 0
    stored = index.get_fingerprint(item.id)
    assert stored is not None
    assert stored.algo == "tree-v1"


# ------------------------------------------------------------------ freshness snapshots
def _set_fingerprint_timestamp(database: Database, timestamp: str) -> None:
    connection = database.connect()
    try:
        connection.execute("UPDATE library_item_fingerprints SET computed_at = ?", (timestamp,))
        connection.commit()
    finally:
        connection.close()


def _update_item(database: Database, item_id: int, assignments: str, parameters: tuple) -> None:
    connection = database.connect()
    try:
        connection.execute(
            f"UPDATE library_items SET {assignments} WHERE id = ?", (*parameters, item_id)
        )
        connection.commit()
    finally:
        connection.close()


def test_refresh_records_snapshots_and_rebuilds_only_changed_items(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    games = env.volume / "games"
    _write(games / "Changed.exe", b"before")
    _write(games / "Same.exe", b"same")
    _write(games / "Tree" / "one.bin", b"one")
    env.library.add_root("games", games)
    env.library.scan()
    items = {item.name: item for item in env.library.list_items("games")}
    index = FingerprintIndex(env.database, library=env.library)

    first = index.refresh_missing_fingerprints()
    assert (first.total, first.candidates, first.succeeded, first.failed) == (3, 3, 3, 0)
    changed_before = index.get_fingerprint(items["Changed.exe"].id)
    same_before = index.get_fingerprint(items["Same.exe"].id)
    tree_before = index.get_fingerprint(items["Tree"].id)
    assert changed_before is not None and same_before is not None and tree_before is not None
    # store_fingerprint/refresh capture the catalog size and modification time.
    assert changed_before.source_size_bytes == len(b"before")
    assert changed_before.source_modified_ns == items["Changed.exe"].modified_ns
    assert same_before.source_size_bytes == len(b"same")
    assert same_before.source_modified_ns == items["Same.exe"].modified_ns
    assert tree_before.source_size_bytes is None  # folders have no size in the catalog
    assert tree_before.source_modified_ns == items["Tree"].modified_ns
    raw_rows = {row["item_id"]: row for row in _fingerprint_rows(env.database)}
    assert raw_rows[items["Changed.exe"].id]["source_size_bytes"] == len(b"before")
    assert (
        raw_rows[items["Changed.exe"].id]["source_modified_ns"] == items["Changed.exe"].modified_ns
    )

    # A fixed old timestamp makes re-stamping visible even within the same second.
    _set_fingerprint_timestamp(env.database, "2020-01-01T00:00:00+00:00")
    changed_before = index.get_fingerprint(items["Changed.exe"].id)
    same_before = index.get_fingerprint(items["Same.exe"].id)
    tree_before = index.get_fingerprint(items["Tree"].id)
    _write(games / "Changed.exe", b"changed contents")
    os.utime(
        games / "Changed.exe",
        ns=(items["Changed.exe"].modified_ns + 5_000_000_000,) * 2,
    )
    _write(games / "Tree" / "two.bin", b"two")
    os.utime(games / "Tree", ns=(items["Tree"].modified_ns + 6_000_000_000,) * 2)
    _write(games / "New.exe", b"new")
    assert env.library.scan().error_count == 0
    updated = {item.name: item for item in env.library.list_items("games")}

    second = index.refresh_missing_fingerprints()
    assert (second.total, second.candidates, second.succeeded, second.failed) == (4, 3, 3, 0)
    assert second.skipped == 1
    same_after = index.get_fingerprint(updated["Same.exe"].id)
    assert same_after == same_before
    assert same_after is not None
    assert same_after.computed_at == "2020-01-01T00:00:00+00:00"
    changed_after = index.get_fingerprint(updated["Changed.exe"].id)
    assert changed_after is not None and changed_before is not None
    assert changed_after.value != changed_before.value
    assert changed_after.computed_at != "2020-01-01T00:00:00+00:00"
    assert changed_after.source_size_bytes == len(b"changed contents")
    assert changed_after.source_modified_ns == updated["Changed.exe"].modified_ns
    tree_after = index.get_fingerprint(updated["Tree"].id)
    assert tree_after is not None and tree_before is not None
    assert tree_after.value != tree_before.value
    assert tree_after.computed_at != "2020-01-01T00:00:00+00:00"
    assert tree_after.source_size_bytes is None
    assert tree_after.source_modified_ns == updated["Tree"].modified_ns
    assert index.get_fingerprint(updated["New.exe"].id) is not None

    third = index.refresh_missing_fingerprints()
    assert (third.total, third.candidates, third.succeeded, third.failed, third.skipped) == (
        4,
        0,
        0,
        0,
        4,
    )


def test_refresh_rebuilds_legacy_rows_once_and_rows_with_a_wrong_algorithm(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Legacy.exe", b"legacy")
    _write(env.volume / "games" / "Wrong.exe", b"wrong")
    items = {item.name: item for item in _scan_games(env)}
    index = FingerprintIndex(env.database, library=env.library)
    assert index.refresh_missing_fingerprints().succeeded == 2
    _set_fingerprint_timestamp(env.database, "2020-01-01T00:00:00+00:00")
    # Simulate two schema-v17 rows: one has no freshness snapshot at all, the
    # other stores an algorithm that is not the current v1 file algorithm.
    connection = env.database.connect()
    try:
        connection.execute(
            "UPDATE library_item_fingerprints SET source_size_bytes = NULL, "
            "source_modified_ns = NULL WHERE item_id = ?",
            (items["Legacy.exe"].id,),
        )
        connection.execute(
            "UPDATE library_item_fingerprints SET algo = 'file-v0' WHERE item_id = ?",
            (items["Wrong.exe"].id,),
        )
        connection.commit()
    finally:
        connection.close()

    report = index.refresh_missing_fingerprints()
    assert (report.total, report.candidates, report.succeeded, report.failed) == (2, 2, 2, 0)
    legacy = index.get_fingerprint(items["Legacy.exe"].id)
    wrong = index.get_fingerprint(items["Wrong.exe"].id)
    assert legacy is not None and wrong is not None
    assert legacy.algo == "file-v1" and wrong.algo == "file-v1"
    assert legacy.source_size_bytes == len(b"legacy")
    assert legacy.source_modified_ns == items["Legacy.exe"].modified_ns
    assert wrong.source_size_bytes == len(b"wrong")
    assert legacy.computed_at != "2020-01-01T00:00:00+00:00"
    assert wrong.computed_at != "2020-01-01T00:00:00+00:00"

    again = index.refresh_missing_fingerprints()
    assert (again.total, again.candidates, again.succeeded, again.failed) == (2, 0, 0, 0)


def test_refresh_skips_missing_and_offline_items_even_with_stale_snapshots(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Offline.exe", b"offline")
    _write(env.volume / "games" / "Gone.exe", b"gone")
    items = {item.name: item for item in _scan_games(env)}
    index = FingerprintIndex(env.database, library=env.library)
    assert index.refresh_missing_fingerprints().succeeded == 2
    _set_fingerprint_timestamp(env.database, "2020-01-01T00:00:00+00:00")
    offline_before = index.get_fingerprint(items["Offline.exe"].id)
    gone_before = index.get_fingerprint(items["Gone.exe"].id)

    # Make the offline item's snapshot stale in the catalog while its volume is
    # gone, and mark the other row as a normally-missing item.
    _update_item(
        env.database,
        items["Offline.exe"].id,
        "modified_ns = modified_ns + 123",
        (),
    )
    _update_item(
        env.database,
        items["Gone.exe"].id,
        "is_missing = 1, missing_at = ?",
        ("2026-12-17T00:00:00+00:00",),
    )
    env.resolver.remove("VOL1")

    offline = index.refresh_missing_fingerprints()
    assert (offline.total, offline.candidates, offline.succeeded, offline.failed) == (2, 0, 0, 0)
    assert offline.skipped == 2
    assert index.get_fingerprint(items["Offline.exe"].id) == offline_before
    assert index.get_fingerprint(items["Gone.exe"].id) == gone_before

    # Reconnecting the volume makes only the stale, non-missing row a candidate.
    env.resolver.register("VOL1", env.volume)
    online = index.refresh_missing_fingerprints()
    assert (online.total, online.candidates, online.succeeded, online.failed) == (2, 1, 1, 0)
    offline_after = index.get_fingerprint(items["Offline.exe"].id)
    assert offline_after is not None and offline_before is not None
    assert offline_after.computed_at != "2020-01-01T00:00:00+00:00"
    assert offline_after.source_modified_ns == items["Offline.exe"].modified_ns + 123
    gone_after = index.get_fingerprint(items["Gone.exe"].id)
    assert gone_after == gone_before
    assert gone_after is not None
    assert gone_after.computed_at == "2020-01-01T00:00:00+00:00"


def test_count_status_matches_the_candidates_a_refresh_would_attempt(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    _write(env.volume / "games" / "Fresh.exe", b"fresh")
    _write(env.volume / "games" / "Stale.exe", b"stale")
    _write(env.volume / "games" / "Gone.exe", b"gone")
    tree_dir = env.volume / "games" / "Tree"
    _write(tree_dir / "a.bin", b"a")
    # Pin the folder mtime: Windows may flush a directory timestamp lazily after
    # the file inside it was created, so "Tree" would otherwise look stale on the
    # next scan and make the pending count below flaky.
    pinned = 1_700_000_000_000_000_000
    os.utime(tree_dir, ns=(pinned, pinned))
    items = {item.name: item for item in _scan_games(env)}
    assert items["Tree"].modified_ns == pinned
    index = FingerprintIndex(env.database, library=env.library)

    assert index.count_status() == FingerprintStatus(stored=0, total=4, pending=4)
    first = index.refresh_missing_fingerprints()
    assert first.succeeded == 4
    assert index.count_status() == FingerprintStatus(stored=4, total=4, pending=0)

    # Stale snapshot + new item are pending; the missing item is never pending.
    _write(env.volume / "games" / "New.exe", b"new")
    assert env.library.scan().error_count == 0
    _update_item(env.database, items["Stale.exe"].id, "modified_ns = modified_ns + 123", ())
    _update_item(
        env.database,
        items["Gone.exe"].id,
        "is_missing = 1, missing_at = ?",
        ("2026-12-17T00:00:00+00:00",),
    )
    status = index.count_status()
    assert status == FingerprintStatus(stored=4, total=5, pending=2)
    refreshed = index.refresh_missing_fingerprints()
    assert (refreshed.total, refreshed.candidates) == (status.total, status.pending)
    assert index.count_status() == FingerprintStatus(stored=5, total=5, pending=0)

    # An offline root hides its stale items from pending until it is back.
    _update_item(env.database, items["Stale.exe"].id, "modified_ns = modified_ns + 500", ())
    env.resolver.remove("VOL1")
    assert index.count_status() == FingerprintStatus(stored=5, total=5, pending=0)
    assert index.refresh_missing_fingerprints().candidates == 0
    env.resolver.register("VOL1", env.volume)
    assert index.count_status() == FingerprintStatus(stored=5, total=5, pending=1)
    assert index.refresh_missing_fingerprints().candidates == 1
    assert index.count_status() == FingerprintStatus(stored=5, total=5, pending=0)
