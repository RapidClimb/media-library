"""Surface contract and registry for MainWindow navigation pages (E2).

A surface is one top-level workspace the main window can show.  :class:`SurfaceSpec`
is the immutable single description of that surface: title key, navigation group
and order, optional lazy page factory, command surfaces and small presentation
flags.  :class:`SurfaceRegistry` keeps keys unique and derives the ordered
navigation groups; MainWindow builds sidebar buttons, navigation commands and
shortcuts, and page creation from it.

Catalog surfaces (all, folder categories, bookmarks, inbox) use the shared
catalog stack and therefore have no page factory.  Page surfaces (images, mixed,
unavailable and any future registered page) are created lazily by their factory
and receive optional lifecycle hooks when the page implements them:
``refresh(query)``, ``retranslate()``, ``apply_theme()``, ``view_state()`` /
``view_snapshot()`` and ``dispose()``.  New page surfaces implement
``view_state()`` returning a U8 ``ViewState``; legacy pages are adapted through
``view_state_for_page`` / ``legacy_page_view_state``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from ....categories import DEFAULT_CATEGORY_REGISTRY, CategoryRegistry
from ....inbox import INBOX_CATEGORY
from ...command_registry import SURFACE_HELP, SURFACE_NAV, SURFACE_PALETTE

ALL_VIEW = "all"
BOOKMARKS = "bookmarks"
IMAGES_VIEW = "images"
MIXED_VIEW = "mixed"
UNAVAILABLE_VIEW = "unavailable"

NAV_GROUP_ORDER: tuple[str, ...] = ("browse", "organize")
CATALOG_SOURCES: frozenset[str] = frozenset({"library", "bookmarks", "inbox"})
DEFAULT_COMMAND_SURFACES: frozenset[str] = frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP})
_SURFACE_KEY_PATTERN = re.compile(r"[a-z][a-z0-9_]*")

SurfaceFactory = Callable[[Any, Any], Any]
SurfaceResultsText = Callable[[Callable[..., str], Any], str]


@runtime_checkable
class SurfacePageContract(Protocol):
    """Optional page lifecycle hooks; only implemented methods are called."""

    def refresh(self, query: str = "") -> object: ...

    def retranslate(self) -> None: ...

    def apply_theme(self) -> None: ...

    def view_snapshot(self) -> object: ...

    def view_state(self) -> object: ...

    def dispose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class SurfaceSpec:
    """Immutable description of one main-window surface."""

    key: str
    title_key: str
    group: str | None = None
    order: int = 0
    factory: SurfaceFactory | None = None
    shortcut: str = ""
    lazy: bool = True
    command_surfaces: frozenset[str] = DEFAULT_COMMAND_SURFACES
    tooltip_key: str = ""
    signals: tuple[tuple[str, str], ...] = ()
    results_text: SurfaceResultsText | None = None
    library_view: bool = False
    filter_view: bool = True
    compact_view: bool = False
    full_width: bool = False
    search_enabled: bool = True
    transient: bool = False
    bookmark_view: bool = False
    catalog_source: str = "library"
    on_activate: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or _SURFACE_KEY_PATTERN.fullmatch(self.key) is None:
            raise ValueError(f"Invalid surface key: {self.key!r}")
        if not isinstance(self.title_key, str) or not self.title_key.strip():
            raise ValueError("Surface title_key must be a non-empty string.")
        if self.group is not None and self.group not in NAV_GROUP_ORDER:
            raise ValueError(f"Unknown surface group: {self.group!r}")
        if isinstance(self.order, bool) or not isinstance(self.order, int) or self.order < 0:
            raise ValueError("Surface order must be a non-negative integer.")
        if self.factory is not None and not callable(self.factory):
            raise TypeError("Surface factory must be callable or None.")
        if not isinstance(self.lazy, bool):
            raise TypeError("Surface lazy must be a boolean.")
        if not isinstance(self.shortcut, str):
            raise TypeError("Surface shortcut must be a string.")
        if not isinstance(self.command_surfaces, frozenset):
            if isinstance(self.command_surfaces, str):
                raise TypeError("Surface command_surfaces must be a set of names, not a string.")
            object.__setattr__(self, "command_surfaces", frozenset(self.command_surfaces))
        if self.catalog_source not in CATALOG_SOURCES:
            raise ValueError(f"Unknown surface catalog_source: {self.catalog_source!r}")
        if self.factory is not None and self.catalog_source != "library":
            raise ValueError("Page surfaces cannot declare catalog_source.")
        if not isinstance(self.signals, tuple) or any(
            not isinstance(pair, tuple)
            or len(pair) != 2
            or not all(isinstance(part, str) and part for part in pair)
            for pair in self.signals
        ):
            raise TypeError("Surface signals must be a tuple of (signal, handler) name pairs.")

    @property
    def is_catalog_surface(self) -> bool:
        """Catalog surfaces use the shared catalog stack instead of a page factory."""
        return self.factory is None


class SurfaceRegistry:
    """Immutable ordered registry of unique surfaces."""

    __slots__ = ("_by_key", "_specs")

    def __init__(self, specs: Iterable[SurfaceSpec] = ()) -> None:
        raw_specs = tuple(specs)
        if any(not isinstance(spec, SurfaceSpec) for spec in raw_specs):
            raise TypeError("SurfaceRegistry accepts only SurfaceSpec objects.")
        seen: set[str] = set()
        for spec in raw_specs:
            if spec.key in seen:
                raise ValueError(f"Surface already registered: {spec.key}")
            seen.add(spec.key)
        self._specs = raw_specs
        self._by_key = MappingProxyType({spec.key: spec for spec in raw_specs})

    def __iter__(self) -> Iterator[SurfaceSpec]:
        return iter(self._specs)

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self._by_key

    def all(self) -> tuple[SurfaceSpec, ...]:
        return self._specs

    def get(self, key: object) -> SurfaceSpec | None:
        if not isinstance(key, str):
            return None
        return self._by_key.get(key)

    def require(self, key: str) -> SurfaceSpec:
        spec = self.get(key)
        if spec is None:
            raise KeyError(key)
        return spec

    def with_surface(self, spec: SurfaceSpec) -> SurfaceRegistry:
        """Return a new registry with one extra surface; never mutates self."""
        if not isinstance(spec, SurfaceSpec):
            raise TypeError("SurfaceRegistry.with_surface accepts only SurfaceSpec.")
        return SurfaceRegistry((*self._specs, spec))

    def with_specs(self, specs: Iterable[SurfaceSpec]) -> SurfaceRegistry:
        """Return a new registry with extra surfaces for isolated tests or tooling."""
        return SurfaceRegistry((*self._specs, *tuple(specs)))

    def nav_groups(self) -> tuple[tuple[str, tuple[SurfaceSpec, ...]], ...]:
        groups: list[tuple[str, tuple[SurfaceSpec, ...]]] = []
        for group in NAV_GROUP_ORDER:
            members = tuple(
                sorted(
                    (spec for spec in self._specs if spec.group == group),
                    key=lambda spec: spec.order,
                )
            )
            groups.append((group, members))
        return tuple(groups)

    def nav_surfaces(self) -> tuple[SurfaceSpec, ...]:
        return tuple(spec for _group, members in self.nav_groups() for spec in members)

    def nav_entries(self) -> tuple[str, ...]:
        return tuple(spec.key for spec in self.nav_surfaces())

    def command_surfaces(self) -> tuple[SurfaceSpec, ...]:
        """Surfaces in command registration order: rail entries, then hidden ones."""
        hidden = tuple(spec for spec in self._specs if spec.group is None)
        return (*self.nav_surfaces(), *hidden)


def _create_images_page(context: Any, parent: Any) -> Any:
    from ..images.image_page import ImageBrowserWidget

    return ImageBrowserWidget(context, parent, defer_load=True)


def _create_collections_workspace(context: Any, parent: Any) -> Any:
    from ...collections_workspace import CollectionsWorkspacePage

    return CollectionsWorkspacePage(context, parent)


def _create_unavailable_page(context: Any, parent: Any) -> Any:
    from ...unavailable_page import UnavailablePage

    return UnavailablePage(context, parent)


def _images_results_text(t: Callable[..., str], page: Any) -> str:
    return t("library.results.total", count=page.card_count)


def _mixed_results_text(t: Callable[..., str], page: Any) -> str:
    if page.current_tab == "virtual":
        return t("collections.results.total", count=page.result_count)
    return t("library.results.total", count=page.result_count)


def _unavailable_results_text(t: Callable[..., str], page: Any) -> str:
    return t("unavailable.results", count=len(page.snapshot.entries))


_IMAGE_SIGNALS: tuple[tuple[str, str], ...] = (
    ("changed", "_refresh_catalog_stats"),
    ("detailItemChanged", "_on_image_detail_item"),
)
_MIXED_SIGNALS: tuple[tuple[str, str], ...] = (
    ("openLibraryItem", "_open_item_action"),
    ("launchGameRequested", "_launch_game_item"),
    ("scanRequested", "_start_mixed_scan"),
    ("receiptRecorded", "_show_receipt"),
    ("contentChanged", "_update_workspace_chrome"),
    ("tabChanged", "_update_workspace_chrome"),
)
_UNAVAILABLE_SIGNALS: tuple[tuple[str, str], ...] = (
    ("relocateRequested", "_on_unavailable_relocate_requested"),
    ("rootsRequested", "_open_roots_dialog"),
    ("activityRequested", "_open_activity_panel"),
)


def _builtin_title_key(key: str, registry: CategoryRegistry) -> str:
    if key == MIXED_VIEW:
        return "nav.collections"
    return registry.category_label_key(key)


def build_surface_registry(
    category_registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY,
) -> SurfaceRegistry:
    """Build the production surface set for a category registry."""
    specs: list[SurfaceSpec] = []
    browse_categories = category_registry.nav_categories("browse")
    organize_categories = category_registry.nav_categories("organize")

    specs.append(
        SurfaceSpec(
            key=ALL_VIEW,
            title_key=_builtin_title_key(ALL_VIEW, category_registry),
            group="browse",
            order=0,
            library_view=True,
            filter_view=True,
            compact_view=True,
            catalog_source="library",
        )
    )
    for order, category in enumerate(browse_categories, start=1):
        category_spec = category_registry.spec(category)
        is_images = category == IMAGES_VIEW
        specs.append(
            SurfaceSpec(
                key=category,
                title_key=category_spec.label_key,
                group="browse",
                order=order,
                factory=_create_images_page if is_images else None,
                signals=_IMAGE_SIGNALS if is_images else (),
                results_text=_images_results_text if is_images else None,
                library_view=True,
                filter_view=True,
                compact_view=not is_images,
                catalog_source="library",
            )
        )
    specs.append(
        SurfaceSpec(
            key=BOOKMARKS,
            title_key=_builtin_title_key(BOOKMARKS, category_registry),
            group="browse",
            order=len(browse_categories) + 1,
            library_view=False,
            filter_view=True,
            compact_view=True,
            catalog_source="bookmarks",
            bookmark_view=True,
        )
    )
    specs.append(
        SurfaceSpec(
            key=MIXED_VIEW,
            title_key=_builtin_title_key(MIXED_VIEW, category_registry),
            group="organize",
            order=0,
            factory=_create_collections_workspace,
            signals=_MIXED_SIGNALS,
            results_text=_mixed_results_text,
            tooltip_key="nav.collections_tooltip",
            library_view=False,
            filter_view=False,
            compact_view=False,
            full_width=True,
            on_activate="_start_mixed_scan",
        )
    )
    specs.append(
        SurfaceSpec(
            key=INBOX_CATEGORY,
            title_key=_builtin_title_key(INBOX_CATEGORY, category_registry),
            group="organize",
            order=1,
            library_view=False,
            filter_view=False,
            compact_view=False,
            catalog_source="inbox",
        )
    )
    for order, category in enumerate(organize_categories, start=2):
        category_spec = category_registry.spec(category)
        specs.append(
            SurfaceSpec(
                key=category,
                title_key=category_spec.label_key,
                group="organize",
                order=order,
                library_view=True,
                filter_view=True,
                compact_view=True,
                catalog_source="library",
            )
        )
    specs.append(
        SurfaceSpec(
            key=UNAVAILABLE_VIEW,
            title_key=_builtin_title_key(UNAVAILABLE_VIEW, category_registry),
            group=None,
            order=0,
            factory=_create_unavailable_page,
            command_surfaces=frozenset({SURFACE_PALETTE}),
            signals=_UNAVAILABLE_SIGNALS,
            results_text=_unavailable_results_text,
            library_view=False,
            filter_view=False,
            compact_view=False,
            full_width=True,
            search_enabled=False,
            transient=True,
        )
    )
    return SurfaceRegistry(specs)


DEFAULT_SURFACE_REGISTRY: SurfaceRegistry = build_surface_registry()
