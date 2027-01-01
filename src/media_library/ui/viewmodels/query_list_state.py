"""Shared query / list page state machine (U5).

One pure-Python view model owns the per-page query lifecycle that used to be
re-implemented in every list page: request generations, stale-response
discard, optional debounce, cancellation, loading / refreshing / empty / error
status, append ("load more") bookkeeping and selection restoration by stable
keys.  Qt timers, job runners and widgets remain in thin page adapters.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

__all__ = ["ListState", "ListStatus", "QueryListViewModel"]


class ListStatus(StrEnum):
    IDLE = "idle"
    LOADING = "loading"
    REFRESHING = "refreshing"
    READY = "ready"
    EMPTY = "empty"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ListState:
    """Immutable snapshot of a page list's query state."""

    status: ListStatus = ListStatus.IDLE
    generation: int = 0
    active_generation: int | None = None
    pending_generation: int | None = None
    item_count: int = 0
    total: int = 0
    error: str | None = None
    query: str = ""
    selected_keys: tuple[object, ...] = ()
    loading_more: bool = False
    ever_loaded: bool = False


class QueryListViewModel[KeyT]:
    """Generation-safe query / list state shared by high-churn list pages."""

    def __init__(
        self,
        *,
        debounce_ms: int = 0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._debounce_ms = max(0, int(debounce_ms))
        self._clock = clock
        self._state = ListState()
        self._due_at = 0.0
        self._pending_preserve: tuple[KeyT, ...] = ()
        self._pending_append = False
        self._active_append = False
        self._last_keys: tuple[KeyT, ...] = ()
        self._subscribers: list[Callable[[ListState], None]] = []

    # ------------------------------------------------------------------ observation
    @property
    def state(self) -> ListState:
        return self._state

    @property
    def status(self) -> ListStatus:
        return self._state.status

    @property
    def generation(self) -> int:
        return self._state.generation

    @property
    def active_generation(self) -> int | None:
        return self._state.active_generation

    @property
    def pending_generation(self) -> int | None:
        return self._state.pending_generation

    @property
    def item_count(self) -> int:
        return self._state.item_count

    @property
    def total(self) -> int:
        return self._state.total

    @property
    def error(self) -> str | None:
        return self._state.error

    @property
    def query(self) -> str:
        return self._state.query

    @property
    def loading_more(self) -> bool:
        return self._state.loading_more

    @property
    def selected_keys(self) -> tuple[object, ...]:
        return self._state.selected_keys

    @property
    def last_keys(self) -> tuple[KeyT, ...]:
        return self._last_keys

    def subscribe(self, callback: Callable[[ListState], None]) -> None:
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[ListState], None]) -> None:
        if callback in self._subscribers:
            self._subscribers.remove(callback)

    def _set_state(self, state: ListState) -> None:
        self._state = state
        for callback in tuple(self._subscribers):
            try:
                callback(state)
            except Exception:
                # Observers must never break the list state machine.
                continue

    # ------------------------------------------------------------------ selection
    def set_selected_keys(self, keys: Sequence[KeyT]) -> None:
        unique: list[KeyT] = []
        for key in keys:
            if key not in unique:
                unique.append(key)
        self._set_state(replace(self._state, selected_keys=tuple(unique)))

    def restored_keys(self, available: Sequence[KeyT]) -> tuple[KeyT, ...]:
        """Return remembered selected keys still present in ``available``."""
        available_set = set(available)
        return tuple(key for key in self._state.selected_keys if key in available_set)

    # ------------------------------------------------------------------ requests
    def request(
        self,
        query: str = "",
        *,
        preserve_keys: Sequence[KeyT] = (),
        append: bool = False,
        debounce_ms: int | None = None,
    ) -> int | None:
        """Start a query (or schedule it); return its generation or ``None`` if rejected."""
        delay = self._debounce_ms if debounce_ms is None else max(0, int(debounce_ms))
        if append:
            if (
                self.loading_more
                or self._state.active_generation is not None
                or self._state.item_count >= self._state.total
            ):
                return None
        generation = self._state.generation + 1
        self._pending_preserve = tuple(preserve_keys)
        self._pending_append = append
        self._due_at = self._clock() + delay / 1000.0
        self._set_state(
            replace(
                self._state,
                generation=generation,
                pending_generation=generation,
                error=None,
                query=query,
            )
        )
        if delay <= 0:
            self.activate(generation)
        return generation

    def activate(self, generation: int | None = None) -> bool:
        """Move a pending request to the active slot (after its debounce fires)."""
        target = self._state.pending_generation if generation is None else generation
        if target is None or target != self._state.pending_generation:
            return False
        self._active_append = self._pending_append
        status = (
            ListStatus.REFRESHING
            if self._state.ever_loaded or self._state.item_count > 0
            else ListStatus.LOADING
        )
        self._set_state(
            replace(
                self._state,
                status=status,
                active_generation=target,
                pending_generation=None,
                loading_more=self._active_append,
            )
        )
        return True

    def poll(self, now: float | None = None) -> int | None:
        """Activate and return a debounced request once its due time has passed."""
        pending = self._state.pending_generation
        if pending is None:
            return None
        current = self._clock() if now is None else now
        if current < self._due_at:
            return None
        self.activate(pending)
        return pending

    def apply_result(
        self,
        generation: int,
        keys: Sequence[KeyT],
        *,
        total: int | None = None,
    ) -> bool:
        """Apply a finished result; stale generations are discarded (``False``)."""
        if generation != self._state.generation or generation != self._state.active_generation:
            return False
        new_keys = tuple(keys)
        if self._active_append:
            self._last_keys = (*self._last_keys, *new_keys)
            count = self._state.item_count + len(new_keys)
            selected = self._state.selected_keys
        else:
            self._last_keys = new_keys
            count = len(new_keys)
            available = set(new_keys)
            selected = tuple(key for key in self._pending_preserve if key in available)
        resolved_total = count if total is None else max(0, int(total))
        status = ListStatus.EMPTY if count == 0 and resolved_total == 0 else ListStatus.READY
        self._active_append = False
        self._pending_preserve = ()
        self._set_state(
            replace(
                self._state,
                status=status,
                active_generation=None,
                item_count=count,
                total=resolved_total,
                error=None,
                loading_more=False,
                selected_keys=selected,
                ever_loaded=True,
            )
        )
        return True

    def fail(self, generation: int, message: str) -> bool:
        """Apply a failed result; stale generations are discarded (``False``)."""
        if generation != self._state.generation or generation != self._state.active_generation:
            return False
        self._active_append = False
        self._pending_preserve = ()
        self._set_state(
            replace(
                self._state,
                status=ListStatus.ERROR,
                active_generation=None,
                error=message or "query failed",
                loading_more=False,
                ever_loaded=True,
            )
        )
        return True

    def cancel(self) -> None:
        """Invalidate in-flight and pending requests while keeping shown data."""
        status = self._state.status
        if status in (ListStatus.LOADING, ListStatus.REFRESHING):
            status = (
                ListStatus.READY
                if self._state.ever_loaded and self._state.item_count > 0
                else ListStatus.EMPTY
                if self._state.ever_loaded
                else ListStatus.IDLE
            )
        self._active_append = False
        self._pending_append = False
        self._pending_preserve = ()
        self._set_state(
            replace(
                self._state,
                status=status,
                generation=self._state.generation + 1,
                active_generation=None,
                pending_generation=None,
                loading_more=False,
            )
        )

    def reset(self) -> None:
        self._last_keys = ()
        self._active_append = False
        self._pending_append = False
        self._pending_preserve = ()
        self._set_state(ListState())
