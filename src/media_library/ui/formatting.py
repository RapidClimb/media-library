"""Small display formatters shared by the library and media viewers."""

from __future__ import annotations

from datetime import datetime


def format_clock(seconds: float | None) -> str:
    """Format a duration like ``00:07``; unknown durations show ``--:--``."""
    if seconds is None:
        return "--:--"
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_size(size_bytes: int | None) -> str:
    """Format a file size with binary units; folders have no size."""
    if size_bytes is None:
        return ""
    value = float(size_bytes)
    units = ("B", "KB", "MB", "GB", "TB")
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"  # pragma: no cover - unreachable


def format_local_time(timestamp: str | None) -> str:
    """Display an ISO timestamp in the computer's local time zone."""
    if not timestamp:
        return "—"
    try:
        parsed = datetime.fromisoformat(timestamp)
    except ValueError:
        return timestamp
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone()
    # Endfield archive convention: calendar dots (2026.10.12) rather than
    # ISO dashes, with a 24-hour clock appended for record timestamps.
    return parsed.strftime("%Y.%m.%d %H:%M")
