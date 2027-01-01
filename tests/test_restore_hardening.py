from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from junction_support import create_junction
from PySide6.QtWidgets import QApplication, QMessageBox

from media_library.app import bootstrap
from media_library.backup import BackupError
from media_library.ui.main_window import MainWindow


def _attr(obj: object, name: str) -> Any:
    return getattr(obj, name)


def _link_empty_asset_dir(directory: Path, outside: Path) -> None:
    outside.mkdir(parents=True, exist_ok=False)
    if directory.exists():
        assert not any(directory.iterdir()), f"expected an empty asset directory: {directory}"
        directory.rmdir()
    create_junction(outside, directory)


def test_full_restore_refuses_junction_asset_directory(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    package = context.backup_service.backup_full()
    outside = tmp_path / "outside"
    sentinel = outside / "keep.txt"
    _link_empty_asset_dir(context.paths.covers_dir, outside)
    sentinel.write_text("keep", encoding="utf-8")

    with pytest.raises(BackupError, match="regular directory|link"):
        context.backup_service.restore_full_backup(package)

    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_rollback_directory_restore_refuses_junction_target(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    outside = tmp_path / "outside"
    sentinel = outside / "keep.txt"
    _link_empty_asset_dir(context.paths.covers_dir, outside)
    sentinel.write_text("keep", encoding="utf-8")
    entry = SimpleNamespace(
        destination=context.paths.covers_dir,
        existed=True,
        files={},
        relative_path="covers",
    )

    restore = _attr(context.backup_service, "_restore_directory_old")
    with pytest.raises(BackupError, match="regular directory|link"):
        restore(entry)

    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_database_rollback_does_not_use_migrating_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    snapshot = context.backup_service.backup_database(tmp_path / "snapshot.db")
    calls: list[bool] = []

    def fail_connect(*_args: object, **_kwargs: object) -> None:
        calls.append(True)
        raise AssertionError("rollback must not open the failed live database through migrations")

    monkeypatch.setattr(context.database, "connect", fail_connect)
    restore = _attr(context.backup_service, "_restore_database_old")
    restore(snapshot)

    assert calls == []
    connection = sqlite3.connect(str(context.paths.database_path))
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()


def test_restore_maintenance_pauses_game_timer_until_released(
    qapp: QApplication, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    active_games = _attr(window, "_active_games")
    active_games[1] = SimpleNamespace(
        item_id=1,
        title="synthetic",
        started_at="2026-01-01T00:00:00+00:00",
        started_monotonic=time.monotonic(),
        executable_relative_path=None,
        process=SimpleNamespace(close_tracking=lambda: None),
    )
    timer = _attr(window, "_game_timer")
    timer.start()
    try:
        assert window.enter_restore_maintenance() is True
        assert window.restore_maintenance_active is True
        assert not timer.isActive()
        window.leave_restore_maintenance()
        assert window.restore_maintenance_active is False
        assert timer.isActive()
    finally:
        timer.stop()
        active_games.clear()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_close_after_restore_skips_game_prompt_and_discards_sessions(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    active_games = _attr(window, "_active_games")
    closed_tracking: list[bool] = []
    active_games[1] = SimpleNamespace(
        item_id=1,
        title="synthetic",
        started_at="2026-01-01T00:00:00+00:00",
        started_monotonic=time.monotonic(),
        executable_relative_path=None,
        process=SimpleNamespace(close_tracking=lambda: closed_tracking.append(True)),
    )
    _attr(window, "_game_timer").start()
    prompted: list[bool] = []
    recorded: list[bool] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: prompted.append(True) or QMessageBox.StandardButton.No,
    )
    monkeypatch.setattr(
        _attr(window, "_games"),
        "record_session",
        lambda *_args, **_kwargs: recorded.append(True),
    )
    try:
        close_after_restore = _attr(window, "close_after_restore")
        close_after_restore()
        qapp.processEvents()
        assert prompted == []
        assert recorded == []
        assert closed_tracking == [True]
        assert active_games == {}
    finally:
        active_games.clear()
        _attr(window, "_game_timer").stop()
        window.close()
        window.deleteLater()
        qapp.processEvents()
