"""F-01: failed full restores roll back every touched resource atomically."""

from __future__ import annotations

import dataclasses
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from media_library.app import bootstrap
from media_library.backup import FULL_BACKUP_VERSION, BackupError, BackupService
from media_library.user_data import BackupInclusion, full_backup_specs, user_data_spec


def _write(path: Path, data: bytes | str = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def _dir_bytes(directory: Path) -> dict[str, bytes]:
    if not directory.is_dir():
        return {}
    return {
        entry.name: entry.read_bytes()
        for entry in sorted(directory.iterdir())
        if entry.is_file() and not entry.name.startswith(".")
    }


def _world(
    tmp_path: Path,
    name: str,
    *,
    folder: str,
    language: str,
    theme: str,
    volume: int,
    cover_name: str,
    cover_bytes: bytes,
    icon_name: str,
    icon_bytes: bytes,
) -> Any:
    home = tmp_path / name
    media = home / "游戏" / folder / "Game.exe"
    _write(media, b"game")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    context.settings_store.save(
        dataclasses.replace(context.settings_store.load(), language=language, theme=theme)
    )
    context.playback_volumes.set(media, volume)
    _write(context.paths.covers_dir / cover_name, cover_bytes)
    icons_dir = user_data_spec("bookmark-icons").path_for(context.paths)
    if icon_name:
        _write(icons_dir / icon_name, icon_bytes)
        context.bookmarks.create_bookmark(
            f"https://example.com/{icon_name}", f"site-{icon_name}", icon_filename=icon_name
        )
    return context


def _snapshot(context: Any) -> dict[str, Any]:
    with closing(context.database.connect()) as connection:
        items = [
            tuple(row)
            for row in connection.execute(
                "SELECT id, name, category, relative_path FROM library_items ORDER BY id"
            )
        ]
        roots = [
            tuple(row)
            for row in connection.execute(
                "SELECT id, category, relative_path FROM library_roots ORDER BY id"
            )
        ]
    volumes_path = context.paths.playback_volumes_path
    return {
        "items": items,
        "roots": roots,
        "settings": dataclasses.asdict(context.settings_store.load()),
        "config": context.paths.settings_path.read_bytes(),
        "volumes": volumes_path.read_bytes() if volumes_path.is_file() else None,
        "covers": _dir_bytes(context.paths.covers_dir),
        "icons": _dir_bytes(user_data_spec("bookmark-icons").path_for(context.paths)),
    }


def _package_from_source(tmp_path: Path) -> tuple[Any, Path]:
    source = _world(
        tmp_path,
        "restore-source",
        folder="新作品",
        language="en",
        theme="dark",
        volume=55,
        cover_name="new-cover.png",
        cover_bytes=b"new-cover",
        icon_name="new-icon.png",
        icon_bytes=b"new-icon",
    )
    return source, source.backup_service.backup_full()


def _fault_target(tmp_path: Path, name: str = "restore-target") -> tuple[Any, Path]:
    _source, package = _package_from_source(tmp_path)
    target = _world(
        tmp_path,
        name,
        folder="旧作品",
        language="zh_CN",
        theme="default",
        volume=12,
        cover_name="old-cover.png",
        cover_bytes=b"old-cover",
        icon_name="old-icon.png",
        icon_bytes=b"old-icon",
    )
    return target, package


def _fail_copy_for(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    error: Exception | None = None,
) -> None:
    real_copy = BackupService._copy_atomic

    def fail_copy(self: Any, source_file: Path, destination_file: Path) -> None:
        if Path(destination_file).name == name:
            raise error if error is not None else OSError(f"simulated write failure for {name}")
        return real_copy(source_file, destination_file)

    monkeypatch.setattr(BackupService, "_copy_atomic", fail_copy)


def _assert_rolled_back(target: Any, before: dict[str, Any], error: Exception) -> Path:
    assert _snapshot(target) == before
    backups = sorted(target.backup_service.backups_dir.glob("full-pre-restore-*.mlfull.zip"))
    assert len(backups) == 1
    safety = backups[0]
    assert safety.is_file()
    message = str(error)
    assert str(safety) in message
    assert "rolled back" in message.lower()
    operations = target.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "failed" and operations[0].retryable is True
    resources = [
        item.resource for item in target.backup_service.journal.resources(operations[0].id)
    ]
    assert "database" in resources
    assert "rollback" in resources
    manifest = target.backup_service._extract_full_package(
        safety, target.paths.home / "safety-verify"
    )
    assert manifest["version"] == 2
    with zipfile.ZipFile(safety) as archive:
        stored = json.loads(archive.read("manifest.json"))
    assert stored["format"] == "media-library-full-backup"
    return safety


def test_full_restore_rolls_back_when_config_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path)
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "config.json")
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    _assert_rolled_back(target, before, excinfo.value)


