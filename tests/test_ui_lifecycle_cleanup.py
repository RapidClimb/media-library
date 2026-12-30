"""Lifecycle cleanup regressions: full-text search, decode pools and settings disk jobs."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest
import shiboken6
from comic_fixtures import write_comic_fixture
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QPushButton, QWidget

from media_library.app import bootstrap
from media_library.media_files import discover_media_files
from media_library.storage import DiskUsageReport
from media_library.tasks import TaskCenter
from media_library.tasks.jobs import JobManager, JobSpec
from media_library.text_index import TextSearchCancelled
from media_library.ui import image_viewer, reader_comic_view
from media_library.ui.features.common.decode_runtime import active_decode_threads
from media_library.ui.fulltext_search_dialog import (
    FullTextSearchDialog,
    active_body_search_count,
)
from media_library.ui.image_viewer import ImageViewerDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.reader_dialog import ReaderDialog
from media_library.ui.settings_dialog import SettingsDialog


def _pump(qapp, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    qapp.processEvents()
    return bool(predicate())


def _make_png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor(40, 90, 140))
    assert image.save(str(path), "PNG")


def _image_world(tmp_path: Path):
    home = tmp_path / "home"
    folder = home / "图片" / "Art"
    _make_png(folder / "slow.png")
    context = bootstrap(home, console_log=False)
    context.library.scan(categories=["images"])
    item = next(entry for entry in context.library.list_items("images") if entry.name == "Art")
    files = discover_media_files(item)
    return context, item, files


# --------------------------------------------------------------------- F-02 full-text search


def test_fulltext_search_esc_and_destroy_do_not_wait_for_slow_worker(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    started = threading.Event()
    returned = threading.Event()
    gate = threading.Event()

    def slow_search(query, *, limit=60, cancel=None):
        del query, limit
        started.set()
        try:
            gate.wait(3.0)
            if cancel is not None and cancel():
                raise TextSearchCancelled()
            return []
        finally:
            returned.set()

    monkeypatch.setattr(context.text_index, "search_hits", slow_search)
    dialog = FullTextSearchDialog(context, None)
    dialog.show()
    qapp.processEvents()
    try:
        query_input = dialog.findChild(QLineEdit, "fulltextSearchInput")
        assert query_input is not None
        query_input.setText("lantern")
        dialog.search()
        assert started.wait(2.0)
        assert active_body_search_count() >= 1

        started_at = time.monotonic()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        qapp.processEvents()
        cleanup_done = dialog.cleanup_done
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()
        elapsed = time.monotonic() - started_at
        assert cleanup_done is True
        assert elapsed < 0.5
        assert shiboken6.isValid(dialog) is False
        # The worker is still independent of the destroyed dialog; it must
        # finish safely once its fake SQLite wait ends.
        assert active_body_search_count() >= 1
    finally:
        gate.set()
    assert returned.wait(2.0)
    assert _pump(qapp, lambda: active_body_search_count() == 0, timeout=3.0)


def test_search_hits_cancellation_during_short_index_prepare(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    import media_library.text_index as text_index_module

    cancelled = {"value": False}

    def locked_ensure(connection, cancel=None):
        del connection, cancel
        cancelled["value"] = True
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(text_index_module, "ensure_text_short_index", locked_ensure)
    with pytest.raises(TextSearchCancelled):
        context.text_index.search_hits("测试", cancel=lambda: cancelled["value"])


# --------------------------------------------------------------------- F-08 decode pools


def test_image_viewer_close_and_destroy_do_not_block_on_slow_decode(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context, item, files = _image_world(tmp_path)
    entered = threading.Event()
    gate = threading.Event()
    real_load = image_viewer.load_qimage

    def slow_load(path: Path) -> QImage:
        entered.set()
        gate.wait(2.0)
        return real_load(path)

    monkeypatch.setattr(image_viewer, "load_qimage", slow_load)
    dialog = ImageViewerDialog(context, item, files)
    dialog.show()
    qapp.processEvents()
    try:
        assert entered.wait(2.0)
        assert active_decode_threads("image_view") >= 1
        started_at = time.monotonic()
        dialog.reject()
        qapp.processEvents()
        cleanup_done = dialog.cleanup_done
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()
        elapsed = time.monotonic() - started_at
        assert cleanup_done is True
        assert elapsed < 0.5
        assert shiboken6.isValid(dialog) is False
    finally:
        gate.set()
    assert _pump(qapp, lambda: active_decode_threads("image_view") == 0, timeout=3.0)


def test_reader_comic_close_and_destroy_do_not_block_on_slow_decode(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    fixture = write_comic_fixture(tmp_path, "cover_offset")
    entered = threading.Event()
    gate = threading.Event()
    real_read = reader_comic_view.read_comic_page

    def blocked_read(path: Path, name: str) -> bytes:
        entered.set()
        gate.wait(2.0)
        return real_read(path, name)

    monkeypatch.setattr(reader_comic_view, "read_comic_page", blocked_read)
    dialog = ReaderDialog(context, fixture.path)
    dialog.show()
    qapp.processEvents()
    try:
        deadline = time.monotonic() + 5.0
        while not entered.is_set() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert entered.is_set()
        assert active_decode_threads("comic") >= 1
        started_at = time.monotonic()
        dialog.reject()
        qapp.processEvents()
        cleanup_done = dialog.cleanup_done
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()
        elapsed = time.monotonic() - started_at
        assert cleanup_done is True
        assert elapsed < 0.5
        assert shiboken6.isValid(dialog) is False
    finally:
        gate.set()
    assert _pump(qapp, lambda: active_decode_threads("comic") == 0, timeout=3.0)


# --------------------------------------------------------------------- F-09 settings disk usage


class _BlockingDiskUsage:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.scans = 0

    def load_cached_report(self) -> DiskUsageReport:
        return DiskUsageReport(records=(), captured_at="", committed=False)

    def scan(self, *, is_cancelled=None, progress=None) -> DiskUsageReport:
        del progress
        self.scans += 1
        self.started.set()
        while is_cancelled is None or not is_cancelled():
            time.sleep(0.005)
        self.cancelled.set()
        return DiskUsageReport(records=(), captured_at="", cancelled=True, committed=False)


@pytest.mark.parametrize("action", ["escape", "close", "accept"])
def test_settings_disk_scan_is_cancelled_and_slot_released_on_all_close_paths(
    qapp, tmp_path: Path, action: str
) -> None:
    context = bootstrap(tmp_path / action / "home", console_log=False)
    fake = _BlockingDiskUsage()
    context.disk_usage = fake
    window = MainWindow(context)
    dialog = SettingsDialog(context, window)
    dialog.show()
    qapp.processEvents()
    job_manager = JobManager()
    released = threading.Event()
    try:
        target = context.translator.tr("settings.nav.storage")
        storage_button = next(
            button
            for button in dialog.findChildren(QPushButton, "settingsNavButton")
            if target in button.text()
        )
        storage_button.click()
        qapp.processEvents()
        assert fake.started.wait(2.0)

        if action == "escape":
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
        elif action == "close":
            dialog.close()
        else:
            dialog.accept()
        qapp.processEvents()
        assert dialog.cleanup_done is True
        assert _pump(qapp, fake.cancelled.is_set, timeout=2.0)

        panel = dialog.findChild(QWidget, "diskUsagePanel")
        assert panel is not None
        panel.shutdown()  # idempotent second cleanup
        dialog.close()  # idempotent late exit action
        qapp.processEvents()
        assert dialog.cleanup_done is True
        assert fake.scans == 1

        assert job_manager.start(
            JobSpec("after", "disk_usage", lambda _ctx: released.set(), group="heavy_disk")
        )
        assert released.wait(2.0)
    finally:
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()
        job_manager.shutdown(500)


def test_window_close_retries_until_task_center_reports_stopped(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "close-retry-home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    task_center = window.findChild(TaskCenter)
    assert task_center is not None
    calls: list[int] = []

    def fake_shutdown(timeout_ms: int = 1500) -> bool:
        calls.append(timeout_ms)
        return len(calls) >= 2

    monkeypatch.setattr(task_center, "shutdown", fake_shutdown)
    try:
        window.close()
        qapp.processEvents()
        assert window.isVisible() is True
        assert len(calls) == 1
        assert _pump(qapp, lambda: not window.isVisible(), timeout=3.0)
        assert len(calls) >= 2
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
