"""Tests for the pure ``file-v1`` / ``tree-v1`` fingerprint algorithms."""

from __future__ import annotations

import builtins
import contextlib
import hashlib
import os
import shutil
from pathlib import Path

import pytest

from media_library import identity
from media_library.identity import (
    FILE_ALGO,
    FULL_READ_LIMIT_BYTES,
    SAMPLE_BYTES,
    TREE_ALGO,
    Fingerprint,
    FingerprintError,
    fingerprint_directory,
    fingerprint_file,
    fingerprint_path,
)

# Known answers for the documented v1 preimages in media_library.identity.
FILE_GOLDEN_CONTENT = b"media-library identity test\n"
FILE_GOLDEN_VALUE = "a92793258e536c26bf9ef54bfeadccca941289e175b9e33fc4a17f230799a52f"
EMPTY_FILE_GOLDEN_VALUE = "32164fe68d5203dfa77da526f21d0dcaac284d8677bb779be9b8ff613e3e0d4d"
TREE_GOLDEN_VALUE = "26bcce711e83f85842cd89dac3db4598d4d8b11901f222acc50d93adf6b48519"
EMPTY_TREE_GOLDEN_VALUE = "c9e879b8ad77973f192c3edb4f6f3a8f3bd68e3af537218b80fd84da87a3cad9"


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _pattern(size: int, seed: int = 0) -> bytes:
    block = bytes(range(256))
    rotated = block[seed:] + block[:seed]
    return (rotated * (size // len(rotated) + 1))[:size]


def _reference_file_digest(data: bytes) -> str:
    """Independent implementation of the file-v1 preimage documented in identity.py."""
    hasher = hashlib.blake2b(digest_size=32)
    hasher.update(b"media-library/file-v1\0")
    size = len(data)
    hasher.update(str(size).encode("ascii") + b"\0")
    if size <= 3 * SAMPLE_BYTES:
        hasher.update(b"full\0")
        hasher.update(data)
    else:
        hasher.update(b"sample\0")
        for offset in (0, (size - SAMPLE_BYTES) // 2, size - SAMPLE_BYTES):
            hasher.update(data[offset : offset + SAMPLE_BYTES])
    return hasher.hexdigest()


def _extended(path: Path) -> str:
    """Build a Windows extended-length path for test setup and cleanup."""
    text = os.path.abspath(os.fspath(path))
    if os.name != "nt":
        return text
    if text.startswith("\\\\?\\"):
        return text
    if text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


def _flip_byte(path: Path, offset: int) -> None:
    with open(path, "r+b") as handle:
        handle.seek(offset)
        original = handle.read(1)
        assert len(original) == 1
        handle.seek(offset)
        handle.write(bytes([original[0] ^ 0xFF]))


def _symlink_or_skip(target: Path, link: Path, *, directory: bool = False) -> None:
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks cannot be created here: {exc}")


class _CountingReader:
    """Wrap a binary file and count the bytes returned by ``read`` (and opens)."""

    def __init__(self, handle, stats: dict[str, int]) -> None:
        self._handle = handle
        self._stats = stats

    def __getattr__(self, name: str):
        return getattr(self._handle, name)

    def read(self, size: int = -1) -> bytes:
        chunk = self._handle.read(size)
        self._stats["bytes_read"] += len(chunk)
        return chunk

    def __enter__(self) -> _CountingReader:
        self._handle.__enter__()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._handle.__exit__(*exc_info)


def _instrument_file_reads(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count every byte and open that fingerprint_file() uses."""
    real_open = identity._open_binary
    stats = {"bytes_read": 0, "opens": 0}

    def counting_open(path: str) -> _CountingReader:
        stats["opens"] += 1
        return _CountingReader(real_open(path), stats)

    monkeypatch.setattr(identity, "_open_binary", counting_open)
    return stats


def test_file_fingerprint_matches_documented_v1_format(tmp_path: Path) -> None:
    path = _write(tmp_path / "golden.bin", FILE_GOLDEN_CONTENT)

    result = fingerprint_file(path)

    assert result == Fingerprint(
        algo="file-v1",
        value=FILE_GOLDEN_VALUE,
        file_count=1,
        total_bytes=len(FILE_GOLDEN_CONTENT),
    )
    assert result.value == _reference_file_digest(FILE_GOLDEN_CONTENT)

    empty = _write(tmp_path / "empty.bin", b"")
    empty_result = fingerprint_file(empty)
    assert empty_result.algo == FILE_ALGO
    assert empty_result.value == EMPTY_FILE_GOLDEN_VALUE
    assert empty_result.file_count == 1
    assert empty_result.total_bytes == 0


def test_identical_content_gives_identical_file_fingerprints(tmp_path: Path) -> None:
    payload = _pattern(4096, seed=3)
    first = _write(tmp_path / "甲" / "第一份.bin", payload)
    second = _write(tmp_path / "乙" / "nested" / "重命名副本", payload)

    one = fingerprint_file(first)
    two = fingerprint_file(second)

    assert one == two
    assert one.algo == FILE_ALGO
    assert one.file_count == 1
    assert one.total_bytes == len(payload)
    assert len(one.value) == 64
    assert one.value == one.value.lower()

    changed_same_length = _write(tmp_path / "changed.bin", bytes([payload[0] ^ 1]) + payload[1:])
    longer = _write(tmp_path / "longer.bin", payload + b"!")
    shorter = _write(tmp_path / "shorter.bin", payload[:-1])

    seen_values = {one.value}
    for other in (changed_same_length, longer, shorter):
        other_result = fingerprint_file(other)
        assert other_result.value not in seen_values
        seen_values.add(other_result.value)
    assert fingerprint_file(longer).total_bytes == len(payload) + 1
    assert fingerprint_file(shorter).total_bytes == len(payload) - 1


def test_mtime_is_not_part_of_the_file_fingerprint(tmp_path: Path) -> None:
    path = _write(tmp_path / "data.bin", b"same bytes")
    before = path.stat()
    original = fingerprint_file(path)

    os.utime(path, (1_500_000_000, 1_500_000_000))
    touched = path.stat()
    assert touched.st_mtime_ns != before.st_mtime_ns

    assert fingerprint_file(path) == original
    assert path.read_bytes() == b"same bytes"
    assert path.stat().st_mtime_ns == touched.st_mtime_ns


@pytest.mark.parametrize("size", [0, 1, 1000, SAMPLE_BYTES, FULL_READ_LIMIT_BYTES])
def test_small_file_is_read_in_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    payload = _pattern(size, seed=11)
    path = _write(tmp_path / "small.bin", payload)
    stats = _instrument_file_reads(monkeypatch)

    result = fingerprint_file(path)

    assert stats == {"bytes_read": size, "opens": 1}
    assert result.algo == FILE_ALGO
    assert result.total_bytes == size
    assert result.file_count == 1
    assert result.value == _reference_file_digest(payload)


def test_large_file_reads_only_first_middle_and_last_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    size = SAMPLE_BYTES * 64  # 4 MiB
    payload = _pattern(size, seed=5)
    path = _write(tmp_path / "large.bin", payload)
    stats = _instrument_file_reads(monkeypatch)

    result = fingerprint_file(path)

    assert stats == {"bytes_read": 3 * SAMPLE_BYTES, "opens": 1}
    assert stats["bytes_read"] < size
    assert result == Fingerprint(
        algo=FILE_ALGO,
        value=_reference_file_digest(payload),
        file_count=1,
        total_bytes=size,
    )


def test_large_file_fingerprint_only_depends_on_the_sample_windows(tmp_path: Path) -> None:
    size = SAMPLE_BYTES * 64  # 4 MiB, large enough for three disjoint windows
    path = tmp_path / "sparse.bin"
    with open(path, "wb") as handle:
        handle.truncate(size)
    base = fingerprint_file(path)
    assert base.total_bytes == size

    middle = (size - SAMPLE_BYTES) // 2
    sampled_offsets = [
        0,
        1,
        SAMPLE_BYTES - 1,
        middle,
        middle + SAMPLE_BYTES // 2,
        size - SAMPLE_BYTES,
        size - 1,
    ]
    for offset in sampled_offsets:
        _flip_byte(path, offset)
        changed = fingerprint_file(path)
        _flip_byte(path, offset)
        assert changed.value != base.value, f"offset {offset}"
        assert fingerprint_file(path) == base

    unsampled_offsets = [
        SAMPLE_BYTES,
        middle - 1,
        middle + SAMPLE_BYTES,
        size - SAMPLE_BYTES - 1,
    ]
    for offset in unsampled_offsets:
        _flip_byte(path, offset)
        try:
            assert fingerprint_file(path) == base, f"offset {offset}"
        finally:
            _flip_byte(path, offset)
    assert fingerprint_file(path) == base


def test_directory_fingerprint_matches_documented_v1_manifest(tmp_path: Path) -> None:
    root = tmp_path / "作品 一"
    # Deliberately create the files out of sorted order.
    _write(root / "sub" / "中文.txt", "你好".encode())
    _write(root / "b.txt", b"bravo")
    _write(root / "a.txt", b"")

    result = fingerprint_directory(root)

    assert result == Fingerprint(
        algo="tree-v1", value=TREE_GOLDEN_VALUE, file_count=3, total_bytes=11
    )
    assert result.algo == TREE_ALGO


def test_empty_directory_fingerprint(tmp_path: Path) -> None:
    empty = tmp_path / "空的目录"
    empty.mkdir()
    other = tmp_path / "another-empty"
    other.mkdir()

    result = fingerprint_directory(empty)

    assert result == Fingerprint(
        algo=TREE_ALGO, value=EMPTY_TREE_GOLDEN_VALUE, file_count=0, total_bytes=0
    )
    assert fingerprint_directory(other) == result

    # Only regular files are in the manifest, so empty nested folders add nothing.
    nested = tmp_path / "empty-shell"
    (nested / "只有目录" / "还是目录").mkdir(parents=True)
    assert fingerprint_directory(nested) == result


def test_directory_fingerprint_is_independent_of_enumeration_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "tree"
    _write(root / "zeta.txt", b"z")
    _write(root / "alpha.txt", b"aa")
    _write(root / "middle" / "b.bin", b"bbb")
    _write(root / "middle" / "a.bin", b"")
    _write(root / "中文" / "文件.txt", b"four")

    normal = fingerprint_directory(root)
    assert fingerprint_directory(root) == normal

    real_scandir = os.scandir

    def reversed_scandir(path):
        with real_scandir(path) as iterator:
            entries = list(iterator)
        return contextlib.nullcontext(iter(reversed(entries)))

    monkeypatch.setattr(identity.os, "scandir", reversed_scandir)
    assert fingerprint_directory(root) == normal


def test_directory_fingerprint_survives_parent_rename_and_move(tmp_path: Path) -> None:
    item = tmp_path / "library" / "原始父目录" / "游戏条目"
    _write(item / "游戏.exe", b"MZ" + b"\0" * 30)
    _write(item / "data" / "资源.pak", b"packed")
    _write(item / "readme.txt", b"read me")
    file_fp = fingerprint_file(item / "data" / "资源.pak")
    original = fingerprint_directory(item)

    moved = tmp_path / "另一处" / "改过名的游戏条目"
    moved.parent.mkdir(parents=True)
    item.rename(moved)
    assert fingerprint_directory(moved) == original
    assert fingerprint_file(moved / "data" / "资源.pak") == file_fp

    renamed_parent = tmp_path / "新的父目录"
    moved.parent.rename(renamed_parent)
    after = renamed_parent / "改过名的游戏条目"
    assert fingerprint_directory(after) == original
    assert fingerprint_file(after / "data" / "资源.pak") == file_fp


def test_directory_fingerprint_reflects_add_remove_rename_and_size(tmp_path: Path) -> None:
    root = tmp_path / "item"
    _write(root / "a.txt", b"alpha")
    _write(root / "sub" / "b.txt", b"bravo")
    base = fingerprint_directory(root)
    assert (base.file_count, base.total_bytes) == (2, 10)

    added_path = _write(root / "新文件.txt", b"new")
    added = fingerprint_directory(root)
    assert added.value != base.value
    assert (added.file_count, added.total_bytes) == (3, 13)
    added_path.unlink()
    assert fingerprint_directory(root) == base

    original_path = root / "a.txt"
    renamed_path = root / "sub" / "改名.txt"
    original_path.rename(renamed_path)
    renamed = fingerprint_directory(root)
    assert renamed.value != base.value
    assert (renamed.file_count, renamed.total_bytes) == (2, 10)
    renamed_path.rename(original_path)
    assert fingerprint_directory(root) == base

    original_path.write_bytes(b"alpha-and-more")
    resized = fingerprint_directory(root)
    assert resized.value != base.value
    assert resized.file_count == base.file_count
    assert resized.total_bytes == base.total_bytes + len("-and-more")

    _write(root / "sub" / "b.txt", b"bravo!")
    grown = fingerprint_directory(root)
    assert grown.value not in {base.value, resized.value}
    assert grown.file_count == 2
    assert grown.total_bytes == resized.total_bytes + 1

    (root / "sub" / "b.txt").unlink()
    removed = fingerprint_directory(root)
    assert removed.value not in {base.value, resized.value, grown.value}
    assert (removed.file_count, removed.total_bytes) == (1, len(b"alpha-and-more"))


def test_directory_fingerprint_does_not_open_or_read_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "tree"
    _write(root / "file.bin", _pattern(200_000))
    _write(root / "nested" / "other.txt", b"other")
    expected = fingerprint_directory(root)

    def forbidden(*args, **kwargs):
        raise AssertionError("directory fingerprints must not read file contents")

    monkeypatch.setattr(identity, "_open_binary", forbidden)
    monkeypatch.setattr(builtins, "open", forbidden)
    assert fingerprint_directory(root) == expected


def test_directory_fingerprint_ignores_file_content_and_mtime(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    first = _write(root / "a.txt", b"alpha")
    second = _write(root / "nested" / "b.txt", b"bravo")
    original_file = fingerprint_file(first)
    base = fingerprint_directory(root)

    first.write_bytes(b"ALPHA")  # same size, different bytes
    os.utime(first, (1_500_000_000, 1_500_000_000))
    os.utime(second, (1_500_000_000, 1_500_000_000))
    os.utime(root, (1_500_000_000, 1_500_000_000))

    assert fingerprint_file(first).value != original_file.value
    assert fingerprint_directory(root) == base


def test_directory_fingerprint_skips_symlinks(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _write(outside / "outside.bin", b"outside contents")
    reference = tmp_path / "reference"
    _write(reference / "keep.txt", b"keep")
    _write(reference / "real" / "inside.txt", b"inside")
    root = tmp_path / "tree"
    _write(root / "keep.txt", b"keep")
    _write(root / "real" / "inside.txt", b"inside")

    _symlink_or_skip(outside / "outside.bin", root / "file-link.bin")
    _symlink_or_skip(outside, root / "dir-link", directory=True)
    _symlink_or_skip(tmp_path / "not-there", root / "broken-link")

    expected = fingerprint_directory(reference)
    result = fingerprint_directory(root)
    assert result == expected
    assert (result.file_count, result.total_bytes) == (2, 10)

    _write(outside / "another.bin", b"x" * 100)
    assert fingerprint_directory(root) == expected


@pytest.mark.skipif(os.name != "nt", reason="directory junctions are Windows-only")
def test_directory_fingerprint_skips_junctions_on_windows(tmp_path: Path) -> None:
    winapi = pytest.importorskip("_winapi")
    create_junction = getattr(winapi, "CreateJunction", None)
    if create_junction is None:
        pytest.skip("this Python build cannot create junctions")

    outside = tmp_path / "outside"
    _write(outside / "outside.bin", b"outside-junction-file")
    reference = tmp_path / "reference"
    _write(reference / "keep.txt", b"keep")
    root = tmp_path / "tree"
    _write(root / "keep.txt", b"keep")
    junction = root / "linked"
    create_junction(str(outside), str(junction))
    try:
        result = fingerprint_directory(root)
        assert result == fingerprint_directory(reference)
        assert (result.file_count, result.total_bytes) == (1, 4)
        with pytest.raises(FingerprintError, match="Refusing to follow"):
            fingerprint_directory(junction)
        with pytest.raises(FingerprintError, match="Refusing to follow"):
            fingerprint_path(junction)
    finally:
        os.rmdir(junction)


def test_symlink_paths_are_not_followed(tmp_path: Path) -> None:
    target_file = _write(tmp_path / "target.bin", b"data")
    target_dir = tmp_path / "target_dir"
    _write(target_dir / "inside.txt", b"inside")
    link_file = tmp_path / "link.bin"
    link_dir = tmp_path / "link_dir"
    _symlink_or_skip(target_file, link_file)
    _symlink_or_skip(target_dir, link_dir, directory=True)

    for link in (link_file, link_dir):
        with pytest.raises(FingerprintError, match="Refusing to follow"):
            fingerprint_path(link)
    with pytest.raises(FingerprintError, match="Refusing to follow"):
        fingerprint_file(link_file)
    with pytest.raises(FingerprintError, match="Refusing to follow"):
        fingerprint_directory(link_dir)

    assert fingerprint_file(target_file).algo == FILE_ALGO
    assert fingerprint_directory(target_dir).algo == TREE_ALGO


def test_missing_paths_raise_fingerprint_error(tmp_path: Path) -> None:
    missing = tmp_path / "不存在的目录" / "missing.bin"

    with pytest.raises(FingerprintError, match="Cannot access file") as file_error:
        fingerprint_file(missing)
    assert str(missing) in str(file_error.value)

    with pytest.raises(FingerprintError, match="Cannot access directory") as dir_error:
        fingerprint_directory(missing)
    assert str(missing) in str(dir_error.value)

    with pytest.raises(FingerprintError, match="Cannot access path") as path_error:
        fingerprint_path(missing)
    assert str(missing) in str(path_error.value)


def test_wrong_kind_of_path_raises_fingerprint_error(tmp_path: Path) -> None:
    file_path = _write(tmp_path / "file.bin", b"x")
    directory = tmp_path / "dir"
    directory.mkdir()

    with pytest.raises(FingerprintError, match="Not a directory"):
        fingerprint_directory(file_path)
    with pytest.raises(FingerprintError, match="Not a regular file"):
        fingerprint_file(directory)


def test_unreadable_file_raises_fingerprint_error_without_leaking_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = b"secret file content that must not appear in errors"
    path = _write(tmp_path / "sealed.bin", secret)

    def denied_open(_path: str):
        raise PermissionError(13, "Permission denied", _path)

    monkeypatch.setattr(identity, "_open_binary", denied_open)
    with pytest.raises(FingerprintError, match="Cannot open file") as caught:
        fingerprint_file(path)
    assert secret.decode("ascii") not in str(caught.value)
    assert str(path) in str(caught.value)


def test_read_failure_raises_fingerprint_error_without_leaking_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = b"another secret payload that must not appear in errors"
    path = _write(tmp_path / "data.bin", secret)
    real_open = identity._open_binary

    class FailingReader:
        def __init__(self, handle) -> None:
            self._handle = handle
            self._served = False

        def __getattr__(self, name: str):
            return getattr(self._handle, name)

        def __enter__(self) -> FailingReader:
            self._handle.__enter__()
            return self

        def __exit__(self, *exc_info: object) -> None:
            self._handle.__exit__(*exc_info)

        def read(self, size: int = -1) -> bytes:
            if not self._served:
                self._served = True
                return self._handle.read(4)
            raise OSError("simulated I/O failure")

    monkeypatch.setattr(identity, "_open_binary", lambda path: FailingReader(real_open(path)))
    with pytest.raises(FingerprintError, match="Cannot read file") as caught:
        fingerprint_file(path)
    assert secret.decode("ascii") not in str(caught.value)
    assert str(path) in str(caught.value)


def test_unreadable_directory_raises_fingerprint_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "tree"
    _write(root / "file.txt", b"x")

    def denied_scandir(path):
        raise PermissionError(13, "Permission denied", path)

    monkeypatch.setattr(identity.os, "scandir", denied_scandir)
    with pytest.raises(FingerprintError, match="Cannot read directory") as caught:
        fingerprint_directory(root)
    assert str(root) in str(caught.value)


def test_unreadable_nested_directory_raises_fingerprint_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "tree"
    _write(root / "file.txt", b"x")
    _write(root / "locked" / "inner.txt", b"hidden")
    real_scandir = os.scandir

    def guarded_scandir(path):
        if str(path).rstrip("\\/").endswith("locked"):
            raise PermissionError(13, "Permission denied", path)
        return real_scandir(path)

    monkeypatch.setattr(identity.os, "scandir", guarded_scandir)
    with pytest.raises(FingerprintError, match="Cannot read directory") as caught:
        fingerprint_directory(root)
    assert "locked" in str(caught.value)


def test_fingerprint_path_dispatches_to_file_and_directory(tmp_path: Path) -> None:
    file_path = _write(tmp_path / "文件.txt", b"file dispatch")
    root = tmp_path / "folder"
    _write(root / "a.bin", b"abc")

    file_result = fingerprint_path(file_path)
    assert file_result == fingerprint_file(file_path)
    assert file_result == fingerprint_path(str(file_path))
    assert file_result.algo == FILE_ALGO
    assert (file_result.file_count, file_result.total_bytes) == (1, len(b"file dispatch"))

    directory_result = fingerprint_path(root)
    assert directory_result == fingerprint_directory(root)
    assert directory_result == fingerprint_path(str(root))
    assert directory_result.algo == TREE_ALGO
    assert (directory_result.file_count, directory_result.total_bytes) == (1, 3)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are POSIX-only")
def test_non_regular_files_are_rejected_or_skipped(tmp_path: Path) -> None:
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(FingerprintError, match="Not a regular file"):
        fingerprint_file(fifo)

    root = tmp_path / "tree"
    _write(root / "a.txt", b"a")
    os.mkfifo(root / "pipe")
    result = fingerprint_directory(root)
    assert (result.file_count, result.total_bytes) == (1, 1)


def test_long_windows_paths_and_chinese_names(tmp_path: Path) -> None:
    long_root = tmp_path / "长路径根目录"
    moved_root = long_root.with_name("长路径根目录-已移动")
    try:
        deepest = long_root
        for index in range(14):
            deepest = deepest / f"长路径目录-{'层' * 12}-{index:02d}"
        item = deepest / "游戏 条目"
        os.makedirs(_extended(item / "子目录"), exist_ok=True)
        payload = b"long path content"
        data_file = item / "中文名称-数据.bin"
        nested_file = item / "子目录" / "另一个文件.txt"
        with open(_extended(data_file), "wb") as handle:
            handle.write(payload)
        with open(_extended(nested_file), "wb") as handle:
            handle.write(b"nested")

        assert len(str(data_file)) > 260
        file_result = fingerprint_file(data_file)
        directory_result = fingerprint_directory(item)
        assert file_result.algo == FILE_ALGO
        assert file_result.total_bytes == len(payload)
        assert (directory_result.file_count, directory_result.total_bytes) == (
            2,
            len(payload) + len(b"nested"),
        )

        short_copy = tmp_path / "短副本" / "游戏 条目"
        _write(short_copy / "中文名称-数据.bin", payload)
        _write(short_copy / "子目录" / "另一个文件.txt", b"nested")
        assert fingerprint_file(short_copy / "中文名称-数据.bin") == file_result
        assert fingerprint_directory(short_copy) == directory_result

        moved_item = moved_root / deepest.relative_to(long_root) / "游戏 条目"
        os.renames(_extended(long_root), _extended(moved_root))
        assert len(str(moved_item / "中文名称-数据.bin")) > 260
        assert fingerprint_file(moved_item / "中文名称-数据.bin") == file_result
        assert fingerprint_directory(moved_item) == directory_result
    finally:
        shutil.rmtree(_extended(long_root), ignore_errors=True)
        shutil.rmtree(_extended(moved_root), ignore_errors=True)