def test_full_restore_rolls_back_when_playback_volumes_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path, "volumes-target")
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "playback_volumes.json")
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    _assert_rolled_back(target, before, excinfo.value)


def test_full_restore_rolls_back_after_old_covers_and_icons_were_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path, "icons-target")
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "new-icon.png")
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    _assert_rolled_back(target, before, excinfo.value)
    assert (target.paths.covers_dir / "old-cover.png").read_bytes() == b"old-cover"
    assert "new-cover.png" not in _dir_bytes(target.paths.covers_dir)
    icons = _dir_bytes(user_data_spec("bookmark-icons").path_for(target.paths))
    assert icons == {"old-icon.png": b"old-icon"}


def test_full_restore_rolls_back_when_cover_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path, "covers-target")
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "new-cover.png")
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    _assert_rolled_back(target, before, excinfo.value)


@pytest.mark.parametrize(
    "error",
    [
        PermissionError("simulated read-only target"),
        OSError("simulated disk full"),
    ],
)
def test_full_restore_rolls_back_on_permission_and_disk_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    target, package = _fault_target(tmp_path, f"error-{type(error).__name__}")
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "config.json", error)
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    _assert_rolled_back(target, before, excinfo.value)


def test_full_restore_rollback_database_failure_sets_needs_attention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path, "rollback-db-target")
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "config.json")

    def fail_rollback_db(self: Any, snapshot: Path) -> None:
        raise OSError("simulated rollback database failure")

    monkeypatch.setattr(BackupService, "_restore_database_old", fail_rollback_db)
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    assert excinfo.value.code == "restore_rollback_failed"
    message = str(excinfo.value)
    backups = sorted(target.backup_service.backups_dir.glob("full-pre-restore-*.mlfull.zip"))
    assert len(backups) == 1
    safety = backups[0]
    assert safety.is_file()
    assert str(safety) in message
    assert "manual recovery" in message.lower()
    operations = target.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "needs_attention"
    assert operations[0].retryable is False
    assert (
        str(safety.name) in (operations[0].last_error or "")
        or "manual recovery" in (operations[0].last_error or "").lower()
    )
    # The failed rollback must not be reported as restored; current DB is the
    # partially applied restore and requires the safety backup to recover.
    assert _snapshot(target)["items"] != before["items"]
    manifest = target.backup_service._extract_full_package(
        safety, target.paths.home / "safety-verify-failed"
    )
    assert manifest["version"] == 2


def test_full_restore_rollback_verification_failure_sets_needs_attention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path, "rollback-verify-target")
    _fail_copy_for(monkeypatch, "config.json")
    real_rollback_copy = BackupService._rollback_copy_file

    def corrupt_rollback(self: Any, source_file: Path, destination_file: Path) -> None:
        destination = Path(destination_file)
        if destination.name == "config.json":
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b'{"corrupted": true}')
            return
        return real_rollback_copy(source_file, destination_file)

    monkeypatch.setattr(BackupService, "_rollback_copy_file", corrupt_rollback)
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    message = str(excinfo.value)
    backups = sorted(target.backup_service.backups_dir.glob("full-pre-restore-*.mlfull.zip"))
    assert len(backups) == 1
    safety = backups[0]
    assert str(safety) in message
    assert "manual recovery" in message.lower()
    operations = target.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "needs_attention"
    assert target.paths.settings_path.read_bytes() == b'{"corrupted": true}'


def test_rollback_snapshots_use_persistent_store_and_clean_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path)
    snapshots: list[Path] = []
    real_capture = inspect.getattr_static(BackupService, "_capture_restore_rollback")

    def capture_spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        state = real_capture(self, *args, **kwargs)
        snapshots.append(Path(state.database_snapshot))
        return state

    monkeypatch.setattr(BackupService, "_capture_restore_rollback", capture_spy)
    persistent_root = (target.backup_service.backups_dir / "restore-rollback").resolve()

    target.backup_service.restore_full_backup(package)
    assert snapshots, "expected a rollback snapshot to be captured"
    first_snapshot = snapshots[-1].resolve()
    assert first_snapshot.is_relative_to(persistent_root)
    assert not first_snapshot.name.startswith(".")
    assert "ml-full-restore-" not in " ".join(first_snapshot.relative_to(persistent_root).parts)
    assert "rollback" not in first_snapshot.relative_to(persistent_root).parts[:-1]
    assert not persistent_root.exists() or not list(persistent_root.iterdir())

    rollback_target, _unused = _fault_target(tmp_path, "persistent-rollback-target")
    before = _snapshot(rollback_target)
    _fail_copy_for(monkeypatch, "config.json")
    snapshots.clear()
    with pytest.raises(BackupError):
        rollback_target.backup_service.restore_full_backup(package)
    assert snapshots
    rolled_snapshot = snapshots[-1].resolve()
    assert rolled_snapshot.is_relative_to(
        (rollback_target.backup_service.backups_dir / "restore-rollback").resolve()
    )
    assert first_snapshot.parent.name.startswith("rollback-")
    rollback_persistent = rollback_target.backup_service.backups_dir / "restore-rollback"
    assert not rollback_persistent.exists() or not list(rollback_persistent.iterdir())
    assert _snapshot(rollback_target) == before


