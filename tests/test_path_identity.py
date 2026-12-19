from __future__ import annotations

from pathlib import Path

import pytest

from media_library.path_identity import (
    PathIdentityError,
    canonical_key,
    display_path,
    extension_key,
    is_within,
    natural_key,
    normalize_relative_key,
    relative_key,
)


def test_natural_key_orders_numbers_and_case() -> None:
    names = ["Episode 10", "episode 2", "Episode 1", "Episode 2 extra"]
    assert sorted(names, key=natural_key) == [
        "Episode 1",
        "episode 2",
        "Episode 2 extra",
        "Episode 10",
    ]


def test_natural_key_handles_cjk_and_mixed_names() -> None:
    names = ["旅行 10", "旅行 2", "旅行", "阿尔法"]
    assert sorted(names, key=natural_key)[:2] == ["旅行", "旅行 2"]


def test_extension_key_uses_stable_leaf_name_rules() -> None:
    expected = {
        "a.tar.gz": "gz",
        "foo.": "",
        "file..": "",
        "a..srt": "srt",
        ".bashrc": "",
        "..foo": "",
        "..foo.mp4": "mp4",
        ".foo.bar": "bar",
        "dir.with.dot/name": "",
        "plain": "",
    }
    for name, suffix in expected.items():
        # Keep an explicit table: pathlib's suffix rules for dot-prefixed
        # names differ across supported Python versions.
        assert extension_key(name) == suffix


def test_canonical_key_is_case_insensitive_when_requested(tmp_path: Path) -> None:
    value = tmp_path / "Album"
    assert canonical_key(value, case_insensitive=True) == canonical_key(
        str(value).upper(), case_insensitive=True
    )


def test_display_path_preserves_name_case(tmp_path: Path) -> None:
    value = tmp_path / "MiXeD Name"
    assert Path(display_path(value)).name == "MiXeD Name"


def test_relative_key_uses_posix_and_rejects_outside(tmp_path: Path) -> None:
    child = tmp_path / "旅行" / "Sub" / "a.jpg"
    assert relative_key(tmp_path, child) == "旅行/Sub/a.jpg"
    assert relative_key(tmp_path, tmp_path) == ""
    with pytest.raises(PathIdentityError):
        relative_key(tmp_path / "other", child)


def test_normalize_relative_key_rejects_parent_traversal() -> None:
    assert normalize_relative_key(r"旅行\子目录\a.jpg") == "旅行/子目录/a.jpg"
    assert normalize_relative_key("./a//b") == "a/b"
    with pytest.raises(PathIdentityError):
        normalize_relative_key("../escape")


def test_is_within_accepts_root_and_descendant_and_rejects_sibling(tmp_path: Path) -> None:
    root = tmp_path / "root"
    child = root / "child"
    sibling = tmp_path / "root-sibling"
    root.mkdir()
    child.mkdir()
    sibling.mkdir()
    assert is_within(child, root, resolve_links=False)
    assert is_within(root, root, resolve_links=False)
    assert not is_within(sibling, root, resolve_links=False)
    assert not is_within(root / ".." / "root-sibling" / "x", root, resolve_links=False)


def test_is_within_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("x", encoding="utf-8")
    link = root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")
    assert not is_within(link / "secret.txt", root, resolve_links=True)
