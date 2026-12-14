"""Locate and load the project's libmpv runtime without touching system settings."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from types import ModuleType

logger = logging.getLogger(__name__)

ENV_LIBMPV_DIR = "MEDIA_LIBRARY_LIBMPV_DIR"
LIBMPV_DLL_NAME = "libmpv-2.dll"
_mpv_module: ModuleType | None = None
_dll_directory_handles: list[object] = []


class PlaybackUnavailable(RuntimeError):
    """The libmpv runtime or its Python binding cannot be loaded."""


class PlaybackError(RuntimeError):
    """A playback command failed or a media file could not be loaded."""


def _candidate_dirs() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get(ENV_LIBMPV_DIR)
    if override:
        candidates.append(Path(override).expanduser())
    if getattr(sys, "frozen", False):
        executable_dir = Path(sys.executable).resolve().parent
        candidates.extend(
            [
                executable_dir / "libmpv",
                executable_dir,
                executable_dir.parent / "libmpv",
            ]
        )
    # Development layout: <project>/.local/libmpv/libmpv-2.dll
    candidates.append(Path(__file__).resolve().parents[3] / ".local" / "libmpv")
    return candidates


def find_libmpv_dir() -> Path | None:
    """Return the first directory containing ``libmpv-2.dll``."""
    for candidate in _candidate_dirs():
        try:
            if (candidate / LIBMPV_DLL_NAME).is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def load_mpv_module() -> ModuleType:
    """Import ``mpv`` after making the verified local libmpv DLL discoverable."""
    global _mpv_module
    if _mpv_module is not None:
        return _mpv_module

    directory = find_libmpv_dir()
    if directory is None:
        raise PlaybackUnavailable(
            f"{LIBMPV_DLL_NAME} was not found. Place the libmpv runtime in "
            ".local/libmpv or set MEDIA_LIBRARY_LIBMPV_DIR."
        )

    if os.name == "nt":
        # python-mpv resolves the DLL through ctypes.util.find_library (PATH),
        # while its own dependencies are resolved through the DLL directory.
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
        try:
            _dll_directory_handles.append(os.add_dll_directory(str(directory)))
        except (AttributeError, OSError) as exc:
            raise PlaybackUnavailable(f"Could not register libmpv directory: {exc}") from exc
    try:
        import mpv as mpv_module
    except (ImportError, OSError) as exc:
        raise PlaybackUnavailable(f"Could not load libmpv from {directory}: {exc}") from exc

    _mpv_module = mpv_module
    logger.info("Loaded python-mpv %s from %s", mpv_module.__version__, directory)
    return _mpv_module
