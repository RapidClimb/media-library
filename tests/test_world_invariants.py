"""B7: reusable TestWorld, fake extension factories, and data/security invariants."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from junction_support import create_junction
from PIL import Image
from support import FakeExtensionFactory, TestWorld

from media_library import backup as backup_module
from media_library import credentials as credentials_module
from media_library.backup import FULL_BACKUP_FORMAT, BackupError, BackupService
from media_library.categories import (
    ACTION_INDEX,
    DEFAULT_CATEGORY_REGISTRY,
    PRODUCTION_CATEGORY_SPECS,
)
from media_library.path_identity import (
    PathIdentityError,
    is_within,
    normalize_relative_key,
)
from media_library.ui import command_registry as command_registry_module
from media_library.ui.command_registry import CommandRegistry
from media_library.ui.endfield import END_DARK, endfield_tokens
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_commands import TOOL_META_BY_KEY
from media_library.ui.theme import THEMES
from media_library.user_data import user_data_spec


def _write_file(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def _dir_bytes(directory: Path) -> dict[str, bytes]:
    if not directory.is_dir():
        return {}
    return {
        entry.name: entry.read_bytes()
        for entry in sorted(directory.iterdir())
        if entry.is_file() and not entry.name.startswith(".")
    }


def _backup_source(tmp_path: Path, name: str) -> tuple[TestWorld, str, bytes]:
    source = TestWorld.create(
        tmp_path,
        name=name,
        files={"games/Game/Game.exe": b"game"},
    )
    source.context.settings_store.save(
        dataclasses.replace(source.context.settings_store.load(), language="en", theme="dark")
    )
    _write_file(source.context.paths.covers_dir / "cover.png", b"source-cover")
    icon_source = tmp_path / f"{name}-icon.png"
    Image.new("RGB", (32, 32), (7, 120, 200)).save(icon_source)
    icon_filename = source.context.bookmarks.import_icon(icon_source)
    source.context.bookmarks.create_bookmark(
        "https://example.com/icon", "Icon site", icon_filename=icon_filename
    )
    icons_dir = user_data_spec("bookmark-icons").path_for(source.context.paths)
    icon_bytes = (icons_dir / icon_filename).read_bytes()
    return source, icon_filename, icon_bytes


def _rewrite_package(source: Path, destination: Path, manifest: dict) -> None:
    with zipfile.ZipFile(source) as archive:
        payloads = {
            name: archive.read(name) for name in archive.namelist() if name != "manifest.json"
        }
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as writer:
        writer.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))
        for name, data in payloads.items():
            writer.writestr(name, data)


def _metadata_payload(tables: dict | None = None) -> dict:
    merged: dict = {"library_items": []}
    if tables:
        merged.update(tables)
    return {
        "format": "media-library-metadata",
        "version": 2,
        "exported_at": "2026-12-28T00:00:00+00:00",
        "tables": merged,
    }


def _snapshot(target: TestWorld) -> dict:
    context = target.context
    with closing(context.database.connect()) as connection:
        items = [
            tuple(row)
            for row in connection.execute(
                "SELECT id, name, category, relative_path FROM library_items ORDER BY id"
            )
        ]
        roots = [
            tuple(row)
            for row in connection.execute(
                "SELECT id, category, relative_path FROM library_roots ORDER BY id"
            )
        ]
    return {
        "items": items,
        "roots": roots,
        "settings": dataclasses.asdict(context.settings_store.load()),
        "config": (
            context.paths.settings_path.read_bytes()
            if context.paths.settings_path.is_file()
            else None
        ),
        "covers": _dir_bytes(context.paths.covers_dir),
        "icons": _dir_bytes(user_data_spec("bookmark-icons").path_for(context.paths)),
        "marker": (target.home / "keep-me.txt").read_bytes(),
    }


# --------------------------------------------------------------------- TestWorld
def test_test_world_builds_isolated_real_services_and_cleans_up(tmp_path: Path) -> None:
    marker = object()
    world = TestWorld.create(
        tmp_path,
        name="isolated",
        files={"games/Game/Game.exe": b"game", "anime/Show/a.txt": "text"},
        settings={"language": "ja", "theme": "dark"},
        overrides={"update_checker": marker},
    )
    try:
        assert world.home.is_dir() and world.media_dir.is_dir()
        assert world.context.paths.home == world.home
        assert world.context.paths.database_path.is_file()
        assert world.context.dlsite_sync is None
        assert isinstance(
            credentials_module.default_credential_store(),
            credentials_module.MemoryCredentialStore,
        )
        assert world.context.settings_store.load().language == "ja"
        assert world.context.settings_store.load().theme == "dark"
        assert world.context.update_checker is marker
        assert {item.name for item in world.context.library.list_items()} == {
            "Game",
            "Show",
        }
        world.write_media("games/Extra.txt", "extra")
        assert (world.media_dir / "games" / "Extra.txt").read_text(encoding="utf-8") == "extra"
        with pytest.raises(ValueError):
            world.write_media("../escape.txt", "bad")
    finally:
        root = world.root
        world.cleanup()
        world.cleanup()
    assert not root.exists()


def test_test_world_is_compatible_with_qapp_fixture(qapp, tmp_path: Path) -> None:
    world = TestWorld.create(tmp_path, name="qapp-world", files={"games/Game/Game.exe": b"game"})
    window = None
    try:
        window = MainWindow(world.context)
        assert window.isWindow()
        window.close()
    finally:
        if window is not None:
            window.deleteLater()
            qapp.processEvents()
        world.cleanup()


def test_fake_extensions_and_services_stay_out_of_production() -> None:
    factory = FakeExtensionFactory()
    category = factory.category("test_studio")
    assert (category.id, category.action) == ("test_studio", ACTION_INDEX)
    assert category.extensions == frozenset({"tst"})
    registry = factory.registry_with_category(category=category)
    assert registry.spec("test_studio") is category
    assert DEFAULT_CATEGORY_REGISTRY.find("test_studio") is None
    assert all(spec.id != "test_studio" for spec in PRODUCTION_CATEGORY_SPECS)

    surface = factory.surface("test.page")
    first_page = surface.create_page()
    second_page = surface.create_page()
    assert first_page is not second_page
    first_page.activate()
    first_page.deactivate()
    assert first_page.lifecycle == ["activate", "deactivate"]
    first_page.dispose()
    assert first_page.disposed is True
    assert not hasattr(command_registry_module, "FakeSurface")

    events: list[str] = []
    command = factory.command("test.echo", action=lambda context: events.append(context.source))
    commands = CommandRegistry(lambda key, **kwargs: key)
    commands.register(command)
    assert commands.require("test.echo") is command
    with pytest.raises(ValueError):
        commands.register(command)
    assert "test.echo" not in TOOL_META_BY_KEY

    theme = factory.theme("test_dark")
    assert theme.name == "test_dark"
    assert theme.tokens["signal"] == "#123456"
    assert END_DARK["signal"] == "#FFFA00"
    assert endfield_tokens("dark")["signal"] == "#FFFA00"
    with pytest.raises(TypeError):
        theme.tokens["signal"] = "#000000"  # type: ignore[index]
    assert "test_dark" not in THEMES

    error = factory.error(detail="token=secret-value path=C:\\Users\\private\\file.txt")
    assert error.code == "io_error" and error.retryable is True
    presenter = factory.error_presenter()
    message = presenter.present(error, title="Failure")
    assert "secret-value" not in message
    assert "Users" not in message
    assert len(presenter.presented) == 1
    assert presenter.presented[0]["title"] == "Failure"

    service = factory.service("fake-backup")
    sentinel = object()
    service.set_response("backup_full", sentinel)
    assert service.call("backup_full", 1, key="value") is sentinel
    assert service.calls == [("backup_full", (1,), {"key": "value"})]
    service.set_response("fail", RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        service.call("fail")


# --------------------------------------------------------------- backup invariants
@pytest.mark.parametrize("version", [1, 2])
def test_backup_generation_restore_verification_closed_loop(tmp_path: Path, version: int) -> None:
    source, icon_filename, icon_bytes = _backup_source(tmp_path, f"source-{version}")
    v2_package = source.context.backup_service.backup_full()
    with zipfile.ZipFile(v2_package) as archive:
        manifest_bytes = archive.read("manifest.json")
        manifest = json.loads(manifest_bytes)
        assert manifest["format"] == FULL_BACKUP_FORMAT
        assert manifest["version"] == 2
        assert f"bookmark_icons/{icon_filename}" in archive.namelist()
        for name, info in manifest["files"].items():
            data = archive.read(name)
            assert len(data) == info["size"]
            assert hashlib.sha256(data).hexdigest() == info["sha256"]
    backup_module._verify_written_package(v2_package, manifest_bytes, manifest)

    package = v2_package
    if version == 1:
        v1_package = tmp_path / "legacy-v1.mlfull.zip"
        v1_manifest = json.loads(manifest_bytes)
        v1_manifest["version"] = 1
        v1_manifest["files"] = {
            name: info
            for name, info in v1_manifest["files"].items()
            if not name.startswith("bookmark_icons/")
        }
        with zipfile.ZipFile(v2_package) as reader:
            v1_payloads = {name: reader.read(name) for name in v1_manifest["files"]}
        with zipfile.ZipFile(v1_package, "w", zipfile.ZIP_DEFLATED) as writer:
            writer.writestr("manifest.json", json.dumps(v1_manifest).encode("utf-8"))
            for name, data in v1_payloads.items():
                writer.writestr(name, data)
        package = v1_package

    target = TestWorld.create(
        tmp_path,
        name=f"target-{version}",
        files={"games/Old/Old.exe": b"old"},
    )
    target.context.settings_store.save(
        dataclasses.replace(target.context.settings_store.load(), language="zh_CN", theme="default")
    )
    old_cover = _write_file(target.context.paths.covers_dir / "old.png", b"old")
    icons_dir = user_data_spec("bookmark-icons").path_for(target.context.paths)
    existing_icon = _write_file(icons_dir / "existing.png", b"existing")
    marker = _write_file(target.home / "keep-me.txt", "outside manifest")

    result = target.context.backup_service.restore_full_backup(package)

    assert result.schema_version == 26
    assert [item.name for item in target.context.library.list_items()] == ["Game"]
    restored = target.context.settings_store.load()
    assert (restored.language, restored.theme) == ("en", "dark")
    assert (target.context.paths.covers_dir / "cover.png").read_bytes() == b"source-cover"
    assert not old_cover.exists()
    if version == 2:
        assert (icons_dir / icon_filename).read_bytes() == icon_bytes
        assert not existing_icon.exists()
    else:
        assert existing_icon.read_bytes() == b"existing"
        assert not (icons_dir / icon_filename).exists()
    assert marker.read_text(encoding="utf-8") == "outside manifest"
    assert list(target.context.backup_service.backups_dir.glob("full-pre-restore-*.mlfull.zip"))


def test_failed_restore_rolls_back_and_preserves_out_of_manifest_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _source, _icon_filename, _icon_bytes = _backup_source(tmp_path, "rollback-source")
    package = _source.context.backup_service.backup_full()
    target = TestWorld.create(tmp_path, name="rollback-target", files={"games/Old/Old.exe": b"old"})
    _write_file(target.context.paths.covers_dir / "old.png", b"old-cover")
    _write_file(target.home / "keep-me.txt", "outside manifest")
    before = _snapshot(target)
    real_copy = BackupService._copy_atomic

    def fail_config_copy(self, source_file: Path, destination_file: Path) -> None:
        if Path(destination_file).name == "config.json":
            raise OSError("simulated config write failure")
        return real_copy(source_file, destination_file)

    monkeypatch.setattr(BackupService, "_copy_atomic", fail_config_copy)
    with pytest.raises(BackupError) as excinfo:
        target.context.backup_service.restore_full_backup(package)

    assert "rolled back" in str(excinfo.value).lower()
    assert _snapshot(target) == before
    assert list(target.context.backup_service.backups_dir.glob("full-pre-restore-*.mlfull.zip"))
    operations = target.context.backup_service.journal.list_operations(kind="full-restore")
    assert operations and operations[0].state == "failed" and operations[0].retryable is True


# --------------------------------------------------------- path/archive invariants
def test_path_containment_and_junction_escape_invariants(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    sibling = tmp_path / "root-sibling"
    (root / "child").mkdir(parents=True)
    outside.mkdir()
    sibling.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")

    cases = [
        ("child", True),
        ("child/deep/file.txt", True),
        (".", True),
        ("../root-sibling/file.txt", False),
        ("../outside/secret.txt", False),
    ]
    for relative, expected in cases:
        assert is_within(root / relative, root, resolve_links=False) is expected

    good_relative = [
        ("album/a.jpg", "album/a.jpg"),
        (r"album\sub\a.jpg", "album/sub/a.jpg"),
        ("./a//b", "a/b"),
    ]
    for raw, expected in good_relative:
        assert normalize_relative_key(raw) == expected
    for bad in ("../escape", "a/../../b", r"a\..\b", "..\\escape"):
        with pytest.raises(PathIdentityError):
            normalize_relative_key(bad)

    link = root / "linked"
    create_junction(outside, link)
    assert is_within(link / "secret.txt", root, resolve_links=True) is False
    assert is_within(link / "secret.txt", root, resolve_links=False) is True


@pytest.mark.parametrize(
    ("bad_name", "fragment"),
    [
        ("../escape.txt", "unsafe path"),
        ("covers/../../escape.png", "unsafe path"),
        ("C:/escape.txt", "unsafe path"),
        (r"covers\escape.png", "unsafe path"),
        ("bookmark_icons/nested/evil.png", "unexpected path"),
    ],
)
def test_archive_manifest_rejects_traversal_and_unexpected_members(
    tmp_path: Path, bad_name: str, fragment: str
) -> None:
    source = TestWorld.create(tmp_path, name="archive-source")
    package = source.context.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    manifest["files"][bad_name] = dict(next(iter(manifest["files"].values())))
    bad_package = tmp_path / "bad.mlfull.zip"
    _rewrite_package(package, bad_package, manifest)

    target = TestWorld.create(tmp_path, name="archive-target", files={"games/Old/Old.exe": b"old"})
    _write_file(target.home / "keep-me.txt", "outside manifest")
    before = _snapshot(target)
    backups_before = sorted(target.context.backup_service.backups_dir.glob("*"))

    with pytest.raises(BackupError, match=fragment):
        target.context.backup_service.restore_full_backup(bad_package)

    assert _snapshot(target) == before
    assert sorted(target.context.backup_service.backups_dir.glob("*")) == backups_before
    assert list(tmp_path.rglob("escape.*")) == []


# -------------------------------------------------------- metadata import invariants
def test_metadata_import_boundaries_and_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = TestWorld.create(tmp_path, name="metadata", files={"games/Game/Game.exe": b"game"})
    item = world.context.library.list_items()[0]
    world.context.metadata.set_manual_fields(item.id, {"title": "Original Title"})
    exported = world.context.backup_service.export_metadata(tmp_path / "export.json")
    payload = json.loads(exported.read_text(encoding="utf-8"))
    payload["tables"].setdefault("item_metadata_fields", []).append(
        {
            "item_id": item.id,
            "field": "description",
            "origin": "local",
            "value": "Imported description",
            "updated_at": "2026-12-28T00:00:00+00:00",
        }
    )
    valid = tmp_path / "valid.json"
    valid.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    preview = world.context.backup_service.preview_metadata_import(valid)
    assert preview.matched_items >= 1
    assert preview.new_fields == 1 and preview.conflicts == ()
    result = world.context.backup_service.import_metadata(valid)
    assert result.applied_fields == 1 and result.changed_item_ids == (item.id,)
    with closing(world.context.database.connect()) as connection:
        rows = {
            (row["field"], row["origin"]): row["value"]
            for row in connection.execute(
                "SELECT field, origin, value FROM item_metadata_fields WHERE item_id = ?",
                (item.id,),
            )
        }
    assert rows[("title", "manual")] == "Original Title"
    assert rows[("description", "local")] == "Imported description"

    # Oversized input, excessive nesting and excessive rows all fail before writing.
    boundary_cases = [
        (
            "oversized",
            _metadata_payload(),
            "metadata_import_too_large",
            lambda patch: patch.setattr(backup_module, "MAX_METADATA_IMPORT_FILE_BYTES", 64),
        ),
        (
            "deep",
            {**_metadata_payload(), "extra": [[[[[[[[[[["deep"]]]]]]]]]]]},
            "metadata_import_invalid_structure",
            None,
        ),
        (
            "rows",
            _metadata_payload(
                {
                    "library_items": [
                        {"id": 1, "relative_path": "a"},
                        {"id": 2, "relative_path": "b"},
                        {"id": 3, "relative_path": "c"},
                    ]
                }
            ),
            "metadata_import_too_many_rows",
            lambda patch: patch.setattr(backup_module, "MAX_METADATA_IMPORT_ROWS_PER_TABLE", 2),
        ),
    ]
    for name, bad_payload, expected_code, configure in boundary_cases:
        path = tmp_path / f"{name}.json"
        if name == "oversized":
            path.write_bytes(b"{" * 200)
        else:
            path.write_text(json.dumps(bad_payload), encoding="utf-8")
        with monkeypatch.context() as patch:
            if configure is not None:
                configure(patch)
            with pytest.raises(BackupError) as excinfo:
                world.context.backup_service.preview_metadata_import(path)
        assert getattr(excinfo.value, "code", None) == expected_code


def test_metadata_import_failure_rolls_back_and_sanitizes_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = TestWorld.create(
        tmp_path, name="metadata-rollback", files={"games/Game/Game.exe": b"game"}
    )
    item = world.context.library.list_items()[0]
    world.context.metadata.set_manual_fields(item.id, {"title": "Original Title"})
    exported = world.context.backup_service.export_metadata(tmp_path / "export.json")
    payload = json.loads(exported.read_text(encoding="utf-8"))
    payload["tables"].setdefault("item_metadata_fields", []).append(
        {
            "item_id": item.id,
            "field": "creator",
            "origin": "provider",
            "provider_id": "fake",
            "value": "Rollback Creator",
            "updated_at": "2026-12-28T00:00:00+00:00",
        }
    )
    source = tmp_path / "rollback.json"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def boom(connection, ids):
        raise RuntimeError("simulated sync failure token=hidden-secret")

    monkeypatch.setattr(backup_module, "sync_items", boom)
    with pytest.raises(RuntimeError, match="simulated sync failure"):
        world.context.backup_service.import_metadata(source)

    operations = world.context.backup_service.journal.list_operations(kind="metadata-import")
    failed = [op for op in operations if op.state == "failed"]
    assert len(failed) == 1 and failed[0].retryable is True
    assert "hidden-secret" not in (failed[0].last_error or "")
    with closing(world.context.database.connect()) as connection:
        creator = connection.execute(
            "SELECT 1 FROM item_metadata_fields "
            "WHERE item_id = ? AND field = 'creator' AND origin = 'provider'",
            (item.id,),
        ).fetchone()
        manual = connection.execute(
            "SELECT value FROM item_metadata_fields "
            "WHERE item_id = ? AND field = 'title' AND origin = 'manual'",
            (item.id,),
        ).fetchone()
    assert creator is None
    assert manual is not None and manual["value"] == "Original Title"


# ------------------------------------------------------------- search invariants
def test_search_index_has_no_duplicate_or_stale_entries(tmp_path: Path) -> None:
    world = TestWorld.create(
        tmp_path,
        name="search",
        files={
            "videos/Show/episode01.mkv": b"video",
            "videos/Show/episode01.srt": (
                "1\n00:00:01,000 --> 00:00:02,000\nOldHarborToken HarborLantern signal\n"
            ),
            "anime/Novel/story.txt": "The alder lantern glows 星灯 HarborLantern night.",
        },
    )
    context = world.context
    report = context.text_index.refresh()
    assert report.indexed >= 2 and report.cancelled is False

    hits = context.text_index.search_hits("HarborLantern")
    assert len(hits) == 2
    hit_keys = [(hit.item_id, hit.source_kind, hit.relative_path, hit.chunk_index) for hit in hits]
    assert len(hit_keys) == len(set(hit_keys))
    items = context.library.list_items("all", "HarborLantern")
    assert len(items) == len({item.id for item in items})
    assert {item.name for item in items} == {"Show", "Novel"}
    short_hits = context.text_index.search_hits("星灯")
    assert len(short_hits) == 1
    assert short_hits[0].relative_path == "story.txt"

    def assert_index_clean() -> None:
        with closing(context.database.connect()) as connection:
            assert (
                connection.execute(
                    "SELECT item_id, source_kind, relative_path, chunk_index, COUNT(*) AS n "
                    "FROM library_text_search "
                    "GROUP BY item_id, source_kind, relative_path, chunk_index "
                    "HAVING n > 1"
                ).fetchall()
                == []
            )
            assert (
                connection.execute(
                    "SELECT entity_type, entity_id, COUNT(*) AS n FROM library_search "
                    "GROUP BY entity_type, entity_id HAVING n > 1"
                ).fetchall()
                == []
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM library_text_search AS chunk "
                    "LEFT JOIN text_sources AS source ON source.id = chunk.source_id "
                    "WHERE source.id IS NULL"
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM library_text_search_short AS short "
                    "LEFT JOIN text_sources AS source ON source.id = short.source_id "
                    "WHERE source.id IS NULL"
                ).fetchone()[0]
                == 0
            )

    assert_index_clean()

    srt_path = world.media_dir / "videos" / "Show" / "episode01.srt"
    srt_path.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nFreshGlacierToken signal\n",
        encoding="utf-8",
    )
    changed = context.text_index.refresh()
    assert changed.indexed >= 1
    assert context.text_index.search_hits("OldHarborToken") == []
    fresh = context.text_index.search_hits("FreshGlacierToken")
    assert len(fresh) == 1 and fresh[0].relative_path == "episode01.srt"
    assert context.library.list_items("all", "OldHarborToken") == []
    assert [item.name for item in context.library.list_items("all", "FreshGlacierToken")] == [
        "Show"
    ]
    assert_index_clean()

    srt_path.unlink()
    (world.media_dir / "anime" / "Novel" / "story.txt").unlink()
    removed = context.text_index.refresh()
    assert removed.cancelled is False and removed.removed >= 2
    assert context.text_index.search_hits("FreshGlacierToken") == []
    assert context.text_index.search_hits("星灯") == []
    with closing(context.database.connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM text_sources").fetchone()[0] == 0
    assert_index_clean()
