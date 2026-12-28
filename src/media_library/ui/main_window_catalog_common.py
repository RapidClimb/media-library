"""Constants shared by the catalog mixins."""

from __future__ import annotations

from .features.shell.surfaces import DEFAULT_SURFACE_REGISTRY

COMPACT_VIEW_CATEGORIES: tuple[str, ...] = tuple(
    surface.key for surface in DEFAULT_SURFACE_REGISTRY.all() if surface.compact_view
)