def test_rolled_back_restore_survives_marker_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path)
    before = _snapshot(target)
    _fail_copy_for(monkeypatch, "config.json")
    real_clear = inspect.getattr_static(BackupService, "_clear_restore_marker")
    monkeypatch.setattr(BackupService, "_clear_restore_marker", lambda self: False)
    marker = target.backup_service.active_restore_marker_path
    store = target.backup_service.restore_rollback_dir
    try:
        with pytest.raises(BackupError):
            target.backup_service.restore_full_backup(package)
        assert json.loads(marker.read_text(encoding="utf-8"))["status"] == "rolled-back"
        assert store.is_dir() and any(store.iterdir())
    finally:
        monkeypatch.setattr(BackupService, "_clear_restore_marker", real_clear)

    restarted = bootstrap(target.paths.home, console_log=False)
    assert _snapshot(restarted) == before
    assert not marker.exists()
    assert not store.exists() or not any(store.iterdir())
    operations = restarted.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "failed" and operations[0].retryable is True


@pytest.mark.parametrize("tamper", ["update", "delete"])
def test_rollback_database_verification_detects_logical_row_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str
) -> None:
    target, package = _fault_target(tmp_path)
    before = _snapshot(target)
    assert before["items"], "expected pre-restore library items"
    _fail_copy_for(monkeypatch, "config.json")
    real_restore_db = inspect.getattr_static(BackupService, "_restore_database_old")

    def restore_then_tamper(self: Any, snapshot: Path) -> None:
        real_restore_db(self, snapshot)
        connection = self.database.connect()
        try:
            if tamper == "update":
                connection.execute(
                    "UPDATE library_items SET name = name || '-tampered' "
                    "WHERE rowid = (SELECT min(rowid) FROM library_items)"
                )
            else:
                connection.execute(
                    "DELETE FROM library_items WHERE rowid = (SELECT min(rowid) FROM library_items)"
                )
            connection.commit()
        finally:
            connection.close()

    monkeypatch.setattr(BackupService, "_restore_database_old", restore_then_tamper)
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_full_backup(package)
    assert (
        "rollback failed" in str(excinfo.value).lower()
        or "manual recovery" in str(excinfo.value).lower()
    )
    operations = target.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "needs_attention"
    assert _snapshot(target)["items"] != before["items"]


_CRASH_RESTORE_SCRIPT = """
import os
import sys
from pathlib import Path

from media_library.app import bootstrap
from media_library.backup import BackupService

home, package, mode = sys.argv[1], sys.argv[2], sys.argv[3]
context = bootstrap(home, console_log=False)
marker = context.backup_service.backups_dir / "active-restore.json"

if mode == "before_apply":
    real_apply = BackupService._apply_full_restore

    def wrapped_apply(self, *args, **kwargs):
        os._exit(7)

    BackupService._apply_full_restore = wrapped_apply
else:
    real_copy = BackupService._copy_atomic

    def crash_copy(source, destination):
        if Path(destination).name == mode:
            os._exit(7)
        return real_copy(source, destination)

    BackupService._copy_atomic = staticmethod(crash_copy)

context.backup_service.restore_full_backup(Path(package))
os._exit(99)
"""


def _run_crash_restore(home: Path, package: Path, mode: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["MEDIA_LIBRARY_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-c", _CRASH_RESTORE_SCRIPT, str(home), str(package), mode],
        env=env,
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("crash_point", ["config.json", "before_apply"])
def test_full_restore_process_kill_recovers_on_next_startup(
    tmp_path: Path, crash_point: str
) -> None:
    target, package = _fault_target(tmp_path)
    before = _snapshot(target)
    home = target.paths.home

    completed = _run_crash_restore(home, package, crash_point)
    assert completed.returncode == 7, completed.stderr + completed.stdout

    marker_path = target.backup_service.backups_dir / "active-restore.json"
    persistent_store = target.backup_service.backups_dir / "restore-rollback"
    assert marker_path.is_file(), "crash marker must survive a hard kill"
    assert persistent_store.is_dir() and list(persistent_store.iterdir()), (
        "persistent rollback snapshots must survive a hard kill"
    )

    restarted = bootstrap(home, console_log=False)
    assert _snapshot(restarted) == before
    assert not marker_path.exists()
    assert not persistent_store.exists() or not list(persistent_store.iterdir())
    ops = restarted.backup_service.journal.list_operations(kind="full-restore")
    assert len(ops) == 1
    assert ops[0].state == "failed" and ops[0].retryable is True
    last_error = (ops[0].last_error or "").lower()
    assert "rolled back" in last_error or "interrupted" in last_error


def test_startup_recovery_refuses_mixed_data_if_auto_rollback_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path)
    home = target.paths.home
    completed = _run_crash_restore(home, package, "config.json")
    assert completed.returncode == 7, completed.stderr + completed.stdout

    attempts = 0

    def fail_db(self: Any, snapshot: Path) -> None:
        nonlocal attempts
        attempts += 1
        raise OSError("injected startup rollback failure")

    monkeypatch.setattr(BackupService, "_restore_database_old", fail_db)
    with pytest.raises(BackupError) as excinfo:
        bootstrap(home, console_log=False)
    assert attempts == 1
    assert "safety" in str(excinfo.value).lower() or "manual recovery" in str(excinfo.value).lower()

    with pytest.raises(BackupError):
        bootstrap(home, console_log=False)
    assert attempts == 1, "a failed startup rollback must not be retried blindly on every launch"


