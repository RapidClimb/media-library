"""Shell-level contracts shared by the main window chrome and feature pages."""

from __future__ import annotations

from .surfaces import (
    ALL_VIEW,
    BOOKMARKS,
    DEFAULT_SURFACE_REGISTRY,
    IMAGES_VIEW,
    MIXED_VIEW,
    UNAVAILABLE_VIEW,
    SurfacePageContract,
    SurfaceRegistry,
    SurfaceSpec,
    build_surface_registry,
)

__all__ = [
    "ALL_VIEW",
    "BOOKMARKS",
    "DEFAULT_SURFACE_REGISTRY",
    "IMAGES_VIEW",
    "MIXED_VIEW",
    "SurfacePageContract",
    "SurfaceRegistry",
    "SurfaceSpec",
    "UNAVAILABLE_VIEW",
    "build_surface_registry",
]
