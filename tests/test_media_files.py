from __future__ import annotations

from pathlib import Path

from junction_support import create_junction

from media_library.library import LibraryItem
from media_library.media_files import (
    discover_media_files,
    is_item_action_available,
    is_supported_media_filename,
    media_action,
    natural_sort_key,
)


def _item(
    path: Path,
    category: str,
    *,
    is_directory: bool = False,
    availability: str = "available",
    item_id: int = 1,
) -> LibraryItem:
    return LibraryItem(
        id=item_id,
        root_id=1,
        category=category,
        relative_path=path.name,
        name=path.name,
        title=path.name if is_directory else path.stem,
        kind="folder" if is_directory else (path.suffix.lower().lstrip(".") or "file"),
        size_bytes=None if is_directory else 1,
        modified_ns=None,
        indexed_at="2026-12-14T00:00:00+00:00",
        is_missing=availability == "missing",
        availability=availability,
        root_path=str(path.parent),
        full_path=str(path),
    )


def _write(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def test_discover_nested_video_files_in_natural_order(tmp_path: Path) -> None:
    show = tmp_path / "Show"
    for relative in (
        "Episode 10.mkv",
        "Episode 2.mkv",
        "Episode 1.mp4",
        "sub/Episode 3.mkv",
        "sub/.hidden.mp4",
        "sub/__MACOSX/Episode 4.mkv",
        "sub/notes.txt",
        "cover.jpg",
        "._Episode 5.mkv",
        ".secret.mkv",
    ):
        _write(show / relative)
    files = discover_media_files(_item(show, "videos", is_directory=True))
    assert [media.relative_path for media in files] == [
        "Episode 1.mp4",
        "Episode 2.mkv",
        "Episode 10.mkv",
        "sub/Episode 3.mkv",
    ]
    assert all(media.path.is_file() and media.path.is_relative_to(show) for media in files)
    assert discover_media_files(_item(show, "games", is_directory=True)) == []
    assert (
        discover_media_files(_item(show, "videos", is_directory=True, availability="offline")) == []
    )


def test_single_file_items_and_action_helpers(tmp_path: Path) -> None:
    audio = tmp_path / "Starlight Voice.MP3"
    notes = tmp_path / "Notes.txt"
    image = tmp_path / "Summer Sky.PNG"
    folder = tmp_path / "Collection"
    _write(audio)
    _write(notes)
    _write(image)
    folder.mkdir()

    files = discover_media_files(_item(audio, "voice"))
    assert [media.relative_path for media in files] == [audio.name]
    assert files[0].path == audio
    assert discover_media_files(_item(notes, "voice")) == []
    assert [media.relative_path for media in discover_media_files(_item(image, "images"))] == [
        image.name
    ]

    assert is_supported_media_filename("voice", audio.name) is True
    assert is_supported_media_filename("videos", audio.name) is False
    assert is_supported_media_filename("unknown", image.name) is False
    assert media_action("videos") == "play"
    assert media_action("anime") == "play"
    assert media_action("voice") == "play"
    assert media_action("images") == "view"
    assert media_action("games") is None
    assert media_action("bookmarks") is None
    assert is_item_action_available(_item(audio, "voice")) is True
    assert is_item_action_available(_item(notes, "voice")) is False
    assert is_item_action_available(_item(audio, "voice", availability="offline")) is False
    assert is_item_action_available(_item(audio, "voice", availability="missing")) is False
    assert is_item_action_available(_item(folder, "images", is_directory=True)) is True
    assert is_item_action_available(_item(folder, "games", is_directory=True)) is False


def test_image_formats_are_discovered_without_audio(tmp_path: Path) -> None:
    folder = tmp_path / "Art"
    for name in (
        "z.webp",
        "a.PNG",
        "b.jpg",
        "c.jpeg",
        "d.bmp",
        "e.gif",
        "f.tif",
        "song.mp3",
        "notes.txt",
    ):
        _write(folder / name)
    files = discover_media_files(_item(folder, "images", is_directory=True))
    assert [media.relative_path for media in files] == [
        "a.PNG",
        "b.jpg",
        "c.jpeg",
        "d.bmp",
        "e.gif",
        "f.tif",
        "z.webp",
    ]
    assert natural_sort_key("Episode 2") < natural_sort_key("Episode 10")
    assert natural_sort_key("episode 10") < natural_sort_key("episode 10 extra")


def test_discover_media_files_does_not_follow_directory_junctions(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _write(outside / "secret-video.mp4")
    show = tmp_path / "Show"
    _write(show / "Episode 1.mp4")
    create_junction(outside, show / "linked")

    files = discover_media_files(_item(show, "videos", is_directory=True))
    assert [media.relative_path for media in files] == ["Episode 1.mp4"]
    assert all("linked" not in media.path.parts for media in files)
