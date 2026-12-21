"""Filesystem layout for both development runs and installed builds."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

ENV_HOME = "MEDIA_LIBRARY_HOME"
DATA_DIR_NAME = "data"
DEV_HOME_DIR_NAME = ".dev-home"
INBOX_DIR_NAME = "待整理"
MIXED_COLLECTIONS_DIR_NAME = "混合合集"


def default_dev_home() -> Path:
    """Return the ignored runtime directory used when running from source."""
    return Path(__file__).resolve().parents[2] / DEV_HOME_DIR_NAME


def detect_home() -> Path:
    """Locate the install root (the directory containing app/ and data/)."""
    override = os.environ.get(ENV_HOME)
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        # Packaged layout: <home>/app/MediaLibrary.exe -> <home>.
        return Path(sys.executable).resolve().parent.parent
    return default_dev_home()


@dataclass(frozen=True, slots=True)
class AppPaths:
    """All runtime paths derived from a single install/home directory."""

    home: Path

    @classmethod
    def for_home(cls, home: Path | str) -> AppPaths:
        return cls(home=Path(home).expanduser().resolve())

    @classmethod
    def discover(cls) -> AppPaths:
        return cls.for_home(detect_home())

    @property
    def data_dir(self) -> Path:
        return self.home / DATA_DIR_NAME

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def covers_dir(self) -> Path:
        return self.data_dir / "covers"

    @property
    def thumbs_dir(self) -> Path:
        return self.data_dir / "thumbs"

    @property
    def screenshots_dir(self) -> Path:
        return self.data_dir / "screenshots"

    @property
    def playback_volumes_path(self) -> Path:
        return self.data_dir / "playback_volumes.json"

    @property
    def inbox_dir(self) -> Path:
        return self.home / INBOX_DIR_NAME

    @property
    def mixed_collections_dir(self) -> Path:
        return self.home / MIXED_COLLECTIONS_DIR_NAME

    @property
    def database_path(self) -> Path:
        return self.data_dir / "library.db"

    @property
    def settings_path(self) -> Path:
        return self.data_dir / "config.json"

    def ensure_runtime_dirs(self) -> None:
        """Create the writable runtime folders without touching any media."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.covers_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)

    def ensure_writable(self) -> None:
        """Ensure the data folders exist and accept a real write/delete probe."""
        self.ensure_runtime_dirs()
        for directory in (
            self.data_dir,
            self.logs_dir,
            self.covers_dir,
            self.thumbs_dir,
            self.screenshots_dir,
        ):
            probe = directory / f".media-library-write-test-{os.getpid()}.tmp"
            try:
                probe.write_text("write probe", encoding="utf-8")
                probe.read_text(encoding="utf-8")
            finally:
                try:
                    probe.unlink(missing_ok=True)
                except OSError:
                    pass
