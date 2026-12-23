"""Short-lived status-line feedback for completed actions.

Status labels stay quiet ink/muted text: no coloured success badges and no
looping decoration.  A completed action replays the existing short mechanical
fade and clears the one-line confirmation after a readable pause, while errors
and persistent state text stay put.
"""

from __future__ import annotations

from weakref import WeakKeyDictionary

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel

from .motion import fade_in

STATUS_HOLD_MS = 2600
_TIMERS: WeakKeyDictionary[QLabel, QTimer] = WeakKeyDictionary()


def _timer_for(label: QLabel) -> QTimer:
    timer = _TIMERS.get(label)
    if timer is None:
        timer = QTimer(label)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: label.setText(""))
        _TIMERS[label] = timer
    return timer


def cancel_status_feedback(label: QLabel) -> None:
    """Stop a pending clear so persistent text is not erased later."""
    timer = _TIMERS.get(label)
    if timer is not None:
        timer.stop()


def announce_status(
    label: QLabel,
    text: str,
    *,
    transient: bool = True,
    hold_ms: int = STATUS_HOLD_MS,
) -> None:
    """Set *label* to *text*; completed actions fade in and clear later."""
    cancel_status_feedback(label)
    label.setText(text)
    if not transient or not text:
        return
    fade_in(label, 160)
    _timer_for(label).start(max(400, int(hold_ms)))


__all__ = ["STATUS_HOLD_MS", "announce_status", "cancel_status_feedback"]
