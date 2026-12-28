"""Shared, non-production test support for B7 and later phases."""

from __future__ import annotations

from .fakes import (
    FakeErrorPresenter,
    FakeExtensionFactory,
    FakeService,
    FakeSurface,
    FakeSurfacePage,
    FakeTheme,
)
from .world import AppContextBuilder, TestWorld

__all__ = [
    "AppContextBuilder",
    "FakeErrorPresenter",
    "FakeExtensionFactory",
    "FakeService",
    "FakeSurface",
    "FakeSurfacePage",
    "FakeTheme",
    "TestWorld",
]
