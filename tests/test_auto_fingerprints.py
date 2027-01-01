"""Real MainWindow tests for automatic background fingerprint building."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

from media_library.app import bootstrap
from media_library.fingerprint_index import FingerprintRefreshReport
from media_library.ui.features.common.error_presenter import ErrorPresenter
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_fulltext import TEXT_INDEX_JOB_KEY
from media_library.ui.settings_dialog import SettingsDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _wait_until(qapp, predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            qapp.processEvents()
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def _wait_text_index_idle(qapp, window: MainWindow, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not window.text_index_active():
            qapp.processEvents()
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return not window.text_index_active()


def _fingerprint_rows(database) -> list[dict]:
    connection = database.connect()
    try:
        rows = connection.execute(
            "SELECT * FROM library_item_fingerprints ORDER BY item_id"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _close_window(qapp, window: MainWindow) -> None:
    window.close()
    qapp.processEvents()
    window.deleteLater()
    qapp.processEvents()


class _BlockingFingerprintIndex:
    """Fake index whose refresh finishes only when the worker is cancelled."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.returned = threading.Event()

    def refresh_missing_fingerprints(self, *, progress=None, cancel=None):
        self.started.set()
        while cancel is not None and not cancel():
            time.sleep(0.005)
        self.cancelled.set()
        if progress is not None:
            progress(0, 1)
        self.returned.set()
        return FingerprintRefreshReport(
            total=1, candidates=1, succeeded=0, failed=0, skipped=1, cancelled=True
        )


def _fingerprints_done(context, window: MainWindow, expected: int) -> bool:
    if window._task_center.fingerprint_active:
        return False
    items = context.library.list_items("games")
    if len(items) < expected:
        return False
    return all(context.fingerprints.get_fingerprint(item.id) is not None for item in items)


def test_scan_finishes_into_background_fingerprint_refresh_by_default(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.bin", b"alpha")
    _write(home / "游戏" / "Beta" / "inside.bin", b"beta")
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window, 10.0) is True
        assert window._settings.auto_build_fingerprints is True
        assert _wait_until(qapp, lambda: _fingerprints_done(context, window, 2)) is True
        # The automatic full-text index job runs alongside fingerprinting; wait
        # until it finishes so this assertion tests the steady-state status.
        assert (
            _wait_until(qapp, lambda: not window._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY))
            is True
        )
        assert window._last_fingerprint_report is not None
        report = window._last_fingerprint_report
        assert (report.total, report.candidates, report.succeeded, report.failed) == (2, 2, 2, 0)
        assert window._task_center.fingerprint_active is False
        assert window._fingerprint_progress is None
        assert window._fingerprint_error is None
        assert window._auto_fingerprint_rerun is False

        items = {item.name: item for item in context.library.list_items("games")}
        rows = {row["item_id"]: row for row in _fingerprint_rows(context.database)}
        assert rows[items["Alpha.bin"].id]["algo"] == "file-v1"
        assert rows[items["Beta"].id]["algo"] == "tree-v1"
        for item in items.values():
            assert rows[item.id]["source_size_bytes"] == item.size_bytes
            assert rows[item.id]["source_modified_ns"] == item.modified_ns

        text = window._scan_status_label.text()
        # Completed recaps are intentionally no longer part of the single-line
        # status; silent steady state is covered here.
        assert text == ""
        assert "正在建立指纹" not in text
        window._mixed_scanning = True
        window._update_scan_status_label()
        mixed_text = window._scan_status_label.text()
        assert mixed_text == "扫描：正在刷新混合合集…"
        window._mixed_scanning = False
        window._update_scan_status_label()
        assert window._scan_status_label.text() == ""
    finally:
        _close_window(qapp, window)


def test_disabled_auto_fingerprints_leave_no_rows_after_scan(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.bin", b"alpha")
    first = bootstrap(home, console_log=False)
    first.settings_store.save(replace(first.settings, auto_build_fingerprints=False))
    context = bootstrap(home, console_log=False)
    assert context.settings.auto_build_fingerprints is False
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window, 10.0) is True
        assert window._task_center.fingerprint_active is False
        # Give a wrongly started job (and its window signal delivery) time to appear.
        for _ in range(25):
            qapp.processEvents()
            assert window._task_center.fingerprint_active is False
            time.sleep(0.01)
        assert _fingerprint_rows(context.database) == []
        assert window._last_fingerprint_report is None
        assert "指纹" not in window._scan_status_label.text()

        # A later scan (and any dialog-triggered serialization) stays off too.
        window._scan_button.click()
        assert wait_for_scan(window, 10.0) is True
        qapp.processEvents()
        assert window._task_center.fingerprint_active is False
        assert _fingerprint_rows(context.database) == []
        assert window._last_fingerprint_report is None
    finally:
        _close_window(qapp, window)


