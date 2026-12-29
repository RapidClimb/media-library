"""First-run onboarding state and scan-receipt summaries (N-17).

The onboarding marker is local UI state (``data/onboarding.json``); it never
touches the database or the settings schema.  Scan receipts are derived from
the existing ``ActivityRecord`` and ``ScanReport`` so failures can only expose
translated, already-classified reasons -- never raw paths or credentials.
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .activity import (
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    ActivityRecord,
    classify_activity_error,
)
from .json_store import write_json_atomic
from .library.models import ScanReport

logger = logging.getLogger(__name__)

ONBOARDING_SCHEMA_VERSION = 1
OFFLINE_REASON_KEY = "onboarding.receipt.reason.offline"
_MAX_REASON_KEYS = 3


@dataclass(frozen=True, slots=True)
class OnboardingState:
    completed: bool = False
    skipped: bool = False
    completed_at: float | None = None


class OnboardingStore:
    """Atomic, schema-versioned local marker for the first-run wizard."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self.last_error: str | None = None

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> OnboardingState:
        self.last_error = None
        if not self._path.exists():
            return OnboardingState()
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except OSError, ValueError, TypeError:
            self.last_error = "read"
            logger.warning("Could not read onboarding state; starting fresh.")
            return OnboardingState()
        state = _state_from_payload(payload)
        if state is None:
            self.last_error = "invalid"
            logger.warning("Ignoring invalid onboarding state payload.")
            return OnboardingState()
        return state

    def mark_completed(self, *, skipped: bool = False) -> bool:
        state = OnboardingState(
            completed=True,
            skipped=bool(skipped),
            completed_at=time.time(),
        )
        payload = {
            "schema": ONBOARDING_SCHEMA_VERSION,
            "completed": state.completed,
            "skipped": state.skipped,
            "completed_at": state.completed_at,
        }
        try:
            write_json_atomic(self._path, payload)
        except OSError as exc:
            self.last_error = "write"
            logger.warning("Could not persist onboarding state: %s", exc)
            return False
        self.last_error = None
        return True


def _state_from_payload(payload: object) -> OnboardingState | None:
    if not isinstance(payload, Mapping):
        return None
    schema = payload.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int):
        return None
    if schema != ONBOARDING_SCHEMA_VERSION:
        return None
    completed = payload.get("completed")
    skipped = payload.get("skipped", False)
    completed_at = payload.get("completed_at")
    if not isinstance(completed, bool) or not isinstance(skipped, bool):
        return None
    completed_at_value: float | None = None
    if completed_at is not None:
        if isinstance(completed_at, bool) or not isinstance(completed_at, (int, float)):
            return None
        try:
            completed_at_value = float(completed_at)
        except OverflowError:
            return None
        if not math.isfinite(completed_at_value):
            return None
    return OnboardingState(
        completed=completed,
        skipped=skipped,
        completed_at=completed_at_value,
    )


def needs_first_run_wizard(
    state: OnboardingState,
    *,
    roots: Sequence[object],
    has_items: bool,
) -> bool:
    """Only an empty library without user-configured roots gets the wizard.

    Fresh installs auto-seed five empty *default* category folders, so those
    must not count as configured roots.  Any real non-default root, any
    catalog item, or a completed/skipped marker suppresses the wizard.
    """
    if state.completed or has_items:
        return False
    return not any(not bool(getattr(root, "is_default", False)) for root in roots)


@dataclass(frozen=True, slots=True)
class ScanReceipt:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    elapsed_seconds: float = 0.0
    status: str = STATUS_SUCCEEDED
    reason_keys: tuple[str, ...] = ()
    activity_id: str = ""


def build_scan_receipt(record: ActivityRecord, report: ScanReport | None) -> ScanReceipt:
    """Summarise one finished scan using counts and safe reason keys only."""
    added = updated = skipped = failed = 0
    reasons: list[str] = []
    if report is not None:
        added = report.added_count
        updated = report.updated_count
        skipped = report.skipped_count
        failed = report.failed_count
        for root in report.roots:
            if root.status == "offline":
                reasons.append(OFFLINE_REASON_KEY)
            elif root.status == "error":
                reasons.append(classify_activity_error(root.error))
        if failed == 0 and (report.error_count or report.offline_count):
            failed = report.error_count + report.offline_count
    if record.status == STATUS_FAILED:
        failed = max(1, failed)
        reasons.append(classify_activity_error(record.error))
    unique_reasons = tuple(dict.fromkeys(reasons))[:_MAX_REASON_KEYS]
    return ScanReceipt(
        added=added,
        updated=updated,
        skipped=skipped,
        failed=failed,
        elapsed_seconds=_elapsed_seconds(record),
        status=STATUS_FAILED if record.status == STATUS_FAILED else STATUS_SUCCEEDED,
        reason_keys=unique_reasons,
        activity_id=record.id,
    )


def _elapsed_seconds(record: ActivityRecord) -> float:
    if not record.started_at or record.finished_at is None:
        return 0.0
    try:
        return max(0.0, float(record.finished_at) - float(record.started_at))
    except TypeError, ValueError:
        return 0.0


__all__ = [
    "OFFLINE_REASON_KEY",
    "ONBOARDING_SCHEMA_VERSION",
    "OnboardingState",
    "OnboardingStore",
    "ScanReceipt",
    "build_scan_receipt",
    "needs_first_run_wizard",
]
