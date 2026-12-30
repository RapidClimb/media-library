"""Declarative manifest of persistent user data kept under ``<home>/data``.

Every persistent asset stored under the data directory is described exactly
once here: whether it is a real user asset, how a full backup package treats
it, how it is restored, how sensitive it is, and which service owns/cleans it.
Backup, restore, diagnostics and self-check derive their path lists and
validation rules from this manifest instead of hard-coding file names in
several modules.

Maintenance rule: when a new persistent file or directory is added under
``data/``, add one :class:`UserDataSpec` entry below (and update its owning
service); the manifest coverage test fails until it is declared.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from .database import MIGRATIONS

if TYPE_CHECKING:
    from .paths import AppPaths


class UserDataKind(StrEnum):
    """Filesystem shape of a persistent asset."""

    FILE = "file"
    DIRECTORY = "directory"


class BackupInclusion(StrEnum):
    """How a full backup package handles an asset once its version is active."""

    FILE = "file"
    DIRECTORY = "directory"
    EXCLUDED = "excluded"


class RestorePolicy(StrEnum):
    """How a full restore replaces an existing asset on the target home."""

    REPLACE_FILE = "replace-file"
    REPLACE_DIRECTORY = "replace-directory"
    IGNORE = "ignore"


class Sensitivity(StrEnum):
    """Diagnostics/redaction class of an asset."""

    NORMAL = "normal"
    REDACTED = "redacted"
    SECRET = "secret"


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(str(exc)) from exc


def validate_json_object(path: Path) -> None:
    """Validate that *path* is a UTF-8 JSON object; raise ``ValueError`` otherwise."""
    if not isinstance(_read_json(path), dict):
        raise ValueError("must contain a JSON object")


def validate_playback_volumes(path: Path) -> None:
    """Validate the playback volume store layout; raise ``ValueError`` otherwise."""
    payload = _read_json(path)
    version = payload.get("version") if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or isinstance(version, bool)
        or not isinstance(version, int)
        or version != 1
        or not isinstance(payload.get("volumes"), dict)
    ):
        raise ValueError("has an unexpected layout")


REQUIRED_DATABASE_TABLES = frozenset(
    {
        "schema_migrations",
        "library_roots",
        "library_items",
        "tags",
        "bookmarks",
    }
)


def validate_sqlite_database(path: Path) -> None:
    """Validate a Media Library SQLite database; raise ``ValueError`` otherwise."""
    try:
        connection = sqlite3.connect(str(path))
    except sqlite3.Error as exc:
        raise ValueError(f"Not a readable SQLite database: {exc}") from exc
    try:
        check = connection.execute("PRAGMA integrity_check").fetchone()
        if check is None or check[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not REQUIRED_DATABASE_TABLES <= tables:
            raise ValueError("This file is not a Media Library database")
        row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        version = int(row[0]) if row and row[0] is not None else 0
        latest = max(migration.version for migration in MIGRATIONS)
        if version > latest:
            raise ValueError(f"Backup schema v{version} is newer than supported v{latest}")
    except sqlite3.Error as exc:
        raise ValueError(f"Not a readable SQLite database: {exc}") from exc
    finally:
        connection.close()


@dataclass(frozen=True, slots=True)
class UserDataSpec:
    """One persistent asset under ``<home>/data``.

    ``relative_path`` is relative to the data directory and uses forward
    slashes (for example ``library.db`` or ``covers``).
    """

    id: str
    relative_path: str
    kind: UserDataKind
    is_user_asset: bool
    backup_inclusion: BackupInclusion
    restore_policy: RestorePolicy
    optional: bool
    sensitivity: Sensitivity
    cleanup_owner: str
    validator: Callable[[Path], None] | None = None
    min_backup_version: int = 1
    sidecars: tuple[str, ...] = ()

    def path_for(self, paths: AppPaths) -> Path:
        """Resolve this asset inside *paths*."""
        return paths.data_dir / self.relative_path

    def matches(self, relative_path: str) -> bool:
        """Return whether *relative_path* (relative to data dir) belongs to this asset."""
        normalized = relative_path.replace("\\", "/").strip("/")
        if normalized == self.relative_path:
            return True
        if self.kind is UserDataKind.DIRECTORY:
            return normalized.startswith(f"{self.relative_path}/")
        return any(normalized == f"{self.relative_path}{suffix}" for suffix in self.sidecars)


def validate_user_data_specs(
    specs: Iterable[UserDataSpec] | None = None,
) -> tuple[UserDataSpec, ...]:
    """Validate ids, safe relative paths and kind/policy consistency."""
    ordered = tuple(USER_DATA_SPECS if specs is None else specs)
    if not ordered:
        raise ValueError("user data manifest is empty")
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    for spec in ordered:
        if not spec.id or spec.id in seen_ids:
            raise ValueError(f"duplicate or empty user data spec id: {spec.id!r}")
        seen_ids.add(spec.id)
        relative = spec.relative_path
        parts = relative.split("/")
        if (
            not relative
            or "\\" in relative
            or ":" in relative
            or relative.startswith("/")
            or any(part in ("", ".", "..") for part in parts)
        ):
            raise ValueError(f"unsafe user data path for {spec.id!r}: {relative!r}")
        if relative in seen_paths:
            raise ValueError(f"duplicate user data path: {relative!r}")
        seen_paths.add(relative)
        if spec.kind is UserDataKind.FILE and spec.backup_inclusion is BackupInclusion.DIRECTORY:
            raise ValueError(f"{spec.id!r}: a file asset cannot use directory backup inclusion")
        if spec.kind is UserDataKind.DIRECTORY and spec.backup_inclusion is BackupInclusion.FILE:
            raise ValueError(f"{spec.id!r}: a directory asset cannot use file backup inclusion")
        if spec.min_backup_version < 1:
            raise ValueError(f"{spec.id!r}: min_backup_version must be >= 1")
        if not spec.cleanup_owner:
            raise ValueError(f"{spec.id!r}: cleanup_owner is required")
    return ordered


USER_DATA_SPECS: tuple[UserDataSpec, ...] = (
    UserDataSpec(
        id="library",
        relative_path="library.db",
        kind=UserDataKind.FILE,
        is_user_asset=True,
        backup_inclusion=BackupInclusion.FILE,
        restore_policy=RestorePolicy.REPLACE_FILE,
        optional=False,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="database",
        validator=validate_sqlite_database,
        sidecars=("-wal", "-shm", "-journal"),
    ),
    UserDataSpec(
        id="settings",
        relative_path="config.json",
        kind=UserDataKind.FILE,
        is_user_asset=True,
        backup_inclusion=BackupInclusion.FILE,
        restore_policy=RestorePolicy.REPLACE_FILE,
        optional=True,
        sensitivity=Sensitivity.REDACTED,
        cleanup_owner="settings",
        validator=validate_json_object,
    ),
    UserDataSpec(
        id="playback-volumes",
        relative_path="playback_volumes.json",
        kind=UserDataKind.FILE,
        is_user_asset=True,
        backup_inclusion=BackupInclusion.FILE,
        restore_policy=RestorePolicy.REPLACE_FILE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="playback-volumes",
        validator=validate_playback_volumes,
    ),
    UserDataSpec(
        id="covers",
        relative_path="covers",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=True,
        backup_inclusion=BackupInclusion.DIRECTORY,
        restore_policy=RestorePolicy.REPLACE_DIRECTORY,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="metadata-covers",
    ),
    UserDataSpec(
        id="bookmark-icons",
        relative_path="bookmark_icons",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=True,
        backup_inclusion=BackupInclusion.DIRECTORY,
        restore_policy=RestorePolicy.REPLACE_DIRECTORY,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="bookmarks",
        min_backup_version=2,
    ),
    UserDataSpec(
        id="ui-state",
        relative_path="ui_state.json",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="ui-state",
        validator=validate_json_object,
    ),
    UserDataSpec(
        id="activity",
        relative_path="activity.json",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="activity",
        validator=validate_json_object,
    ),
    UserDataSpec(
        id="onboarding",
        relative_path="onboarding.json",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="onboarding",
        validator=validate_json_object,
    ),
    UserDataSpec(
        id="pending-tasks",
        relative_path="pending_tasks.json",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="tasks",
        validator=validate_json_object,
    ),
    UserDataSpec(
        id="self-check",
        relative_path="self-check.json",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="selfcheck",
        validator=validate_json_object,
    ),
    UserDataSpec(
        id="logs",
        relative_path="logs",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.REDACTED,
        cleanup_owner="logging",
    ),
    UserDataSpec(
        id="thumbs",
        relative_path="thumbs",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="thumbnails",
    ),
    UserDataSpec(
        id="screenshots",
        relative_path="screenshots",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="playback-screenshots",
    ),
    UserDataSpec(
        id="backups",
        relative_path="backups",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.REDACTED,
        cleanup_owner="backup-service",
    ),
    UserDataSpec(
        id="exports",
        relative_path="exports",
        kind=UserDataKind.DIRECTORY,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.REDACTED,
        cleanup_owner="backup-service",
    ),
    UserDataSpec(
        id="restore-lock",
        relative_path=".restore.lock",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="backup-service",
    ),
    UserDataSpec(
        id="instance-lock",
        relative_path=".instance.lock",
        kind=UserDataKind.FILE,
        is_user_asset=False,
        backup_inclusion=BackupInclusion.EXCLUDED,
        restore_policy=RestorePolicy.IGNORE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="application",
    ),
)

validate_user_data_specs(USER_DATA_SPECS)


def resolve_user_data_specs(
    specs: Iterable[UserDataSpec] | None = None,
) -> tuple[UserDataSpec, ...]:
    """Return a validated tuple, defaulting to the production manifest."""
    return validate_user_data_specs(specs)


def user_data_spec(spec_id: str, specs: Iterable[UserDataSpec] | None = None) -> UserDataSpec:
    """Return one spec by id; raise ``KeyError`` when it is unknown."""
    for spec in resolve_user_data_specs(specs):
        if spec.id == spec_id:
            return spec
    raise KeyError(spec_id)


def full_backup_specs(
    backup_version: int, specs: Iterable[UserDataSpec] | None = None
) -> tuple[UserDataSpec, ...]:
    """Return specs included in a full backup package of *backup_version*."""
    return tuple(
        spec
        for spec in resolve_user_data_specs(specs)
        if spec.backup_inclusion is not BackupInclusion.EXCLUDED
        and spec.min_backup_version <= backup_version
    )
