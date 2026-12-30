"""Atomic JSON persistence shared by settings, pending tasks, and exports."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path


def write_json_atomic(path: Path | str, payload: object) -> None:
    """Write formatted JSON to a sibling temp file and atomically replace *path*."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def preserve_unreadable_json(path: Path | str, *, label: str = "corrupt") -> Path | None:
    """Copy an unreadable JSON file aside before replacing it; refuse if impossible."""
    target = Path(path)
    if not os.path.lexists(target):
        return None
    if target.is_dir():
        raise OSError(f"Unreadable JSON state is a directory: {target}")
    stamp = time.time_ns()
    backup = target.with_name(f"{target.name}.{label}-{stamp}")
    counter = 1
    while backup.exists():
        backup = target.with_name(f"{target.name}.{label}-{stamp}-{counter}")
        counter += 1
    shutil.copy2(target, backup)
    return backup
