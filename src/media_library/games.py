"""Game launch actions, completed launch sessions, and Windows process tracking."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from .categories import ACTION_LAUNCH_GAME, DEFAULT_CATEGORY_REGISTRY
from .database import Database
from .game_process import _INVALID_HANDLE_VALUE as _INVALID_HANDLE_VALUE
from .game_process import (
    _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION as _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
)
from .game_process import _PROCESS_INFORMATION as _PROCESS_INFORMATION
from .game_process import _PROCESS_QUERY_LIMITED_INFORMATION as _PROCESS_QUERY_LIMITED_INFORMATION
from .game_process import _PROCESSENTRY32W as _PROCESSENTRY32W
from .game_process import _STARTUPINFOW as _STARTUPINFOW
from .game_process import _STILL_ACTIVE as _STILL_ACTIVE
from .game_process import _TH32CS_SNAPPROCESS as _TH32CS_SNAPPROCESS
from .game_process import _TOOLHELP_READY as _TOOLHELP_READY
from .game_process import CREATE_NEW_CONSOLE as CREATE_NEW_CONSOLE
from .game_process import CREATE_NEW_PROCESS_GROUP as CREATE_NEW_PROCESS_GROUP
from .game_process import CREATE_NO_WINDOW as CREATE_NO_WINDOW
from .game_process import CREATE_SUSPENDED as CREATE_SUSPENDED
from .game_process import GameError as GameError
from .game_process import GameLaunchError as GameLaunchError
from .game_process import GameProcessSession as GameProcessSession
from .game_process import ProcessInfo as ProcessInfo
from .game_process import _now as _now
from .game_process import _process_image_path as _process_image_path
from .game_process import _process_name as _process_name
from .game_process import _windows_error as _windows_error
from .game_process import count_processes_by_name as count_processes_by_name
from .game_process import count_processes_in_directory as count_processes_in_directory
from .game_process import iter_processes as iter_processes
from .game_process import kernel32 as kernel32
from .game_process import launch_game_process as launch_game_process
from .game_process import list_processes as list_processes

if TYPE_CHECKING:
    from .library import LibraryItem

logger = logging.getLogger(__name__)


TRACKING_MODES: tuple[str, ...] = (
    "process_tree",
    "original_process",
    "directory",
    "process_name",
)
DEFAULT_TRACKING_MODE = "process_tree"
DEFAULT_ACTION_NAME = "Default"

_ACTION_COLUMNS = (
    "id, item_id, name, executable_relative_path, arguments, working_directory, "
    "tracking_mode, is_default, sort_order, created_at, updated_at"
)


@dataclass(frozen=True, slots=True)
class LaunchTarget:
    """A resolved launch: executable, parsed arguments, working directory, and tracking.

    ``working_directory`` is absolute (it defaults to the executable's folder).
    ``arguments`` are parsed from the stored Windows command-line string with
    :func:`split_windows_arguments`.
    """

    path: Path
    relative_path: str
    action_id: int | None = None
    action_name: str = ""
    arguments: tuple[str, ...] = ()
    raw_arguments: str = ""
    working_directory: Path | None = None
    working_directory_relative: str = ""
    tracking_mode: str = DEFAULT_TRACKING_MODE


@dataclass(frozen=True, slots=True)
class GameAction:
    """One stored launch action: a named executable plus arguments and tracking."""

    id: int
    item_id: int
    name: str
    executable_relative_path: str
    arguments: str = ""
    working_directory: str = ""
    tracking_mode: str = DEFAULT_TRACKING_MODE
    is_default: bool = False
    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""


def split_windows_arguments(text: str) -> tuple[str, ...]:
    """Split a Windows command-line string using CommandLineToArgvW rules.

    Quotes group whitespace, doubled quotes inside a quoted run become one quote,
    and backslashes are literal except before a quote (where ``2n`` backslashes
    plus ``"`` yield ``n`` backslashes and toggle quoting, and ``2n + 1`` yield
    ``n`` backslashes plus a literal quote). An unterminated quote is tolerated
    like Windows does: the rest of the text stays in the argument.
    """
    if not text or not text.strip():
        return ()
    arguments: list[str] = []
    current: list[str] = []
    in_quotes = False
    has_token = False
    index = 0
    length = len(text)
    while index < length:
        character = text[index]
        if character == "\\":
            start = index
            while index < length and text[index] == "\\":
                index += 1
            count = index - start
            if index < length and text[index] == '"':
                current.append("\\" * (count // 2))
                if count % 2 == 1:
                    current.append('"')
                else:
                    in_quotes = not in_quotes
                index += 1
            else:
                current.append("\\" * count)
            has_token = True
            continue
        if character == '"':
            has_token = True
            if in_quotes and index + 1 < length and text[index + 1] == '"':
                current.append('"')
                index += 2
                continue
            in_quotes = not in_quotes
            index += 1
            continue
        if character in " \t" and not in_quotes:
            if has_token:
                arguments.append("".join(current))
                current = []
                has_token = False
            index += 1
            continue
        current.append(character)
        has_token = True
        index += 1
    if has_token:
        arguments.append("".join(current))
    return tuple(arguments)


def _normalize_name(name: str) -> str:
    text = str(name or "").strip()
    if not text:
        raise GameError("A launch action needs a name.")
    return text


def _normalize_arguments(arguments: str) -> str:
    if not isinstance(arguments, str):
        raise GameError("Launch arguments must be text.")
    return arguments


def _normalize_tracking_mode(mode: str) -> str:
    text = str(mode or "").strip()
    if text not in TRACKING_MODES:
        raise GameError(f"Unknown tracking mode: {mode!r}")
    return text


def _normalize_working_directory(root: Path, value: str) -> str:
    """Validate a game-folder-relative working directory; empty means the exe folder."""
    text = str(value or "").strip().replace("\\", "/")
    if not text or text == ".":
        return ""
    relative = Path(text)
    if relative.is_absolute() or relative.drive or relative.root:
        raise GameError("The working directory must be relative to this game folder.")
    candidate = (root / relative).resolve()
    try:
        inside = candidate.relative_to(root)
    except ValueError as exc:
        raise GameError("The working directory must stay inside this game folder.") from exc
    if not candidate.is_dir():
        raise GameError("The working directory must be an existing folder inside this game folder.")
    normalized = inside.as_posix()
    return "" if normalized == "." else normalized


def _action_from_row(row) -> GameAction:
    return GameAction(
        id=int(row["id"]),
        item_id=int(row["item_id"]),
        name=str(row["name"]),
        executable_relative_path=str(row["executable_relative_path"]),
        arguments=str(row["arguments"] or ""),
        working_directory=str(row["working_directory"] or ""),
        tracking_mode=str(row["tracking_mode"] or DEFAULT_TRACKING_MODE),
        is_default=bool(row["is_default"]),
        sort_order=int(row["sort_order"] or 0),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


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

    # ------------------------------------------------------------------ executable targets
    def target_for_item(self, item: LibraryItem) -> LaunchTarget | None:
        """Resolve the item's default launch action, or a top-level .exe itself."""
        if item.category != "games" or item.availability != "available":
            return None
        root = Path(item.full_path)
        if item.kind == "folder":
            if not root.is_dir():
                return None
            with self.database.connection() as connection:
                row = connection.execute(
                    f"SELECT {_ACTION_COLUMNS} FROM game_actions "
                    "WHERE item_id = ? AND is_default = 1",
                    (item.id,),
                ).fetchone()
            if row is None:
                return None
            return self._resolve_action(root, row)
        if root.is_file() and root.suffix.casefold() == ".exe":
            return LaunchTarget(root, item.name)
        return None

    # ------------------------------------------------------------------ launch actions
    @staticmethod
    def _game_root(item: LibraryItem) -> Path:
        if item.category != "games" or item.kind != "folder":
            raise GameError("Game launch actions can only be chosen for game folders.")
        if item.availability != "available":
            raise GameError("The game item is not available.")
        root = Path(item.full_path).resolve()
        if not root.is_dir():
            raise GameError("The game folder does not exist.")
        return root

    @staticmethod
    def _relative_executable(root: Path, executable_path: Path | str) -> tuple[Path, str]:
        candidate = Path(executable_path).resolve()
        if candidate.suffix.casefold() != ".exe" or not candidate.is_file():
            raise GameError("The main executable must be an existing .exe file.")
        try:
            relative = candidate.relative_to(root).as_posix()
        except ValueError as exc:
            raise GameError("The main executable must be inside this game folder.") from exc
        return candidate, relative

    def list_actions(self, item_id: int) -> list[GameAction]:
        """Every launch action for one item, in stored display order."""
        with self.database.connection() as connection:
            rows = connection.execute(
                f"SELECT {_ACTION_COLUMNS} FROM game_actions "
                "WHERE item_id = ? ORDER BY sort_order, id",
                (int(item_id),),
            ).fetchall()
        return [_action_from_row(row) for row in rows]

    def create_action(
        self,
        item: LibraryItem,
        *,
        name: str,
        executable_path: Path | str,
        arguments: str = "",
        working_directory: str = "",
        tracking_mode: str = DEFAULT_TRACKING_MODE,
        is_default: bool | None = None,
        sort_order: int | None = None,
    ) -> GameAction:
        """Add a launch action; the first action (or ``is_default=True``) becomes default."""
        root = self._game_root(item)
        cleaned_name = _normalize_name(name)
        _, relative = self._relative_executable(root, executable_path)
        cleaned_arguments = _normalize_arguments(arguments)
        cleaned_working_directory = _normalize_working_directory(root, working_directory)
        mode = _normalize_tracking_mode(tracking_mode)
        now = _now()
        with self.database.connection() as connection:
            has_default = (
                connection.execute(
                    "SELECT 1 FROM game_actions WHERE item_id = ? AND is_default = 1",
                    (item.id,),
                ).fetchone()
                is not None
            )
            if sort_order is None:
                next_row = connection.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order "
                    "FROM game_actions WHERE item_id = ?",
                    (item.id,),
                ).fetchone()
                order = int(next_row["next_order"])
            else:
                order = int(sort_order)
            make_default = bool(is_default) if is_default is not None else not has_default
            if make_default and has_default:
                connection.execute(
                    "UPDATE game_actions SET is_default = 0, updated_at = ? "
                    "WHERE item_id = ? AND is_default = 1",
                    (now, item.id),
                )
            cursor = connection.execute(
                """
                INSERT INTO game_actions (
                    item_id, name, executable_relative_path, arguments, working_directory,
                    tracking_mode, is_default, sort_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.id,
                    cleaned_name,
                    relative,
                    cleaned_arguments,
                    cleaned_working_directory,
                    mode,
                    1 if make_default else 0,
                    order,
                    now,
                    now,
                ),
            )
            action_id = int(cast(int, cursor.lastrowid))
            self._sync_game_target(connection, item.id, now)
            connection.commit()
            row = connection.execute(
                f"SELECT {_ACTION_COLUMNS} FROM game_actions WHERE id = ?", (action_id,)
            ).fetchone()
        action = _action_from_row(row)
        logger.info("Game launch action created for item %s: %s", item.id, action.name)
        return action

    def update_action(
        self,
        item: LibraryItem,
        action_id: int,
        *,
        name: str | None = None,
        executable_path: Path | str | None = None,
        arguments: str | None = None,
        working_directory: str | None = None,
        tracking_mode: str | None = None,
        sort_order: int | None = None,
    ) -> GameAction:
        """Change the given fields of an action; ``None`` leaves a field untouched."""
        root = self._game_root(item)
        with self.database.connection() as connection:
            row = connection.execute(
                f"SELECT {_ACTION_COLUMNS} FROM game_actions WHERE id = ? AND item_id = ?",
                (int(action_id), item.id),
            ).fetchone()
            if row is None:
                raise GameError("The launch action does not exist for this game.")
            updates: dict[str, object] = {}
            if name is not None:
                updates["name"] = _normalize_name(name)
            if executable_path is not None:
                _, updates["executable_relative_path"] = self._relative_executable(
                    root, executable_path
                )
            if arguments is not None:
                updates["arguments"] = _normalize_arguments(arguments)
            if working_directory is not None:
                updates["working_directory"] = _normalize_working_directory(root, working_directory)
            if tracking_mode is not None:
                updates["tracking_mode"] = _normalize_tracking_mode(tracking_mode)
            if sort_order is not None:
                updates["sort_order"] = int(sort_order)
            if updates:
                now = _now()
                updates["updated_at"] = now
                assignments = ", ".join(f"{column} = ?" for column in updates)
                connection.execute(
                    f"UPDATE game_actions SET {assignments} WHERE id = ? AND item_id = ?",
                    (*updates.values(), int(action_id), item.id),
                )
                self._sync_game_target(connection, item.id, now)
                connection.commit()
            updated = connection.execute(
                f"SELECT {_ACTION_COLUMNS} FROM game_actions WHERE id = ?", (int(action_id),)
            ).fetchone()
        return _action_from_row(updated)

    def delete_action(self, item_id: int, action_id: int) -> None:
        """Delete one action; deleting the default promotes the next action, if any."""
        now = _now()
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT id, is_default FROM game_actions WHERE id = ? AND item_id = ?",
                (int(action_id), int(item_id)),
            ).fetchone()
            if row is None:
                raise GameError("The launch action does not exist for this game.")
            connection.execute(
                "DELETE FROM game_actions WHERE id = ? AND item_id = ?",
                (int(action_id), int(item_id)),
            )
            if int(row["is_default"] or 0):
                replacement = connection.execute(
                    "SELECT id FROM game_actions WHERE item_id = ? ORDER BY sort_order, id LIMIT 1",
                    (int(item_id),),
                ).fetchone()
                if replacement is not None:
                    connection.execute(
                        "UPDATE game_actions SET is_default = 1, updated_at = ? WHERE id = ?",
                        (now, int(replacement["id"])),
                    )
            self._sync_game_target(connection, int(item_id), now)
            connection.commit()
        logger.info("Game launch action deleted for item %s: %s", item_id, action_id)

    def set_default_action(self, item_id: int, action_id: int) -> GameAction:
        """Make one action the only default launch for its item."""
        now = _now()
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT id FROM game_actions WHERE id = ? AND item_id = ?",
                (int(action_id), int(item_id)),
            ).fetchone()
            if row is None:
                raise GameError("The launch action does not exist for this game.")
            connection.execute(
                "UPDATE game_actions SET is_default = 0, updated_at = ? "
                "WHERE item_id = ? AND is_default = 1 AND id <> ?",
                (now, int(item_id), int(action_id)),
            )
            connection.execute(
                "UPDATE game_actions SET is_default = 1, updated_at = ? WHERE id = ?",
                (now, int(action_id)),
            )
            self._sync_game_target(connection, int(item_id), now)
            connection.commit()
            updated = connection.execute(
                f"SELECT {_ACTION_COLUMNS} FROM game_actions WHERE id = ?", (int(action_id),)
            ).fetchone()
        return _action_from_row(updated)

    def action_target(self, item: LibraryItem, action_id: int) -> LaunchTarget | None:
        """Resolve one specific action of an available game folder, if still launchable."""
        if item.category != "games" or item.availability != "available":
            return None
        if item.kind != "folder":
            return None
        root = Path(item.full_path)
        if not root.is_dir():
            return None
        with self.database.connection() as connection:
            row = connection.execute(
                f"SELECT {_ACTION_COLUMNS} FROM game_actions WHERE id = ? AND item_id = ?",
                (int(action_id), item.id),
            ).fetchone()
        if row is None:
            return None
        return self._resolve_action(root, row)

    def _resolve_action(self, root: Path, row) -> LaunchTarget | None:
        root_resolved = root.resolve()
        relative = str(row["executable_relative_path"])
        candidate = (root_resolved / relative).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError:
            return None
        if candidate.suffix.casefold() != ".exe" or not candidate.is_file():
            return None
        working_relative = str(row["working_directory"] or "")
        if working_relative:
            try:
                working = (root_resolved / working_relative).resolve()
                working.relative_to(root_resolved)
            except ValueError, OSError:
                return None
            if not working.is_dir():
                return None
        else:
            working = candidate.parent
        mode = str(row["tracking_mode"] or DEFAULT_TRACKING_MODE)
        if mode not in TRACKING_MODES:
            mode = DEFAULT_TRACKING_MODE
        raw_arguments = str(row["arguments"] or "")
        return LaunchTarget(
            candidate,
            relative,
            action_id=int(row["id"]),
            action_name=str(row["name"]),
            arguments=split_windows_arguments(raw_arguments),
            raw_arguments=raw_arguments,
            working_directory=working,
            working_directory_relative=working_relative,
            tracking_mode=mode,
        )

    @staticmethod
    def _sync_game_target(connection, item_id: int, now: str) -> None:
        """Mirror the default action into legacy ``game_targets`` (empty when no default)."""
        row = connection.execute(
            "SELECT executable_relative_path FROM game_actions "
            "WHERE item_id = ? AND is_default = 1",
            (int(item_id),),
        ).fetchone()
        if row is None:
            connection.execute("DELETE FROM game_targets WHERE item_id = ?", (int(item_id),))
            return
        connection.execute(
            """
            INSERT INTO game_targets (item_id, executable_relative_path, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                executable_relative_path = excluded.executable_relative_path,
                updated_at = excluded.updated_at
            """,
            (int(item_id), str(row["executable_relative_path"]), now),
        )

    def set_target(self, item: LibraryItem, executable_path: Path | str) -> LaunchTarget:
        """Legacy API: set the default action's executable (creating the first action).

        Other fields of an existing default action (name, arguments, working
        directory, tracking mode) are kept.
        """
        if item.category != "games" or item.kind != "folder":
            raise GameError("Game executable targets can only be chosen for game folders.")
        if item.availability != "available":
            raise GameError("The game item is not available.")
        root = Path(item.full_path).resolve()
        if not root.is_dir():
            raise GameError("The game folder does not exist.")
        _, relative = self._relative_executable(root, executable_path)
        now = _now()
        with self.database.connection() as connection:
            default = connection.execute(
                "SELECT id FROM game_actions WHERE item_id = ? AND is_default = 1",
                (item.id,),
            ).fetchone()
            if default is not None:
                connection.execute(
                    "UPDATE game_actions SET executable_relative_path = ?, updated_at = ? "
                    "WHERE id = ?",
                    (relative, now, int(default["id"])),
                )
            else:
                existing = connection.execute(
                    "SELECT id FROM game_actions WHERE item_id = ? ORDER BY sort_order, id LIMIT 1",
                    (item.id,),
                ).fetchone()
                if existing is not None:
                    connection.execute(
                        "UPDATE game_actions SET executable_relative_path = ?, is_default = 1, "
                        "updated_at = ? WHERE id = ?",
                        (relative, now, int(existing["id"])),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO game_actions (
                            item_id, name, executable_relative_path, arguments,
                            working_directory, tracking_mode, is_default, sort_order,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, '', '', ?, 1, 0, ?, ?)
                        """,
                        (item.id, DEFAULT_ACTION_NAME, relative, DEFAULT_TRACKING_MODE, now, now),
                    )
            self._sync_game_target(connection, item.id, now)
            connection.commit()
        logger.info("Game main executable set for item %s: %s", item.id, relative)
        resolved = self.target_for_item(item)
        if resolved is None:
            raise GameError("The main executable could not be resolved.")
        return resolved

    def clear_target(self, item_id: int) -> None:
        """Legacy API: delete the default action; the next action, if any, becomes default."""
        now = _now()
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT id FROM game_actions WHERE item_id = ? AND is_default = 1",
                (int(item_id),),
            ).fetchone()
            if row is not None:
                connection.execute("DELETE FROM game_actions WHERE id = ?", (int(row["id"]),))
                replacement = connection.execute(
                    "SELECT id FROM game_actions WHERE item_id = ? ORDER BY sort_order, id LIMIT 1",
                    (int(item_id),),
                ).fetchone()
                if replacement is not None:
                    connection.execute(
                        "UPDATE game_actions SET is_default = 1, updated_at = ? WHERE id = ?",
                        (now, int(replacement["id"])),
                    )
            self._sync_game_target(connection, int(item_id), now)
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
        with self.database.connection() as connection:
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
            session_id = int(cast(int, cursor.lastrowid))
        logger.info(
            "Recorded game session id=%s item=%s duration=%.3fs exit_code=%s",
            session_id,
            item_id,
            duration,
            exit_code,
        )
        return session_id

    def stats(self, item_id: int) -> GameStats:
        with self.database.connection() as connection:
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
        with self.database.connection() as connection:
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
    spec = DEFAULT_CATEGORY_REGISTRY.find(item.category)
    if spec is None or spec.action != ACTION_LAUNCH_GAME:
        return False
    return item.kind == "folder" or Path(item.name).suffix.casefold() == ".exe"
