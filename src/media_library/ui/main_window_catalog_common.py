"""Constants shared by the catalog mixins."""

from __future__ import annotations

from .main_window_chrome import ALL_VIEW, BOOKMARKS

COMPACT_VIEW_CATEGORIES: tuple[str, ...] = (
    ALL_VIEW,
    "games",
    "anime",
    "videos",
    "voice",
    BOOKMARKS,
)
