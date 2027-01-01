from __future__ import annotations

import re
import shutil
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest

from media_library.database import Database
from media_library.library import (
    CATEGORY_FOLDER_NAMES,
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryScanCancelled,
    LibraryService,
    WindowsVolumeResolver,
)
from media_library.paths import AppPaths


def _write(path: Path, size: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _make_service(tmp_path: Path, resolver_class):
    volume = tmp_path / "volume"
    volume.mkdir()
    # The catalog database stays on the local machine; only media lives on the
    # simulated removable volume.
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = resolver_class({"VOL1": volume, "LOCAL1": tmp_path})
    return LibraryService(database, paths, resolver), resolver, volume, paths, database


def test_default_library_seeds_folders_once(tmp_path: Path, resolver_class) -> None:
    service, resolver, volume, paths, _database = _make_service(tmp_path, resolver_class)
    assert service.list_roots() == []

    service.ensure_default_library()
    roots = service.list_roots()
    assert [root.category for root in roots] == list(FOLDER_CATEGORIES)
    for root in roots:
        expected = paths.home / CATEGORY_FOLDER_NAMES[root.category]
        assert root.is_default is True
        assert root.online is True
        assert root.resolved_root == expected.resolve()
        assert expected.is_dir()
        assert root.relative_path == f"home/{CATEGORY_FOLDER_NAMES[root.category]}"
    first_ids = [root.id for root in roots]

    service.ensure_default_library()
    assert [root.id for root in service.list_roots()] == first_ids

    games_root = next(root for root in roots if root.category == "games")
    assert service.remove_root(games_root.id) is True
    service.ensure_default_library()
    assert games_root.id not in [root.id for root in service.list_roots()]
    assert (paths.home / "游戏").is_dir()


def test_scan_cooperatively_cancels_before_committing_root(tmp_path: Path, resolver_class) -> None:
    service, _resolver, _volume, _paths, _database = _make_service(tmp_path, resolver_class)
    service.ensure_default_library()
    _write(service.paths.home / "游戏" / "新作品" / "Game.exe")

    calls = 0

    def cancelled() -> bool:
        nonlocal calls
        calls += 1
        return calls >= 4

    with pytest.raises(LibraryScanCancelled):
        service.scan(is_cancelled=cancelled)
    assert calls >= 4
    assert service.list_items("games") == []


def test_top_level_scan_and_search(tmp_path: Path, resolver_class) -> None:
    service, _resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    contents = {
        "games/Game A/Game.exe": 10,
        "games/Game A/sub/deep.bin": 5,
        "games/Game B/readme.txt": 3,
        "games/Loose Game.EXE": 25,
        "games/Notes.txt": 4,
        "games/.hidden": 1,
        "games/Thumbs.db": 1,
        "games/100%_notes.txt": 2,
        "anime/Show/episode01.mkv": 5,
        "anime/loose episode.mkv": 8,
        "videos/Clip.mp4": 11,
        "videos/Clip.srt": 2,
        "voice/lyrics.lrc": 2,
        "images/Art.PNG": 7,
        "voice/Works/RJ001/track.mp3": 9,
    }
    for relative, size in contents.items():
        _write(volume / relative, size)
    for category in FOLDER_CATEGORIES:
        service.add_root(category, volume / category)

    report = service.scan()
    assert len(report.roots) == 5
    assert all(result.status == "scanned" for result in report.roots)
    assert report.error_count == report.offline_count == 0

    counts = service.counts_by_category()
    assert counts["games"] == 5
    assert counts["anime"] == 2
    assert counts["videos"] == counts["images"] == counts["voice"] == 1
    assert counts["all"] == 10

    all_items = service.list_items("all")
    assert [item.category for item in all_items] == sorted(
        (item.category for item in all_items), key=FOLDER_CATEGORIES.index
    )
    assert all(item.availability == "available" for item in all_items)
    assert "Game.exe" not in [item.name for item in all_items]
    assert "deep.bin" not in [item.name for item in all_items]
    assert "track.mp3" not in [item.name for item in all_items]
    assert ".hidden" not in [item.name for item in all_items]
    assert "Thumbs.db" not in [item.name for item in all_items]
    assert "Clip.srt" not in [item.name for item in all_items]
    assert "lyrics.lrc" not in [item.name for item in all_items]

    games = service.list_items("games")
    by_name = {item.name: item for item in games}
    assert set(by_name) == {"Game A", "Game B", "Loose Game.EXE", "Notes.txt", "100%_notes.txt"}
    assert by_name["Game A"].kind == "folder"
    assert by_name["Game A"].size_bytes is None
    assert by_name["Loose Game.EXE"].kind == "exe"
    assert by_name["Loose Game.EXE"].title == "Loose Game"
    assert by_name["Loose Game.EXE"].size_bytes == 25
    assert by_name["Notes.txt"].kind == "txt"
    assert Path(by_name["Loose Game.EXE"].full_path) == volume / "games" / "Loose Game.EXE"
    assert Path(by_name["Loose Game.EXE"].root_path) == volume / "games"
    assert [item.title for item in service.list_items("games", "game")] == [
        "Game A",
        "Game B",
        "Loose Game",
    ]
    assert [item.name for item in service.list_items("games", "%")] == ["100%_notes.txt"]
    assert [item.name for item in service.list_items("games", "_")] == ["100%_notes.txt"]
    assert [item.name for item in service.list_items("all", "EPISODE")] == ["loose episode.mkv"]
    assert [item.id for item in service.list_items("games", "GAME A")] == [by_name["Game A"].id]
    assert service.list_items("bookmarks") == []
    assert service.list_items("bookmarks", "anything") == []
    with pytest.raises(LibraryError):
        service.list_items("mystery")


def test_scan_hides_legacy_ignored_sidecar_items_without_deleting(
    tmp_path: Path, resolver_class
) -> None:
    service, _resolver, _volume, paths, database = _make_service(tmp_path, resolver_class)
    service.ensure_default_library()
    _write(paths.home / "视频" / "Clip.mp4", 8)
    service.scan(categories=["videos"])
    root = next(
        root
        for root in service.list_roots("videos")
        if root.resolved_root == (paths.home / "视频").resolve()
    )
    with closing(database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind,
                size_bytes, modified_ns, is_missing, indexed_at
            ) VALUES (
                ?, 'Clip.srt', 'Clip.srt', 'Clip', 'videos', 'srt',
                2, 1, 0, '2026-12-14T00:00:00+00:00'
            )
            """,
            (root.id,),
        )
        connection.commit()
        legacy_id = connection.execute(
            "SELECT id FROM library_items WHERE relative_path = 'Clip.srt'"
        ).fetchone()["id"]

    report = service.scan(categories=["videos"])
    assert [item.name for item in service.list_items("videos")] == ["Clip.mp4"]
    assert service.counts_by_category()["videos"] == 1
    assert report.roots[0].missing == 0
    with closing(database.connect()) as connection:
        hidden = connection.execute(
            "SELECT is_ignored, is_missing FROM library_items WHERE id = ?", (legacy_id,)
        ).fetchone()
    assert hidden is not None
    assert (int(hidden["is_ignored"]), int(hidden["is_missing"])) == (1, 0)


def test_offline_volume_retains_history_and_follows_new_mount(
    tmp_path: Path, resolver_class
) -> None:
    service, resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Game A" / "Game.exe", 10)
    _write(volume / "anime" / "Show" / "episode01.mkv", 8)
    game_root = service.add_root("games", volume / "games")
    service.add_root("anime", volume / "anime")
    service.scan()
    before = service.list_items("all")
    before_ids = [item.id for item in before]
    assert len(before) == 2

    resolver.remove("VOL1")
    offline = service.list_items("all")
    assert [item.id for item in offline] == before_ids
    assert {item.availability for item in offline} == {"offline"}
    assert all(not root.online for root in service.list_roots())
    report = service.scan()
    assert report.offline_count == 2
    assert report.indexed_count == 0
    assert [item.id for item in service.list_items("all")] == before_ids
    assert service.counts_by_category()["all"] == 2

    moved = tmp_path / "volume_moved"
    volume.rename(moved)
    resolver.register("VOL1", moved)
    reconnected = service.list_items("all")
    assert [item.id for item in reconnected] == before_ids
    assert {item.availability for item in reconnected} == {"available"}
    assert all(item.full_path.startswith(str(moved)) for item in reconnected)
    assert next(root for root in service.list_roots() if root.id == game_root.id).resolved_root == (
        moved / "games"
    )
    report = service.scan()
    assert report.offline_count == 0
    assert all(item.availability == "available" for item in service.list_items("all"))


def test_removed_entry_is_kept_as_missing_then_restored(tmp_path: Path, resolver_class) -> None:
    service, _resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    (volume / "games" / "Game A").mkdir(parents=True)
    (volume / "games" / "Game B").mkdir(parents=True)
    root = service.add_root("games", volume / "games")
    service.scan()
    game_b = next(item for item in service.list_items("games") if item.name == "Game B")

    shutil.rmtree(volume / "games" / "Game B")
    service.scan(root_ids=[root.id])
    missing = next(item for item in service.list_items("games") if item.id == game_b.id)
    assert missing.is_missing is True
    assert missing.availability == "missing"
    assert service.counts_by_category()["games"] == 2

    (volume / "games" / "Game B").mkdir()
    service.scan(root_ids=[root.id])
    restored = next(item for item in service.list_items("games") if item.id == game_b.id)
    assert restored.is_missing is False
    assert restored.availability == "available"


def test_scan_sets_preserves_and_clears_missing_at(tmp_path: Path, resolver_class) -> None:
    service, resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    (volume / "games" / "Game A").mkdir(parents=True)
    (volume / "games" / "Game B").mkdir(parents=True)
    root = service.add_root("games", volume / "games")
    service.scan()
    game_a = next(item for item in service.list_items("games") if item.name == "Game A")
    game_b = next(item for item in service.list_items("games") if item.name == "Game B")
    assert game_a.missing_at is None
    assert game_b.missing_at is None

    # A newly missing entry gets a UTC timestamp.
    shutil.rmtree(volume / "games" / "Game A")
    service.scan(root_ids=[root.id])
    missing = next(item for item in service.list_items("games") if item.id == game_a.id)
    assert missing.is_missing is True
    assert missing.availability == "missing"
    assert missing.missing_at is not None
    first_missing_at = missing.missing_at
    assert datetime.fromisoformat(first_missing_at).utcoffset() is not None

    # Still missing on a later scan: the original timestamp is preserved.
    service.scan(root_ids=[root.id])
    again = next(item for item in service.list_items("games") if item.id == game_a.id)
    assert again.is_missing is True
    assert again.missing_at == first_missing_at

    # An offline root leaves every item untouched: the missing timestamp is
    # preserved and available items are not newly stamped as missing.
    resolver.remove("VOL1")
    assert service.scan().offline_count == 1
    offline = {item.name: item for item in service.list_items("games")}
    assert {item.availability for item in offline.values()} == {"offline"}
    assert offline["Game A"].missing_at == first_missing_at
    assert offline["Game B"].missing_at is None

    # The matching entry re-appears: same item id, missing_at cleared.
    resolver.register("VOL1", volume)
    (volume / "games" / "Game A").mkdir()
    service.scan(root_ids=[root.id])
    restored = next(item for item in service.list_items("games") if item.id == game_a.id)
    assert restored.is_missing is False
    assert restored.availability == "available"
    assert restored.missing_at is None


def test_add_remove_root_never_touches_media(tmp_path: Path, resolver_class) -> None:
    service, _resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Game A" / "Game.exe")
    games_dir = volume / "games"
    root = service.add_root("games", games_dir)
    with pytest.raises(LibraryError):
        service.add_root("games", games_dir)
    with pytest.raises(LibraryError):
        service.add_root("bookmarks", games_dir)
    with pytest.raises(LibraryError):
        service.add_root("games", volume / "does-not-exist")
    service.scan()
    assert service.counts_by_category()["games"] == 1

    assert service.remove_root(root.id) is True
    assert service.remove_root(root.id) is False
    assert service.counts_by_category()["games"] == 0
    assert (games_dir / "Game A" / "Game.exe").is_file()


def test_catalog_stats_cover_availability_and_favorites(tmp_path: Path, resolver_class) -> None:
    service, resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Game A" / "Game.exe", 10)
    _write(volume / "games" / "Loose.exe", 24)
    _write(volume / "voice" / "Track.mp3", 16)
    service.add_root("games", volume / "games")
    service.add_root("voice", volume / "voice")
    service.scan()
    items = {item.name: item for item in service.list_items("all")}
    assert service.catalog_stats().total == 3
    assert service.set_favorite(items["Loose.exe"].id, True) is True

    stats = service.catalog_stats()
    # Folder entries carry no size; only the two files contribute bytes.
    assert (stats.total, stats.available, stats.offline, stats.missing) == (3, 3, 0, 0)
    assert stats.favorites == 1
    assert stats.size_bytes == 24 + 16

    (volume / "games" / "Loose.exe").unlink()
    service.scan()
    stats = service.catalog_stats()
    assert (stats.total, stats.available, stats.offline, stats.missing) == (3, 2, 0, 1)
    assert stats.favorites == 1

    resolver.remove("VOL1")
    stats = service.catalog_stats()
    # While the volume is offline, every indexed item counts as offline rather
    # than missing; last known sizes and favorite flags remain readable.
    assert (stats.total, stats.available, stats.offline, stats.missing) == (3, 0, 3, 0)
    assert stats.favorites == 1
    assert stats.size_bytes == 40


def test_case_only_rename_keeps_item_identity_and_accounting(
    tmp_path: Path, resolver_class
) -> None:
    service, _resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Loose.exe", 10)
    service.add_root("games", volume / "games")
    service.scan()
    original = service.list_items("games")[0]
    assert service.set_favorite(original.id, True) is True

    (volume / "games" / "Loose.exe").rename(volume / "games" / "loose.exe")
    report = service.scan()

    items = service.list_items("games")
    assert len(items) == 1
    renamed = items[0]
    assert renamed.id == original.id
    assert renamed.relative_path == "loose.exe"
    assert renamed.is_favorite is True
    assert renamed.availability == "available"
    assert report.roots[0].new_item_ids == ()
    stats = service.catalog_stats()
    assert (stats.total, stats.available, stats.missing, stats.favorites) == (1, 1, 0, 1)
    assert stats.size_bytes == 10


def test_get_items_by_ids_matches_full_rows_and_preserves_offline_state(
    tmp_path: Path, resolver_class
) -> None:
    service, resolver, volume, _paths, _database = _make_service(tmp_path, resolver_class)
    _write(volume / "games" / "Game A" / "Game.exe", 10)
    _write(volume / "games" / "Loose.exe", 24)
    _write(volume / "voice" / "Track.mp3", 16)
    service.add_root("games", volume / "games")
    service.add_root("voice", volume / "voice")
    service.scan()
    all_items = service.list_items("all")
    by_id = {item.id: item for item in all_items}
    selected_ids = [all_items[0].id, all_items[-1].id]

    selected = service.get_items_by_ids([*selected_ids, selected_ids[0], 99999])
    assert set(selected) == set(selected_ids)
    assert all(selected[item_id] == by_id[item_id] for item_id in selected_ids)
    assert service.get_items_by_ids([]) == {}

    resolver.remove("VOL1")
    offline = service.get_items_by_ids(selected_ids)
    assert {item.availability for item in offline.values()} == {"offline"}
    assert {item.id for item in offline.values()} == set(selected_ids)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 volume API test")
def test_windows_volume_identity_and_mount_lookup(tmp_path: Path) -> None:
    folder = tmp_path / "library volume test"
    folder.mkdir()
    resolver = WindowsVolumeResolver()
    identity = resolver.identify(folder)
    assert re.fullmatch(r"[0-9A-F]{8}", identity.serial)
    assert identity.relative_path.endswith("library volume test")
    mounted = resolver.locate(identity.serial, folder)
    assert mounted is not None
    assert mounted == Path(mounted.anchor)
    assert mounted / Path(identity.relative_path) == folder.resolve()
    assert resolver.locate("00000000", folder) is None
