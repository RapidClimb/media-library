"""B2: declarative user-data manifest drives backup, restore, diagnostics and self-check."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from media_library import backup as backup_module
from media_library.app import bootstrap
from media_library.backup import BackupError
from media_library.credentials import MemoryCredentialStore
from media_library.database import Database
from media_library.diagnostics import build_diagnostic_bundle
from media_library.paths import AppPaths
from media_library.playback.volumes import PlaybackVolumeStore
from media_library.settings import AppSettings, SettingsStore
from media_library.user_data import (
    BackupInclusion,
    RestorePolicy,
    Sensitivity,
    UserDataKind,
    UserDataSpec,
    full_backup_specs,
    user_data_spec,
    validate_user_data_specs,
)


def _write_icon(path: Path, seed: int) -> None:
    Image.new("RGB", (64, 64), (seed, 120, 200)).save(path)


def _diagnostics_context(tmp_path: Path) -> SimpleNamespace:
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    schema_version = database.initialize()
    store = SettingsStore(paths.settings_path, credential_store=MemoryCredentialStore())
    settings = AppSettings(
        language="en",
        theme="dark",
        proxy_mode="custom",
        proxy_url="http://alice:hunter2@proxy.local:8080",
    )
    store.save(settings)
    return SimpleNamespace(
        paths=paths,
        database=database,
        schema_version=schema_version,
        settings=settings,
        settings_store=store,
    )


def _file_spec(
    spec_id: str,
    relative_path: str,
    *,
    inclusion: BackupInclusion = BackupInclusion.FILE,
    restore: RestorePolicy = RestorePolicy.REPLACE_FILE,
    sensitivity: Sensitivity = Sensitivity.NORMAL,
    user_asset: bool = True,
    validator=None,
) -> UserDataSpec:
    return UserDataSpec(
        id=spec_id,
        relative_path=relative_path,
        kind=UserDataKind.FILE,
        is_user_asset=user_asset,
        backup_inclusion=inclusion,
        restore_policy=restore,
        optional=True,
        sensitivity=sensitivity,
        cleanup_owner=f"test-{spec_id}",
        validator=validator,
    )


def test_manifest_describes_every_persistent_data_asset(tmp_path: Path) -> None:
    specs = validate_user_data_specs()
    by_id = {spec.id: spec for spec in specs}
    assert {
        "library",
        "settings",
        "playback-volumes",
        "covers",
        "bookmark-icons",
        "ui-state",
        "activity",
        "onboarding",
        "pending-tasks",
        "self-check",
        "logs",
        "thumbs",
        "screenshots",
        "backups",
        "exports",
    } <= set(by_id)

    paths = AppPaths.for_home(tmp_path / "home")
    assert by_id["library"].path_for(paths) == paths.database_path
    assert by_id["settings"].path_for(paths) == paths.settings_path
    assert by_id["playback-volumes"].path_for(paths) == paths.playback_volumes_path
    assert by_id["covers"].path_for(paths) == paths.covers_dir
    assert by_id["bookmark-icons"].path_for(paths) == paths.data_dir / "bookmark_icons"
    assert by_id["logs"].path_for(paths) == paths.logs_dir
    assert by_id["thumbs"].path_for(paths) == paths.thumbs_dir
    assert by_id["screenshots"].path_for(paths) == paths.screenshots_dir

    # Real user assets: database, settings, volumes, covers and bookmark icons.
    for spec_id in ("library", "settings", "playback-volumes", "covers", "bookmark-icons"):
        assert by_id[spec_id].is_user_asset is True
    # v1 full backups keep the existing four entries; bookmark icons arrive with v2.
    assert {spec.id for spec in full_backup_specs(1)} == {
        "library",
        "settings",
        "playback-volumes",
        "covers",
    }
    assert "bookmark-icons" in {spec.id for spec in full_backup_specs(2)}
    assert by_id["bookmark-icons"].min_backup_version == 2

    # Logs, thumbnail cache, screenshots and generated artifact dirs stay out of backups.
    for spec_id in ("ui-state", "activity", "onboarding", "pending-tasks", "self-check"):
        assert by_id[spec_id].is_user_asset is False
        assert by_id[spec_id].backup_inclusion is BackupInclusion.EXCLUDED
    for spec_id in ("logs", "thumbs", "screenshots", "backups", "exports"):
        assert by_id[spec_id].is_user_asset is False
        assert by_id[spec_id].backup_inclusion is BackupInclusion.EXCLUDED
    for version in (1, 2):
        included = {spec.id for spec in full_backup_specs(version)}
        assert included.isdisjoint({"logs", "thumbs", "screenshots", "backups", "exports"})

    # Sensitivity classes for diagnostics redaction.
    assert by_id["settings"].sensitivity is Sensitivity.REDACTED
    assert by_id["logs"].sensitivity is Sensitivity.REDACTED
    assert by_id["library"].sensitivity is Sensitivity.NORMAL

    # SQLite sidecars belong to the database asset for coverage checks.
    library = by_id["library"]
    assert library.matches("library.db")
    assert library.matches("library.db-wal")
    assert library.matches("library.db-shm")
    assert by_id["covers"].matches("covers/abc.png")
    assert not by_id["covers"].matches("covers-extra/abc.png")
    assert not by_id["library"].matches("library.db.bak")


def test_manifest_validation_rejects_unsafe_or_duplicate_specs() -> None:
    valid = validate_user_data_specs()
    with pytest.raises(ValueError):
        validate_user_data_specs((*valid, valid[0]))
    with pytest.raises(ValueError):
        validate_user_data_specs((*valid, _file_spec("dup", "covers")))
    with pytest.raises(ValueError):
        validate_user_data_specs((*valid, _file_spec("escape", "../escape.json")))
    with pytest.raises(ValueError):
        validate_user_data_specs((*valid, _file_spec("absolute", "/etc/passwd")))
    with pytest.raises(ValueError):
        validate_user_data_specs((*valid, _file_spec("drive", "C:/secret.json")))
    with pytest.raises(ValueError):
        validate_user_data_specs(
            (
                *valid,
                _file_spec(
                    "wrong-kind",
                    "wrong-dir",
                    inclusion=BackupInclusion.DIRECTORY,
                    restore=RestorePolicy.REPLACE_DIRECTORY,
                ),
            )
        )


def test_full_backup_v2_entries_come_from_the_manifest(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    context.settings_store.save(dataclasses.replace(context.settings_store.load(), language="en"))
    context.playback_volumes.set(context.paths.home / "m.mp4", 12)
    (context.paths.covers_dir / "one.png").write_bytes(b"cover")
    _write_icon(tmp_path / "icon.png", 10)
    icon_filename = context.bookmarks.import_icon(tmp_path / "icon.png")
    context.bookmarks.create_bookmark("https://example.com", "Example", icon_filename=icon_filename)

    package = context.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = set(archive.namelist())
    assert manifest["version"] == 2
    assert {
        "manifest.json",
        "library.db",
        "config.json",
        "playback_volumes.json",
        "covers/one.png",
        f"bookmark_icons/{icon_filename}",
    } <= names
    expected = frozenset(
        spec.relative_path
        for spec in full_backup_specs(2)
        if spec.backup_inclusion is BackupInclusion.FILE
    )
    assert expected == {"library.db", "config.json", "playback_volumes.json"}
    assert backup_module.ALLOWED_FULL_BACKUP_ENTRIES == expected


def test_adding_only_a_spec_makes_backup_and_diagnostics_recognize_an_asset(
    tmp_path: Path,
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    (context.paths.data_dir / "notes.json").write_text('{"note": "kept"}', encoding="utf-8")
    (context.paths.data_dir / "scratch.bin").write_bytes(b"scratch")
    notes_spec = UserDataSpec(
        id="notes",
        relative_path="notes.json",
        kind=UserDataKind.FILE,
        is_user_asset=True,
        backup_inclusion=BackupInclusion.FILE,
        restore_policy=RestorePolicy.REPLACE_FILE,
        optional=True,
        sensitivity=Sensitivity.NORMAL,
        cleanup_owner="test-notes",
        validator=user_data_spec("settings").validator,
    )
    scratch_spec = _file_spec(
        "scratch",
        "scratch.bin",
        inclusion=BackupInclusion.EXCLUDED,
        restore=RestorePolicy.IGNORE,
        user_asset=False,
    )
    custom_specs = (*validate_user_data_specs(), notes_spec, scratch_spec)

    package = context.backup_service.backup_full(specs=custom_specs)
    with zipfile.ZipFile(package) as archive:
        names = set(archive.namelist())
    assert "notes.json" in names
    assert "scratch.bin" not in names

    target = bootstrap(tmp_path / "target", console_log=False)
    (target.paths.data_dir / "notes.json").write_text('{"note": "old"}', encoding="utf-8")
    (target.paths.data_dir / "scratch.bin").write_bytes(b"keep-scratch")
    target.backup_service.restore_full_backup(package, specs=custom_specs)
    assert json.loads((target.paths.data_dir / "notes.json").read_text(encoding="utf-8")) == {
        "note": "kept"
    }
    assert (target.paths.data_dir / "scratch.bin").read_bytes() == b"keep-scratch"

    bundle = build_diagnostic_bundle(context, specs=custom_specs)
    combined = b"\n".join(entry.data for entry in bundle.files).decode("utf-8")
    assert "kept" not in combined
    payload = json.loads(bundle.files[0].data.decode("utf-8"))
    entries = {entry["id"]: entry for entry in payload["user_data"]}
    assert entries["notes"]["present"] is True
    assert entries["notes"]["user_asset"] is True
    assert entries["notes"]["backup"] == "file"
    assert entries["scratch"]["present"] is True
    assert entries["scratch"]["backup"] == "excluded"
    assert entries["scratch"]["user_asset"] is False


def test_bookmark_icons_round_trip_through_a_v2_manifest_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backup_module, "FULL_BACKUP_VERSION", 2)
    source = bootstrap(tmp_path / "source", console_log=False)
    _write_icon(tmp_path / "icon.png", 42)
    icon_filename = source.bookmarks.import_icon(tmp_path / "icon.png")
    bookmark = source.bookmarks.create_bookmark(
        "https://example.com/icon", "Icon site", icon_filename=icon_filename
    )
    icon_bytes = source.bookmarks.icon_path(icon_filename).read_bytes()
    assert source.bookmarks.icon_path(icon_filename).parent == user_data_spec(
        "bookmark-icons"
    ).path_for(source.paths)

    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = set(archive.namelist())
    assert manifest["version"] == 2
    assert f"bookmark_icons/{icon_filename}" in names

    target = bootstrap(tmp_path / "target", console_log=False)
    stale = target.paths.data_dir / "bookmark_icons" / "old-icon.png"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"stale")
    result = target.backup_service.restore_full_backup(package)

    assert f"bookmark_icons/{icon_filename}" in result.restored_files
    restored_icon = user_data_spec("bookmark-icons").path_for(target.paths) / icon_filename
    assert restored_icon.read_bytes() == icon_bytes
    assert not stale.exists()
    restored = [entry for entry in target.bookmarks.list_bookmarks() if entry.url == bookmark.url]
    assert len(restored) == 1
    assert restored[0].icon_filename == icon_filename
    assert target.bookmarks.icon_path(restored[0].icon_filename).is_file()


def test_diagnostics_user_data_summary_is_redacted_and_never_leaks_secret_content(
    tmp_path: Path,
) -> None:
    context = _diagnostics_context(tmp_path)
    secret_token = "do-not-leak-this-secret-payload-123456"
    (context.paths.data_dir / "secret_note.txt").write_text(secret_token, encoding="utf-8")
    secret_spec = _file_spec("secret-note", "secret_note.txt", sensitivity=Sensitivity.SECRET)
    custom_specs = (*validate_user_data_specs(), secret_spec)

    bundle = build_diagnostic_bundle(context, specs=custom_specs)
    combined = b"\n".join(entry.data for entry in bundle.files).decode("utf-8")
    assert secret_token not in combined
    assert "hunter2" not in combined
    assert "alice" not in combined
    assert str(context.paths.home) not in combined

    payload = json.loads(bundle.files[0].data.decode("utf-8"))
    assert payload["format_version"] == 1
    entries = {entry["id"]: entry for entry in payload["user_data"]}
    assert set(entries) == {spec.id for spec in custom_specs}
    for entry in entries.values():
        assert "path" not in entry
        assert "relative_path" not in entry
    secret_entry = entries["secret-note"]
    assert secret_entry["sensitivity"] == "secret"
    assert secret_entry["present"] is True
    assert "bytes" not in secret_entry
    assert "files" not in secret_entry
    settings_entry = entries["settings"]
    assert settings_entry["sensitivity"] == "redacted"
    assert settings_entry["present"] is True
    assert "bytes" not in settings_entry
    covers_entry = entries["covers"]
    assert covers_entry["present"] is True
    assert covers_entry["backup"] == "directory"
    assert "files" in covers_entry
    summary = bundle.files[1].data.decode("utf-8")
    assert "user_data.settings: present=True" in summary


def test_bootstrapped_home_only_creates_manifest_declared_data_assets(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    media = context.paths.home / "视频" / "clip.mp4"
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(b"video")
    context.library.scan()
    context.settings_store.save(dataclasses.replace(context.settings_store.load(), language="en"))
    context.playback_volumes.set(media, 30)
    _write_icon(tmp_path / "icon.png", 7)
    icon_filename = context.bookmarks.import_icon(tmp_path / "icon.png")
    context.bookmarks.create_bookmark("https://example.com", "Example", icon_filename=icon_filename)
    context.backup_service.backup_full()
    context.backup_service.export_metadata()

    specs = validate_user_data_specs()
    data_dir = context.paths.data_dir
    undeclared: list[str] = []
    for entry in sorted(data_dir.rglob("*")):
        relative = entry.relative_to(data_dir).as_posix()
        if not any(spec.matches(relative) for spec in specs):
            undeclared.append(relative)
    assert undeclared == [], (
        "新增了未在 media_library.user_data.USER_DATA_SPECS 中声明的持久资产: "
        + ", ".join(undeclared)
    )
    present_ids = {spec.id for spec in specs if spec.path_for(context.paths).exists()}
    assert {
        "library",
        "settings",
        "playback-volumes",
        "covers",
        "bookmark-icons",
        "logs",
        "thumbs",
        "screenshots",
        "backups",
        "exports",
    } <= present_ids


def test_corrupt_manifest_validator_is_wired_into_restore(tmp_path: Path) -> None:
    source = bootstrap(tmp_path / "source", console_log=False)
    (source.paths.data_dir / "settings.json").write_text('{"ok": true}', encoding="utf-8")
    spec = _file_spec(
        "extra-config",
        "settings.json",
        validator=user_data_spec("settings").validator,
    )
    custom_specs = (*validate_user_data_specs(), spec)
    package = source.backup_service.backup_full(specs=custom_specs)

    target = bootstrap(tmp_path / "target", console_log=False)
    (target.paths.data_dir / "settings.json").write_text('{"ok": true}', encoding="utf-8")
    broken = tmp_path / "broken-extra.mlfull.zip"
    broken_bytes = b"not-json"
    with zipfile.ZipFile(package) as reader:
        manifest = json.loads(reader.read("manifest.json"))
        manifest["files"]["settings.json"] = {
            "size": len(broken_bytes),
            "sha256": hashlib.sha256(broken_bytes).hexdigest(),
        }
        with zipfile.ZipFile(broken, "w", zipfile.ZIP_DEFLATED) as writer:
            for info in reader.infolist():
                if info.filename == "manifest.json":
                    writer.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))
                elif info.filename == "settings.json":
                    writer.writestr("settings.json", broken_bytes)
                else:
                    writer.writestr(info.filename, reader.read(info.filename))

    with pytest.raises(BackupError, match="settings.json is invalid"):
        target.backup_service.restore_full_backup(broken, specs=custom_specs)
    assert json.loads((target.paths.data_dir / "settings.json").read_text(encoding="utf-8")) == {
        "ok": True
    }


def test_playback_volumes_round_trip_still_uses_manifest_path(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    media = context.paths.home / "视频" / "clip.mp4"
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(b"video")
    context.playback_volumes.set(media, 45)
    assert user_data_spec("playback-volumes").path_for(context.paths) == (
        context.paths.playback_volumes_path
    )
    store = PlaybackVolumeStore(user_data_spec("playback-volumes").path_for(context.paths))
    assert store.get(media) == 45
