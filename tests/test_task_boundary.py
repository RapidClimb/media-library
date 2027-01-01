"""B3 task-boundary contract: background execution, ownership, and UI slots."""

from __future__ import annotations

import ast
import inspect
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from media_library.app import bootstrap
from media_library.backup import BackupError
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


def _attr(obj: object, name: str) -> Any:
    return getattr(obj, name)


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
    import_button = dialog._import_metadata_button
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

        # Shared dialogs used by metadata import and restore.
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
        import_button.click()
        assert _pump_until(qapp, lambda: "元数据导入完成" in dialog._storage_status_label.text())
        assert [name for name, _ident in import_calls] == ["preview", "import"]
        assert all(ident != main_ident for _name, ident in import_calls)

        # Restore confirmation stays on the UI thread; the restore call runs
        # in the background and returns through a scope signal.
        restore_calls: list[int] = []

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

        # A successful restore keeps maintenance active until restart, so a
        # new storage write cannot run against the restored database.
        prior_imports = list(import_calls)
        import_button.click()
        qapp.processEvents()
        assert import_calls == prior_imports
    finally:
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_settings_close_is_blocked_until_storage_task_completes(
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
        dialog.reject()
        qapp.processEvents()
        assert scope.closed is False
        assert scope.active_keys() == ("settings.storage.backup",)
        release.set()
        assert _pump_until(qapp, lambda: not scope.manager.active_keys())
        assert "数据库备份已创建" in dialog._storage_status_label.text()
        dialog.close()
        qapp.processEvents()
        assert scope.closed is True
    finally:
        release.set()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_restore_locks_settings_controls_until_failed_restore_is_rolled_back(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    _attr(dialog, "_show_section")("storage")
    qapp.processEvents()
    started = threading.Event()
    release = threading.Event()

    def failing_restore(_path: Path):
        started.set()
        release.wait(timeout=3.0)
        raise OSError("restore failed")

    monkeypatch.setattr(context.backup_service, "restore_database", failing_restore)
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
    try:
        nav_buttons = _attr(dialog, "_nav_buttons")
        section_frames = _attr(dialog, "_section_frames")
        language_combo = _attr(dialog, "_language_combo")
        close_button = _attr(dialog, "_close_button")
        _attr(dialog, "_restore_button").click()
        assert started.wait(timeout=2.0)
        assert window.restore_maintenance_active is True
        assert _attr(dialog, "_restore_maintenance_active") is True
        assert _attr(dialog, "_storage_busy") is True
        assert not nav_buttons["interface"].isEnabled()
        assert not section_frames["interface"].isEnabled()
        assert not language_combo.isEnabled()
        assert not _attr(dialog, "_save_network_button").isEnabled()
        assert not _attr(dialog, "_fulltext_clear_button").isEnabled()
        assert not close_button.isEnabled()
        theme_before = context.settings.theme
        nav_buttons["interface"].click()
        theme_buttons = _attr(dialog, "_theme_buttons")
        theme_buttons[next(key for key in theme_buttons if key != theme_before)].click()
        qapp.processEvents()
        assert _attr(dialog, "_current_section") == "storage"
        assert context.settings.theme == theme_before
        release.set()
        assert _pump_until(
            qapp,
            lambda: (
                not _attr(dialog, "_storage_busy")
                and not _attr(dialog, "_restore_maintenance_active")
            ),
        )
        assert window.restore_maintenance_active is False
        assert nav_buttons["interface"].isEnabled()
        assert section_frames["interface"].isEnabled()
        assert language_combo.isEnabled()
        assert _attr(dialog, "_backup_button").isEnabled()
        assert close_button.isEnabled()
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_restore_rollback_failure_keeps_settings_content_locked(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    _attr(dialog, "_show_section")("storage")
    qapp.processEvents()
    started = threading.Event()
    release = threading.Event()

    def rollback_failed(_path: Path):
        started.set()
        release.wait(timeout=3.0)
        raise BackupError("rollback failed", code="restore_rollback_failed")

    monkeypatch.setattr(context.backup_service, "restore_database", rollback_failed)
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
    try:
        _attr(dialog, "_restore_button").click()
        assert started.wait(timeout=2.0)
        release.set()
        assert _pump_until(qapp, lambda: not _attr(dialog, "_storage_busy"))
        assert window.restore_maintenance_active is True
        assert not _attr(dialog, "_nav_buttons")["interface"].isEnabled()
        assert not _attr(dialog, "_section_frames")["interface"].isEnabled()
        assert _attr(dialog, "_close_button").isEnabled()
        restart_calls: list[bool] = []
        monkeypatch.setattr(
            window,
            "close_after_restore",
            lambda: restart_calls.append(True),
            raising=False,
        )
        dialog.close()
        qapp.processEvents()
        assert restart_calls == [True]
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_remaining_legacy_slots_migrated_and_no_bare_threads() -> None:
    migrated_keys = (
        "metadata_search_remote",
        "metadata_batch",
        "update_check",
        "import_preview_commit",
        "fulltext_body_search",
        "image_viewer_decode",
        "image_compare_decode",
        "reader_comic_decode",
    )
    for key in migrated_keys:
        assert long_operation(key).status == "migrated", f"{key} still marked legacy"

    repo_src = Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui"
    for name in (
        "metadata_dialog.py",
        "metadata_batch_dialog.py",
        "update_check_dialog.py",
        "import_preview_dialog.py",
    ):
        tree = ast.parse((repo_src / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            assert not (isinstance(func, ast.Attribute) and func.attr == "Thread"), (
                f"{name} still creates threading.Thread"
            )
            if isinstance(func, ast.Attribute) and func.attr == "start":
                owner = func.value
                assert not (
                    isinstance(owner, ast.Call)
                    and isinstance(owner.func, ast.Attribute)
                    and owner.func.attr == "globalInstance"
                ), f"{name} still starts raw global QThreadPool workers"


def _field(obj: object, name: str) -> Any:
    return inspect.getattr_static(obj, f"_{name}")


def test_metadata_remote_search_uses_scope_and_drops_late_result(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_library.metadata import MetadataCandidate
    from media_library.ui.metadata_dialog import MetadataDialog

    context = bootstrap(tmp_path / "meta-home", console_log=False)
    game = context.paths.home / "游戏" / "GameA" / "GameA.exe"
    game.parent.mkdir(parents=True)
    game.write_bytes(b"exe")
    context.library.scan()
    item = context.library.list_items("games")[0]
    dialog = MetadataDialog(context, item)
    main_ident = threading.get_ident()
    started = threading.Event()
    release = threading.Event()
    worker_threads: list[int] = []

    def slow_search(query, *, provider_ids=None, strict=False):
        worker_threads.append(threading.get_ident())
        started.set()
        release.wait(timeout=3.0)
        return [MetadataCandidate("steam", "10", 90, "name_match", title="Late Result")]

    try:
        monkeypatch.setattr(context.metadata_matcher, "search", slow_search)
        source_combo = _field(dialog, "source_combo")
        values = [source_combo.itemData(index) for index in range(source_combo.count())]
        assert "steam" in values
        source_combo.setCurrentIndex(values.index("steam"))
        _field(dialog, "search_candidates")(dialog, "GameA")
        assert started.wait(timeout=2.0)
        assert worker_threads and worker_threads[0] != main_ident
        scope = _field(dialog, "search_scope")
        assert isinstance(scope, TaskScope) and scope.active_keys()

        dialog.close()
        qapp.processEvents()
        assert scope.closed is True and scope.active_keys() == ()
        release.set()
        assert _pump_until(qapp, lambda: not scope.manager.active_keys())
        qapp.processEvents()
        assert _field(dialog, "candidates") == []
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_update_check_uses_scope_and_cancels_on_close(qapp: QApplication, tmp_path: Path) -> None:
    from media_library.ui.update_check_dialog import UpdateCheckDialog

    context = bootstrap(tmp_path / "upd-home", console_log=False)
    started = threading.Event()
    release = threading.Event()

    def slow_check():
        started.set()
        release.wait(timeout=3.0)
        return None

    checker = SimpleNamespace(current_version="1.17.2", check=slow_check)
    dialog = UpdateCheckDialog(context, checker=checker)
    try:
        dialog.start_check()
        assert started.wait(timeout=2.0)
        scope = _field(dialog, "scope")
        assert isinstance(scope, TaskScope) and scope.active_keys()

        dialog.close()
        qapp.processEvents()
        assert scope.closed is True and scope.active_keys() == ()
        release.set()
        assert _pump_until(qapp, lambda: not scope.manager.active_keys())
        assert _field(dialog, "release") is None
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_import_preview_commit_scope_preserve_result_and_close_cancels_refresh(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_library.ui import import_preview_dialog as dialog_module
    from media_library.ui.import_preview_dialog import ImportPreviewDialog

    context = bootstrap(tmp_path / "imp-home", console_log=False)
    source = tmp_path / "external-import" / "Alpha"
    source.mkdir(parents=True)
    (source / "Alpha.exe").write_bytes(b"alpha-exe")

    captured_specs: list[JobSpec] = []
    original_start = JobManager.start

    def spy_start(self, spec: JobSpec) -> bool:
        captured_specs.append(spec)
        return original_start(self, spec)

    monkeypatch.setattr(JobManager, "start", spy_start)
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    dialog = ImportPreviewDialog(context)
    try:
        _field(dialog, "source_edit").setText(str(source.parent))
        _field(dialog, "on_analyze")(dialog)
        assert _pump_until(
            qapp,
            lambda: (
                dialog.preview is not None
                and bool(dialog.preview.roots)
                and not _field(dialog, "analysis_running")
            ),
            timeout=10.0,
        )

        refresh_started = threading.Event()
        real_preview = dialog_module.preview_import

        def slow_refresh(source_dir, category, library, *, container_depth=1, cancel=None):
            refresh_started.set()
            deadline = time.monotonic() + 5.0
            while not (cancel is not None and cancel()) and time.monotonic() < deadline:
                time.sleep(0.01)
            return real_preview(
                source_dir, category, library, container_depth=container_depth, cancel=cancel
            )

        monkeypatch.setattr(dialog_module, "preview_import", slow_refresh)
        _field(dialog, "on_confirm_import")(dialog)
        assert refresh_started.wait(timeout=8.0)
        commit_specs = [spec for spec in captured_specs if spec.kind == "import_preview_commit"]
        assert commit_specs, "import commit was not submitted through TaskScope/JobManager"
        assert commit_specs[-1].preserve_result_on_cancel is True
        assert context.library.list_items("games"), "confirmed import must persist on disk"
        assert _pump_until(qapp, lambda: _field(dialog, "import_applied") is True)

        scope = _field(dialog, "task_scope")
        assert isinstance(scope, TaskScope)
        dialog.close()
        qapp.processEvents()
        assert _field(dialog, "closing") is True and scope.closed is True
        assert _pump_until(qapp, lambda: not _field(dialog, "importing"))
        assert context.library.list_items("games")
        assert dialog.last_result is not None
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
