"""Contracts for typed application errors, safe details, and boundary DTOs."""

from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

from media_library.backup import BackupError
from media_library.boundary_contracts import (
    IndexOutcome,
    OpenRequest,
    ScanOutcome,
    SelectionRequest,
    WorkerResult,
)
from media_library.errors import (
    APP_ERROR_MESSAGE_KEYS,
    AppError,
    ErrorInfo,
    format_error_for_user,
    sanitize_error_detail,
    to_app_error,
)
from media_library.i18n import load_catalogs
from media_library.import_models import ImportPreviewError
from media_library.maintenance_common import MaintenanceError
from media_library.moving import MoveError
from media_library.reader_models import ReaderError
from media_library.tasks.boundary import TaskScope
from media_library.tasks.jobs import JobManager, JobSpec
from media_library.ui.import_preview_dialog import ImportPreviewWorker
from media_library.ui.settings_dialog_storage import SettingsStorageMixin
from media_library.update_check import UpdateCheckError


def _pump_until(qapp: QApplication, predicate, *, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def test_app_error_fields_serialization_and_sanitization() -> None:
    cause = OSError("raw cause token=cause-secret")
    error = AppError(
        "backup_failed",
        "error.app.backup",
        message_params={
            "path": "C:\\Users\\me\\Private Library\\a.db",
            "count": 2,
            "flag": True,
        },
        detail="failed token=topsecret at C:\\Users\\me\\Private Library\\a.db",
        retryable=True,
        cause=cause,
    )

    assert error.code == "backup_failed"
    assert error.message_key == "error.app.backup"
    assert error.retryable is True
    assert error.cause is cause
    assert error.__cause__ is cause
    assert error.message_params["path"] == "<path>"
    assert error.message_params["count"] == 2
    assert error.details["flag"] is True
    assert "topsecret" not in error.detail
    assert "C:\\Users" not in error.detail
    assert "topsecret" not in str(error)
    assert "C:\\Users" not in str(error)

    payload = error.to_dict()
    assert payload["code"] == "backup_failed"
    assert payload["message_key"] == "error.app.backup"
    assert payload["retryable"] is True
    assert payload["cause_type"] == "OSError"
    assert "topsecret" not in json.dumps(payload, ensure_ascii=False)
    assert "C:\\Users" not in json.dumps(payload, ensure_ascii=False)

    restored = AppError.from_dict(payload)
    assert restored.code == error.code
    assert restored.message_key == error.message_key
    assert restored.message_params == error.message_params
    assert restored.detail == error.detail
    assert restored.retryable is True
    assert restored.cause is None

    info = error.info
    assert isinstance(info, ErrorInfo)
    assert info.code == error.code
    assert info.message_key == error.message_key
    assert info.detail == error.detail
    assert info.to_dict() == payload
    assert ErrorInfo.from_dict(info.to_dict()) == info


def test_legacy_errors_adapt_without_changing_their_public_types() -> None:
    backup = BackupError(
        "Metadata import file is too large: C:\\Users\\me\\secret.json token=abc123",
        code="metadata_import_too_large",
    )
    assert isinstance(backup, RuntimeError)
    assert backup.code == "metadata_import_too_large"
    assert "too large" in str(backup)
    adapted_backup = to_app_error(backup)
    assert adapted_backup.code == "metadata_import_too_large"
    assert adapted_backup.message_key == "error.app.metadata_import.too_large"
    assert adapted_backup.retryable is False
    assert "abc123" not in adapted_backup.detail
    assert "C:\\Users" not in adapted_backup.detail
    assert type(backup).__name__ == "BackupError"

    move = MoveError("destination C:\\Users\\me\\x is locked token=move-secret")
    adapted_move = to_app_error(move)
    assert isinstance(move, RuntimeError)
    assert adapted_move.code == "move_failed"
    assert adapted_move.message_key == "error.app.move"
    assert adapted_move.retryable is True
    assert "move-secret" not in adapted_move.detail
    assert "C:\\Users" not in adapted_move.detail

    maintenance = to_app_error(MaintenanceError("undo failed C:\\Users\\me\\x token=u-secret"))
    assert maintenance.code == "move_failed"
    assert maintenance.message_key == "error.app.move"
    assert "u-secret" not in maintenance.detail
    assert "C:\\Users" not in maintenance.detail

    reader = ReaderError("cannot open C:\\Users\\me\\book.epub token=reader-secret")
    adapted_reader = to_app_error(reader)
    assert isinstance(reader, Exception)
    assert adapted_reader.code == "reader_failed"
    assert adapted_reader.message_key == "error.app.reader"
    assert adapted_reader.retryable is False
    assert "reader-secret" not in adapted_reader.detail
    assert "C:\\Users" not in adapted_reader.detail

    import_error = ImportPreviewError("The source folder does not exist: C:\\Users\\me\\src")
    adapted_import = to_app_error(import_error)
    assert adapted_import.code == "import_preview_failed"
    assert adapted_import.message_key == "error.app.import"
    assert adapted_import.retryable is False
    assert "C:\\Users" not in adapted_import.detail

    network = UpdateCheckError("network", "https://user:pass@example.com/release")
    adapted_network = to_app_error(network)
    assert adapted_network.code == "network"
    assert adapted_network.message_key == "update.error.network"
    assert adapted_network.retryable is True
    assert "user:pass" not in adapted_network.detail

    timeout = to_app_error(UpdateCheckError("timeout", "raw"))
    assert timeout.message_key == "update.error.timeout"
    assert timeout.retryable is True

    http_503 = to_app_error(UpdateCheckError("http", "503"))
    assert http_503.message_key == "update.error.http"
    assert http_503.message_params["status"] == "503"
    assert http_503.retryable is True

    http_404 = to_app_error(UpdateCheckError("http", "404"))
    assert http_404.retryable is False

    invalid = to_app_error(UpdateCheckError("invalid_response", "bad C:\\Users\\me\\x token=t"))
    assert invalid.message_key == "update.error.invalid_response"
    assert invalid.retryable is False
    assert "C:\\Users" not in invalid.detail
    assert "token=t" not in invalid.detail

    unavailable = to_app_error(UpdateCheckError("unavailable", ""))
    assert unavailable.message_key == "update.error.unavailable"
    assert unavailable.retryable is False

    permission = to_app_error(PermissionError("denied C:\\Users\\me\\secret"))
    assert permission.code == "permission_denied"
    assert permission.message_key == "error.app.permission"
    assert permission.retryable is False
    assert "C:\\Users" not in permission.detail

    unexpected = to_app_error(ValueError("boom at C:\\Users\\me\\secret token=abc"))
    assert unexpected.code == "unexpected"
    assert unexpected.message_key == "error.app.unexpected"
    assert unexpected.retryable is False
    assert "C:\\Users" not in unexpected.detail
    assert "abc" not in unexpected.detail


def test_error_message_keys_exist_in_all_three_locales_and_render_safely() -> None:
    catalogs = load_catalogs()
    languages = ("zh_CN", "en", "ja")
    assert APP_ERROR_MESSAGE_KEYS
    for key in APP_ERROR_MESSAGE_KEYS:
        for language in languages:
            text = catalogs[language].get(key, "")
            assert text.strip(), (language, key)

    def translate_for(language: str):
        def translate(key: str, **values: object) -> str:
            template = catalogs[language][key]
            return template.format(**values) if values else template

        return translate

    for language in languages:
        translate = translate_for(language)
        message = format_error_for_user(
            ReaderError("token=secret at C:\\Users\\me\\book.epub"),
            translate,
            message_key="reader.error_message",
        )
        assert "secret" not in message
        assert "C:\\Users" not in message
        assert "<path>" in message

        backup_message = format_error_for_user(
            BackupError("disk full"),
            translate,
            message_key="settings.storage.backup_failed",
        )
        assert "disk full" in backup_message

        localized = format_error_for_user(
            UpdateCheckError("network", "https://user:pass@example.com/x"),
            translate,
        )
        assert localized == catalogs[language]["update.error.network"]


def test_boundary_dtos_are_frozen_and_json_serializable() -> None:
    error = AppError("reader_failed", "error.app.reader", detail="secret token=abc")
    open_request = OpenRequest(
        target="reader",
        action="open",
        item_id=7,
        relative_path="book.epub",
        category="anime",
    )
    selection_request = SelectionRequest(item_ids=(1, 3, 5), category="games", query="demo")
    scan = ScanOutcome(added=2, updated=1, skipped=3, failed=0)
    index = IndexOutcome(indexed=4, skipped=1, failed=1, error=error.info)
    worker = WorkerResult(ok=False, error=error.info, cancelled=False, progress=2, total=5)

    for value in (open_request, selection_request, scan, index, worker):
        payload = value.to_dict()
        json.dumps(payload, ensure_ascii=False)
        assert payload["kind"]

    assert "abc" not in json.dumps(worker.to_dict(), ensure_ascii=False)
    assert worker.to_dict()["error"]["message_key"] == "error.app.reader"
    assert scan.to_dict()["added"] == 2
    assert open_request.to_dict()["target"] == "reader"
    assert selection_request.to_dict()["item_ids"] == [1, 3, 5]

    for value in (open_request, selection_request, scan, index, worker):
        field_name = next(iter(value.__dataclass_fields__))
        try:
            setattr(value, field_name, None)
        except Exception as exc:  # frozen dataclass raises FrozenInstanceError
            assert type(exc).__name__ == "FrozenInstanceError"
        else:  # pragma: no cover - a mutable DTO breaks the contract
            raise AssertionError(f"{type(value).__name__} must be frozen")


def test_task_scope_carries_structured_sanitized_failure_info(qapp: QApplication) -> None:
    manager = JobManager()
    scope = TaskScope(manager)
    legacy_failures: list[tuple[str, str]] = []
    structured_failures: list[tuple[str, object]] = []
    scope.failed.connect(lambda key, error: legacy_failures.append((key, error)))
    scope.failed_info.connect(lambda key, info: structured_failures.append((key, info)))
    try:

        def failing(_ctx) -> None:
            raise BackupError(
                "restore failed at C:\\Users\\me\\Private\\library.db token=scope-secret",
                code="restore_failed",
            )

        assert scope.submit(JobSpec("b5.failure", "test", failing)) is True
        assert _pump_until(
            qapp,
            lambda: len(legacy_failures) == 1 and len(structured_failures) == 1,
        )
        legacy_key, legacy_text = legacy_failures[0]
        assert legacy_key == "b5.failure"
        assert "scope-secret" not in legacy_text
        assert "C:\\Users" not in legacy_text
        structured_key, info = structured_failures[0]
        assert structured_key == "b5.failure"
        assert isinstance(info, ErrorInfo)
        assert info.code == "restore_failed"
        assert info.message_key == "error.app.backup"
        assert "scope-secret" not in info.detail
        assert "C:\\Users" not in info.detail
    finally:
        scope.close()
        manager.shutdown(timeout_ms=1000)
        qapp.processEvents()


def test_import_preview_worker_sanitizes_failure_before_crossing_signal(
    qapp: QApplication, tmp_path: Path
) -> None:
    messages: list[str] = []
    worker = ImportPreviewWorker(
        str(tmp_path / "private" / "missing token=worker-secret"),
        "games",
        object(),
    )
    worker.signals.failed.connect(messages.append)
    worker.run()
    qapp.processEvents()
    assert len(messages) == 1
    message = messages[0]
    assert message
    assert "worker-secret" not in message
    assert "private" not in message.lower()
    assert "<path>" in message


def test_sanitize_error_detail_redacts_bearer_credentials_and_paths() -> None:
    detail = sanitize_error_detail(
        "Authorization: Bearer abc.def.ghi https://user:pass@example.com/x "
        "\\\\server\\share\\file C:\\Users\\me\\Secret Title\\a.bin /home/me/secret"
    )
    for forbidden in (
        "abc.def.ghi",
        "user:pass",
        "\\\\server",
        "C:\\Users",
        "Secret Title",
        "/home/me",
    ):
        assert forbidden not in detail
    assert "<redacted>" in detail
    assert "<path>" in detail


def test_settings_storage_failure_formats_sanitized_detail_with_localized_wrapper() -> None:
    catalogs = load_catalogs()

    class DummyDialog:
        _storage_pending = {
            "settings.storage.backup": (
                lambda _result: None,
                "settings.storage.backup_failed",
                "backup_database",
            )
        }
        statuses: list[str] = []
        busy_states: list[bool] = []

        def _set_storage_busy(self, busy: bool) -> None:
            self.busy_states.append(busy)

        def _set_storage_status(self, text: str) -> None:
            self.statuses.append(text)

        def _t(self, key: str, **values: object) -> str:
            return catalogs["zh_CN"][key].format(**values)

    dummy = DummyDialog()
    SettingsStorageMixin._on_storage_task_failed_info(
        dummy,
        "settings.storage.backup",
        ErrorInfo(
            code="backup_failed",
            message_key="error.app.backup",
            detail="failed token=ui-secret C:\\Users\\me\\Private\\library.db",
            retryable=False,
        ),
    )
    assert dummy.statuses
    message = dummy.statuses[-1]
    assert message.startswith("数据库备份失败：")
    assert "ui-secret" not in message
    assert "C:\\Users" not in message
    assert "<redacted>" in message
    assert "<path>" in message
    assert dummy.busy_states == [False]
    assert dummy._storage_pending == {}
