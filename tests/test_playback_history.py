from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from media_library.database import Database
from media_library.playback.history import (
    PlaybackHistory,
    PlaybackSessionTracker,
    PlaybackStats,
)


def _make_history(tmp_path: Path) -> tuple[Database, PlaybackHistory, list[int]]:
    database = Database(tmp_path / "data" / "library.db")
    assert database.initialize() == 24
    connection = database.connect()
    try:
        root_id = int(
            connection.execute(
                """
                INSERT INTO library_roots (
                    category, volume_serial, volume_label, relative_path,
                    last_known_path, is_default, created_at
                ) VALUES ('videos', '', '', '', 'Synthetic', 0, '2026-12-14T00:00:00+00:00')
                """
            ).lastrowid
        )
        item_ids = []
        for name in ("Episode 1.mp4", "Episode 2.mp4"):
            cursor = connection.execute(
                """
                INSERT INTO library_items (
                    root_id, relative_path, name, title, category, kind,
                    size_bytes, modified_ns, is_missing, indexed_at
                ) VALUES (?, ?, ?, ?, 'videos', 'mp4', 1, 1, 0, '2026-12-14T00:00:00+00:00')
                """,
                (root_id, name, name, Path(name).stem),
            )
            item_ids.append(int(cursor.lastrowid))
        connection.commit()
    finally:
        connection.close()
    return database, PlaybackHistory(database), item_ids


def test_record_sessions_and_aggregate_stats(tmp_path: Path) -> None:
    database, history, (first_id, second_id) = _make_history(tmp_path)
    assert history.stats(first_id) == PlaybackStats()

    history.record_session(first_id, "2026-12-14T10:00:00+00:00", "2026-12-14T10:00:10+00:00", 10.0)
    history.record_session(first_id, "2026-12-14T11:00:00+00:00", "2026-12-14T11:00:05+00:00", 5.5)
    history.record_session(
        second_id, "2026-12-14T10:30:00+00:00", "2026-12-14T10:30:30+00:00", 30.0
    )
    first = history.stats(first_id)
    assert first.session_count == 2
    assert first.total_seconds == pytest.approx(15.5)
    assert first.last_played_at == "2026-12-14T11:00:00+00:00"
    assert history.stats(second_id).total_seconds == pytest.approx(30.0)
    combined = history.stats_for_items([first_id, second_id, 999])
    assert combined[first_id].session_count == 2
    assert combined[second_id].session_count == 1
    assert combined[999] == PlaybackStats()
    assert history.stats_for_items([]) == {}

    with pytest.raises(ValueError):
        history.record_session(first_id, "a", "b", -1.0)
    with pytest.raises(ValueError):
        history.record_session(first_id, "a", "b", math.nan)
    with pytest.raises(sqlite3.IntegrityError):
        history.record_session(424242, "a", "b", 1.0)

    with closing(database.connect()) as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (first_id,))
        connection.commit()
        remaining = connection.execute(
            "SELECT COUNT(*) AS count FROM playback_sessions"
        ).fetchone()["count"]
    assert remaining == 1
    assert history.stats(first_id) == PlaybackStats()
    assert history.stats(second_id).session_count == 1


class FakeClock:
    def __init__(self) -> None:
        self.monotonic_value = 100.0
        self.utc_value = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)

    def advance(self, seconds: float) -> None:
        self.monotonic_value += seconds
        self.utc_value += timedelta(seconds=seconds)

    def monotonic(self) -> float:
        return self.monotonic_value

    def utc_now(self) -> datetime:
        return self.utc_value


def test_session_tracker_measures_switches_and_persists(tmp_path: Path) -> None:
    _database, history, (item_id, _second_id) = _make_history(tmp_path)
    clock = FakeClock()
    tracker = PlaybackSessionTracker(
        history, item_id, monotonic=clock.monotonic, utc_now=clock.utc_now
    )
    assert tracker.active is False
    assert tracker.elapsed() == 0.0
    assert tracker.finish() is None

    tracker.start()
    assert tracker.active is True
    clock.advance(3.25)
    assert tracker.elapsed() == pytest.approx(3.25)
    assert tracker.finish() == pytest.approx(3.25)
    assert tracker.active is False
    assert history.stats(item_id).session_count == 1
    assert history.stats(item_id).total_seconds == pytest.approx(3.25)
    assert history.stats(item_id).last_played_at == "2026-12-14T10:00:00.000000+00:00"

    clock.advance(3600)
    tracker.start()
    clock.advance(1.5)
    tracker.start()  # an unfinished session is finalized before the new one begins
    clock.advance(2.0)
    assert tracker.elapsed() == pytest.approx(2.0)
    assert tracker.finish() == pytest.approx(2.0)
    stats = history.stats(item_id)
    assert stats.session_count == 3
    assert stats.total_seconds == pytest.approx(6.75)
    assert stats.last_played_at == "2026-12-14T11:00:04.750000+00:00"

    tracker.start()
    clock.advance(99.0)
    tracker.reset()
    assert tracker.active is False
    assert tracker.finish() is None
    assert history.stats(item_id).session_count == 3


def test_tracker_uses_utc_even_when_clock_is_naive(tmp_path: Path) -> None:
    _database, history, (item_id, _second_id) = _make_history(tmp_path)
    naive = datetime(2026, 12, 14, 12, 0, 0)
    tracker = PlaybackSessionTracker(history, item_id, monotonic=lambda: 5.0, utc_now=lambda: naive)
    tracker.start()
    # finish uses the same fake monotonic reading, therefore zero seconds.
    assert tracker.finish() == 0.0
    stats = history.stats(item_id)
    assert stats.session_count == 1
    assert stats.last_played_at == "2026-12-14T12:00:00.000000+00:00"
