"""Stage 7 P2-3: complete backup packages and metadata JSON import."""

from __future__ import annotations

import dataclasses
import json
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from media_library import backup as backup_module
from media_library.app import bootstrap
from media_library.backup import (
    FULL_BACKUP_FORMAT,
    BackupError,
    BackupService,
)
from media_library.playback.volumes import PlaybackVolumeStore


def _write(path: Path, data: bytes | str = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)


def _world(tmp_path: Path, name: str, folder: str = "星灯物語"):
    home = tmp_path / name
    media = home / "游戏" / folder / "Game.exe"
    _write(media, b"game")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    return context, home, media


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
            data = replace.get(info.filename, reader.read(info.filename))
            writer.writestr(info.filename, data)


def test_full_backup_restores_database_settings_covers_and_volumes_in_isolation(
    tmp_path: Path,
) -> None:
    source, source_home, source_media = _world(tmp_path, "source")
    item = source.library.list_items()[0]
    source.metadata.set_manual_fields(item.id, {"title": "星灯物語 手填"})
    source.settings_store.save(
        dataclasses.replace(source.settings_store.load(), language="en", theme="dark")
    )
    source.playback_volumes.set(source_media, 37)
    _write(source.paths.covers_dir / "manual-1.png", b"cover-source-bytes")
    _write(source.paths.covers_dir / "provider-c.jpg", b"jpg-bytes")

    package = source.backup_service.backup_full()
    assert package.is_file() and package.name.endswith(".mlfull.zip")
    with zipfile.ZipFile(package) as archive:
        names = set(archive.namelist())
        assert "manifest.json" in names
        assert "library.db" in names
        assert "config.json" in names
        assert "playback_volumes.json" in names
        assert {"covers/manual-1.png", "covers/provider-c.jpg"} <= names
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["format"] == FULL_BACKUP_FORMAT
        assert manifest["version"] == 1

    target, target_home, _target_media = _world(tmp_path, "target", folder="旧作品")
    target.settings_store.save(
        dataclasses.replace(target.settings_store.load(), language="zh_CN", theme="default")
    )
    _write(target.paths.covers_dir / "old.png", b"old")
    result = target.backup_service.restore_full_backup(package)

    assert result.schema_version == target.schema_version
    assert result.safety_backup.is_file()
    restored_items = target.library.list_items()
    assert any(item.name == "星灯物語" for item in restored_items)
    restored = dataclasses.asdict(target.settings_store.load())
    assert restored["language"] == "en" and restored["theme"] == "dark"
    assert (target.paths.covers_dir / "manual-1.png").read_bytes() == b"cover-source-bytes"
    assert (target.paths.covers_dir / "provider-c.jpg").read_bytes() == b"jpg-bytes"
    assert not (target.paths.covers_dir / "old.png").exists()
    volumes = PlaybackVolumeStore(target.paths.playback_volumes_path)
    assert volumes.get(source_media) == 37
    # The safety package is itself a valid full backup of the pre-restore state.
    with zipfile.ZipFile(result.safety_backup) as safety:
        assert "manifest.json" in safety.namelist()
        assert "covers/old.png" in safety.namelist()


def test_full_backup_creation_enforces_the_restore_entry_limit(tmp_path: Path, monkeypatch) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    _write(source.paths.covers_dir / "a.jpg", b"a")
    _write(source.paths.covers_dir / "b.jpg", b"b")
    monkeypatch.setattr(backup_module, "MAX_FULL_BACKUP_ENTRIES", 3)

    with pytest.raises(BackupError, match="too many entries"):
        source.backup_service.backup_full()

    assert list(source.backup_service.backups_dir.glob("*.mlfull.zip")) == []


def test_full_backup_creation_enforces_the_restore_size_limit(tmp_path: Path, monkeypatch) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    monkeypatch.setattr(backup_module, "MAX_FULL_BACKUP_UNCOMPRESSED_BYTES", 1)

    with pytest.raises(BackupError, match="too large to restore"):
        source.backup_service.backup_full()

    assert list(source.backup_service.backups_dir.glob("*.mlfull.zip")) == []


