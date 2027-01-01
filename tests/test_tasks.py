from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from media_library.app import bootstrap
from media_library.fingerprint_index import FingerprintRefreshReport
from media_library.library import LibraryScanCancelled
from media_library.metadata import (
    DlsiteCancelled,
    DlsiteFetchError,
    DlsiteMetadataSync,
    DlsiteWork,
)
from media_library.tasks import PendingMetadataTask, PendingTaskStore, TaskCenter
from media_library.tasks.jobs import JobSpec
from media_library.ui.metadata_controller import MetadataController


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _target(tmp_path: Path):
    context = bootstrap(tmp_path / "home", console_log=False)
    _write(context.paths.home / "音声" / "RJ01234567 作品.mp3")
    context.library.scan()
    item = next(item for item in context.library.list_items("voice") if item.name.startswith("RJ"))
    return context, item


def _work(code: str) -> DlsiteWork:
    return DlsiteWork(
        product_id=code,
        title=f"标题 {code}",
        creator="社团",
        release_date="2024-01-02",
        description="简介",
        genres=("ASMR",),
        cover_url=None,
        source_url=f"https://www.dlsite.com/maniax/work/=/product_id/{code}.html",
    )


class _Client:
    def __init__(self, *, fail: bool = False, gate: threading.Event | None = None) -> None:
        self.fail = fail
        self.gate = gate
        self.started = threading.Event()
        self.calls: list[str] = []

    def fetch_work(self, code: str, *, cancel_event=None) -> DlsiteWork:
        self.calls.append(code)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(timeout=5.0)
        if cancel_event is not None and cancel_event.is_set():
            raise DlsiteCancelled("cancelled")
        if self.fail:
            raise DlsiteFetchError("network down")
        return _work(code)

    def download_cover(self, url: str, *, cancel_event=None) -> bytes:
        del url, cancel_event
        return b""


def _setup_controller(tmp_path: Path, client: _Client):
    context, item = _target(tmp_path)
    sync = DlsiteMetadataSync(
        context.database,
        context.metadata,
        context.tags,
        context.paths,
        client=client,
    )
    center = TaskCenter()
    store = PendingTaskStore(context.paths.data_dir / "pending_tasks.json")
    controller = MetadataController(sync, center, store)
    target = sync.target_for_item(item.id)
    assert target is not None
    return context, item, center, store, controller, target


