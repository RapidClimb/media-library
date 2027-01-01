"""Typed application error contract shared by services, tasks, and UI.

Legacy domain exceptions (``BackupError``, ``MoveError``, ``ReaderError`` and
friends) are defined here as part of the leaf error contract and re-exported
by their former service modules, so existing import paths and exception types
stay compatible without the contract importing domain services.
:func:`to_app_error` adapts them, plus common OS/network failures, into a
stable :class:`AppError` carrying a machine code, localization key/parameters,
sanitized technical detail, a ``retryable`` hint, and the original cause.

The module is deliberately UI-free: it imports no Qt objects so worker threads
and model tests can use it without an application instance.  Paths, URL
user-info, and credential-looking values never leave :func:`sanitize_error_detail`
unredacted.
"""

from __future__ import annotations

import errno
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

MAX_ERROR_DETAIL = 160
_URL_USERINFO_RE = re.compile(r"://[^/\s@]+@")
_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\r\n\"'<>|]+")
_UNC_PATH_RE = re.compile(r"\\\\[^\s\"'<>|]+")
_POSIX_PATH_RE = re.compile(r"(?<![\w:])/(?:[^\s/\"'<>]+/)*[^\s/\"'<>]*")
_CREDENTIAL_RE = re.compile(
    r"(?i)(token|password|passwd|secret|api[_-]?key|authorization|cookie|session)"
    r"\s*[=:]\s*(?:(?:bearer|basic)\s+)?[^\s,;]+"
)

ERROR_MESSAGE_KEYS: dict[str, str] = {
    "unexpected": "error.app.unexpected",
    "permission_denied": "error.app.permission",
    "not_found": "error.app.not_found",
    "disk_full": "error.app.disk_full",
    "network_error": "error.app.network",
    "timeout": "error.app.timeout",
    "io_error": "error.app.io",
    "database_unavailable": "error.app.database",
    "cancelled": "error.app.cancelled",
    "backup_failed": "error.app.backup",
    "move_failed": "error.app.move",
    "import_preview_failed": "error.app.import",
    "reader_failed": "error.app.reader",
    "metadata_import_too_large": "error.app.metadata_import.too_large",
    "metadata_import_invalid_structure": "error.app.metadata_import.invalid_structure",
    "metadata_import_too_many_rows": "error.app.metadata_import.too_many_rows",
    "metadata_import_value_too_long": "error.app.metadata_import.value_too_long",
    "metadata_import_read_failed": "error.app.metadata_import.read_failed",
}

APP_ERROR_MESSAGE_KEYS: tuple[str, ...] = tuple(dict.fromkeys(ERROR_MESSAGE_KEYS.values())) + (
    "update.error.http",
    "update.error.invalid_response",
    "update.error.network",
    "update.error.timeout",
    "update.error.unavailable",
    "update.error.unexpected",
    "update.error.unsupported_version",
)

_METADATA_IMPORT_CODES: dict[str, tuple[str, bool]] = {
    "metadata_import_too_large": ("error.app.metadata_import.too_large", False),
    "metadata_import_invalid_structure": ("error.app.metadata_import.invalid_structure", False),
    "metadata_import_too_many_rows": ("error.app.metadata_import.too_many_rows", False),
    "metadata_import_value_too_long": ("error.app.metadata_import.value_too_long", False),
    "metadata_import_read_failed": ("error.app.metadata_import.read_failed", True),
}

_UPDATE_ERROR_CODES = frozenset(
    {
        "network",
        "timeout",
        "http",
        "invalid_response",
        "unsupported_version",
        "unavailable",
        "unexpected",
    }
)


def sanitize_error_detail(error: object | None) -> str:
    """Strip paths and credential-looking values from a log/diagnostic excerpt."""
    text = str(error or "").strip()
    if not text:
        return ""
    text = _CREDENTIAL_RE.sub(r"\1=<redacted>", text)
    text = _URL_USERINFO_RE.sub("://<redacted>@", text)
    text = _WINDOWS_PATH_RE.sub("<path>", text)
    text = _UNC_PATH_RE.sub("<path>", text)
    text = _POSIX_PATH_RE.sub("<path>", text)
    text = " ".join(text.split())
    if len(text) > MAX_ERROR_DETAIL:
        text = text[: MAX_ERROR_DETAIL - 1].rstrip() + "…"
    return text


def _safe_param_value(value: object) -> object:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return str(value) if not math.isfinite(value) else value
    return sanitize_error_detail(value)


