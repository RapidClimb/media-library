from __future__ import annotations

import json
import os
from pathlib import Path

from media_library.playback.volumes import (
    DEFAULT_VOLUME,
    MAX_ENTRIES,
    PlaybackVolumeStore,
)


def test_volume_store_defaults_to_none_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "data" / "playback_volumes.json"
    store = PlaybackVolumeStore(path)
    media = tmp_path / "Episode 01.mkv"
    media.write_bytes(b"x")

    assert DEFAULT_VOLUME == 80
    assert store.get(media) is None
    assert store.set(media, 63) == 63
    assert store.get(media) == 63
    assert path.is_file()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert list(payload["volumes"].values()) == [63]
    assert not list(path.parent.glob(".*.tmp"))

    # A fresh store instance reads the same value back from disk.
    reopened = PlaybackVolumeStore(path)
    assert reopened.get(media) == 63
    assert len(reopened) == 1


def test_volume_store_clamps_and_reads_paths_case_insensitively_on_windows(
    tmp_path: Path,
) -> None:
    store = PlaybackVolumeStore(tmp_path / "playback_volumes.json")
    media = tmp_path / "Track.flac"
    media.write_bytes(b"x")

    assert store.set(media, 199) == 100
    assert store.get(media) == 100
    assert store.set(media, -12) == 0
    assert store.get(media) == 0

    if os.name == "nt":
        variant = str(media).swapcase()
        assert store.get(variant) == 0
        store.set(variant, 44)
        assert store.get(media) == 44


def test_volume_store_handles_corrupt_files_and_odd_entries(tmp_path: Path) -> None:
    path = tmp_path / "playback_volumes.json"
    path.write_text("{not json", encoding="utf-8")
    store = PlaybackVolumeStore(path)
    assert len(store) == 0

    path.write_text("[]", encoding="utf-8")
    assert len(PlaybackVolumeStore(path)) == 0

    path.write_text(
        json.dumps(
            {
                "version": 1,
                "volumes": {
                    "C:/media/a.mkv": 55,
                    "C:/media/bad-high.mkv": 101,
                    "C:/media/bad-type.mkv": True,
                    "C:/media/bad-str.mkv": "20",
                },
            }
        ),
        encoding="utf-8",
    )
    loaded = PlaybackVolumeStore(path)
    assert len(loaded) == 1
    assert loaded.get("C:/media/a.mkv") == 55


def test_volume_store_rejects_unsupported_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "playback_volumes.json"
    payload = json.dumps({"version": 2, "volumes": {"C:/media/a.mkv": 55}})
    path.write_text(payload, encoding="utf-8")
    store = PlaybackVolumeStore(path)

    assert len(store) == 0
    assert store.get("C:/media/a.mkv") is None
    assert store.last_error == "invalid"
    assert path.read_text(encoding="utf-8") == payload
    new_media = tmp_path / "new.mkv"
    assert store.set(new_media, 42) == 42
    assert store.get(new_media) == 42
    assert store.last_error is None
    backups = list(tmp_path.glob("playback_volumes.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == payload


def test_volume_store_clears_and_prunes_oldest_entries(tmp_path: Path, monkeypatch) -> None:
    import media_library.playback.volumes as volumes_module

    monkeypatch.setattr(volumes_module, "MAX_ENTRIES", 3)
    assert MAX_ENTRIES == 2000
    path = tmp_path / "playback_volumes.json"
    store = PlaybackVolumeStore(path)
    files = []
    for index in range(4):
        media = tmp_path / f"{index}.mp4"
        media.write_bytes(b"x")
        files.append(media)
        assert store.set(media, 30 + index) == 30 + index

    assert len(store) == 3
    assert store.get(files[0]) is None
    assert store.get(files[1]) == 31
    # Updating an existing entry refreshes it instead of adding another row.
    store.set(files[1], 70)
    assert len(store) == 3
    assert store.get(files[1]) == 70
    assert store.clear(files[1]) is True
    assert store.clear(files[1]) is False
    assert store.get(files[1]) is None
    assert len(json.loads(path.read_text(encoding="utf-8"))["volumes"]) == 2


def test_bootstrap_exposes_playback_volume_store(tmp_path: Path) -> None:
    from media_library.app import bootstrap

    context = bootstrap(tmp_path / "home", console_log=False)
    store = context.playback_volumes
    assert isinstance(store, PlaybackVolumeStore)
    assert store.path == context.paths.data_dir / "playback_volumes.json"
    assert context.paths.screenshots_dir == context.paths.data_dir / "screenshots"
    assert context.paths.screenshots_dir.is_dir()
