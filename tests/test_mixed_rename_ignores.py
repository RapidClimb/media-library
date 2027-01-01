"""F-12: mixed collection rename keeps ignored members ignored."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from conftest import FakeVolumeResolver

import media_library.mixed.service_write as mixed_write
from media_library.database import Database
from media_library.library import LibraryService
from media_library.mixed import MixedCollectionError, MixedCollectionService
from media_library.paths import AppPaths


def _env(tmp_path: Path):
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_writable()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = FakeVolumeResolver({"test-volume": tmp_path})
    library = LibraryService(database, paths, resolver=resolver)
    library.ensure_default_library()
    service = MixedCollectionService(database, paths, library)
    return database, service


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _ignored(database: Database) -> dict[str, tuple[str, str]]:
    with closing(database.connect()) as connection:
        rows = connection.execute(
            "SELECT path_key, relative_path, kind FROM mixed_ignored_paths"
        ).fetchall()
    return {str(row["path_key"]): (str(row["relative_path"]), str(row["kind"])) for row in rows}


def test_folder_rename_rewrites_ignored_member_prefix_and_scan_stays_hidden(
    tmp_path: Path,
) -> None:
    database, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "Album" / "keep.jpg")
    _write(root / "Album" / "drop.jpg")
    _write(root / "Album" / "sub" / "x.jpg")
    _write(root / "Other" / "y.jpg")
    service.scan()
    collections = {item.name: item for item in service.list_collections()}
    album = collections["Album"]
    other = collections["Other"]
    roots = {member.name: member for member in service.list_root_members(album.id)}
    assert service.remove_members([roots["drop.jpg"].id]) == 1
    sub = roots["sub"]
    sub_children = service.list_child_members(sub.id)
    assert service.remove_members([sub_children[0].id]) == 1
    other_member = service.list_root_members(other.id)[0]
    assert service.remove_members([other_member.id]) == 1
    before = _ignored(database)
    assert set(before) == {"album/drop.jpg", "album/sub/x.jpg", "other/y.jpg"}

    renamed = service.rename_collection(album.id, "Renamed")

    assert renamed.name == "Renamed"
    assert (renamed.source_relpath, renamed.source_key) == ("Renamed", "renamed")
    assert (root / "Renamed").is_dir()
    assert not (root / "Album").exists()
    after = _ignored(database)
    assert set(after) == {"renamed/drop.jpg", "renamed/sub/x.jpg", "other/y.jpg"}
    assert after["renamed/drop.jpg"] == ("Renamed/drop.jpg", "member")
    assert after["renamed/sub/x.jpg"] == ("Renamed/sub/x.jpg", "member")
    assert after["other/y.jpg"] == before["other/y.jpg"]
    assert "album/drop.jpg" not in after
    assert "album/sub/x.jpg" not in after

    report = service.scan()

    assert report.ok
    album_roots = {member.name for member in service.list_root_members(renamed.id)}
    assert album_roots == {"keep.jpg", "sub"}
    sub_node = next(
        member for member in service.list_root_members(renamed.id) if member.name == "sub"
    )
    assert service.list_child_members(sub_node.id) == []
    assert service.list_root_members(other.id) == []


def test_folder_case_only_rename_updates_ignored_relative_path(tmp_path: Path) -> None:
    database, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "Album" / "keep.jpg")
    _write(root / "Album" / "sub" / "x.jpg")
    service.scan()
    album = service.list_collections()[0]
    sub = next(member for member in service.list_root_members(album.id) if member.name == "sub")
    x_node = service.list_child_members(sub.id)[0]
    assert service.remove_members([x_node.id]) == 1

    renamed = service.rename_collection(album.id, "album")

    assert (renamed.source_relpath, renamed.source_key) == ("album", "album")
    assert _ignored(database) == {"album/sub/x.jpg": ("album/sub/x.jpg", "member")}
    assert service.scan().ok
    assert [member.name for member in service.list_root_members(renamed.id)] == ["keep.jpg", "sub"]


def test_folder_rename_merge_existing_target_ignore_without_losing_ignore(
    tmp_path: Path,
) -> None:
    database, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "Old" / "sub" / "x.jpg")
    _write(root / "Old" / "keep.jpg")
    service.scan()
    old = service.list_collections()[0]
    sub = next(member for member in service.list_root_members(old.id) if member.name == "sub")
    assert service.remove_members([service.list_child_members(sub.id)[0].id]) == 1
    with closing(database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO mixed_ignored_paths(path_key, relative_path, kind, ignored_at)
            VALUES (?, ?, ?, ?)
            """,
            ("new/sub/x.jpg", "Existing/sub/x.jpg", "member", "2026-12-28T00:00:00+00:00"),
        )
        connection.commit()

    renamed = service.rename_collection(old.id, "New")

    assert renamed.source_key == "new"
    assert _ignored(database) == {"new/sub/x.jpg": ("Existing/sub/x.jpg", "member")}
    assert service.scan().ok
    assert {m.name for m in service.list_root_members(renamed.id)} == {"keep.jpg", "sub"}