def _normalize_params(values: Mapping[str, object] | None) -> dict[str, object]:
    if not values:
        return {}
    return {str(key): _safe_param_value(value) for key, value in values.items()}


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """Serializable, safe error payload suitable for Qt signals and DTOs."""

    code: str = "unexpected"
    message_key: str = "error.app.unexpected"
    message_params: dict[str, object] = field(default_factory=dict)
    detail: str = ""
    retryable: bool = False
    cause_type: str | None = None

    def __post_init__(self) -> None:
        code = str(self.code or "unexpected").strip() or "unexpected"
        object.__setattr__(self, "code", code)
        object.__setattr__(
            self,
            "message_key",
            str(self.message_key or ERROR_MESSAGE_KEYS.get(code, "error.app.unexpected")),
        )
        object.__setattr__(self, "message_params", _normalize_params(self.message_params))
        object.__setattr__(self, "detail", sanitize_error_detail(self.detail))
        object.__setattr__(self, "retryable", bool(self.retryable))

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message_key": self.message_key,
            "message_params": dict(self.message_params),
            "detail": self.detail,
            "retryable": self.retryable,
            "cause_type": self.cause_type,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ErrorInfo:
        raw_code = payload.get("code")
        code = str(raw_code) if raw_code not in (None, "") else "unexpected"
        raw_key = payload.get("message_key")
        message_key = (
            str(raw_key)
            if raw_key not in (None, "")
            else ERROR_MESSAGE_KEYS.get(code, "error.app.unexpected")
        )
        raw_params = payload.get("message_params")
        params = _normalize_params(raw_params if isinstance(raw_params, Mapping) else None)
        raw_cause = payload.get("cause_type")
        return cls(
            code=code,
            message_key=message_key,
            message_params=params,
            detail=sanitize_error_detail(payload.get("detail", "")),
            retryable=bool(payload.get("retryable", False)),
            cause_type=str(raw_cause) if raw_cause not in (None, "") else None,
        )

    def user_message(self, translate: Callable[..., str], *, message_key: str | None = None) -> str:
        """Render this payload through a catalog translator without raw leaks."""
        return format_error_for_user(self, translate, message_key=message_key)


def format_error_for_user(
    error: BaseException | ErrorInfo | str | None,
    translate: Callable[..., str],
    *,
    message_key: str | None = None,
) -> str:
    """Render a localized, sanitized user-facing message for a failure.

    ``message_key`` lets an existing UI wrapper keep its operation-specific
    wording; the wrapper's ``{detail}`` placeholder receives only the
    sanitized technical excerpt.  Otherwise the payload's localized key is
    used.  U7's ErrorPresenter will build on this helper.
    """
    if isinstance(error, ErrorInfo):
        info = error
    elif isinstance(error, BaseException):
        info = to_app_error(error).info
    else:
        info = ErrorInfo(
            code="unexpected",
            message_key="error.app.unexpected",
            detail=sanitize_error_detail(error),
        )
    key = message_key or info.message_key
    params = dict(info.message_params)
    if "detail" in params:
        params["detail"] = sanitize_error_detail(params["detail"])
    elif info.detail:
        params["detail"] = info.detail
    return translate(key, **params)


class AppError(Exception):
    """Base typed failure with safe fields and localization metadata.

    Subclasses ``Exception`` so callers can catch it alongside existing
    failures; legacy domain exceptions are adapted through :func:`to_app_error`
    rather than re-parented, preserving their established public types/strings.
    """

    def __init__(
        self,
        code: str = "unexpected",
        message_key: str | None = None,
        *,
        message_params: Mapping[str, object] | None = None,
        details: Mapping[str, object] | None = None,
        detail: str = "",
        retryable: bool = False,
        cause: BaseException | None = None,
    ) -> None:
        self.code = str(code or "unexpected").strip() or "unexpected"
        self.message_key = str(
            message_key or ERROR_MESSAGE_KEYS.get(self.code, "error.app.unexpected")
        )
        raw_params = message_params if message_params is not None else details
        self.message_params = _normalize_params(raw_params)
        raw_detail = detail if detail else (str(cause) if cause is not None else "")
        self.detail = sanitize_error_detail(raw_detail)
        self.retryable = bool(retryable)
        self.cause = cause
        self._cause_type = type(cause).__name__ if cause is not None else None
        super().__init__(self.detail or self.code)
        if cause is not None:
            self.__cause__ = cause

    @property
    def details(self) -> dict[str, object]:
        """Alias kept for callers that prefer ``details`` over ``message_params``."""
        return dict(self.message_params)

    @property
    def cause_type(self) -> str | None:
        return self._cause_type

    @property
    def info(self) -> ErrorInfo:
        return ErrorInfo(
            code=self.code,
            message_key=self.message_key,
            message_params=dict(self.message_params),
            detail=self.detail,
            retryable=self.retryable,
            cause_type=self._cause_type,
        )

    def to_dict(self) -> dict[str, object]:
        return self.info.to_dict()

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> AppError:
        info = ErrorInfo.from_dict(payload)
        error = cls(
            info.code,
            info.message_key,
            message_params=info.message_params,
            detail=info.detail,
            retryable=info.retryable,
        )
        error._cause_type = info.cause_type
        return error

    def user_message(self, translate: Callable[..., str], *, message_key: str | None = None) -> str:
        return format_error_for_user(self.info, translate, message_key=message_key)


