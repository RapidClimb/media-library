from __future__ import annotations

from pathlib import Path

import pytest
from conftest import FakeVolumeResolver

from media_library.database import Database
from media_library.library import LibraryService
from media_library.mixed import (
    MixedCollectionService,
    MixedMembershipError,
    MixedScanCancelled,
    MixedValidationError,
)
from media_library.paths import AppPaths


def _env(tmp_path: Path):
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_writable()
    database = Database(paths.database_path)
    assert database.initialize() == 25
    resolver = FakeVolumeResolver({"test-volume": tmp_path})
    library = LibraryService(database, paths, resolver=resolver)
    library.ensure_default_library()
    service = MixedCollectionService(database, paths, library)
    return paths, database, library, service


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_scan_discovers_folders_loose_files_and_nested_structure(tmp_path: Path) -> None:
    paths, _db, _library, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "旅行" / "b.jpg")
    _write(root / "旅行" / "a.jpg")
    _write(root / "旅行" / "子目录" / "c.png")
    _write(root / "旅行" / "notes.txt")
    _write(root / "旅行" / ".hidden.jpg")
    _write(root / ".hidden_collection" / "x.jpg")
    _write(root / "散图 10.jpg")
    _write(root / "散图 2.jpg")
    _write(root / "readme.txt")

    report = service.scan()
    assert report.ok
    assert report.created == 3  # 旅行, 散图 10, 散图 2

    collections = service.list_visible_collections()
    by_name = {item.name: item for item in collections}
    assert set(by_name) == {"旅行", "散图 10", "散图 2"}
    album = by_name["旅行"]
    assert album.source_kind == "folder"
    assert album.member_count == 3
    assert album.type_counts["images"] == 3
    assert album.root_count == 3  # two images + one subfolder
    roots = service.list_root_members(album.id)
    assert [member.name for member in roots] == ["a.jpg", "b.jpg", "子目录"]
    subfolder = next(member for member in roots if member.is_folder)
    assert subfolder.category == "images"
    children = service.list_child_members(subfolder.id)
    assert [member.name for member in children] == ["c.png"]
    assert Path(children[0].full_path).read_bytes() == b"x"

    # The scan is idempotent and must never rewrite media bytes.
    again = service.scan()
    assert again.created == 0
    assert Path(children[0].full_path).read_bytes() == b"x"
    assert all(report.ok for report in (report, again))


def test_scan_keeps_manual_order_and_appends_new_root_members(tmp_path: Path) -> None:
    paths, _db, _library, service = _env(tmp_path)
    root = service.ensure_root()
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        _write(root / "相册" / name)
    service.scan()
    album = service.list_visible_collections()[0]
    roots = service.list_root_members(album.id)
    assert [member.name for member in roots] == ["a.jpg", "b.jpg", "c.jpg"]
    service.move_root_member(album.id, roots[2].id, 0)
    assert [member.name for member in service.list_root_members(album.id)] == [
        "c.jpg",
        "a.jpg",
        "b.jpg",
    ]
    _write(root / "相册" / "d.jpg")
    service.scan()
    assert [member.name for member in service.list_root_members(album.id)] == [
        "c.jpg",
        "a.jpg",
        "b.jpg",
        "d.jpg",
    ]
    service.set_cover(album.id, roots[1].id)
    assert service.get_collection(album.id).effective_cover_node_id == roots[1].id
    service.clear_cover(album.id)
    assert service.get_collection(album.id).effective_cover_node_id == roots[2].id
    service.reset_natural_order(album.id)
    assert [member.name for member in service.list_root_members(album.id)] == [
        "a.jpg",
        "b.jpg",
        "c.jpg",
        "d.jpg",
    ]


def test_create_rename_delete_and_restore_never_remove_files(tmp_path: Path) -> None:
    _paths, _db, _library, service = _env(tmp_path)
    created = service.create_collection("新合集")
    assert created.is_empty
    assert service.list_visible_collections() == []
    assert len(service.list_collections()) == 1
    folder = Path(created.source_path)
    _write(folder / "1.jpg", b"image")

    renamed = service.rename_collection(created.id, "改名后")
    assert renamed.name == "改名后"
    assert folder.with_name("改名后").is_dir()

    deleted_path = service.delete_collection(created.id)
    assert deleted_path == folder.with_name("改名后")
    assert deleted_path.is_dir()
    assert (deleted_path / "1.jpg").read_bytes() == b"image"
    assert service.list_collections() == []
    ignored = service.list_ignored_paths()
    assert len(ignored) == 1

    service.scan()
    assert service.list_collections() == []
    service.restore_ignored_path(ignored[0].path_key)
    restored = service.list_collections()
    assert [item.name for item in restored] == ["改名后"]
    assert restored[0].member_count == 1
    assert (deleted_path / "1.jpg").exists()


