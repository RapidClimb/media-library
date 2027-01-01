"""D2: full backup v2 includes bookmark icons and is verified at creation time."""

from __future__ import annotations

import dataclasses
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from media_library import backup as backup_module
from media_library.app import bootstrap
from media_library.backup import FULL_BACKUP_FORMAT, BackupError, BackupService
from media_library.user_data import user_data_spec


def _write(path: Path, data: bytes | str = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def _world(tmp_path: Path, name: str, folder: str = "星灯物語"):
    home = tmp_path / name
    media = home / "游戏" / folder / "Game.exe"
    _write(media, b"game")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    return context


def _rewrite_zip(
    source: Path,
    destination: Path,
    *,
    replace: dict[str, bytes] | None = None,
    drop: set[str] | None = None,
) -> None:
    replace = replace or {}
    drop = drop or set()
    with (
        zipfile.ZipFile(source) as reader,
        zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as writer,
    ):
        for info in reader.infolist():
            if info.filename in drop:
                continue
            writer.writestr(info.filename, replace.get(info.filename, reader.read(info.filename)))


def _icon(tmp_path: Path, seed: int = 7) -> Path:
    path = tmp_path / f"icon-{seed}.png"
    Image.new("RGB", (32, 32), (seed, 120, 200)).save(path)
    return path


def test_full_backup_v2_includes_bookmark_icons_and_replaces_stale_icons(
    tmp_path: Path,
) -> None:
    source = _world(tmp_path, "source")
    icon_filename = source.bookmarks.import_icon(_icon(tmp_path))
    source.bookmarks.create_bookmark(
        "https://example.com/icons", "Icon site", icon_filename=icon_filename
    )
    icon_bytes = source.bookmarks.icon_path(icon_filename).read_bytes()

    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = set(archive.namelist())
    assert manifest["format"] == FULL_BACKUP_FORMAT
    assert manifest["version"] == 2
    assert f"bookmark_icons/{icon_filename}" in names

    target = _world(tmp_path, "target", folder="旧作品")
    stale = user_data_spec("bookmark-icons").path_for(target.paths) / "old-icon.png"
    _write(stale, b"old-icon")
    result = target.backup_service.restore_full_backup(package)

    assert f"bookmark_icons/{icon_filename}" in result.restored_files
    restored_icon = user_data_spec("bookmark-icons").path_for(target.paths) / icon_filename
    assert restored_icon.read_bytes() == icon_bytes
    assert not stale.exists()


def test_full_backup_v2_restore_with_no_icons_clears_target_icon_directory(
    tmp_path: Path,
) -> None:
    source = _world(tmp_path, "source")
    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["version"] == 2

    target = _world(tmp_path, "target", folder="旧作品")
    stale = user_data_spec("bookmark-icons").path_for(target.paths) / "stale.png"
    _write(stale, b"stale")
    target.backup_service.restore_full_backup(package)

    assert not stale.exists()
    assert list(user_data_spec("bookmark-icons").path_for(target.paths).iterdir()) == []


def test_full_backup_settings_snapshot_strips_legacy_secrets(tmp_path: Path) -> None:
    source = _world(tmp_path, "source")
    source.paths.settings_path.write_text(
        json.dumps(
            {
                "schema_version": 13,
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": "http://alice:hunter2@proxy.local:8080",
                "tmdb_api_key": "LEGACY-TMDB-SECRET",
            }
        ),
        encoding="utf-8",
    )

    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        saved = json.loads(archive.read("config.json"))
    assert saved["proxy_url"] == "http://proxy.local:8080"
    assert "tmdb_api_key" not in saved
    assert "LEGACY-TMDB-SECRET" not in json.dumps(saved)
    assert "hunter2" not in json.dumps(saved)

    # A malformed proxy URL can still carry userinfo; omit it from the backup.
    source.paths.settings_path.write_text(
        json.dumps(
            {
                "schema_version": 13,
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": "http://alice:hunter2@proxy.local:99999",
            }
        ),
        encoding="utf-8",
    )
    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        saved = json.loads(archive.read("config.json"))
    assert saved["proxy_url"] == ""
    assert "alice" not in json.dumps(saved)
    assert "hunter2" not in json.dumps(saved)


def test_full_backup_creation_rejects_corrupt_config_and_playback_volumes(
    tmp_path: Path,
) -> None:
    source = _world(tmp_path, "source")
    backups_dir = source.backup_service.backups_dir

    source.settings_store.save(dataclasses.replace(source.settings_store.load(), language="en"))
    source.paths.settings_path.write_text("{broken", encoding="utf-8")
    with pytest.raises(BackupError, match="config.json is invalid"):
        source.backup_service.backup_full()
    assert list(backups_dir.glob("*.mlfull.zip")) == []
    assert list(backups_dir.glob(".*.tmp")) == []

    source.paths.settings_path.unlink()
    source.paths.playback_volumes_path.parent.mkdir(parents=True, exist_ok=True)
    source.paths.playback_volumes_path.write_text('{"volumes": []}', encoding="utf-8")
    with pytest.raises(BackupError, match="playback_volumes.json is invalid"):
        source.backup_service.backup_full()
    assert list(backups_dir.glob("*.mlfull.zip")) == []
    assert list(backups_dir.glob(".*.tmp")) == []

    source.paths.playback_volumes_path.write_text(
        json.dumps({"version": 2, "volumes": {}}), encoding="utf-8"
    )
    with pytest.raises(BackupError, match="playback_volumes.json is invalid"):
        source.backup_service.backup_full()
    assert list(backups_dir.glob("*.mlfull.zip")) == []
    assert list(backups_dir.glob(".*.tmp")) == []


def test_full_backup_creation_rejects_an_oversized_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _world(tmp_path, "source")
    monkeypatch.setattr(backup_module, "MAX_FULL_BACKUP_MANIFEST_BYTES", 16)
    with pytest.raises(BackupError, match="manifest is too large"):
        source.backup_service.backup_full()
    assert list(source.backup_service.backups_dir.glob("*.mlfull.zip")) == []
    assert list(source.backup_service.backups_dir.glob(".*.tmp")) == []


def test_backup_creation_writes_only_from_the_fixed_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _world(tmp_path, "source")
    source.settings_store.save(
        dataclasses.replace(source.settings_store.load(), language="en", theme="dark")
    )
    source.playback_volumes.set(tmp_path / "source" / "游戏" / "星灯物語" / "Game.exe", 41)
    _write(source.paths.covers_dir / "cover.png", b"snapshot-cover")
    original_validate = BackupService._validate_full_manifest
    mutated = False

    def mutate_live_after_manifest(manifest, *, specs=None):
        nonlocal mutated
        result = original_validate(manifest, specs=specs)
        if not mutated:
            mutated = True
            source.settings_store.save(
                dataclasses.replace(source.settings_store.load(), language="zh_CN", theme="default")
            )
            _write(source.paths.covers_dir / "cover.png", b"mutated-after-snapshot")
        return result

    monkeypatch.setattr(
        BackupService, "_validate_full_manifest", staticmethod(mutate_live_after_manifest)
    )
    package = source.backup_service.backup_full()
    assert mutated is True

    target = _world(tmp_path, "target", folder="旧作品")
    target.backup_service.restore_full_backup(package)
    restored = dataclasses.asdict(target.settings_store.load())
    assert restored["language"] == "en" and restored["theme"] == "dark"
    assert (target.paths.covers_dir / "cover.png").read_bytes() == b"snapshot-cover"


def test_written_package_verification_detects_changed_member(
    tmp_path: Path,
) -> None:
    source = _world(tmp_path, "source")
    _write(source.paths.covers_dir / "cover.png", b"good-cover")
    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest_bytes = archive.read("manifest.json")
        manifest = json.loads(manifest_bytes)
    corrupt = tmp_path / "corrupt-written.mlfull.zip"
    _rewrite_zip(package, corrupt, replace={"covers/cover.png": b"evil-cover"})
    with pytest.raises(BackupError, match="verification failed"):
        backup_module._verify_written_package(corrupt, manifest_bytes, manifest)


def test_v1_backup_still_restores_without_requiring_bookmark_icons(
    tmp_path: Path,
) -> None:
    source = _world(tmp_path, "source")
    source.settings_store.save(dataclasses.replace(source.settings_store.load(), language="en"))
    _write(source.paths.covers_dir / "cover.png", b"v1-cover")
    v2_package = source.backup_service.backup_full()

    v1_package = tmp_path / "legacy-v1.mlfull.zip"
    with zipfile.ZipFile(v2_package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        manifest["version"] = 1
        manifest["files"] = {
            name: info
            for name, info in manifest["files"].items()
            if not name.startswith("bookmark_icons/")
        }
        with zipfile.ZipFile(v1_package, "w", zipfile.ZIP_DEFLATED) as writer:
            writer.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))
            for name in manifest["files"]:
                writer.writestr(name, archive.read(name))

    target = _world(tmp_path, "target", folder="旧作品")
    target.settings_store.save(
        dataclasses.replace(target.settings_store.load(), language="zh_CN", theme="default")
    )
    existing_icon = user_data_spec("bookmark-icons").path_for(target.paths) / "keep.png"
    _write(existing_icon, b"existing-icon")
    result = target.backup_service.restore_full_backup(v1_package)

    assert "bookmark_icons/keep.png" not in result.restored_files
    restored = dataclasses.asdict(target.settings_store.load())
    assert restored["language"] == "en"
    assert (target.paths.covers_dir / "cover.png").read_bytes() == b"v1-cover"
    assert existing_icon.read_bytes() == b"existing-icon"


def test_v2_restore_rejects_unexpected_bookmark_icon_paths_before_touching_data(
    tmp_path: Path,
) -> None:
    source = _world(tmp_path, "source")
    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    manifest["files"]["bookmark_icons/nested/evil.png"] = {"size": 0, "sha256": "0" * 64}
    bad = tmp_path / "bad-icon-path.mlfull.zip"
    _rewrite_zip(package, bad, replace={"manifest.json": json.dumps(manifest).encode("utf-8")})
    target = _world(tmp_path, "target", folder="保留作品")
    before = [item.name for item in target.library.list_items()]
    with pytest.raises(BackupError, match="unexpected path"):
        target.backup_service.restore_full_backup(bad)
    assert [item.name for item in target.library.list_items()] == before
