"""Stage 2 P1-2/PF-3 regressions: non-blocking paging queries and badge caching."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QLineEdit

from media_library.app import bootstrap
from media_library.ui.controllers.catalog_controller import CatalogController
from media_library.ui.main_window import MainWindow


def _write(path: Path, size: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _wait_catalog_idle(qapp, window: MainWindow, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not window.catalog_query_active():
            qapp.processEvents()
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return not window.catalog_query_active()


def _wait_background_idle(qapp, window: MainWindow, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        busy = (
            window._scanning
            or window._task_center.fingerprint_active
            or bool(window._task_center.jobs.active_keys())
        )
        if not busy and not window.catalog_query_active():
            qapp.processEvents()
            if (
                not window._task_center.jobs.active_keys()
                and not window._task_center.fingerprint_active
                and not window.catalog_query_active()
            ):
                return True
        time.sleep(0.01)
    qapp.processEvents()
    return not window._task_center.jobs.active_keys() and not window.catalog_query_active()


def _make_window(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch, *, count: int, page_size: int
) -> tuple[MainWindow, object]:
    import media_library.ui.main_window_catalog as catalog_module

    home = tmp_path / "home"
    for index in range(count):
        _write(home / "视频" / f"作品 {index:02d}.mp4", 8)
    monkeypatch.setattr(catalog_module, "CATALOG_ASYNC_THRESHOLD", 2)
    monkeypatch.setattr(catalog_module, "CATALOG_PAGE_SIZE", page_size)
    monkeypatch.setattr(catalog_module, "CATALOG_SEARCH_DEBOUNCE_MS", 10)
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    assert _wait_catalog_idle(qapp, window) is True
    assert _wait_background_idle(qapp, window) is True
    return window, context


def _close(qapp, window: MainWindow) -> None:
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_large_catalog_search_is_async_debounced_and_keeps_old_rows(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    import media_library.ui.main_window_catalog as catalog_module

    monkeypatch.setattr(catalog_module, "CATALOG_SEARCH_DEBOUNCE_MS", 120)
    window, _context = _make_window(
        qapp, tmp_path, wait_for_scan, monkeypatch, count=8, page_size=8
    )
    try:
        assert isinstance(window._search_input, QLineEdit)
        assert window._model.rowCount() == 8
        started = time.thread_time()
        window._search_input.setText("作品 03")
        elapsed_ms = (time.thread_time() - started) * 1000.0
        # The input handler only schedules work; old rows remain until the
        # debounced background query returns. Measure GUI-thread CPU time so a
        # preempted shared runner is not mistaken for synchronous query work.
        assert elapsed_ms < 100.0
        assert window.catalog_query_active() is True
        assert window._model.rowCount() == 8
        assert _wait_background_idle(qapp, window) is True
        assert _wait_catalog_idle(qapp, window) is True
        assert window._model.rowCount() == 1
        assert window._model.item(0).title == "作品 03"
        assert window.last_catalog_query_ms is not None
        assert window.last_catalog_apply_ms is not None
        assert "1" in window._results_label.text()
        assert window._catalog_result_total == 1
        # A filtered result shorter than a page must not trigger load-more.
        window._maybe_load_more_catalog(window._list_view.verticalScrollBar().maximum())
        assert not window.catalog_query_active(), (
            window._catalog_loaded_total,
            window._catalog_result_total,
            window._catalog_pending_request,
            window._catalog_active_key,
            window._catalog_query_timer.isActive(),
        )
    finally:
        _close(qapp, window)


def test_stale_background_result_is_discarded_after_newer_input(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    window, _context = _make_window(
        qapp, tmp_path, wait_for_scan, monkeypatch, count=8, page_size=8
    )
    try:
        controller = window._catalog_ctl
        original = controller.query_page

        def slow_first(request):
            if request.query == "作品 0":
                time.sleep(0.25)
            return original(request)

        monkeypatch.setattr(controller, "query_page", slow_first)
        monkeypatch.setattr(window, "_catalog_search_debounce_ms", 1)
        window._search_input.setText("作品 0")
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and window._catalog_active_key is None:
            qapp.processEvents()
            time.sleep(0.005)
        assert window._catalog_active_key is not None
        window._search_input.setText("作品 07")
        assert _wait_catalog_idle(qapp, window) is True
        assert _wait_background_idle(qapp, window) is True
        assert _wait_catalog_idle(qapp, window) is True
        assert window._model.rowCount() == 1
        assert window._model.item(0).title == "作品 07"
        # Let the cancelled slow worker finish and verify its result is ignored.
        deadline = time.monotonic() + 0.4
        while time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert window._model.rowCount() == 1
        assert window._model.item(0).title == "作品 07"
    finally:
        _close(qapp, window)


def test_large_catalog_pages_append_until_matching_total(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    window, _context = _make_window(
        qapp, tmp_path, wait_for_scan, monkeypatch, count=8, page_size=3
    )
    try:
        assert window._model.rowCount() == 3
        assert window._catalog_loaded_total == 3
        assert window._catalog_result_total == 8
        bar = window._list_view.verticalScrollBar()
        window._maybe_load_more_catalog(bar.maximum())
        assert _wait_catalog_idle(qapp, window) is True
        assert window._model.rowCount() == 6
        assert window._catalog_loaded_total == 6
        window._maybe_load_more_catalog(bar.maximum())
        assert _wait_catalog_idle(qapp, window) is True
        assert window._model.rowCount() == 8
        assert window._catalog_loaded_total == 8
        assert [item.title for item in window._model.items()] == [
            f"作品 {index:02d}" for index in range(8)
        ]
        assert "8" in window._results_label.text()
        # No more matching rows: load-more is a no-op and does not start a job.
        window._maybe_load_more_catalog(bar.maximum())
        assert window.catalog_query_active() is False
        assert window._model.rowCount() == 8
    finally:
        _close(qapp, window)


def test_async_reload_preserves_selection_and_scroll_position(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    window, _context = _make_window(
        qapp, tmp_path, wait_for_scan, monkeypatch, count=30, page_size=30
    )
    try:
        window.resize(1120, 680)
        qapp.processEvents()
        assert window._model.rowCount() == 30
        selected = window._model.index(3, 0)
        window._list_view.setCurrentIndex(selected)
        window._list_view.selectionModel().select(
            selected, QItemSelectionModel.SelectionFlag.ClearAndSelect
        )
        qapp.processEvents()
        selected_id = window._current_item.id
        bar = window._list_view.verticalScrollBar()
        assert bar.maximum() > 0
        bar.setValue(max(1, bar.maximum() // 2))
        scroll_value = bar.value()
        window._reload_items(preserve_selection=True)
        assert window.catalog_query_active() is True
        assert _wait_catalog_idle(qapp, window) is True
        assert window._current_item is not None
        assert window._current_item.id == selected_id
        assert bar.value() == min(scroll_value, bar.maximum())
    finally:
        _close(qapp, window)


def test_badge_sets_are_cached_until_collection_or_mixed_revision_changes() -> None:
    class FakeCollections:
        revision = 1

        def __init__(self) -> None:
            self.calls = 0

        def image_member_ids(self):
            self.calls += 1
            return {1}

    class FakeMixed:
        revision = 1

        def __init__(self) -> None:
            self.calls = 0

        def library_item_memberships(self):
            self.calls += 1
            return {2: 5}

    collections = FakeCollections()
    mixed = FakeMixed()
    controller = CatalogController(
        SimpleNamespace(
            collections=collections,
            mixed=mixed,
            translator=SimpleNamespace(tr=lambda key: key),
        )
    )
    first = controller._badge_sets()
    second = controller._badge_sets()
    assert first == second == ({1}, {2: 5})
    assert collections.calls == 1
    assert mixed.calls == 1
    collections.revision = 2
    controller._badge_sets()
    assert collections.calls == 2
    assert mixed.calls == 2
    mixed.revision = 2
    controller._badge_sets()
    assert collections.calls == 3
    assert mixed.calls == 3
