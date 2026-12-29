"""D3 link boundaries: top-level, mixed, import and local sidecar links."""

from __future__ import annotations

import os
import shutil
import stat
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

from conftest import FakeVolumeResolver
from junction_support import create_junction

from media_library import filesystem as filesystem_module
from media_library.database import Database
from media_library.import_preview import preview_import
from media_library.library import LibraryService
from media_library.media_files import discover_media_files
from media_library.metadata import local_service as local_service_module
from media_library.metadata import local_sources as local_sources_module
from media_library.metadata.local_sources import discover_local_cover
from media_library.mixed import MixedCollectionService
from media_library.paths import AppPaths
from media_library.text_index import FullTextIndex


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _make_library(tmp_path: Path):
    volume = tmp_path / "volume"
    volume.mkdir()
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = FakeVolumeResolver({"LOCAL1": tmp_path})
    library = LibraryService(database, paths, resolver)
    return library, database, paths, volume


def _make_mixed(tmp_path: Path):
    volume = tmp_path / "volume"
    volume.mkdir()
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_writable()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = FakeVolumeResolver({"LOCAL1": tmp_path})
    library = LibraryService(database, paths, resolver)
    library.ensure_default_library()
    mixed = MixedCollectionService(database, paths, library)
    return mixed, library, database


def _fake_reparse_info(real: os.stat_result) -> SimpleNamespace:
    return SimpleNamespace(
        st_mode=stat.S_IFREG | 0o666,
        st_size=real.st_size,
        st_mtime_ns=real.st_mtime_ns,
        st_file_attributes=0x400,
        st_reparse_tag=0xA000000C,
    )


class _FakeReparseEntry:
    """Simulates a Windows file symlink followed by Path-style checks."""

    def __init__(self, name: str, path: Path, real: os.stat_result) -> None:
        self.name = name
        self.path = str(path)
        self._info = _fake_reparse_info(real)

    def is_file(self) -> bool:
        return True

    def is_dir(self) -> bool:
        return False

    def stat(self, *, follow_symlinks: bool = True) -> SimpleNamespace:
        del follow_symlinks
        return self._info


class _FakeScandir:
    def __init__(self, entries: list[_FakeReparseEntry]) -> None:
        self._entries = entries

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *exc) -> bool:
        return False


# --------------------------------------------------------------------------- library top-level scan
def test_top_level_junction_is_skipped_and_real_folder_indexed(tmp_path: Path) -> None:
    library, _database, _paths, volume = _make_library(tmp_path)
    images = volume / "images"
    _write(images / "Real" / "a.png")
    outside = tmp_path / "outside"
    _write(outside / "secret.png")
    create_junction(outside, images / "Linked")
    library.add_root("images", images)

    report = library.scan(["images"])
    result = report.roots[0]
    assert result.status == "scanned"
    assert result.indexed == 1
    assert result.skipped == 1
    assert result.failed == 0
    assert [item.name for item in library.list_items("images")] == ["Real"]

    again = library.scan(["images"])
    assert again.roots[0].indexed == 1
    assert again.roots[0].failed == 0
    assert [item.name for item in library.list_items("images")] == ["Real"]


def test_top_level_item_replaced_by_junction_is_kept_missing(tmp_path: Path) -> None:
    library, database, _paths, volume = _make_library(tmp_path)
    images = volume / "images"
    _write(images / "Album" / "a.png")
    library.add_root("images", images)
    library.scan(["images"])
    item = library.list_items("images")[0]
    library.set_favorite(item.id, True)

    shutil.rmtree(images / "Album")
    outside = tmp_path / "outside"
    _write(outside / "b.png")
    create_junction(outside, images / "Album")
    report = library.scan(["images"])
    assert report.roots[0].skipped == 1
    assert report.roots[0].failed == 0
    with closing(database.connect()) as connection:
        row = connection.execute(
            "SELECT id, kind, is_missing, favorite FROM library_items WHERE id = ?",
            (item.id,),
        ).fetchone()
    assert row is not None
    assert (int(row["id"]), str(row["kind"]), int(row["is_missing"]), int(row["favorite"])) == (
        item.id,
        "folder",
        1,
        1,
    )
    assert [entry.id for entry in library.list_items("images")] == [item.id]