def _database_pair(tmp_path: Path) -> tuple[Any, Path]:
    source = _world(
        tmp_path,
        "db-restore-source",
        folder="源作品",
        language="en",
        theme="dark",
        volume=40,
        cover_name="src-cover.png",
        cover_bytes=b"src-cover",
        icon_name="src-icon.png",
        icon_bytes=b"src-icon",
    )
    source_db = source.backup_service.backup_database(tmp_path / "source-library.db")
    target = _world(
        tmp_path,
        "db-restore-target",
        folder="目标作品",
        language="ja",
        theme="dark",
        volume=80,
        cover_name="dst-cover.png",
        cover_bytes=b"dst-cover",
        icon_name="dst-icon.png",
        icon_bytes=b"dst-icon",
    )
    return target, source_db


def test_restore_database_records_journal_and_cleans_up(tmp_path: Path) -> None:
    target, source_db = _database_pair(tmp_path)
    before_items = _snapshot(target)["items"]

    result = target.backup_service.restore_database(source_db)

    assert result.restored_from == source_db
    assert _snapshot(target)["items"] != before_items
    ops = target.backup_service.journal.list_operations(kind="database-restore")
    assert len(ops) == 1
    assert ops[0].state == "done"
    assert ops[0].payload.get("source_name") == source_db.name
    assert not target.backup_service.active_restore_marker_path.exists()
    store = target.backup_service.restore_rollback_dir
    assert not store.exists() or not list(store.iterdir())


def test_restore_database_apply_failure_rolls_back_and_marks_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, source_db = _database_pair(tmp_path)
    before_items = _snapshot(target)["items"]
    live_db = target.paths.database_path.resolve()

    failed_once = False

    def fail_on_live_migrations(connection: Any, migrations: Any) -> Any:
        nonlocal failed_once
        db_name = connection.execute("PRAGMA database_list").fetchone()[2]
        if not failed_once and db_name and Path(db_name).resolve() == live_db:
            failed_once = True
            raise RuntimeError("injected failure after live database overwrite")
        return None

    monkeypatch.setattr("media_library.backup.apply_migrations", fail_on_live_migrations)
    with pytest.raises(BackupError) as excinfo:
        target.backup_service.restore_database(source_db)

    assert "safety" in str(excinfo.value).lower()
    assert _snapshot(target)["items"] == before_items
    ops = target.backup_service.journal.list_operations(kind="database-restore")
    assert len(ops) == 1
    assert ops[0].state == "failed" and ops[0].retryable is True
    assert not target.backup_service.active_restore_marker_path.exists()


_CRASH_DB_RESTORE_SCRIPT = """
import os
import sqlite3
import sys
from pathlib import Path

from media_library import backup as backup_module
from media_library.app import bootstrap

home, source_db = sys.argv[1], sys.argv[2]
context = bootstrap(home, console_log=False)
live_db = context.paths.database_path.resolve()
real_migrations = backup_module.apply_migrations


def crashing_migrations(connection, migrations):
    result = real_migrations(connection, migrations)
    row = connection.execute("PRAGMA database_list").fetchone()
    if row and row[2] and Path(row[2]).resolve() == live_db:
        os._exit(7)
    return result


backup_module.apply_migrations = crashing_migrations
context.backup_service.restore_database(Path(source_db))
os._exit(99)
"""


