"""Concurrency, routing, cancellation and shutdown tests for worker lanes."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from media_library import worker_lanes as worker_lanes_module
from media_library.media_worker_client import MediaWorkerClient, MediaWorkerError
from media_library.worker_lanes import LaneError, WorkerLane

_FAKE_WORKER = r"""
import json, os, pathlib, struct, sys, time

marker = pathlib.Path(sys.argv[1])

def read_packet():
    raw = sys.stdin.buffer.read(4)
    if len(raw) < 4:
        return None
    length = struct.unpack('>I', raw)[0]
    payload = sys.stdin.buffer.read(length)
    if len(payload) != length:
        return None
    return json.loads(payload.decode('utf-8'))

def send(message, binary=b''):
    message['protocol_version'] = 2
    message['binary_length'] = len(binary)
    raw = json.dumps(message).encode('utf-8')
    sys.stdout.buffer.write(struct.pack('>I', len(raw)) + raw + binary)
    sys.stdout.buffer.flush()

while True:
    packet = read_packet()
    if packet is None:
        break
    op = packet.get('op')
    rid = packet.get('request_id')
    params = packet.get('params') or {}
    if op == 'cancel':
        send({'request_id': rid, 'ok': True, 'result': {'cancelled': True}})
        continue
    if params.get('bad_protocol'):
        bad = {
            'request_id': rid,
            'ok': True,
            'result': {'pong': True},
            'protocol_version': 1,
            'binary_length': 0,
        }
        raw = json.dumps(bad).encode('utf-8')
        sys.stdout.buffer.write(struct.pack('>I', len(raw)) + raw)
        sys.stdout.buffer.flush()
        continue
    if op == 'decode_image' and params.get('slow'):
        try:
            marker.write_text(str(os.getpid()), encoding='utf-8')
        except OSError:
            pass
        time.sleep(float(params.get('seconds', 0.4)))
        send(
            {'request_id': rid, 'ok': True, 'result': {'mime': 'png', 'width': 1, 'height': 1}},
            b'x' * int(params.get('binary_bytes', 32)),
        )
        continue
    if op in ('slow', 'pdf_probe') and (op == 'slow' or params.get('slow')):
        try:
            marker.write_text(str(os.getpid()), encoding='utf-8')
        except OSError:
            pass
        time.sleep(float(params.get('seconds', 2.5)))
    result = {'pid': os.getpid()}
    if op == 'ping':
        result['pong'] = True
    send({'request_id': rid, 'ok': True, 'result': result})
