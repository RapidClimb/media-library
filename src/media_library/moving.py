"""Safe whole-item moves from the inbox, with verification and a move history."""

from __future__ import annotations

import errno
import hashlib
import logging
import os
import shutil
import stat
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from .database import Database
from .filesystem import is_link_or_reparse
from .library import FOLDER_CATEGORIES

logger = logging.getLogger(__name__)


class MoveError(RuntimeError):
    """A safe-move precondition or filesystem operation failed."""


@dataclass(frozen=True, slots=True)
class MovePlan:
    category: str
    source: Path
    destination_dir: Path
    destination: Path
    conflict_renamed: bool
    original_name: str
    final_name: str


@dataclass(frozen=True, slots=True)
class MoveResult:
    plan: MovePlan
    method: str
    status: str
    file_count: int
    bytes_moved: int
    message: str | None
    record_id: int | None


@dataclass(frozen=True, slots=True)
class MoveRecord:
    id: int
    source_path: str
    destination_path: str
    original_name: str
    final_name: str
    category: str
    method: str
    conflict_renamed: bool
    status: str
    file_count: int
    bytes_moved: int
    message: str | None
    started_at: str
    finished_at: str


@dataclass(frozen=True, slots=True)
class ActiveMove:
    """One inbox move or undo currently in flight inside this process.

    Moves are synchronous and the schema has no persistent "in progress" state,
    so the N-14 unavailable view reads this process-local registry to list
    moving items without changing any table.
    """

    id: int
    operation: str
    category: str
    source: Path
    destination: Path
    original_name: str
    final_name: str
    method: str
    started_at: str


@dataclass(frozen=True, slots=True)
class UndoMoveResult:
    """Outcome of moving one completed inbox move back to its original path."""

    record_id: int
    restored_path: Path
    moved_from: Path
    method: str
    file_count: int
    bytes_moved: int


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _is_cross_device(exc: OSError) -> bool:
    return exc.errno == errno.EXDEV or getattr(exc, "winerror", None) == 17


def _remove_path(path: Path) -> None:
    if not os.path.lexists(path):
        return
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def _unique_destination(destination_dir: Path, name: str, *, is_directory: bool) -> Path:
    if not os.path.lexists(destination_dir / name):
        return destination_dir / name
    parsed = Path(name)
    if is_directory or not parsed.suffix:
        stem, suffix = name, ""
    else:
        stem, suffix = parsed.stem, parsed.suffix
    for index in range(2, 10000):
        candidate = destination_dir / f"{stem} ({index}){suffix}"
        if not os.path.lexists(candidate):
            return candidate
    raise MoveError("Could not find a free name to keep both items.")


def _tree_stats(root: Path) -> tuple[int, int]:
    try:
        root_info = root.stat(follow_symlinks=False)
    except OSError as exc:
        raise MoveError(f"Could not inspect source: {exc}") from exc
    if is_link_or_reparse(root_info):
        raise MoveError("The source contains an unsupported reparse point.")
    if not stat.S_ISDIR(root_info.st_mode):
        if not stat.S_ISREG(root_info.st_mode):
            raise MoveError("Unsupported filesystem entry in source.")
        return 1, int(root_info.st_size)
    file_count = 0
    total = 0
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as iterator:
                children = list(iterator)
        except OSError as exc:
            raise MoveError(f"Could not inspect {directory}: {exc}") from exc
        for child in children:
            path = Path(child.path)
            relative = path.relative_to(root).as_posix()
            try:
                info = child.stat(follow_symlinks=False)
            except OSError as exc:
                raise MoveError(f"Could not inspect {path}: {exc}") from exc
            if is_link_or_reparse(info):
                if stat.S_ISLNK(info.st_mode):
                    continue
                raise MoveError(f"Unsupported reparse point in source: {relative}")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            elif stat.S_ISREG(info.st_mode):
                file_count += 1
                total += int(info.st_size)
            else:
                raise MoveError(f"Unsupported filesystem entry in source: {relative}")
    return file_count, total


