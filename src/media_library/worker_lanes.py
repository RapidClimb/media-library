"""Multi-lane request transport for the isolated media worker.

Each lane owns one worker process, a serialized write lock and a reader thread
that routes response packets back to the waiting caller by request id.  A slow
request therefore blocks only its own lane instead of every caller sharing the
client; PDF operations keep affine to one lane so the worker-side document
cache stays warm.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .worker_protocol import (
    MAX_CONTROL_HEADER_BYTES,
    PROTOCOL_VERSION,
    FrameError,
    binary_length_from_control,
    encode_packet,
    max_binary_bytes_for_op,
    parse_control_header,
)

PDF_OPS = frozenset({"pdf_probe", "pdf_render_page"})


class LaneError(RuntimeError):
    """Transport-level worker error carrying a stable machine code."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class _Pending:
    request_id: int
    op: str
    generation: int
    event: threading.Event
    response: dict[str, Any] | None = None
    binary: bytes = b""
    error: LaneError | None = None


@dataclass(frozen=True, slots=True)
class _Cancelled:
    generation: int
    op: str


def _read_exact(stream: Any, size: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = size
    try:
        while remaining > 0:
            chunk = stream.read(remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
    except OSError, ValueError:
        return None
    return b"".join(chunks)


class WorkerLane:
    """One long-lived worker process with request demultiplexing."""

    def __init__(
        self,
        index: int,
        *,
        command: list[str],
        env: dict[str, str],
        cancel_grace_seconds: float,
    ) -> None:
        self.index = index
        self._command = command
        self._env = env
        self._cancel_grace = max(0.0, float(cancel_grace_seconds))
        self._state_lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._write_guard_lock = threading.Lock()
        self._active_write: tuple[object, subprocess.Popen[bytes], int] | None = None
        self._pending_lock = threading.Lock()
        self._pending: dict[int, _Pending] = {}
        self._control_ids: set[int] = set()
        self._cancelled: dict[int, _Cancelled] = {}
        self._timed_out: dict[int, _Cancelled] = {}
        self._next_request_id = 1
        self._process: subprocess.Popen[bytes] | None = None
        self._generation = 0
        self._closed = False

    @property
    def running(self) -> bool:
        process = self._process
        return process is not None and process.poll() is None

    @property
    def pid(self) -> int | None:
        process = self._process
        if process is None or process.poll() is not None:
            return None
        return process.pid

    def load(self) -> int:
        with self._pending_lock:
            return len(self._pending)

    def start(self) -> None:
        self._ensure_started()

    def _ensure_started(self) -> tuple[subprocess.Popen[bytes], int]:
        with self._state_lock:
            if self._closed:
                raise LaneError("worker client is closed", code="closed")
            process = self._process
            if process is not None and process.poll() is None:
                return process, self._generation
            if process is not None:
                self._reap_process(process)
                self._process = None
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            last_error: OSError | None = None
            for attempt in range(2):
                try:
                    process = subprocess.Popen(
                        self._command,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        env=self._env,
                        bufsize=0,
                        creationflags=creationflags,
                    )
                    break
                except OSError as exc:
                    last_error = exc
                    if attempt == 0:
                        time.sleep(0.05)
            else:
                raise LaneError(f"could not start media worker: {last_error}", code="start_failed")
            self._generation += 1
            generation = self._generation
            self._process = process
            reader = threading.Thread(
                target=self._reader_loop,
                args=(process, generation),
                name=f"media-worker-reader-{self.index}-{generation}",
                daemon=True,
            )
            reader.start()
            return process, generation

    def _reap_process(self, process: subprocess.Popen[bytes]) -> None:
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=0.5)
        except OSError, subprocess.TimeoutExpired:
            pass
        self._close_streams(process, stdin_timeout=1.0)

    def _close_stdin(
        self, process: subprocess.Popen[bytes], *, timeout: float | None = None
    ) -> bool:
        acquired = self._write_lock.acquire(
            timeout=-1 if timeout is None else max(0.0, float(timeout))
        )
        if not acquired:
            return False
        try:
            if process.stdin is not None and not process.stdin.closed:
                try:
                    process.stdin.close()
                except OSError, ValueError:
                    pass
            return True
        finally:
            self._write_lock.release()

    def _close_streams(
        self, process: subprocess.Popen[bytes], *, stdin_timeout: float | None = None
    ) -> None:
        self._close_stdin(process, timeout=stdin_timeout)
        if process.stdout is not None:
            try:
                process.stdout.close()
            except OSError:
                pass

    def _terminate_current(self, process: subprocess.Popen[bytes] | None, *, grace: float) -> None:
        if process is None:
            return
        try:
            if process.poll() is None:
                # Never wait indefinitely for an in-flight stdin writer.  If
                # the pipe is blocked, kill the process so the writer fails
                # instead of letting timeout/close paths hang on _write_lock.
                self._close_stdin(process, timeout=min(0.05, max(0.0, grace)))
                if grace > 0:
                    try:
                        process.wait(timeout=grace)
                    except subprocess.TimeoutExpired:
                        pass
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=0.4)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        try:
                            process.wait(timeout=0.4)
                        except subprocess.TimeoutExpired:
                            pass
        except OSError:
            try:
                process.kill()
            except OSError:
                pass
        finally:
            self._close_streams(process, stdin_timeout=1.0)

    def _detach_current(self, *, fail_code: str, expected_generation: int | None = None) -> None:
        with self._state_lock:
            if expected_generation is not None and self._generation != expected_generation:
                return
            process = self._process
            generation = self._generation
            self._process = None
            self._generation += 1
        self._fail_pending_generation(
            generation, LaneError("media worker was restarted", code=fail_code)
        )
        self._terminate_current(process, grace=0.05)

    def _fail_pending_generation(self, generation: int, error: LaneError) -> None:
        with self._pending_lock:
            items = [item for item in self._pending.values() if item.generation == generation]
            for item in items:
                self._pending.pop(item.request_id, None)
                item.error = error
                item.event.set()
            cancelled_ids = [
                request_id
                for request_id, cancelled in self._cancelled.items()
                if cancelled.generation == generation
            ]
            for request_id in cancelled_ids:
                self._cancelled.pop(request_id, None)
            timed_out_ids = [
                request_id
                for request_id, marker in self._timed_out.items()
                if marker.generation == generation
            ]
            for request_id in timed_out_ids:
                self._timed_out.pop(request_id, None)

    def _fail_all_pending(self, error: LaneError) -> None:
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
            self._cancelled.clear()
            self._timed_out.clear()
            for item in items:
                item.error = error
                item.event.set()

    def _protocol_fail(self, message: str, code: str = "protocol_error") -> None:
        with self._state_lock:
            process = self._process
            generation = self._generation
            self._process = None
            self._generation += 1
        self._fail_pending_generation(generation, LaneError(message, code=code))
        self._terminate_current(process, grace=0.05)

    def _abort_stalled_write(
        self, token: object, process: subprocess.Popen[bytes], generation: int
    ) -> None:
        """Kill a worker whose stdin pipe accepted no further bytes in budget."""
        with self._write_guard_lock:
            active = self._active_write
            if active is None or active[0] is not token:
                return
            self._active_write = None
        with self._state_lock:
            if self._process is not process or self._generation != generation:
                return
            self._process = None
            self._generation += 1
        self._fail_pending_generation(
            generation, LaneError("media worker stdin write stalled", code="worker_exited")
        )
        try:
            process.kill()
        except OSError:
            pass

    def _write_guarded(
        self,
        process: subprocess.Popen[bytes],
        generation: int,
        frame: bytes,
        *,
        timeout: float,
    ) -> None:
        """Write one frame while a watchdog can kill a stalled worker.

        The caller must hold ``_write_lock``.  The watchdog is cancelled as soon
        as the write returns or fails.
        """
        stdin = process.stdin
        if stdin is None:
            raise ValueError("worker stdin is unavailable")
        token = object()
        with self._write_guard_lock:
            self._active_write = (token, process, generation)
        watchdog = threading.Timer(
            max(0.01, float(timeout)),
            self._abort_stalled_write,
            args=(token, process, generation),
        )
        watchdog.daemon = True
        watchdog.start()
        try:
            stdin.write(frame)
            stdin.flush()
        finally:
            watchdog.cancel()
            with self._write_guard_lock:
                active = self._active_write
                if active is not None and active[0] is token:
                    self._active_write = None

    def _reader_loop(self, process: subprocess.Popen[bytes], generation: int) -> None:
        assert process.stdout is not None
        try:
            while True:
                header = _read_exact(process.stdout, 4)
                if header is None:
                    self._on_reader_exit(process, generation, "media worker closed the connection")
                    return
                import struct

                (length,) = struct.unpack(">I", header)
                if length <= 0 or length > MAX_CONTROL_HEADER_BYTES:
                    self._on_reader_protocol_error(
                        process, generation, "invalid worker response frame"
                    )
                    return
                payload = _read_exact(process.stdout, length)
                if payload is None:
                    self._on_reader_exit(process, generation, "media worker response truncated")
                    return
                try:
                    response = parse_control_header(payload)
                    binary_length = binary_length_from_control(
                        response,
                        max_binary_bytes=max_binary_bytes_for_op(
                            self._pending_op(response.get("request_id"))
                        ),
                    )
                except FrameError:
                    self._on_reader_protocol_error(
                        process, generation, "invalid worker response header"
                    )
                    return
                if not response.get("ok") and binary_length:
                    self._on_reader_protocol_error(
                        process, generation, "error response has binary payload"
                    )
                    return
                binary = b""
                if binary_length:
                    binary = _read_exact(process.stdout, binary_length) or b""
                    if len(binary) != binary_length:
                        self._on_reader_exit(process, generation, "media worker response truncated")
                        return
                if not self._dispatch(process, generation, response, binary):
                    return
        except Exception:
            self._on_reader_protocol_error(process, generation, "media worker reader failed")

    def _pending_op(self, request_id: object) -> str:
        if isinstance(request_id, int) and not isinstance(request_id, bool):
            with self._pending_lock:
                pending = self._pending.get(request_id)
                if pending is not None:
                    return pending.op
                cancelled = self._cancelled.get(request_id)
                if cancelled is not None:
                    return cancelled.op
                timed_out = self._timed_out.get(request_id)
                if timed_out is not None:
                    return timed_out.op
        return ""

    def _dispatch(
        self,
        process: subprocess.Popen[bytes],
        generation: int,
        response: dict[str, Any],
        binary: bytes,
    ) -> bool:
        request_id = response.get("request_id")
        if not isinstance(request_id, int) or isinstance(request_id, bool):
            self._on_reader_protocol_error(process, generation, "invalid worker response id")
            return False
        with self._pending_lock:
            control = request_id in self._control_ids
            cancelled = request_id in self._cancelled
            timed_out = request_id in self._timed_out
            if control:
                self._control_ids.discard(request_id)
                pending = None
            elif cancelled:
                self._cancelled.pop(request_id, None)
                pending = None
            elif timed_out:
                self._timed_out.pop(request_id, None)
                pending = None
            else:
                pending = self._pending.get(request_id)
        if control or cancelled or timed_out:
            return True
        if pending is None:
            with self._state_lock:
                stale = self._process is not process or self._generation != generation
            if stale:
                return True
            self._on_reader_protocol_error(process, generation, "worker response id mismatch")
            return False
        if pending.generation != generation:
            with self._pending_lock:
                if self._pending.get(request_id) is pending:
                    self._pending.pop(request_id, None)
                pending.error = LaneError("media worker was restarted", code="worker_restarted")
                pending.event.set()
            return True
        if response.get("protocol_version") != PROTOCOL_VERSION:
            self._on_reader_protocol_error(process, generation, "worker protocol version mismatch")
            return False
        with self._pending_lock:
            if self._pending.get(request_id) is not pending or request_id in self._cancelled:
                return True
            self._pending.pop(request_id, None)
            pending.response = response
            pending.binary = binary
            pending.event.set()
        return True

    def _on_reader_exit(
        self, process: subprocess.Popen[bytes], generation: int, message: str
    ) -> None:
        with self._state_lock:
            if self._process is process and self._generation == generation:
                self._process = None
        self._fail_pending_generation(generation, LaneError(message, code="worker_exited"))
        self._terminate_current(process, grace=0.0)

    def _on_reader_protocol_error(
        self, process: subprocess.Popen[bytes], generation: int, message: str
    ) -> None:
        with self._state_lock:
            if self._process is process and self._generation == generation:
                self._process = None
                self._generation += 1
        self._fail_pending_generation(generation, LaneError(message, code="protocol_error"))
        self._terminate_current(process, grace=0.05)

    def request(
        self,
        op: str,
        params: Mapping[str, Any] | None,
        *,
        timeout: float,
        on_request_id: Any = None,
    ) -> tuple[dict[str, Any], bytes]:
        deadline = time.monotonic() + max(0.0, float(timeout))
        process, generation = self._ensure_started()
        with self._pending_lock:
            if self._closed:
                raise LaneError("worker client is closed", code="closed")
            request_id = self._next_request_id
            self._next_request_id += 1
        pending = _Pending(
            request_id=request_id,
            op=op,
            generation=generation,
            event=threading.Event(),
        )
        message = {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": request_id,
            "op": op,
            "params": dict(params or {}),
        }
        try:
            frame = encode_packet(message)
        except FrameError as exc:
            self._protocol_fail("invalid worker request frame")
            raise LaneError(str(exc), code="protocol_error") from exc
        write_error: Exception | None = None
        with self._write_lock:
            if self._closed:
                raise LaneError("worker client is closed", code="closed")
            if (
                self._process is not process
                or self._generation != generation
                or process.poll() is not None
                or process.stdin is None
            ):
                raise LaneError("media worker was restarted", code="worker_restarted")
            with self._pending_lock:
                self._pending[request_id] = pending
            write_budget = max(0.01, deadline - time.monotonic())
            try:
                self._write_guarded(process, generation, frame, timeout=write_budget)
            except (OSError, ValueError) as exc:
                with self._pending_lock:
                    self._pending.pop(request_id, None)
                write_error = exc

        if write_error is not None:
            self._on_reader_exit(process, generation, "media worker pipe closed")
            raise LaneError("media worker pipe closed", code="worker_exited") from write_error
        # Notify only after the request frame is on the pipe and outside _write_lock
        # so an immediate cancel cannot send its notice ahead of the request or deadlock.
        if on_request_id is not None:
            on_request_id(request_id)

        if not pending.event.wait(timeout):
            with self._pending_lock:
                still = self._pending.pop(request_id, None)
                if still is not None:
                    self._timed_out[request_id] = _Cancelled(pending.generation, pending.op)
            if still is not None:
                try:
                    self._detach_current(
                        fail_code="worker_restarted",
                        expected_generation=pending.generation,
                    )
                finally:
                    with self._pending_lock:
                        self._timed_out.pop(request_id, None)
                raise LaneError("media worker request timed out", code="timeout")
            # The response or failure was published while the timeout expired.
        if pending.error is not None:
            raise pending.error
        if pending.response is None:
            raise LaneError("media worker exited", code="worker_exited")
        return pending.response, pending.binary

    def cancel(self, request_id: int) -> bool:
        with self._pending_lock:
            pending = self._pending.pop(request_id, None)
            if pending is None:
                return False
            self._cancelled[request_id] = _Cancelled(pending.generation, pending.op)
            pending.error = LaneError("media worker request cancelled", code="cancelled")
            pending.event.set()
        if self._cancel_grace > 0:
            timer = threading.Timer(
                self._cancel_grace, self._force_cancel, args=(request_id, pending.generation)
            )
            timer.daemon = True
            timer.start()
            self._send_cancel_notice(request_id)
        else:
            self._force_cancel(request_id, pending.generation)
        return True

    def _send_cancel_notice(self, target_id: int) -> None:
        grace = self._cancel_grace
        if grace <= 0:
            return
        deadline = time.monotonic() + grace
        with self._state_lock:
            process = self._process
            if process is None or process.poll() is not None or process.stdin is None:
                return
            generation = self._generation
        with self._pending_lock:
            notice_id = self._next_request_id
            self._next_request_id += 1
        frame = encode_packet(
            {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": notice_id,
                "op": "cancel",
                "params": {"request_id": target_id},
            }
        )
        with self._pending_lock:
            self._control_ids.add(notice_id)
        discard = True
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not self._write_lock.acquire(timeout=remaining):
                return
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                with self._state_lock:
                    if (
                        self._process is not process
                        or self._generation != generation
                        or process.poll() is not None
                    ):
                        return
                self._write_guarded(process, generation, frame, timeout=remaining)
                discard = False
            finally:
                self._write_lock.release()
        except OSError, ValueError:
            discard = True
        finally:
            if discard:
                with self._pending_lock:
                    self._control_ids.discard(notice_id)

    def _force_cancel(self, request_id: int, generation: int) -> None:
        with self._pending_lock:
            marker = self._cancelled.get(request_id)
            if marker is None or marker.generation != generation:
                return
            self._cancelled.pop(request_id, None)
            control = set(self._control_ids)
        with self._state_lock:
            if self._generation == generation and self._process is not None:
                process = self._process
                self._process = None
                self._generation += 1
                needs_kill = True
            else:
                process = None
                needs_kill = False
        if needs_kill:
            self._fail_pending_generation(
                generation, LaneError("media worker was restarted", code="worker_restarted")
            )
            self._terminate_current(process, grace=0.05)
        with self._pending_lock:
            self._control_ids.difference_update(control)

    def close(self, timeout: float = 2.0) -> None:
        with self._state_lock:
            self._closed = True
            process = self._process
            self._process = None
            self._generation += 1
        self._fail_all_pending(LaneError("worker client is closed", code="closed"))
        self._terminate_current(process, grace=min(0.15, max(0.0, timeout)))


