"""Bridge Python maintenance scripts to the project's PowerShell removal guard."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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