def test_database_restore_process_kill_recovers_on_next_startup(tmp_path: Path) -> None:
    target, source_db = _database_pair(tmp_path)
    before_items = _snapshot(target)["items"]
    home = target.paths.home

    env = dict(os.environ)
    env["MEDIA_LIBRARY_HOME"] = str(home)
    completed = subprocess.run(
        [sys.executable, "-c", _CRASH_DB_RESTORE_SCRIPT, str(home), str(source_db)],
        env=env,
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 7, completed.stderr + completed.stdout

    marker_path = target.backup_service.active_restore_marker_path
    assert marker_path.is_file(), "database restore crash marker must survive hard kill"

    restarted = bootstrap(home, console_log=False)
    assert _snapshot(restarted)["items"] == before_items
    assert not marker_path.exists()
    ops = restarted.backup_service.journal.list_operations(kind="database-restore")
    assert len(ops) == 1
    assert ops[0].state == "failed" and ops[0].retryable is True


def test_restore_rollback_paths_fit_windows_max_path(tmp_path: Path) -> None:
    import threading

    probe, source_db = _database_pair(tmp_path / "seed")
    store_str = str(probe.backup_service.restore_rollback_dir)
    # Pre-fix budget: "\rollback-" (10) + 32 hex + "\" (1) + "." (1) + manifest (22)
    # + "." + pid + "." + thread ident + ".tmp" (4).
    suffix_len = (
        1
        + 9
        + 32
        + 1
        + 1
        + 22
        + 1
        + len(str(os.getpid()))
        + 1
        + len(str(threading.get_ident()))
        + 4
    )
    pad = max(0, 268 - (len(store_str) + suffix_len))
    deep_base = tmp_path / ("x" * pad) if pad else tmp_path
    target, _unused = _database_pair(deep_base)
    rollback_store = target.backup_service.restore_rollback_dir
    expected_manifest_tmp = len(str(rollback_store)) + suffix_len
    # Deep pytest temp roots already sit in the pre-fix collision zone; shorter
    # roots are padded up to it so the restore always runs near Windows MAX_PATH.
    if pad:
        assert 262 <= expected_manifest_tmp <= 272, expected_manifest_tmp
    else:
        assert expected_manifest_tmp >= 262, expected_manifest_tmp

    result = target.backup_service.restore_database(source_db)
    assert result.restored_from == source_db.resolve()
    assert result.safety_backup.is_file()


def _write_recovery_marker(service: BackupService, rollback_root: Path, **overrides: Any) -> Path:
    marker_path = service.active_restore_marker_path
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "version": 1,
        "kind": "full-restore",
        "operation_key": "full-restore:unit",
        "rollback_root": str(rollback_root.resolve()),
        "safety_backup": str((service.backups_dir / "safety.mlfull.zip").resolve()),
        "status": "ready",
    }
    payload.update(overrides)
    marker_path.write_text(json.dumps(payload), encoding="utf-8")
    return marker_path


def _valid_manifest_payload() -> dict[str, Any]:
    file_spec = next(
        spec
        for spec in full_backup_specs(FULL_BACKUP_VERSION)
        if spec.id != "library" and spec.backup_inclusion is BackupInclusion.FILE
    )
    dir_spec = next(
        spec
        for spec in full_backup_specs(FULL_BACKUP_VERSION)
        if spec.backup_inclusion is BackupInclusion.DIRECTORY
    )
    return {
        "version": 1,
        "backup_format_version": FULL_BACKUP_VERSION,
        "resources": {
            file_spec.id: {
                "type": "file",
                "relative_path": file_spec.relative_path,
                "existed": True,
                "sha256": "a" * 64,
                "size": 4,
            },
            dir_spec.id: {
                "type": "directory",
                "relative_path": dir_spec.relative_path,
                "existed": True,
                "files": {"cover.png": ["b" * 64, 12]},
            },
        },
    }


def _make_rollback_skeleton(service: BackupService, name: str = "rollback-manual") -> Path:
    root = service.restore_rollback_dir / name
    _write(root / "library.db", b"stub-db")
    (root / "state.json").write_text(json.dumps(_valid_manifest_payload()), encoding="utf-8")
    return root


def _recover_target(tmp_path: Path, name: str) -> Any:
    return _world(
        tmp_path,
        name,
        folder="旧作品",
        language="zh_CN",
        theme="default",
        volume=12,
        cover_name="old-cover.png",
        cover_bytes=b"old-cover",
        icon_name="old-icon.png",
        icon_bytes=b"old-icon",
    )


def test_recover_cleans_orphans_and_rejects_bad_markers(tmp_path: Path) -> None:
    target = _recover_target(tmp_path, "recover-markers")
    service = target.backup_service
    store = service.restore_rollback_dir
    orphan = store / "rollback-orphan"
    _write(orphan / "leftover.bin")
    keep = store / "user-notes"
    keep.mkdir(parents=True)

    assert service.recover_interrupted_restore() is False
    assert not orphan.exists()
    assert keep.is_dir()

    bad_payloads: list[Any] = [
        "{not-json",
        {"version": 2},
        {"version": 1, "kind": "bad-kind"},
        {
            "version": 1,
            "kind": "full-restore",
            "operation_key": "",
            "safety_backup": "x",
            "rollback_root": "y",
        },
        {
            "version": 1,
            "kind": "full-restore",
            "operation_key": "k",
            "safety_backup": "x",
            "rollback_root": "y",
            "status": "rollback-failed",
        },
    ]
    for idx, payload in enumerate(bad_payloads):
        marker = service.active_restore_marker_path
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(
            payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8"
        )
        with pytest.raises(BackupError):
            service.recover_interrupted_restore()
        assert marker.is_file(), f"case {idx} marker must remain for diagnosis"
        marker.unlink()