def test_disabling_auto_fingerprints_cancels_running_job_and_persists(
    monkeypatch, qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.bin", b"alpha")
    context = bootstrap(home, console_log=False)
    # Seed config.json so the failed save can be checked against the saved default.
    context.settings_store.save(context.settings)
    window = MainWindow(context)
    window._fingerprints = _BlockingFingerprintIndex()
    fake = window._fingerprints
    warnings: list[str] = []

    def capture_present(self, error, **kwargs):
        result = self.describe(error, message_key=kwargs.get("message_key"))
        warnings.append(result.message)
        return result

    monkeypatch.setattr(ErrorPresenter, "present", capture_present)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window, 10.0) is True
        # The mixed scan and fingerprint refresh share the heavy_disk slot, so
        # keep pumping the event loop while the queued job is dispatched.
        assert _wait_until(qapp, fake.started.is_set, timeout=5.0) is True
        assert window._task_center.fingerprint_active is True
        assert window._fingerprint_progress == (0, 0)

        assert window.set_auto_build_fingerprints(False) is True
        assert _wait_until(qapp, lambda: not window._task_center.fingerprint_active) is True
        assert fake.cancelled.is_set() is True
        assert fake.returned.is_set() is True
        assert warnings == []
        assert window._settings.auto_build_fingerprints is False
        assert context.settings.auto_build_fingerprints is False
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["auto_build_fingerprints"] is False
        assert saved["schema_version"] == 13
        report = window._last_fingerprint_report
        assert report is not None and report.cancelled is True
        assert window._fingerprint_progress is None
        # A cancelled run is reported through the activity history, not the
        # single-line status (wait for the parallel full-text index run).
        assert _wait_text_index_idle(qapp, window) is True
        assert window._scan_status_label.text() == ""

        # Turning it back on while idle starts a real refresh right away.
        window._fingerprints = context.fingerprints
        assert window.set_auto_build_fingerprints(True) is True
        assert _wait_until(qapp, lambda: _fingerprints_done(context, window, 1)) is True
        report = window._last_fingerprint_report
        assert report is not None and report.succeeded == 1 and report.failed == 0
        assert _wait_text_index_idle(qapp, window) is True
        assert window._scan_status_label.text() == ""
    finally:
        _close_window(qapp, window)


def test_settings_dialog_auto_fingerprint_checkbox_updates_setting_and_config(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.bin", b"alpha")
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    dialog = None
    try:
        assert wait_for_scan(window, 10.0) is True
        assert _wait_until(qapp, lambda: _fingerprints_done(context, window, 1)) is True
        dialog = SettingsDialog(context, window)
        dialog.show()
        qapp.processEvents()
        checkbox = dialog._auto_fingerprints_checkbox
        assert checkbox.objectName() == "settingsCheck"
        assert checkbox.isChecked() is True
        assert checkbox.text() == "扫描后自动建立指纹索引（默认开启）"
        assert checkbox.toolTip() == (
            "扫描后在后台为新增或变化的条目建立指纹；不会修改媒体文件。"
            "关闭后仍可在「文件与目录体检」中手动更新。"
        )

        window.set_language("en")
        qapp.processEvents()
        assert (
            checkbox.text()
            == "Build fingerprint index automatically after scanning (on by default)"
        )
        assert checkbox.toolTip() == (
            "After a scan, fingerprints for new or changed items are built in the background. "
            "Media files are only read. When off, you can still update them manually in "
            "File & folder check."
        )
        window.set_language("zh_CN")
        qapp.processEvents()

        checkbox.setChecked(False)
        qapp.processEvents()
        assert window._settings.auto_build_fingerprints is False
        assert context.settings.auto_build_fingerprints is False
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["auto_build_fingerprints"] is False
        assert saved["schema_version"] == 13
        assert checkbox.isChecked() is False

        checkbox.setChecked(True)
        qapp.processEvents()
        assert window._settings.auto_build_fingerprints is True
        assert context.settings.auto_build_fingerprints is True
        assert (
            json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))[
                "auto_build_fingerprints"
            ]
            is True
        )
        assert _wait_until(qapp, lambda: not window._task_center.fingerprint_active) is True
        qapp.processEvents()
    finally:
        if dialog is not None:
            dialog.close()
            qapp.processEvents()
        _close_window(qapp, window)


