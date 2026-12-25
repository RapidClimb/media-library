"""Windows process launching and tracking for game actions."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from collections.abc import Iterable, Iterator, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CREATE_SUSPENDED = 0x00000004
CREATE_NEW_CONSOLE = 0x00000010
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
_JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
_STILL_ACTIVE = 259


class GameError(RuntimeError):
    """A user-facing game target or launch configuration problem."""


class GameLaunchError(GameError):
    """Windows could not start the process or track its process tree."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    """One running process from the Windows Toolhelp32 snapshot."""

    pid: int
    name: str = ""
    executable_path: str = ""
    parent_pid: int = 0


# ------------------------------------------------------------ Windows process tracking

kernel32: Any
try:  # Windows-only; importing the module elsewhere keeps the pure helpers usable.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
except (AttributeError, OSError):
    kernel32 = None


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong),
        ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong),
        ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
_TOOLHELP_READY = False


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


if kernel32 is not None:
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(_STARTUPINFOW),
        ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.ResumeThread.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _TOOLHELP_READY = sys.platform == "win32"


def _windows_error(action: str) -> GameLaunchError:
    code = ctypes.get_last_error()
    message = ctypes.FormatError(code).strip() or f"Windows error {code}"
    return GameLaunchError(f"{action} failed: {message} (error {code})")


class GameProcessSession:
    """A launched game plus the Job Object that contains its whole process tree."""

    def __init__(self, job_handle, process_handle, pid: int) -> None:
        self._job_handle = job_handle
        self._process_handle = process_handle
        self.pid = int(pid)
        self._closed = False

    def active_process_count(self) -> int:
        """Number of currently alive processes in the game's job (1 while root runs)."""
        if self._closed or self._job_handle is None or kernel32 is None:
            return 0
        info = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        ok = kernel32.QueryInformationJobObject(
            self._job_handle,
            _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
            None,
        )
        if not ok:
            raise _windows_error("QueryInformationJobObject")
        return int(info.ActiveProcesses)

    def exit_code(self) -> int | None:
        if self._closed or self._process_handle is None or kernel32 is None:
            return None
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(self._process_handle, ctypes.byref(code)):
            raise _windows_error("GetExitCodeProcess")
        if code.value == _STILL_ACTIVE:
            return None
        return int(code.value)

    def close_tracking(self) -> None:
        """Release handles without terminating the game when the app stops tracking."""
        if self._closed:
            return
        self._closed = True
        process_handle, self._process_handle = self._process_handle, None
        job_handle, self._job_handle = self._job_handle, None
        if process_handle and kernel32 is not None:
            kernel32.CloseHandle(process_handle)
        if job_handle and kernel32 is not None:
            kernel32.CloseHandle(job_handle)


def launch_game_process(
    executable: Path | str,
    *,
    arguments: Sequence[str] = (),
    cwd: Path | str | None = None,
    console: bool = False,
) -> GameProcessSession:
    """Start an .exe suspended, assign its whole tree to a Job Object, then resume it.

    A hidden console is used by default so launching GUI games does not pop up an
    extra console. The Job Object is created without KILL_ON_JOB_CLOSE: closing
    tracking never terminates the user's game process.
    """
    if kernel32 is None:
        raise GameLaunchError("Launching games is only supported on Windows.")
    exe = Path(executable)
    if exe.suffix.casefold() != ".exe" or not exe.is_file():
        raise GameLaunchError(f"Not an existing .exe file: {exe}")
    working_directory = Path(cwd) if cwd is not None else exe.parent
    if not working_directory.is_dir():
        raise GameLaunchError(f"Working directory does not exist: {working_directory}")
    job_handle = kernel32.CreateJobObjectW(None, None)
    if not job_handle:
        raise _windows_error("CreateJobObjectW")
    startup = _STARTUPINFOW()
    startup.cb = ctypes.sizeof(startup)
    process_info = _PROCESS_INFORMATION()
    command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(exe), *arguments]))
    creation_flags = CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP
    creation_flags |= CREATE_NEW_CONSOLE if console else CREATE_NO_WINDOW
    success = kernel32.CreateProcessW(
        str(exe),
        command_line,
        None,
        None,
        False,
        creation_flags,
        None,
        str(working_directory),
        ctypes.byref(startup),
        ctypes.byref(process_info),
    )
    if not success:
        error = _windows_error("CreateProcessW")
        kernel32.CloseHandle(job_handle)
        raise error
    process_handle = process_info.hProcess
    thread_handle = process_info.hThread
    if not kernel32.AssignProcessToJobObject(job_handle, process_handle):
        error = _windows_error("AssignProcessToJobObject")
        kernel32.TerminateProcess(process_handle, 1)
        kernel32.CloseHandle(thread_handle)
        kernel32.CloseHandle(process_handle)
        kernel32.CloseHandle(job_handle)
        raise error
    if kernel32.ResumeThread(thread_handle) == 0xFFFFFFFF:
        error = _windows_error("ResumeThread")
        kernel32.TerminateProcess(process_handle, 1)
        kernel32.CloseHandle(thread_handle)
        kernel32.CloseHandle(process_handle)
        kernel32.CloseHandle(job_handle)
        raise error
    kernel32.CloseHandle(thread_handle)
    return GameProcessSession(job_handle, process_handle, process_info.dwProcessId)


# --------------------------------------------------- Windows process enumeration (Toolhelp32)


def _process_image_path(pid: int) -> str:
    if kernel32 is None:
        return ""
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def iter_processes() -> Iterator[ProcessInfo]:
    """Yield a Toolhelp32 snapshot of running processes; empty on non-Windows.

    Executable paths come from ``QueryFullProcessImageNameW`` when it is
    permitted; protected processes yield an empty path but keep their name.
    """
    if kernel32 is None or not _TOOLHELP_READY:
        return
    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == _INVALID_HANDLE_VALUE:
        return
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            pid = int(entry.th32ProcessID)
            yield ProcessInfo(
                pid=pid,
                name=str(entry.szExeFile),
                executable_path=_process_image_path(pid),
                parent_pid=int(entry.th32ParentProcessID),
            )
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)


def list_processes() -> list[ProcessInfo]:
    """Materialise :func:`iter_processes` (safe to monkeypatch in tests)."""
    return list(iter_processes())


def _process_name(process: ProcessInfo) -> str:
    if process.name:
        return process.name
    if process.executable_path:
        return Path(process.executable_path).name
    return ""


def count_processes_in_directory(
    directory: Path | str,
    processes: Iterable[ProcessInfo] | None = None,
) -> int:
    """Count processes whose executable lives inside ``directory`` (subfolders included)."""
    if not str(directory).strip():
        return 0
    target = Path(directory).resolve()
    items = list_processes() if processes is None else processes
    count = 0
    for process in items:
        if not process.executable_path:
            continue
        try:
            image = Path(process.executable_path).resolve()
            image.relative_to(target)
        except (ValueError, OSError):
            continue
        count += 1
    return count


def count_processes_by_name(
    name: str,
    processes: Iterable[ProcessInfo] | None = None,
) -> int:
    """Count processes whose executable file name matches ``name`` (case-insensitive)."""
    wanted = Path(str(name)).name.casefold()
    if not wanted:
        return 0
    items = list_processes() if processes is None else processes
    return sum(1 for process in items if _process_name(process).casefold() == wanted)
