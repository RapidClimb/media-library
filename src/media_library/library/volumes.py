"""Windows volume identity helpers used to keep removable-drive roots stable."""

from __future__ import annotations

import ctypes
import logging
import string
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .models import LibraryError, VolumeIdentity

logger = logging.getLogger(__name__)


class VolumeResolver(Protocol):
    """Resolve a stored volume serial back to a mounted drive root."""

    def identify(self, path: Path) -> VolumeIdentity: ...

    def locate(self, volume_serial: str, fallback_path: Path) -> Path | None: ...


class WindowsVolumeResolver:
    """Use Win32 volume serial numbers instead of trusting drive letters."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise LibraryError("Library folder scanning is supported on Windows only.")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._get_volume_information = kernel32.GetVolumeInformationW
        self._get_volume_information.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        self._get_volume_information.restype = wintypes.BOOL

    def _read_volume(self, drive_root: str) -> tuple[str, str] | None:
        volume_label = ctypes.create_unicode_buffer(261)
        filesystem_name = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD()
        max_component = wintypes.DWORD()
        flags = wintypes.DWORD()
        try:
            ok = self._get_volume_information(
                drive_root,
                volume_label,
                len(volume_label),
                ctypes.byref(serial),
                ctypes.byref(max_component),
                ctypes.byref(flags),
                filesystem_name,
                len(filesystem_name),
            )
        except OSError:
            return None
        if not ok:
            return None
        return f"{serial.value:08X}", volume_label.value

    def identify(self, path: Path) -> VolumeIdentity:
        try:
            resolved = Path(path).expanduser().resolve(strict=True)
        except OSError as exc:
            raise LibraryError(f"Folder does not exist: {path}") from exc
        anchor = resolved.anchor
        if len(anchor) != 3 or anchor[1] != ":" or not anchor[0].isalpha():
            raise LibraryError("Only folders on local Windows drives are supported.")
        volume = self._read_volume(anchor)
        if volume is None:
            raise LibraryError(f"Could not read volume information for {anchor}")
        serial, label = volume
        relative = resolved.relative_to(Path(anchor))
        relative_text = "" if relative == Path(".") else relative.as_posix()
        return VolumeIdentity(serial=serial, label=label, relative_path=relative_text)

    def locate(self, volume_serial: str, fallback_path: Path) -> Path | None:
        serial = volume_serial.strip().upper()
        if not serial:
            return None
        letters = string.ascii_uppercase
        preferred = ""
        anchor = Path(fallback_path).anchor
        if len(anchor) == 3 and anchor[1] == ":" and anchor[0].isalpha():
            preferred = anchor[0].upper()
        order = ([preferred] if preferred else []) + [
            letter for letter in letters if letter != preferred
        ]
        for letter in order:
            root = f"{letter}:\\"
            try:
                if not Path(root).is_dir():
                    continue
            except OSError:
                continue
            volume = self._read_volume(root)
            if volume is not None and volume[0] == serial:
                return Path(root)
        return None


@dataclass(frozen=True, slots=True)
class RootFolderResolution:
    """Current on-disk folder of one catalog root, or why there is none.

    ``volume_mounted`` is ``False`` only when the root stores a volume serial
    and :meth:`VolumeResolver.locate` could not find that volume. In that case
    ``path`` is always ``None``. Legacy roots without a serial use their
    ``last_known_path`` and are reported as mounted (or path-missing) based on
    that directory check, matching the behaviour the catalog has always had.
    """

    path: Path | None
    volume_mounted: bool


def resolve_root_folder(
    resolver: VolumeResolver,
    *,
    volume_serial: str,
    relative_path: str,
    last_known_path: str,
) -> RootFolderResolution:
    """Resolve a stored root to its current folder using one shared rule.

    A root with a stored serial is usable only while that serial is mounted and
    the registered relative folder exists below it; there is deliberately no
    fallback to ``last_known_path`` (it could point at an unrelated location on
    a reconnected or renamed drive). Roots without a serial keep the legacy
    last-known-path rule. ``OSError`` while locating the volume or checking the
    folder is treated as unavailable; this helper never raises for an
    unresolvable root.
    """
    last_known = Path(last_known_path)
    serial = str(volume_serial or "")
    if serial:
        try:
            mounted = resolver.locate(serial, last_known)
        except OSError:
            mounted = None
        if mounted is None:
            return RootFolderResolution(path=None, volume_mounted=False)
        candidate = Path(mounted) / Path(relative_path) if relative_path else Path(mounted)
    else:
        candidate = last_known
    try:
        resolved = candidate if candidate.is_dir() else None
    except OSError:
        resolved = None
    return RootFolderResolution(path=resolved, volume_mounted=True)
