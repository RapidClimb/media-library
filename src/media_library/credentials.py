"""Small-secret storage backed by Windows Credential Manager.

Only generic, current-user credentials (``CRED_TYPE_GENERIC``) are used. The
module calls ``advapi32`` through :mod:`ctypes`, so no extra dependency is
needed. Values are never logged or written to the settings file.
"""

from __future__ import annotations

import sys
import threading
from typing import Protocol

_CRED_MAX_CREDENTIAL_BLOB_SIZE = 5 * 512
_DEFAULT_PREFIX = "MediaLibrary/"


class CredentialError(OSError):
    """Windows Credential Manager could not complete the requested operation."""


class CredentialStore(Protocol):
    """Minimal key/value interface for named secrets of the current user."""

    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> None: ...


class _CredentialApi(Protocol):
    """Low-level backend used by :class:`WindowsCredentialStore`."""

    def read(self, target: str) -> str | None: ...

    def write(self, target: str, secret: str) -> None: ...

    def delete(self, target: str) -> None: ...


class MemoryCredentialStore:
    """Process-local backend used by tests and non-Windows development."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._values.get(name)

    def set(self, name: str, value: str) -> None:
        if not isinstance(value, str) or not value:
            raise ValueError("Stored credential must be a non-empty string")
        with self._lock:
            self._values[name] = value

    def delete(self, name: str) -> None:
        with self._lock:
            self._values.pop(name, None)


class UnavailableCredentialStore:
    """Non-Windows fallback: reads yield nothing and clearing is harmless."""

    def get(self, name: str) -> str | None:
        del name
        return None

    def delete(self, name: str) -> None:
        del name

    def set(self, name: str, value: str) -> None:
        del name, value
        raise CredentialError("Windows Credential Manager is only available on Windows")


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _CRED_TYPE_GENERIC = 1
    _CRED_PERSIST_LOCAL_MACHINE = 2
    _ERROR_NOT_FOUND = 1168

    class _CredentialW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    class _WinCredApi:
        """Thin ``advapi32`` wrapper; kept separate so tests can substitute it."""

        def __init__(self) -> None:
            advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
            advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CredentialW), wintypes.DWORD]
            advapi32.CredWriteW.restype = wintypes.BOOL
            advapi32.CredReadW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.POINTER(ctypes.POINTER(_CredentialW)),
            ]
            advapi32.CredReadW.restype = wintypes.BOOL
            advapi32.CredDeleteW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
            ]
            advapi32.CredDeleteW.restype = wintypes.BOOL
            advapi32.CredFree.argtypes = [ctypes.c_void_p]
            advapi32.CredFree.restype = None
            self._advapi32 = advapi32

        def write(self, target: str, secret: str) -> None:
            data = secret.encode("utf-16-le")
            array = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
            credential = _CredentialW(
                Type=_CRED_TYPE_GENERIC,
                TargetName=target,
                Comment="Media Library secret",
                CredentialBlobSize=len(data),
                CredentialBlob=ctypes.cast(array, ctypes.POINTER(ctypes.c_ubyte)),
                Persist=_CRED_PERSIST_LOCAL_MACHINE,
                UserName="MediaLibrary",
            )
            if not self._advapi32.CredWriteW(ctypes.byref(credential), 0):
                raise CredentialError(ctypes.get_last_error(), "CredWriteW failed")

        def read(self, target: str) -> str | None:
            pointer = ctypes.POINTER(_CredentialW)()
            if not self._advapi32.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
                error = ctypes.get_last_error()
                if error == _ERROR_NOT_FOUND:
                    return None
                raise CredentialError(error, "CredReadW failed")
            try:
                credential = pointer.contents
                size = int(credential.CredentialBlobSize)
                if size <= 0 or not credential.CredentialBlob:
                    return ""
                raw = ctypes.string_at(credential.CredentialBlob, size)
            finally:
                self._advapi32.CredFree(pointer)
            try:
                return raw.decode("utf-16-le")
            except UnicodeDecodeError as exc:
                raise CredentialError("Stored credential is not valid UTF-16") from exc

        def delete(self, target: str) -> None:
            if not self._advapi32.CredDeleteW(target, _CRED_TYPE_GENERIC, 0):
                error = ctypes.get_last_error()
                if error == _ERROR_NOT_FOUND:
                    return
                raise CredentialError(error, "CredDeleteW failed")

    def _new_win_cred_api() -> _CredentialApi:
        return _WinCredApi()

else:

    def _new_win_cred_api() -> _CredentialApi:
        raise CredentialError("Windows Credential Manager is only available on Windows")


class WindowsCredentialStore:
    """Store generic credentials for the current Windows user."""

    def __init__(self, prefix: str = _DEFAULT_PREFIX, *, api: _CredentialApi | None = None) -> None:
        if sys.platform != "win32":
            raise CredentialError("Windows Credential Manager is only available on Windows")
        self._prefix = prefix
        self._api: _CredentialApi = api if api is not None else _new_win_cred_api()

    def _target(self, name: str) -> str:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Credential name must be a non-empty string")
        return f"{self._prefix}{name}"

    def get(self, name: str) -> str | None:
        secret = self._api.read(self._target(name))
        if not secret:
            return None
        return secret

    def set(self, name: str, value: str) -> None:
        target = self._target(name)
        if not isinstance(value, str) or not value:
            raise ValueError("Stored credential must be a non-empty string")
        if len(value.encode("utf-16-le")) > _CRED_MAX_CREDENTIAL_BLOB_SIZE:
            raise CredentialError("Credential is too large for Windows Credential Manager")
        self._api.write(target, value)

    def delete(self, name: str) -> None:
        self._api.delete(self._target(name))


_DEFAULT_STORE: CredentialStore | None = None


def default_credential_store() -> CredentialStore:
    """Return the process-wide backend; tests monkeypatch this function."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = (
            WindowsCredentialStore() if sys.platform == "win32" else UnavailableCredentialStore()
        )
    return _DEFAULT_STORE


__all__ = [
    "CredentialError",
    "CredentialStore",
    "MemoryCredentialStore",
    "UnavailableCredentialStore",
    "WindowsCredentialStore",
    "default_credential_store",
]
