"""Game executable targets, completed launch sessions, and Windows process-tree tracking."""

from __future__ import annotations

import ctypes
import logging
import math
import subprocess
from collections.abc import Sequence
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .database import Database

if TYPE_CHECKING:
    from .library import LibraryItem

logger = logging.getLogger(__name__)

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


@dataclass(frozen=True, slots=True)
class LaunchTarget:
    path: Path
    relative_path: str


@dataclass(frozen=True, slots=True)
class GameStats:
    last_started_at: str | None = None
    total_seconds: float = 0.0
    session_count: int = 0


@dataclass(frozen=True, slots=True)
class GameSessionRecord:
    id: int
    item_id: int
    started_at: str
    ended_at: str
    duration_seconds: float
    executable_relative_path: str | None
    exit_code: int | None


class GameService:
    """Stores game targets and completed sessions; launches use Windows Job Objects."""

    def __init__(self, database: Database) -> None:
        self.database = database

    @contextmanager
    def _connection(self):
        connection = self.database.connect()
        try:
            yield connection
        finally:
            connection.close()

    # ------------------------------------------------------------------ executable targets
    def target_for_item(self, item: LibraryItem) -> LaunchTarget | None:
        """Resolve the configured executable, or the item itself for a top-level .exe."""
        if item.category != "games" or item.availability != "available":
            return None
        root = Path(item.full_path)
        if item.kind == "folder":
            if not root.is_dir():
                return None
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT executable_relative_path FROM game_targets WHERE item_id = ?",
                    (item.id,),
                ).fetchone()
            if row is None:
                return None
            relative = str(row["executable_relative_path"])
            candidate = (root / relative).resolve()
            try:
                candidate.relative_to(root.resolve())
            except ValueError:
                return None
            if candidate.suffix.casefold() != ".exe" or not candidate.is_file():
                return None
            return LaunchTarget(candidate, relative)
        if root.is_file() and root.suffix.casefold() == ".exe":
            return LaunchTarget(root, item.name)
        return None

    def set_target(self, item: LibraryItem, executable_path: Path | str) -> LaunchTarget:
        """Store an executable chosen inside an available top-level game folder."""
        if item.category != "games" or item.kind != "folder":
            raise GameError("Game executable targets can only be chosen for game folders.")
        if item.availability != "available":
            raise GameError("The game item is not available.")
        root = Path(item.full_path).resolve()
        if not root.is_dir():
            raise GameError("The game folder does not exist.")
        candidate = Path(executable_path).resolve()
        if candidate.suffix.casefold() != ".exe" or not candidate.is_file():
            raise GameError("The main executable must be an existing .exe file.")
        try:
            relative = candidate.relative_to(root).as_posix()
        except ValueError as exc:
            raise GameError("The main executable must be inside this game folder.") from exc
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO game_targets (item_id, executable_relative_path, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    executable_relative_path = excluded.executable_relative_path,
                    updated_at = excluded.updated_at
                """,
                (item.id, relative, now),
            )
            connection.commit()
        logger.info("Game main executable set for item %s: %s", item.id, relative)
        return LaunchTarget(candidate, relative)

    def clear_target(self, item_id: int) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM game_targets WHERE item_id = ?", (item_id,))
            connection.commit()

    # ------------------------------------------------------------------ launch sessions
    def record_session(
        self,
        item_id: int,
        started_at: str,
        ended_at: str,
        duration_seconds: float,
        executable_relative_path: str | None = None,
        exit_code: int | None = None,
    ) -> int:
        duration = float(duration_seconds)
        if not math.isfinite(duration) or duration < 0:
            raise ValueError("Game session duration must be a finite non-negative number.")
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO game_sessions (
                    item_id, started_at, ended_at, duration_seconds,
                    executable_relative_path, exit_code
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    started_at,
                    ended_at,
                    duration,
                    executable_relative_path,
                    exit_code,
                ),
            )
            connection.commit()
            session_id = int(cursor.lastrowid)
        logger.info(
            "Recorded game session id=%s item=%s duration=%.3fs exit_code=%s",
            session_id,
            item_id,
            duration,
            exit_code,
        )
        return session_id

    def stats(self, item_id: int) -> GameStats:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT MAX(started_at) AS last_started_at,
                       COALESCE(SUM(duration_seconds), 0.0) AS total_seconds,
                       COUNT(*) AS session_count
                FROM game_sessions
                WHERE item_id = ?
                """,
                (item_id,),
            ).fetchone()
        if row is None or int(row["session_count"] or 0) == 0:
            return GameStats()
        return GameStats(
            last_started_at=row["last_started_at"],
            total_seconds=float(row["total_seconds"] or 0.0),
            session_count=int(row["session_count"] or 0),
        )

    def recent_sessions(self, item_id: int, *, limit: int = 100) -> list[GameSessionRecord]:
        safe_limit = max(1, min(int(limit), 500))
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT id, item_id, started_at, ended_at, duration_seconds,
                       executable_relative_path, exit_code
                FROM game_sessions
                WHERE item_id = ?
                ORDER BY started_at DESC, id DESC
                LIMIT ?
                """,
                (item_id, safe_limit),
            ).fetchall()
        return [
            GameSessionRecord(
                id=int(row["id"]),
                item_id=int(row["item_id"]),
                started_at=str(row["started_at"]),
                ended_at=str(row["ended_at"]),
                duration_seconds=float(row["duration_seconds"]),
                executable_relative_path=row["executable_relative_path"],
                exit_code=int(row["exit_code"]) if row["exit_code"] is not None else None,
            )
            for row in rows
        ]


def is_game_launch_candidate(item: LibraryItem) -> bool:
    """A game folder can choose an executable; a top-level .exe launches itself."""
    if item.category != "games":
        return False
    return item.kind == "folder" or Path(item.name).suffix.casefold() == ".exe"


# ------------------------------------------------------------ Windows process tracking

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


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
        if self._closed or self._job_handle is None:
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
        if self._closed or self._process_handle is None:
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
        if process_handle:
            kernel32.CloseHandle(process_handle)
        if job_handle:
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