def _looks_retryable(text: str) -> bool:
    lowered = text.lower()
    return any(
        marker in lowered
        for marker in (
            "busy",
            "locked",
            "in use",
            "temporar",
            "timeout",
            "timed out",
            "try again",
            "connection reset",
            "network",
        )
    )


def _classify_update_error(error: BaseException) -> tuple[str, str, dict[str, object], str, bool]:
    raw_code = str(getattr(error, "code", "") or "unexpected")
    code = raw_code if raw_code in _UPDATE_ERROR_CODES else "unexpected"
    raw_detail = str(getattr(error, "detail", "") or "").strip()
    detail = sanitize_error_detail(raw_detail or str(error))
    if code == "network":
        return code, "update.error.network", {}, detail, True
    if code == "timeout":
        return code, "update.error.timeout", {}, detail, True
    if code == "http":
        status = sanitize_error_detail(raw_detail) or "?"
        retryable = False
        try:
            numeric = int(status)
        except ValueError:
            retryable = status == "?" or status.startswith("5")
        else:
            retryable = numeric == 429 or numeric >= 500
        return code, "update.error.http", {"status": status}, detail, retryable
    if code == "invalid_response":
        return (
            code,
            "update.error.invalid_response",
            {"detail": detail or "?"},
            detail,
            False,
        )
    if code == "unsupported_version":
        return (
            code,
            "update.error.unsupported_version",
            {"detail": detail or "?"},
            detail,
            False,
        )
    if code == "unavailable":
        return code, "update.error.unavailable", {}, detail, False
    return code, "update.error.unexpected", {"detail": detail or "?"}, detail, False


def _classify_os_error(error: OSError) -> tuple[str, str, str, bool]:
    code_number = error.errno
    detail = sanitize_error_detail(str(error))
    if isinstance(error, PermissionError) or code_number in (errno.EACCES, errno.EPERM):
        return "permission_denied", "error.app.permission", detail, False
    if isinstance(error, FileNotFoundError) or code_number in (errno.ENOENT, errno.ENOTDIR):
        return "not_found", "error.app.not_found", detail, False
    if code_number == errno.ENOSPC:
        return "disk_full", "error.app.disk_full", detail, False
    if isinstance(error, TimeoutError) or code_number == errno.ETIMEDOUT:
        return "timeout", "error.app.timeout", detail, True
    if isinstance(error, ConnectionError) or code_number in (
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
    ):
        return "network_error", "error.app.network", detail, True
    return "io_error", "error.app.io", detail, False


