"""B7: test-only fake extension and service factories.

Nothing in this module is imported by production code.  Surface/Theme/Error
presenter stand-ins are local test doubles; E2/U1/U3 production contracts are
verified separately in their own modules, and fakes never mutate production
registries or globals.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from media_library.categories import (
    ACTION_INDEX,
    DEFAULT_CATEGORY_REGISTRY,
    CategoryRegistry,
    CategorySpec,
)
from media_library.errors import AppError, ErrorInfo, format_error_for_user
from media_library.ui.command_registry import SURFACE_PALETTE, CommandSpec
from media_library.ui.endfield import endfield_tokens


class FakeSurfacePage:
    """Tiny page lifecycle double used only in tests."""

    def __init__(self, surface_id: str) -> None:
        self.surface_id = surface_id
        self.lifecycle: list[str] = []
        self.disposed = False

    def activate(self) -> None:
        self.lifecycle.append("activate")

    def deactivate(self) -> None:
        self.lifecycle.append("deactivate")

    def dispose(self) -> None:
        self.disposed = True
        self.lifecycle.append("dispose")


@dataclass(frozen=True, slots=True)
class FakeSurface:
    """Test-only surface descriptor until E2 provides the real SurfaceSpec."""

    surface_id: str
    title_key: str
    page_factory: Callable[[], FakeSurfacePage]

    def create_page(self) -> FakeSurfacePage:
        return self.page_factory()


@dataclass(frozen=True, slots=True)
class FakeTheme:
    """Lightweight immutable test-only token table; production themes use ThemeSpec (U3)."""

    name: str
    tokens: Mapping[str, str]

    def token(self, key: str, default: str = "#161616") -> str:
        return self.tokens.get(key, default)


class FakeErrorPresenter:
    """Test-only presenter wrapper around the B5 error formatting helper."""

    def __init__(self) -> None:
        self.presented: list[dict[str, str]] = []

    def present(
        self,
        error: BaseException | ErrorInfo | str | None,
        *,
        title: str = "",
    ) -> str:
        def translate(key: str, **params: object) -> str:
            detail = str(params.get("detail", ""))
            return f"{key}: {detail}" if detail else key

        message = format_error_for_user(error, translate)
        self.presented.append({"title": title, "message": message})
        return message


class FakeService:
    """Call-recording service stand-in with scripted responses/exceptions."""

    def __init__(self, name: str = "fake") -> None:
        self.name = name
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []
        self._responses: dict[str, object] = {}

    def set_response(self, method: str, value: object) -> FakeService:
        self._responses[method] = value
        return self

    def call(self, method: str, *args: object, **kwargs: object) -> object:
        self.calls.append((method, args, kwargs))
        value = self._responses.get(method)
        if isinstance(value, BaseException):
            raise value
        return value


class FakeExtensionFactory:
    """Constructs isolated fake categories, surfaces, commands, themes and errors."""

    def category(
        self,
        category_id: str = "test_studio",
        *,
        folder_name: str = "测试分类",
        extensions: tuple[str, ...] = ("tst",),
        action: str = ACTION_INDEX,
        tracked: bool = True,
        order: int = 90,
        nav_group: str = "browse",
        supports_roots: bool = True,
        movable: bool = True,
    ) -> CategorySpec:
        return CategorySpec(
            id=category_id,
            order=order,
            folder_name=folder_name,
            extensions=frozenset(extensions),
            action=action,
            tracked=tracked,
            label_key=f"test.nav.{category_id}",
            cover_key=f"test.cover.{category_id}",
            nav_group=nav_group,
            supports_roots=supports_roots,
            movable=movable,
        )

    def registry_with_category(
        self,
        registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY,
        *,
        category: CategorySpec | None = None,
        **kwargs: Any,
    ) -> CategoryRegistry:
        return registry.with_spec(category if category is not None else self.category(**kwargs))

    def surface(
        self,
        surface_id: str = "test.page",
        *,
        title_key: str | None = None,
    ) -> FakeSurface:
        key = title_key or f"test.surface.{surface_id}"
        return FakeSurface(
            surface_id=surface_id,
            title_key=key,
            page_factory=lambda: FakeSurfacePage(surface_id),
        )

    def command(
        self,
        command_id: str = "test.echo",
        *,
        title_key: str = "action.test",
        group: str = "test",
        action: Callable[[Any], None] | None = None,
        surfaces: frozenset[str] = frozenset({SURFACE_PALETTE}),
        **kwargs: Any,
    ) -> CommandSpec:
        return CommandSpec(
            id=command_id,
            title_key=title_key,
            group=group,
            action=action,
            surfaces=surfaces,
            **kwargs,
        )

    def theme(
        self,
        name: str = "test_dark",
        *,
        base: str = "dark",
        overrides: Mapping[str, str] | None = None,
    ) -> FakeTheme:
        tokens = dict(endfield_tokens(base))
        tokens.update({"signal": "#123456"})
        if overrides:
            tokens.update(overrides)
        return FakeTheme(name=name, tokens=MappingProxyType(tokens))

    def error(
        self,
        *,
        code: str = "io_error",
        detail: str = "token=fake-secret",
        retryable: bool = True,
    ) -> AppError:
        return AppError(code, detail=detail, retryable=retryable)

    def error_presenter(self) -> FakeErrorPresenter:
        return FakeErrorPresenter()

    def service(self, name: str = "fake") -> FakeService:
        return FakeService(name)
