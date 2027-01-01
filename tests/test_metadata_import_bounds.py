"""S4 regression tests: bounded metadata JSON import and background UI handling."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from media_library import backup as backup_module
from media_library.app import bootstrap
from media_library.backup import BackupError
from media_library.ui.main_window import MainWindow
from media_library.ui.settings_dialog import SettingsDialog


def _pump_until(qapp: QApplication, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def _minimal_payload(**tables: object) -> dict[str, object]:
    merged = {"library_items": [], **tables}
    return {
        "format": "media-library-metadata",
        "version": 2,
        "exported_at": "2026-12-28T00:00:00+00:00",
        "tables": merged,
    }


def _write_payload(tmp_path: Path, name: str, payload: object) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _assert_boundary_error(excinfo: pytest.ExceptionInfo[BackupError], code: str) -> None:
    assert getattr(excinfo.value, "code", None) == code
    assert str(excinfo.value)


def test_metadata_import_rejects_oversized_file_before_parsing(tmp_path: Path, monkeypatch) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    monkeypatch.setattr(backup_module, "MAX_METADATA_IMPORT_FILE_BYTES", 64)
    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"{" * 200)

    with pytest.raises(BackupError) as excinfo:
        context.backup_service.preview_metadata_import(oversized)
    _assert_boundary_error(excinfo, "metadata_import_too_large")
    assert "too large" in str(excinfo.value)


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        (
            lambda payload: payload.update({"extra": [[[[[[[[[[["deep"]]]]]]]]]]]}),
            "metadata_import_invalid_structure",
        ),
        (
            lambda payload: payload["tables"].update({"library_roots": {"bad": 1}}),
            "metadata_import_invalid_structure",
        ),
        (
            lambda payload: payload["tables"].update({"library_items": ["not-a-row"]}),
            "metadata_import_invalid_structure",
        ),
        (
            lambda payload: payload["tables"].update({"library_items": [{"id": [1, 2]}]}),
            "metadata_import_invalid_structure",
        ),
    ],
)
def test_metadata_import_rejects_bad_structure_depth_and_row_types(
    tmp_path: Path, mutate, expected_code: str
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    payload = _minimal_payload()
    mutate(payload)
    source = _write_payload(tmp_path, "invalid.json", payload)

    with pytest.raises(BackupError) as excinfo:
        context.backup_service.import_metadata(source)
    _assert_boundary_error(excinfo, expected_code)


def test_metadata_import_rejects_excessive_rows(tmp_path: Path, monkeypatch) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    monkeypatch.setattr(backup_module, "MAX_METADATA_IMPORT_ROWS_PER_TABLE", 2)
    source = _write_payload(
        tmp_path,
        "rows.json",
        _minimal_payload(
            library_items=[
                {"id": 1, "relative_path": "a"},
                {"id": 2, "relative_path": "b"},
                {"id": 3, "relative_path": "c"},
            ]
        ),
    )

    with pytest.raises(BackupError) as excinfo:
        context.backup_service.preview_metadata_import(source)
    _assert_boundary_error(excinfo, "metadata_import_too_many_rows")
    assert "too many rows" in str(excinfo.value)


def test_metadata_import_rejects_excessive_row_fields(tmp_path: Path, monkeypatch) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    monkeypatch.setattr(backup_module, "MAX_METADATA_IMPORT_FIELDS_PER_ROW", 2)
    source = _write_payload(
        tmp_path,
        "fields.json",
        _minimal_payload(
            library_items=[{"id": 1, "relative_path": "a", "name": "A"}],
        ),
    )

    with pytest.raises(BackupError) as excinfo:
        context.backup_service.preview_metadata_import(source)
    _assert_boundary_error(excinfo, "metadata_import_invalid_structure")


def test_metadata_import_rejects_long_field_and_value(tmp_path: Path, monkeypatch) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    monkeypatch.setattr(backup_module, "MAX_METADATA_IMPORT_FIELD_CHARS", 8)
    monkeypatch.setattr(backup_module, "MAX_METADATA_IMPORT_VALUE_CHARS", 16)

    long_value = _write_payload(
        tmp_path,
        "long-value.json",
        _minimal_payload(library_items=[{"id": 1, "name": "x" * 17}]),
    )
    with pytest.raises(BackupError) as excinfo:
        context.backup_service.preview_metadata_import(long_value)
    _assert_boundary_error(excinfo, "metadata_import_value_too_long")

    long_field = _write_payload(
        tmp_path,
        "long-field.json",
        _minimal_payload(
            item_metadata_fields=[
                {
                    "item_id": 1,
                    "field": "metadata-field",
                    "origin": "manual",
                    "value": "ok",
                }
            ]
        ),
    )
    with pytest.raises(BackupError) as excinfo:
        context.backup_service.import_metadata(long_field)
    _assert_boundary_error(excinfo, "metadata_import_value_too_long")


def test_metadata_import_keeps_normal_export_round_trip(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    exported = context.backup_service.export_metadata()

    preview = context.backup_service.preview_metadata_import(exported)
    result = context.backup_service.import_metadata(exported)

    assert preview.matched_items == 0
    assert preview.conflicts == ()
    assert result.applied_fields == 0
    assert result.skipped_conflicts == 0
    assert result.changed_item_ids == ()


def test_settings_metadata_import_error_is_reported_and_controls_recover(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    dialog._show_section("storage")
    qapp.processEvents()
    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"{" * 200)
    monkeypatch.setattr(backup_module, "MAX_METADATA_IMPORT_FILE_BYTES", 64)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(oversized), ""),
    )
    questions: list[object] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: questions.append(args) or QMessageBox.StandardButton.No,
    )
    try:
        dialog._import_metadata_button.click()
        assert _pump_until(qapp, lambda: "导入元数据失败" in dialog._storage_status_label.text())
        assert "too large" in dialog._storage_status_label.text()
        assert questions == []
        assert dialog._import_metadata_button.isEnabled()
        assert dialog._backup_button.isEnabled()
        assert not dialog._storage_busy
    finally:
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_settings_metadata_import_rejects_duplicate_submission(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    dialog._show_section("storage")
    qapp.processEvents()
    source = _write_payload(tmp_path, "valid.json", _minimal_payload())
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(source), ""),
    )
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def slow_preview(_path: Path):
        calls.append(threading.get_ident())
        started.set()
        release.wait(timeout=3.0)
        return object()

    monkeypatch.setattr(context.backup_service, "preview_metadata_import", slow_preview)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.No,
    )
    try:
        dialog._on_import_metadata_clicked_async()
        assert started.wait(timeout=2.0)
        dialog._on_import_metadata_clicked_async()
        assert len(calls) == 1
        assert dialog._storage_busy is True
        scope = dialog._storage_scope
        assert scope is not None and scope.active_keys()
        dialog.close()
        qapp.processEvents()
        assert scope.closed is False
        assert scope.active_keys()
        release.set()
        assert _pump_until(qapp, lambda: not scope.manager.active_keys())
        qapp.processEvents()
        assert scope.closed is False
        dialog.close()
        qapp.processEvents()
        assert scope.closed is True
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()