def test_external_rename_is_new_collection_and_drops_old_metadata(tmp_path: Path) -> None:
    _paths, _db, _library, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "旧名" / "a.jpg")
    _write(root / "旧名" / "b.jpg")
    service.scan()
    old = service.list_collections()[0]
    roots = service.list_root_members(old.id)
    service.move_root_member(old.id, roots[1].id, 0)
    service.set_cover(old.id, roots[1].id)
    (root / "旧名").rename(root / "新名")
    report = service.scan()
    assert report.changed
    records = service.list_collections()
    assert [record.name for record in records] == ["新名"]
    assert records[0].id != old.id
    assert records[0].ordering_mode == "natural"
    assert records[0].cover_node_id is None


def test_add_library_items_enforces_unique_mixed_membership(tmp_path: Path) -> None:
    paths, _db, library, service = _env(tmp_path)
    _write(paths.home / "图片" / "旅行" / "a.jpg")
    _write(paths.home / "视频" / "Movie.mp4")
    library.scan()
    items = {item.name: item for item in library.list_items("all")}
    album_item = next(item for item in items.values() if item.name == "旅行")
    movie_item = next(item for item in items.values() if item.name == "Movie.mp4")

    first = service.create_collection("一")
    second = service.create_collection("二")
    assert service.add_library_items(first.id, [album_item.id, movie_item.id]) == 2
    assert service.add_library_items(first.id, [album_item.id]) == 0
    conflict = service.membership_conflicts([album_item.id, movie_item.id])
    assert conflict[album_item.id].id == first.id
    with pytest.raises(MixedMembershipError) as caught:
        service.add_library_items(second.id, [album_item.id])
    assert caught.value.existing_collection_id == first.id
    assert caught.value.existing_collection_name == "一"

    roots = service.list_root_members(first.id)
    assert {member.library_item_id for member in roots} == {album_item.id, movie_item.id}
    assert all(member.library_item is not None for member in roots)
    removed = service.remove_members([member.id for member in roots])
    assert removed == 2
    assert service.list_root_members(first.id) == []
    assert service.membership_conflicts([album_item.id]) == {}
    assert library.counts_by_category()["images"] >= 1


def test_remove_managed_member_marks_ignore_and_restore_readds(tmp_path: Path) -> None:
    _paths, _db, _library, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "合集" / "keep.jpg")
    _write(root / "合集" / "drop.jpg")
    service.scan()
    album = service.list_visible_collections()[0]
    roots = service.list_root_members(album.id)
    drop = next(member for member in roots if member.name == "drop.jpg")
    assert service.remove_members([drop.id]) == 1
    assert (root / "合集" / "drop.jpg").exists()
    service.scan()
    assert [member.name for member in service.list_root_members(album.id)] == ["keep.jpg"]
    ignored = [entry for entry in service.list_ignored_paths() if entry.kind == "member"]
    assert len(ignored) == 1
    service.restore_ignored_path(ignored[0].path_key)
    assert {member.name for member in service.list_root_members(album.id)} == {
        "keep.jpg",
        "drop.jpg",
    }


def test_scan_validation_cancel_and_unknown_ids(tmp_path: Path) -> None:
    _paths, _db, _library, service = _env(tmp_path)
    root = service.ensure_root()
    _write(root / "合集" / "a.jpg")
    with pytest.raises(MixedScanCancelled):
        service.scan(is_cancelled=lambda: True)
    assert service.list_collections() == []
    with pytest.raises(MixedValidationError):
        service.create_collection("bad/name")
    with pytest.raises(MixedValidationError):
        service.create_collection("CON")
    with pytest.raises(MixedValidationError):
        service.add_library_items(999, [1])
    service.scan()
    collection = service.list_collections()[0]
    with pytest.raises(MixedValidationError):
        service.set_cover(collection.id, 999)
    with pytest.raises(MixedValidationError):
        service.set_manual_order(collection.id, [])
