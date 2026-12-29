"""Shell-level contracts shared by the main window chrome and feature pages."""

from __future__ import annotations

from .app_shell import AppShell
from .chrome_model import ChromeAction, ChromeModel, chrome_args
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
from .view_state import (
    CommandSnapshot,
    QueryState,
    ViewState,
    command_snapshots,
    legacy_page_view_state,
    snapshot_from_resolution,
    view_state_for_page,
    view_state_from_chrome,
)

__all__ = [
    "ALL_VIEW",
    "AppShell",
    "BOOKMARKS",
    "ChromeAction",
    "ChromeModel",
    "CommandSnapshot",
    "DEFAULT_SURFACE_REGISTRY",
    "IMAGES_VIEW",
    "MIXED_VIEW",
    "QueryState",
    "SurfacePageContract",
    "SurfaceRegistry",
    "SurfaceSpec",
    "UNAVAILABLE_VIEW",
    "ViewState",
    "build_surface_registry",
    "chrome_args",
    "command_snapshots",
    "legacy_page_view_state",
    "snapshot_from_resolution",
    "view_state_for_page",
    "view_state_from_chrome",
]
