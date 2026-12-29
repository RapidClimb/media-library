"""U2: public PageDriver drives and observes U1 pilot pages without private fields."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication
from support.page_driver import PageDriver, PageDriverError
from support.world import TestWorld

from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.unavailable_page import UnavailablePage


def _png(color: str) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _world(tmp_path: Path, name: str, *, files: dict[str, bytes] | None = None) -> TestWorld:
    world = TestWorld.create(tmp_path, name=name, files=files, scan=bool(files))
    world.context.translator.set_language("zh_CN")
    return world


def test_unavailable_driver_reads_semantics_and_dispatches_actions(
    qapp: QApplication, tmp_path: Path
) -> None:
    world = _world(tmp_path, "driver-unavailable")
    try:
        page = UnavailablePage(world.context)
        page.show()
        qapp.processEvents()
        driver = PageDriver(page)
        assert driver.surface_id == "unavailable"
        assert driver.title_key == "nav.unavailable"
        assert driver.state_name == "empty"
        assert driver.available_commands == frozenset({"nav.unavailable"})
        assert driver.action_ids() == ("relocate", "roots", "activity")
        assert driver.summary_text().startswith("暂不可用 0 项")
        assert driver.action_text("relocate") == "重新定位…"
        assert driver.action("relocate").enabled is True

        calls: list[str] = []
        driver.connect_signal("relocateRequested", lambda: calls.append("relocate"))
        driver.connect_signal("rootsRequested", lambda: calls.append("roots"))
        driver.connect_signal("activityRequested", lambda: calls.append("activity"))
        assert driver.click("relocate") is True
        assert driver.click("roots") is True
        assert driver.click("activity") is True
        qapp.processEvents()
        assert calls == ["relocate", "roots", "activity"]

        world.context.translator.set_language("en")
        driver.retranslate()
        qapp.processEvents()
        assert driver.action_text("relocate") == "Relocate…"
        assert driver.summary_text().startswith("Unavailable 0")
        driver.dispose()
        page.close()
        page.deleteLater()
        qapp.processEvents()
    finally:
        world.context.translator.set_language("zh_CN")
        world.cleanup()


def test_image_driver_drives_root_collection_and_back(qapp: QApplication, tmp_path: Path) -> None:
    files = {
        "images/solo.png": _png("red"),
        "images/trip/2.png": _png("blue"),
        "images/trip/10.png": _png("green"),
    }
    world = _world(tmp_path, "driver-images", files=files)
    try:
        context = world.context
        items = {item.name: item for item in context.library.list_items("images")}
        album = context.collections.create_collection("Trips")
        context.collections.add_items(album.id, [items["trip"].id])
        page = ImageBrowserWidget(context)
        page.show()
        qapp.processEvents()
        driver = PageDriver(page)
        assert driver.surface_id == "images"
        assert driver.title_key == "image.page.root_title"
        assert driver.heading_visible is False
        assert driver.action_text("back") == "返回上级"

        driver.open_collection(album.id)
        qapp.processEvents()
        assert driver.heading_visible is True
        assert "Trips" in driver.heading_text()
        assert driver.action_ids() == ("back", "compare", "hidden", "add")
        assert driver.action_enabled("compare") is False
        assert driver.click("compare") is False
        assert driver.click("back") is True
        qapp.processEvents()
        assert driver.heading_visible is False

        context.translator.set_language("en")
        driver.retranslate()
        qapp.processEvents()
        assert driver.action_text("back") == "Back"
        driver.apply_theme()
        driver.dispose()
        page.close()
        page.deleteLater()
        qapp.processEvents()
    finally:
        context.translator.set_language("zh_CN")
        world.cleanup()


def test_driver_raises_clear_error_for_unknown_action_or_capability(
    qapp: QApplication, tmp_path: Path
) -> None:
    world = _world(tmp_path, "driver-errors")
    try:
        page = UnavailablePage(world.context)
        driver = PageDriver(page)
        with pytest.raises(PageDriverError, match="unknown_action"):
            driver.click("unknown_action")
        with pytest.raises(PageDriverError, match="open_collection"):
            driver.open_collection(1)
        with pytest.raises(PageDriverError, match="signal"):
            driver.connect_signal("missingSignal", lambda: None)
        page.close()
        page.deleteLater()
        qapp.processEvents()
    finally:
        world.cleanup()


def test_driver_rejects_non_page_objects(qapp: QApplication) -> None:
    del qapp
    with pytest.raises(PageDriverError, match="view_snapshot"):
        PageDriver(object())
