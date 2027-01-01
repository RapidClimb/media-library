"""U2 test-only public page driver for surface pilot pages.

The driver talks to pages through their SurfacePageContract snapshot and
public shell / signal / navigation methods only.  Tests use semantic actions and
state instead of reaching into page widgets or private attributes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from media_library.ui.features.shell.view_state import (
    CommandSnapshot,
    QueryState,
    ViewState,
    view_state_for_page,
)


class PageDriverError(RuntimeError):
    """Raised when a page does not expose a requested public capability."""


@dataclass(frozen=True, slots=True)
class PageActionView:
    action_id: str
    text: str
    enabled: bool
    visible: bool
    checked: bool
    disabled_reason: str = ""


class PageDriver:
    """Semantic driver / reader for a page implementing the surface contract."""

    def __init__(self, page: object) -> None:
        if not self._supports_snapshot(page):
            raise PageDriverError("Page has no public view_snapshot() / view_state() contract")
        self._page = page

    @staticmethod
    def _supports_snapshot(page: object) -> bool:
        return callable(getattr(page, "view_state", None)) or callable(
            getattr(page, "view_snapshot", None)
        )

    def _snapshot(self) -> ViewState:
        try:
            snapshot = view_state_for_page(self._page)
        except (TypeError, ValueError) as exc:
            raise PageDriverError(f"invalid page snapshot: {exc}") from exc
        if not isinstance(snapshot, ViewState):
            raise PageDriverError("page snapshot is not a ViewState")
        return snapshot

    @property
    def snapshot(self) -> ViewState:
        """The page's semantic ViewState (never widgets or private fields)."""
        return self._snapshot()

    @property
    def commands(self) -> tuple[CommandSnapshot, ...]:
        return self._snapshot().commands

    @property
    def query(self) -> QueryState | None:
        return self._snapshot().query

    @property
    def surface_id(self) -> str:
        return self._snapshot().surface_id

    @property
    def title_key(self) -> str:
        snapshot = self._snapshot()
        return str(getattr(snapshot, "title_key", ""))

    @property
    def state_name(self) -> str:
        return str(getattr(self._snapshot(), "state", "ready"))

    @property
    def selection(self) -> tuple[str, ...]:
        return tuple(getattr(self._snapshot(), "selection", ()))

    @property
    def available_commands(self) -> frozenset[str]:
        return frozenset(getattr(self._snapshot(), "available_commands", ()))

    @property
    def heading_visible(self) -> bool:
        snapshot = self._snapshot()
        return bool(getattr(snapshot, "heading_visible", True))

    @property
    def summary_visible(self) -> bool:
        snapshot = self._snapshot()
        return bool(getattr(snapshot, "summary_visible", True))

    def shell_visible(self) -> bool:
        return bool(not self._shell().isHidden())

    def action_ids(self) -> tuple[str, ...]:
        snapshot = self._snapshot()
        action_ids = getattr(snapshot, "action_ids", None)
        if callable(action_ids):
            return tuple(action_ids())
        actions = getattr(snapshot, "actions", ())
        return tuple(action.action_id for action in actions)

    def action(self, action_id: str) -> PageActionView | None:
        raw = self._snapshot().action(action_id)
        if raw is None:
            return None
        text = getattr(raw, "label_text", "") or ""
        shell = getattr(self._page, "chrome_shell", None)
        if shell is not None:
            try:
                text = shell.button(action_id).text()
            except KeyError, AttributeError:
                pass
        if not text:
            text = getattr(raw, "label_key", "") or getattr(raw, "command_id", "")
        disabled_reason = getattr(raw, "disabled_reason", "") or getattr(raw, "tooltip_text", "")
        return PageActionView(
            action_id=action_id,
            text=text,
            enabled=bool(getattr(raw, "enabled", True)),
            visible=bool(getattr(raw, "visible", True)),
            checked=bool(getattr(raw, "checked", False)),
            disabled_reason=str(disabled_reason),
        )

    def action_text(self, action_id: str) -> str:
        action = self.action(action_id)
        if action is None:
            raise PageDriverError(f"unknown_action: {action_id}")
        return action.text

    def action_enabled(self, action_id: str) -> bool:
        action = self.action(action_id)
        if action is None:
            raise PageDriverError(f"unknown_action: {action_id}")
        return action.enabled

    def summary_text(self) -> str:
        return self._shell().summary_label.text()

    def heading_text(self) -> str:
        return self._shell().heading_label.text()

    def _shell(self) -> Any:
        shell = getattr(self._page, "chrome_shell", None)
        if shell is None:
            raise PageDriverError("page has no public chrome_shell")
        return shell

    def connect_signal(self, name: str, callback: Callable[..., object]) -> Callable[[], None]:
        if not name or name.startswith("_"):
            raise PageDriverError(f"invalid public signal: {name!r}")
        signal = getattr(self._page, name, None)
        connect = getattr(signal, "connect", None)
        if not callable(connect):
            raise PageDriverError(f"page has no public signal {name!r}")
        connect(callback)
        disconnect = getattr(signal, "disconnect", None)
        return disconnect if callable(disconnect) else (lambda: None)

    def click(self, action_id: str) -> bool:
        action = self.action(action_id)
        if action is None:
            raise PageDriverError(f"unknown_action: {action_id}")
        if not action.enabled or not action.visible:
            return False
        button = self._shell().button(action_id)
        if not button.isEnabled():
            return False
        button.click()
        return True

    def open_collection(self, collection_id: int) -> None:
        method = getattr(self._page, "show_collection", None)
        if not callable(method):
            raise PageDriverError("page lacks public open_collection capability")
        method(collection_id)

    def open_root(self, query: str = "") -> None:
        method = getattr(self._page, "show_root", None)
        if not callable(method):
            raise PageDriverError("page lacks public open_root capability")
        method(query)

    def _call_public(self, method_name: str) -> None:
        method = getattr(self._page, method_name, None)
        if not callable(method):
            raise PageDriverError(f"page lacks public {method_name} capability")
        method()

    def retranslate(self) -> None:
        self._call_public("retranslate")

    def apply_theme(self) -> None:
        self._call_public("apply_theme")

    def dispose(self) -> None:
        self._call_public("dispose")


__all__ = ["PageActionView", "PageDriver", "PageDriverError"]
