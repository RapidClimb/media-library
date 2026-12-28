"""B3 task-boundary contract: background execution, ownership, and UI slots."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from media_library.app import bootstrap
from media_library.tasks.boundary import (
    LONG_OPERATIONS,
    TaskScope,
    UiThreadExecutionError,
    is_ui_thread,
    long_operation,
    require_background_thread,
)
from media_library.tasks.jobs import JobManager, JobSpec
from media_library.ui.main_window import MainWindow
from media_library.ui.settings_dialog import SettingsDialog


def _pump_until(qapp: QApplication, predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def test_ui_thread_guard_and_long_operation_inventory(qapp: QApplication) -> None:
    assert is_ui_thread() is True
    with pytest.raises(UiThreadExecutionError):
        require_background_thread("backup_database")

    keys = {spec.key for spec in LONG_OPERATIONS}
    for expected in (
        "backup_database",
        "backup_full",
        "restore_database",
        "restore_full_backup",
        "export_metadata",
        "export_portable_metadata",
        "import_metadata_preview",
        "import_metadata",
        "export_diagnostics",
        "local_metadata_probe",
    ):
        spec = long_operation(expected)
        assert spec.key == expected
        assert spec.owner
        assert spec.status in {"migrated", "legacy", "future"}
        assert expected in keys

    background_ident: list[int] = []
    done = threading.Event()

    def worker() -> None:
        background_ident.append(threading.get_ident())
        require_background_thread("backup_database")
        done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert done.wait(timeout=2.0)
    thread.join(timeout=2.0)
    assert background_ident and background_ident[0] != threading.get_ident()


def test_task_scope_single_flight_success_failure_and_progress(qapp: QApplication) -> None:
    manager = JobManager()
    scope = TaskScope(manager)
    started = threading.Event()
    release = threading.Event()
    seen: list[tuple[str, object]] = []
    scope.succeeded.connect(lambda key, result: seen.append(("ok", (key, result))))
    scope.failed.connect(lambda key, error: seen.append(("error", (key, error))))
    scope.progress.connect(
        lambda key, done, total, message: seen.append(("progress", (key, done, total, message)))
    )

    def runner(ctx) -> str:
        require_background_thread("backup_database")
        ctx.report_progress(1, 2, "step")
        started.set()
        assert release.wait(timeout=2.0)
        return "done"

    try:
        assert scope.submit(JobSpec("b3.success", "test", runner)) is True
        assert started.wait(timeout=2.0)
        assert scope.submit(JobSpec("b3.success", "test", runner)) is False
        assert "b3.success" in scope.active_keys()
        release.set()
        assert _pump_until(qapp, lambda: ("ok", ("b3.success", "done")) in seen)
        assert ("progress", ("b3.success", 1, 2, "step")) in seen
        assert "b3.success" not in scope.active_keys()

        def failing(_ctx):
            require_background_thread("restore_database")
            raise RuntimeError("disk full")

        assert scope.submit(JobSpec("b3.failure", "test", failing)) is True
        assert _pump_until(qapp, lambda: ("error", ("b3.failure", "disk full")) in seen)
        assert "b3.failure" not in scope.active_keys()
    finally:
        release.set()
        scope.close()
        manager.shutdown(timeout_ms=1000)
        qapp.processEvents()


def test_task_scope_cancel_close_and_release_ownership(qapp: QApplication) -> None:
    manager = JobManager()
    scope = TaskScope(manager)
    started = threading.Event()
    release = threading.Event()
    cancelled: list[tuple[str, str]] = []
    succeeded: list[tuple[str, object]] = []
    scope.cancelled.connect(lambda key, reason="": cancelled.append((key, reason)))
    scope.succeeded.connect(lambda key, result: succeeded.append((key, result)))

    def runner(ctx) -> str:
        started.set()
        while not ctx.is_cancelled():
            assert release.wait(timeout=0.02) or not ctx.is_cancelled()
        return "ignored"

    try:
        assert scope.submit(JobSpec("b3.cancel", "test", runner, preserve_result_on_cancel=False))
        assert started.wait(timeout=2.0)
        assert scope.cancel("b3.cancel") is True
        assert _pump_until(qapp, lambda: any(key == "b3.cancel" for key, _ in cancelled))
        assert "b3.cancel" not in scope.active_keys()

        # Closing a scope cancels active work and disconnects callbacks so a
        # closed dialog is never touched by late worker events.
        started.clear()
        events_after_close: list[object] = []
        scope2 = TaskScope(manager)
        scope2.succeeded.connect(lambda key, result: events_after_close.append((key, result)))
        scope2.failed.connect(lambda key, error: events_after_close.append((key, error)))
        scope2.cancelled.connect(lambda key, reason="": events_after_close.append(key))

        def slow(_ctx) -> str:
            started.set()
            assert release.wait(timeout=2.0)
            return "late"

        assert scope2.submit(JobSpec("b3.close", "test", slow)) is True
        assert started.wait(timeout=2.0)
        scope2.close(cancel=True)
        assert scope2.closed is True
        assert scope2.active_keys() == ()
        release.set()
        assert _pump_until(qapp, lambda: not manager.active_keys())
        qapp.processEvents()
        assert events_after_close == []
        assert succeeded == [] or all(key != "b3.close" for key, _ in succeeded)

        # Releasing ownership leaves long-lived work in the manager without
        # cancelling or delivering callbacks to the released scope.
        started.clear()
        scope3 = TaskScope(manager)
        handed: list[object] = []
        scope3.succeeded.connect(lambda key, result: handed.append(key))

        def handoff(_ctx) -> str:
            started.set()
            assert release.wait(timeout=2.0)
            return "kept"

        release.clear()
        assert scope3.submit(JobSpec("b3.handoff", "test", handoff)) is True
        assert started.wait(timeout=2.0)
        scope3.release()
        assert scope3.closed is True
        assert manager.is_active("b3.handoff")
        release.set()
        assert _pump_until(qapp, lambda: not manager.active_keys())
        assert handed == []
    finally:
        release.set()
        scope.close()
        manager.shutdown(timeout_ms=1000)
        qapp.processEvents()


def test_settings_storage_buttons_run_off_ui_thread_and_report_errors(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    dialog._show_section("storage")
    qapp.processEvents()
    main_ident = threading.get_ident()
    offload: list[int] = []
    try:
        real_backup = context.backup_service.backup_database

        def backup() -> Path:
            offload.append(threading.get_ident())
            return real_backup()

        monkeypatch.setattr(context.backup_service, "backup_database", backup)
        dialog._backup_button.click()
        assert _pump_until(qapp, lambda: "数据库备份已创建" in dialog._storage_status_label.text())
        assert offload and offload[-1] != main_ident

        # Failure is translated into the existing user-visible error line.
        def fail_backup() -> Path:
            offload.append(threading.get_ident())
            raise OSError("disk full")

        monkeypatch.setattr(context.backup_service, "backup_database", fail_backup)
        dialog._backup_button.click()
        assert _pump_until(qapp, lambda: "数据库备份失败" in dialog._storage_status_label.text())
        assert "disk full" in dialog._storage_status_label.text()
        assert offload[-1] != main_ident

        # Restore confirmation stays on the UI thread; the restore call runs
        # in the background and returns through a scope signal.
        restore_calls: list[int] = []
        info_calls: list[tuple[str, str]] = []
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(tmp_path / "sample.db"), ""),
        )
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
        )
        monkeypatch.setattr(
            QMessageBox,
            "information",
            lambda _parent, title, text: info_calls.append((title, text)),
        )

        def restore(_path: Path):
            restore_calls.append(threading.get_ident())
            return SimpleNamespace(
                restored_from=tmp_path / "sample.db",
                safety_backup=tmp_path / "safety.db",
            )

        monkeypatch.setattr(context.backup_service, "restore_database", restore)
        dialog._restore_button.click()
        assert _pump_until(qapp, lambda: "数据库已恢复" in dialog._storage_status_label.text())
        assert restore_calls and restore_calls[-1] != main_ident
        assert info_calls and "safety.db" in info_calls[-1][1]

        # Metadata import preview + apply both use the background scope and
        # keep confirmation on the UI thread.
        import_calls: list[tuple[str, int]] = []
        preview = SimpleNamespace(
            matched_items=1,
            unmatched_items=0,
            new_fields=1,
            updated_fields=0,
            unchanged_fields=0,
            conflicts=[],
        )
        result = SimpleNamespace(applied_fields=1, skipped_conflicts=0)
        monkeypatch.setattr(
            context.backup_service,
            "preview_metadata_import",
            lambda path: import_calls.append(("preview", threading.get_ident())) or preview,
        )
        monkeypatch.setattr(
            context.backup_service,
            "import_metadata",
            lambda path: import_calls.append(("import", threading.get_ident())) or result,
        )
        dialog._import_metadata_button.click()
        assert _pump_until(qapp, lambda: "元数据导入完成" in dialog._storage_status_label.text())
        assert [name for name, _ident in import_calls] == ["preview", "import"]
        assert all(ident != main_ident for _name, ident in import_calls)
    finally:
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_settings_close_cancels_running_background_task_without_callbacks(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    dialog._show_section("storage")
    qapp.processEvents()
    started = threading.Event()
    release = threading.Event()

    def slow_backup() -> Path:
        started.set()
        release.wait(timeout=3.0)
        return tmp_path / "never-shown.db"

    monkeypatch.setattr(context.backup_service, "backup_database", slow_backup)
    try:
        dialog._backup_button.click()
        assert started.wait(timeout=2.0)
        scope = dialog._storage_scope
        assert scope is not None and scope.active_keys()
        dialog.close()
        qapp.processEvents()
        assert scope.closed is True
        assert scope.active_keys() == ()
        release.set()
        assert _pump_until(qapp, lambda: not scope.manager.active_keys())
        # The closed dialog must not receive the late result.
        assert "数据库备份已创建" not in dialog._storage_status_label.text()
    finally:
        release.set()
        window.close()
        window.deleteLater()
        qapp.processEvents()
