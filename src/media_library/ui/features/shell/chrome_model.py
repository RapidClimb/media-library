"""Immutable chrome model shared by AppShell and page surfaces (U1).

A :class:`ChromeModel` describes the current page chrome (identity, summary,
primary / secondary actions, state, selection and available commands) without
holding widgets, callbacks or business logic.  ``AppShell`` renders it and
forwards action clicks to command dispatchers / owner callbacks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHROME_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
ACTION_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
ACTION_ROLES: frozenset[str] = frozenset({"primary", "secondary", "quiet"})
ACTION_PLACEMENTS: frozenset[str] = frozenset({"leading", "trailing"})
CHROME_LAYOUTS: frozenset[str] = frozenset({"inline", "stacked"})
CHROME_STATES: frozenset[str] = frozenset({"ready", "loading", "empty", "error"})

ChromeArgValue = str | int
ChromeArgs = tuple[tuple[str, ChromeArgValue], ...]


def _validate_id(value: object, label: str) -> str:
    if not isinstance(value, str) or CHROME_ID_PATTERN.fullmatch(value) is None:
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def _normalize_args(raw: object, *, label: str) -> ChromeArgs:
    if raw is None:
        return ()
    if not isinstance(raw, (tuple, list)):
        raise TypeError(f"{label} must be a sequence of (name, value) pairs.")
    pairs: list[tuple[str, ChromeArgValue]] = []
    seen: set[str] = set()
    for pair in raw:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise TypeError(f"{label} must contain (name, value) pairs.")
        name, value = pair
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError(f"{label} names must be unique non-empty strings.")
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise TypeError(f"{label} values must be strings or integers.")
        seen.add(name)
        pairs.append((name, value))
    return tuple(pairs)


@dataclass(frozen=True, slots=True)
class ChromeAction:
    """Descriptor for one page-chrome action; callbacks stay outside the model."""

    action_id: str
    label_key: str = ""
    label_text: str = ""
    command_id: str = ""
    role: str = "secondary"
    placement: str = "trailing"
    tooltip_key: str = ""
    tooltip_text: str = ""
    accessible_key: str = ""
    accessible_text: str = ""
    label_args: ChromeArgs = ()
    visible: bool = True
    enabled: bool = True
    checkable: bool = False
    checked: bool = False

    def __post_init__(self) -> None:
        if (
            not isinstance(self.action_id, str)
            or ACTION_ID_PATTERN.fullmatch(self.action_id) is None
        ):
            raise ValueError(f"Invalid chrome action id: {self.action_id!r}")
        if not (self.label_key or self.label_text or self.command_id):
            raise ValueError(
                f"Chrome action {self.action_id!r} needs a label key, label text or command id."
            )
        if not isinstance(self.label_key, str) or not isinstance(self.label_text, str):
            raise TypeError("Chrome action label fields must be strings.")
        if not isinstance(self.command_id, str):
            raise TypeError("Chrome action command_id must be a string.")
        if self.role not in ACTION_ROLES:
            raise ValueError(f"Unknown chrome action role: {self.role!r}")
        if self.placement not in ACTION_PLACEMENTS:
            raise ValueError(f"Unknown chrome action placement: {self.placement!r}")
        for name in ("tooltip_key", "tooltip_text", "accessible_key", "accessible_text"):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"Chrome action {name} must be a string.")
        normalized_args = _normalize_args(self.label_args, label="label_args")
        object.__setattr__(self, "label_args", normalized_args)
        for name in ("visible", "enabled", "checkable", "checked"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"Chrome action {name} must be a boolean.")


@dataclass(frozen=True, slots=True)
class ChromeModel:
    """Immutable description of the active page chrome for one surface."""

    surface_id: str
    eyebrow_key: str = ""
    title_key: str = ""
    summary: str = ""
    summary_key: str = ""
    summary_args: ChromeArgs = ()
    summary_visible: bool = True
    heading: str = ""
    heading_key: str = ""
    heading_visible: bool = True
    layout: str = "inline"
    visible: bool = True
    primary_actions: tuple[ChromeAction, ...] = ()
    secondary_actions: tuple[ChromeAction, ...] = ()
    state: str = "ready"
    error_message: str = ""
    selection: tuple[str, ...] = ()
    available_commands: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        _validate_id(self.surface_id, "chrome surface_id")
        for name in ("eyebrow_key", "title_key", "summary", "summary_key", "heading"):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"ChromeModel {name} must be a string.")
        if not isinstance(self.heading_key, str):
            raise TypeError("ChromeModel heading_key must be a string.")
        if not isinstance(self.error_message, str):
            raise TypeError("ChromeModel error_message must be a string.")
        if self.layout not in CHROME_LAYOUTS:
            raise ValueError(f"Unknown chrome layout: {self.layout!r}")
        if self.state not in CHROME_STATES:
            raise ValueError(f"Unknown chrome state: {self.state!r}")
        for name in ("summary_visible", "heading_visible", "visible"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"ChromeModel {name} must be a boolean.")
        primary = tuple(self.primary_actions)
        secondary = tuple(self.secondary_actions)
        actions = (*primary, *secondary)
        if any(not isinstance(action, ChromeAction) for action in actions):
            raise TypeError("ChromeModel actions must be ChromeAction instances.")
        seen: set[str] = set()
        for action in actions:
            if action.action_id in seen:
                raise ValueError(f"Chrome action already registered: {action.action_id}")
            seen.add(action.action_id)
        object.__setattr__(self, "primary_actions", primary)
        object.__setattr__(self, "secondary_actions", secondary)

        summary_args = _normalize_args(self.summary_args, label="summary_args")
        object.__setattr__(self, "summary_args", summary_args)

        raw_selection = tuple(self.selection)
        if any(not isinstance(item, str) or not item for item in raw_selection):
            raise ValueError("Chrome selection ids must be non-empty strings.")
        if len(set(raw_selection)) != len(raw_selection):
            raise ValueError("Chrome selection ids must be unique.")
        object.__setattr__(self, "selection", raw_selection)

        if not isinstance(self.available_commands, frozenset):
            if isinstance(self.available_commands, str):
                raise TypeError("available_commands must be a set of command ids, not a string.")
            object.__setattr__(self, "available_commands", frozenset(self.available_commands))
        if any(
            not isinstance(command_id, str) or not command_id
            for command_id in self.available_commands
        ):
            raise ValueError("available_commands must contain non-empty strings.")

    @property
    def selection_count(self) -> int:
        return len(self.selection)

    @property
    def actions(self) -> tuple[ChromeAction, ...]:
        return (*self.primary_actions, *self.secondary_actions)

    def action(self, action_id: str) -> ChromeAction | None:
        for action in self.actions:
            if action.action_id == action_id:
                return action
        return None

    def action_ids(self) -> tuple[str, ...]:
        return tuple(action.action_id for action in self.actions)


def chrome_args(**values: ChromeArgValue) -> ChromeArgs:
    """Build validated translation arguments for ChromeModel / ChromeAction."""
    return _normalize_args(tuple(values.items()), label="chrome args")
