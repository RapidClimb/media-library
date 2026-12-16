"""Persisted failed metadata targets that can be retried after a restart."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..metadata import DlsiteSyncTarget

logger = logging.getLogger(__name__)

_VERSION = 1


@dataclass(frozen=True, slots=True)
class PendingMetadataTask:
    item_id: int
    rj_code: str
    category: str
    code: str
    message: str
    failed_at: str

    def target(self) -> DlsiteSyncTarget:
        return DlsiteSyncTarget(self.item_id, self.rj_code, self.category)


class PendingTaskStore:
    """Atomically store failed metadata targets in ``data/pending_tasks.json``."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.last_error: str | None = None

    def load(self) -> tuple[PendingMetadataTask, ...]:
        """Read stored failures; ``last_error`` explains any unreadable input.

        Missing files are healthy (nothing pending). A corrupt file keeps
        ``last_error`` set so callers never mistake it for "no failures" and
        overwrite previously recorded work.
        """
        self.last_error = None
        if not self.path.exists():
            return ()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            logger.warning("Could not read pending tasks at %s", self.path, exc_info=True)
            return ()
        if not isinstance(raw, dict) or not isinstance(raw.get("metadata_failures", []), list):
            self.last_error = "pending tasks file has an unexpected structure"
            logger.warning("Ignoring pending tasks file with unexpected structure: %s", self.path)
            return ()
        tasks: list[PendingMetadataTask] = []
        problems: list[str] = []
        for index, entry in enumerate(raw.get("metadata_failures", [])):
            try:
                if not isinstance(entry, dict):
                    raise TypeError("entry is not an object")
                tasks.append(
                    PendingMetadataTask(
                        item_id=int(entry["item_id"]),
                        rj_code=str(entry["rj_code"]),
                        category=str(entry["category"]),
                        code=str(entry.get("code", "error")),
                        message=str(entry.get("message", "")),
                        failed_at=str(entry.get("failed_at", "")),
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                problems.append(f"entry {index}: {exc}")
        if problems:
            self.last_error = "; ".join(problems)
            logger.warning(
                "Skipped %s malformed pending task entries in %s",
                len(problems),
                self.path,
            )
        return tuple(tasks)

    def is_readable(self) -> bool:
        """True when the file is missing/valid; False when data would be lost."""
        self.load()
        return self.last_error is None

    def replace_metadata_failures(self, failures: Iterable[PendingMetadataTask]) -> None:
        unique: dict[int, PendingMetadataTask] = {}
        for failure in failures:
            unique[failure.item_id] = failure
        payload = {
            "version": _VERSION,
            "metadata_failures": [asdict(task) for task in unique.values()],
        }
        self._write(payload)
        self.last_error = None

    def apply_metadata_result(
        self,
        touched_item_ids: Iterable[int],
        failures: Iterable[PendingMetadataTask],
    ) -> None:
        """Remove old failures for touched items, then add the latest failures."""
        touched = {int(item_id) for item_id in touched_item_ids}
        loaded = self.load()
        if self.last_error is not None:
            # Never replace an unreadable file with a partial list: keeping the
            # original bytes lets the user (or self-check) recover the tasks.
            logger.warning("Pending task file is unreadable; not overwriting %s", self.path)
            return
        kept = [task for task in loaded if task.item_id not in touched]
        self.replace_metadata_failures([*kept, *failures])

    def clear_metadata_failures(self) -> None:
        self.replace_metadata_failures(())

    @staticmethod
    def failure_from_report(
        target: DlsiteSyncTarget, code: str, message: str
    ) -> PendingMetadataTask:
        return PendingMetadataTask(
            item_id=target.item_id,
            rj_code=target.rj_code,
            category=target.category,
            code=code,
            message=message,
            failed_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )

    def _write(self, payload: dict[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.tmp")
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()
