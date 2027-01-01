from __future__ import annotations

import sys
import threading
import time

from media_library.media_worker_client import MediaWorkerClient, MediaWorkerError

_STALLED_WORKER = "import time; time.sleep(3.0)"


def _stalled_client(timeout: float) -> MediaWorkerClient:
    return MediaWorkerClient(
        timeout=timeout,
        command=[sys.executable, "-c", _STALLED_WORKER],
        pool_size=1,
        cancel_grace_seconds=0.05,
    )


def test_blocked_stdin_write_is_bounded_by_request_timeout() -> None:
    client = _stalled_client(timeout=0.25)
    errors: list[BaseException] = []
    elapsed: list[float] = []
    started = time.monotonic()

    def run() -> None:
        try:
            client.request("ping", {"blob": "x" * 900_000}, timeout=0.25)
        except BaseException as exc:
            errors.append(exc)
        finally:
            elapsed.append(time.monotonic() - started)

    thread = threading.Thread(target=run)
    try:
        thread.start()
        thread.join(1.3)
        still_blocked = thread.is_alive()
        if still_blocked:
            thread.join(4.0)
        assert not still_blocked, "a blocked worker stdin write ignored the request timeout"
        assert errors and isinstance(errors[0], MediaWorkerError)
        assert elapsed and elapsed[0] < 1.3
    finally:
        client.close()


def test_close_does_not_wait_for_a_blocked_stdin_writer() -> None:
    client = _stalled_client(timeout=10.0)
    errors: list[BaseException] = []

    def run() -> None:
        try:
            client.request("ping", {"blob": "x" * 900_000}, timeout=10.0)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run)
    try:
        thread.start()
        time.sleep(0.4)
        started = time.monotonic()
        client.close()
        close_elapsed = time.monotonic() - started
        thread.join(2.0)
        assert close_elapsed < 1.2, (
            f"close waited for the blocked pipe writer ({close_elapsed:.2f}s)"
        )
        assert not thread.is_alive()
        assert errors and isinstance(errors[0], MediaWorkerError)
    finally:
        client.close()