def test_recover_rejects_outside_store_root_and_rollback_failed_reentry(tmp_path: Path) -> None:
    target = _recover_target(tmp_path, "recover-outside")
    service = target.backup_service
    outside = tmp_path / "outside-rollback"
    _write(outside / "library.db", b"stub")
    marker = _write_recovery_marker(service, outside)
    with pytest.raises(BackupError, match="outside"):
        service.recover_interrupted_restore()
    marked = json.loads(marker.read_text(encoding="utf-8"))
    assert marked["status"] == "rollback-failed"
    with pytest.raises(BackupError, match="already failed"):
        service.recover_interrupted_restore()


@pytest.mark.parametrize(
    "mutation",
    [
        "bad_json",
        "bad_version",
        "bool_format_version",
        "resources_not_dict",
        "missing_db",
        "unknown_spec",
        "wrong_relative_path",
        "existed_not_bool",
        "missing_sha",
        "file_type_mismatch",
        "dir_files_not_dict",
        "bad_dir_entry_name",
        "bad_dir_entry_value",
        "bad_dir_size_bool",
    ],
)
def test_recover_rejects_malformed_rollback_manifests(tmp_path: Path, mutation: str) -> None:
    target = _recover_target(tmp_path, f"recover-manifest-{mutation}")
    service = target.backup_service
    root = _make_rollback_skeleton(service)
    payload = _valid_manifest_payload()

    if mutation == "bad_json":
        (root / "state.json").write_text("{broken", encoding="utf-8")
    else:
        entries = list(payload["resources"].values())
        first_file = next(e for e in entries if e["type"] == "file")
        first_dir = next(e for e in entries if e["type"] == "directory")
        if mutation == "bad_version":
            payload["version"] = 99
        elif mutation == "bool_format_version":
            payload["backup_format_version"] = True
        elif mutation == "resources_not_dict":
            payload["resources"] = []
        elif mutation == "missing_db":
            (root / "library.db").unlink()
        elif mutation == "unknown_spec":
            payload["resources"]["not-a-real-spec"] = dict(first_file)
        elif mutation == "wrong_relative_path":
            first_file["relative_path"] = "other.json"
        elif mutation == "existed_not_bool":
            first_file["existed"] = "yes"
        elif mutation == "missing_sha":
            first_file["sha256"] = ""
        elif mutation == "file_type_mismatch":
            first_file["type"] = "directory"
            first_file["files"] = {}
        elif mutation == "dir_files_not_dict":
            first_dir["files"] = []
        elif mutation == "bad_dir_entry_name":
            first_dir["files"] = {"../escape.png": ["c" * 64, 3]}
        elif mutation == "bad_dir_entry_value":
            first_dir["files"] = {"ok.png": ["not-a-list"]}
        elif mutation == "bad_dir_size_bool":
            first_dir["files"] = {"ok.png": ["c" * 64, True]}
        (root / "state.json").write_text(json.dumps(payload), encoding="utf-8")

    marker = _write_recovery_marker(service, root)
    with pytest.raises(BackupError):
        service.recover_interrupted_restore()
    marked = json.loads(marker.read_text(encoding="utf-8"))
    assert marked["status"] == "rollback-failed"


_CRASH_DONE_RESTORE_SCRIPT = """
import os
import sys
from pathlib import Path

from media_library.app import bootstrap

home, source_path, kind, crash_stage = sys.argv[1:5]
context = bootstrap(home, console_log=False)
service = context.backup_service


def hard_kill(*args, **kwargs):
    os._exit(7)


if crash_stage == "after_done":
    # Crash after apply + mark_done, right when cleanup would remove the marker.
    setattr(service, "_clear_restore_marker", hard_kill)
else:
    # Crash after apply (marker already applied) but before mark_done commits.
    setattr(service.journal, "mark_done", hard_kill)

if kind == "full":
    service.restore_full_backup(Path(source_path))
else:
    service.restore_database(Path(source_path))
os._exit(99)
"""


def _run_crash_after_commit(
    home: Path, source_path: Path, kind: str, crash_stage: str
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["MEDIA_LIBRARY_HOME"] = str(home)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            _CRASH_DONE_RESTORE_SCRIPT,
            str(home),
            str(source_path),
            kind,
            crash_stage,
        ],
        env=env,
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("crash_stage", ["after_done", "before_mark_done"])
def test_full_restore_kill_after_apply_commit_keeps_restored_data(
    tmp_path: Path, crash_stage: str
) -> None:
    target, package = _fault_target(tmp_path)
    before_items = _snapshot(target)["items"]
    home = target.paths.home

    completed = _run_crash_after_commit(home, package, "full", crash_stage)
    assert completed.returncode == 7, completed.stderr + completed.stdout

    marker_path = target.backup_service.active_restore_marker_path
    assert marker_path.is_file(), "crash marker must survive a hard kill"
    applied_items = _snapshot(target)["items"]
    assert applied_items != before_items, "apply must have committed the new items before kill"

    restarted = bootstrap(home, console_log=False)
    assert _snapshot(restarted)["items"] == applied_items
    assert not marker_path.exists()
    store = target.backup_service.restore_rollback_dir
    assert not store.exists() or not list(store.iterdir())
    ops = restarted.backup_service.journal.list_operations(kind="full-restore")
    assert len(ops) == 1
    assert ops[0].state == "done" and ops[0].retryable is False