class WorkerLanePool:
    """Small fixed pool of worker lanes with PDF affinity and cancel routing."""

    def __init__(
        self,
        *,
        command: list[str],
        env: dict[str, str],
        pool_size: int = 2,
        cancel_grace_seconds: float = 3.0,
        close_budget_seconds: float = 2.0,
    ) -> None:
        size = max(1, int(pool_size))
        self._lanes = [
            WorkerLane(
                index,
                command=command,
                env=env,
                cancel_grace_seconds=cancel_grace_seconds,
            )
            for index in range(size)
        ]
        self._close_budget = max(0.1, float(close_budget_seconds))
        self._closed = False
        self._lock = threading.Lock()
        self._inflight = [0] * size

    @property
    def pool_size(self) -> int:
        return len(self._lanes)

    @property
    def running(self) -> bool:
        return any(lane.running for lane in self._lanes)

    @property
    def pid(self) -> int | None:
        for lane in self._lanes:
            pid = lane.pid
            if pid is not None:
                return pid
        return None

    @property
    def pids(self) -> tuple[int, ...]:
        return tuple(pid for lane in self._lanes if (pid := lane.pid) is not None)

    def start(self) -> None:
        with self._lock:
            if self._closed:
                raise LaneError("worker client is closed", code="closed")
            self._lanes[self._select_lane_index("ping", {})].start()

    def _affinity_lane(self, path: object) -> WorkerLane:
        text = os.path.abspath(str(path)) if path else ""
        try:
            stat = os.stat(text)
            key = f"{text}\0{stat.st_size}\0{stat.st_mtime_ns}"
        except OSError:
            key = text
        import hashlib

        digest = hashlib.blake2b(key.encode("utf-8", "surrogatepass"), digest_size=8).digest()
        index = int.from_bytes(digest, "big") % len(self._lanes)
        return self._lanes[index]

    def _select_lane_index(self, op: str, params: Mapping[str, Any] | None) -> int:
        if op in PDF_OPS and params is not None:
            return self._affinity_lane(params.get("path")).index
        return min(
            range(len(self._lanes)),
            key=lambda index: (self._inflight[index] + self._lanes[index].load(), index),
        )

    def request(
        self,
        op: str,
        params: Mapping[str, Any] | None,
        *,
        timeout: float,
        on_request_id: Any = None,
    ) -> tuple[dict[str, Any], bytes]:
        with self._lock:
            if self._closed:
                raise LaneError("worker client is closed", code="closed")
            index = self._select_lane_index(op, params)
            self._inflight[index] += 1
        try:
            return self._lanes[index].request(
                op, params, timeout=timeout, on_request_id=on_request_id
            )
        finally:
            with self._lock:
                self._inflight[index] = max(0, self._inflight[index] - 1)

    def cancel(self, request_id: int) -> bool:
        for lane in self._lanes:
            if lane.cancel(request_id):
                return True
        return False

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        deadline = time.monotonic() + self._close_budget
        for lane in self._lanes:
            remaining = max(0.05, deadline - time.monotonic())
            lane.close(timeout=min(0.2, remaining))
