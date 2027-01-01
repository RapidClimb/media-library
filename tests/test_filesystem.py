"""Filesystem boundary helpers shared by media discovery and indexing."""

from __future__ import annotations

from pathlib import Path

from junction_support import create_junction

from media_library.filesystem import walk_without_links


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_walk_without_links_skips_nested_and_root_junctions(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _write(outside / "secret.txt", b"outside")
    root = tmp_path / "root"
    _write(root / "keep.txt", b"inside")
    _write(root / "sub" / "nested.txt", b"nested")
    create_junction(outside, root / "linked")

    walked = list(walk_without_links(root))
    directories = {directory.relative_to(root).as_posix() for directory, _, _ in walked}
    files = {name for _, _, filenames in walked for name in filenames}
    assert directories == {".", "sub"}
    assert files == {"keep.txt", "nested.txt"}
    assert all("linked" not in directory.parts for directory, _, _ in walked)

    linked_root = tmp_path / "linked-root"
    create_junction(outside, linked_root)
    assert list(walk_without_links(linked_root)) == []
