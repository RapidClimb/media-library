"""Cross-module consistency for the two persisted "missing" markers (F7)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.collections import CollectionService
from media_library.database import Database
from media_library.fingerprint_index import FingerprintIndex, FingerprintIndexError
from media_library.library import LibraryService, item_is_missing, missing_item_predicate
from media_library.maintenance import MaintenanceError, MaintenanceService
from media_library.paths import AppPaths
from media_library.playback.positions import PlaybackPositions

NOW = "2026-12-18T00:00:00+00:00"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _execute(database: Database, sql: str, parameters: tuple) -> None:
    connection = database.connect()
    try:
        connection.execute(sql, parameters)
        connection.commit()
    finally:
        connection.close()


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    volume = tmp_path / "volume"
    volume.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 23
    resolver = resolver_class({"VOL1": volume})
    library = LibraryService(database, paths, resolver)
    games = volume / "games"
    games.mkdir()
    payload = b"identical payload"
    _write(games / "Original.exe", payload)
    _write(games / "Other.exe", b"other payload")
    root = library.add_root("games", games)
    library.scan()
    fingerprints = FingerprintIndex(database, library=library, resolver=resolver)
    maintenance = MaintenanceService(database, resolver=resolver, library=library)
    initial = {item.name: item for item in library.list_items("games")}
    for item in initial.values():
        fingerprints.compute_fingerprint(item.id)
    positions = PlaybackPositions(database)
    positions.save(initial["Original.exe"].id, "Original.exe", 10.0, 100.0)
    positions.save(initial["Other.exe"].id, "Other.exe", 20.0, 100.0)

    # Three fingerprint-identical copies of the original file. Copy2 will be
    # flagged missing via is_missing only; Copy3 via missing_at only.
    for name in ("Copy.exe", "Copy2.exe", "Copy3.exe"):
        _write(games / name, payload)
    library.scan()
    for name in ("Copy.exe", "Copy2.exe", "Copy3.exe"):
        item = next(entry for entry in library.list_items("games") if entry.name == name)
        fingerprints.compute_fingerprint(item.id)

    (games / "Original.exe").unlink()
    library.scan()
    items = {item.name: item for item in library.list_items("games")}
    assert items["Original.exe"].is_missing is True
    assert items["Original.exe"].missing_at is not None
    # Make the two persisted markers disagree in both directions.
    _execute(
        database,
        "UPDATE library_items SET is_missing = 0 WHERE id = ?",
        (items["Original.exe"].id,),
    )
    _execute(
        database,
        "UPDATE library_items SET is_missing = 1 WHERE id = ?",
        (items["Copy2.exe"].id,),
    )
    _execute(
        database,
        "UPDATE library_items SET missing_at = ? WHERE id = ?",
        (NOW, items["Copy3.exe"].id),
    )
    return SimpleNamespace(
        database=database,
        resolver=resolver,
        library=library,
        maintenance=maintenance,
        fingerprints=fingerprints,
        positions=positions,
        root=root,
        games=games,
        items=items,
    )


def test_missing_predicate_matches_either_marker() -> None:
    assert item_is_missing(1, None) is True
    assert item_is_missing(0, NOW) is True
    assert item_is_missing(1, NOW) is True
    assert item_is_missing(0, None) is False
    assert item_is_missing(None, None) is False
    assert missing_item_predicate() == "(is_missing = 1 OR missing_at IS NOT NULL)"
    assert missing_item_predicate("li") == "(li.is_missing = 1 OR li.missing_at IS NOT NULL)"


def test_inconsistent_missing_markers_are_missing_for_every_reader(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    items = env.items

    # Library listing: the effective missing state applies to the item object,
    # the availability field, and the availability filters alike.
    listed = {item.name: item for item in env.library.list_items("games")}
    for name in ("Original.exe", "Copy2.exe", "Copy3.exe"):
        assert listed[name].is_missing is True
        assert listed[name].availability == "missing"
    assert listed["Copy.exe"].is_missing is False
    assert listed["Copy.exe"].availability == "available"
    missing_names = {item.name for item in env.library.list_items("games", availability="missing")}
    available_names = {
        item.name for item in env.library.list_items("games", availability="available")
    }
    assert missing_names == {"Original.exe", "Copy2.exe", "Copy3.exe"}
    assert available_names == {"Copy.exe", "Other.exe"}

    # Catalog totals must agree with list_items.
    stats = env.library.catalog_stats()
    assert stats.total == 5
    assert stats.missing == 3
    assert stats.available == 2
    assert stats.offline == 0

    # Continue-watching must not offer an effectively missing item.
    resumable_ids = [entry.item_id for entry in env.positions.resumable(roots={env.root.id: True})]
    assert resumable_ids == [items["Other.exe"].id]

    # Collections expose the same effective missing flag.
    collections = CollectionService(env.database)
    collection = collections.create_collection("Selection")
    collections.add_items(
        collection.id,
        [
            items["Original.exe"].id,
            items["Other.exe"].id,
            items["Copy2.exe"].id,
            items["Copy3.exe"].id,
        ],
    )
    members = {member.name: member for member in collections.list_members(collection.id)}
    assert members["Original.exe"].is_missing is True
    assert members["Copy2.exe"].is_missing is True
    assert members["Copy3.exe"].is_missing is True
    assert members["Other.exe"].is_missing is False
    # Copy.exe stays free of user data so it can be used as the relink target.
    assert "Copy.exe" not in members

    # Fingerprint paths refuse anything the missing predicate calls missing.
    for name in ("Original.exe", "Copy2.exe", "Copy3.exe"):
        with pytest.raises(FingerprintIndexError):
            env.fingerprints.item_full_path(items[name].id)
        with pytest.raises(FingerprintIndexError):
            env.fingerprints.compute_fingerprint(items[name].id)
    assert env.fingerprints.item_full_path(items["Copy.exe"].id) == (env.games / "Copy.exe")

    # Relocation candidates: the inconsistent source still counts as missing,
    # while candidates missing by either marker are never offered.
    candidates = env.maintenance.find_relocation_candidates(items["Original.exe"].id)
    assert [candidate.name for candidate in candidates] == ["Copy.exe"]
    with pytest.raises(MaintenanceError, match="marked as missing"):
        env.maintenance.relink_item(items["Original.exe"].id, items["Copy3.exe"].id)
    with pytest.raises(MaintenanceError, match="marked as missing"):
        env.maintenance.relink_item(items["Original.exe"].id, items["Copy2.exe"].id)

    # The end-to-end relink accepts the inconsistent source and normalises both
    # markers on the restored item.
    history_id = env.maintenance.relink_item(items["Original.exe"].id, items["Copy.exe"].id)
    restored = next(
        item for item in env.library.list_items("games") if item.id == items["Original.exe"].id
    )
    assert restored.name == "Copy.exe"
    assert restored.is_missing is False
    assert restored.missing_at is None
    assert restored.availability == "available"
    assert history_id > 0
    record = next(
        row for row in env.maintenance.list_history(kind="item_relink") if row.id == history_id
    )
    assert record.undone_at is None
