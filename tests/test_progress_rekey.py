"""F-04: single-file case-only rename and relink rekey playback/reading paths."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FakeVolumeResolver

from media_library.database import Database
from media_library.library import LibraryService
from media_library.maintenance import MaintenanceError, MaintenanceService
from media_library.paths import AppPaths
from media_library.playback.positions import PlaybackPositions
from media_library.reader_positions import (
    ReadingPositions,
    normalize_reading_path,
    text_locator,
)


def _write(path: Path, data: bytes = b"x" * 16) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _make_env(tmp_path: Path) -> SimpleNamespace:
    volume = tmp_path / "volume"
    volume.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 26
    resolver = FakeVolumeResolver({"VOL1": volume})
    library = LibraryService(database, paths, resolver)
    maintenance = MaintenanceService(database, resolver, library=library)
    return SimpleNamespace(
        volume=volume,
        database=database,
        library=library,
        maintenance=maintenance,
    )


def _rename_case(path: Path, new_name: str) -> Path:
    staged = path.with_name(path.name + ".case-tmp")
    path.rename(staged)
    target = path.with_name(new_name)
    staged.rename(target)
    return target


def _reading_rows(database: Database, item_id: int) -> list[dict]:
    with closing(database.connect()) as connection:
        rows = connection.execute(
            "SELECT path_key, item_id, relative_path, locator, percent FROM reading_positions "
            "WHERE item_id = ? ORDER BY relative_path",
            (item_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def test_case_only_rename_migrates_single_file_playback_position(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    root = env.volume / "videos"
    movie = _write(root / "Movie.mp4")
    env.library.add_root("videos", root)
    env.library.scan(["videos"])
    item = env.library.list_items("videos")[0]
    playback = PlaybackPositions(env.database)
    saved = playback.save(item.id, "Movie.mp4", 42.5, 120.0)
    assert saved is not None

    _rename_case(movie, "movie.mp4")
    report = env.library.scan(["videos"])

    assert report.roots[0].failed == 0
    renamed = env.library.list_items("videos")[0]
    assert (renamed.id, renamed.name) == (item.id, "movie.mp4")
    current = playback.get(item.id)
    assert current is not None
    assert current.media_relative_path == "movie.mp4"
    assert current.position_seconds == 42.5
    assert current.duration_seconds == 120.0
    with closing(env.database.connect()) as connection:
        rows = connection.execute(
            "SELECT media_relative_path FROM playback_positions WHERE item_id = ?",
            (item.id,),
        ).fetchall()
    assert [str(row["media_relative_path"]) for row in rows] == ["movie.mp4"]


def test_case_only_rename_migrates_single_file_reading_position(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    root = env.volume / "videos"
    book = _write(root / "Book.txt", b"chapter text")
    env.library.add_root("videos", root)
    env.library.scan(["videos"])
    item = env.library.list_items("videos")[0]
    positions = ReadingPositions(env.database)
    locator = text_locator(2, 7)
    positions.save_for_item(item.id, "Book.txt", book, locator, 37.5)

    renamed_path = _rename_case(book, "book.txt")
    env.library.scan(["videos"])

    renamed = env.library.list_items("videos")[0]
    assert (renamed.id, renamed.name) == (item.id, "book.txt")
    saved = positions.get_for_item(item.id, "book.txt")
    assert saved is not None
    assert saved.relative_path == "book.txt"
    assert saved.locator == locator
    assert saved.percent == 37.5
    assert saved.path_key == normalize_reading_path(renamed_path)
    rows = _reading_rows(env.database, item.id)
    assert len(rows) == 1
    assert rows[0]["relative_path"] == "book.txt"
    assert positions.get(renamed_path) is not None


def test_folder_case_rename_keeps_internal_progress_paths(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    root = env.volume / "videos"
    folder = root / "Album"
    chapter = _write(folder / "Chapter1.txt", b"chapter text")
    env.library.add_root("videos", root)
    env.library.scan(["videos"])
    item = env.library.list_items("videos")[0]
    positions = ReadingPositions(env.database)
    locator = text_locator(0, 3)
    positions.save_for_item(item.id, "Chapter1.txt", chapter, locator, 50.0)
    playback = PlaybackPositions(env.database)
    assert playback.save(item.id, "Chapter1.txt", 10.0, 100.0) is not None

    _rename_case(folder, "album")
    env.library.scan(["videos"])

    renamed = env.library.list_items("videos")[0]
    assert (renamed.id, renamed.name) == (item.id, "album")
    saved = positions.get_for_item(item.id, "Chapter1.txt")
    assert saved is not None and saved.percent == 50.0 and saved.locator == locator
    current = playback.get(item.id)
    assert current is not None and current.media_relative_path == "Chapter1.txt"
    rows = _reading_rows(env.database, item.id)
    assert [row["relative_path"] for row in rows] == ["Chapter1.txt"]


def test_relink_single_file_migrates_playback_and_reading_and_undo_reverses(
    tmp_path: Path,
) -> None:
    env = _make_env(tmp_path)
    root = env.volume / "videos"
    movie = _write(root / "Movie.mp4")
    env.library.add_root("videos", root)
    env.library.scan(["videos"])
    source = env.library.list_items("videos")[0]
    env.maintenance.compute_fingerprint(source.id)
    playback = PlaybackPositions(env.database)
    assert playback.save(source.id, "Movie.mp4", 55.0, 200.0) is not None
    positions = ReadingPositions(env.database)
    locator = text_locator(1, 9)
    positions.save_for_item(source.id, "Movie.mp4", movie, locator, 61.25)

    renamed_path = movie.with_name("Renamed.mp4")
    movie.rename(renamed_path)
    env.library.scan(["videos"])
    candidate = next(
        item for item in env.library.list_items("videos") if item.name == "Renamed.mp4"
    )
    env.maintenance.compute_fingerprint(candidate.id)

    history_id = env.maintenance.relink_item(source.id, candidate.id)

    relinked = next(item for item in env.library.list_items("videos") if item.id == source.id)
    assert relinked.name == "Renamed.mp4"
    current = playback.get(source.id)
    assert current is not None
    assert current.media_relative_path == "Renamed.mp4"
    assert (current.position_seconds, current.duration_seconds) == (55.0, 200.0)
    saved = positions.get_for_item(source.id, "Renamed.mp4")
    assert saved is not None
    assert saved.locator == locator
    assert saved.percent == 61.25
    assert saved.path_key == normalize_reading_path(renamed_path)
    assert [row["relative_path"] for row in _reading_rows(env.database, source.id)] == [
        "Renamed.mp4"
    ]

    env.maintenance.undo(history_id)

    restored = next(item for item in env.library.list_items("videos") if item.id == source.id)
    assert restored.name == "Movie.mp4"
    assert restored.availability == "missing"
    reverted = playback.get(source.id)
    assert reverted is not None
    assert reverted.media_relative_path == "Movie.mp4"
    assert (reverted.position_seconds, reverted.duration_seconds) == (55.0, 200.0)
    restored_reading = positions.get_for_item(source.id, "Movie.mp4")
    assert restored_reading is not None
    assert restored_reading.percent == 61.25
    assert restored_reading.path_key == normalize_reading_path(movie)
    assert [row["relative_path"] for row in _reading_rows(env.database, source.id)] == ["Movie.mp4"]
    assert any(
        item.id == candidate.id and item.name == "Renamed.mp4"
        for item in env.library.list_items("videos")
    )


def test_relink_single_file_reading_conflict_rolls_back(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    root = env.volume / "videos"
    movie = _write(root / "Movie.mp4")
    env.library.add_root("videos", root)
    env.library.scan(["videos"])
    source = env.library.list_items("videos")[0]
    env.maintenance.compute_fingerprint(source.id)
    playback = PlaybackPositions(env.database)
    assert playback.save(source.id, "Movie.mp4", 55.0, 200.0) is not None
    positions = ReadingPositions(env.database)
    positions.save_for_item(source.id, "Movie.mp4", movie, text_locator(0, 1), 10.0)

    renamed_path = movie.with_name("Renamed.mp4")
    movie.rename(renamed_path)
    env.library.scan(["videos"])
    candidate = next(
        item for item in env.library.list_items("videos") if item.name == "Renamed.mp4"
    )
    env.maintenance.compute_fingerprint(candidate.id)
    with closing(env.database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO reading_positions
                (path_key, item_id, relative_path, locator, percent, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                normalize_reading_path(renamed_path),
                source.id,
                "Renamed.mp4",
                text_locator(5, 5),
                99.0,
                "2026-12-28T00:00:00+00:00",
            ),
        )
        connection.commit()

    with pytest.raises(MaintenanceError):
        env.maintenance.relink_item(source.id, candidate.id)

    rows_by_id = {item.id: item for item in env.library.list_items("videos")}
    assert rows_by_id[source.id].name == "Movie.mp4"
    assert rows_by_id[source.id].availability == "missing"
    assert candidate.id in rows_by_id
    current = playback.get(source.id)
    assert current is not None and current.media_relative_path == "Movie.mp4"
    assert [row["relative_path"] for row in _reading_rows(env.database, source.id)] == [
        "Movie.mp4",
        "Renamed.mp4",
    ]


def test_case_only_rename_with_existing_target_reading_row_is_conservative(
    tmp_path: Path,
) -> None:
    env = _make_env(tmp_path)
    root = env.volume / "videos"
    book = _write(root / "Book.txt", b"chapter text")
    env.library.add_root("videos", root)
    env.library.scan(["videos"])
    item = env.library.list_items("videos")[0]
    positions = ReadingPositions(env.database)
    positions.save_for_item(item.id, "Book.txt", book, text_locator(0, 1), 10.0)
    playback = PlaybackPositions(env.database)
    assert playback.save(item.id, "Book.txt", 5.0, 100.0) is not None
    with closing(env.database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO reading_positions
                (path_key, item_id, relative_path, locator, percent, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                normalize_reading_path(root / "book.txt") + ".existing",
                item.id,
                "book.txt",
                text_locator(4, 4),
                88.0,
                "2026-12-28T00:00:00+00:00",
            ),
        )
        connection.commit()

    _rename_case(book, "book.txt")
    report = env.library.scan(["videos"])

    assert report.roots[0].failed == 0
    renamed = env.library.list_items("videos")[0]
    assert (renamed.id, renamed.name) == (item.id, "book.txt")
    assert [row["relative_path"] for row in _reading_rows(env.database, item.id)] == [
        "Book.txt",
        "book.txt",
    ]
    kept = positions.get_for_item(item.id, "book.txt")
    assert kept is not None and kept.percent == 88.0
    current = playback.get(item.id)
    assert current is not None and current.media_relative_path == "book.txt"
