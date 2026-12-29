"""Immutable theme specification and registry (U3).

The theme definition is the single source of truth for semantic colour roles,
shared layout scale references and motion timing references.  Qt-free by
design: ``endfield.py`` / ``paint_kit.py`` / ``motion.py`` consume this module,
while widgets keep using the legacy ``endfield_tokens`` / ``token_color`` /
``widget_token`` / ``card_palette`` entry points.

This is not a plugin system: the production registry is closed to the two
shipped themes.  ``ThemeRegistry.with_spec()`` returns an isolated copy for
tests and the component catalog so new themes can be evaluated without
touching pages or the production registry.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

LIGHT_THEME_NAME = "default"
DARK_THEME_NAME = "dark"
COLOR_ROLES: tuple[str, ...] = (
    "paper",
    "panel",
    "ink",
    "ink2",
    "rule",
    "chip",
    "signal",
    "on_signal",
    "trace",
    "danger",
    "command",
    "command_text",
    "command_muted",
    "command_line",
    "command_hover",
)
TYPE_SCALE_KEYS: tuple[str, ...] = ("micro", "small", "body", "heading", "title", "display", "hero")
SPACE_SCALE_KEYS: tuple[str, ...] = ("xs", "sm", "md", "lg", "xl", "xxl")

_TYPE_SCALE_VALUES = {
    "micro": 11,
    "small": 13,
    "body": 15,
    "heading": 18,
    "title": 24,
    "display": 30,
    "hero": 38,
}
_SPACE_SCALE_VALUES = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
    "xxl": 32,
}
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _freeze_scale(name: str, values: Mapping[str, int], keys: tuple[str, ...]) -> Mapping[str, int]:
    if not isinstance(values, Mapping):
        raise TypeError(f"{name} must be a mapping")
    if set(values) != set(keys) or len(values) != len(keys):
        raise ValueError(f"{name} must define exactly {keys!r}, got {tuple(values)!r}")
    frozen: dict[str, int] = {}
    for key in keys:
        value = values[key]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name}[{key!r}] must be a positive integer")
        frozen[key] = value
    return MappingProxyType(frozen)


@dataclass(frozen=True, slots=True)
class ThemeLayout:
    """References to the shared layout scales used by painted controls."""

    type_scale: Mapping[str, int]
    space_scale: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "type_scale", _freeze_scale("type_scale", self.type_scale, TYPE_SCALE_KEYS)
        )
        object.__setattr__(
            self, "space_scale", _freeze_scale("space_scale", self.space_scale, SPACE_SCALE_KEYS)
        )


@dataclass(frozen=True, slots=True)
class ThemeMotion:
    """References to the motion timings used by animated controls."""

    row_ms: int = 200
    wipe_ms: int = 280
    page_ms: int = 160
    exit_ratio: float = 0.66

    def __post_init__(self) -> None:
        for name in ("row_ms", "wipe_ms", "page_ms"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if not 0.0 < float(self.exit_ratio) < 1.0:
            raise ValueError("exit_ratio must be between 0 and 1")


DEFAULT_THEME_LAYOUT = ThemeLayout(
    type_scale=_TYPE_SCALE_VALUES,
    space_scale=_SPACE_SCALE_VALUES,
)
DEFAULT_THEME_MOTION = ThemeMotion()


@dataclass(frozen=True, slots=True)
class ThemeSpec:
    """Immutable semantic theme definition."""

    name: str
    label_key: str
    is_dark: bool
    colors: Mapping[str, str]
    layout: ThemeLayout = field(default_factory=lambda: DEFAULT_THEME_LAYOUT)
    motion: ThemeMotion = field(default_factory=lambda: DEFAULT_THEME_MOTION)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name or self.name.strip() != self.name:
            raise ValueError("theme name must be a non-empty trimmed string")
        if not isinstance(self.label_key, str) or not self.label_key:
            raise ValueError("theme label_key must be a non-empty string")
        if not isinstance(self.is_dark, bool):
            raise ValueError("theme is_dark must be a bool")
        if not isinstance(self.colors, Mapping):
            raise TypeError("theme colors must be a mapping")
        missing = [role for role in COLOR_ROLES if role not in self.colors]
        extra = sorted(set(self.colors) - set(COLOR_ROLES))
        if missing or extra:
            raise ValueError(
                f"theme {self.name!r} must define exactly the semantic color roles; "
                f"missing={missing}, extra={extra}"
            )
        frozen: dict[str, str] = {}
        for role in COLOR_ROLES:
            value = self.colors[role]
            if not isinstance(value, str) or not _HEX_COLOR.fullmatch(value):
                raise ValueError(f"theme color {role!r} must be #RRGGBB, got {value!r}")
            frozen[role] = value
        object.__setattr__(self, "colors", MappingProxyType(frozen))
        if not isinstance(self.layout, ThemeLayout):
            raise TypeError("theme layout must be a ThemeLayout")
        if not isinstance(self.motion, ThemeMotion):
            raise TypeError("theme motion must be a ThemeMotion")

    def color(self, role: str) -> str:
        """Return a semantic color role; unknown roles fall back to ink."""
        return self.colors.get(role, self.colors["ink"])


class ThemeRegistry:
    """Ordered immutable view over registered ThemeSpecs."""

    def __init__(
        self,
        specs: Iterable[ThemeSpec] = (),
        *,
        default_name: str = "default",
    ) -> None:
        self._specs: dict[str, ThemeSpec] = {}
        for spec in specs:
            if not isinstance(spec, ThemeSpec):
                raise TypeError("ThemeRegistry only accepts ThemeSpec instances")
            if spec.name in self._specs:
                raise ValueError(f"duplicate theme name: {spec.name!r}")
            self._specs[spec.name] = spec
        if default_name not in self._specs:
            raise ValueError(f"default theme {default_name!r} is not registered")
        self._default_name = default_name

    @property
    def default_name(self) -> str:
        return self._default_name

    @property
    def default(self) -> ThemeSpec:
        return self._specs[self._default_name]

    def names(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def contains(self, name: object) -> bool:
        return isinstance(name, str) and name in self._specs

    def spec(self, name: str) -> ThemeSpec:
        try:
            return self._specs[name]
        except KeyError:
            raise KeyError(f"unknown theme: {name!r}") from None

    def resolve_name(self, name: object) -> str:
        if isinstance(name, str) and name in self._specs:
            return name
        return self._default_name

    def resolve(self, name: object) -> ThemeSpec:
        return self._specs[self.resolve_name(name)]

    def with_specs(self, *specs: ThemeSpec) -> ThemeRegistry:
        """Return an isolated registry with *specs* appended; self stays unchanged."""
        merged = list(self._specs.values())
        known = set(self._specs)
        for spec in specs:
            if not isinstance(spec, ThemeSpec):
                raise TypeError("ThemeRegistry only accepts ThemeSpec instances")
            if spec.name in known:
                raise ValueError(f"duplicate theme name: {spec.name!r}")
            known.add(spec.name)
            merged.append(spec)
        return ThemeRegistry(merged, default_name=self._default_name)

    def with_spec(self, spec: ThemeSpec) -> ThemeRegistry:
        return self.with_specs(spec)


_DEFAULT_SPEC = ThemeSpec(
    name=LIGHT_THEME_NAME,
    label_key="settings.theme.default",
    is_dark=False,
    colors={
        "paper": "#F3F1EA",
        "panel": "#FFFEFA",
        "ink": "#161616",
        "ink2": "#5C5C5C",
        "rule": "#DCD8CC",
        "chip": "#E7E3D8",
        "signal": "#FFFA00",
        "on_signal": "#161616",
        "trace": "#161616",
        "danger": "#B3261E",
        "command": "#161616",
        "command_text": "#EDEDED",
        "command_muted": "#A3A3A3",
        "command_line": "#353535",
        "command_hover": "#2A2A2A",
    },
)
_DARK_SPEC = ThemeSpec(
    name=DARK_THEME_NAME,
    label_key="settings.theme.dark",
    is_dark=True,
    colors={
        "paper": "#1B1A17",
        "panel": "#24221E",
        "ink": "#EDEDED",
        "ink2": "#A3A3A3",
        "rule": "#38352F",
        "chip": "#302D28",
        "signal": "#FFFA00",
        "on_signal": "#161616",
        "trace": "#FFFA00",
        "danger": "#FF8A7A",
        "command": "#111111",
        "command_text": "#EDEDED",
        "command_muted": "#A3A3A3",
        "command_line": "#353535",
        "command_hover": "#242424",
    },
)

DEFAULT_THEME_REGISTRY = ThemeRegistry((_DEFAULT_SPEC, _DARK_SPEC))


def theme_registry() -> ThemeRegistry:
    """Return the production theme registry (no public plugin registration)."""
    return DEFAULT_THEME_REGISTRY


__all__ = [
    "COLOR_ROLES",
    "DARK_THEME_NAME",
    "DEFAULT_THEME_LAYOUT",
    "DEFAULT_THEME_MOTION",
    "DEFAULT_THEME_REGISTRY",
    "LIGHT_THEME_NAME",
    "SPACE_SCALE_KEYS",
    "TYPE_SCALE_KEYS",
    "ThemeLayout",
    "ThemeMotion",
    "ThemeRegistry",
    "ThemeSpec",
    "theme_registry",
]
