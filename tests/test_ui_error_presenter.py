"""U7 ErrorPresenter contract, safe details, and migrated-surface guards."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from media_library.backup import BackupError
from media_library.errors import APP_ERROR_MESSAGE_KEYS, ErrorInfo
from media_library.i18n import load_catalogs
from media_library.ui.features.common.error_presenter import (
    ErrorAction,
    ErrorDialogRequest,
    ErrorPresenter,
    ErrorScope,
    build_error_box,
)


def _translator(language: str = "zh_CN"):
    catalogs = load_catalogs()

    def translate(key: str, **values: object) -> str:
        template = catalogs[language][key]
        return template.format(**values) if values else template

    return translate


def test_presenter_describe_localizes_and_sanitizes_raw_error() -> None:
    translate = _translator("zh_CN")
    presenter = ErrorPresenter(translate)
    error = BackupError("disk full token=topsecret at C:\\Users\\me\\Private Library\\library.db")

    presentation = presenter.describe(
        error,
        message_key="settings.storage.backup_failed",
    )

    assert presentation.info.code == "backup_failed"
    assert presentation.message.startswith("数据库备份失败：")
    assert "<redacted>" in presentation.message
    assert "<path>" in presentation.message
    for forbidden in ("topsecret", "C:\\Users", "Private Library"):
        assert forbidden not in presentation.message
        assert forbidden not in presentation.detail
    assert presentation.scope is ErrorScope.INLINE
    assert presentation.action is ErrorAction.NONE


def test_dialog_scope_exposes_actions_and_invokes_retry_or_cancel(
    qapp: QApplication,
) -> None:
    calls: list[str] = []
    requests: list[ErrorDialogRequest] = []
    selected = [ErrorAction.RETRY]

    def runner(request: ErrorDialogRequest) -> ErrorAction:
        requests.append(request)
        return selected[0]

    presenter = ErrorPresenter(_translator("en"), dialog_runner=runner)
    parent = QWidget()
    try:
        retry_result = presenter.present(
            RuntimeError("raw token=secret C:\\Users\\me\\x.db"),
            parent=parent,
            title="Backup failed",
            message_key="settings.storage.backup_failed",
            retry=lambda: calls.append("retry"),
            cancel=lambda: calls.append("cancel"),
        )
    finally:
        parent.deleteLater()

    assert retry_result.action is ErrorAction.RETRY
    assert calls == ["retry"]
    assert len(requests) == 1
    request = requests[0]
    assert request.title == "Backup failed"
    assert request.retry_available is True
    assert request.cancel_available is True
    assert request.detail
    assert "secret" not in request.message
    assert "secret" not in request.detail
    assert "C:\\Users" not in request.message

    calls.clear()
    selected[0] = ErrorAction.CANCEL
    cancel_result = presenter.present(
        ErrorInfo(code="import_preview_failed", message_key="error.app.import"),
        title="Import failed",
        retry=lambda: calls.append("retry"),
        cancel=lambda: calls.append("cancel"),
    )
    assert cancel_result.action is ErrorAction.CANCEL
    assert calls == ["cancel"]

    calls.clear()
    selected[0] = ErrorAction.NONE
    dismiss_result = presenter.present(
        ErrorInfo(code="reader_failed", message_key="error.app.reader"),
        title="Read failed",
        retry=lambda: calls.append("retry"),
        cancel=lambda: calls.append("cancel"),
    )
    assert dismiss_result.action is ErrorAction.NONE
    assert calls == []


def test_build_error_box_sets_accessibility_plain_text_details_and_focus(
    qapp: QApplication,
) -> None:
    request = ErrorDialogRequest(
        parent=None,
        title="Operation failed",
        message="The operation failed with token=secret",
        detail="failed at <path>",
        retry_available=True,
        cancel_available=True,
    )
    box = build_error_box(request)
    try:
        assert isinstance(box, QMessageBox)
        assert box.windowTitle() == "Operation failed"
        assert box.text() == "The operation failed with token=secret"
        assert box.textFormat() == Qt.TextFormat.PlainText
        assert box.accessibleName() == "Operation failed"
        assert box.accessibleDescription() == "The operation failed with token=secret"
        assert box.detailedText() == "failed at <path>"
        actions = {
            button.property("errorAction")
            for button in box.buttons()
            if button.property("errorAction") is not None
        }
        assert actions == {"retry", "cancel"}
        default_button = box.defaultButton()
        assert default_button is not None
        assert default_button.property("errorAction") == "retry"
        assert default_button.isDefault()
    finally:
        box.deleteLater()
        qapp.processEvents()


def test_inline_and_status_scopes_write_without_opening_a_dialog() -> None:
    requests: list[ErrorDialogRequest] = []
    presenter = ErrorPresenter(
        _translator("ja"),
        dialog_runner=lambda request: requests.append(request) or ErrorAction.NONE,
    )
    inline_messages: list[str] = []
    status_messages: list[str] = []

    inline = presenter.present(
        AppErrorValue(),
        scope=ErrorScope.INLINE,
        title="unused",
        target=inline_messages.append,
    )
    status = presenter.present(
        AppErrorValue(),
        scope=ErrorScope.STATUS,
        title="unused",
        target=status_messages.append,
    )

    assert requests == []
    assert inline.scope is ErrorScope.INLINE
    assert status.scope is ErrorScope.STATUS
    assert inline_messages == [inline.message]
    assert status_messages == [status.message]
    assert "secret" not in inline.message
    assert "secret" not in status.message


class AppErrorValue(RuntimeError):
    def __init__(self) -> None:
        super().__init__("raw token=secret at C:\\Users\\me\\private.bin")


def test_all_error_keys_and_operation_wrappers_exist_in_three_locales() -> None:
    catalogs = load_catalogs()
    wrappers = (
        "settings.storage.backup_failed",
        "settings.storage.full_backup_failed",
        "settings.storage.full_restore_failed",
        "settings.storage.export_failed",
        "settings.storage.import_metadata_failed",
        "settings.storage.diagnostics_failed",
        "settings.fulltext.status.failed",
        "import_preview.analyze_failed",
        "import_preview.import_failed",
        "player.load_error",
        "game.launch.failed_message",
        "inbox.move.plan_failed",
        "image.load_error",
        "reader.error_message",
    )
    for language, catalog in catalogs.items():
        for key in (*APP_ERROR_MESSAGE_KEYS, *wrappers):
            assert catalog.get(key, "").strip(), (language, key)
        presenter = ErrorPresenter(_translator(language))
        presentation = presenter.describe(
            BackupError("raw token=secret at C:\\Users\\me\\secret.db"),
            message_key="settings.storage.backup_failed",
        )
        assert presentation.message.strip()
        assert "secret" not in presentation.message
        assert "C:\\Users" not in presentation.message


def test_migrated_error_paths_do_not_embed_raw_exceptions() -> None:
    ui_root = Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui"
    migrated = (
        "settings_dialog_storage.py",
        "settings_dialog_actions.py",
        "main_window.py",
        "main_window_actions.py",
        "main_window_detail.py",
        "main_window_games.py",
        "main_window_fulltext.py",
        "reader_dialog.py",
        "image_viewer.py",
        "update_check_dialog.py",
        "import_preview_dialog.py",
        "features/images/image_page.py",
    )
    raw_exception = re.compile(r"(?<!sanitize_error_detail\()str\(exc\)")
    for relative in migrated:
        source = (ui_root / relative).read_text(encoding="utf-8")
        assert "detail=str(exc)" not in source, relative
        assert raw_exception.search(source) is None, relative
    games_source = (ui_root / "main_window_games.py").read_text(encoding="utf-8")
    assert 'message_key="game.launch.failed_message"' in games_source
    assert "retry=lambda: self._launch_game_item(item)" in games_source