def test_applied_restore_marker_is_relocatable_with_portable_home(tmp_path: Path) -> None:
    target, package = _fault_target(tmp_path)
    home = target.paths.home
    completed = _run_crash_after_commit(home, package, "full", "before_mark_done")
    assert completed.returncode == 7, completed.stderr + completed.stdout
    marker_path = target.backup_service.active_restore_marker_path
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    assert marker["status"] == "applied"
    assert marker["rollback_root"] == Path(marker["rollback_root"]).name
    assert marker["safety_backup"] == Path(marker["safety_backup"]).name
    applied_items = _snapshot(target)["items"]

    moved_home = tmp_path / "moved-home"
    shutil.copytree(home, moved_home)
    restarted = bootstrap(moved_home, console_log=False)

    assert _snapshot(restarted)["items"] == applied_items
    assert not (moved_home / "data" / "backups" / "active-restore.json").exists()
    store = moved_home / "data" / "backups" / "restore-rollback"
    assert not store.exists() or not any(store.iterdir())
    operations = restarted.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "done" and operations[0].retryable is False


def test_database_restore_kill_after_apply_commit_keeps_restored_data(tmp_path: Path) -> None:
    target, source_db = _database_pair(tmp_path)
    before_items = _snapshot(target)["items"]
    home = target.paths.home

    completed = _run_crash_after_commit(home, source_db, "database", "after_done")
    assert completed.returncode == 7, completed.stderr + completed.stdout

    marker_path = target.backup_service.active_restore_marker_path
    assert marker_path.is_file(), "database crash marker must survive a hard kill"
    applied_items = _snapshot(target)["items"]
    assert applied_items != before_items, "database apply must have committed before kill"

    restarted = bootstrap(home, console_log=False)
    assert _snapshot(restarted)["items"] == applied_items
    assert not marker_path.exists()
    store = target.backup_service.restore_rollback_dir
    assert not store.exists() or not list(store.iterdir())
    ops = restarted.backup_service.journal.list_operations(kind="database-restore")
    assert len(ops) == 1
    assert ops[0].state == "done" and ops[0].retryable is False


_HOLD_RESTORE_LOCK_SCRIPT = """
import sys
import time
from pathlib import Path

from media_library.app import bootstrap

home, ready_path = sys.argv[1:3]
context = bootstrap(home, console_log=False)
with context.backup_service._restore_process_lock() as acquired:
    if not acquired:
        sys.exit(3)
    Path(ready_path).write_text("locked", encoding="utf-8")
    time.sleep(60)
"""


class _HeldRestoreLock:
    def __init__(self, home: Path, tmp_path: Path) -> None:
        self.ready_path = tmp_path / "restore-lock-ready.txt"
        self.err_path = tmp_path / "restore-lock-stderr.txt"
        env = dict(os.environ)
        env["MEDIA_LIBRARY_HOME"] = str(home)
        with self.err_path.open("wb") as err_handle:
            self.process = subprocess.Popen(
                [sys.executable, "-c", _HOLD_RESTORE_LOCK_SCRIPT, str(home), str(self.ready_path)],
                env=env,
                cwd=Path(__file__).resolve().parents[1],
                stdout=subprocess.DEVNULL,
                stderr=err_handle,
            )
        deadline = time.monotonic() + 30
        while not self.ready_path.is_file() and time.monotonic() < deadline:
            if self.process.poll() is not None:
                break
            time.sleep(0.05)
        if not self.ready_path.is_file():
            self.close()
            raise AssertionError(
                f"child failed to hold restore lock: {self.err_path.read_text(encoding='utf-8')}"
            )

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=15)

    def __enter__(self) -> _HeldRestoreLock:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def test_startup_recovery_respects_other_instance_restore_lock(tmp_path: Path) -> None:
    target = _world(
        tmp_path,
        "lock-startup-target",
        folder="锁目标",
        language="zh_CN",
        theme="default",
        volume=11,
        cover_name="lock-cover.png",
        cover_bytes=b"cover",
        icon_name="lock-icon.png",
        icon_bytes=b"icon",
    )
    service = target.backup_service
    orphan = service.restore_rollback_dir / "rollback-active-other"

    with _HeldRestoreLock(target.paths.home, tmp_path):
        _write(orphan / "keep.txt", "active")
        with pytest.raises(BackupError):
            service.recover_interrupted_restore()
        assert (orphan / "keep.txt").is_file(), "must not delete another instance's snapshot"

    assert service.recover_interrupted_restore() is False
    assert not orphan.exists(), "orphan cleanup must proceed once the lock is released"