def test_full_restore_rejects_wrong_version_missing_or_corrupt_files_without_touching_data(
    tmp_path: Path,
) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    _write(source.paths.covers_dir / "manual-1.png", b"cover-source-bytes")
    package = source.backup_service.backup_full()

    target, _home, _media = _world(tmp_path, "target", folder="保留作品")
    before = [item.name for item in target.library.list_items()]
    target.settings_store.save(
        dataclasses.replace(target.settings_store.load(), language="zh_CN", theme="default")
    )
    _write(target.paths.covers_dir / "keep.png", b"keep")
    service: BackupService = target.backup_service

    wrong_version = tmp_path / "wrong-version.mlfull.zip"
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    manifest["version"] = 99
    _rewrite_zip(
        package,
        wrong_version,
        replace={"manifest.json": json.dumps(manifest).encode("utf-8")},
    )
    with pytest.raises(BackupError, match="version"):
        service.restore_full_backup(wrong_version)

    missing = tmp_path / "missing-cover.mlfull.zip"
    _rewrite_zip(package, missing, drop={"covers/manual-1.png"})
    with pytest.raises(BackupError, match="missing covers/manual-1.png"):
        service.restore_full_backup(missing)

    corrupt = tmp_path / "corrupt-cover.mlfull.zip"
    _rewrite_zip(
        package,
        corrupt,
        replace={"covers/manual-1.png": b"corrupted-bytes!"},
    )
    with pytest.raises(BackupError, match="mismatch|damaged"):
        service.restore_full_backup(corrupt)

    not_zip = tmp_path / "not-a-zip.mlfull.zip"
    not_zip.write_text("plain text", encoding="utf-8")
    with pytest.raises(BackupError):
        service.restore_full_backup(not_zip)

    assert [item.name for item in target.library.list_items()] == before
    assert target.settings_store.load().language == "zh_CN"
    assert (target.paths.covers_dir / "keep.png").read_bytes() == b"keep"


def test_full_restore_rejects_oversized_manifest_without_touching_data(
    tmp_path: Path, monkeypatch
) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    _write(source.paths.covers_dir / "manual-1.png", b"cover-source-bytes")
    package = source.backup_service.backup_full()

    target, _home, _media = _world(tmp_path, "target", folder="保留作品")
    before_titles = [item.name for item in target.library.list_items()]
    target.settings_store.save(
        dataclasses.replace(target.settings_store.load(), language="zh_CN", theme="default")
    )
    _write(target.paths.covers_dir / "keep.png", b"keep")

    monkeypatch.setattr(backup_module, "MAX_FULL_BACKUP_MANIFEST_BYTES", 16)
    with pytest.raises(BackupError, match="manifest is too large"):
        target.backup_service.restore_full_backup(package)

    assert [item.name for item in target.library.list_items()] == before_titles
    assert target.settings_store.load().language == "zh_CN"
    assert (target.paths.covers_dir / "keep.png").read_bytes() == b"keep"


def test_full_restore_rejects_too_many_archive_entries(tmp_path: Path, monkeypatch) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        entry_count = len(archive.infolist())
    assert entry_count >= 2

    target, _home, _media = _world(tmp_path, "target", folder="保留作品")
    before_titles = [item.name for item in target.library.list_items()]
    monkeypatch.setattr(backup_module, "MAX_FULL_BACKUP_ENTRIES", entry_count - 1)
    with pytest.raises(BackupError, match="too many entries"):
        target.backup_service.restore_full_backup(package)
    assert [item.name for item in target.library.list_items()] == before_titles


def test_full_restore_rejects_total_uncompressed_size(tmp_path: Path, monkeypatch) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    _write(source.paths.covers_dir / "manual-1.png", b"cover-source-bytes")
    package = source.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    total_size = sum(int(info["size"]) for info in manifest["files"].values())
    assert total_size > 0

    target, _home, _media = _world(tmp_path, "target", folder="保留作品")
    before_titles = [item.name for item in target.library.list_items()]
    monkeypatch.setattr(backup_module, "MAX_FULL_BACKUP_UNCOMPRESSED_BYTES", total_size - 1)
    with pytest.raises(BackupError, match="too large to restore"):
        target.backup_service.restore_full_backup(package)
    assert [item.name for item in target.library.list_items()] == before_titles


def test_full_restore_rejects_windows_drive_colon_and_nested_paths(tmp_path: Path) -> None:
    source, _source_home, _source_media = _world(tmp_path, "source")
    _write(source.paths.covers_dir / "cover.png", b"cover")
    package = source.backup_service.backup_full()
    target, _target_home, _target_media = _world(tmp_path, "target")
    with zipfile.ZipFile(package) as archive:
        original_manifest = json.loads(archive.read("manifest.json"))

    for index, bad_name in enumerate(
        ("C:/escape.png", "covers/evil:stream.png", "covers/nested/cover.png")
    ):
        manifest = json.loads(json.dumps(original_manifest))
        manifest["files"][bad_name] = {"size": 0, "sha256": "0" * 64}
        bad_package = tmp_path / f"bad-path-{index}.mlfull.zip"
        _rewrite_zip(
            package,
            bad_package,
            replace={"manifest.json": json.dumps(manifest).encode("utf-8")},
        )
        with pytest.raises(BackupError, match="unsafe|unexpected"):
            target.backup_service.restore_full_backup(bad_package)


def _metadata_payload(context, item, fields: list[dict], *, extra_items: list[dict] | None = None):
    with closing(context.database.connect()) as connection:
        root = connection.execute(
            "SELECT id, category, volume_serial, relative_path FROM library_roots WHERE id = ?",
            (item.root_id,),
        ).fetchone()
    rows = [
        {
            "id": item.id,
            "root_id": item.root_id,
            "relative_path": item.relative_path,
            "name": item.name,
            "category": item.category,
        }
    ]
    if extra_items:
        rows.extend(extra_items)
    return {
        "format": "media-library-metadata",
        "version": 2,
        "exported_at": "2026-12-22T00:00:00+00:00",
        "tables": {
            "library_roots": [
                {
                    "id": root["id"],
                    "category": root["category"],
                    "volume_serial": root["volume_serial"],
                    "relative_path": root["relative_path"],
                }
            ],
            "library_items": rows,
            "item_metadata_fields": fields,
        },
    }


