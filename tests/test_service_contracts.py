"""Contract tests for the UI service protocols and grouped bootstrap wiring."""

from __future__ import annotations

import dataclasses
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from media_library import app as app_module
from media_library.app import AppContext, bootstrap
from media_library.i18n import Translator
from media_library.library import LibraryItem
from media_library.library.service_common import CatalogPage
from media_library.settings import THEMES, AppSettings
from media_library.ui.controllers.catalog_controller import CatalogController, CatalogPageQuery
from media_library.ui.service_contracts import (
    BackupServiceContract,
    CatalogReadContext,
    CoverServiceContract,
    LibraryCatalogQuery,
    MetadataServiceContract,
    SettingsContext,
    TagCatalogContract,
    ThumbnailProvider,
)
from media_library.ui.settings_controller import SettingsController

_APP_CONTEXT_FIELDS = [
    "paths",
    "settings_store",
    "settings",
    "translator",
    "database",
    "library",
    "history",
    "playback_positions",
    "playback_completion",
    "backup_service",
    "thumbnails",
    "games",
    "game_progress",
    "metadata",
    "metadata_covers",
    "derivation_rules",
    "local_metadata",
    "metadata_matcher",
    "inbox",
    "mover",
    "tags",
    "bookmarks",
    "collections",
    "reading_lists",
    "images",
    "storage_inventory",
    "disk_usage",
    "duplicates",
    "similar_images",
    "schema_version",
    "fingerprints",
    "mixed",
    "text_index",
    "undo",
    "dlsite_sync",
    "online_cache",
    "pre_migration_backup",
    "playback_volumes",
    "update_checker",
    "startup_timing",
]


def _item(item_id: int = 1, *, category: str = "games", status: str | None = None) -> LibraryItem:
    return LibraryItem(
        id=item_id,
        root_id=1,
        category=category,
        relative_path=f"item-{item_id}",
        name=f"Item {item_id}",
        title=f"Item {item_id}",
        kind="file",
        size_bytes=1,
        modified_ns=1,
        indexed_at="2026-12-28T00:00:00",
        is_missing=False,
        availability="available",
        root_path="C:/fake",
        full_path=f"C:/fake/item-{item_id}",
        game_status=status,
    )


def test_bootstrap_preserves_app_context_surface_and_startup_timing(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False, online_metadata=False)

    assert [field.name for field in dataclasses.fields(AppContext)] == _APP_CONTEXT_FIELDS
    assert set(context.startup_timing) == {"process_started", "bootstrap_finished"}
    assert isinstance(context.startup_timing["process_started"], float)
    assert isinstance(context.startup_timing["bootstrap_finished"], float)
    assert context.startup_timing["process_started"] <= context.startup_timing["bootstrap_finished"]
    assert context.schema_version == 26
    assert context.pre_migration_backup is None
    assert context.dlsite_sync is None
    assert context.update_checker is not None
    assert context.playback_volumes is not None
    assert context.online_cache is not None
    assert context.undo is not None


def test_bootstrap_calls_grouped_wiring_functions_in_dependency_order(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []
    for name in (
        "_wire_core",
        "_wire_library",
        "_wire_playback_reading",
        "_wire_metadata",
        "_wire_maintenance",
    ):
        original = getattr(app_module, name)

        def wrapped(*args, _name=name, _original=original, **kwargs):
            calls.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(app_module, name, wrapped)

    context = bootstrap(tmp_path / "home", console_log=False, online_metadata=False)

    assert calls == [
        "_wire_core",
        "_wire_library",
        "_wire_playback_reading",
        "_wire_metadata",
        "_wire_maintenance",
    ]
    assert context.library.list_roots()


def test_bootstrap_reconcile_failure_is_logged_and_startup_continues(
    tmp_path: Path, monkeypatch
) -> None:
    def fail_reconcile(self):
        raise sqlite3.OperationalError("database is busy")

    monkeypatch.setattr(app_module.OperationJournal, "reconcile", fail_reconcile)
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False, online_metadata=False)

    assert context.schema_version == 26
    log_text = (context.paths.logs_dir / "application.log").read_text(encoding="utf-8")
    assert "Could not reconcile unfinished operations during startup" in log_text


