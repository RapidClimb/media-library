from __future__ import annotations

from pathlib import Path

from junction_support import create_junction

from media_library.app import bootstrap
from media_library.inbox import suggest_categories


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_inbox_lists_only_top_level_entries_with_filters_and_search(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    inbox = context.inbox
    assert inbox.directory == (context.paths.home / "待整理").resolve()
    assert inbox.directory.is_dir()
    _write(inbox.directory / "Loose.mp3", b"abc")
    _write(inbox.directory / "Folder" / "inside.txt", b"inner")
    _write(inbox.directory / "Nested" / "deep" / "file.mp4", b"video")
    _write(inbox.directory / ".hidden", b"x")
    _write(inbox.directory / "Thumbs.db", b"x")
    _write(inbox.directory / "Loose.srt", b"x")
    _write(inbox.directory / "lyrics.lrc", b"x")

    entries = inbox.entries()
    assert [entry.name for entry in entries] == ["Folder", "Loose.mp3", "Nested"]
    by_name = {entry.name: entry for entry in entries}
    assert by_name["Folder"].is_directory is True
    assert by_name["Folder"].kind == "folder"
    assert by_name["Folder"].title == "Folder"
    assert by_name["Folder"].size_bytes is None
    assert by_name["Loose.mp3"].is_directory is False
    assert by_name["Loose.mp3"].kind == "mp3"
    assert by_name["Loose.mp3"].title == "Loose"
    assert by_name["Loose.mp3"].size_bytes == 3
    assert by_name["Nested"].is_directory is True
    assert [entry.name for entry in inbox.entries("loose")] == ["Loose.mp3"]
    assert [entry.name for entry in inbox.entries("FOLD")] == ["Folder"]
    assert inbox.entries("no-such-name") == []

    loose = inbox.describe(by_name["Loose.mp3"].path)
    assert loose is not None and loose.name == "Loose.mp3"
    assert inbox.describe(by_name["Folder"].path / "inside.txt") is None
    assert inbox.describe(tmp_path / "outside.mp3") is None
    assert inbox.describe(inbox.directory / "missing.mp3") is None

    library_items = inbox.library_items()
    assert [item.name for item in library_items] == ["Folder", "Loose.mp3", "Nested"]
    assert all(item.category == "inbox" for item in library_items)
    assert all(item.availability == "available" for item in library_items)
    assert all(item.id < 0 for item in library_items)
    assert len({item.id for item in library_items}) == 3
    assert library_items[0].full_path == str(by_name["Folder"].path)
    assert library_items[1].effective_title == "Loose"
    assert [item.name for item in inbox.library_items("loose")] == ["Loose.mp3"]


def test_suggestions_for_loose_files(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    inbox = context.inbox
    names = [
        "Some Game.exe",
        "Holiday 2026.mp4",
        "S01E01 Pilot.mp4",
        "track 01.flac",
        "Summer.png",
        "README.txt",
    ]
    for name in names:
        _write(inbox.directory / name)
    entries = {entry.name: entry for entry in inbox.entries()}

    game = suggest_categories(entries["Some Game.exe"])
    assert [(item.category, item.confidence, item.reasons) for item in game] == [
        ("games", 95, ("executable",))
    ]
    video = suggest_categories(entries["Holiday 2026.mp4"])
    assert [(item.category, item.confidence) for item in video] == [
        ("videos", 80),
        ("anime", 55),
    ]
    anime = suggest_categories(entries["S01E01 Pilot.mp4"])
    assert [(item.category, item.confidence) for item in anime] == [
        ("anime", 85),
        ("videos", 55),
    ]
    assert "anime_naming" in anime[0].reasons
    assert [
        (item.category, item.confidence) for item in suggest_categories(entries["track 01.flac"])
    ] == [("voice", 90)]
    assert [
        (item.category, item.confidence) for item in suggest_categories(entries["Summer.png"])
    ] == [("images", 90)]
    assert inbox.entries("readme")
    for name in names:
        if name == "README.txt":
            assert suggest_categories(entries[name]) == []


def test_suggestions_for_folders(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    inbox = context.inbox
    _write(inbox.directory / "Game Folder" / "bin" / "Launch.exe", b"MZ")
    _write(inbox.directory / "Game Folder" / "data" / "background.mp3", b"audio")
    _write(inbox.directory / "Series" / "episode 1.mp4", b"video")
    _write(inbox.directory / "Series" / "episode 2.mp4", b"video")
    _write(inbox.directory / "Home Videos" / "trip.mp4", b"video")
    _write(inbox.directory / "Home Videos" / "beach.mov", b"video")
    _write(inbox.directory / "Music Pack" / "01.flac", b"audio")
    _write(inbox.directory / "Music Pack" / "02.mp3", b"audio")
    _write(inbox.directory / "Art Pack" / "a.png", b"image")
    _write(inbox.directory / "Art Pack" / "b.jpg", b"image")
    (inbox.directory / "Empty Folder").mkdir()
    entries = {entry.name: entry for entry in inbox.entries()}

    game = suggest_categories(entries["Game Folder"])
    assert [(item.category, item.confidence) for item in game] == [("games", 90)]
    series = suggest_categories(entries["Series"])
    assert [(item.category, item.confidence) for item in series] == [
        ("anime", 85),
        ("videos", 55),
    ]
    home_videos = suggest_categories(entries["Home Videos"])
    assert [(item.category, item.confidence) for item in home_videos] == [
        ("videos", 80),
        ("anime", 55),
    ]
    assert [item.category for item in suggest_categories(entries["Music Pack"])] == ["voice"]
    assert [item.category for item in suggest_categories(entries["Art Pack"])] == ["images"]
    assert suggest_categories(entries["Empty Folder"]) == []


def test_folder_suggestions_do_not_follow_directory_junctions(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    inbox = context.inbox
    outside = tmp_path / "outside"
    _write(outside / "episode.mp4", b"video")
    _write(outside / "screenshot.png", b"image")
    folder = inbox.directory / "Looks Empty"
    folder.mkdir(parents=True)
    create_junction(outside, folder / "linked")
    entry = {item.name: item for item in inbox.entries()}["Looks Empty"]

    assert suggest_categories(entry) == []