def test_metadata_json_import_previews_conflicts_and_never_overwrites_manual_fields(
    tmp_path: Path,
) -> None:
    context, _home, _media = _world(tmp_path, "world")
    item = context.library.list_items()[0]
    context.metadata.set_manual_fields(item.id, {"title": "当前手填标题"})
    payload = _metadata_payload(
        context,
        item,
        [
            {
                "item_id": item.id,
                "field": "title",
                "origin": "manual",
                "value": "导入的旧标题",
                "updated_at": "2025-01-01T00:00:00+00:00",
            },
            {
                "item_id": item.id,
                "field": "creator",
                "origin": "provider",
                "value": "Studio X",
                "provider_id": "steam",
                "updated_at": "2025-01-01T00:00:00+00:00",
            },
            {
                "item_id": item.id,
                "field": "description",
                "origin": "local",
                "value": "本地说明",
                "updated_at": "2025-01-01T00:00:00+00:00",
            },
        ],
        extra_items=[
            {
                "id": 9999,
                "root_id": 9999,
                "relative_path": "不存在/路径",
                "name": "Missing",
                "category": "games",
            }
        ],
    )
    payload["tables"]["item_metadata_fields"].append(
        {
            "item_id": 9999,
            "field": "title",
            "origin": "manual",
            "value": "ignored",
            "updated_at": "2025-01-01T00:00:00+00:00",
        }
    )
    source = tmp_path / "metadata.json"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    preview = context.backup_service.preview_metadata_import(source)
    assert preview.matched_items == 1
    assert preview.unmatched_items == 1
    assert preview.new_fields == 2
    assert preview.updated_fields == 0
    assert preview.unchanged_fields == 0
    assert len(preview.conflicts) == 1
    conflict = preview.conflicts[0]
    assert (conflict.field, conflict.current_value, conflict.incoming_value) == (
        "title",
        "当前手填标题",
        "导入的旧标题",
    )

    result = context.backup_service.import_metadata(source)
    assert result.applied_fields == 2
    assert result.skipped_conflicts == 1
    assert result.changed_item_ids == (item.id,)
    with closing(context.database.connect()) as connection:
        rows = {
            (row["field"], row["origin"]): row["value"]
            for row in connection.execute(
                "SELECT field, origin, value FROM item_metadata_fields WHERE item_id = ?",
                (item.id,),
            )
        }
    assert rows[("title", "manual")] == "当前手填标题"
    assert rows[("creator", "provider")] == "Studio X"
    assert rows[("description", "local")] == "本地说明"
    # The search index is refreshed for imported provider metadata.
    assert context.library.list_items("all", "Studio")[0].id == item.id

    # Updating an existing non-manual value is previewed as an update.
    for field in payload["tables"]["item_metadata_fields"]:
        if field["field"] == "creator":
            field["value"] = "Studio Y"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    second = context.backup_service.preview_metadata_import(source)
    assert second.updated_fields == 1
    assert second.new_fields == 0
    assert second.conflicts[0].field == "title"
    again = context.backup_service.import_metadata(source)
    assert again.applied_fields == 1 and again.skipped_conflicts == 1
    with closing(context.database.connect()) as connection:
        creator = connection.execute(
            "SELECT value FROM item_metadata_fields "
            "WHERE item_id = ? AND field = 'creator' AND origin = 'provider'",
            (item.id,),
        ).fetchone()
        manual = connection.execute(
            "SELECT value FROM item_metadata_fields "
            "WHERE item_id = ? AND field = 'title' AND origin = 'manual'",
            (item.id,),
        ).fetchone()
    assert creator["value"] == "Studio Y" and manual["value"] == "当前手填标题"


def test_exported_metadata_json_round_trips_without_conflicts_and_bad_json_is_rejected(
    tmp_path: Path,
) -> None:
    context, _home, _media = _world(tmp_path, "world")
    item = context.library.list_items()[0]
    context.metadata.set_manual_fields(item.id, {"title": "导出标题"})
    exported = context.backup_service.export_metadata()
    preview = context.backup_service.preview_metadata_import(exported)
    assert preview.matched_items >= 1
    assert preview.new_fields == 0 and preview.updated_fields == 0
    assert preview.conflicts == ()

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(BackupError, match="Could not read metadata JSON"):
        context.backup_service.preview_metadata_import(bad)
    right_shape = tmp_path / "wrong.json"
    right_shape.write_text(
        json.dumps({"format": "other", "version": 2, "tables": {}}), encoding="utf-8"
    )
    with pytest.raises(BackupError, match="not a Media Library metadata export"):
        context.backup_service.import_metadata(right_shape)
