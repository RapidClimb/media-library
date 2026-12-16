from __future__ import annotations

import math
import sqlite3
import sys
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.games import (
    GameError,
    GameLaunchError,
    GameStats,
    is_game_launch_candidate,
    launch_game_process,
)


def _write(path: Path, data: bytes = b"MZ") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _prepare_game(
    tmp_path: Path, files: tuple[str, ...] = ("StarQuest.exe",)
) -> tuple[object, object]:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / "游戏" / "Star Quest"
    for relative in files:
        _write(folder / relative)
    context.library.scan(categories=["games"])
    item = next(item for item in context.library.list_items("games") if item.name == "Star Quest")
    return context, item


def test_target_selection_for_folder_and_top_level_exe(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path, ("StarQuest.exe", "bin/Config.exe", "readme.txt"))
    games = context.games
    assert is_game_launch_candidate(item) is True
    assert games.target_for_item(item) is None

    nested = Path(item.full_path) / "bin" / "Config.exe"
    target = games.set_target(item, nested)
    assert target.relative_path == "bin/Config.exe"
    assert target.path == nested.resolve()
    assert games.target_for_item(item) == target

    top_level_exe = Path(item.full_path) / "StarQuest.exe"
    games.set_target(item, top_level_exe)
    resolved = games.target_for_item(item)
    assert resolved is not None
    assert resolved.relative_path == "StarQuest.exe"
    assert resolved.path == top_level_exe.resolve()

    outside = tmp_path / "outside.exe"
    _write(outside)
    with pytest.raises(GameError):
        games.set_target(item, outside)
    with pytest.raises(GameError):
        games.set_target(item, Path(item.full_path) / "readme.txt")
    resolved = games.target_for_item(item)
    assert resolved is not None and resolved.relative_path == "StarQuest.exe"

    offline_item = replace(item, availability="offline")
    assert games.target_for_item(offline_item) is None
    with pytest.raises(GameError):
        games.set_target(offline_item, top_level_exe)

    games_root = context.paths.home / "游戏"
    _write(games_root / "Loose Game.exe")
    _write(games_root / "Notes.txt")
    context.library.scan(categories=["games"])
    items = {item.name: item for item in context.library.list_items("games")}
    loose = items["Loose Game.exe"]
    notes = items["Notes.txt"]
    assert is_game_launch_candidate(loose) is True
    loose_target = games.target_for_item(loose)
    assert loose_target is not None
    assert loose_target.relative_path == "Loose Game.exe"
    assert loose_target.path == Path(loose.full_path)
    assert is_game_launch_candidate(notes) is False
    assert games.target_for_item(notes) is None


def test_session_history_stats_and_cascade(tmp_path: Path) -> None:
    context, item = _prepare_game(tmp_path)
    games = context.games
    games.set_target(item, Path(item.full_path) / "StarQuest.exe")
    assert games.stats(item.id) == GameStats()
    assert games.recent_sessions(item.id) == []

    inputs = (
        ("2026-12-15T10:00:00+00:00", "2026-12-15T10:00:30+00:00", 30.0, 0),
        ("2026-12-15T11:00:00+00:00", "2026-12-15T11:00:45.5+00:00", 45.5, 7),
        ("2026-12-15T12:00:00+00:00", "2026-12-15T12:00:10+00:00", 10.0, None),
    )
    session_ids: list[int] = []
    for started, ended, duration, exit_code in inputs:
        session_ids.append(
            games.record_session(
                item.id,
                started,
                ended,
                duration,
                "StarQuest.exe",
                exit_code,
            )
        )
    stats = games.stats(item.id)
    assert stats.last_started_at == "2026-12-15T12:00:00+00:00"
    assert stats.total_seconds == pytest.approx(85.5)
    assert stats.session_count == 3

    recent = games.recent_sessions(item.id, limit=2)
    assert [record.id for record in recent] == [session_ids[2], session_ids[1]]
    assert recent[0].started_at == "2026-12-15T12:00:00+00:00"
    assert recent[0].duration_seconds == pytest.approx(10.0)
    assert recent[0].executable_relative_path == "StarQuest.exe"
    assert recent[0].exit_code is None
    assert recent[1].exit_code == 7
    assert games.recent_sessions(item.id, limit=1)[0].id == session_ids[2]
    assert len(games.recent_sessions(item.id)) == 3

    with pytest.raises(ValueError):
        games.record_session(item.id, "a", "b", -1.0)
    with pytest.raises(ValueError):
        games.record_session(item.id, "a", "b", math.nan)
    with pytest.raises(sqlite3.IntegrityError):
        games.record_session(987654, "a", "b", 1.0)

    with closing(context.database.connect()) as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (item.id,))
        connection.commit()
        target_count = connection.execute("SELECT COUNT(*) AS c FROM game_targets").fetchone()["c"]
        session_count = connection.execute("SELECT COUNT(*) AS c FROM game_sessions").fetchone()[
            "c"
        ]
    assert target_count == 0
    assert session_count == 0
    assert games.stats(item.id) == GameStats()
    assert games.recent_sessions(item.id) == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects are Windows-only")
def test_real_job_object_tracks_child_after_root_exit(tmp_path: Path) -> None:
    script = tmp_path / "parent_game.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(1.4)'])\n"
        "time.sleep(0.35)\n",
        encoding="utf-8",
    )
    session = launch_game_process(sys.executable, arguments=[str(script)], cwd=tmp_path)
    started = time.monotonic()
    try:
        assert session.pid > 0
        assert session.active_process_count() >= 1
        time.sleep(0.75)
        assert session.active_process_count() >= 1, "child should keep the game job alive"
        deadline = started + 8.0
        while time.monotonic() < deadline and session.active_process_count() > 0:
            time.sleep(0.05)
        elapsed = time.monotonic() - started
        assert session.active_process_count() == 0
        assert elapsed >= 0.9
        assert session.exit_code() == 0
    finally:
        session.close_tracking()
    session.close_tracking()
    assert session.active_process_count() == 0
    assert session.exit_code() is None

    with pytest.raises(GameLaunchError):
        launch_game_process(tmp_path / "missing.exe")
    not_exe = tmp_path / "notes.txt"
    _write(not_exe)
    with pytest.raises(GameLaunchError):
        launch_game_process(not_exe)
