from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from media_library.activity import (
    ACTIVITY_HISTORY_LIMIT,
    ACTIVITY_SCHEMA_VERSION,
    ActivityRecord,
    ActivityService,
    ActivityStore,
    classify_activity_error,
    sanitize_error_detail,
)
from media_library.app import bootstrap
from media_library.tasks.center import (
    FINGERPRINT_JOB_KEY,
    METADATA_JOB_KEY,
    SCAN_JOB_KEY,
    TaskCenter,
)
from media_library.tasks.jobs import JobEvent, JobSpec
from media_library.ui.activity_panel import (
    ActivityLogDialog,
    ActivityPanelDialog,
)
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_activity import MIXED_SCAN_JOB_KEY
from media_library.ui.main_window_fulltext import TEXT_INDEX_JOB_KEY


def _pump_until(qapp, predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def _event(
    key: str,
    kind: str,
    name: str,
    *,
    done: int = 0,
    total: int = 0,
    message: str = "",
    error: str | None = None,
    result: object = None,
) -> JobEvent:
    return JobEvent(
        key=key,
        kind=kind,
        event=name,
        done=done,
        total=total,
        message=message,
        result=result,
        error=error,
    )


# --------------------------------------------------------------------------- store


def test_activity_store_round_trip_limit_and_privacy(tmp_path: Path) -> None:
    path = tmp_path / "activity.json"
    store = ActivityStore(path)
    records = [
        ActivityRecord(
            id=f"done-{index}",
            kind="scan",
            title_key="activity.task.scan",
            status="succeeded",
            done=index,
            total=index,
            message="Secret Title /home/private/file",
            started_at=100.0 + index,
            finished_at=200.0 + index,
            can_retry=True,
        )
        for index in range(ACTIVITY_HISTORY_LIMIT + 5)
    ]
    active = ActivityRecord(
        id="active-run",
        kind="text_index",
        title_key="activity.task.text_index",
        status="running",
        started_at=999.0,
        can_cancel=True,
    )
    assert store.save(records + [active]) is True
    raw = path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    assert payload["schema"] == ACTIVITY_SCHEMA_VERSION
    assert len(payload["records"]) == ACTIVITY_HISTORY_LIMIT + 1
    assert "Secret Title" not in raw
    assert "/home/private/file" not in raw
    assert all(record["message"] == "" for record in payload["records"])
    assert any(record["id"] == "active-run" for record in payload["records"])

    # A fresh service marks previously unfinished runs as interrupted and
    # trims the finished summaries to the newest 50.
    service = ActivityService(path)
    kinds = service.recent_records()
    assert len(kinds) == ACTIVITY_HISTORY_LIMIT
    interrupted = service.record_for("active-run")
    assert interrupted is not None
    assert interrupted.status == "interrupted"
    assert interrupted.can_cancel is False
    assert interrupted.can_retry is True
    assert "Secret Title" not in path.read_text(encoding="utf-8")

    service.clear_history()
    assert service.recent_records() == []
    assert service.active_records() == []
    assert json.loads(path.read_text(encoding="utf-8"))["records"] == []


def test_activity_store_tolerates_corruption_and_bad_versions(tmp_path: Path) -> None:
    path = tmp_path / "activity.json"
    store = ActivityStore(path)
    path.write_text("{not json", encoding="utf-8")
    assert store.load() == []
    assert store.last_error == "invalid"
    assert store.save([]) is True
    backups = list(tmp_path.glob("activity.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"
    path.write_text(json.dumps({"schema": 99, "records": []}), encoding="utf-8")
    assert store.load() == []
    assert store.last_error == "version"
    path.write_text(
        json.dumps(
            {
                "schema": ACTIVITY_SCHEMA_VERSION,
                "records": [
                    {"id": "", "kind": "scan", "title_key": "x", "status": "running"},
                    {
                        "id": "ok-1",
                        "kind": "scan",
                        "title_key": "activity.task.scan",
                        "status": "failed",
                        "done": 1,
                        "total": 2,
                        "started_at": 1.0,
                        "finished_at": 2.0,
                        "error": "PermissionError: /home/secret/title",
                        "can_retry": True,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = store.load()
    assert [record.id for record in loaded] == ["ok-1"]
    assert loaded[0].error == "activity.error.permission"
    assert store.last_error == "invalid"

    directory_path = tmp_path / "as-directory"
    directory_path.mkdir()
    failing_store = ActivityStore(directory_path)
    assert failing_store.save(loaded) is False
    assert failing_store.last_error == "write"


def test_activity_error_sanitizers() -> None:
    assert classify_activity_error("PermissionError: [Errno 13]") == "activity.error.permission"
    assert classify_activity_error("FileNotFoundError: /x/y") == "activity.error.not_found"
    assert classify_activity_error("timed out waiting") == "activity.error.timeout"
    assert classify_activity_error("ConnectionError: reset") == "activity.error.network"
    assert classify_activity_error("sqlite3.OperationalError: database is locked") == (
        "activity.error.database"
    )
    assert classify_activity_error("RuntimeError: boom") == "activity.error.failed"
    detail = sanitize_error_detail(
        "token=abc123 https://user:pass@example.com/x C:\\Users\\me\\Secret Title\\a.bin"
    )
    for forbidden in ("abc123", "user:pass", "C:\\Users", "Secret Title"):
        assert forbidden not in detail


# --------------------------------------------------------------------------- service


def test_activity_service_observes_events_and_delegates(qapp, tmp_path: Path) -> None:
    path = tmp_path / "activity.json"
    service = ActivityService(path)
    cancelled: list[str] = []
    retried: list[str] = []
    service.set_cancel_handler(lambda record: cancelled.append(record.id) or True)
    service.set_retry_handler(lambda record: retried.append(record.id) or True)

    service.observe(_event("scan:library", "scan", "queued"))
    service.observe(_event("scan:library", "scan", "started"))
    service.observe(
        _event(
            "scan:library",
            "scan",
            "progress",
            done=2,
            total=10,
            message="Secret Title /home/me/file",
        )
    )
    records = service.active_records()
    assert len(records) == 1
    record = records[0]
    assert record.status == "running"
    assert (record.done, record.total) == (2, 10)
    assert record.can_cancel is True
    assert record.can_retry is False
    assert record.message == ""
    assert service.cancel(record.id) is True
    assert cancelled == [record.id]

    # No direct status mutation: the record changes only when the real event
    # arrives from the job stream.
    assert service.record_for(record.id).status == "running"

    service.observe(
        _event(
            "scan:library",
            "scan",
            "failed",
            error="PermissionError: D:\\Private\\Secret Title\\token=abc123",
        )
    )
    failed = service.record_for(record.id)
    assert failed.status == "failed"
    assert failed.can_cancel is False
    assert failed.can_retry is True
    assert failed.error == "activity.error.permission"
    assert service.retry(record.id) is True
    assert retried == [record.id]
    assert service.cancel(record.id) is False

    # A metadata failure cannot be retried by a fabricated capability.
    service.observe(_event(METADATA_JOB_KEY, "metadata", "queued"))
    service.observe(_event(METADATA_JOB_KEY, "metadata", "started"))
    service.observe(_event(METADATA_JOB_KEY, "metadata", "failed", error="network down"))
    metadata = service.active_records()
    assert metadata == []
    meta_record = next(r for r in service.recent_records() if r.kind == "metadata")
    assert meta_record.error == "activity.error.network"
    assert meta_record.can_retry is False
    assert service.retry(meta_record.id) is False

    # Preserved results that report cancellation are recorded as cancelled.
    service.observe(_event(FINGERPRINT_JOB_KEY, "fingerprints", "queued"))
    service.observe(_event(FINGERPRINT_JOB_KEY, "fingerprints", "started"))
    service.observe(
        _event(
            FINGERPRINT_JOB_KEY,
            "fingerprints",
            "finished",
            result=SimpleNamespace(cancelled=True),
        )
    )
    fp = next(r for r in service.recent_records() if r.kind == "fingerprints")
    assert fp.status == "cancelled"
    assert fp.can_retry is True

    raw = path.read_text(encoding="utf-8")
    for forbidden in ("Secret Title", "Private", "token", "abc123", "home/me"):
        assert forbidden not in raw


def test_activity_service_finished_metadata_cancelled(qapp, tmp_path: Path) -> None:
    service = ActivityService(tmp_path / "activity.json")
    service.observe(_event(METADATA_JOB_KEY, "metadata", "queued"))
    service.observe(_event(METADATA_JOB_KEY, "metadata", "started"))
    service.observe(
        _event(
            METADATA_JOB_KEY,
            "metadata",
            "finished",
            result=SimpleNamespace(stop_reason="cancelled"),
        )
    )
    record = service.recent_records()[0]
    assert record.kind == "metadata"
    assert record.status == "cancelled"


# --------------------------------------------------------------------------- tasks


class _FakeScanService:
    def __init__(self, release: threading.Event, failure: Exception) -> None:
        self.release = release
        self.failure = failure
        self.started = threading.Event()

    def scan(self, _categories, *, is_cancelled=None):
        del is_cancelled
        self.started.set()
        self.release.wait(timeout=4.0)
        raise self.failure


class _FakeMetadataSync:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.cancelled_event = threading.Event()

    def sync(
        self,
        items,
        *,
        force=True,
        prefer_cache=False,
        cancel_event=None,
        on_updated=None,
        on_progress=None,
        on_started=None,
    ):
        assert force is True
        assert prefer_cache is False
        self.started.set()
        if on_started is not None:
            on_started(items[0])
        if on_progress is not None:
            on_progress(1, len(items))
        while not self.release.is_set():
            if cancel_event is not None and cancel_event.is_set():
                self.cancelled_event.set()
                return SimpleNamespace(stop_reason="cancelled")
            time.sleep(0.01)
        if on_progress is not None:
            on_progress(len(items), len(items))
        return SimpleNamespace(stop_reason="completed")


def test_activity_concurrent_tasks_are_visible_cancellable_and_isolated(
    qapp, tmp_path: Path
) -> None:
    center = TaskCenter()
    service = ActivityService(tmp_path / "activity.json")
    center.job_event.connect(service.observe)
    scan_release = threading.Event()
    text_release = threading.Event()
    scan_failure = RuntimeError("PermissionError: C:\\Private\\Secret Title\\secret-token-123")
    fake_scan = _FakeScanService(scan_release, scan_failure)
    fake_metadata = _FakeMetadataSync()

    def text_runner(ctx):
        text_release.wait(timeout=4.0)
        if ctx.is_cancelled():
            return SimpleNamespace(cancelled=True)
        return SimpleNamespace(cancelled=False)

    try:
        assert center.start_scan(fake_scan) is True
        assert fake_scan.started.wait(timeout=2.0)
        assert center.start_job(
            JobSpec(TEXT_INDEX_JOB_KEY, "text_index", text_runner, group="heavy_disk")
        )
        assert center.start_metadata(fake_metadata, [SimpleNamespace(rj_code="RJ12345678")])
        assert fake_metadata.started.wait(timeout=2.0)

        assert _pump_until(qapp, lambda: len(service.active_records()) == 3)
        by_kind = {record.kind: record for record in service.active_records()}
        assert set(by_kind) == {"scan", "text_index", "metadata"}
        assert by_kind["scan"].status == "running"
        assert by_kind["text_index"].status == "queued"
        assert by_kind["metadata"].status == "running"
        assert _pump_until(
            qapp,
            lambda: (
                next(
                    record for record in service.active_records() if record.kind == "metadata"
                ).done
                == 1
            ),
        )
        metadata_record = next(
            record for record in service.active_records() if record.kind == "metadata"
        )
        assert metadata_record.total == 1

        # Pending full-text task cancels independently; the running scan and
        # metadata tasks stay active.
        assert center.cancel_job(TEXT_INDEX_JOB_KEY) is True
        assert _pump_until(
            qapp,
            lambda: service.record_for(by_kind["text_index"].id).status == "cancelled",
        )
        assert service.active_count == 2

        # Metadata cancels through the real token and is recorded as cancelled
        # despite preserve_result_on_cancel.
        center.cancel_metadata()
        assert fake_metadata.cancelled_event.wait(timeout=2.0)
        assert _pump_until(
            qapp,
            lambda: service.record_for(by_kind["metadata"].id).status == "cancelled",
        )
        assert service.active_count == 1
        assert service.record_for(by_kind["scan"].id).status == "running"

        # Scan failure leaves the already-finished metadata record untouched and
        # never leaks the raw path/token into activity.json.
        scan_release.set()
        assert _pump_until(qapp, lambda: service.record_for(by_kind["scan"].id).status == "failed")
        scan_record = service.record_for(by_kind["scan"].id)
        assert scan_record.error == "activity.error.permission"
        assert scan_record.can_retry is True
        assert service.active_count == 0
        statuses = {record.id: record.status for record in service.recent_records()}
        assert statuses[by_kind["scan"].id] == "failed"
        assert statuses[by_kind["text_index"].id] == "cancelled"
        assert statuses[by_kind["metadata"].id] == "cancelled"
        raw = service.store.path.read_text(encoding="utf-8")
        for forbidden in ("Secret Title", "Private", "secret-token-123", "RJ12345678"):
            assert forbidden not in raw
    finally:
        scan_release.set()
        text_release.set()
        fake_metadata.release.set()
        center.shutdown()
        qapp.processEvents()


# --------------------------------------------------------------------------- UI


def test_activity_panel_rows_actions_log_and_clear(qapp, tmp_path: Path) -> None:

    context = bootstrap(tmp_path / "home", console_log=False)
    service = ActivityService(context.paths.data_dir / "activity.json")
    calls: list[tuple[str, str]] = []
    service.set_cancel_handler(lambda record: calls.append(("cancel", record.id)) or True)
    service.set_retry_handler(lambda record: calls.append(("retry", record.id)) or True)
    service.observe(_event("scan:mixed", "mixed_scan", "queued"))
    service.observe(_event("scan:mixed", "mixed_scan", "started"))
    service.observe(_event("scan:mixed", "mixed_scan", "progress", done=3, total=8))
    dialog = ActivityPanelDialog(service, context.translator.tr)
    dialog.show()
    qapp.processEvents()
    try:
        active = service.active_records()[0]
        row = dialog.row_for(active.id)
        assert row is not None
        assert row.title_label.text() == "扫描混合合集"
        assert row.status_label.text() == "运行中"
        assert row.progress_label.text() == "3 / 8"
        assert row.progress_bar.isVisible() is True
        assert row.progress_bar.value() == 3
        assert row.cancel_button.isVisible() is True
        assert row.retry_button.isHidden() is True
        assert dialog.clear_button.isEnabled() is False

        row.cancel_button.click()
        qapp.processEvents()
        assert calls == [("cancel", active.id)]
        # The service only delegates; the row changes after the real event.
        assert service.record_for(active.id).status == "running"

        service.observe(
            _event(
                "scan:mixed",
                "mixed_scan",
                "failed",
                error="PermissionError: D:\\Private\\Secret Title\\token=abc123",
            )
        )
        qapp.processEvents()
        assert row.status_label.text() == "失败"
        assert row.summary_label.text() == "没有权限访问所需文件"
        assert "Secret Title" not in row.summary_label.text()
        assert row.cancel_button.isHidden() is True
        assert row.retry_button.isVisible() is True
        assert row.log_button.isVisible() is True
        row.retry_button.click()
        assert calls[-1] == ("retry", active.id)
        assert dialog._recent_container.isVisible() is True

        log_dialog = ActivityLogDialog(service.record_for(active.id), context.translator.tr)
        log_text = log_dialog.text_view.toPlainText()
        assert "没有权限访问所需文件" in log_text
        assert "完整错误与路径只写入应用日志" in log_text
        assert "Secret Title" not in log_text
        log_dialog.close()
        log_dialog.deleteLater()

        assert dialog.clear_button.isEnabled() is True
        dialog.clear_button.click()
        qapp.processEvents()
        assert service.recent_records() == []
        assert dialog.recent_empty_label.isVisible() is True
        assert dialog.row_for(active.id) is None
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_main_window_activity_entry_panel_and_three_languages(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    assert _pump_until(qapp, lambda: window._activity.active_count == 0)
    try:
        window._activity.clear_history()
        qapp.processEvents()
        assert window._activity_button.isHidden() is True

        # One running scan produces the single top entry and a running row.
        window._activity.observe(_event(SCAN_JOB_KEY, "scan", "queued"))
        window._activity.observe(_event(SCAN_JOB_KEY, "scan", "started"))
        qapp.processEvents()
        assert window._activity_button.isVisible() is True
        assert window._activity_button.text() == "活动 1"
        assert "1 项运行中" in window._activity_button.toolTip()
        assert window._activity_button.objectName() == "miniButton"

        panel = ActivityPanelDialog(window._activity, window._t, window)
        panel.show()
        qapp.processEvents()
        try:
            running = window._activity.active_records()[0]
            row = panel.row_for(running.id)
            assert row is not None
            assert row.title_label.text() == "扫描媒体库"
            assert row.progress_label.text() == "进行中"
            assert row.progress_bar.isHidden() is True

            # Cancel is delegated to the existing TaskCenter entry.
            cancel_calls: list[str] = []
            monkeypatch_target = window._task_center
            original_cancel_job = monkeypatch_target.cancel_job
            monkeypatch_target.cancel_job = (  # type: ignore[method-assign]
                lambda key: cancel_calls.append(key) or True
            )
            try:
                row.cancel_button.click()
                qapp.processEvents()
                assert cancel_calls == [SCAN_JOB_KEY]
            finally:
                monkeypatch_target.cancel_job = original_cancel_job  # type: ignore[method-assign]

            # A failed task updates the same row, keeps a sanitized summary,
            # and persists without the raw path or token.
            window._activity.observe(
                _event(
                    SCAN_JOB_KEY,
                    "scan",
                    "failed",
                    error="PermissionError: D:\\Private\\Secret Title\\token=abc123",
                )
            )
            qapp.processEvents()
            assert row.status_label.text() == "失败"
            assert row.log_button.isVisible() is True
            assert row.retry_button.isVisible() is True
            raw = window._activity.store.path.read_text(encoding="utf-8")
            for forbidden in ("Secret Title", "Private", "abc123", "D:\\\\Projects"):
                assert forbidden not in raw

            # Retry hands off to the existing text-index entry when the record
            # is a text-index task.
            retried: list[bool] = []
            window._start_text_index_job = (  # type: ignore[method-assign]
                lambda *, force=False: retried.append(force) or True
            )
            window._activity.observe(_event(TEXT_INDEX_JOB_KEY, "text_index", "queued"))
            window._activity.observe(_event(TEXT_INDEX_JOB_KEY, "text_index", "started"))
            window._activity.observe(_event(TEXT_INDEX_JOB_KEY, "text_index", "cancelled"))
            text_record = next(
                record
                for record in window._activity.recent_records()
                if record.kind == "text_index"
            )
            assert window._activity.retry(text_record.id) is True
            assert retried == [False]

            # A successful task flashes the entry briefly, then settles back.
            window._activity.observe(_event(SCAN_JOB_KEY, "scan", "queued"))
            window._activity.observe(_event(SCAN_JOB_KEY, "scan", "started"))
            window._activity.observe(_event(SCAN_JOB_KEY, "scan", "finished", result=object()))
            qapp.processEvents()
            assert window._activity_button.property("activityFlash") is True
            assert window._activity_flash_timer.isActive() is True
            window._clear_activity_flash()
            assert window._activity_button.property("activityFlash") is False

            # Recent summaries remain openable after restart-like reload.
            reloaded = ActivityService(window._activity.store.path)
            assert len(reloaded.recent_records()) == len(window._activity.recent_records())
            assert all(record.id for record in reloaded.recent_records())

            assert window.set_language("en") is True
            qapp.processEvents()
            assert window._activity_button.text() == "Activity"
            assert window._activity_button.toolTip().startswith("3 recent")
            assert window.set_language("ja") is True
            qapp.processEvents()
            assert window._activity_button.text() == "操作履歴"
            assert "最近 3 件" in window._activity_button.toolTip()
            assert window.set_language("zh_CN") is True
            qapp.processEvents()
            assert window._activity_button.text() == "活动"

            panel.clear_button.click()
            qapp.processEvents()
            assert window._activity.recent_records() == []
            assert window._activity_button.isHidden() is True
        finally:
            panel.close()
            panel.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_main_window_activity_cancel_routes_to_existing_entries(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    assert _pump_until(qapp, lambda: window._activity.active_count == 0)
    try:
        window._activity.clear_history()
        records: dict[str, ActivityRecord] = {}
        for key, kind in (
            ("scan:library", "scan"),
            ("scan:mixed", "mixed_scan"),
            ("text:index", "text_index"),
            ("fingerprints:refresh", "fingerprints"),
            ("metadata:sync", "metadata"),
        ):
            window._activity.observe(_event(key, kind, "queued"))
            window._activity.observe(_event(key, kind, "started"))
        for record in window._activity.active_records():
            records[record.kind] = record

        cancel_job_calls: list[str] = []
        window._task_center.cancel_job = (  # type: ignore[method-assign]
            lambda key: cancel_job_calls.append(key) or True
        )
        try:
            assert window._cancel_activity_record(records["scan"]) is True
            assert window._cancel_activity_record(records["mixed_scan"]) is True
            assert window._cancel_activity_record(records["text_index"]) is True
            assert cancel_job_calls == [SCAN_JOB_KEY, MIXED_SCAN_JOB_KEY, TEXT_INDEX_JOB_KEY]
        finally:
            del window._task_center.cancel_job  # restore class method

        fp_calls: list[str] = []
        original_fp_cancel = window._task_center.jobs.cancel
        window._task_center.jobs.cancel = (  # type: ignore[method-assign]
            lambda key: fp_calls.append(key) or True
        )
        try:
            assert window._cancel_activity_record(records["fingerprints"]) is True
            assert fp_calls == [FINGERPRINT_JOB_KEY]
        finally:
            window._task_center.jobs.cancel = original_fp_cancel  # type: ignore[method-assign]

        # Metadata delegates through cancel_metadata when it is active.
        metadata_called: list[bool] = []
        original_cancel_metadata = window._task_center.cancel_metadata
        window._task_center.cancel_metadata = (  # type: ignore[method-assign]
            lambda: metadata_called.append(True)
        )

        class _MetaFlag:
            metadata_active = True

            def cancel_metadata(self) -> None:
                metadata_called.append(True)

        original_center = window._task_center
        window._task_center = _MetaFlag()  # type: ignore[assignment]
        try:
            assert window._cancel_activity_record(records["metadata"]) is True
            assert metadata_called == [True]
        finally:
            window._task_center = original_center
            window._task_center.cancel_metadata = original_cancel_metadata  # type: ignore[method-assign]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
