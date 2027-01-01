"""Shared PDF issue primitives for read-only page scanning and worker probes."""

from __future__ import annotations

from pathlib import Path

ISSUE_ENCRYPTED = "encrypted"
ISSUE_UNREADABLE = "unreadable"


class _FileIssue(Exception):
    """A file-level problem that is reported instead of aborting the scan."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def _pdf_contains_encrypt_marker(path: Path) -> bool:
    overlap = b""
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    return False
                data = overlap + chunk
                if b"/Encrypt" in data:
                    return True
                overlap = data[-16:]
    except OSError:
        raise _FileIssue(ISSUE_UNREADABLE) from None
