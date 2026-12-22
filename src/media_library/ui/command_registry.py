"""Shared command registry for menus, context menus and the command palette.

Every user-visible action that appears in more than one surface is described
once by a :class:`CommandSpec`.  Menus, the detail "more" menu, card context
menus, the command palette and the shortcut help all resolve titles, checked
state and disabled reasons through the same registry so those surfaces cannot
drift apart.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

SURFACE_TOOLS = "tools"
SURFACE_FILTERS = "filters"
SURFACE_CARD = "card"
SURFACE_DETAIL = "detail"
SURFACE_PALETTE = "palette"
SURFACE_HELP = "help"
SURFACE_NAV = "nav"

GROUP_ORDER: tuple[str, ...] = (
    "navigation",
    "library",
    "organize",
    "reading",
    "collections",
    "tools",
    "filters",
)

DEFAULT_GROUP_KEYS: dict[str, str] = {
    "navigation": "command.group.navigation",
    "library": "command.group.library",
    "organize": "command.group.organize",
    "reading": "command.group.reading",
    "collections": "command.group.collections",
    "tools": "command.group.tools",
    "filters": "command.group.filters",
}


@dataclass(frozen=True)
class CommandContext:
    """Target of one command invocation.

    ``item`` is the card or detail row a context command was opened for, and
    stays ``None`` for window-level palette commands.  Keeping it explicit
    means a card context menu never silently acts on a different selection.
    """

    item: object | None = None
    source: str = ""


@dataclass(frozen=True)
class CommandSpec:
    id: str
    title_key: str
    group: str
    action: Callable[[CommandContext], None] | None = None
    shortcut: str = ""
    keywords: tuple[str, ...] = ()
    keyword_keys: tuple[str, ...] = ()
    surfaces: frozenset[str] = field(default_factory=frozenset)
    destructive: bool = False
    enabled: Callable[[CommandContext], bool] | None = None
    disabled_reason: Callable[[CommandContext], str] | None = None
    disabled_reason_key: str = ""
    checked: Callable[[CommandContext], bool] | None = None
    title: Callable[[CommandContext], str] | None = None


@dataclass(frozen=True)
class CommandResolution:
    spec: CommandSpec
    title: str
    enabled: bool
    reason: str
    checked: bool
    shortcut: str


class CommandRegistry:
    """Ordered registry that resolves titles, state and localized search."""

    def __init__(self, tr: Callable[..., str]) -> None:
        self._tr = tr
        self._specs: list[CommandSpec] = []
        self._by_id: dict[str, CommandSpec] = {}

    # ------------------------------------------------------------------ registration
    def register(self, spec: CommandSpec) -> CommandSpec:
        if spec.id in self._by_id:
            raise ValueError(f"Duplicate command id: {spec.id}")
        self._specs.append(spec)
        self._by_id[spec.id] = spec
        return spec

    def extend(self, specs: Iterable[CommandSpec]) -> None:
        for spec in specs:
            self.register(spec)

    def get(self, command_id: str) -> CommandSpec | None:
        return self._by_id.get(command_id)

    def require(self, command_id: str) -> CommandSpec:
        spec = self._by_id.get(command_id)
        if spec is None:
            raise KeyError(command_id)
        return spec

    # ------------------------------------------------------------------ queries
    def specs(
        self,
        surface: str | None = None,
        *,
        include_destructive: bool = True,
    ) -> list[CommandSpec]:
        items = [
            spec
            for spec in self._specs
            if (surface is None or surface in spec.surfaces)
            and (include_destructive or not spec.destructive)
        ]
        order = {group: index for index, group in enumerate(GROUP_ORDER)}
        return sorted(items, key=lambda spec: order.get(spec.group, len(order)))

    def grouped(
        self,
        surface: str | None = None,
        *,
        include_destructive: bool = True,
    ) -> list[tuple[str, list[CommandSpec]]]:
        groups: list[tuple[str, list[CommandSpec]]] = []
        index: dict[str, int] = {}
        for spec in self.specs(surface, include_destructive=include_destructive):
            if spec.group not in index:
                index[spec.group] = len(groups)
                groups.append((spec.group, []))
            groups[index[spec.group]][1].append(spec)
        return groups

    def group_label(self, group: str) -> str:
        return self._tr(DEFAULT_GROUP_KEYS.get(group, f"command.group.{group}"))

    def resolve(
        self, spec: CommandSpec, context: CommandContext | None = None
    ) -> CommandResolution:
        ctx = context or CommandContext()
        title = spec.title(ctx) if spec.title is not None else self._tr(spec.title_key)
        enabled = True
        reason = ""
        if spec.enabled is not None:
            enabled = bool(spec.enabled(ctx))
        if not enabled:
            if spec.disabled_reason is not None:
                reason = spec.disabled_reason(ctx)
            elif spec.disabled_reason_key:
                reason = self._tr(spec.disabled_reason_key)
            else:
                reason = self._tr("command.disabled.unavailable")
            if not reason:
                reason = self._tr("command.disabled.unavailable")
        checked = bool(spec.checked(ctx)) if spec.checked is not None else False
        return CommandResolution(
            spec=spec,
            title=title,
            enabled=enabled,
            reason=reason,
            checked=checked,
            shortcut=spec.shortcut,
        )

    def search(
        self,
        query: str,
        context: CommandContext | None = None,
        *,
        surface: str = SURFACE_PALETTE,
    ) -> list[CommandResolution]:
        """Filter non-destructive commands by localized title and keywords."""
        tokens = [token for token in query.casefold().split() if token]
        results: list[CommandResolution] = []
        for spec in self.specs(surface, include_destructive=False):
            resolution = self.resolve(spec, context)
            parts = [
                resolution.title,
                self._tr(spec.title_key) if spec.title_key else "",
                self.group_label(spec.group),
                spec.id.replace(".", " ").replace("_", " "),
                *spec.keywords,
                *(self._tr(key) for key in spec.keyword_keys),
            ]
            haystack = " ".join(part for part in parts if part).casefold()
            if all(token in haystack for token in tokens):
                results.append(resolution)
        return results
