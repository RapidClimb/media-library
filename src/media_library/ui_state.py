"""Optional session UI state (window geometry and per-category view layouts).

Settings keep durable preferences; this module writes the small, optional
``data/ui_state.json`` file that remembers how the window and each browse
category were left. A missing, corrupt, unknown-version, or unwritable file
always degrades to defaults and never blocks startup.

Schema 1 stored a single window rect and a global detail-panel flag. Loading
schema 1 returns an equivalent in-memory state (the legacy collapsed flag stays
as the fallback for categories without a saved layout); the next save writes
schema 2 with per-category layouts.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeGuard

from .categories import FOLDER_CATEGORIES
from .filters import FILTER_SORTS
from .json_store import preserve_unreadable_json, write_json_atomic

logger = logging.getLogger(__name__)

UI_STATE_SCHEMA_VERSION = 2
UI_STATE_LEGACY_SCHEMA_VERSION = 1
DEFAULT_WINDOW_WIDTH = 1380
DEFAULT_WINDOW_HEIGHT = 860
MIN_WINDOW_WIDTH = 1120
MIN_WINDOW_HEIGHT = 680

#: Navigation categories whose layout is remembered (aligned with NAV_ENTRIES).
UI_STATE_LAYOUT_CATEGORIES: tuple[str, ...] = (
    "all",
    *FOLDER_CATEGORIES,
    "bookmarks",
    "mixed",
    "inbox",
)
LAYOUT_VIEW_MODES: tuple[str, ...] = ("cards", "compact")
LAYOUT_SORT_KEYS: frozenset[str] = frozenset(FILTER_SORTS)
UI_STATE_COMPACT_COLUMNS = 7
_MIN_COLUMN_WIDTH = 16
_MAX_COLUMN_WIDTH = 4096

#: Stable mapping from legacy navigation / command keys to E1/U surface ids.
#: U series (surface_id) uses the canonical values; legacy ``nav.*`` keys and
#: the former collections key keep restoring the same layout state.
SURFACE_STATE_KEY_ALIASES: dict[str, str] = {
    "nav.all": "all",
    "nav.games": "games",
    "nav.anime": "anime",
    "nav.videos": "videos",
    "nav.images": "images",
    "nav.voice": "voice",
    "nav.bookmarks": "bookmarks",
    "nav.mixed": "mixed",
    "nav.collections": "mixed",
    "nav.inbox": "inbox",
    "nav.unavailable": "unavailable",
    "collections": "mixed",
}


def surface_state_key(surface_id: str) -> str:
    """Return the canonical stable state key for a surface or legacy nav key."""
    if not isinstance(surface_id, str) or not surface_id:
        raise ValueError(f"Invalid surface id: {surface_id!r}")
    return SURFACE_STATE_KEY_ALIASES.get(surface_id, surface_id)


def layout_state_key(surface_id: str) -> str | None:
    """Return the remembered layout key, or ``None`` for non-layout surfaces."""
    key = surface_state_key(surface_id)
    return key if key in UI_STATE_LAYOUT_CATEGORIES else None


@dataclass(frozen=True, slots=True)
class WindowState:
    x: int
    y: int
    width: int
    height: int
    maximized: bool = False
    screen: str = ""


@dataclass(frozen=True, slots=True)
class CategoryLayoutState:
    """Remembered layout for one navigation category."""

    view_mode: str = "cards"
    sort_key: str = "default"
    detail_panel_collapsed: bool = False
    compact_column_widths: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "view_mode": self.view_mode,
            "sort_key": self.sort_key,
            "detail_panel_collapsed": self.detail_panel_collapsed,
            "compact_column_widths": list(self.compact_column_widths),
        }

    @classmethod
    def from_dict(cls, raw: object) -> CategoryLayoutState | None:
        """Parse one layout entry, falling back per field on malformed values."""
        if not isinstance(raw, dict):
            return None
        view_mode = raw.get("view_mode", "cards")
        if view_mode not in LAYOUT_VIEW_MODES:
            view_mode = "cards"
        sort_key = raw.get("sort_key", "default")
        if not isinstance(sort_key, str) or sort_key not in LAYOUT_SORT_KEYS:
            sort_key = "default"
        detail = raw.get("detail_panel_collapsed", False)
        if not isinstance(detail, bool):
            detail = False
        widths: tuple[int, ...] = ()
        raw_widths = raw.get("compact_column_widths", ())
        if (
            isinstance(raw_widths, (list, tuple))
            and len(raw_widths) == UI_STATE_COMPACT_COLUMNS
            and all(
                _is_int(width) and _MIN_COLUMN_WIDTH <= int(width) <= _MAX_COLUMN_WIDTH
                for width in raw_widths
            )
        ):
            widths = tuple(int(width) for width in raw_widths)
        return cls(
            view_mode=str(view_mode),
            sort_key=str(sort_key),
            detail_panel_collapsed=detail,
            compact_column_widths=widths,
        )


@dataclass(frozen=True, slots=True)
class UiState:
    window: WindowState
    #: Legacy global flag and fallback for categories without their own entry.
    detail_panel_collapsed: bool = False
    categories: dict[str, CategoryLayoutState] = field(default_factory=dict)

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
            "categories": {
                category: layout.to_dict()
                for category, layout in self.categories.items()
                if category in UI_STATE_LAYOUT_CATEGORIES
            },
        }

    def layout_for_surface(self, surface_id: str) -> CategoryLayoutState:
        """Restore layout state by stable surface id / legacy alias."""
        key = layout_state_key(surface_id)
        if key is None:
            return CategoryLayoutState()
        return self.categories.get(key, CategoryLayoutState())

    def with_surface_layout(self, surface_id: str, layout: CategoryLayoutState) -> UiState:
        """Return a copy storing layout by surface id; schema stays v2."""
        key = layout_state_key(surface_id)
        if key is None:
            return self
        categories = dict(self.categories)
        categories[key] = layout
        return UiState(
            window=self.window,
            detail_panel_collapsed=self.detail_panel_collapsed,
            categories=categories,
        )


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
        self._unreadable = False
        self._unreadable_error = "invalid"

    def _parse_window(self, raw: dict[str, object]) -> tuple[WindowState, bool] | None:
        window = raw.get("window")
        if not isinstance(window, dict):
            return None
        x = window.get("x")
        y = window.get("y")
        width = window.get("width")
        height = window.get("height")
        maximized = window.get("maximized", False)
        screen = window.get("screen", "")
        if (
            not _is_int(x)
            or not _is_int(y)
            or not _is_int(width)
            or not _is_int(height)
            or width <= 0
            or height <= 0
            or not isinstance(maximized, bool)
            or not isinstance(screen, str)
        ):
            return None
        collapsed = raw.get("detail_panel_collapsed", False)
        if not isinstance(collapsed, bool):
            return None
        return (
            WindowState(
                x=int(x),
                y=int(y),
                width=int(width),
                height=int(height),
                maximized=maximized,
                screen=screen,
            ),
            collapsed,
        )

    def load(self) -> UiState | None:
        self.last_error = None
        self._unreadable = False
        self._unreadable_error = "invalid"
        if not self.path.exists():
            return None
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except OSError, UnicodeDecodeError, json.JSONDecodeError:
            self.last_error = "read"
            self._unreadable = True
            self._unreadable_error = "read"
            logger.warning("Could not read UI state; using defaults")
            return None
        if not isinstance(raw, dict):
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Ignoring UI state with unexpected root type")
            return None
        version = raw.get("schema_version")
        if version == UI_STATE_LEGACY_SCHEMA_VERSION:
            parsed = self._parse_window(raw)
            if parsed is None:
                self.last_error = "invalid"
                self._unreadable = True
                logger.warning("Ignoring malformed legacy UI state fields")
                return None
            window, collapsed = parsed
            # Schema 1 had one global detail flag; keep it as the fallback for
            # categories while all new per-category fields start at defaults.
            migrated = UiState(window=window, detail_panel_collapsed=collapsed, categories={})
            try:
                write_json_atomic(self.path, migrated.to_dict())
            except OSError, ValueError:
                # A read-only home still loads successfully; the next save retries.
                logger.warning("Could not migrate legacy UI state")
            return migrated
        if version != UI_STATE_SCHEMA_VERSION:
            self.last_error = "version"
            self._unreadable = True
            self._unreadable_error = "version"
            logger.warning("Ignoring UI state with unsupported schema version")
            return None
        parsed = self._parse_window(raw)
        if parsed is None:
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Ignoring malformed UI state fields")
            return None
        window, collapsed = parsed
        raw_categories = raw.get("categories", {})
        if not isinstance(raw_categories, dict):
            self.last_error = "invalid"
            self._unreadable = True
            logger.warning("Ignoring UI state with malformed categories")
            return None
        categories: dict[str, CategoryLayoutState] = {}
        for category, raw_layout in raw_categories.items():
            if not isinstance(category, str) or category not in UI_STATE_LAYOUT_CATEGORIES:
                continue
            layout = CategoryLayoutState.from_dict(raw_layout)
            if layout is not None:
                categories[category] = layout
        return UiState(window=window, detail_panel_collapsed=collapsed, categories=categories)

    def save(self, state: UiState) -> bool:
        if self._unreadable:
            try:
                preserve_unreadable_json(self.path)
            except OSError as exc:
                self.last_error = self._unreadable_error
                logger.warning(
                    "Could not preserve unreadable UI state; refusing to overwrite: %s", exc
                )
                return False
            self._unreadable = False
            self._unreadable_error = "invalid"
        self.last_error = None
        try:
            write_json_atomic(self.path, state.to_dict())
        except OSError, ValueError:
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
        self._unreadable = False
        self._unreadable_error = "invalid"
        return True
