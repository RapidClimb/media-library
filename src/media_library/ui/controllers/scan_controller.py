"""Pure-Python scan coordination state machine for the main window (B4).

The controller owns scan / mixed-scan / automatic-fingerprint status and
pending-rescan decisions.  Qt tasks, timers, widgets and logging stay in the
``ScanMixin`` adapter, which keeps the legacy attributes as compatibility
properties.
"""

from __future__ import annotations

__all__ = ["ScanController"]


class ScanController:
    """State machine for library / mixed scans and automatic fingerprints."""

    def __init__(self) -> None:
        self.scanning = False
        self.scan_error: str | None = None
        self.pending_rescan = False
        self.scan_started_once = False
        self.last_scan_report: object | None = None
        self.mixed_scanning = False
        self.mixed_scan_error: str | None = None
        self.last_mixed_report: object | None = None
        self.fingerprint_progress: tuple[int, int] | None = None
        self.fingerprint_error: str | None = None
        self.last_fingerprint_report: object | None = None
        self.auto_fingerprint_rerun = False

    # ------------------------------------------------------------------ library scan
    def request_scan(self) -> bool:
        """Enter scanning; return ``False`` when a rescan was queued instead."""
        if self.scanning:
            self.pending_rescan = True
            return False
        self.scanning = True
        self.scan_started_once = True
        self.pending_rescan = False
        self.scan_error = None
        return True

    def scan_start_failed(self) -> None:
        """The task center refused to start the scan job."""
        self.scanning = False

    def finish_scan(self, report: object) -> bool:
        """Record a finished scan; return ``True`` when a queued rescan should start."""
        self.scanning = False
        self.last_scan_report = report
        self.scan_error = None
        return self._consume_pending_rescan()

    def fail_scan(self, message: str) -> bool:
        """Record a failed scan; return ``True`` when a queued rescan should start."""
        self.scanning = False
        self.scan_error = message
        return self._consume_pending_rescan()

    def cancel_scan(self) -> None:
        self.scanning = False
        self.pending_rescan = False
        self.scan_error = None

    def _consume_pending_rescan(self) -> bool:
        if self.pending_rescan:
            self.pending_rescan = False
            return True
        return False

    # ------------------------------------------------------------------ mixed scan
    def begin_mixed_scan(self) -> bool:
        """Enter mixed scanning; return ``False`` when one is already running."""
        if self.mixed_scanning:
            return False
        self.mixed_scanning = True
        self.mixed_scan_error = None
        return True

    def mixed_scan_start_failed(self) -> None:
        self.mixed_scanning = False

    def finish_mixed_scan(self, report: object) -> None:
        self.mixed_scanning = False
        self.last_mixed_report = report
        self.mixed_scan_error = None

    def fail_mixed_scan(self, message: str) -> None:
        self.mixed_scanning = False
        self.mixed_scan_error = message

    # ------------------------------------------------------------------ fingerprints
    def fingerprints_started(self) -> None:
        self.fingerprint_progress = (0, 0)
        self.fingerprint_error = None
        self.last_fingerprint_report = None

    def fingerprints_progressed(self, done: int, total: int) -> None:
        self.fingerprint_progress = (int(done), int(total))

    def fingerprints_finished(self, report: object, *, valid: bool) -> None:
        self.fingerprint_progress = None
        if valid:
            self.last_fingerprint_report = report
            self.fingerprint_error = None
        else:
            self.last_fingerprint_report = None
            self.fingerprint_error = "Unexpected fingerprint result"

    def fingerprints_cancelled(self) -> None:
        self.fingerprint_progress = None
        self.fingerprint_error = None
        self.last_fingerprint_report = None
        self.auto_fingerprint_rerun = False

    def fingerprints_failed(self, message: str) -> None:
        self.fingerprint_progress = None
        self.fingerprint_error = message or "Fingerprint refresh failed"
        self.last_fingerprint_report = None
