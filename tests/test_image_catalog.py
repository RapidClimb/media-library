from __future__ import annotations

import os
from pathlib import Path

from conftest import FakeVolumeResolver

import media_library.images.service as image_service_module
from media_library.collections import CollectionService
from media_library.database import Database
from media_library.images import ImageCatalogService
from media_library.library import LibraryService
from media_library.mixed import MixedCollectionService
from media_library.paths import AppPaths


def _env(tmp_path: Path):
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_writable()
    database = Database(paths.database_path)
    assert database.initialize() == 24
    library = LibraryService(database, paths, resolver=FakeVolumeResolver({"v": tmp_path}))
    library.ensure_default_library()
    collections = CollectionService(database)
    images = ImageCatalogService(library, collections)
    mixed = MixedCollectionService(database, paths, library)
    return paths, database, library, collections, images, mixed


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_root_entries_show_uncollected_images_folders_and_image_collections(
    tmp_path: Path,
) -> None:
    paths, _db, library, collections, images, _mixed = _env(tmp_path)
    _write(paths.home / "图片" / "solo 10.jpg")
    _write(paths.home / "图片" / "solo 2.jpg")
    _write(paths.home / "图片" / "旅行" / "10.jpg")
    _write(paths.home / "图片" / "旅行" / "2.jpg")
    _write(paths.home / "图片" / "旅行" / "子目录" / "3.png")
    _write(paths.home / "图片" / "readme.txt")
    _write(paths.home / "视频" / "movie.mp4")
    library.scan()
    items = {item.name: item for item in library.list_items("all")}

    no_image = collections.create_collection("无图合集")
    collections.add_items(no_image.id, [items["movie.mp4"].id])
    with_images = collections.create_collection("旅行合集")
    collections.add_items(
        with_images.id,
        [items["旅行"].id, items["movie.mp4"].id],
    )
    assert collections.image_member_ids() == {items["旅行"].id}
    entries = images.root_entries()
    by_title = {entry.title: entry for entry in entries}
    assert "无图合集" not in by_title
    assert by_title["旅行合集"].kind == "collection"
    assert by_title["旅行合集"].availability == "available"
    assert by_title["旅行合集"].cover_path is not None
    assert Path(by_title["旅行合集"].cover_path).name == "2.jpg"  # natural order
    assert by_title["旅行合集"].image_count >= 2
    assert "旅行" not in by_title
    assert "solo 2" in by_title and "solo 10" in by_title
    assert by_title["solo 2"].cover_path == str(paths.home / "图片" / "solo 2.jpg")

    album = images.open_collection(with_images.id)
    assert album.title == "旅行合集"
    assert [image.name for image in album.images] == []
    assert [folder.name for folder in album.folders] == ["旅行"]
    assert album.folders[0].image_count == 3
    assert album.folders[0].folder_count == 1
    folder_view = images.open_folder(album.folders[0].path, title="旅行")
    assert [image.name for image in folder_view.images] == ["2.jpg", "10.jpg"]
    assert [folder.name for folder in folder_view.folders] == ["子目录"]
    nested = images.open_folder(folder_view.folders[0].path)
    assert [image.name for image in nested.images] == ["3.png"]


def test_mixed_membership_hides_direct_image_but_keeps_existing_collection_card(
    tmp_path: Path,
) -> None:
    paths, _db, library, collections, images, mixed = _env(tmp_path)
    _write(paths.home / "图片" / "only mixed.jpg")
    _write(paths.home / "图片" / "collected.jpg")
    library.scan()
    items = {item.name: item for item in library.list_items("all")}
    collection = collections.create_collection("内置")
    collections.add_items(collection.id, [items["collected.jpg"].id])
    mixed_collection = mixed.create_collection("混合")
    mixed.add_library_items(
        mixed_collection.id,
        [items["collected.jpg"].id, items["only mixed.jpg"].id],
    )
    assert library.list_items("images") == []
    assert {item.name for item in library.list_items("all")} >= {
        "only mixed.jpg",
        "collected.jpg",
    }
    entries = images.root_entries()
    assert [entry.title for entry in entries] == ["内置"]
    assert images.open_collection(collection.id).images[0].name == "collected.jpg"


def test_collection_custom_cover_and_root_entry_metadata(tmp_path: Path) -> None:
    paths, _db, library, collections, images, _mixed = _env(tmp_path)
    _write(paths.home / "图片" / "a.jpg")
    _write(paths.home / "图片" / "b.jpg")
    library.scan()
    items = {item.name: item for item in library.list_items("all")}
    collection = collections.create_collection("自定义封面")
    collections.add_items(collection.id, [items["a.jpg"].id, items["b.jpg"].id])
    collections.update_collection(collection.id, cover_item_id=items["b.jpg"].id)
    entry = images.root_entries()[0]
    assert Path(entry.cover_path or "").name == "b.jpg"
    assert entry.ref().collection_id == collection.id


def test_root_entries_reuses_folder_scan_across_shared_collections(
    tmp_path: Path, monkeypatch
) -> None:
    paths, _db, library, collections, images, _mixed = _env(tmp_path)
    album_path = paths.home / "图片" / "相册"
    _write(album_path / "2.jpg")
    _write(album_path / "10.jpg")
    library.scan(["images"])
    folder = next(item for item in library.list_items("images") if item.name == "相册")
    first = collections.create_collection("合集一")
    second = collections.create_collection("合集二")
    collections.add_items(first.id, [folder.id])
    collections.add_items(second.id, [folder.id])

    real_scandir = os.scandir
    scanned: list[Path] = []

    def tracked_scandir(path):
        scanned.append(Path(path))
        return real_scandir(path)

    monkeypatch.setattr(image_service_module.os, "scandir", tracked_scandir)
    entries = images.root_entries()
    assert {entry.title for entry in entries} == {"合集一", "合集二"}
    assert all((entry.image_count, entry.folder_count) == (2, 0) for entry in entries)
    assert scanned.count(album_path) == 1
