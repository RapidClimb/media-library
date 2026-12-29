"""Shared UI error presentation for dialogs, inline strips, and status feedback.

:class:`ErrorPresenter` builds on the UI-free error contract in
:mod:`media_library.errors`: raw exceptions are adapted to sanitized
:class:`ErrorInfo`, rendered through a localized operation-specific
``message_key``, and shown in one place at the scope chosen by the caller.
Technical details stay in the dialog's detail text or logs; operation-specific
copy never embeds an unsanitized exception string.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox, QWidget

from ....errors import (
    ErrorInfo,
    format_error_for_user,
    sanitize_error_detail,
    to_app_error,
)
from ...status_feedback import announce_status


class ErrorScope(StrEnum):
    """Where an error is shown: modal dialog, inline strip, or status feedback."""

    DIALOG = "dialog"
    INLINE = "inline"
    STATUS = "status"


class ErrorAction(StrEnum):
    """User choice returned by a dialog presentation."""

    NONE = "none"
    RETRY = "retry"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class ErrorDialogRequest:
    """Inputs for a single modal error dialog (also used by test fakes)."""

    parent: QWidget | None
    title: str
    message: str
    detail: str
    retry_available: bool
    cancel_available: bool


@dataclass(frozen=True, slots=True)
class ErrorPresentation:
    """Result of presenting an error, kept for callers and tests."""

    info: ErrorInfo
    message: str
    detail: str
    scope: ErrorScope
    action: ErrorAction = ErrorAction.NONE
    title: str = ""


def _populate_error_box(
    request: ErrorDialogRequest,
) -> tuple[QMessageBox, Any, Any]:
    box = QMessageBox(request.parent)
    box.setObjectName("errorMessageBox")
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(request.title)
    box.setText(request.message)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setAccessibleName(request.title)
    box.setAccessibleDescription(request.message)
    if request.detail:
        box.setDetailedText(request.detail)

    retry_button = None
    cancel_button = None
    ok_button = None
    if request.retry_available:
        retry_button = box.addButton(QMessageBox.StandardButton.Retry)
        retry_button.setProperty("errorAction", ErrorAction.RETRY.value)
    if request.cancel_available:
        cancel_button = box.addButton(QMessageBox.StandardButton.Cancel)
        cancel_button.setProperty("errorAction", ErrorAction.CANCEL.value)
    if not request.retry_available or not request.cancel_available:
        ok_button = box.addButton(QMessageBox.StandardButton.Ok)
        ok_button.setProperty("errorAction", ErrorAction.NONE.value)

    default = retry_button or cancel_button or ok_button
    if default is not None:
        box.setDefaultButton(default)
    if cancel_button is not None:
        box.setEscapeButton(cancel_button)
    return box, retry_button, cancel_button


def build_error_box(request: ErrorDialogRequest) -> QMessageBox:
    """Build the standard plain-text warning box without running it."""
    box, _retry_button, _cancel_button = _populate_error_box(request)
    return box


def _run_default_dialog(request: ErrorDialogRequest) -> ErrorAction:
    box, retry_button, cancel_button = _populate_error_box(request)
    try:
        box.exec()
        clicked = box.clickedButton()
        if retry_button is not None and clicked is retry_button:
            return ErrorAction.RETRY
        if cancel_button is not None and (clicked is cancel_button or clicked is None):
            return ErrorAction.CANCEL
        if clicked is None and request.cancel_available:
            return ErrorAction.CANCEL
        return ErrorAction.NONE
    finally:
        box.deleteLater()


class ErrorPresenter:
    """Render and route sanitized errors through one localized API."""

    def __init__(
        self,
        translate: Callable[..., str],
        *,
        dialog_runner: Callable[[ErrorDialogRequest], ErrorAction] | None = None,
    ) -> None:
        self._translate = translate
        self._dialog_runner = dialog_runner or _run_default_dialog

    def describe(
        self,
        error: BaseException | ErrorInfo | str | None,
        *,
        message_key: str | None = None,
        message_params: Mapping[str, object] | None = None,
    ) -> ErrorPresentation:
        """Normalize *error* and render a localized, sanitized message."""
        if isinstance(error, ErrorInfo):
            info = error
        elif isinstance(error, BaseException):
            info = to_app_error(error).info
        else:
            text = sanitize_error_detail(error)
            info = ErrorInfo(
                code="unexpected",
                message_key="error.app.unexpected",
                detail=text,
            )
        render_info = info
        if message_params:
            merged = dict(info.message_params)
            merged.update(message_params)
            render_info = replace(info, message_params=merged)
        message = format_error_for_user(
            render_info,
            self._translate,
            message_key=message_key,
        )
        return ErrorPresentation(
            info=info,
            message=message,
            detail=info.detail,
            scope=ErrorScope.INLINE,
            action=ErrorAction.NONE,
        )

    def present(
        self,
        error: BaseException | ErrorInfo | str | None,
        *,
        scope: ErrorScope | None = None,
        parent: QWidget | None = None,
        title: str = "",
        message_key: str | None = None,
        message_params: Mapping[str, object] | None = None,
        target: Any = None,
        retry: Callable[[], None] | None = None,
        cancel: Callable[[], None] | None = None,
    ) -> ErrorPresentation:
        """Present *error* in a dialog, inline label, or transient status strip."""
        resolved_scope = scope
        if resolved_scope is None:
            resolved_scope = ErrorScope.INLINE if target is not None else ErrorScope.DIALOG
        described = self.describe(
            error,
            message_key=message_key,
            message_params=message_params,
        )
        if resolved_scope is ErrorScope.DIALOG:
            request = ErrorDialogRequest(
                parent=parent,
                title=title,
                message=described.message,
                detail=described.detail,
                retry_available=retry is not None,
                cancel_available=cancel is not None,
            )
            action = self._dialog_runner(request)
            final_action = ErrorAction.NONE
            if action is ErrorAction.RETRY and retry is not None:
                retry()
                final_action = ErrorAction.RETRY
            elif action is ErrorAction.CANCEL and cancel is not None:
                cancel()
                final_action = ErrorAction.CANCEL
            return ErrorPresentation(
                info=described.info,
                message=described.message,
                detail=described.detail,
                scope=resolved_scope,
                action=final_action,
                title=title,
            )
        if target is None:
            raise ValueError(f"target is required for {resolved_scope.value} errors")
        if callable(target):
            target(described.message)
        elif isinstance(target, QLabel):
            if resolved_scope is ErrorScope.STATUS:
                announce_status(target, described.message, transient=False)
            else:
                target.setText(described.message)
        else:
            raise TypeError(f"Unsupported error target: {type(target).__name__}")
        return ErrorPresentation(
            info=described.info,
            message=described.message,
            detail=described.detail,
            scope=resolved_scope,
            action=ErrorAction.NONE,
            title=title,
        )


__all__ = [
    "ErrorAction",
    "ErrorDialogRequest",
    "ErrorPresentation",
    "ErrorPresenter",
    "ErrorScope",
    "build_error_box",
]
