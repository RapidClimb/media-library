"""F-05/F-15: reader discovery never follows links; transparent reparse stays readable."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from types import SimpleNamespace

from junction_support import create_junction

from media_library import filesystem as filesystem_module
from media_library import reader as reader_module
from media_library.library.models import LibraryItem
from media_library.reader import discover_readable_files


def _write(path: Path, text: str = "text") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _item(path: Path, kind: str, name: str, *, category: str = "videos") -> LibraryItem:
    return LibraryItem(
        id=1,
        root_id=1,
        category=category,
        relative_path=name,
        name=name,
        title=name,
        kind=kind,
        size_bytes=None,
        modified_ns=None,
        indexed_at="2026-12-28T00:00:00Z",
        is_missing=False,
        availability="available",
        root_path=str(path.parent),
        full_path=str(path),
    )


def _info(
    mode: int, *, attrs: int = 0, tag: int = 0, size: int = 4, mtime_ns: int = 1
) -> SimpleNamespace:
    return SimpleNamespace(
        st_mode=mode,
        st_size=size,
        st_mtime_ns=mtime_ns,
        st_file_attributes=attrs,
        st_reparse_tag=tag,
    )


class _FakeEntry:
    def __init__(self, entry: SimpleNamespace) -> None:
        self._info = entry
        self.name = entry.name
        self.path = f"/virtual/{entry.name}"

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        del follow_symlinks
        return stat.S_ISDIR(self._info.st_mode)

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        del follow_symlinks
        return stat.S_ISREG(self._info.st_mode)

    def stat(self, *, follow_symlinks: bool = True) -> SimpleNamespace:
        del follow_symlinks
        return self._info


class _FakeScandir:
    def __init__(self, entries: list[_FakeEntry]) -> None:
        self._entries = entries

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *exc) -> bool:
        return False


def _fake_entry(name: str, mode: int, *, attrs: int = 0, tag: int = 0) -> _FakeEntry:
    return _FakeEntry(SimpleNamespace(name=name, **vars(_info(mode, attrs=attrs, tag=tag))))


# --------------------------------------------------------------------------- real junctions
def test_reader_discovery_skips_nested_junctions(tmp_path: Path) -> None:
    folder = tmp_path / "book"
    _write(folder / "real.txt", "real")
    outside = tmp_path / "outside"
    _write(outside / "secret.txt", "secret")
    create_junction(outside, folder / "linked")

    files = discover_readable_files(_item(folder, "folder", "book"))
    assert [entry.relative_path for entry in files] == ["real.txt"]


def test_reader_discovery_does_not_traverse_folder_item_junction(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _write(outside / "secret.txt", "secret")
    linked = tmp_path / "linked_book"
    create_junction(outside, linked)

    assert discover_readable_files(_item(linked, "folder", "linked_book")) == []


# --- single file + tag classes ---
def test_reader_single_file_rejects_link_but_allows_cloud_reparse(
    tmp_path: Path, monkeypatch
) -> None:
    book = _write(tmp_path / "book.txt", "local")
    cloud = _write(tmp_path / "cloud.txt", "cloud")
    real_lstat = os.lstat
    cloud_tag = 0x9000001A
    symlink_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
    targets = {
        Path(book): _info(stat.S_IFLNK | 0o777, attrs=0x400, tag=symlink_tag),
        Path(cloud): _info(stat.S_IFREG | 0o666, attrs=0x400, tag=cloud_tag),
    }

    def fake_lstat(path, *args, **kwargs):
        candidate = Path(path)
        for target, info in targets.items():
            if candidate == target:
                return info
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(filesystem_module.os, "lstat", fake_lstat)
    assert discover_readable_files(_item(book, "txt", "book.txt")) == []
    cloud_files = discover_readable_files(_item(cloud, "txt", "cloud.txt"))
    assert [entry.relative_path for entry in cloud_files] == ["cloud.txt"]


def test_reader_directory_uses_tag_aware_reparse_classification(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "folder"
    root.mkdir()
    symlink_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
    mount_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
    entries = [
        _fake_entry("real.txt", stat.S_IFREG | 0o666),
        _fake_entry("cloud.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=0x9000001A),
        _fake_entry("cloud_f.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=0x9000001F),
        _fake_entry("wof.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=0x80000017),
        _fake_entry("dedup.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=0x80000013),
        _fake_entry("symlink.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=symlink_tag),
        _fake_entry("mount.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=mount_tag),
        _fake_entry("unknown.txt", stat.S_IFREG | 0o666, attrs=0x400, tag=0x80000099),
    ]
    monkeypatch.setattr(reader_module.os, "scandir", lambda _directory: _FakeScandir(entries))

    files = discover_readable_files(_item(root, "folder", "folder"))
    assert [entry.relative_path for entry in files] == [
        "cloud.txt",
        "cloud_f.txt",
        "dedup.txt",
        "real.txt",
        "wof.txt",
    ]


def test_filesystem_classifies_transparent_reparse_tags() -> None:
    symlink_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
    mount_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
    for tag in (0x9000001A, 0x9000001B, 0x9000001F, 0x80000017, 0x80000013):
        transparent = _info(stat.S_IFREG | 0o666, attrs=0x400, tag=tag)
        assert filesystem_module.is_transparent_reparse(transparent) is True
        assert filesystem_module.is_name_surrogate_link(transparent) is False
        assert filesystem_module.is_link_or_reparse(transparent) is False
    for tag in (symlink_tag, mount_tag, 0x80000099, 0):
        rejected = _info(stat.S_IFREG | 0o666, attrs=0x400, tag=tag)
        assert filesystem_module.is_transparent_reparse(rejected) is False
        assert filesystem_module.is_link_or_reparse(rejected) is True
    symlink = _info(stat.S_IFLNK | 0o777, attrs=0x400, tag=symlink_tag)
    assert filesystem_module.is_name_surrogate_link(symlink) is True
    assert filesystem_module.is_transparent_reparse(symlink) is False
    assert filesystem_module.is_link_or_reparse(symlink) is True
    plain = _info(stat.S_IFREG | 0o666, attrs=0x20, tag=0)
    assert filesystem_module.is_link_or_reparse(plain) is False
    assert filesystem_module.is_transparent_reparse(plain) is False


def test_unknown_reparse_tag_is_rejected_and_logged(caplog) -> None:
    unknown = _info(stat.S_IFREG | 0o666, attrs=0x400, tag=0x80000099)
    caplog.clear()
    with caplog.at_level("WARNING", logger="media_library.filesystem"):
        assert filesystem_module.is_link_or_reparse(unknown) is True
    assert any("0x80000099" in record.message for record in caplog.records)


def test_moving_accepts_cloud_file_and_rejects_link(tmp_path: Path, monkeypatch) -> None:
    from media_library import identity as identity_module
    from media_library import moving as moving_module

    cloud = _write(tmp_path / "cloud.mp4", "hello")
    cloud_info = _info(stat.S_IFREG | 0o666, attrs=0x400, tag=0x9000001A, size=5)
    symlink_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
    link_info = _info(stat.S_IFLNK | 0o777, attrs=0x400, tag=symlink_tag, size=5)
    real_lstat = os.lstat
    real_stat = os.stat
    active = {"info": cloud_info}

    def matches_cloud(path) -> bool:
        return str(path).removeprefix("\\\\?\\").casefold() == str(cloud).casefold()

    def fake_lstat(path, *args, **kwargs):
        if matches_cloud(path):
            return active["info"]
        return real_lstat(path, *args, **kwargs)

    def fake_stat(path, *args, **kwargs):
        if matches_cloud(path):
            return active["info"]
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(filesystem_module.os, "lstat", fake_lstat)
    monkeypatch.setattr(moving_module.os, "stat", fake_stat)

    entries, file_count, total = moving_module._manifest(cloud)
    assert entries[""] == ("file", 5, entries[""][2])
    assert file_count == 1
    assert total == 5
    fingerprint = identity_module.fingerprint_file(cloud)
    assert fingerprint.total_bytes == 5

    active["info"] = link_info
    try:
        moving_module._manifest(cloud)
    except moving_module.MoveError:
        pass
    else:
        raise AssertionError("symlink-tagged file must not be moved")
    try:
        identity_module.fingerprint_file(cloud)
    except identity_module.FingerprintError:
        pass
    else:
        raise AssertionError("symlink-tagged file must not be fingerprinted")
