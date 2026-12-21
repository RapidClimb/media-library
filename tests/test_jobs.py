from __future__ import annotations

import time

from media_library.tasks.jobs import JobEvent, JobManager, JobSpec


def _pump_until(qapp, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    qapp.processEvents()
    return bool(predicate())


def test_job_manager_runs_progress_and_finishes(qapp) -> None:
    manager = JobManager()
    events: list[JobEvent] = []
    manager.event.connect(events.append)

    def runner(ctx):
        ctx.report_progress(1, 2, "one")
        ctx.report_progress(2, 2, "two")
        return {"ok": True}

    assert manager.start(JobSpec("demo", "demo", runner)) is True
    assert manager.start(JobSpec("demo", "demo", runner)) is False  # single-flight
    assert _pump_until(
        qapp, lambda: any(event.event == "finished" and event.key == "demo" for event in events)
    )
    finished = next(event for event in events if event.event == "finished")
    assert finished.result == {"ok": True}
    progress = [event for event in events if event.event == "progress"]
    assert [(event.done, event.total, event.message) for event in progress] == [
        (1, 2, "one"),
        (2, 2, "two"),
    ]


def test_heavy_disk_group_runs_one_at_a_time(qapp) -> None:
    manager = JobManager()
    events: list[JobEvent] = []
    manager.event.connect(events.append)

    def runner(label):
        def inner(ctx):
            time.sleep(0.04)
            return label

        return inner

    manager.start(JobSpec("first", "scan", runner("first"), group="heavy_disk"))
    manager.start(JobSpec("second", "scan", runner("second"), group="heavy_disk"))
    assert _pump_until(
        qapp,
        lambda: sum(event.event == "finished" for event in events) == 2,
        timeout=4.0,
    )
    sequence = [
        (event.key, event.event) for event in events if event.event in {"started", "finished"}
    ]
    assert sequence == [
        ("first", "started"),
        ("first", "finished"),
        ("second", "started"),
        ("second", "finished"),
    ]


def test_job_cancel_marks_running_and_pending_jobs(qapp) -> None:
    manager = JobManager()
    events: list[JobEvent] = []
    manager.event.connect(events.append)

    def runner(ctx):
        while not ctx.is_cancelled():
            time.sleep(0.005)
        return "late-result"

    manager.start(JobSpec("cancel-me", "scan", runner, group="heavy_disk"))
    manager.start(JobSpec("pending", "scan", runner, group="heavy_disk"))
    assert _pump_until(qapp, lambda: any(event.event == "started" for event in events))
    assert manager.cancel("pending") is True
    assert manager.cancel("cancel-me") is True
    assert _pump_until(
        qapp,
        lambda: sum(event.event == "cancelled" for event in events) == 2,
        timeout=3.0,
    )
    cancelled = [event.key for event in events if event.event == "cancelled"]
    assert set(cancelled) == {"cancel-me", "pending"}
    assert not any(event.event == "finished" for event in events)
    manager.shutdown()


def test_global_heavy_disk_gate_serializes_across_managers(qapp) -> None:
    import threading

    first_manager = JobManager()
    second_manager = JobManager()
    release = threading.Event()
    started: list[str] = []

    def runner(label: str):
        def inner(_ctx):
            started.append(label)
            release.wait(timeout=3.0)
            return label

        return inner

    try:
        assert first_manager.start(JobSpec("disk-a", "scan", runner("a"), group="heavy_disk"))
        assert second_manager.start(JobSpec("disk-b", "scan", runner("b"), group="heavy_disk"))
        assert _pump_until(qapp, lambda: started == ["a"])
        time.sleep(0.08)
        qapp.processEvents()
        assert started == ["a"]
        release.set()
        assert _pump_until(qapp, lambda: started == ["a", "b"], timeout=4.0)
    finally:
        release.set()
        first_manager.shutdown()
        second_manager.shutdown()


def test_global_cover_art_gate_caps_concurrency_across_managers(qapp) -> None:
    import threading

    first_manager = JobManager()
    second_manager = JobManager()
    release = threading.Event()
    started: list[str] = []

    def runner(label: str):
        def inner(_ctx):
            started.append(label)
            release.wait(timeout=3.0)
            return label

        return inner

    try:
        assert first_manager.start(
            JobSpec("cover-a", "cover_art", runner("a"), group="cover_art", group_limit=2)
        )
        assert first_manager.start(
            JobSpec("cover-b", "cover_art", runner("b"), group="cover_art", group_limit=2)
        )
        assert second_manager.start(
            JobSpec("cover-c", "cover_art", runner("c"), group="cover_art", group_limit=2)
        )
        assert _pump_until(qapp, lambda: len(started) == 2)
        time.sleep(0.08)
        qapp.processEvents()
        assert len(started) == 2
        release.set()
        assert _pump_until(qapp, lambda: len(started) == 3, timeout=4.0)
    finally:
        release.set()
        first_manager.shutdown()
        second_manager.shutdown()


def test_pending_jobs_follow_priority_and_queue_limit(qapp, monkeypatch) -> None:
    import threading

    manager = JobManager()
    monkeypatch.setattr(manager, "_max_pending", 2)
    events: list[JobEvent] = []
    manager.event.connect(events.append)
    release = threading.Event()

    def blocking_runner(_ctx):
        release.wait(timeout=3.0)
        return "block"

    def label_runner(label: str):
        def inner(_ctx):
            return label

        return inner

    try:
        assert manager.start(
            JobSpec("block", "scan", blocking_runner, group="heavy_disk", priority=1)
        )
        assert manager.start(
            JobSpec("low", "scan", label_runner("low"), group="heavy_disk", priority=100)
        )
        assert manager.start(
            JobSpec("high", "scan", label_runner("high"), group="heavy_disk", priority=10)
        )
        # Queue is full (two pending) and duplicate keys are refused.
        assert (
            manager.start(JobSpec("extra", "scan", label_runner("extra"), group="heavy_disk"))
            is False
        )
        assert (
            manager.start(JobSpec("high", "scan", label_runner("high"), group="heavy_disk"))
            is False
        )
        assert manager.cancel("low") is True
        release.set()
        assert _pump_until(
            qapp,
            lambda: any(event.key == "high" and event.event == "finished" for event in events),
            timeout=3.0,
        )
        order = [event.key for event in events if event.event == "finished"]
        assert order == ["block", "high"]
        assert any(event.key == "low" and event.event == "cancelled" for event in events)
        assert not any(event.key == "extra" for event in events)
    finally:
        release.set()
        manager.shutdown()


def test_pending_high_priority_job_runs_before_older_low_priority_job(qapp) -> None:
    import threading

    manager = JobManager()
    events: list[JobEvent] = []
    manager.event.connect(events.append)
    release = threading.Event()

    def block(_ctx):
        release.wait(timeout=3.0)
        return "block"

    def job(label: str):
        return lambda _ctx: label

    try:
        assert manager.start(JobSpec("block", "scan", block, group="heavy_disk", priority=1))
        assert manager.start(
            JobSpec("older-low", "scan", job("low"), group="heavy_disk", priority=100)
        )
        assert manager.start(
            JobSpec("newer-high", "scan", job("high"), group="heavy_disk", priority=10)
        )
        release.set()
        assert _pump_until(
            qapp,
            lambda: sum(event.event == "finished" for event in events) >= 3,
            timeout=3.0,
        )
        finished = [event.key for event in events if event.event == "finished"]
        assert finished == ["block", "newer-high", "older-low"]
    finally:
        release.set()
        manager.shutdown()


def test_set_group_limit_and_cancel_group(qapp) -> None:
    import threading

    manager = JobManager()
    events: list[JobEvent] = []
    manager.event.connect(events.append)
    started: list[str] = []
    release = threading.Event()

    def blocking_runner(label: str):
        def inner(_ctx):
            started.append(label)
            release.wait(timeout=3.0)
            return label

        return inner

    try:
        manager.set_group_limit("custom", 1)
        assert manager.group_limits()["custom"] == 1
        assert manager.start(JobSpec("one", "custom", blocking_runner("one"), group="custom"))
        assert manager.start(JobSpec("two", "custom", blocking_runner("two"), group="custom"))
        assert _pump_until(qapp, lambda: started == ["one"])
        time.sleep(0.05)
        qapp.processEvents()
        assert started == ["one"]
        # Raising the group limit immediately pumps the queued job.
        manager.set_group_limit("custom", 2)
        assert _pump_until(qapp, lambda: started == ["one", "two"])
        manager.cancel_group("custom")
        release.set()
        assert _pump_until(
            qapp,
            lambda: sum(event.event == "cancelled" for event in events) == 2,
            timeout=3.0,
        )
        cancelled = {event.key for event in events if event.event == "cancelled"}
        assert cancelled == {"one", "two"}
        assert not any(event.event == "finished" for event in events)
        assert manager.active_keys() == ()
    finally:
        release.set()
        manager.shutdown()

    # Pending jobs in the cancelled group emit cancelled without waiting on the
    # running job's token or returning a finished event.
    pending_manager = JobManager()
    pending_events: list[JobEvent] = []
    pending_manager.event.connect(pending_events.append)
    pending_started: list[str] = []
    pending_release = threading.Event()

    def pending_runner(label: str):
        def inner(_ctx):
            pending_started.append(label)
            pending_release.wait(timeout=3.0)
            return label

        return inner

    try:
        pending_manager.set_group_limit("custom", 1)
        pending_manager.start(
            JobSpec("running", "custom", pending_runner("running"), group="custom")
        )
        pending_manager.start(JobSpec("queued", "custom", pending_runner("queued"), group="custom"))
        assert _pump_until(qapp, lambda: pending_started == ["running"])
        pending_manager.cancel_group("custom")
        assert any(event.key == "queued" and event.event == "cancelled" for event in pending_events)
        pending_release.set()
        assert _pump_until(
            qapp,
            lambda: sum(event.event == "cancelled" for event in pending_events) == 2,
            timeout=3.0,
        )
        assert pending_manager.active_keys() == ()
        assert not any(event.event == "finished" for event in pending_events)
    finally:
        pending_release.set()
        pending_manager.shutdown()