def test_minimal_simple_namespace_context_drives_catalog_controller() -> None:
    item = _item(1, category="games", status="in_progress")
    collection = SimpleNamespace(id=1, name="Images")
    member = SimpleNamespace(item_id=item.id)
    mixed = SimpleNamespace(id=2, name="Mixed")
    mixed_member = SimpleNamespace(collection_id=mixed.id)

    class FakeLibrary:
        def query_items_page(self, category=None, query="", **kwargs):
            del category, query, kwargs
            return CatalogPage([item], 1)

        def list_items(self, category=None, query=""):
            del category, query
            return [item]

        def hidden_counts_by_category(self) -> dict[str, int]:
            return {"games": 1}

    class FakeCollections:
        revision = 1

        def image_member_ids(self) -> set[int]:
            return {item.id}

        def list_collections(self) -> list[SimpleNamespace]:
            return [collection]

        def list_members(self, collection_id: int) -> list[SimpleNamespace]:
            assert collection_id == collection.id
            return [member]

    class FakeMixed:
        revision = 1

        def library_item_memberships(self) -> dict[int, int]:
            return {item.id: mixed.id}

        def get_collection(self, collection_id: int) -> SimpleNamespace:
            assert collection_id == mixed.id
            return mixed

        def member_for_library_item(self, item_id: int) -> SimpleNamespace | None:
            return mixed_member if item_id == item.id else None

    context = SimpleNamespace(
        library=FakeLibrary(),
        collections=FakeCollections(),
        mixed=FakeMixed(),
        translator=SimpleNamespace(tr=lambda key, **_values: f"t:{key}"),
    )
    assert isinstance(context, object)
    # The narrow protocols are structural: this SimpleNamespace only supplies
    # the four members CatalogController reads, with no service inheritance.
    controller = CatalogController(context)
    query = CatalogPageQuery(category="games")
    items, total = controller.query_page(query)
    assert total == 1
    assert items[0].badges == (
        "t:game.progress.status.in_progress",
        "t:collection.badge.images",
        "t:collection.badge.mixed",
    )
    assert controller.hidden_count("games") == 1
    assert controller.hidden_mixed_items("games") == [(item, mixed)]
    assert controller.membership_links(item) == [
        ("collection", collection.id, collection.name),
        ("mixed", mixed.id, mixed.name),
    ]


def test_minimal_simple_namespace_context_drives_settings_controller(qapp) -> None:
    settings = AppSettings()
    saved: list[AppSettings] = []

    class FakeStore:
        def load(self) -> AppSettings:
            return settings

        def save(self, candidate: AppSettings) -> None:
            saved.append(candidate)

    class FakeSync:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def set_network(self, proxy_mode: str, proxy_url: str = "") -> None:
            self.calls.append((proxy_mode, proxy_url))

    translator = Translator(settings.language)
    sync = FakeSync()
    context = SimpleNamespace(
        settings_store=FakeStore(),
        settings=settings,
        translator=translator,
        dlsite_sync=sync,
    )
    controller = SettingsController(context)

    assert controller.set_language("en") is True
    assert translator.language == "en"
    assert context.settings.language == "en"
    assert saved[-1].language == "en"

    target_theme = next(theme for theme in THEMES if theme != settings.theme)
    assert controller.set_theme(target_theme) is True
    assert context.settings.theme == target_theme
    assert saved[-1].theme == target_theme

    assert (
        controller.set_network_settings(
            "custom",
            "http://127.0.0.1:8080",
            proxy_username="user",
            proxy_password="secret",
        )
        is True
    )
    assert context.settings.proxy_url == "http://127.0.0.1:8080"
    assert sync.calls


def test_service_protocols_remain_typing_only_without_qt_runtime_imports() -> None:
    import media_library.ui.service_contracts as contracts

    source = Path(contracts.__file__).read_text(encoding="utf-8")
    assert "PySide6" not in source
    for protocol in (
        BackupServiceContract,
        CatalogReadContext,
        CoverServiceContract,
        LibraryCatalogQuery,
        MetadataServiceContract,
        SettingsContext,
        TagCatalogContract,
        ThumbnailProvider,
    ):
        assert protocol.__module__ == "media_library.ui.service_contracts"
