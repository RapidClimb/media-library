"""Stable, serializable page state contract for shell, tests and recovery (U8).

A :class:`ViewState` is the semantic description of one page at a point in
time: identity, title / eyebrow / stats, loading / empty / error state,
stable selection ids, command snapshots with localized disabled reasons,
load / refresh generation and an optional :class:`QueryState`.  It never
contains widgets, callbacks, cover bytes or private page attributes, so tests
(through ``PageDriver``), future workers and state recovery can inspect a page
without depending on its widget tree.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ....filters import FILTER_SORTS
from .chrome_model import ChromeAction, ChromeModel

VIEW_STATE_SCHEMA = 1
SURFACE_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
COMMAND_ID_PATTERN = re.compile(r"[a-z][a-z0-9_.]*")
VIEW_STATES: frozenset[str] = frozenset({"ready", "loading", "empty", "error"})
VIEW_LAYOUTS: frozenset[str] = frozenset({"inline", "stacked"})
QUERY_VIEW_MODES: tuple[str, ...] = ("cards", "compact")
QUERY_SORT_KEYS: frozenset[str] = frozenset(FILTER_SORTS)
DEFAULT_DISABLED_REASON_KEY = "command.disabled.unavailable"

QueryFilter = tuple[tuple[str, str], ...]
ViewStat = tuple[tuple[str, str], ...]


def _validate_surface_id(value: object) -> str:
    if not isinstance(value, str) or SURFACE_ID_PATTERN.fullmatch(value) is None:
        raise ValueError(f"Invalid view state surface_id: {value!r}")
    return value


def _validate_command_id(value: object) -> str:
    if not isinstance(value, str) or COMMAND_ID_PATTERN.fullmatch(value) is None:
        raise ValueError(f"Invalid command snapshot id: {value!r}")
    return value


def _validate_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a boolean.")
    return value


def _validate_str(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string.")
    return value


def _normalize_pairs(raw: object, *, label: str) -> tuple[tuple[str, str], ...]:
    if raw is None:
        return ()
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Iterable):
        raise TypeError(f"{label} must be a sequence of (name, value) pairs.")
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for pair in raw:
        if isinstance(pair, (str, bytes)) or not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise TypeError(f"{label} must contain (name, value) pairs.")
        name, value = pair
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError(f"{label} names must be unique non-empty strings.")
        if not isinstance(value, str):
            raise TypeError(f"{label} values must be strings.")
        seen.add(name)
        pairs.append((name, value))
    return tuple(pairs)


@dataclass(frozen=True, slots=True)
class CommandSnapshot:
    """Immutable snapshot of one resolved command or page action."""

    command_id: str
    title: str = ""
    title_key: str = ""
    enabled: bool = True
    visible: bool = True
    checked: bool = False
    disabled_reason_key: str = ""
    disabled_reason: str = ""
    shortcut: str = ""

    def __post_init__(self) -> None:
        _validate_command_id(self.command_id)
        for name in (
            "title",
            "title_key",
            "disabled_reason_key",
            "disabled_reason",
            "shortcut",
        ):
            _validate_str(getattr(self, name), f"CommandSnapshot {name}")
        for name in ("enabled", "visible", "checked"):
            _validate_bool(getattr(self, name), f"CommandSnapshot {name}")
        if self.enabled:
            object.__setattr__(self, "disabled_reason_key", "")
            object.__setattr__(self, "disabled_reason", "")

    @property
    def action_id(self) -> str:
        """Compatibility alias used by public page action views."""
        return self.command_id

    @property
    def label_text(self) -> str:
        return self.title

    @property
    def label_key(self) -> str:
        return self.title_key

    @property
    def tooltip_text(self) -> str:
        return self.disabled_reason

    def to_dict(self) -> dict[str, Any]:
        return {
            "command_id": self.command_id,
            "title": self.title,
            "title_key": self.title_key,
            "enabled": self.enabled,
            "visible": self.visible,
            "checked": self.checked,
            "disabled_reason_key": self.disabled_reason_key,
            "disabled_reason": self.disabled_reason,
            "shortcut": self.shortcut,
        }

    @classmethod
    def from_dict(cls, raw: object) -> CommandSnapshot | None:
        """Parse one command snapshot, returning ``None`` for unusable entries."""
        if not isinstance(raw, Mapping):
            return None
        command_id = raw.get("command_id")
        if not isinstance(command_id, str) or COMMAND_ID_PATTERN.fullmatch(command_id) is None:
            return None

        def text(name: str) -> str:
            value = raw.get(name, "")
            return value if isinstance(value, str) else ""

        def flag(name: str, default: bool) -> bool:
            value = raw.get(name, default)
            return value if isinstance(value, bool) else default

        enabled = flag("enabled", True)
        reason_key = text("disabled_reason_key")
        reason = text("disabled_reason")
        if not enabled and not reason_key and not reason:
            reason_key = DEFAULT_DISABLED_REASON_KEY
        return cls(
            command_id=command_id,
            title=text("title"),
            title_key=text("title_key"),
            enabled=enabled,
            visible=flag("visible", True),
            checked=flag("checked", False),
            disabled_reason_key=reason_key if not enabled else "",
            disabled_reason=reason if not enabled else "",
            shortcut=text("shortcut"),
        )


@dataclass(frozen=True, slots=True)
class QueryState:
    """Semantic search / filter / sort / page / view mode snapshot."""

    search: str = ""
    filters: QueryFilter = ()
    sort: str = "default"
    page: int = 0
    page_size: int = 0
    view_mode: str = "cards"

    def __post_init__(self) -> None:
        _validate_str(self.search, "QueryState search")
        _validate_str(self.sort, "QueryState sort")
        if self.sort not in QUERY_SORT_KEYS:
            raise ValueError(f"Unknown query sort: {self.sort!r}")
        if isinstance(self.page, bool) or not isinstance(self.page, int) or self.page < 0:
            raise ValueError("QueryState page must be a non-negative integer.")
        if (
            isinstance(self.page_size, bool)
            or not isinstance(self.page_size, int)
            or self.page_size < 0
        ):
            raise ValueError("QueryState page_size must be a non-negative integer.")
        if self.view_mode not in QUERY_VIEW_MODES:
            raise ValueError(f"Unknown query view_mode: {self.view_mode!r}")
        object.__setattr__(
            self, "filters", _normalize_pairs(self.filters, label="QueryState filters")
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "search": self.search,
            "filters": [[name, value] for name, value in self.filters],
            "sort": self.sort,
            "page": self.page,
            "page_size": self.page_size,
            "view_mode": self.view_mode,
        }

    @classmethod
    def from_dict(cls, raw: object) -> QueryState | None:
        """Parse a query state, falling back per field on unknown / bad values."""
        if not isinstance(raw, Mapping):
            return None
        search = raw.get("search", "")
        if not isinstance(search, str):
            search = ""
        sort = raw.get("sort", "default")
        if not isinstance(sort, str) or sort not in QUERY_SORT_KEYS:
            sort = "default"
        page = raw.get("page", 0)
        if isinstance(page, bool) or not isinstance(page, int) or page < 0:
            page = 0
        page_size = raw.get("page_size", 0)
        if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 0:
            page_size = 0
        view_mode = raw.get("view_mode", "cards")
        if not isinstance(view_mode, str) or view_mode not in QUERY_VIEW_MODES:
            view_mode = "cards"
        filters: list[tuple[str, str]] = []
        seen: set[str] = set()
        raw_filters = raw.get("filters", ())
        if isinstance(raw_filters, (list, tuple)):
            for item in raw_filters:
                if (
                    not isinstance(item, (list, tuple))
                    or len(item) != 2
                    or not isinstance(item[0], str)
                    or not item[0]
                    or item[0] in seen
                    or not isinstance(item[1], str)
                ):
                    continue
                seen.add(item[0])
                filters.append((item[0], item[1]))
        return cls(
            search=search,
            filters=tuple(filters),
            sort=sort,
            page=page,
            page_size=page_size,
            view_mode=view_mode,
        )


@dataclass(frozen=True, slots=True)
class ViewState:
    """Serializable semantic state of one page without widget references."""

    surface_id: str
    title: str = ""
    title_key: str = ""
    eyebrow: str = ""
    eyebrow_key: str = ""
    stats: ViewStat = ()
    state: str = "ready"
    error: str = ""
    selection: tuple[str, ...] = ()
    commands: tuple[CommandSnapshot, ...] = ()
    available_commands: frozenset[str] = frozenset()
    generation: int = 0
    query: QueryState | None = None
    layout: str = "inline"
    heading: str = ""
    heading_visible: bool = True
    summary_visible: bool = True

    def __post_init__(self) -> None:
        _validate_surface_id(self.surface_id)
        for name in ("title", "title_key", "eyebrow", "eyebrow_key", "error", "heading"):
            _validate_str(getattr(self, name), f"ViewState {name}")
        if self.state not in VIEW_STATES:
            raise ValueError(f"Unknown view state: {self.state!r}")
        if self.layout not in VIEW_LAYOUTS:
            raise ValueError(f"Unknown view layout: {self.layout!r}")
        if isinstance(self.generation, bool) or not isinstance(self.generation, int):
            raise TypeError("ViewState generation must be an integer.")
        if self.generation < 0:
            raise ValueError("ViewState generation must be non-negative.")
        object.__setattr__(self, "stats", _normalize_pairs(self.stats, label="ViewState stats"))
        selection = tuple(self.selection)
        if any(not isinstance(item, str) or not item for item in selection):
            raise ValueError("ViewState selection ids must be non-empty strings.")
        if len(set(selection)) != len(selection):
            raise ValueError("ViewState selection ids must be unique.")
        object.__setattr__(self, "selection", selection)
        commands = tuple(self.commands)
        if any(not isinstance(command, CommandSnapshot) for command in commands):
            raise TypeError("ViewState commands must be CommandSnapshot instances.")
        seen: set[str] = set()
        for command in commands:
            if command.command_id in seen:
                raise ValueError(f"Duplicate command snapshot: {command.command_id}")
            seen.add(command.command_id)
        object.__setattr__(self, "commands", commands)
        if not isinstance(self.available_commands, frozenset):
            if isinstance(self.available_commands, str):
                raise TypeError("available_commands must be a set of command ids.")
            object.__setattr__(self, "available_commands", frozenset(self.available_commands))
        if any(
            not isinstance(command_id, str) or not command_id
            for command_id in self.available_commands
        ):
            raise ValueError("available_commands must contain non-empty strings.")
        if self.query is not None and not isinstance(self.query, QueryState):
            raise TypeError("ViewState query must be a QueryState or None.")
        _validate_bool(self.heading_visible, "ViewState heading_visible")
        _validate_bool(self.summary_visible, "ViewState summary_visible")

    @property
    def state_key(self) -> str:
        return self.surface_id

    @property
    def actions(self) -> tuple[CommandSnapshot, ...]:
        """Alias used by the public page action contract."""
        return self.commands

    def action_ids(self) -> tuple[str, ...]:
        return tuple(command.command_id for command in self.commands)

    def action(self, action_id: str) -> CommandSnapshot | None:
        for command in self.commands:
            if command.command_id == action_id:
                return command
        return None

    def stat(self, name: str, default: str = "") -> str:
        for key, value in self.stats:
            if key == name:
                return value
        return default

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": VIEW_STATE_SCHEMA,
            "surface_id": self.surface_id,
            "title": self.title,
            "title_key": self.title_key,
            "eyebrow": self.eyebrow,
            "eyebrow_key": self.eyebrow_key,
            "stats": [[name, value] for name, value in self.stats],
            "state": self.state,
            "error": self.error,
            "selection": list(self.selection),
            "commands": [command.to_dict() for command in self.commands],
            "available_commands": sorted(self.available_commands),
            "generation": self.generation,
            "query": self.query.to_dict() if self.query is not None else None,
            "layout": self.layout,
            "heading": self.heading,
            "heading_visible": self.heading_visible,
            "summary_visible": self.summary_visible,
        }

    @classmethod
    def from_dict(cls, raw: object) -> ViewState:
        """Parse a serialized state, falling back per field for unknown values."""
        if not isinstance(raw, Mapping):
            raise TypeError("ViewState payload must be a mapping.")
        surface_id = _validate_surface_id(raw.get("surface_id"))

        def text(name: str) -> str:
            value = raw.get(name, "")
            return value if isinstance(value, str) else ""

        def flag(name: str, default: bool) -> bool:
            value = raw.get(name, default)
            return value if isinstance(value, bool) else default

        state = raw.get("state", "ready")
        if not isinstance(state, str) or state not in VIEW_STATES:
            state = "ready"
        layout = raw.get("layout", "inline")
        if not isinstance(layout, str) or layout not in VIEW_LAYOUTS:
            layout = "inline"
        generation = raw.get("generation", 0)
        if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
            generation = 0

        stats: list[tuple[str, str]] = []
        seen_stats: set[str] = set()
        raw_stats = raw.get("stats", ())
        if isinstance(raw_stats, (list, tuple)):
            for item in raw_stats:
                if (
                    not isinstance(item, (list, tuple))
                    or len(item) != 2
                    or not isinstance(item[0], str)
                    or not item[0]
                    or item[0] in seen_stats
                    or not isinstance(item[1], str)
                ):
                    continue
                seen_stats.add(item[0])
                stats.append((item[0], item[1]))

        selection: list[str] = []
        raw_selection = raw.get("selection", ())
        if isinstance(raw_selection, (list, tuple)):
            for item in raw_selection:
                if isinstance(item, str) and item and item not in selection:
                    selection.append(item)

        commands: list[CommandSnapshot] = []
        raw_commands = raw.get("commands", ())
        if isinstance(raw_commands, (list, tuple)):
            for item in raw_commands:
                command = CommandSnapshot.from_dict(item)
                if command is None or any(
                    existing.command_id == command.command_id for existing in commands
                ):
                    continue
                commands.append(command)

        available: set[str] = set()
        raw_available = raw.get("available_commands", ())
        if isinstance(raw_available, (list, tuple, set, frozenset)):
            available = {item for item in raw_available if isinstance(item, str) and bool(item)}

        query = QueryState.from_dict(raw.get("query")) if raw.get("query") is not None else None
        return cls(
            surface_id=surface_id,
            title=text("title"),
            title_key=text("title_key"),
            eyebrow=text("eyebrow"),
            eyebrow_key=text("eyebrow_key"),
            stats=tuple(stats),
            state=state,
            error=text("error"),
            selection=tuple(selection),
            commands=tuple(commands),
            available_commands=frozenset(available),
            generation=generation,
            query=query,
            layout=layout,
            heading=text("heading"),
            heading_visible=flag("heading_visible", True),
            summary_visible=flag("summary_visible", True),
        )

    @classmethod
    def from_json(cls, payload: str, *, fallback_surface_id: str = "unknown") -> ViewState:
        """Restore a state, returning a safe fallback for corrupt / foreign payloads."""
        try:
            raw = json.loads(payload)
            return cls.from_dict(raw)
        except TypeError, ValueError, json.JSONDecodeError:
            return cls(surface_id=fallback_surface_id)


def snapshot_from_resolution(resolution: Any) -> CommandSnapshot:
    """Build a command snapshot from a ``CommandRegistry.resolve`` result."""
    spec = resolution.spec
    enabled = bool(resolution.enabled)
    return CommandSnapshot(
        command_id=spec.id,
        title=resolution.title,
        title_key=spec.title_key,
        enabled=enabled,
        visible=True,
        checked=bool(resolution.checked),
        disabled_reason_key=spec.disabled_reason_key if not enabled else "",
        disabled_reason=resolution.reason if not enabled else "",
        shortcut=resolution.shortcut,
    )


def command_snapshots(
    registry: Any,
    surface: str | None = None,
    context: Any = None,
) -> tuple[CommandSnapshot, ...]:
    """Resolve a registry surface once, without duplicating command definitions."""
    return tuple(
        snapshot_from_resolution(registry.resolve(spec, context))
        for spec in registry.specs(surface)
    )


def _translate(
    translate: Callable[..., str] | None,
    key: str,
    args: Iterable[tuple[str, str | int]] = (),
) -> str:
    if translate is None or not key:
        return ""
    return translate(key, **dict(args))


def _action_snapshot(
    action: ChromeAction,
    *,
    translate: Callable[..., str] | None,
) -> CommandSnapshot:
    title = action.label_text or _translate(translate, action.label_key, action.label_args)
    command_id = action.action_id
    disabled_key = action.tooltip_key if not action.enabled else ""
    disabled_reason = ""
    if not action.enabled:
        disabled_reason = _translate(translate, action.tooltip_key) or action.tooltip_text
        if not disabled_key and not disabled_reason:
            disabled_key = DEFAULT_DISABLED_REASON_KEY
    return CommandSnapshot(
        command_id=command_id,
        title=title or action.label_key,
        title_key=action.label_key or command_id,
        enabled=action.enabled,
        visible=action.visible,
        checked=action.checked,
        disabled_reason_key=disabled_key,
        disabled_reason=disabled_reason,
    )


def view_state_from_chrome(
    model: ChromeModel,
    *,
    generation: int = 0,
    query: QueryState | None = None,
    translate: Callable[..., str] | None = None,
) -> ViewState:
    """Adapt an existing U1 ``ChromeModel`` to a :class:`ViewState`."""
    summary = model.summary or _translate(translate, model.summary_key, model.summary_args)
    title = _translate(translate, model.title_key)
    eyebrow = _translate(translate, model.eyebrow_key)
    actions = (*model.primary_actions, *model.secondary_actions)
    return ViewState(
        surface_id=model.surface_id,
        title=title,
        title_key=model.title_key,
        eyebrow=eyebrow,
        eyebrow_key=model.eyebrow_key,
        stats=(("summary", summary),) if summary else (),
        state=model.state,
        error=model.error_message,
        selection=model.selection,
        commands=tuple(_action_snapshot(action, translate=translate) for action in actions),
        available_commands=model.available_commands,
        generation=generation,
        query=query,
        layout=model.layout,
        heading=model.heading,
        heading_visible=model.heading_visible,
        summary_visible=model.summary_visible,
    )


def _coerce_state(
    raw: object,
    *,
    generation: int = 0,
    query: QueryState | None = None,
    translate: Callable[..., str] | None = None,
) -> ViewState:
    if isinstance(raw, ViewState):
        return raw
    if isinstance(raw, ChromeModel):
        return view_state_from_chrome(raw, generation=generation, query=query, translate=translate)
    if isinstance(raw, Mapping):
        return ViewState.from_dict(raw)
    raise TypeError(f"Unsupported page snapshot type: {type(raw).__name__}")


def view_state_for_page(page: object) -> ViewState:
    """Return a page's ViewState; legacy pages fall back to public snapshots."""
    view_state = getattr(page, "view_state", None)
    if callable(view_state):
        return _coerce_state(view_state())
    snapshot = getattr(page, "view_snapshot", None)
    if callable(snapshot):
        return _coerce_state(snapshot())
    return legacy_page_view_state(page)