def _wait_idle(qapp, controller: MetadataController, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not controller.active:
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def test_pending_task_store_round_trips_merges_and_ignores_corruption(tmp_path: Path) -> None:
    path = tmp_path / "data" / "pending_tasks.json"
    store = PendingTaskStore(path)
    store.replace_metadata_failures(
        [
            PendingMetadataTask(1, "RJ01234567", "voice", "fetch_error", "down", "now"),
            PendingMetadataTask(1, "RJ01234567", "voice", "fetch_error", "newer", "now"),
            PendingMetadataTask(2, "RJ02345678", "voice", "rate_limited", "slow", "now"),
        ]
    )
    loaded = store.load()
    assert len(loaded) == 2
    assert next(task for task in loaded if task.item_id == 1).message == "newer"
    assert not path.with_name("pending_tasks.json.tmp").exists()
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1

    store.apply_metadata_result(
        {1},
        [PendingMetadataTask(3, "RJ03456789", "voice", "fetch_error", "again", "later")],
    )
    assert {task.item_id for task in store.load()} == {2, 3}
    store.apply_metadata_result({2}, [])
    assert {task.item_id for task in store.load()} == {3}
    store.clear_metadata_failures()
    assert store.load() == ()

    path.write_text("{broken", encoding="utf-8")
    assert store.load() == ()


def test_pending_store_keeps_unreadable_payload_and_skips_bad_entries(tmp_path: Path) -> None:
    path = tmp_path / "data" / "pending_tasks.json"
    path.parent.mkdir(parents=True)
    path.write_text("{broken", encoding="utf-8")
    store = PendingTaskStore(path)
    assert store.load() == ()
    assert store.last_error is not None
    assert store.is_readable() is False

    store.apply_metadata_result(
        {1}, [PendingMetadataTask(2, "RJ02345678", "voice", "x", "m", "now")]
    )
    # Unreadable input is never replaced with a partial list.
    assert path.read_text(encoding="utf-8") == "{broken"

    payload = {
        "version": 1,
        "metadata_failures": [
            {
                "item_id": 1,
                "rj_code": "RJ01234567",
                "category": "voice",
                "code": "fetch_error",
                "message": "kept",
                "failed_at": "now",
            },
            {"item_id": "bad", "rj_code": "RJ99999999", "category": "voice"},
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded = store.load()
    # Good entries remain usable, but the malformed sibling marks the file
    # unreadable so it is not silently rewritten.
    assert [task.item_id for task in loaded] == [1]
    assert store.is_readable() is False
    store.apply_metadata_result(
        set(), [PendingMetadataTask(3, "RJ03456789", "voice", "x", "m", "now")]
    )
    assert json.loads(path.read_text(encoding="utf-8")) == payload


def test_task_center_releases_finished_signal_objects(qapp, tmp_path: Path) -> None:
    from media_library.tasks.jobs import _JobSignals

    context = bootstrap(tmp_path / "signal-home", console_log=False)
    center = TaskCenter()
    try:
        for _ in range(2):
            assert center.start_scan(context.library) is True
            deadline = time.monotonic() + 5.0
            while center.scan_active and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            assert center.scan_active is False
            qapp.processEvents()
            assert center.findChildren(_JobSignals) == []
    finally:
        center.shutdown()


def test_controller_persists_failure_and_retries_it_for_a_new_instance(
    qapp, tmp_path: Path
) -> None:
    context, item, center, store, controller, target = _setup_controller(
        tmp_path, _Client(fail=True)
    )
    finished: list[object] = []
    controller.finished.connect(finished.append)

    assert controller.start([target]) is True
    assert _wait_idle(qapp, controller) is True

    pending = store.load()
    assert len(pending) == 1
    assert pending[0].item_id == target.item_id
    assert pending[0].rj_code == target.rj_code
    assert pending[0].code == "fetch_error"
    assert controller.failed == 1
    assert finished and finished[-1].failed[0].item_id == target.item_id
    assert context.metadata.effective(item.id).link is None

    # Simulate restart: a brand-new TaskCenter / controller reads the same pending file.
    healthy = _Client()
    sync2 = DlsiteMetadataSync(
        context.database, context.metadata, context.tags, context.paths, client=healthy
    )
    center2 = TaskCenter()
    controller2 = MetadataController(sync2, center2, store)
    assert controller2.pending_count() == 1
    assert controller2.retry_pending() is True
    assert _wait_idle(qapp, controller2) is True
    assert healthy.calls == [target.rj_code]
    assert store.load() == ()
    assert context.metadata.effective(item.id).link is not None
    assert controller2.updated == 1


def test_task_center_rejects_second_metadata_job_and_controller_can_cancel(
    qapp, tmp_path: Path
) -> None:
    gate = threading.Event()
    client = _Client(gate=gate)
    context, _item, center, _store, controller, target = _setup_controller(tmp_path, client)
    finished: list[object] = []
    controller.finished.connect(finished.append)

    assert controller.start([target]) is True
    assert client.started.wait(timeout=3.0) is True
    assert controller.active is True
    assert center.metadata_active is True
    assert controller.start([target]) is False
    assert center.start_metadata(controller.sync, [target]) is False

    controller.cancel()
    gate.set()
    assert _wait_idle(qapp, controller) is True
    assert finished and getattr(finished[-1], "stop_reason", None) == "cancelled"
    assert center.metadata_active is False
    assert context.metadata.effective(target.item_id).link is None


def _wait_fingerprint_idle(qapp, center: TaskCenter, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not center.fingerprint_active:
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def test_task_center_runs_fingerprint_refresh_in_background(qapp, tmp_path: Path) -> None:
    from media_library.tasks.center import _FingerprintSignals

    context = bootstrap(tmp_path / "fingerprint-home", console_log=False)
    _write(context.paths.home / "游戏" / "Alpha.bin", b"alpha")
    _write(context.paths.home / "游戏" / "Beta" / "inside.bin", b"beta")
    context.library.scan()
    center = TaskCenter()
    started: list[bool] = []
    progress: list[tuple[int, int]] = []
    finished: list[object] = []
    busy: list[bool] = []
    center.fingerprints_started.connect(lambda: started.append(True))
    center.fingerprints_progress.connect(lambda done, total: progress.append((done, total)))
    center.fingerprints_finished.connect(finished.append)
    center.busy_changed.connect(lambda: busy.append(True))
    try:
        assert center.fingerprint_active is False
        assert center.start_fingerprints(context.fingerprints) is True
        assert center.fingerprint_active is True
        # A second job is refused while the first one is still active.
        assert center.start_fingerprints(context.fingerprints) is False
        assert started == [True]
        assert busy

        assert _wait_fingerprint_idle(qapp, center) is True
        qapp.processEvents()
        assert center.fingerprint_active is False
        assert len(finished) == 1
        report = finished[0]
        assert isinstance(report, FingerprintRefreshReport)
        assert (report.total, report.candidates, report.succeeded, report.failed) == (2, 2, 2, 0)
        assert report.skipped == 0 and report.cancelled is False
        assert progress and progress[0] == (0, 2) and progress[-1] == (2, 2)
        assert center.findChildren(_FingerprintSignals) == []
        items = context.library.list_items("games")
        assert len(items) == 2
        assert all(context.fingerprints.get_fingerprint(item.id) is not None for item in items)

        # Another job can start once the previous one released its state.
        assert center.start_fingerprints(context.fingerprints) is True
        assert _wait_fingerprint_idle(qapp, center) is True
        qapp.processEvents()
        assert len(finished) == 2
        second = finished[1]
        assert isinstance(second, FingerprintRefreshReport)
        assert second.candidates == 0 and second.skipped == 2
        assert center.findChildren(_FingerprintSignals) == []
    finally:
        center.shutdown()


class _BlockingFingerprintIndex:
    """Fake index that only finishes when the worker's cancel callback fires."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.returned = threading.Event()
        self.calls: list[dict] = []

    def refresh_missing_fingerprints(self, *, progress=None, cancel=None):
        self.calls.append({"progress": progress, "cancel": cancel})
        self.started.set()
        while cancel is not None and not cancel():
            time.sleep(0.005)
        self.cancelled.set()
        if self.fail:
            self.returned.set()
            raise RuntimeError("fingerprint storage unavailable")
        if progress is not None:
            progress(0, 1)
        self.returned.set()
        return FingerprintRefreshReport(
            total=1, candidates=1, succeeded=0, failed=0, skipped=1, cancelled=True
        )


def test_task_center_cancels_fingerprint_job(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "fingerprint-cancel-home", console_log=False)
    fake = _BlockingFingerprintIndex()
    center = TaskCenter()
    finished: list[object] = []
    busy: list[bool] = []
    center.fingerprints_finished.connect(finished.append)
    center.busy_changed.connect(lambda: busy.append(True))
    try:
        assert center.start_fingerprints(fake) is True  # type: ignore[arg-type]
        assert fake.started.wait(3.0) is True
        assert center.fingerprint_active is True
        assert fake.calls and callable(fake.calls[0]["progress"])
        assert callable(fake.calls[0]["cancel"])
        center.cancel_fingerprints()
        assert _wait_fingerprint_idle(qapp, center) is True
        qapp.processEvents()
        assert fake.cancelled.is_set() and fake.returned.is_set()
        assert center.fingerprint_active is False
        assert len(finished) == 1
        report = finished[0]
        assert isinstance(report, FingerprintRefreshReport)
        assert report.cancelled is True
        # start and finish both announce a busy-state change
        assert len(busy) >= 2
        assert center.start_fingerprints(context.fingerprints) is True
        assert _wait_fingerprint_idle(qapp, center) is True
        qapp.processEvents()
        assert len(finished) == 2
    finally:
        center.shutdown()


def test_task_center_fingerprint_failure_is_reported_and_pool_is_drained(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "fingerprint-fail-home", console_log=False)
    fake = _BlockingFingerprintIndex(fail=True)
    center = TaskCenter()
    failed: list[str] = []
    finished: list[object] = []
    center.fingerprints_failed.connect(failed.append)
    center.fingerprints_finished.connect(finished.append)
    try:
        assert center.start_fingerprints(fake) is True  # type: ignore[arg-type]
        assert fake.started.wait(3.0) is True
        center.cancel_fingerprints()
        assert _wait_fingerprint_idle(qapp, center) is True
        qapp.processEvents()
        assert failed == ["fingerprint storage unavailable"]
        assert finished == []
        assert center.fingerprint_active is False
        assert center.start_fingerprints(context.fingerprints) is True
        assert _wait_fingerprint_idle(qapp, center) is True
        qapp.processEvents()
        assert len(finished) == 1
    finally:
        center.shutdown()


def test_task_center_shutdown_cancels_and_waits_for_fingerprint_job(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "fingerprint-shutdown-home", console_log=False)
    fake = _BlockingFingerprintIndex()
    center = TaskCenter()
    finished: list[object] = []
    center.fingerprints_finished.connect(finished.append)
    assert center.start_fingerprints(fake) is True  # type: ignore[arg-type]
    assert fake.started.wait(3.0) is True
    center.shutdown(timeout_ms=3000)
    assert fake.cancelled.is_set() is True
    assert fake.returned.is_set() is True
    assert _wait_fingerprint_idle(qapp, center) is True
    qapp.processEvents()
    assert len(finished) == 1
    assert center.start_fingerprints(context.fingerprints) is False


class _BlockingScanService:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.returned = threading.Event()

    def scan(
        self,
        categories=None,
        root_ids=None,
        *,
        is_cancelled=None,
    ):
        del categories, root_ids
        self.started.set()
        while is_cancelled is None or not is_cancelled():
            time.sleep(0.005)
        self.cancelled.set()
        self.returned.set()
        raise LibraryScanCancelled("cancelled")


def test_task_center_cancels_library_scan_cooperatively(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "scan-cancel-home", console_log=False)
    fake = _BlockingScanService()
    center = TaskCenter()
    finished: list[object] = []
    cancelled: list[bool] = []
    center.scan_finished.connect(finished.append)
    center.scan_cancelled.connect(lambda: cancelled.append(True))
    try:
        assert center.start_scan(fake) is True  # type: ignore[arg-type]
        assert fake.started.wait(3.0) is True
        assert center.cancel_job("scan:library") is True
        deadline = time.monotonic() + 5.0
        while center.scan_active and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert fake.cancelled.is_set() and fake.returned.is_set()
        assert center.scan_active is False
        assert cancelled == [True] and finished == []

        assert center.begin_maintenance(1000) is True
        assert center.maintenance_active is True
        assert center.start_scan(fake) is False  # type: ignore[arg-type]
        center.end_maintenance()
        assert center.start_scan(context.library) is True
        deadline = time.monotonic() + 5.0
        while center.scan_active and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert center.scan_active is False
    finally:
        center.shutdown()


def test_begin_maintenance_stops_writer_jobs_and_blocks_new_work(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "maintenance-home", console_log=False)
    fake = _BlockingFingerprintIndex()
    center = TaskCenter()
    try:
        assert center.start_fingerprints(fake) is True  # type: ignore[arg-type]
        assert fake.started.wait(3.0) is True
        assert center.begin_maintenance(3000) is True
        assert center.maintenance_active is True
        assert center.begin_maintenance(1000) is False
        assert fake.cancelled.is_set() and fake.returned.is_set()
        assert center.start_fingerprints(context.fingerprints) is False
        assert center.start_scan(context.library) is False

        def runner(_context):
            raise AssertionError("maintenance must reject new jobs")

        assert center.start_job(JobSpec("blocked", "test", runner)) is False
        center.end_maintenance()
        qapp.processEvents()
        assert center.maintenance_active is False
        assert center.start_scan(context.library) is True
        deadline = time.monotonic() + 5.0
        while center.scan_active and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert center.scan_active is False
    finally:
        center.shutdown()
