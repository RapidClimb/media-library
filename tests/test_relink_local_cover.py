"""Tests for local cover handling during item relink and undo (F-13)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from media_library.database import Database
from media_library.library import LibraryService
from media_library.maintenance import MaintenanceError, MaintenanceService
from media_library.metadata import CoverService
from media_library.paths import AppPaths

_MISSING_AT = "2026-01-02T03:04:05+00:00"
_GAME_CONTENT = b"shared game content"


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    drive_a = tmp_path / "drive_a"
    drive_b = tmp_path / "drive_b"
    drive_a.mkdir()
    drive_b.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = resolver_class({"VOL1": drive_a, "VOL2": drive_b})
    library = LibraryService(database, paths, resolver)
    maintenance = MaintenanceService(database, resolver, library=library)
    return SimpleNamespace(
        database=database,
        paths=paths,
        library=library,
        maintenance=maintenance,
        drive_a=drive_a,
        drive_b=drive_b,
    )


def _rows(database: Database, table: str) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _local_covers(database: Database) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute(
            """
            SELECT item_id, relative_path, detected_at
            FROM item_local_covers
            ORDER BY item_id
            """
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _execute(database: Database, sql: str, parameters: tuple = ()) -> None:
    connection = database.connect()
    try:
        connection.execute(sql, parameters)
        connection.commit()
    finally:
        connection.close()


def _move_and_fingerprint_candidate(
    env: SimpleNamespace,
    source_id: int,
    *,
    category: str,
    old_name: str,
    new_name: str,
) -> int:
    root_dir = env.drive_a / category
    (root_dir / old_name).rename(root_dir / new_name)
    env.library.scan()
    candidate = next(item for item in env.library.list_items(category) if item.name == new_name)
    env.maintenance.compute_fingerprint(candidate.id)
    _execute(
        env.database,
        "UPDATE library_items SET missing_at = ? WHERE id = ?",
        (_MISSING_AT, source_id),
    )
    return candidate.id


def _folder_source(env: SimpleNamespace, *, with_cover: bool = True) -> tuple[int, Path]:
    root_dir = env.drive_a / "games"
    folder = root_dir / "Old Game"
    folder.mkdir(parents=True)
    (folder / "Game.exe").write_bytes(_GAME_CONTENT)
    if with_cover:
        (folder / "cover.jpg").write_bytes(b"cover-bytes")
    env.library.add_root("games", root_dir)
    env.library.scan()
    source = next(item for item in env.library.list_items("games") if item.name == "Old Game")
    env.maintenance.compute_fingerprint(source.id)
    return source.id, root_dir


def test_relink_accepts_candidate_with_auto_local_cover_and_updates_source(
    tmp_path, resolver_class
):
    env = _make_env(tmp_path, resolver_class)
    source_id, root_dir = _folder_source(env)
    covers_before = _local_covers(env.database)
    assert len(covers_before) == 1
    assert covers_before[0]["item_id"] == source_id
    assert covers_before[0]["relative_path"] == "cover.jpg"
    candidate_id = _move_and_fingerprint_candidate(
        env,
        source_id,
        category="games",
        old_name="Old Game",
        new_name="New Game",
    )
    assert any(
        row["item_id"] == candidate_id and row["relative_path"] == "cover.jpg"
        for row in _local_covers(env.database)
    )

    history_id = env.maintenance.relink_item(source_id, candidate_id)

    assert history_id > 0
    covers = _local_covers(env.database)
    assert len(covers) == 1
    assert covers[0]["item_id"] == source_id
    assert covers[0]["relative_path"] == "cover.jpg"
    items = env.library.list_items("games")
    assert len(items) == 1
    assert items[0].id == source_id
    assert items[0].name == "New Game"
    description = CoverService(env.database, env.paths).describe(items[0])
    assert description.source == "local"
    assert description.path is not None
    assert Path(description.path).resolve() == (root_dir / "New Game" / "cover.jpg").resolve()


def test_relink_reprobes_stale_local_cover_to_target_file(tmp_path, resolver_class):
    env = _make_env(tmp_path, resolver_class)
    source_id, root_dir = _folder_source(env)
    stale = "2026-01-01T00:00:00+00:00"
    _execute(
        env.database,
        """
        UPDATE item_local_covers
        SET relative_path = ?, detected_at = ?
        WHERE item_id = ?
        """,
        ("stale.jpg", stale, source_id),
    )
    candidate_id = _move_and_fingerprint_candidate(
        env,
        source_id,
        category="games",
        old_name="Old Game",
        new_name="New Game",
    )

    env.maintenance.relink_item(source_id, candidate_id)

    covers = _local_covers(env.database)
    assert len(covers) == 1
    assert covers[0]["item_id"] == source_id
    assert covers[0]["relative_path"] == "cover.jpg"
    assert covers[0]["detected_at"] != stale


def test_relink_removes_stale_local_cover_when_target_has_no_cover(tmp_path, resolver_class):
    env = _make_env(tmp_path, resolver_class)
    root_dir = env.drive_a / "videos"
    _write(root_dir / "Movie.mp4", b"video-bytes")
    _write(root_dir / "Movie.jpg", b"sidecar-cover")
    env.library.add_root("videos", root_dir)
    env.library.scan()
    source = next(item for item in env.library.list_items("videos") if item.name == "Movie.mp4")
    env.maintenance.compute_fingerprint(source.id)
    covers_before = _local_covers(env.database)
    assert any(
        row["item_id"] == source.id and row["relative_path"] == "Movie.jpg" for row in covers_before
    )
    candidate_id = _move_and_fingerprint_candidate(
        env,
        source.id,
        category="videos",
        old_name="Movie.mp4",
        new_name="Renamed.mp4",
    )
    assert not any(row["item_id"] == candidate_id for row in _local_covers(env.database))

    env.maintenance.relink_item(source.id, candidate_id)

    assert not any(row["item_id"] == source.id for row in _local_covers(env.database))
    item = next(item for item in env.library.list_items("videos") if item.id == source.id)
    assert item.name == "Renamed.mp4"
    assert CoverService(env.database, env.paths).describe(item).source == "none"


def test_relink_still_refuses_candidate_with_manual_cover(tmp_path, resolver_class):
    env = _make_env(tmp_path, resolver_class)
    source_id, root_dir = _folder_source(env)
    candidate_id = _move_and_fingerprint_candidate(
        env,
        source_id,
        category="games",
        old_name="Old Game",
        new_name="New Game",
    )
    sample = tmp_path / "manual.jpg"
    Image.new("RGB", (4, 4), (200, 30, 30)).save(sample, format="JPEG")
    CoverService(env.database, env.paths).set_manual_cover(candidate_id, sample)
    before = {
        table: _rows(env.database, table)
        for table in (
            "library_items",
            "library_item_fingerprints",
            "item_local_covers",
            "item_manual_covers",
        )
    }

    with pytest.raises(MaintenanceError, match="manual cover"):
        env.maintenance.relink_item(source_id, candidate_id)

    after = {
        table: _rows(env.database, table)
        for table in (
            "library_items",
            "library_item_fingerprints",
            "item_local_covers",
            "item_manual_covers",
        )
    }
    assert after == before
    assert any(row["id"] == candidate_id for row in after["library_items"])
    assert (root_dir / "New Game" / "cover.jpg").is_file()


def test_undo_item_relink_restores_source_and_candidate_local_covers(tmp_path, resolver_class):
    env = _make_env(tmp_path, resolver_class)
    source_id, root_dir = _folder_source(env)
    fixed_detected = "2026-01-01T12:00:00+00:00"
    _execute(
        env.database,
        """
        UPDATE item_local_covers
        SET relative_path = ?, detected_at = ?
        WHERE item_id = ?
        """,
        ("old-local.jpg", fixed_detected, source_id),
    )
    candidate_id = _move_and_fingerprint_candidate(
        env,
        source_id,
        category="games",
        old_name="Old Game",
        new_name="New Game",
    )
    before_local_covers = _local_covers(env.database)
    assert {row["item_id"] for row in before_local_covers} == {source_id, candidate_id}
    source_before = next(row for row in before_local_covers if row["item_id"] == source_id)
    candidate_before = next(row for row in before_local_covers if row["item_id"] == candidate_id)
    assert source_before["relative_path"] == "old-local.jpg"
    assert candidate_before["relative_path"] == "cover.jpg"

    history_id = env.maintenance.relink_item(source_id, candidate_id)
    relinked_covers = _local_covers(env.database)
    assert len(relinked_covers) == 1
    assert relinked_covers[0]["item_id"] == source_id
    assert relinked_covers[0]["relative_path"] == "cover.jpg"

    assert env.maintenance.undo(history_id) is None

    assert _local_covers(env.database) == before_local_covers
    item_ids = {row["id"] for row in _rows(env.database, "library_items")}
    assert item_ids == {source_id, candidate_id}
    candidate_item = next(
        item for item in env.library.list_items("games") if item.id == candidate_id
    )
    description = CoverService(env.database, env.paths).describe(candidate_item)
    assert description.source == "local"
    assert description.path is not None
    assert Path(description.path).resolve() == (root_dir / "New Game" / "cover.jpg").resolve()