def _classify_legacy_error(
    error: BaseException,
) -> tuple[str, str, dict[str, object], str, bool]:
    """Return (code, message_key, params, detail, retryable) for legacy errors."""
    raw_detail = str(error)
    detail = sanitize_error_detail(raw_detail)
    if isinstance(error, UpdateCheckError):
        return _classify_update_error(error)
    if isinstance(error, BackupError):
        raw_code = str(getattr(error, "code", "") or "").strip()
        if raw_code in _METADATA_IMPORT_CODES:
            message_key, retryable = _METADATA_IMPORT_CODES[raw_code]
            return raw_code, message_key, {}, detail, retryable
        code = raw_code or "backup_failed"
        return code, "error.app.backup", {}, detail, _looks_retryable(raw_detail)
    if isinstance(error, ImportPreviewCancelled):
        return "cancelled", "error.app.cancelled", {}, detail, True
    if isinstance(error, ImportPreviewError):
        return "import_preview_failed", "error.app.import", {}, detail, False
    if isinstance(error, MoveError) or isinstance(error, MaintenanceError):
        return "move_failed", "error.app.move", {}, detail, _looks_retryable(raw_detail)
    if isinstance(error, OperationJournalError):
        return "operation_journal_failed", "error.app.io", {}, detail, False
    if isinstance(error, ReaderError):
        return "reader_failed", "error.app.reader", {}, detail, False
    if isinstance(error, LibraryError):
        if "locked" in raw_detail.lower() or "sqlite" in raw_detail.lower():
            return "database_unavailable", "error.app.database", {}, detail, True
        return "library_failed", "error.app.io", {}, detail, False
    if isinstance(error, OSError):
        code, message_key, sanitized, retryable = _classify_os_error(error)
        return code, message_key, {}, sanitized, retryable
    fallback = detail or type(error).__name__
    return "unexpected", "error.app.unexpected", {}, fallback, False


def to_app_error(
    error: BaseException | ErrorInfo,
    *,
    code: str | None = None,
    message_key: str | None = None,
    message_params: Mapping[str, object] | None = None,
    detail: str | None = None,
    retryable: bool | None = None,
) -> AppError:
    """Adapt any exception (or error payload) into a safe :class:`AppError`."""
    if isinstance(error, AppError):
        if (
            code is None
            and message_key is None
            and message_params is None
            and detail is None
            and retryable is None
        ):
            return error
        base_params = dict(error.message_params)
        if message_params:
            base_params.update(_normalize_params(message_params))
        final_code = code or error.code
        final_key = message_key or (
            ERROR_MESSAGE_KEYS.get(final_code, error.message_key) if code else error.message_key
        )
        return AppError(
            final_code,
            final_key,
            message_params=base_params,
            detail=error.detail if detail is None else detail,
            retryable=error.retryable if retryable is None else retryable,
            cause=error.cause,
        )
    if isinstance(error, ErrorInfo):
        base_code = error.code
        base_key = error.message_key
        base_params = dict(error.message_params)
        base_detail = error.detail
        base_retryable = error.retryable
    else:
        base_code, base_key, base_params, base_detail, base_retryable = _classify_legacy_error(
            error
        )
    final_code = code or base_code
    final_key = message_key or (ERROR_MESSAGE_KEYS.get(final_code, base_key) if code else base_key)
    if message_params:
        base_params.update(_normalize_params(message_params))
    return AppError(
        final_code,
        final_key,
        message_params=base_params,
        detail=base_detail if detail is None else detail,
        retryable=base_retryable if retryable is None else retryable,
        cause=error if isinstance(error, BaseException) else None,
    )


class LibraryError(RuntimeError):
    """A user-facing library configuration or scanning problem."""


class ImportPreviewError(LibraryError):
    """Invalid import-preview input (bad source folder, category or selection)."""

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        return to_app_error(self)


class ImportPreviewCancelled(ImportPreviewError):
    """The preview was stopped by the caller's optional ``cancel`` callback."""


class BackupError(RuntimeError):
    """A backup / restore / export operation could not be completed safely."""

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        return to_app_error(self)


class MoveError(RuntimeError):
    """A safe-move precondition or filesystem operation failed."""

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        return to_app_error(self)


class MaintenanceError(RuntimeError):
    """A user-facing maintenance problem (invalid target, conflict, undo, ...)."""


class OperationJournalError(RuntimeError):
    """An operation journal transition or payload was rejected."""


class ReaderError(Exception):
    """Raised when a book or comic archive cannot be opened or parsed."""

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        return to_app_error(self)


class UpdateCheckError(RuntimeError):
    """A manual update check failed with a stable, localizable reason code."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        message = f"{code}: {detail}" if detail else code
        super().__init__(message)

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        return to_app_error(self)


__all__ = [
    "APP_ERROR_MESSAGE_KEYS",
    "ERROR_MESSAGE_KEYS",
    "MAX_ERROR_DETAIL",
    "AppError",
    "BackupError",
    "ErrorInfo",
    "ImportPreviewCancelled",
    "ImportPreviewError",
    "LibraryError",
    "MaintenanceError",
    "MoveError",
    "OperationJournalError",
    "ReaderError",
    "UpdateCheckError",
    "format_error_for_user",
    "sanitize_error_detail",
    "to_app_error",
]
