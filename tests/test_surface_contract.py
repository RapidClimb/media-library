"""E2: SurfaceSpec/SurfaceRegistry contract and MainWindow lifecycle integration."""

from __future__ import annotations

import json
import logging
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QLineEdit, QWidget
from support import TestWorld

from media_library.categories import DEFAULT_CATEGORY_REGISTRY
from media_library.ui.command_registry import (
    SURFACE_HELP,
    SURFACE_NAV,
    SURFACE_PALETTE,
    CommandContext,
)
from media_library.ui.features.shell.surfaces import (
    DEFAULT_SURFACE_REGISTRY,
    SurfaceRegistry,
    SurfaceSpec,
    build_surface_registry,
)
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_chrome import (
    NAV_BROWSE,
    NAV_GROUPS,
    NAV_LABEL_KEYS,
    NAV_ORGANIZE,
    build_nav_groups,
    nav_label_key,
)

EXPECTED_NAV = (
    "all",
    "games",
    "anime",
    "videos",
    "images",
    "voice",
    "bookmarks",
    "mixed",
    "inbox",
)


class RecordingSurfacePage(QWidget):
    """Minimal page implementing all optional Surface page hooks."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.calls: list[tuple[str, str]] = []
        self.result_count = 3

    def refresh(self, query: str = "") -> int:
        self.calls.append(("refresh", query))
        return self.result_count

    def retranslate(self) -> None:
        self.calls.append(("retranslate", ""))

    def apply_theme(self) -> None:
        self.calls.append(("apply_theme", ""))

    def dispose(self) -> None:
        self.calls.append(("dispose", ""))


def test_default_surface_registry_describes_navigation_commands_and_locales() -> None:
    registry = DEFAULT_SURFACE_REGISTRY
    assert registry.nav_entries() == EXPECTED_NAV
    assert tuple(surface.key for surface in registry.nav_surfaces()) == EXPECTED_NAV
    groups = registry.nav_groups()
    assert [group for group, _members in groups] == ["browse", "organize"]
    assert tuple(member.key for member in groups[0][1]) == EXPECTED_NAV[:7]
    assert tuple(member.key for member in groups[1][1]) == EXPECTED_NAV[7:]
    assert NAV_GROUPS == tuple((group, tuple(s.key for s in members)) for group, members in groups)
    assert NAV_BROWSE == EXPECTED_NAV[:7]
    assert NAV_ORGANIZE == EXPECTED_NAV[7:]
    assert build_nav_groups() == NAV_GROUPS
    assert build_nav_groups(DEFAULT_CATEGORY_REGISTRY) == NAV_GROUPS
    assert build_surface_registry(DEFAULT_CATEGORY_REGISTRY).nav_entries() == EXPECTED_NAV

    assert registry.require("all").is_catalog_surface
    assert registry.require("all").factory is None
    for key in ("images", "mixed", "unavailable"):
        surface = registry.require(key)
        assert callable(surface.factory)
        assert not surface.is_catalog_surface
    unavailable = registry.require("unavailable")
    assert unavailable.group is None
    assert unavailable.command_surfaces == frozenset({SURFACE_PALETTE})
    assert unavailable.transient is True
    assert unavailable.search_enabled is False
    assert registry.require("mixed").full_width is True
    assert registry.require("mixed").tooltip_key == "nav.collections_tooltip"
    assert nav_label_key("mixed") == registry.require("mixed").title_key == "nav.collections"
    assert nav_label_key("unavailable") == "nav.unavailable"
    assert NAV_LABEL_KEYS == {"mixed": "nav.collections", "unavailable": "nav.unavailable"}

    locale_dir = Path(__file__).resolve().parents[1] / "src" / "media_library" / "locales"
    locale_keys = {
        path.name: set(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(locale_dir.glob("*.json"))
    }
    assert set(locale_keys) == {"en.json", "ja.json", "zh_CN.json"}
    for surface in registry.all():
        for keys in locale_keys.values():
            assert surface.title_key in keys, (surface.key, surface.title_key)
            if surface.tooltip_key:
                assert surface.tooltip_key in keys


def test_surface_spec_validation_and_registry_immutability() -> None:
    spec = SurfaceSpec(key="demo_surface", title_key="nav.all", group="organize", order=5)
    with pytest.raises(FrozenInstanceError):
        spec.key = "other"  # type: ignore[misc]
    with pytest.raises(ValueError):
        SurfaceSpec(key="Bad Key", title_key="nav.all")
    with pytest.raises(ValueError):
        SurfaceSpec(key="demo", title_key="")
    with pytest.raises(ValueError):
        SurfaceSpec(key="demo", title_key="nav.all", group="sidebar")
    with pytest.raises(ValueError):
        SurfaceSpec(key="demo", title_key="nav.all", catalog_source="nope")
    with pytest.raises(TypeError):
        SurfaceSpec(key="demo", title_key="nav.all", factory="not callable")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SurfaceRegistry((spec, SurfaceSpec(key="demo_surface", title_key="nav.all")))
    with pytest.raises(KeyError):
        DEFAULT_SURFACE_REGISTRY.require("missing_surface")
    assert DEFAULT_SURFACE_REGISTRY.get("missing_surface") is None
    assert DEFAULT_SURFACE_REGISTRY.get(object()) is None

    extended = DEFAULT_SURFACE_REGISTRY.with_surface(spec)
    assert extended is not DEFAULT_SURFACE_REGISTRY
    assert extended.require("demo_surface") is spec
    assert DEFAULT_SURFACE_REGISTRY.get("demo_surface") is None
    assert extended.nav_entries() == (*EXPECTED_NAV, "demo_surface")
    assert DEFAULT_SURFACE_REGISTRY.nav_entries() == EXPECTED_NAV


def test_fake_surface_gets_nav_command_lazy_lifecycle(qapp, tmp_path: Path) -> None:
    created: list[RecordingSurfacePage] = []
    eager_created: list[RecordingSurfacePage] = []

    def fake_factory(context: object, parent: QWidget) -> RecordingSurfacePage:
        del context
        page = RecordingSurfacePage(parent)
        created.append(page)
        return page

    def eager_factory(context: object, parent: QWidget) -> RecordingSurfacePage:
        del context
        page = RecordingSurfacePage(parent)
        eager_created.append(page)
        return page

    fake = SurfaceSpec(
        key="fake_surface",
        title_key="nav.inbox",
        group="organize",
        order=50,
        factory=fake_factory,
        shortcut="Ctrl+Shift+9",
    )
    eager = SurfaceSpec(
        key="fake_eager",
        title_key="nav.bookmarks",
        group="organize",
        order=60,
        factory=eager_factory,
        lazy=False,
    )
    registry = DEFAULT_SURFACE_REGISTRY.with_specs((fake, eager))
    world = TestWorld.create(tmp_path, name="surface-contract")
    window: MainWindow | None = None
    closed = False
    try:
        window = MainWindow(world.context, surface_registry=registry)
        translator = world.context.translator
        assert window.surface_registry is registry
        assert window.current_category == "all"
        # Lazy surfaces are not created until activated; eager surfaces are created at startup.
        assert created == []
        assert window.surface_page("fake_surface") is None
        assert len(eager_created) == 1
        assert window.surface_page("fake_eager") is eager_created[0]

        button = window.navigation_button("fake_surface")
        assert button is not None
        assert window.navigation_button("missing_surface") is None
        assert "fake_surface" in registry.nav_entries()

        command = window.commands.require("nav.fake_surface")
        assert command.title_key == "nav.inbox"
        assert command.shortcut == "Ctrl+Shift+9"
        assert command.surfaces == fake.command_surfaces
        assert command.surfaces >= frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP})
        unavailable_command = window.commands.require("nav.unavailable")
        assert unavailable_command.shortcut == ""
        assert unavailable_command.surfaces == frozenset({SURFACE_PALETTE})

        assert callable(command.action)
        command.action(CommandContext(source=SURFACE_PALETTE))
        qapp.processEvents()
        assert window.current_category == "fake_surface"
        assert len(created) == 1
        page = created[0]
        assert window.surface_page("fake_surface") is page
        assert button.isChecked() is True
        assert button.accessibleName() == translator.tr("nav.inbox")
        assert ("refresh", "") in page.calls
        title = window.findChild(QLabel, "pageTitle")
        assert title is not None
        assert title.text() == translator.tr("nav.inbox")
        results = window.findChild(QLabel, "resultsLabel")
        assert results is not None
        assert results.text() == translator.tr("library.results.total", count=3)

        search = window.findChild(QLineEdit, "searchInput")
        assert search is not None
        search.setText("needle")
        qapp.processEvents()
        assert ("refresh", "needle") in page.calls

        assert window.activate_surface("all") is True
        assert window.current_category == "all"
        assert len(created) == 1
        assert window.surface_page("fake_surface") is page

        button.click()
        qapp.processEvents()
        assert window.current_category == "fake_surface"
        assert len(created) == 1
        assert page.calls.count(("refresh", "needle")) >= 2

        assert window.set_language("en") is True
        qapp.processEvents()
        assert ("retranslate", "") in page.calls
        assert ("retranslate", "") in eager_created[0].calls
        assert button.accessibleName() == translator.tr("nav.inbox")
        assert title.text() == translator.tr("nav.inbox")

        assert window.set_theme("dark") is True
        qapp.processEvents()
        assert ("apply_theme", "") in page.calls
        assert ("apply_theme", "") in eager_created[0].calls

        assert window.activate_surface("missing_surface") is False

        window.close()
        closed = True
        qapp.processEvents()
        assert ("dispose", "") in page.calls
        assert ("dispose", "") in eager_created[0].calls
    finally:
        if window is not None:
            if not closed:
                window.close()
            window.deleteLater()
            qapp.processEvents()
        world.cleanup()


def test_surface_factory_and_hook_failures_are_logged(qapp, tmp_path: Path) -> None:
    def failing_factory(context: object, parent: QWidget) -> QWidget:
        del context, parent
        raise RuntimeError("intentional factory failure")

    class FailingPage(QWidget):
        def refresh(self, query: str = "") -> int:
            del query
            raise RuntimeError("intentional refresh failure")

    records: list[logging.LogRecord] = []

    class RecordHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("media_library.ui.main_window")
    handler = RecordHandler()
    logger.addHandler(handler)

    broken = SurfaceSpec(
        key="broken_surface",
        title_key="nav.all",
        group="organize",
        order=70,
        factory=failing_factory,
        shortcut="Ctrl+Shift+8",
    )
    flaky = SurfaceSpec(
        key="flaky_surface",
        title_key="nav.all",
        group="organize",
        order=71,
        factory=lambda context, parent: FailingPage(parent),
    )
    registry = DEFAULT_SURFACE_REGISTRY.with_specs((broken, flaky))
    world = TestWorld.create(tmp_path, name="surface-failures")
    window: MainWindow | None = None
    try:
        window = MainWindow(world.context, surface_registry=registry)
        assert window.activate_surface("broken_surface") is True
        assert window.current_category == "broken_surface"
        assert window.surface_page("broken_surface") is None
        assert any("Could not create surface page" in record.getMessage() for record in records)
        assert window.activate_surface("flaky_surface") is True
        assert window.surface_page("flaky_surface") is not None
        assert any("hook refresh failed" in record.getMessage() for record in records)
        assert window.activate_surface("all") is True
        assert window.current_category == "all"
    finally:
        logger.removeHandler(handler)
        if window is not None:
            window.close()
            window.deleteLater()
            qapp.processEvents()
        world.cleanup()


def test_builtin_page_surfaces_resolve_lazily_through_registry(qapp, tmp_path: Path) -> None:
    world = TestWorld.create(tmp_path, name="surface-builtins")
    window: MainWindow | None = None
    try:
        window = MainWindow(world.context)
        assert window.surface_registry is DEFAULT_SURFACE_REGISTRY
        assert window.surface_page("images") is None
        assert window.surface_page("mixed") is None
        assert window.surface_page("unavailable") is None
        assert window.commands.require("nav.images").shortcut == "Ctrl+5"
        assert window.commands.require("nav.mixed").shortcut == "Ctrl+8"
        assert window.commands.require("nav.inbox").shortcut == "Ctrl+9"
        assert window.navigation_button("unavailable") is None

        assert window.activate_surface("unavailable") is True
        assert window.current_category == "unavailable"
        assert window.surface_page("unavailable") is not None
    finally:
        if window is not None:
            window.close()
            window.deleteLater()
            qapp.processEvents()
        world.cleanup()