"""


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _wait_dead(pids: list[int], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and any(_pid_alive(pid) for pid in pids):
        time.sleep(0.02)


def _make_client(
    tmp_path: Path, *, pool_size: int = 2, timeout: float = 10.0, cancel_grace: float = 3.0
) -> tuple[MediaWorkerClient, Path]:
    marker = tmp_path / f"marker-{time.monotonic_ns()}.txt"
    command = [sys.executable, "-c", _FAKE_WORKER, str(marker)]
    client = MediaWorkerClient(
        timeout=timeout,
        command=command,
        pool_size=pool_size,
        cancel_grace_seconds=cancel_grace,
    )
    return client, marker


def _wait_marker(marker: Path, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert marker.exists(), "slow request was not dispatched"


def test_slow_request_does_not_block_ping_or_close(tmp_path: Path) -> None:
    client, marker = _make_client(tmp_path)
    errors: list[BaseException] = []

    def run_slow() -> None:
        try:
            client.request("slow", {"seconds": 2.5}, timeout=5.0)
        except BaseException as exc:  # asserted after joining
            errors.append(exc)

    thread = threading.Thread(target=run_slow)
    try:
        thread.start()
        _wait_marker(marker)
        started = time.monotonic()
        assert client.request("ping", timeout=1.0)["pong"] is True
        assert time.monotonic() - started < 1.0
        started = time.monotonic()
        client.close()
        assert time.monotonic() - started < 1.0
        thread.join(2.0)
        assert errors and isinstance(errors[0], MediaWorkerError)
    finally:
        client.close()


def test_protocol_version_mismatch_fails_immediately_with_protocol_error(
    tmp_path: Path,
) -> None:
    client, _marker = _make_client(tmp_path, pool_size=1, timeout=3.0)
    try:
        started = time.monotonic()
        with pytest.raises(MediaWorkerError) as exc_info:
            client.request("ping", {"bad_protocol": True}, timeout=3.0)
        elapsed = time.monotonic() - started
        assert exc_info.value.code == "protocol_error"
        assert elapsed < 2.0, f"protocol mismatch waited for the timeout ({elapsed:.2f}s)"
    finally:
        client.close()


def test_two_slow_requests_run_in_parallel_across_lanes(tmp_path: Path) -> None:
    client, marker = _make_client(tmp_path)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []
    pids: list[int] = []

    def run_slow() -> None:
        try:
            barrier.wait(2.0)
            result = client.request("slow", {"seconds": 1.0}, timeout=5.0)
            pids.append(int(result["pid"]))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run_slow) for _ in range(2)]
    try:
        started = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5.0)
        elapsed = time.monotonic() - started
        assert errors == []
        assert len(pids) == 2 and pids[0] != pids[1]
        assert elapsed < 1.5
        assert marker.exists()
    finally:
        client.close()


def test_timeout_restarts_only_the_timed_out_lane(tmp_path: Path) -> None:
    client, marker = _make_client(tmp_path, timeout=0.3)
    try:
        first = client.request("whoami")
        assert first["pid"] > 0
        lane_a_pid = client.pid
        assert lane_a_pid is not None
        # Start a second lane while the first one is busy so it stays unaffected.
        errors: list[BaseException] = []

        def run_slow() -> None:
            try:
                client.request("slow", {"seconds": 5.0}, timeout=0.4)
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=run_slow)
        thread.start()
        _wait_marker(marker)
        lane_b = client.request("ping", timeout=1.0)
        assert lane_b["pong"] is True
        all_pids = client.pids
        lane_b_pid = next(pid for pid in all_pids if pid != lane_a_pid)
        assert lane_b_pid in all_pids
        thread.join(3.0)
        assert errors and isinstance(errors[0], MediaWorkerError)
        assert errors[0].code == "timeout"
        # Timeout killed the busy lane; the other lane stays alive.
        _wait_dead([lane_a_pid])
        assert not _pid_alive(lane_a_pid)
        assert client.request("ping", timeout=1.0)["pong"] is True
        recorded = list(client.pids)
        assert lane_b_pid in recorded
        assert lane_a_pid not in recorded
    finally:
        pids = list(client.pids)
        client.close()
        _wait_dead(pids)
        assert not any(_pid_alive(pid) for pid in pids)


def test_cancel_wakes_caller_and_hard_cancel_recycles_stuck_lane(tmp_path: Path) -> None:
    client, marker = _make_client(tmp_path, timeout=10.0, cancel_grace=0.3)
    request_ids: list[int] = []
    errors: list[BaseException] = []

    def run_slow() -> None:
        try:
            client.request(
                "slow",
                {"seconds": 10.0},
                timeout=10.0,
                on_request_id=request_ids.append,
            )
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run_slow)
    pids_before: list[int] = []
    try:
        thread.start()
        _wait_marker(marker)
        pids_before = list(client.pids)
        deadline = time.monotonic() + 2.0
        while not request_ids and time.monotonic() < deadline:
            time.sleep(0.01)
        assert request_ids
        started = time.monotonic()
        assert client.cancel(request_ids[0]) is True
        thread.join(2.0)
        assert time.monotonic() - started < 1.0
        assert errors and isinstance(errors[0], MediaWorkerError)
        assert errors[0].code == "cancelled"
        assert client.cancel(request_ids[0]) is False
        time.sleep(0.6)
        assert not any(_pid_alive(pid) for pid in pids_before)
        assert client.request("ping", timeout=2.0)["pong"] is True
    finally:
        client.close()
        _wait_dead(pids_before + list(client.pids))
        assert not any(_pid_alive(pid) for pid in pids_before)


def test_cancel_discards_binary_response_without_killing_lane(tmp_path: Path) -> None:
    client, marker = _make_client(tmp_path, pool_size=1, timeout=10.0, cancel_grace=3.0)
    request_ids: list[int] = []
    slow_errors: list[BaseException] = []
    ping_result: list[bool] = []
    ping_errors: list[BaseException] = []

    def run_slow() -> None:
        try:
            client.request(
                "decode_image",
                {"slow": True, "seconds": 0.4, "binary_bytes": 32},
                timeout=10.0,
                on_request_id=request_ids.append,
            )
        except BaseException as exc:
            slow_errors.append(exc)

    def run_ping() -> None:
        try:
            result = client.request("ping", timeout=5.0)
            ping_result.append(isinstance(result, dict) and result.get("pong") is True)
        except BaseException as exc:
            ping_errors.append(exc)

    slow_thread = threading.Thread(target=run_slow)
    ping_thread = threading.Thread(target=run_ping)
    pids_before: list[int] = []
    try:
        slow_thread.start()
        _wait_marker(marker)
        pids_before = list(client.pids)
        ping_thread.start()
        deadline = time.monotonic() + 2.0
        while not request_ids and time.monotonic() < deadline:
            time.sleep(0.01)
        assert request_ids
        assert client.cancel(request_ids[0]) is True
        slow_thread.join(2.0)
        ping_thread.join(5.0)
        assert slow_errors and isinstance(slow_errors[0], MediaWorkerError)
        assert slow_errors[0].code == "cancelled"
        assert not ping_errors, ping_errors
        assert ping_result == [True]
        assert list(client.pids) == pids_before
    finally:
        client.close()
        _wait_dead(pids_before + list(client.pids))
        assert not any(_pid_alive(pid) for pid in pids_before)


class _UnitStdin:
    """Deterministic pipe stand-in for unit-testing lane write/close races."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.closed_flag = False
        self.close_count = 0
        self.block_writes = False
        self.write_started = threading.Event()
        self.allow_write_finish = threading.Event()

    @property
    def closed(self) -> bool:
        return self.closed_flag

    def write(self, data: bytes) -> int:
        if self.block_writes:
            self.write_started.set()
            self.allow_write_finish.wait(2.0)
        if self.closed_flag:
            raise ValueError("I/O operation on closed file")
        self.writes.append(data)
        return len(data)

    def flush(self) -> None:
        if self.closed_flag:
            raise ValueError("I/O operation on closed file")

    def close(self) -> None:
        self.closed_flag = True
        self.close_count += 1


