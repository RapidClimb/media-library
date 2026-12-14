from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_library.settings import AppSettings, SettingsStore


def test_missing_file_uses_defaults(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    assert store.load() == AppSettings(language="zh_CN")


def test_save_is_atomic_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "data" / "config.json"
    store = SettingsStore(path)

    store.save(AppSettings(language="en"))

    assert store.load() == AppSettings(language="en")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw == {"schema_version": 1, "language": "en"}
    assert not path.with_name("config.json.tmp").exists()


def test_corrupt_or_unknown_settings_fall_back_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()

    path.write_text('{"language": "fr"}', encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()

    path.write_text('["unexpected"]', encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()


def test_save_rejects_unknown_language(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    with pytest.raises(ValueError):
        store.save(AppSettings(language="fr"))
    assert not store.path.exists()
