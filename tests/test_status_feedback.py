"""Transient success status helper keeps errors persistent and clears confirmations."""

from __future__ import annotations

import time

from PySide6.QtWidgets import QLabel

from media_library.ui.status_feedback import announce_status


def _wait(app, ms: int) -> None:
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def test_success_status_clears_after_hold(qapp) -> None:
    label = QLabel()
    label.show()
    announce_status(label, "已保存", hold_ms=400)
    assert label.text() == "已保存"
    _wait(qapp, 150)
    assert label.text() == "已保存"
    _wait(qapp, 400)
    assert label.text() == ""


def test_persistent_error_replaces_pending_clear(qapp) -> None:
    label = QLabel()
    label.show()
    announce_status(label, "已保存", hold_ms=400)
    announce_status(label, "保存失败：磁盘只读", transient=False)
    _wait(qapp, 550)
    assert label.text() == "保存失败：磁盘只读"
    label.close()
