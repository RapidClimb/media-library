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
