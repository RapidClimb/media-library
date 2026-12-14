"""Windows volume identity helpers used to keep removable-drive roots stable."""

from __future__ import annotations

import ctypes
import logging
import string
import sys
from ctypes import wintypes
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