# --- single-file media and text ---
def test_single_file_media_and_text_sources_reject_reparse_files(
    tmp_path: Path, monkeypatch
) -> None:
    library, database, _paths, volume = _make_library(tmp_path)
    videos = volume / "videos"
    _write(videos / "Clip.mp4", b"video")
    _write(videos / "Notes.txt", b"outside text marker")
    library.add_root("videos", videos)
    library.scan(["videos"])
    items = {item.name: item for item in library.list_items("videos")}
    clip = items["Clip.mp4"]
    notes = items["Notes.txt"]
    real_lstat = os.lstat
    targets = {
        Path(clip.full_path): _fake_reparse_info(real_lstat(clip.full_path)),
        Path(notes.full_path): _fake_reparse_info(real_lstat(notes.full_path)),
    }

    def fake_lstat(path, *args, **kwargs):
        candidate = Path(path)
        for target, info in targets.items():
            if candidate == target:
                return info
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(filesystem_module.os, "lstat", fake_lstat)
    assert discover_media_files(clip) == []
    report = FullTextIndex(database, library).refresh()
    assert report.discovered == 0
    assert report.indexed == 0
    with closing(database.connect()) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM text_sources WHERE item_id = ?", (notes.id,)
        ).fetchone()[0]
    assert int(count) == 0


# --------------------------------------------------------------------------- mixed collections
def test_mixed_top_level_junction_preserves_collection_and_reports_error(tmp_path: Path) -> None:
    mixed, _library, _database = _make_mixed(tmp_path)
    root = mixed.ensure_root()
    _write(root / "Album" / "a.jpg")
    first = mixed.scan()
    assert first.ok
    collection = mixed.list_collections()[0]
    assert [member.name for member in mixed.list_root_members(collection.id)] == ["a.jpg"]

    outside = tmp_path / "outside"
    _write(outside / "b.jpg")
    (root / "Album").rename(tmp_path / "album_moved")
    create_junction(outside, root / "Album")
    create_junction(outside, root / "NewLink")

    report = mixed.scan()
    assert report.removed == 0
    assert report.ok is False
    assert any("Album" in error for error in report.errors)
    assert [record.id for record in mixed.list_collections()] == [collection.id]
    assert [member.name for member in mixed.list_root_members(collection.id)] == ["a.jpg"]
    assert "NewLink" not in {record.name for record in mixed.list_collections()}


def test_mixed_top_level_stat_failure_preserves_collection_and_reports_error(
    tmp_path: Path, monkeypatch
) -> None:
    mixed, _library, _database = _make_mixed(tmp_path)
    root = mixed.ensure_root()
    _write(root / "Album" / "a.jpg")
    assert mixed.scan().ok
    collection = mixed.list_collections()[0]
    from media_library.mixed import service_scan as mixed_scan_module

    def fake_entry_lstat(entry):
        if entry.name == "Album":
            return None
        return filesystem_module.entry_lstat(entry)

    monkeypatch.setattr(
        mixed_scan_module,
        "entry_lstat",
        fake_entry_lstat,
        raising=False,
    )
    report = mixed.scan()
    assert report.removed == 0
    assert report.errors
    assert report.ok is False
    assert [record.id for record in mixed.list_collections()] == [collection.id]
    assert [member.name for member in mixed.list_root_members(collection.id)] == ["a.jpg"]


def test_mixed_real_folder_deletion_still_removes_collection(tmp_path: Path) -> None:
    mixed, _library, _database = _make_mixed(tmp_path)
    root = mixed.ensure_root()
    _write(root / "Album" / "a.jpg")
    assert mixed.scan().ok
    shutil.rmtree(root / "Album")

    report = mixed.scan()
    assert report.ok
    assert report.removed == 1
    assert mixed.list_collections() == []


