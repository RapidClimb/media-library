"""N-11: read-only portable metadata package export (XMP sidecars + manifest)."""

from __future__ import annotations

import hashlib
import json
import stat
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from media_library import __version__
from media_library.app import bootstrap
from media_library.backup import BackupError
from media_library.portable_metadata import (
    PORTABLE_EXPORT_FORMAT,
    PORTABLE_EXPORT_VERSION,
)

NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "ml": "https://media-library.app/ns/1.0/",
}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _insert_nested_item(
    context,
    root_id: int,
    relative_path: str,
    *,
    name: str,
    title: str,
    kind: str = "png",
    category: str = "images",
) -> int:
    connection = context.database.connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind,
                size_bytes, modified_ns, is_missing, indexed_at, rating
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0)
            """,
            (
                root_id,
                relative_path,
                name,
                title,
                category,
                kind,
                len(b"nested"),
                1,
                "2026-12-25T00:00:00+00:00",
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)
    finally:
        connection.close()


def _images_root_id(context) -> int:
    connection = context.database.connect()
    try:
        return int(
            connection.execute(
                "SELECT id FROM library_roots WHERE category = 'images' ORDER BY id LIMIT 1"
            ).fetchone()[0]
        )
    finally:
        connection.close()


def _world(tmp_path: Path):
    home = tmp_path / "home"
    root_dir = home / "图片"
    _write(root_dir / "照片 1.png", b"png-one")
    _write(root_dir / "second.jpg", b"jpg-two")
    nested_source = root_dir / "相册 一" / "照片 2.png"
    _write(nested_source, b"png-two")
    context = bootstrap(home, console_log=False)
    context.library.scan(["images"])
    root_id = _images_root_id(context)
    nested_id = _insert_nested_item(
        context,
        root_id,
        "相册 一/照片 2.png",
        name="照片 2.png",
        title="照片 2",
    )
    return context, root_dir, nested_id


def _xmp(text: str) -> ET.Element:
    assert text.startswith('<?xpacket begin="\ufeff"')
    assert text.rstrip().endswith('<?xpacket end="w"?>')
    return ET.fromstring(text)


def _desc(root: ET.Element) -> ET.Element:
    description = root.find("./rdf:RDF/rdf:Description", NS)
    assert description is not None
    return description


def _alt_text(description: ET.Element, tag: str) -> str | None:
    item = description.find(f"./dc:{tag}/rdf:Alt/rdf:li", NS)
    if item is None:
        return None
    assert item.get(XML_LANG) == "x-default"
    return item.text or ""


def _seq_texts(description: ET.Element, tag: str) -> list[str]:
    return [item.text or "" for item in description.findall(f"./dc:{tag}/rdf:Seq/rdf:li", NS)]


def _bag_texts(description: ET.Element, tag: str) -> list[str]:
    return [item.text or "" for item in description.findall(f"./dc:{tag}/rdf:Bag/rdf:li", NS)]


def _tree_fingerprint(root_dir: Path) -> dict[str, tuple[int, int, bytes]]:
    result: dict[str, tuple[int, int, bytes]] = {}
    for path in sorted(root_dir.rglob("*")):
        if path.is_file():
            info = path.stat()
            result[path.relative_to(root_dir).as_posix()] = (
                info.st_size,
                info.st_mtime_ns,
                path.read_bytes(),
            )
    return result


def test_directory_export_mirrors_tree_and_writes_confirmed_fields_to_xmp(
    tmp_path: Path,
) -> None:
    context, root_dir, nested_id = _world(tmp_path)
    context.metadata.set_manual_fields(
        nested_id,
        {
            "title": "星灯 物語 <&>",
            "description": '第一行 <备注> & "引用"\n第二行',
            "creator": "社团 & <A>",
            "original_title": "原題 オリジナル",
            "release_date": "2026-12-25",
            "artists": "歌手 A / 歌手 B",
            "voice_actors": "声優 B",
        },
    )
    tag_one = context.tags.create_tag("Favorite", "highlights")
    tag_two = context.tags.create_tag("日本語 タグ", "highlights")
    context.tags.set_manual_tags(nested_id, [tag_one.id, tag_two.id])
    context.library.set_rating(nested_id, 4)
    before = _tree_fingerprint(root_dir)

    result = context.backup_service.export_portable_metadata()

    assert result.archive is False
    assert result.package.is_dir()
    assert result.package.parent == context.paths.data_dir / "exports"
    assert result.package.name.startswith("metadata-package-")
    assert result.skipped == 0
    assert result.items == 4
    assert result.sidecars == 4
    manifest = json.loads((result.package / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format"] == PORTABLE_EXPORT_FORMAT
    assert manifest["version"] == PORTABLE_EXPORT_VERSION
    assert manifest["app_version"] == __version__
    assert manifest["sidecar_suffix"] == ".xmp"
    assert manifest["roots"] == [
        {
            "folder": "图片",
            "category": "images",
            "volume_serial": manifest["roots"][0]["volume_serial"],
            "relative_path": manifest["roots"][0]["relative_path"],
            "item_count": 4,
        }
    ]
    assert "title" in manifest["fields"]
    assert {"rating", "tags", "description"} <= set(manifest["fields"])
    entries = {entry["relative_path"]: entry for entry in manifest["items"]}
    assert set(entries) == {"照片 1.png", "second.jpg", "相册 一", "相册 一/照片 2.png"}
    nested = entries["相册 一/照片 2.png"]
    assert nested["sidecar"] == "图片/相册 一/照片 2.png.xmp"
    assert nested["root_folder"] == "图片"
    assert nested["category"] == "images"
    assert nested["kind"] == "png"
    assert nested["fields"] == list(manifest["fields"])
    sidecar_path = result.package / nested["sidecar"]
    raw = sidecar_path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == nested["sha256"]
    assert len(raw) == nested["size"]

    description = _desc(_xmp(raw.decode("utf-8")))
    assert _alt_text(description, "title") == "星灯 物語 <&>"
    assert _alt_text(description, "description") == '第一行 <备注> & "引用"\n第二行'
    assert _seq_texts(description, "creator") == ["社团 & <A>"]
    assert _seq_texts(description, "date") == ["2026-12-25"]
    assert _bag_texts(description, "subject") == ["Favorite", "日本語 タグ"]
    assert description.findtext("./xmp:Rating", namespaces=NS) == "4"
    assert description.findtext("./ml:originalTitle", namespaces=NS) == "原題 オリジナル"
    assert description.findtext("./ml:artists", namespaces=NS) == "歌手 A / 歌手 B"
    assert description.findtext("./ml:voiceActors", namespaces=NS) == "声優 B"

    # Only export copies are written: no source file is touched, no sidecar lands beside media.
    assert _tree_fingerprint(root_dir) == before
    assert list(root_dir.rglob("*.xmp")) == []
    assert list(result.package.rglob("*.png")) == []
    assert list(result.package.rglob("*.jpg")) == []


def test_zip_export_is_utf8_safe_unique_and_self_consistent(tmp_path: Path) -> None:
    context, root_dir, nested_id = _world(tmp_path)
    context.metadata.set_manual_fields(nested_id, {"title": "压缩包标题"})
    before = _tree_fingerprint(root_dir)
    memory_before = stat.S_IMODE((root_dir / "照片 1.png").stat().st_mode)

    first = context.backup_service.export_portable_metadata(archive=True)
    second = context.backup_service.export_portable_metadata(archive=True)

    assert first.archive is True and first.package.is_file()
    assert first.package.suffix == ".zip"
    assert first.package.parent == context.paths.data_dir / "exports"
    assert first.package != second.package
    assert sorted(path.name for path in first.package.parent.iterdir()) == sorted(
        [first.package.name, second.package.name]
    )
    with zipfile.ZipFile(first.package) as archive:
        names = set(archive.namelist())
        assert names == {
            "manifest.json",
            "图片/照片 1.png.xmp",
            "图片/second.jpg.xmp",
            "图片/相册 一.xmp",
            "图片/相册 一/照片 2.png.xmp",
        }
        unicode_entry = archive.getinfo("图片/相册 一/照片 2.png.xmp")
        assert unicode_entry.flag_bits & 0x800
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        nested = next(
            entry for entry in manifest["items"] if entry["relative_path"] == "相册 一/照片 2.png"
        )
        data = archive.read(nested["sidecar"])
        assert hashlib.sha256(data).hexdigest() == nested["sha256"]
        description = _desc(_xmp(data.decode("utf-8")))
        assert _alt_text(description, "title") == "压缩包标题"
        assert description.find("./dc:description", NS) is None
        assert description.find("./dc:subject", NS) is None
        assert description.find("./xmp:Rating", NS) is None
    assert _tree_fingerprint(root_dir) == before
    assert stat.S_IMODE((root_dir / "照片 1.png").stat().st_mode) == memory_before
    assert list(root_dir.rglob("*.xmp")) == []

    custom = context.backup_service.export_portable_metadata(
        tmp_path / "nested" / "custom.zip", archive=True
    )
    assert custom.package == tmp_path / "nested" / "custom.zip"
    assert custom.package.is_file()


def test_unconfirmed_fields_are_omitted_and_unsafe_paths_are_skipped(tmp_path: Path) -> None:
    home = tmp_path / "home"
    root_dir = home / "图片"
    _write(root_dir / "plain.png", b"plain")
    _write(root_dir / "相册 二" / "安全 照片.png", b"safe")
    context = bootstrap(home, console_log=False)
    context.library.scan(["images"])
    root_id = _images_root_id(context)
    bad_paths = [
        "../escape.png",
        "..\\escape2.png",
        "/绝对/evil.png",
        "C:/drive/evil.png",
        "good/../../escape3.png",
    ]
    for index, relative in enumerate(bad_paths):
        _insert_nested_item(
            context,
            root_id,
            relative,
            name=f"bad{index}.png",
            title=f"bad{index}",
        )
    good_id = _insert_nested_item(
        context,
        root_id,
        "相册 二/安全 照片.png",
        name="安全 照片.png",
        title="安全 照片",
    )
    before = _tree_fingerprint(root_dir)

    result = context.backup_service.export_portable_metadata(
        tmp_path / "unsafe-package", archive=False
    )

    manifest = json.loads((result.package / "manifest.json").read_text(encoding="utf-8"))
    assert result.skipped == len(bad_paths)
    assert len(manifest["skipped"]) == len(bad_paths)
    assert all(entry["item_id"] > 0 and entry["reason"] for entry in manifest["skipped"])
    assert {entry["relative_path"] for entry in manifest["items"]} == {
        "plain.png",
        "相册 二",
        "相册 二/安全 照片.png",
    }
    assert not (tmp_path / "escape.png.xmp").exists()
    assert not (tmp_path / "escape2.png.xmp").exists()
    assert not (tmp_path / "escape3.png.xmp").exists()
    assert not (tmp_path / "绝对").exists()
    assert not (tmp_path / "drive").exists()
    assert list(root_dir.rglob("*.xmp")) == []
    assert _tree_fingerprint(root_dir) == before

    plain = next(entry for entry in manifest["items"] if entry["relative_path"] == "plain.png")
    plain_xmp = _xmp((result.package / plain["sidecar"]).read_text(encoding="utf-8"))
    plain_desc = _desc(plain_xmp)
    assert _alt_text(plain_desc, "title") == "plain"
    assert plain["fields"] == ["title"]
    for missing in ("dc:description", "dc:subject", "dc:creator", "dc:date", "xmp:Rating"):
        assert plain_desc.find(f"./{missing}", NS) is None
    assert plain_desc.find("./ml:originalTitle", NS) is None
    assert plain_desc.find("./ml:artists", NS) is None
    assert plain_desc.find("./ml:voiceActors", NS) is None

    good = next(
        entry for entry in manifest["items"] if entry["relative_path"] == "相册 二/安全 照片.png"
    )
    assert good["sidecar"] == "图片/相册 二/安全 照片.png.xmp"
    good_xmp = _xmp((result.package / good["sidecar"]).read_text(encoding="utf-8"))
    assert _alt_text(_desc(good_xmp), "title") == "安全 照片"
    assert good["fields"] == ["title"]
    # No empty/unconfirmed fields are written even though the title is always exported.
    assert good_id > 0


def test_duplicate_root_folder_names_are_disambiguated(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _write(home / "图片" / "第一.png", b"one")
    other_root = tmp_path / "其他" / "图片"
    _write(other_root / "第二.png", b"two")
    context = bootstrap(home, console_log=False)
    context.library.add_root("images", other_root)
    context.library.scan(["images"])
    before_home = _tree_fingerprint(home / "图片")
    before_other = _tree_fingerprint(other_root)

    result = context.backup_service.export_portable_metadata(tmp_path / "dupe-roots", archive=False)

    manifest = json.loads((result.package / "manifest.json").read_text(encoding="utf-8"))
    folders = [entry["folder"] for entry in manifest["roots"]]
    assert len(folders) == 2
    assert len({folder.casefold() for folder in folders}) == 2
    assert folders == ["图片", "图片-2"]
    sidecars = {entry["relative_path"]: entry["sidecar"] for entry in manifest["items"]}
    assert sidecars["第一.png"].startswith("图片/")
    assert sidecars["第二.png"].startswith("图片-2/")
    for sidecar in sidecars.values():
        text = (result.package / sidecar).read_text(encoding="utf-8")
        _xmp(text)
    assert _tree_fingerprint(home / "图片") == before_home
    assert _tree_fingerprint(other_root) == before_other


def test_existing_destination_and_bad_packages_are_rejected_without_changes(tmp_path: Path) -> None:
    context, _root_dir, _nested_id = _world(tmp_path)
    existing_zip = tmp_path / "exists.zip"
    existing_zip.write_bytes(b"keep-zip")
    with pytest.raises(BackupError):
        context.backup_service.export_portable_metadata(existing_zip, archive=True)
    assert existing_zip.read_bytes() == b"keep-zip"

    existing_dir = tmp_path / "exists-dir"
    existing_dir.mkdir()
    (existing_dir / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(BackupError):
        context.backup_service.export_portable_metadata(existing_dir, archive=False)
    assert (existing_dir / "keep.txt").read_text(encoding="utf-8") == "keep"

    not_json = tmp_path / "broken.json"
    not_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(BackupError):
        context.backup_service.preview_metadata_import(not_json)
    wrong_format = tmp_path / "wrong.json"
    wrong_format.write_text(json.dumps({"format": "other", "version": 2}), encoding="utf-8")
    with pytest.raises(BackupError):
        context.backup_service.import_metadata(wrong_format)
    bad_full = tmp_path / "bad.mlfull.zip"
    bad_full.write_bytes(b"not a zip")
    with pytest.raises(BackupError):
        context.backup_service.restore_full_backup(bad_full)


def test_metadata_json_conflict_preview_and_manual_priority_stay_intact(tmp_path: Path) -> None:
    context, _root_dir, nested_id = _world(tmp_path)
    context.metadata.set_manual_fields(nested_id, {"title": "旧手填标题"})
    exported = context.backup_service.export_metadata()
    context.metadata.set_manual_fields(nested_id, {"title": "新手填标题"})

    preview = context.backup_service.preview_metadata_import(exported)

    conflict = next(item for item in preview.conflicts if item.item_id == nested_id)
    assert conflict.field == "title"
    assert conflict.current_origin == "manual"
    assert conflict.current_value == "新手填标题"
    assert conflict.incoming_value == "旧手填标题"
    result = context.backup_service.import_metadata(exported)
    assert result.skipped_conflicts >= 1
    assert context.metadata.effective(nested_id).fields["title"] == "新手填标题"
