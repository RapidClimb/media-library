"""Session-only UI state (window geometry and detail-panel visibility).

Settings keep durable preferences; this module writes the small, optional
``data/ui_state.json`` file that remembers how the window was left. A missing,
corrupt, unknown-version, or unwritable file always degrades to defaults and
never blocks startup.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

from .json_store import write_json_atomic

logger = logging.getLogger(__name__)

UI_STATE_SCHEMA_VERSION = 1
DEFAULT_WINDOW_WIDTH = 1380
DEFAULT_WINDOW_HEIGHT = 860
MIN_WINDOW_WIDTH = 1120
MIN_WINDOW_HEIGHT = 680


@dataclass(frozen=True, slots=True)
class WindowState:
    x: int
    y: int
    width: int
    height: int
    maximized: bool = False
    screen: str = ""


@dataclass(frozen=True, slots=True)
class UiState:
    window: WindowState
    detail_panel_collapsed: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": UI_STATE_SCHEMA_VERSION,
            "window": {
                "x": self.window.x,
                "y": self.window.y,
                "width": self.window.width,
                "height": self.window.height,
                "maximized": self.window.maximized,
                "screen": self.window.screen,
            },
            "detail_panel_collapsed": self.detail_panel_collapsed,
        }


@dataclass(frozen=True, slots=True)
class WindowGeometry:
    x: int
    y: int
    width: int
    height: int


def clamp_window_geometry(
    window: WindowState,
    available: tuple[int, int, int, int],
    *,
    min_width: int = MIN_WINDOW_WIDTH,
    min_height: int = MIN_WINDOW_HEIGHT,
) -> WindowGeometry:
    """Clamp a remembered normal window rect into *available* screen bounds.

    The minimum window size wins when a screen is smaller than the app's
    supported minimum; otherwise the full window (including its saved
    position) is kept on-screen. Multi-monitor coordinates may be negative.
    """
    ax, ay, aw, ah = available
    if aw <= 0 or ah <= 0:
        return WindowGeometry(
            window.x,
            window.y,
            max(min_width, window.width),
            max(min_height, window.height),
        )
    width = max(min_width, min(window.width, aw))
    height = max(min_height, min(window.height, ah))
    if aw <= width:
        x = ax
    else:
        x = max(ax, min(window.x, ax + aw - width))
    if ah <= height:
        y = ay
    else:
        y = max(ay, min(window.y, ay + ah - height))
    return WindowGeometry(x=x, y=y, width=width, height=height)


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


class UiStateStore:
    """Read/write/clear ``data/ui_state.json`` without ever raising at startup."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.last_error: str | None = None

    def load(self) -> UiState | None:
        self.last_error = None
        if not self.path.exists():
            return None
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, json.JSONDecodeError):
            self.last_error = "read"
            logger.warning(
                "Could not read UI state at %s; using defaults", self.path, exc_info=True
            )
            return None
        if not isinstance(raw, dict):
            self.last_error = "invalid"
            logger.warning("Ignoring UI state with unexpected root type: %s", self.path)
            return None
        version = raw.get("schema_version")
        if version != UI_STATE_SCHEMA_VERSION:
            self.last_error = "version"
            logger.warning(
                "Ignoring UI state with unsupported schema version %r: %s", version, self.path
            )
            return None
        window = raw.get("window")
        if not isinstance(window, dict):
            self.last_error = "invalid"
            logger.warning("Ignoring UI state without a window object: %s", self.path)
            return None
        x = window.get("x")
        y = window.get("y")
        width = window.get("width")
        height = window.get("height")
        maximized = window.get("maximized", False)
        screen = window.get("screen", "")
        collapsed = raw.get("detail_panel_collapsed", False)
        if (
            not _is_int(x)
            or not _is_int(y)
            or not _is_int(width)
            or not _is_int(height)
            or width <= 0
            or height <= 0
            or not isinstance(maximized, bool)
            or not isinstance(screen, str)
            or not isinstance(collapsed, bool)
        ):
            self.last_error = "invalid"
            logger.warning("Ignoring malformed UI state fields: %s", self.path)
            return None
        return UiState(
            window=WindowState(
                x=int(x),
                y=int(y),
                width=int(width),
                height=int(height),
                maximized=maximized,
                screen=screen,
            ),
            detail_panel_collapsed=collapsed,
        )

    def save(self, state: UiState) -> bool:
        self.last_error = None
        try:
            write_json_atomic(self.path, state.to_dict())
        except (OSError, ValueError):
            self.last_error = "write"
            logger.warning("Could not save UI state at %s", self.path, exc_info=True)
            return False
        return True

    def clear(self) -> bool:
        self.last_error = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            self.last_error = "clear"
            logger.warning("Could not clear UI state at %s", self.path, exc_info=True)
            return False
        return True
