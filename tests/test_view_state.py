"""U8: stable ViewState / CommandSnapshot / QueryState contract tests."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication
from support.page_driver import PageDriver, PageDriverError
from support.world import TestWorld

from media_library import ui_state
from media_library.ui.command_registry import (
    SURFACE_FILTERS,
    CommandRegistry,
    CommandSpec,
)
from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.features.shell import (
    ChromeAction,
    ChromeModel,
    CommandSnapshot,
    QueryState,
    ViewState,
    command_snapshots,
    legacy_page_view_state,
    view_state_for_page,
    view_state_from_chrome,
)
from media_library.ui.reader_dialog import ReaderDialog
from media_library.ui.unavailable_page import UnavailablePage


def _png(color: str) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _world(tmp_path: Path, name: str, *, files: dict[str, bytes] | None = None) -> TestWorld:
    world = TestWorld.create(tmp_path, name=name, files=files, scan=bool(files))
    world.context.translator.set_language("zh_CN")
    return world


def test_view_state_serialization_roundtrip_and_immutability() -> None:
    state = ViewState(
        surface_id="images",
        title="图片",
        title_key="nav.images",
        eyebrow="浏览",
        eyebrow_key="nav.browse",
        stats=(("summary", "共 3 项"),),
        state="loading",
        selection=("collection:1/trip", "images/trip/2.png"),
        commands=(
            CommandSnapshot(
                command_id="image.compare",
                title="对比所选…",
                title_key="compare.action",
                enabled=False,
                checked=True,
                disabled_reason_key="compare.action_need",
                disabled_reason="请选择 2–4 张图片进行对比",
            ),
            CommandSnapshot(command_id="image.back", title="返回上级", title_key="image.page.back"),
        ),
        available_commands=frozenset({"nav.images"}),
        generation=4,
        query=QueryState(
            search="trip",
            filters=(("availability", "available"),),
            sort="title",
            page=2,
            page_size=50,
            view_mode="compact",
        ),
        layout="stacked",
        heading="Trips",
        heading_visible=True,
        summary_visible=False,
    )
    payload = state.to_dict()
    encoded = json.dumps(payload, ensure_ascii=False)
    restored = ViewState.from_dict(json.loads(encoded))
    assert restored == state
    assert restored.to_dict() == payload
    assert restored.state_key == "images"
    assert restored.action_ids() == ("image.compare", "image.back")
    assert restored.action("image.compare") == state.commands[0]
    assert restored.stat("summary") == "共 3 项"
    assert restored.query is not None and restored.query.sort == "title"
    with pytest.raises(FrozenInstanceError):
        state.state = "ready"  # type: ignore[misc]
    with pytest.raises(ValueError):
        ViewState(surface_id="Bad Id")
    with pytest.raises(ValueError):
        ViewState(surface_id="images", state="unknown")
    with pytest.raises(ValueError):
        ViewState(surface_id="images", generation=-1)
    with pytest.raises(ValueError):
        ViewState(
            surface_id="images",
            commands=(
                CommandSnapshot("image.back"),
                CommandSnapshot("image.back"),
            ),
        )
    with pytest.raises(ValueError):
        QueryState(sort="not-a-sort")
    with pytest.raises(ValueError):
        QueryState(view_mode="grid")


def test_view_state_unknown_values_and_corrupt_payloads_fall_back() -> None:
    raw = {
        "surface_id": "images",
        "state": "bogus",
        "layout": "grid",
        "generation": "many",
        "stats": [["summary", 123], ["summary", "dup"], ["ok", "值"], ["bad"], "text"],
        "selection": ["a", "a", 3, "", None, "b"],
        "commands": [
            {"command_id": "image.back", "enabled": True, "disabled_reason": "stale"},
            {"command_id": "BAD ID"},
            {
                "command_id": "image.compare",
                "enabled": False,
                "disabled_reason_key": "compare.action_need",
            },
            "broken",
        ],
        "available_commands": ["nav.images", "", 4],
        "query": {
            "search": 5,
            "sort": "unknown",
            "page": -1,
            "page_size": "x",
            "view_mode": "weird",
            "filters": [["x", 1], ["sort", "title"], "bad"],
        },
        "heading_visible": "yes",
        "unexpected": "ignored",
    }
    state = ViewState.from_dict(raw)
    assert state.state == "ready"
    assert state.layout == "inline"
    assert state.generation == 0
    assert state.stats == (("summary", "dup"), ("ok", "值"))
    assert state.selection == ("a", "b")
    assert state.action_ids() == ("image.back", "image.compare")
    back = state.action("image.back")
    assert back is not None and back.enabled is True
    assert back.disabled_reason == "" and back.disabled_reason_key == ""
    compare = state.action("image.compare")
    assert compare is not None and compare.enabled is False
    assert compare.disabled_reason_key == "compare.action_need"
    assert state.available_commands == frozenset({"nav.images"})
    assert state.query is not None
    assert state.query.search == ""
    assert state.query.sort == "default"
    assert state.query.page == 0 and state.query.page_size == 0
    assert state.query.view_mode == "cards"
    assert state.query.filters == (("sort", "title"),)
    assert state.heading_visible is True
    assert state.summary_visible is True
    assert ViewState.from_dict({"surface_id": "images", "query": "nope"}).query is None
    assert ViewState.from_json("{not json", fallback_surface_id="images") == ViewState(
        surface_id="images"
    )
    assert ViewState.from_json("[]", fallback_surface_id="reader") == ViewState(surface_id="reader")
    assert ViewState.from_dict(state.to_dict()) == state
    with pytest.raises(TypeError):
        ViewState.from_dict("not a mapping")
    with pytest.raises(ValueError):
        ViewState.from_dict({"surface_id": "Bad Id"})


def test_command_snapshot_reuses_command_registry_resolution_in_three_languages(
    tmp_path: Path,
) -> None:
    world = _world(tmp_path, "u8-commands")
    try:
        messages: dict[str, str] = {}
        for language in ("zh_CN", "en", "ja"):
            world.context.translator.set_language(language)
            registry = CommandRegistry(world.context.translator.tr)
            registry.register(
                CommandSpec(
                    id="image.compare",
                    title_key="compare.action",
                    group="tools",
                    surfaces=frozenset({SURFACE_FILTERS}),
                    enabled=lambda _ctx: False,
                    disabled_reason_key="compare.action_need",
                    checked=lambda _ctx: True,
                )
            )
            snapshots = command_snapshots(registry, SURFACE_FILTERS)
            assert len(snapshots) == 1
            snapshot = snapshots[0]
            resolution = registry.resolve(registry.require("image.compare"))
            assert snapshot.command_id == "image.compare"
            assert snapshot.title == resolution.title
            assert snapshot.title_key == "compare.action"
            assert snapshot.enabled is False
            assert snapshot.checked is True
            assert snapshot.disabled_reason_key == "compare.action_need"
            assert snapshot.disabled_reason == resolution.reason
            assert snapshot.disabled_reason == world.context.translator.tr("compare.action_need")
            assert snapshot.tooltip_text == snapshot.disabled_reason
            assert snapshot.action_id == "image.compare"
            messages[language] = snapshot.disabled_reason
        assert len(set(messages.values())) == 3
    finally:
        world.context.translator.set_language("zh_CN")
        world.cleanup()


def test_unavailable_and_image_pilots_expose_view_state_and_keep_legacy_snapshot(
    qapp: QApplication, tmp_path: Path
) -> None:
    files = {
        "images/solo.png": _png("red"),
        "images/trip/2.png": _png("blue"),
        "images/trip/10.png": _png("green"),
    }
    world = _world(tmp_path, "u8-pilots", files=files)
    try:
        context = world.context
        unavailable = UnavailablePage(context)
        legacy_unavailable = unavailable.view_snapshot()
        assert isinstance(legacy_unavailable, ChromeModel)
        state = unavailable.view_state()
        assert isinstance(state, ViewState)
        assert state.surface_id == "unavailable"
        assert state.title == context.translator.tr("nav.unavailable")
        assert state.eyebrow == context.translator.tr("nav.organize")
        assert state.state == "empty"
        assert state.stat("summary").startswith("暂不可用 0 项")
        assert state.action_ids() == ("relocate", "roots", "activity")
        relocate = state.action("relocate")
        assert relocate is not None and relocate.enabled is True
        assert relocate.title == context.translator.tr("unavailable.action.relocate")
        generation = state.generation
        unavailable.retranslate()
        assert unavailable.view_state().generation > generation
        assert ViewState.from_dict(state.to_dict()) == state
        driver = PageDriver(unavailable)
        assert isinstance(driver.snapshot, ViewState)
        assert driver.snapshot == unavailable.view_state()
        assert isinstance(driver.commands[0], CommandSnapshot)
        unavailable.dispose()
        unavailable.close()
        unavailable.deleteLater()
        qapp.processEvents()

        items = {item.name: item for item in context.library.list_items("images")}
        album = context.collections.create_collection("Trips")
        context.collections.add_items(album.id, [items["trip"].id])
        page = ImageBrowserWidget(context)
        page.show()
        qapp.processEvents()
        legacy_root = page.view_snapshot()
        assert isinstance(legacy_root, ChromeModel)
        root_state = page.view_state()
        assert root_state.surface_id == "images"
        assert root_state.state == "ready"
        assert root_state.query == QueryState(search="", view_mode="cards")
        assert root_state.action_ids() == ("back", "compare", "hidden", "add")
        compare = root_state.action("compare")
        assert compare is not None and compare.enabled is False
        assert compare.disabled_reason_key == "compare.action_need"
        assert compare.disabled_reason == context.translator.tr("compare.action_need")
        image_driver = PageDriver(page)
        assert image_driver.action_enabled("compare") is False
        assert image_driver.query == root_state.query

        page.show_collection(album.id)
        qapp.processEvents()
        album_state = page.view_state()
        assert album_state.query is None
        assert "Trips" in album_state.heading
        back = album_state.action("back")
        assert back is not None and back.enabled is True
        assert album_state.generation > root_state.generation
        page.show_root(" trip ")
        qapp.processEvents()
        assert page.view_state().query == QueryState(search=" trip ", view_mode="cards")
        assert isinstance(page.view_snapshot(), ChromeModel)
        page.dispose()
        page.close()
        page.deleteLater()
        qapp.processEvents()
    finally:
        world.context.translator.set_language("zh_CN")
        world.cleanup()


def test_reader_parsing_pilot_reports_loading_ready_and_error_states(
    qapp: QApplication, tmp_path: Path
) -> None:
    world = _world(tmp_path, "u8-reader")
    try:
        context = world.context
        book = tmp_path / "notes.txt"
        book.write_text("First chapter\n\nhello reader\n", encoding="utf-8")
        dialog = ReaderDialog(context, book)
        dialog.show()
        qapp.processEvents()
        import time

        deadline = time.monotonic() + 20.0
        while dialog.is_loading and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.004)
        qapp.processEvents()
        assert dialog.is_loading is False
        ready = dialog.view_state()
        assert isinstance(ready, ViewState)
        assert ready.surface_id == "reader"
        assert ready.state == "ready"
        assert "notes" in ready.title.lower() or ready.title
        assert ready.selection == ("notes.txt",)
        assert ready.generation >= 1
        assert ViewState.from_dict(ready.to_dict()) == ready
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

        broken = ReaderDialog(context, tmp_path / "missing.txt")
        deadline = time.monotonic() + 20.0
        while broken.is_loading and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.004)
        qapp.processEvents()
        assert broken.is_loading is False
        failed = broken.view_state()
        assert failed.state == "error"
        assert failed.error
        assert broken.error == failed.error
        assert ViewState.from_dict(failed.to_dict()) == failed
        broken.close()
        broken.deleteLater()
        qapp.processEvents()
    finally:
        world.context.translator.set_language("zh_CN")
        world.cleanup()


def test_legacy_page_adapter_and_ui_state_surface_keys(tmp_path: Path) -> None:
    class LegacyPage:
        current_category = "images"
        state = "loading"
        error_message = ""
        view_generation = 3

        def current_card_key(self) -> str:
            return "folder/cover.png"

    adapted = legacy_page_view_state(LegacyPage())
    assert adapted.surface_id == "images"
    assert adapted.state == "loading"
    assert adapted.selection == ("folder/cover.png",)
    assert adapted.generation == 3
    assert ViewState.from_dict(adapted.to_dict()) == adapted

    legacy_model = ChromeModel(
        surface_id="images",
        title_key="nav.images",
        state="ready",
        selection=("folder/cover.png",),
        secondary_actions=(
            ChromeAction(
                "back",
                label_key="image.page.back",
                enabled=False,
                tooltip_key="compare.action_need",
            ),
        ),
    )

    class LegacySnapshotPage:
        def view_snapshot(self) -> ChromeModel:
            return legacy_model

    legacy_state = view_state_for_page(LegacySnapshotPage())
    assert isinstance(legacy_state, ViewState)
    assert legacy_state.surface_id == "images"
    assert legacy_state.action_ids() == ("back",)
    assert legacy_state.action("back").disabled_reason_key == "compare.action_need"  # type: ignore[union-attr]
    assert PageDriver(LegacySnapshotPage()).snapshot == legacy_state

    layout = ui_state.CategoryLayoutState(view_mode="compact", sort_key="title")
    window = ui_state.WindowState(0, 0, 1280, 800)
    base = ui_state.UiState(window=window)
    stored = base.with_surface_layout("images", layout)
    assert stored.layout_for_surface("images") == layout
    assert stored.to_dict()["schema_version"] == ui_state.UI_STATE_SCHEMA_VERSION == 2
    assert "images" in stored.to_dict()["categories"]  # type: ignore[operator]
    legacy_mixed = base.with_surface_layout("nav.collections", layout)
    assert legacy_mixed.layout_for_surface("collections") == layout
    assert legacy_mixed.layout_for_surface("mixed") == layout
    unavailable = base.with_surface_layout("unavailable", layout)
    assert unavailable is base
    assert unavailable.layout_for_surface("unavailable") == ui_state.CategoryLayoutState()
    assert base.to_dict()["schema_version"] == 2


def test_page_driver_only_exposes_view_state_and_command_snapshots(
    qapp: QApplication,
) -> None:
    del qapp
    adapter = view_state_from_chrome(
        ChromeModel(
            surface_id="images",
            title_key="nav.images",
            state="ready",
            selection=("card-a",),
            secondary_actions=(
                ChromeAction("info", label_key="image.page.root_title", enabled=True),
            ),
        )
    )
    assert adapter.surface_id == "images"
    assert adapter.action_ids() == ("info",)

    class LoadingPage:
        state = "loading"

        def view_state(self) -> ViewState:
            return ViewState(
                surface_id="reader",
                state=self.state,  # type: ignore[arg-type]
                selection=("notes.txt",),
                generation=1,
            )

        def finish(self) -> None:
            self.state = "ready"

    page = LoadingPage()
    driver = PageDriver(page)
    assert isinstance(driver.snapshot, ViewState)
    assert driver.state_name == "loading"
    assert driver.selection == ("notes.txt",)
    page.finish()
    assert driver.state_name == "ready"
    assert PageDriver(LoadingPage()).snapshot == ViewState(
        surface_id="reader",
        state="loading",
        selection=("notes.txt",),
        generation=1,
    )
    with pytest.raises(PageDriverError, match="view_snapshot"):
        PageDriver(object())
