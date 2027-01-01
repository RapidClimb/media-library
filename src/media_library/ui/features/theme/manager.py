"""Single theme switch entry and weak component notifications (U12).

``ThemeManager`` owns the active ``ThemeSpec`` name, clears theme-derived
caches on every switch and tells registered components to refresh.  Component
hooks are held weakly so closed windows and destroyed Qt objects can never
receive a theme notification; callers may also keep the disposer returned by
``register()`` and call it from their lifecycle cleanup.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from weakref import ReferenceType, WeakMethod, ref

from PySide6.QtCore import QObject, Signal

from .spec import DEFAULT_THEME_REGISTRY, ThemeRegistry, ThemeSpec


def _is_qt_valid(obj: object) -> bool:
    try:
        from shiboken6 import isValid
    except ImportError:  # pragma: no cover - PySide6 ships shiboken6
        return True
    return bool(isValid(obj))


logger = logging.getLogger(__name__)


class ThemeManager(QObject):
    """Own the active theme and broadcast changes to weakly held components."""

    theme_changed = Signal(str)

    def __init__(
        self,
        registry: ThemeRegistry = DEFAULT_THEME_REGISTRY,
        *,
        cache_invalidator: Callable[[], None] | None = None,
        initial: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(registry, ThemeRegistry):
            raise TypeError("ThemeManager requires a ThemeRegistry")
        self._registry = registry
        self._current = registry.resolve_name(
            initial if initial is not None else registry.default_name
        )
        self._listeners: dict[
            int, WeakMethod[Callable[[], Any]] | ReferenceType[Callable[[], Any]]
        ] = {}
        self._next_token = 0
        self._cache_invalidator = cache_invalidator
        self._cache_generation = 0

    @property
    def registry(self) -> ThemeRegistry:
        return self._registry

    @property
    def current(self) -> str:
        return self._current

    @property
    def current_spec(self) -> ThemeSpec:
        return self._registry.spec(self._current)

    @property
    def cache_generation(self) -> int:
        return self._cache_generation

    @property
    def registered_count(self) -> int:
        return len(self._listeners)

    def set_cache_invalidator(self, callback: Callable[[], None] | None) -> None:
        self._cache_invalidator = callback

    def register(
        self,
        component: object,
        callback: Callable[[], Any] | None = None,
    ) -> Callable[[], None]:
        """Register *component* (or an explicit hook) and return an unregister callable.

        The default hook is ``component.apply_theme()`` (no arguments).  Bound
        methods and plain callables are held weakly; a destroyed QObject hook
        is dropped automatically.
        """
        hook = callback if callback is not None else getattr(component, "apply_theme", None)
        if not callable(hook):
            raise TypeError("theme component must provide apply_theme() or an explicit callback")
        owner = getattr(hook, "__self__", None)
        weak_hook: WeakMethod[Callable[[], Any]] | ReferenceType[Callable[[], Any]]
        if owner is not None:
            weak_hook = WeakMethod(hook)
        else:
            try:
                weak_hook = ref(hook)
            except TypeError:
                # Builtin / non-weakrefable callables keep a strong wrapper; the
                # returned disposer remains the explicit lifecycle contract.
                def strong_hook(
                    _hook: Callable[[], Any] = hook,
                ) -> Callable[[], Any]:
                    return _hook

                weak_hook = strong_hook  # type: ignore[assignment]

        self._next_token += 1
        token = self._next_token
        self._listeners[token] = weak_hook

        destroyed = getattr(component, "destroyed", None)
        connect = getattr(destroyed, "connect", None)
        if callable(connect):
            try:
                connect(lambda *_args, _token=token: self._listeners.pop(_token, None))
            except RuntimeError, TypeError:
                pass

        def dispose(_token: int = token) -> None:
            self._listeners.pop(_token, None)

        return dispose

    def unregister_all(self) -> None:
        self._listeners.clear()

    def shutdown(self) -> None:
        self._listeners.clear()

    def set_theme(self, theme: str) -> bool:
        """Switch active theme; validate and update state atomically before notifying."""
        target = self._registry.resolve_name(theme)
        changed = target != self._current
        self._current = target
        self._cache_generation += 1
        if self._cache_invalidator is not None:
            try:
                self._cache_invalidator()
            except Exception:
                logger.exception("Theme cache invalidation failed")
        try:
            self.theme_changed.emit(target)
        except Exception:
            logger.exception("Theme signal listener failed")
        self._notify_listeners()
        return changed

    def _notify_listeners(self) -> None:
        for token, weak_hook in list(self._listeners.items()):
            try:
                hook = weak_hook()
            except Exception:
                hook = None
            if hook is None:
                self._listeners.pop(token, None)
                continue
            owner = getattr(hook, "__self__", None)
            if owner is not None and not _is_qt_valid(owner):
                self._listeners.pop(token, None)
                continue
            try:
                hook()
            except RuntimeError:
                if owner is not None and not _is_qt_valid(owner):
                    self._listeners.pop(token, None)
                    continue
                logger.exception("Theme listener failed")
            except Exception:
                logger.exception("Theme listener failed")


__all__ = ["ThemeManager"]
