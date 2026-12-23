from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.settings import (
    SETTINGS_SCHEMA_VERSION,
    AppSettings,
    SettingsStore,
)
from media_library.ui.settings_controller import SettingsController


def test_session_and_view_settings_default_round_trip_and_v12_migration(tmp_path: Path) -> None:
    defaults = AppSettings()
    assert defaults.remember_window_state is True
    assert defaults.library_view_mode == "cards"
    assert defaults.reader_comic_immersive is True
    assert defaults.reader_comic_direction == "ltr"
    assert defaults.reader_comic_layout == "single"
    assert defaults.reader_comic_fit == "height"
    assert defaults.reader_comic_webtoon is False

    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"schema_version": 12, "language": "en", "theme": "dark"}),
        encoding="utf-8",
    )
    migrated = SettingsStore(path).load()
    assert migrated.language == "en" and migrated.theme == "dark"
    assert migrated.remember_window_state is True
    assert migrated.library_view_mode == "cards"
    assert migrated.reader_comic_immersive is True
    assert migrated.reader_comic_direction == "ltr"
    assert migrated.reader_comic_layout == "single"
    assert migrated.reader_comic_fit == "height"
    assert migrated.reader_comic_webtoon is False

    store = SettingsStore(path)
    store.save(
        AppSettings(
            remember_window_state=False,
            library_view_mode="compact",
            reader_comic_immersive=False,
            reader_comic_direction="rtl",
            reader_comic_layout="manga_double",
            reader_comic_fit="width",
            reader_comic_webtoon=True,
        )
    )
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == SETTINGS_SCHEMA_VERSION
    assert raw["remember_window_state"] is False
    assert raw["library_view_mode"] == "compact"
    assert raw["reader_comic_immersive"] is False
    assert raw["reader_comic_direction"] == "rtl"
    assert raw["reader_comic_layout"] == "manga_double"
    assert raw["reader_comic_fit"] == "width"
    assert raw["reader_comic_webtoon"] is True
    loaded = store.load()
    assert loaded.remember_window_state is False
    assert loaded.library_view_mode == "compact"
    assert loaded.reader_comic_immersive is False
    assert loaded.reader_comic_direction == "rtl"
    assert loaded.reader_comic_layout == "manga_double"
    assert loaded.reader_comic_fit == "width"
    assert loaded.reader_comic_webtoon is True


def test_session_and_view_settings_reject_invalid_values(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    store = SettingsStore(path)
    for payload in (
        {"remember_window_state": "false"},
        {"remember_window_state": 0},
        {"library_view_mode": "grid"},
        {"library_view_mode": None},
        {"reader_comic_immersive": 1},
        {"reader_comic_direction": "ttb"},
        {"reader_comic_layout": "triple"},
        {"reader_comic_fit": "cover"},
        {"reader_comic_webtoon": "yes"},
    ):
        path.write_text(json.dumps(payload), encoding="utf-8")
        loaded = store.load()
        assert loaded.remember_window_state is True
        assert loaded.library_view_mode == "cards"
        assert loaded.reader_comic_immersive is True
        assert loaded.reader_comic_direction == "ltr"
        assert loaded.reader_comic_layout == "single"
        assert loaded.reader_comic_fit == "height"
        assert loaded.reader_comic_webtoon is False

    with pytest.raises(ValueError, match="remember_window_state"):
        store.save(AppSettings(remember_window_state=1))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="library_view_mode"):
        store.save(AppSettings(library_view_mode="grid"))
    with pytest.raises(ValueError, match="reader_comic_immersive"):
        store.save(AppSettings(reader_comic_immersive="yes"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reader_comic_direction"):
        store.save(AppSettings(reader_comic_direction="ttb"))
    with pytest.raises(ValueError, match="reader_comic_layout"):
        store.save(AppSettings(reader_comic_layout="triple"))
    with pytest.raises(ValueError, match="reader_comic_fit"):
        store.save(AppSettings(reader_comic_fit="cover"))
    with pytest.raises(ValueError, match="reader_comic_webtoon"):
        store.save(AppSettings(reader_comic_webtoon="yes"))  # type: ignore[arg-type]


def test_settings_controller_updates_session_and_view_settings(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    context = SimpleNamespace(settings_store=store, settings=store.load())
    controller = SettingsController(context)  # type: ignore[arg-type]

    assert controller.set_library_view_mode("compact") is True
    assert controller.settings.library_view_mode == "compact"
    assert controller.set_remember_window_state(False) is True
    assert controller.settings.remember_window_state is False
    assert controller.set_reader_comic_immersive(False) is True
    assert controller.settings.reader_comic_immersive is False
    assert store.load().library_view_mode == "compact"
    assert store.load().remember_window_state is False
    assert store.load().reader_comic_immersive is False

    with pytest.raises(ValueError, match="Unsupported library_view_mode"):
        controller.set_library_view_mode("grid")
    with pytest.raises(ValueError, match="remember_window_state"):
        controller.set_remember_window_state("no")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reader_comic_immersive"):
        controller.set_reader_comic_immersive(0)  # type: ignore[arg-type]
