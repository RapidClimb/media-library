"""Bridge Python maintenance scripts to the project's PowerShell removal guard."""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL_ROOT = ROOT / ".local"
_HELPER = ROOT / "scripts" / "SafeRemoval.ps1"
_COMMAND = (
    "$ErrorActionPreference = 'Stop'; "
    ". $env:MEDIA_LIBRARY_SAFE_REMOVAL; "
    "Remove-SafeTree -Path $env:MEDIA_LIBRARY_SAFE_TARGET "
    "-AllowedRoot $env:MEDIA_LIBRARY_SAFE_ROOT"
)


def require_managed_descendant(path: Path, allowed_root: Path, label: str) -> Path:
    """Return a resolved non-root descendant, or fail before any filesystem change."""
    resolved = path.resolve()
    root = allowed_root.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError(f"{label} must be a non-root path inside {root}: {resolved}")
    return resolved


def remove_safe_tree(path: Path, allowed_root: Path) -> None:
    """Remove one tree only after scripts/SafeRemoval.ps1 accepts the target."""
    if os.name != "nt":
        raise RuntimeError("The project SafeRemoval guard requires Windows PowerShell.")
    if not _HELPER.is_file():
        raise RuntimeError(f"Missing project safety helper: {_HELPER}")
    env = os.environ.copy()
    env["MEDIA_LIBRARY_SAFE_REMOVAL"] = str(_HELPER)
    env["MEDIA_LIBRARY_SAFE_TARGET"] = str(path.resolve())
    env["MEDIA_LIBRARY_SAFE_ROOT"] = str(allowed_root.resolve())
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            _COMMAND,
        ],
        capture_output=True,
        check=False,
        encoding="utf-8",
        env=env,
        errors="replace",
        text=True,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise RuntimeError(f"Safe removal rejected or failed for {path}: {detail}")


def close_application_logging() -> None:
    """Close package log handlers so Windows releases files before guarded cleanup."""
    logger = logging.getLogger("media_library")
    for handler in tuple(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


@contextlib.contextmanager
def temporary_managed_dir(parent: Path, prefix: str) -> Iterator[Path]:
    """Create a unique run dir under a project ``.local`` parent and clean it via the guard."""
    resolved_parent = Path(parent).resolve()
    if resolved_parent != LOCAL_ROOT.resolve():
        resolved_parent = require_managed_descendant(
            resolved_parent, LOCAL_ROOT, "managed temp parent"
        )
    resolved_parent.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=resolved_parent))
    try:
        yield run_dir
    finally:
        close_application_logging()
        remove_safe_tree(run_dir, resolved_parent)