# --- import discovery (N1-NEW-01) ---
def test_import_discovery_does_not_follow_top_level_junctions(tmp_path: Path) -> None:
    library, _database, _paths, _volume = _make_library(tmp_path)
    outside_game = tmp_path / "outside_game"
    _write(outside_game / "Game.exe")
    game_source = tmp_path / "imports_game"
    game_source.mkdir()
    create_junction(outside_game, game_source / "linked_game")

    preview = preview_import(game_source, "games", library)
    assert preview.root_count == 0
    assert preview.candidate_count == 0

    outside_media = tmp_path / "outside_media"
    _write(outside_media / "secret.mp4")
    video_source = tmp_path / "imports_videos"
    video_source.mkdir()
    create_junction(outside_media, video_source / "linked_folder")
    _write(video_source / "own.mp4")

    video_preview = preview_import(video_source, "videos", library)
    assert [candidate.name for candidate in video_preview.candidates] == ["own.mp4"]


# --- local metadata / covers (N1-NEW-02) ---
def test_local_sidecar_entry_lists_ignore_reparse_entries(tmp_path: Path, monkeypatch) -> None:
    target = _write(tmp_path / "cover.jpg")
    real = os.lstat(target)
    entry = _FakeReparseEntry("cover.jpg", target, real)
    fake_scandir = lambda _directory: _FakeScandir([entry])  # noqa: E731
    monkeypatch.setattr(local_sources_module.os, "scandir", fake_scandir)
    assert local_sources_module._scandir_files(tmp_path) == {}
    monkeypatch.setattr(local_service_module.os, "scandir", fake_scandir)
    assert local_service_module.LocalMetadataService._top_level_files(tmp_path) == []


def test_local_metadata_reads_and_covers_reject_reparse_paths(tmp_path: Path, monkeypatch) -> None:
    secret = _write(tmp_path / "folder" / "secret.nfo", b"<title>outside</title>")
    clip = _write(tmp_path / "videos" / "Clip.mp4", b"video")
    _write(tmp_path / "videos" / "Clip-poster.png", b"png")
    real_lstat = os.lstat
    reparse_paths = {
        Path(secret): _fake_reparse_info(real_lstat(secret)),
        Path(clip): _fake_reparse_info(real_lstat(clip)),
    }

    def fake_lstat(path, *args, **kwargs):
        candidate = Path(path)
        if candidate in reparse_paths:
            return reparse_paths[candidate]
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(filesystem_module.os, "lstat", fake_lstat)
    assert local_service_module.isolated_local_candidate(secret, "nfo_file") is None
    assert local_service_module.isolated_local_candidate(secret, "lrc_file") is None
    assert discover_local_cover(clip, is_folder=False, category="videos") is None

    outside = tmp_path / "outside_cover"
    _write(outside / "cover.jpg", b"jpg")
    linked_folder = tmp_path / "linked_folder"
    create_junction(outside, linked_folder)
    assert discover_local_cover(linked_folder, is_folder=True) is None


# --- filesystem helper seam (F-15) ---
def test_filesystem_link_helpers_expose_reparse_tag_seam() -> None:
    symlink_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
    junction_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
    symlink_info = SimpleNamespace(
        st_mode=stat.S_IFLNK | 0o777,
        st_file_attributes=0x400,
        st_reparse_tag=symlink_tag,
    )
    junction_info = SimpleNamespace(
        st_mode=stat.S_IFDIR | 0o755,
        st_file_attributes=0x400,
        st_reparse_tag=junction_tag,
    )
    regular_info = SimpleNamespace(
        st_mode=stat.S_IFREG | 0o666,
        st_file_attributes=0x20,
        st_reparse_tag=0,
    )
    assert filesystem_module.is_name_surrogate_link(symlink_info) is True
    assert filesystem_module.is_name_surrogate_link(junction_info) is True
    assert filesystem_module.is_name_surrogate_link(regular_info) is False
    assert filesystem_module.is_link_or_reparse(junction_info) is True
    assert filesystem_module.is_link_or_reparse(regular_info) is False
    assert filesystem_module.reparse_tag(junction_info) == junction_tag
