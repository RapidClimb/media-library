"""Application-lifetime decode pools shared by image, compare and reader dialogs.

Pools are intentionally not parented to dialogs: closing or destroying a
dialog must never destruct a ``QThreadPool`` that still has a decoding worker
(whose destructor would block the GUI thread until the worker finishes).
Cancellation tokens are checked by every worker before emitting results and
results arriving after dialog shutdown are ignored by the dialog.
"""

from __future__ import annotations

from PySide6.QtCore import QThreadPool

_DECODE_POOLS: dict[str, QThreadPool] = {}


def decode_pool(name: str, *, max_threads: int = 1) -> QThreadPool:
    """Return the process-lifetime decode pool registered under ``name``."""
    pool = _DECODE_POOLS.get(name)
    if pool is None:
        pool = QThreadPool()
        pool.setMaxThreadCount(max(1, int(max_threads)))
        pool.setExpiryTimeout(3000)
        _DECODE_POOLS[name] = pool
    return pool


def active_decode_threads(name: str) -> int:
    """Return the number of workers currently active in a named pool."""
    pool = _DECODE_POOLS.get(name)
    return 0 if pool is None else int(pool.activeThreadCount())


__all__ = ["active_decode_threads", "decode_pool"]
