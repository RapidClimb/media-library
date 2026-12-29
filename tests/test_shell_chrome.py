"""U1: immutable ChromeModel and AppShell rendering for pilot pages."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication
from support.page_driver import PageDriver
from support.world import TestWorld

from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.features.shell import AppShell, ChromeAction, ChromeModel
from media_library.ui.unavailable_page import UnavailablePage


def _png(color: str = "red") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _world(tmp_path: Path, name: str, *, files: dict[str, bytes] | None = None) -> TestWorld:
    world = TestWorld.create(tmp_path, name=name, files=files, scan=bool(files))
    world.context.translator.set_language("zh_CN")
    return world


def _translator(world: TestWorld):
    return world.context.translator


def test_chrome_model_is_immutable_and_validates_contract() -> None:
    action = ChromeAction("relocate", label_key="unavailable.action.relocate", role="secondary")
    model = ChromeModel(
        surface_id="unavailable",
        eyebrow_key="nav.organize",
        title_key="nav.unavailable",
        summary="暂不可用 0 项",
        primary_actions=(),
        secondary_actions=(action,),
        state="empty",
        selection=(),
        available_commands=frozenset({"nav.unavailable"}),
        layout="inline",
    )
    assert model.surface_id == "unavailable"
    assert model.secondary_actions == (action,)
    assert model.state == "empty"
    assert model.available_commands == frozenset({"nav.unavailable"})

    with pytest.raises(FrozenInstanceError):
        model.summary = "changed"  # type: ignore[misc]

    with pytest.raises(ValueError):
        ChromeModel(
            surface_id="unavailable",
            primary_actions=(action,),
            secondary_actions=(action,),
        )
    with pytest.raises(ValueError):
        ChromeModel(surface_id="unavailable", state="unknown")
    with pytest.raises(ValueError):
        ChromeModel(surface_id="unavailable", layout="unknown")
    with pytest.raises(ValueError):
        ChromeModel(surface_id="unavailable", selection=("same", "same"))
    with pytest.raises(ValueError):
        ChromeAction("relocate", label_key="", label_text="", command_id="")
    with pytest.raises(ValueError):
        ChromeAction("Bad Id", label_key="nav.unavailable")


def test_app_shell_renders_model_actions_and_forwards_language_and_commands(
    qapp: QApplication, tmp_path: Path
) -> None:
    world = _world(tmp_path, "shell")
    try:
        context = world.context
        shell = AppShell(None, translator=_translator(world))
        triggered: list[str] = []
        commands: list[str] = []
        shell.actionTriggered.connect(triggered.append)
        shell.set_command_dispatcher(commands.append)

        leading = ChromeAction("back", label_key="image.page.back", placement="leading")
        primary = ChromeAction(
            "relocate",
            label_key="unavailable.action.relocate",
            command_id="surface.unavailable.relocate",
            role="secondary",
        )
        secondary = ChromeAction("roots", label_key="unavailable.action.roots", enabled=False)
        model = ChromeModel(
            surface_id="unavailable",
            eyebrow_key="nav.organize",
            title_key="nav.unavailable",
            summary="暂不可用 2 项",
            layout="inline",
            primary_actions=(primary,),
            secondary_actions=(leading, secondary),
            selection=("row-1",),
            available_commands=frozenset({"nav.unavailable"}),
        )
        shell.render_model(model)
        shell.show()
        qapp.processEvents()

        assert shell.model is model
        assert shell.state_id == "unavailable"
        assert shell.layout_kind == "inline"
        assert shell.summary_label.text() == "暂不可用 2 项"
        assert shell.button("relocate").isEnabled() is True
        assert shell.button("roots").isEnabled() is False
        assert shell.button("back").text() == context.translator.tr("image.page.back")
        assert shell.visible_action_ids() == ("back", "relocate", "roots")

        shell.button("relocate").click()
        qapp.processEvents()
        assert triggered == ["relocate"]
        assert commands == ["surface.unavailable.relocate"]

        context.translator.set_language("en")
        qapp.processEvents()
        assert shell.button("back").text() == "Back"
        assert shell.button("relocate").text() == "Relocate…"
        assert shell.summary_label.text() == "暂不可用 2 项"

        stacked = replace(
            model,
            layout="stacked",
            heading="Album / Trip",
            heading_key="",
            heading_visible=True,
            summary_visible=False,
            primary_actions=(),
            secondary_actions=(leading, secondary),
        )
        shell.render_model(stacked)
        qapp.processEvents()
        assert shell.layout_kind == "stacked"
        assert shell.heading_label.text() == "Album / Trip"
        assert shell.summary_label.isHidden() is True
        assert shell.visible_action_ids() == ("back", "roots")
        shell.close()
    finally:
        context.translator.set_language("zh_CN")
        world.cleanup()


def test_unavailable_page_renders_through_app_shell_and_keeps_action_signals(
    qapp: QApplication, tmp_path: Path
) -> None:
    world = _world(tmp_path, "unavailable")
    try:
        page = UnavailablePage(world.context)
        page.show()
        qapp.processEvents()
        try:
            driver = PageDriver(page)
            assert isinstance(page.chrome_shell, AppShell)
            legacy_model = page.view_snapshot()
            assert isinstance(legacy_model, ChromeModel)
            model = driver.snapshot
            assert driver.surface_id == "unavailable"
            assert driver.title_key == "nav.unavailable"
            assert model.title_key == legacy_model.title_key
            assert legacy_model.eyebrow_key == "nav.organize"
            assert legacy_model.layout == "inline"
            assert model.layout == "inline"
            assert driver.state_name == "empty"
            assert driver.available_commands == frozenset({"nav.unavailable"})
            assert driver.action_ids() == ("relocate", "roots", "activity")
            assert driver.summary_text().startswith("暂不可用 0 项")
            assert driver.action_text("relocate") == "重新定位…"

            calls: list[str] = []
            driver.connect_signal("relocateRequested", lambda: calls.append("relocate"))
            driver.connect_signal("rootsRequested", lambda: calls.append("roots"))
            driver.connect_signal("activityRequested", lambda: calls.append("activity"))
            for action_id in ("relocate", "roots", "activity"):
                assert driver.click(action_id) is True
            qapp.processEvents()
            assert calls == ["relocate", "roots", "activity"]
            assert driver.state_name == "empty"

            world.context.translator.set_language("en")
            driver.retranslate()
            qapp.processEvents()
            assert driver.action_text("relocate") == "Relocate…"
            assert driver.surface_id == "unavailable"
            assert driver.summary_text().startswith("Unavailable 0")
            driver.apply_theme()
            driver.dispose()
        finally:
            page.close()
            page.deleteLater()
            qapp.processEvents()
    finally:
        world.context.translator.set_language("zh_CN")
        world.cleanup()


def test_image_page_renders_through_app_shell_lazily_and_maps_actions(
    qapp: QApplication, tmp_path: Path
) -> None:
    files = {
        "images/solo.png": _png("red"),
        "images/trip/2.png": _png("blue"),
        "images/trip/10.png": _png("green"),
    }
    world = _world(tmp_path, "images", files=files)
    try:
        context = world.context
        items = {item.name: item for item in context.library.list_items("images")}
        album = context.collections.create_collection("Trips")
        context.collections.add_items(album.id, [items["trip"].id])
        page = ImageBrowserWidget(context)
        page.show()
        qapp.processEvents()
        try:
            driver = PageDriver(page)
            assert isinstance(page.chrome_shell, AppShell)
            legacy_root = page.view_snapshot()
            assert isinstance(legacy_root, ChromeModel)
            root_model = driver.snapshot
            assert driver.surface_id == "images"
            assert driver.title_key == "image.page.root_title"
            assert root_model.title_key == legacy_root.title_key
            assert legacy_root.layout == "stacked"
            assert root_model.layout == "stacked"
            assert driver.heading_visible is False
            assert driver.heading_text() == "全部图片"
            assert driver.shell_visible() is False
            assert driver.action_text("back") == "返回上级"

            driver.open_collection(album.id)
            qapp.processEvents()
            album_model = driver.snapshot
            assert driver.surface_id == "images"
            assert isinstance(page.view_snapshot(), ChromeModel)
            assert driver.heading_visible is True
            assert "全部图片" in driver.heading_text()
            assert "Trips" in driver.heading_text()
            assert driver.shell_visible() is True
            assert driver.action_ids() == ("back", "compare", "hidden", "add")
            assert album_model.action("back").visible is True
            assert driver.action_text("back") == "返回上级"
            assert driver.action_enabled("compare") is False
            assert driver.summary_visible is True

            assert driver.click("back") is True
            qapp.processEvents()
            assert page.current_album is None
            assert driver.heading_visible is False
            assert driver.action("back").visible is False

            context.translator.set_language("en")
            driver.retranslate()
            qapp.processEvents()
            assert driver.action_text("back") == "Back"
            assert driver.heading_visible is False
            driver.apply_theme()
            driver.dispose()
        finally:
            page.close()
            page.deleteLater()
            qapp.processEvents()
    finally:
        context.translator.set_language("zh_CN")
        world.cleanup()


def test_pilot_pages_accept_injected_shell_variant_without_private_window_state(
    qapp: QApplication, tmp_path: Path
) -> None:
    class StackedShell(AppShell):
        def render_model(self, model: ChromeModel) -> None:
            super().render_model(replace(model, layout="stacked"))

    world = _world(tmp_path, "injected")
    try:
        context = world.context

        def factory(parent, translator):
            return StackedShell(parent, translator=translator)

        page = UnavailablePage(context, chrome_shell_factory=factory)
        page.show()
        qapp.processEvents()
        try:
            driver = PageDriver(page)
            assert isinstance(page.chrome_shell, StackedShell)
            assert page.chrome_shell.layout_kind == "stacked"
            assert driver.action_ids() == ("relocate", "roots", "activity")
            signals: list[str] = []
            driver.connect_signal("activityRequested", lambda: signals.append("activity"))
            assert driver.click("activity") is True
            qapp.processEvents()
            assert signals == ["activity"]
            assert page.chrome_shell.parent() is page
        finally:
            page.close()
            page.deleteLater()
            qapp.processEvents()
    finally:
        world.cleanup()