def test_loose_file_rename_preserves_member_ignore_marker(tmp_path: Path) -> None:
    database, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "photo.jpg")
    service.scan()
    collection = service.list_collections()[0]
    member = service.list_root_members(collection.id)[0]
    assert service.remove_members([member.id]) == 1
    assert _ignored(database) == {"photo.jpg::member": ("photo.jpg", "member")}

    renamed = service.rename_collection(collection.id, "Vacation")

    assert renamed.name == "Vacation"
    assert (renamed.source_relpath, renamed.source_key) == ("photo.jpg", "photo.jpg")
    assert _ignored(database) == {"photo.jpg::member": ("photo.jpg", "member")}
    assert service.scan().ok
    assert service.list_root_members(renamed.id) == []
    service.restore_ignored_path("photo.jpg::member")
    assert [m.name for m in service.list_root_members(renamed.id)] == ["photo.jpg"]


def test_rename_folder_db_failure_rolls_back_filesystem_and_ignores(tmp_path: Path) -> None:
    database, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "Album" / "keep.jpg")
    _write(root / "Album" / "drop.jpg")
    service.scan()
    album = service.list_collections()[0]
    drop = next(
        member for member in service.list_root_members(album.id) if member.name == "drop.jpg"
    )
    assert service.remove_members([drop.id]) == 1
    before = _ignored(database)
    with closing(database.connect()) as connection:
        connection.execute(
            """
            CREATE TRIGGER fail_mixed_ignored_migration
            BEFORE UPDATE ON mixed_ignored_paths
            BEGIN
                SELECT RAISE(ABORT, 'forced ignore migration failure');
            END
            """
        )
        connection.commit()
    try:
        with pytest.raises(sqlite3.DatabaseError):
            service.rename_collection(album.id, "Renamed")
    finally:
        with closing(database.connect()) as connection:
            connection.execute("DROP TRIGGER fail_mixed_ignored_migration")
            connection.commit()

    assert (root / "Album").is_dir()
    assert not (root / "Renamed").exists()
    current = service.get_collection(album.id)
    assert (current.name, current.source_relpath, current.source_key) == (
        "Album",
        "Album",
        "album",
    )
    assert _ignored(database) == before
    assert service.scan().ok
    assert {m.name for m in service.list_root_members(album.id)} == {"keep.jpg"}


def test_rename_folder_filesystem_failure_leaves_db_and_ignores_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "Album" / "keep.jpg")
    _write(root / "Album" / "drop.jpg")
    service.scan()
    album = service.list_collections()[0]
    drop = next(
        member for member in service.list_root_members(album.id) if member.name == "drop.jpg"
    )
    assert service.remove_members([drop.id]) == 1
    before = _ignored(database)

    def fail_rename(src, dst):
        raise OSError("folder is locked")

    monkeypatch.setattr(mixed_write.os, "rename", fail_rename)
    with pytest.raises(MixedCollectionError):
        service.rename_collection(album.id, "Renamed")

    assert (root / "Album").is_dir()
    current = service.get_collection(album.id)
    assert (current.name, current.source_relpath, current.source_key) == (
        "Album",
        "Album",
        "album",
    )
    assert _ignored(database) == before