class _UnitProcess:
    def __init__(self, stdin: _UnitStdin) -> None:
        self.stdin = stdin
        self.stdout = None

    def poll(self) -> None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        pass

    def terminate(self) -> None:
        pass


def _unit_lane(
    monkeypatch: pytest.MonkeyPatch, stdin: _UnitStdin, *, cancel_grace: float = 30.0
) -> tuple[WorkerLane, _UnitProcess]:
    lane = WorkerLane(0, command=["fake-worker"], env={}, cancel_grace_seconds=cancel_grace)
    process = _UnitProcess(stdin)
    monkeypatch.setattr(lane, "_process", process)
    monkeypatch.setattr(lane, "_generation", 1)
    monkeypatch.setattr(lane, "_ensure_started", lambda: (process, 1))
    return lane, process


def test_request_closed_stdin_value_error_maps_to_lane_error_without_leak(monkeypatch) -> None:
    stdin = _UnitStdin()
    stdin.close()
    lane, _process = _unit_lane(monkeypatch, stdin)
    try:
        with pytest.raises(LaneError) as exc_info:
            lane.request("ping", {}, timeout=0.5)
        assert exc_info.value.code == "worker_exited"
        assert lane.load() == 0
    finally:
        lane.close()


def test_stdin_close_is_serialized_with_inflight_write(monkeypatch) -> None:
    stdin = _UnitStdin()
    stdin.block_writes = True
    lane, _process = _unit_lane(monkeypatch, stdin)
    errors: list[BaseException] = []

    def run_request() -> None:
        try:
            lane.request("ping", {}, timeout=5.0)
        except BaseException as exc:
            errors.append(exc)

    writer = threading.Thread(target=run_request)
    try:
        writer.start()
        assert stdin.write_started.wait(2.0)
        closer = threading.Thread(target=lane.close)
        closer.start()
        # Give the closer thread a chance to reach stdin.close while write is blocked.
        time.sleep(0.1)
        assert stdin.close_count == 0, "stdin closed while a frame write was still in flight"
        stdin.allow_write_finish.set()
        writer.join(2.0)
        closer.join(2.0)
        assert not writer.is_alive() and not closer.is_alive()
        assert errors and isinstance(errors[0], LaneError)
        assert errors[0].code in {"closed", "worker_exited", "worker_restarted"}
        assert lane.load() == 0
    finally:
        stdin.allow_write_finish.set()
        lane.close()


def test_cancel_from_on_request_id_writes_request_before_cancel_notice(monkeypatch) -> None:
    stdin = _UnitStdin()
    lane, _process = _unit_lane(monkeypatch, stdin, cancel_grace=30.0)
    monkeypatch.setattr(
        worker_lanes_module,
        "encode_packet",
        lambda message: f"{message['op']}:{message['request_id']}".encode(),
    )

    def cancel_immediately(request_id: int) -> None:
        lane.cancel(request_id)

    try:
        with pytest.raises(LaneError) as exc_info:
            lane.request("ping", {}, timeout=1.0, on_request_id=cancel_immediately)
        assert exc_info.value.code == "cancelled"
        wire_texts = [chunk.decode("utf-8") for chunk in stdin.writes]
        assert len(wire_texts) == 2, wire_texts
        assert wire_texts[0].startswith("ping:")
        assert wire_texts[1].startswith("cancel:")
        assert lane.load() == 0
    finally:
        lane.close()