def test_auto_fingerprints_checkbox_reverts_when_save_fails(
    monkeypatch, qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.bin", b"alpha")
    context = bootstrap(home, console_log=False)
    # Seed config.json so the failed save can be checked against the saved default.
    context.settings_store.save(context.settings)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    dialog = None
    warnings: list[str] = []

    def capture_present(self, error, **kwargs):
        result = self.describe(error, message_key=kwargs.get("message_key"))
        warnings.append(result.message)
        return result

    monkeypatch.setattr(ErrorPresenter, "present", capture_present)
    try:
        assert wait_for_scan(window, 10.0) is True
        assert _wait_until(qapp, lambda: not window._task_center.fingerprint_active) is True
        dialog = SettingsDialog(context, window)
        dialog.show()
        qapp.processEvents()
        checkbox = dialog._auto_fingerprints_checkbox
        assert checkbox.isChecked() is True

        def fail_save(_settings):
            raise OSError("read only")

        monkeypatch.setattr(window._settings_store, "save", fail_save)
        checkbox.setChecked(False)
        qapp.processEvents()

        # The failed save leaves the persisted setting unchanged and the box checked.
        assert checkbox.isChecked() is True
        assert window._settings.auto_build_fingerprints is True
        assert context.settings.auto_build_fingerprints is True
        assert window._settings_ctl.last_error_key == "error.save_auto_fingerprints"
        assert warnings == ["无法把自动指纹设置保存到本机。请检查安装目录是否可写。"]
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["auto_build_fingerprints"] is True
    finally:
        if dialog is not None:
            dialog.close()
            qapp.processEvents()
        _close_window(qapp, window)


def test_closing_import_preview_and_maintenance_dialogs_starts_auto_fingerprints(
    monkeypatch, qapp, tmp_path: Path, wait_for_scan
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window, 10.0) is True
        assert _wait_until(qapp, lambda: not window._task_center.fingerprint_active) is True
        assert _fingerprint_rows(context.database) == []

        folder = home / "imported-games"
        _write(folder / "Imported Game" / "Game.exe", b"imported")

        class FakeImportPreviewDialog:
            def __init__(self, context_arg, parent) -> None:
                assert context_arg is context and parent is window

            def exec(self) -> int:
                # The dialog calls library.scan directly; TaskCenter never sees it.
                root = context.library.add_root("games", folder)
                context.library.scan(root_ids=[root.id])
                return 0

        monkeypatch.setattr(main_window_module, "ImportPreviewDialog", FakeImportPreviewDialog)
        window._import_preview_action.trigger()
        qapp.processEvents()
        imported = next(
            item for item in context.library.list_items("games") if item.name == "Imported Game"
        )
        assert _wait_until(qapp, lambda: _fingerprints_done(context, window, 1)) is True
        assert context.fingerprints.get_fingerprint(imported.id) is not None

        other_folder = home / "maintenance-games"
        _write(other_folder / "Maintenance Game" / "Game.exe", b"maintenance")

        class FakeMaintenanceDialog:
            def __init__(self, context_arg, parent) -> None:
                assert context_arg is context and parent is window

            def exec(self) -> int:
                root = context.library.add_root("games", other_folder)
                context.library.scan(root_ids=[root.id])
                return 0

        monkeypatch.setattr(main_window_module, "MaintenanceDialog", FakeMaintenanceDialog)
        window._maintenance_action.trigger()
        qapp.processEvents()
        maintained = next(
            item for item in context.library.list_items("games") if item.name == "Maintenance Game"
        )
        assert _wait_until(qapp, lambda: _fingerprints_done(context, window, 2)) is True
        assert context.fingerprints.get_fingerprint(maintained.id) is not None
        assert window._fingerprint_error is None
        report = window._last_fingerprint_report
        assert report is not None and report.succeeded == 1 and report.failed == 0
        assert report.candidates == 1 and report.skipped == 1
        assert window._scan_status_label.text() == ""
    finally:
        _close_window(qapp, window)