def legacy_page_view_state(
    page: object,
    *,
    surface_id: str | None = None,
    title_key: str = "",
    translate: Callable[..., str] | None = None,
) -> ViewState:
    """Adapter for old pages that only expose public attributes / methods.

    Reads public ``surface_id`` or ``current_category``, optional
    ``current_card_key()`` / ``selection``, ``error_message`` and ``state``;
    unmigrated pages keep their old tests and can be migrated incrementally.
    """
    raw_surface = surface_id
    if raw_surface is None:
        raw_surface = getattr(page, "surface_id", None)
    if not isinstance(raw_surface, str) or not raw_surface:
        legacy_category = getattr(page, "current_category", None)
        if isinstance(legacy_category, str):
            raw_surface = legacy_category
    surface = _validate_surface_id(raw_surface)

    title = ""
    raw_title = getattr(page, "title", None)
    if isinstance(raw_title, str):
        title = raw_title
    elif translate is not None and title_key:
        title = translate(title_key)

    selection: tuple[str, ...] = ()
    raw_selection = getattr(page, "selection", None)
    if isinstance(raw_selection, (tuple, list)):
        selection = tuple(str(item) for item in raw_selection if isinstance(item, str) and item)
    else:
        current_key = getattr(page, "current_card_key", None)
        if callable(current_key):
            key = current_key()
            if isinstance(key, str) and key:
                selection = (key,)

    state = getattr(page, "state", "ready")
    if not isinstance(state, str) or state not in VIEW_STATES:
        state = "ready"
    error = getattr(page, "error_message", "")
    if not isinstance(error, str):
        error = ""
    generation = getattr(page, "view_generation", 0)
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
        generation = 0
    return ViewState(
        surface_id=surface,
        title=title,
        title_key=title_key,
        state=state,
        error=error,
        selection=selection,
        generation=generation,
    )


__all__ = [
    "COMMAND_ID_PATTERN",
    "DEFAULT_DISABLED_REASON_KEY",
    "QUERY_SORT_KEYS",
    "QUERY_VIEW_MODES",
    "VIEW_LAYOUTS",
    "VIEW_STATES",
    "VIEW_STATE_SCHEMA",
    "CommandSnapshot",
    "QueryState",
    "ViewState",
    "command_snapshots",
    "legacy_page_view_state",
    "snapshot_from_resolution",
    "view_state_for_page",
    "view_state_from_chrome",
]
