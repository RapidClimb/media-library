from __future__ import annotations

import sys
from pathlib import Path

from media_library.paths import ENV_HOME, AppPaths


def test_runtime_paths_live_under_the_home_directory(tmp_path: Path) -> None:
    home = tmp_path / "install root"
    paths = AppPaths.for_home(home)

    assert paths.home == home.resolve()
    assert paths.data_dir == paths.home / "data"
    assert paths.database_path == paths.data_dir / "library.db"
    assert paths.settings_path == paths.data_dir / "config.json"
    assert paths.covers_dir == paths.data_dir / "covers"
    assert paths.logs_dir == paths.data_dir / "logs"
    assert paths.screenshots_dir == paths.data_dir / "screenshots"
    assert paths.playback_volumes_path == paths.data_dir / "playback_volumes.json"

    paths.ensure_runtime_dirs()

    assert paths.data_dir.is_dir()
    assert paths.covers_dir.is_dir()
    assert paths.screenshots_dir.is_dir()
    assert paths.logs_dir.is_dir()

    paths.ensure_writable()
    assert not list(paths.data_dir.glob(".media-library-write-test-*"))


def test_environment_override_has_priority(monkeypatch, tmp_path: Path) -> None:
    override = tmp_path / "custom-home"
    monkeypatch.setenv(ENV_HOME, str(override))

    paths = AppPaths.discover()

    assert paths.home == override.resolve()


def test_frozen_executable_uses_install_root(monkeypatch, tmp_path: Path) -> None:
    executable = tmp_path / "MediaLibrary" / "app" / "MediaLibrary.exe"
    monkeypatch.delenv(ENV_HOME, raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))

    paths = AppPaths.discover()

    assert paths.home == (tmp_path / "MediaLibrary").resolve()
    assert paths.data_dir == paths.home / "data"