def _sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _manifest(root: Path) -> tuple[dict[str, tuple[str, int, str]], int, int]:
    """Describe a file or directory tree for byte-for-byte copy verification."""
    try:
        root_info = root.stat(follow_symlinks=False)
    except OSError as exc:
        raise MoveError(f"Could not inspect {root}: {exc}") from exc
    if is_link_or_reparse(root_info):
        raise MoveError(f"Unsupported reparse point in source: {root}")
    if stat.S_ISREG(root_info.st_mode):
        size = int(root_info.st_size)
        return {"": ("file", size, _sha256_file(root))}, 1, size
    if not stat.S_ISDIR(root_info.st_mode):
        raise MoveError(f"Cannot verify unsupported source type: {root}")
    entries: dict[str, tuple[str, int, str]] = {}
    file_count = 0
    total = 0

    def visit(directory: Path, prefix: str) -> None:
        nonlocal file_count, total
        try:
            with os.scandir(directory) as iterator:
                children = sorted(iterator, key=lambda child: child.name.casefold())
        except OSError as exc:
            raise MoveError(f"Could not inspect {directory}: {exc}") from exc
        for child in children:
            relative = f"{prefix}/{child.name}" if prefix else child.name
            path = Path(child.path)
            try:
                info = child.stat(follow_symlinks=False)
            except OSError as exc:
                raise MoveError(f"Could not inspect {path}: {exc}") from exc
            if is_link_or_reparse(info):
                if not stat.S_ISLNK(info.st_mode):
                    raise MoveError(f"Unsupported reparse point in source: {relative}")
                entries[relative] = ("symlink", 0, os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                entries[relative] = ("dir", 0, "")
                visit(path, relative)
            elif stat.S_ISREG(info.st_mode):
                size = int(info.st_size)
                entries[relative] = ("file", size, _sha256_file(path))
                file_count += 1
                total += size
            else:
                raise MoveError(f"Unsupported filesystem entry in source: {relative}")

    visit(root, "")
    return entries, file_count, total


class MoveService:
    """Plans whole-item moves and performs them without ever overwriting."""

    def __init__(self, database: Database, inbox_dir: Path | str) -> None:
        self.database = database
        self.inbox_dir = Path(inbox_dir)
        self._active_moves_lock = threading.Lock()
        self._active_moves: dict[int, ActiveMove] = {}
        self._active_move_seq = 0

    def active_moves(self) -> tuple[ActiveMove, ...]:
        """Return the moves currently in flight (oldest first)."""
        with self._active_moves_lock:
            return tuple(sorted(self._active_moves.values(), key=lambda entry: entry.id))

    def _begin_active_move(
        self, operation: str, plan: MovePlan, method: str, started_at: str
    ) -> int:
        with self._active_moves_lock:
            self._active_move_seq += 1
            active_id = self._active_move_seq
            self._active_moves[active_id] = ActiveMove(
                id=active_id,
                operation=operation,
                category=plan.category,
                source=Path(plan.source),
                destination=Path(plan.destination),
                original_name=plan.original_name,
                final_name=plan.final_name,
                method=method,
                started_at=started_at,
            )
            return active_id

    def _update_active_move(self, active_id: int, *, method: str) -> None:
        with self._active_moves_lock:
            current = self._active_moves.get(active_id)
            if current is not None:
                self._active_moves[active_id] = replace(current, method=method)

    def _end_active_move(self, active_id: int) -> None:
        with self._active_moves_lock:
            self._active_moves.pop(active_id, None)

    def _validate_source(self, source: Path) -> Path:
        try:
            if source.is_symlink() or source.is_junction() or not source.exists():
                raise MoveError("The inbox item is missing, a symlink, or unavailable.")
            resolved = source.resolve()
            if resolved.parent != self.inbox_dir.resolve():
                raise MoveError("Only top-level items inside the inbox can be moved.")
        except OSError as exc:
            raise MoveError(f"Could not inspect inbox item: {exc}") from exc
        return resolved

    def plan_move(self, source: Path | str, destination_dir: Path | str, category: str) -> MovePlan:
        if category not in FOLDER_CATEGORIES:
            raise MoveError(f"Unknown destination category: {category}")
        source_resolved = self._validate_source(Path(source))
        destination_root = Path(destination_dir)
        if not destination_root.is_dir():
            raise MoveError("The destination folder is not available.")
        destination_root = destination_root.resolve()
        if source_resolved.is_dir() and (
            destination_root == source_resolved or destination_root.is_relative_to(source_resolved)
        ):
            raise MoveError("An item cannot be moved into itself.")
        candidate = destination_root / source_resolved.name
        conflict = os.path.lexists(candidate)
        if conflict:
            candidate = _unique_destination(
                destination_root, source_resolved.name, is_directory=source_resolved.is_dir()
            )
        return MovePlan(
            category=category,
            source=source_resolved,
            destination_dir=destination_root,
            destination=candidate,
            conflict_renamed=conflict,
            original_name=source_resolved.name,
            final_name=candidate.name,
        )

    def _validate_plan(self, plan: MovePlan) -> None:
        if plan.category not in FOLDER_CATEGORIES:
            raise MoveError(f"Unknown destination category: {plan.category}")
        self._validate_source(Path(plan.source))
        destination_dir = Path(plan.destination_dir)
        destination = Path(plan.destination)
        if not destination_dir.is_dir():
            raise MoveError("The destination folder is not available.")
        try:
            if destination.parent.resolve() != destination_dir.resolve():
                raise MoveError("The destination must be directly inside the chosen root.")
        except OSError as exc:
            raise MoveError(f"Could not inspect destination: {exc}") from exc
        if not plan.final_name or destination.name != plan.final_name:
            raise MoveError("The destination name does not match the plan.")
        if destination_dir.resolve() == Path(plan.source).parent.resolve():
            raise MoveError("Source and destination are the same folder.")
        if os.path.lexists(destination):
            raise MoveError(
                "The destination already exists; nothing was overwritten. "
                "Choose the destination again."
            )

    def execute_move(self, plan: MovePlan) -> MoveResult:
        self._validate_plan(plan)
        source = Path(plan.source)
        destination = Path(plan.destination)
        started_at = _utc_now()
        active_id = self._begin_active_move("move", plan, "rename", started_at)
        try:
            try:
                file_count, total_bytes = _tree_stats(source)
            except OSError as exc:
                raise MoveError(f"Could not inspect source: {exc}") from exc
            method = "rename"
            try:
                try:
                    os.rename(source, destination)
                except OSError as exc:
                    if not _is_cross_device(exc):
                        raise
                    method = "copy_verify_delete"
                    self._update_active_move(active_id, method=method)
                    status, message, file_count, total_bytes = self._copy_verify_move(plan)
                else:
                    status, message = "completed", None
            except Exception as exc:
                error_message = f"{type(exc).__name__}: {exc}"[:600]
                logger.exception("Safe move failed: %s -> %s", source, destination)
                try:
                    self._record(
                        plan,
                        method,
                        "failed",
                        0,
                        0,
                        error_message,
                        started_at,
                        _utc_now(),
                    )
                except Exception:
                    logger.exception("Could not persist failed move history")
                if isinstance(exc, MoveError):
                    raise
                raise MoveError(error_message) from exc

            record_id: int | None
            try:
                record_id = self._record(
                    plan,
                    method,
                    status,
                    file_count,
                    total_bytes,
                    message,
                    started_at,
                    _utc_now(),
                )
            except Exception:
                logger.exception("Move succeeded but its history could not be saved")
                record_id = None
            logger.info(
                "Inbox move %s: %s -> %s (%s, %s files, %s bytes)",
                status,
                source,
                destination,
                method,
                file_count,
                total_bytes,
            )
            return MoveResult(
                plan=plan,
                method=method,
                status=status,
                file_count=file_count,
                bytes_moved=total_bytes,
                message=message,
                record_id=record_id,
            )
        finally:
            self._end_active_move(active_id)

    def _copy_verify_move(self, plan: MovePlan) -> tuple[str, str | None, int, int]:
        staging = plan.destination_dir / (
            f".{plan.final_name}.media-library-tmp-{uuid.uuid4().hex[:10]}"
        )
        source = Path(plan.source)
        destination = Path(plan.destination)
        source_manifest, file_count, total_bytes = _manifest(source)
        try:
            if source.is_dir():
                shutil.copytree(
                    source,
                    staging,
                    symlinks=True,
                    copy_function=shutil.copy2,
                )
            else:
                shutil.copy2(source, staging)
            staged_manifest, staged_files, staged_bytes = _manifest(staging)
            if (
                staged_manifest != source_manifest
                or staged_files != file_count
                or staged_bytes != total_bytes
            ):
                raise MoveError("Copy verification failed; the source was left untouched.")
            if os.path.lexists(destination):
                raise MoveError(
                    "The destination appeared during the copy; nothing was overwritten."
                )
            os.rename(staging, destination)
        except Exception:
            try:
                _remove_path(staging)
            except Exception:
                logger.exception("Could not clean up staging copy %s", staging)
            raise
        try:
            _remove_path(source)
        except Exception as exc:
            logger.exception("Copied item verified, but source cleanup failed: %s", source)
            message = f"Source cleanup failed: {type(exc).__name__}: {exc}"[:600]
            return "partial", message, file_count, total_bytes
        return "completed", None, file_count, total_bytes

    def _record(
        self,
        plan: MovePlan,
        method: str,
        status: str,
        file_count: int,
        bytes_moved: int,
        message: str | None,
        started_at: str,
        finished_at: str,
    ) -> int:
        with self.database.connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO move_history (
                    source_path, destination_path, original_name, final_name,
                    destination_category, method, conflict_renamed, status,
                    file_count, bytes_moved, message, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(plan.source),
                    str(plan.destination),
                    plan.original_name,
                    plan.final_name,
                    plan.category,
                    method,
                    int(plan.conflict_renamed),
                    status,
                    file_count,
                    bytes_moved,
                    message,
                    started_at,
                    finished_at,
                ),
            )
            connection.commit()
            return int(cast(int, cursor.lastrowid))

    def _record_from_row(self, row) -> MoveRecord:
        return MoveRecord(
            id=int(row["id"]),
            source_path=str(row["source_path"]),
            destination_path=str(row["destination_path"]),
            original_name=str(row["original_name"]),
            final_name=str(row["final_name"]),
            category=str(row["destination_category"]),
            method=str(row["method"]),
            conflict_renamed=bool(row["conflict_renamed"]),
            status=str(row["status"]),
            file_count=int(row["file_count"]),
            bytes_moved=int(row["bytes_moved"]),
            message=row["message"],
            started_at=str(row["started_at"]),
            finished_at=str(row["finished_at"]),
        )

    def get_record(self, record_id: int) -> MoveRecord | None:
        """Return one move-history row, or ``None`` when it does not exist."""
        with self.database.connection() as connection:
            row = connection.execute(
                """
                SELECT id, source_path, destination_path, original_name, final_name,
                       destination_category, method, conflict_renamed, status,
                       file_count, bytes_moved, message, started_at, finished_at
                FROM move_history WHERE id = ?
                """,
                (int(record_id),),
            ).fetchone()
        return self._record_from_row(row) if row is not None else None

    def undo_block_reason(self, record: MoveRecord) -> str | None:
        """Return a stable reason code when ``record`` cannot be undone safely."""
        if record.status != "completed":
            return "status"
        if record.category not in FOLDER_CATEGORIES:
            return "category"
        source = Path(record.source_path)
        destination = Path(record.destination_path)
        try:
            inbox = self.inbox_dir.resolve()
            if source.name != record.original_name or source.parent.resolve() != inbox:
                return "outside_inbox"
            if not os.path.lexists(destination):
                return "destination_missing"
            if os.path.lexists(source):
                return "source_occupied"
            if destination.is_symlink() or destination.is_junction() or not destination.exists():
                return "unsupported"
            if not destination.parent.is_dir():
                return "destination_missing"
        except OSError:
            return "unavailable"
        return None

    def undo_move(self, record_id: int) -> UndoMoveResult:
        """Move a completed inbox move back, verifying every byte afterwards.

        Undo never overwrites: the original inbox path must be free and the
        moved item must still exist at the recorded destination.  A copy-based
        undo stages the copy beside the inbox and removes the destination only
        after the manifest matches.
        """
        record = self.get_record(record_id)
        if record is None:
            raise MoveError("The move history record does not exist.")
        reason = self.undo_block_reason(record)
        if reason is not None:
            raise MoveError(f"This move cannot be undone ({reason}).")
        source = Path(record.destination_path)
        destination = Path(record.source_path)
        started_at = _utc_now()
        try:
            before_manifest, file_count, total_bytes = _manifest(source)
        except (OSError, MoveError) as exc:
            raise MoveError(f"Could not inspect the moved item: {exc}") from exc
        inverse = MovePlan(
            category=record.category,
            source=source,
            destination_dir=destination.parent,
            destination=destination,
            conflict_renamed=False,
            original_name=source.name,
            final_name=destination.name,
        )
        method = "rename"
        active_id = self._begin_active_move("undo", inverse, "rename", started_at)
        try:
            try:
                try:
                    os.rename(source, destination)
                except OSError as exc:
                    if not _is_cross_device(exc):
                        raise
                    method = "copy_verify_delete"
                    self._update_active_move(active_id, method=method)
                    status, message, file_count, total_bytes = self._copy_verify_move(inverse)
                    if status != "completed":
                        raise MoveError(
                            message or "Copy-based undo did not finish cleanly."
                        ) from exc
                after_manifest, after_files, after_bytes = _manifest(destination)
                if (
                    after_manifest != before_manifest
                    or after_files != file_count
                    or after_bytes != total_bytes
                    or os.path.lexists(source)
                ):
                    raise MoveError(
                        "Post-move verification failed; inspect both folders before retrying."
                    )
            except MoveError:
                logger.exception("Undo of move %s failed", record_id)
                raise
            except Exception as exc:
                logger.exception("Undo of move %s failed", record_id)
                raise MoveError(f"Undo failed: {type(exc).__name__}: {exc}") from exc
            logger.info(
                "Inbox move undone: %s -> %s (%s, %s files, %s bytes, started %s)",
                source,
                destination,
                method,
                file_count,
                total_bytes,
                started_at,
            )
            return UndoMoveResult(
                record_id=record.id,
                restored_path=destination,
                moved_from=source,
                method=method,
                file_count=file_count,
                bytes_moved=total_bytes,
            )
        finally:
            self._end_active_move(active_id)

    def recent_history(self, limit: int = 100) -> list[MoveRecord]:
        safe_limit = max(1, min(int(limit), 500))
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT id, source_path, destination_path, original_name, final_name,
                       destination_category, method, conflict_renamed, status,
                       file_count, bytes_moved, message, started_at, finished_at
                FROM move_history
                ORDER BY finished_at DESC, id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [self._record_from_row(row) for row in rows]
