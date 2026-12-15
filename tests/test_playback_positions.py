from __future__ import annotations

import math
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.playback.positions import PlaybackPositions, is_resumable


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context_with_video(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "视频" / "Pack" / "ep 1.mp4", b"video")
    context = bootstrap(home, console_log=False)
    context.library.scan(["videos"])
    item = next(item for item in context.library.list_items("videos") if item.name == "Pack")
    return context, item


def test_resumable_position_bounds() -> None:
    assert is_resumable(2.99, 100.0) is False
    assert is_resumable(3.0, 100.0) is True
    assert is_resumable(97.0, 100.0) is True
    assert is_resumable(97.01, 100.0) is False
    assert is_resumable(5.0, 0.0) is False
    assert is_resumable(float("nan"), 100.0) is False
    assert is_resumable(5.0, float("inf")) is False


def test_positions_round_trip_clamp_upsert_and_clear(tmp_path: Path) -> None:
    context, item = _context_with_video(tmp_path)
    positions = PlaybackPositions(context.database)

    assert positions.get(item.id) is None
    saved = positions.save(item.id, "ep 1.mp4", 4.0, 60.0)
    assert saved is not None
    assert saved.position_seconds == 4.0
    loaded = positions.get(item.id)
    assert loaded is not None and loaded.media_relative_path == "ep 1.mp4"
    assert loaded.position_seconds == 4.0 and loaded.duration_seconds == 60.0
    assert loaded.updated_at

    positions.save(item.id, "ep 2.mp4", 999.0, 60.0)
    assert positions.get(item.id).position_seconds == 60.0
    assert positions.get(item.id).media_relative_path == "ep 2.mp4"
    positions.save(item.id, "ep 1.mp4", -3.0, 60.0)
    assert positions.get(item.id).position_seconds == 0.0

    assert positions.save(item.id, "ep 1.mp4", 1.0, 0.0) is None
    with pytest.raises(ValueError):
        positions.save(item.id, "", 1.0, 60.0)
    with pytest.raises(ValueError):
        positions.save(item.id, "ep 1.mp4", math.inf, 60.0)

    positions.clear(item.id)
    assert positions.get(item.id) is None
