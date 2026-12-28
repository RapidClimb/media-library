"""Unified dialog lifecycle (U4): cleanup registration, exit paths, idempotency."""

from __future__ import annotations

import logging

from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QDialog
from shiboken6 import isValid

from media_library.ui.dialog_base import CenteredDialog
from media_library.ui.dialog_utils import exec_and_release


class _FakeTask:
    def __init__(self) -> None:
        self.name = "fake-delayed-task"
        self.cancel_calls = 0

    def cancel(self) -> None:
        self.cancel_calls += 1


def _flush_deferred_deletes(qapp) -> None:
    qapp.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def test_cleanup_runs_once_across_reject_close_accept_and_done(qapp):
    dialog = CenteredDialog()
    order: list[str] = []

    def first() -> None:
        order.append("first")

    def second() -> None:
        order.append("second")

    dialog.register_cleanup(first, name="first")
    dialog.register_cleanup(second, name="second")
    task = _FakeTask()
    dialog.register_task(task)
    timer = QTimer(dialog)
    timer.setInterval(10)
    timer.start()
    dialog.register_timer(timer, name="poll")
    assert dialog.cleanup_names() == ("first", "second", "task:fake-delayed-task", "timer:poll")
    assert dialog.cleanup_done is False

    dialog.reject()
    dialog.close()
    dialog.accept()
    dialog.done(QDialog.DialogCode.Rejected)

    assert order == ["second", "first"]
    assert task.cancel_calls == 1
    assert timer.isActive() is False
    assert dialog.cleanup_done is True


def test_cleanup_failure_is_logged_and_does_not_skip_remaining_callbacks(qapp, caplog):
    dialog = CenteredDialog()
    calls: list[str] = []

    def failing() -> None:
        calls.append("failing")
        raise RuntimeError("cleanup exploded")

    def surviving() -> None:
        calls.append("surviving")

    dialog.register_cleanup(failing, name="failing")
    dialog.register_cleanup(surviving, name="surviving")
    with caplog.at_level(logging.ERROR, logger="media_library.ui.dialog_base"):
        dialog.accept()

    assert calls == ["surviving", "failing"]
    assert any(
        "failing" in record.getMessage() and "cleanup exploded" in record.exc_text
        for record in caplog.records
    ) or any("failing" in record.getMessage() for record in caplog.records)
    assert dialog.cleanup_done is True


def test_cleanup_disposer_and_late_registration(qapp):
    dialog = CenteredDialog()
    calls: list[str] = []

    def removed() -> None:
        calls.append("removed")

    def late() -> None:
        calls.append("late")

    dispose = dialog.register_cleanup(removed, name="removed")
    dispose()
    assert dialog.cleanup_names() == ()
    dialog.reject()
    assert calls == []
    dialog.register_cleanup(late, name="late")
    assert calls == ["late"]
    assert dialog.cleanup_names() == ("late",)


def test_destroyed_path_runs_cleanup_once_without_crashing(qapp):
    dialog = CenteredDialog()
    calls: list[str] = []
    dialog.register_cleanup(lambda: calls.append("cleaned"), name="destroyed-cleanup")
    dialog.deleteLater()
    _flush_deferred_deletes(qapp)

    assert calls == ["cleaned"]
    assert isValid(dialog) is False


def test_exec_and_release_runs_cleanup_and_deletes_after_accept(qapp):
    dialog = CenteredDialog()
    calls: list[str] = []
    dialog.register_cleanup(lambda: calls.append("exec"), name="exec-cleanup")
    QTimer.singleShot(0, dialog.accept)
    result = exec_and_release(dialog)
    _flush_deferred_deletes(qapp)

    assert result == QDialog.DialogCode.Accepted
    assert calls == ["exec"]
    assert isValid(dialog) is False