def test_concurrent_restore_rejected_while_another_instance_holds_lock(tmp_path: Path) -> None:
    target, source_db = _database_pair(tmp_path)
    package = target.backup_service.backup_full()
    before = _snapshot(target)
    home = target.paths.home

    with _HeldRestoreLock(home, tmp_path):
        with pytest.raises(BackupError):
            target.backup_service.restore_database(source_db)
        with pytest.raises(BackupError):
            target.backup_service.restore_full_backup(package)
        with pytest.raises(BackupError, match="backup or restore"):
            target.backup_service.backup_database()
        with pytest.raises(BackupError, match="backup or restore"):
            target.backup_service.backup_full()
        assert _snapshot(target) == before
        assert not target.backup_service.journal.list_operations(kind="database-restore")

    target.backup_service.restore_database(source_db)
    assert _snapshot(target)["items"] != before["items"]


def test_unopenable_restore_lock_is_reported_as_backup_error(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "data" / ".restore.lock").mkdir(parents=True)

    with pytest.raises(BackupError, match="restore lock"):
        bootstrap(home, console_log=False)


def test_rolled_back_restore_with_marker_write_failure_is_not_rerolled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path)
    _fail_copy_for(monkeypatch, "config.json")
    marker = target.backup_service.active_restore_marker_path
    with monkeypatch.context() as context:
        context.setattr(BackupService, "_mark_restore_marker_rolled_back", lambda self: None)
        with pytest.raises(BackupError):
            target.backup_service.restore_full_backup(package)
    assert json.loads(marker.read_text(encoding="utf-8"))["status"] == "ready"
    assert any(target.backup_service.restore_rollback_dir.iterdir())

    target.bookmarks.create_bookmark("https://after-failure.example/", "After failure")
    restarted = bootstrap(target.paths.home, console_log=False)

    titles = [bookmark.title for bookmark in restarted.bookmarks.list_bookmarks()]
    assert "After failure" in titles
    assert "site-old-icon.png" in titles
    assert not marker.exists()
    operations = restarted.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1 and operations[0].state == "failed"


def test_full_restore_keeps_data_when_terminal_marker_and_done_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, package = _fault_target(tmp_path)
    before = _snapshot(target)["items"]
    marker = target.backup_service.active_restore_marker_path

    def fail_mark_done(*args: Any, **kwargs: Any) -> None:
        raise OSError("simulated journal finalize failure")

    with monkeypatch.context() as context:
        context.setattr(BackupService, "_mark_restore_marker_applied", lambda self: None)
        context.setattr(target.backup_service.journal, "mark_done", fail_mark_done)
        target.backup_service.restore_full_backup(package)

    assert json.loads(marker.read_text(encoding="utf-8"))["status"] == "ready"
    applied_items = _snapshot(target)["items"]
    assert applied_items != before
    operations = target.backup_service.journal.list_operations(kind="full-restore")
    assert operations[0].state == "applied"
    resources = {
        item.resource for item in target.backup_service.journal.resources(operations[0].id)
    }
    assert "apply-complete" in resources

    restarted = bootstrap(target.paths.home, console_log=False)
    assert _snapshot(restarted)["items"] == applied_items
    assert not marker.exists()
    operations = restarted.backup_service.journal.list_operations(kind="full-restore")
    assert len(operations) == 1
    assert operations[0].state == "done" and operations[0].retryable is False


def test_database_restore_keeps_data_when_terminal_marker_and_done_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, source_db = _database_pair(tmp_path)
    before = _snapshot(target)["items"]
    marker = target.backup_service.active_restore_marker_path

    def fail_mark_done(*args: Any, **kwargs: Any) -> None:
        raise OSError("simulated journal finalize failure")

    with monkeypatch.context() as context:
        context.setattr(BackupService, "_mark_restore_marker_applied", lambda self: None)
        context.setattr(target.backup_service.journal, "mark_done", fail_mark_done)
        target.backup_service.restore_database(source_db)

    applied_items = _snapshot(target)["items"]
    assert applied_items != before
    operations = target.backup_service.journal.list_operations(kind="database-restore")
    assert operations[0].state == "applied"
    resources = {
        item.resource for item in target.backup_service.journal.resources(operations[0].id)
    }
    assert "apply-complete" in resources

    restarted = bootstrap(target.paths.home, console_log=False)
    assert _snapshot(restarted)["items"] == applied_items
    assert not marker.exists()
    operations = restarted.backup_service.journal.list_operations(kind="database-restore")
    assert len(operations) == 1
    assert operations[0].state == "done" and operations[0].retryable is False
