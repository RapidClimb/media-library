from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pytest
from storage_support import StorageWorld, make_world

from media_library.path_identity import natural_key
from media_library.storage import (
    EVIDENCE_FULL_SHA256,
    MIXED_ROOT_ID,
    STAGE_FULL_HASH,
    STAGE_INVENTORY,
    STAGE_QUICK_HASH,
    DuplicateFinder,
    InventoryReport,
    MediaFileRecord,
    StorageError,
)
from media_library.storage import duplicates as duplicates_module
from media_library.storage import inventory as inventory_module


@dataclass
class FakeInventory:
    files: tuple[MediaFileRecord, ...] = ()
    errors: tuple[StorageError, ...] = ()
    cancelled: bool = False

    def scan(self, *, is_cancelled=None, progress=None) -> InventoryReport:
        return InventoryReport(files=self.files, errors=self.errors, cancelled=self.cancelled)


def _write(folder: Path, name: str, content: bytes) -> Path:
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _media(path: Path, *, root_id: str = "library:1", category: str = "images") -> MediaFileRecord:
    return MediaFileRecord(
        path=path,
        relative_path=path.relative_to(path.parent).as_posix(),
        size_bytes=path.stat().st_size,
        category=category,
        root_id=root_id,
        volume_key="VOLA",
    )


def _tree_state(root: Path) -> dict[str, tuple[int, bytes, int]]:
    state: dict[str, tuple[int, bytes, int]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            info = path.stat()
            state[str(path)] = (info.st_size, path.read_bytes(), info.st_mtime_ns)
    return state


def _managed_tree(world: StorageWorld) -> dict[str, tuple[int, bytes, int]]:
    state: dict[str, tuple[int, bytes, int]] = {}
    for category in ("games", "anime", "videos", "images", "voice"):
        state.update(_tree_state(world.root_dir(category)))
    state.update(_tree_state(world.mixed_dir()))
    return state


def test_finds_identical_media_across_roots_with_full_sha256(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    images = world.root_dir("images")
    videos = world.root_dir("videos")
    voice = world.root_dir("voice")
    content = b"same-image-content"  # 18 bytes
    world.write(images, "a.jpg", content)
    world.write(images, "dup.jpg", content)
    world.write(images, "unique.jpg", b"unique")
    world.write(images, "empty1.jpg", b"")
    world.write(images, "empty2.jpg", b"")
    world.write(videos, "x.mkv", b"abcdefghij")
    world.write(videos, "y.mkv", b"abcdefghik")
    world.write(voice, "solo.flac", b"solo-flac-audio")
    # Not duplicate candidates: a game executable, a text file, and files outside
    # every managed root - even though their bytes match the image content.
    world.write(world.root_dir("games"), "game.exe", content)
    world.write(world.mixed_dir(), "junk.txt", content)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "outside.jpg").write_bytes(content)
    world.write(world.mixed_dir(), "copy.jpg", content)
    world.write(world.mixed_dir(), "m1.mp3", b"audio-dupe!!")  # 12 bytes
    world.write(world.mixed_dir(), "m2.mp3", b"audio-dupe!!")

    finder = DuplicateFinder(world.inventory, quick_bytes=4, chunk_bytes=3)
    report = finder.find()

    assert report.cancelled is False
    assert report.errors == ()
    # images: a, dup, unique, empty1, empty2; videos: x, y; voice: solo; mixed: copy, m1, m2
    assert report.scanned_files == 11
    # Size groups with >= 2 non-empty files: 18 (x3), 10 (x2), 12 (x2).
    assert report.candidate_groups == 3
    assert report.quick_hashed_files == 7
    # Only the image trio and the mp3 pair have matching quick hashes.
    assert report.full_hashed_files == 5
    assert len(report.groups) == 2
    assert report.duplicate_file_count == 5
    assert report.duplicate_bytes == 18 * 3 + 12 * 2

    image_group = report.groups[0]
    assert image_group.size_bytes == 18
    assert image_group.digest == hashlib.sha256(content).hexdigest()
    assert image_group.evidence == EVIDENCE_FULL_SHA256
    assert image_group.quick_digest
    assert image_group.count == 3
    assert [record.relative_path for record in image_group.files] == [
        "a.jpg",
        "copy.jpg",
        "dup.jpg",
    ]
    image_root_id = f"library:{world.library.list_roots('images')[0].id}"
    assert [record.root_id for record in image_group.files] == [
        image_root_id,
        MIXED_ROOT_ID,
        image_root_id,
    ]
    assert all(record.category == "images" for record in image_group.files)
    assert all(record.volume_key == "VOLA" for record in image_group.files)

    audio_group = report.groups[1]
    assert audio_group.size_bytes == 12
    assert audio_group.digest == hashlib.sha256(b"audio-dupe!!").hexdigest()
    assert [record.relative_path for record in audio_group.files] == ["m1.mp3", "m2.mp3"]
    assert all(record.category == "voice" for record in audio_group.files)
    assert all(record.root_id == MIXED_ROOT_ID for record in audio_group.files)

    grouped_paths = {str(record.path) for group in report.groups for record in group.files}
    assert str(images / "unique.jpg") not in grouped_paths
    assert str(images / "empty1.jpg") not in grouped_paths
    assert str(images / "empty2.jpg") not in grouped_paths
    assert str(videos / "x.mkv") not in grouped_paths
    assert str(videos / "y.mkv") not in grouped_paths
    assert str(world.root_dir("games") / "game.exe") not in grouped_paths
    assert str(world.mixed_dir() / "junk.txt") not in grouped_paths
    assert str(outside / "outside.jpg") not in grouped_paths


def test_stage_narrowing_avoids_full_hash_for_size_or_quick_mismatches(tmp_path) -> None:
    pair_same_head_tail = (b"HEADmid1TAIL", b"HEADmid2TAIL")  # quick equal, full differs
    pair_same_head = (b"HEADxxxxTAI1", b"HEADxxxxTAI2")  # quick differs in tail
    pair_same_tail = (b"HEA1xxxxTAIL", b"HEA2xxxxTAIL")  # quick differs in head
    contents = (*pair_same_head_tail, *pair_same_head, *pair_same_tail, b"tiny")  # + unique size
    files = tuple(
        _media(_write(tmp_path, f"f{index}.jpg", content)) for index, content in enumerate(contents)
    )
    inventory = FakeInventory(files=files)

    report = DuplicateFinder(inventory, quick_bytes=4, chunk_bytes=4).find()

    assert report.cancelled is False
    assert report.errors == ()
    assert report.scanned_files == 7
    # All six 12-byte files form one size-candidate group; "tiny" is unique.
    assert report.candidate_groups == 1
    # All six same-size files get a quick hash; only the two whose quick hashes
    # collide reach the full SHA-256 stage, and their middle bytes differ.
    assert report.quick_hashed_files == 6
    assert report.full_hashed_files == 2
    assert report.groups == ()


def test_read_failures_at_quick_and_full_hash_are_reported_not_duplicates(
    tmp_path, monkeypatch
) -> None:
    same = b"same-content"  # 12 bytes
    other = b"other-content"  # 13 bytes
    a = _write(tmp_path, "a.jpg", same)
    b = _write(tmp_path, "b.jpg", same)
    c = _write(tmp_path, "c.jpg", same)
    d = _write(tmp_path, "d.jpg", other)
    e = _write(tmp_path, "e.jpg", other)
    inventory = FakeInventory(files=tuple(_media(path) for path in (a, b, c, d, e)))
    real_open = duplicates_module._open_binary
    opens: dict[str, int] = {}

    def flaky_open(path: Path):
        name = Path(path).name
        opens[name] = opens.get(name, 0) + 1
        if name == "e.jpg":
            raise PermissionError(13, "Access is denied", str(path))
        if name == "c.jpg" and opens[name] >= 2:
            raise PermissionError(13, "Access is denied", str(path))
        return real_open(path)

    monkeypatch.setattr(duplicates_module, "_open_binary", flaky_open)
    report = DuplicateFinder(inventory, quick_bytes=4, chunk_bytes=4).find()

    assert report.cancelled is False
    assert report.scanned_files == 5
    assert report.candidate_groups == 2
    assert report.quick_hashed_files == 4  # e.jpg failed its quick hash
    assert report.full_hashed_files == 2  # c.jpg failed its full hash
    assert len(report.groups) == 1
    group = report.groups[0]
    assert group.size_bytes == 12
    assert [record.relative_path for record in group.files] == ["a.jpg", "b.jpg"]
    assert group.digest == hashlib.sha256(same).hexdigest()
    assert len(report.errors) == 2
    failed = {(Path(error.path).name, error.stage) for error in report.errors}
    assert failed == {("e.jpg", STAGE_QUICK_HASH), ("c.jpg", STAGE_FULL_HASH)}
    assert all(error.root_id == "library:1" for error in report.errors)
    # The unreadable pair members never appear in any group.
    grouped = {record.relative_path for group_item in report.groups for record in group_item.files}
    assert "c.jpg" not in grouped and "e.jpg" not in grouped


def test_file_changed_after_inventory_is_reported_not_duplicate(tmp_path) -> None:
    content = b"twelve-bytes"
    a = _write(tmp_path, "a.jpg", content)
    b = _write(tmp_path, "b.jpg", content)
    inventory = FakeInventory(files=(_media(a), _media(b)))
    # The file shrinks after the inventory captured its size.
    b.write_bytes(b"short")

    report = DuplicateFinder(inventory, quick_bytes=4, chunk_bytes=4).find()

    assert report.cancelled is False
    assert report.groups == ()
    assert report.candidate_groups == 1
    assert report.quick_hashed_files == 1
    assert len(report.errors) == 1
    assert Path(report.errors[0].path) == b
    assert report.errors[0].stage == STAGE_QUICK_HASH
    assert a.read_bytes() == content


def test_content_change_between_quick_and_full_hash_is_not_reported(tmp_path, monkeypatch) -> None:
    content = b"same-content"  # 12 bytes
    a = _write(tmp_path, "a.jpg", content)
    b = _write(tmp_path, "b.jpg", content)
    inventory = FakeInventory(files=(_media(a), _media(b)))
    real_open = duplicates_module._open_binary
    opens = {"b.jpg": 0}

    def swapping_open(path: Path):
        if Path(path).name == "b.jpg":
            opens["b.jpg"] += 1
            if opens["b.jpg"] == 2:  # the full-hash open
                Path(path).write_bytes(b"diff-content")  # same length, different bytes
        return real_open(path)

    monkeypatch.setattr(duplicates_module, "_open_binary", swapping_open)
    report = DuplicateFinder(inventory, quick_bytes=4, chunk_bytes=4).find()

    assert report.cancelled is False
    assert report.groups == ()
    assert report.errors == ()
    assert report.quick_hashed_files == 2
    assert report.full_hashed_files == 2


def test_cancel_during_full_hash_discards_partial_groups(tmp_path) -> None:
    content = b"x" * 64
    a = _write(tmp_path, "a.jpg", content)
    b = _write(tmp_path, "b.jpg", content)
    inventory = FakeInventory(files=(_media(a), _media(b)))
    state = {"cancel": False}
    calls: list[tuple[int, int, str]] = []

    def progress(done: int, total: int, message: str) -> None:
        calls.append((done, total, message))
        if message == STAGE_FULL_HASH and done > 0:
            state["cancel"] = True

    report = DuplicateFinder(inventory, quick_bytes=8, chunk_bytes=4).find(
        is_cancelled=lambda: state["cancel"], progress=progress
    )

    assert report.cancelled is True
    assert report.groups == ()
    assert report.candidate_groups == 0
    assert report.scanned_files == 2
    assert report.quick_hashed_files == 2
    assert report.full_hashed_files == 0
    assert report.errors == ()
    assert any(message == STAGE_FULL_HASH for _, _, message in calls)


def test_cancel_during_quick_hash_and_immediate_cancel_return_no_groups(tmp_path) -> None:
    content = b"y" * 32
    a = _write(tmp_path, "a.jpg", content)
    b = _write(tmp_path, "b.jpg", content)
    inventory = FakeInventory(files=(_media(a), _media(b)))
    finder = DuplicateFinder(inventory, quick_bytes=8, chunk_bytes=4)
    state = {"cancel": False}

    def progress(done: int, total: int, message: str) -> None:
        if message == STAGE_QUICK_HASH:
            state["cancel"] = True

    report = finder.find(is_cancelled=lambda: state["cancel"], progress=progress)
    assert report.cancelled is True
    assert report.groups == ()
    assert report.candidate_groups == 0
    assert report.scanned_files == 2
    assert report.quick_hashed_files <= 1
    assert report.full_hashed_files == 0

    immediate = finder.find(is_cancelled=lambda: True)
    assert immediate.cancelled is True
    assert immediate.scanned_files == 0
    assert immediate.groups == ()
    assert immediate.candidate_groups == 0


def test_inventory_errors_are_included_and_other_roots_still_produce_groups(
    tmp_path, resolver_class, monkeypatch
) -> None:
    world = make_world(tmp_path, resolver_class)
    world.write(world.root_dir("images"), "a.jpg", b"image-dupe")
    world.write(world.root_dir("images"), "b.jpg", b"image-dupe")
    world.write(world.root_dir("voice"), "s1.flac", b"audio-dupe")
    world.write(world.root_dir("voice"), "s2.flac", b"audio-dupe")
    locked = world.root_dir("videos") / "locked"
    world.write(locked, "secret.mkv", b"secret")
    real_read = inventory_module._read_directory

    def guarded_read(directory: Path):
        if Path(directory) == locked:
            raise PermissionError(13, "Access is denied", str(directory))
        return real_read(directory)

    monkeypatch.setattr(inventory_module, "_read_directory", guarded_read)
    report = DuplicateFinder(world.inventory, quick_bytes=4, chunk_bytes=4).find()

    assert report.cancelled is False
    assert len(report.errors) == 1
    assert report.errors[0].stage == STAGE_INVENTORY
    assert Path(report.errors[0].path) == locked
    assert report.scanned_files == 4
    assert len(report.groups) == 2
    names = {frozenset(record.relative_path for record in group.files) for group in report.groups}
    assert names == {frozenset({"a.jpg", "b.jpg"}), frozenset({"s1.flac", "s2.flac"})}


def test_cancelled_inventory_produces_cancelled_report(tmp_path) -> None:
    inventory = FakeInventory(cancelled=True)
    report = DuplicateFinder(inventory).find()
    assert report.cancelled is True
    assert report.groups == ()
    assert report.candidate_groups == 0
    assert report.scanned_files == 0


def test_duplicate_scan_is_read_only_and_does_not_delete_or_move(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    content = b"duplicate-bytes"
    world.write(world.root_dir("images"), "a.jpg", content)
    world.write(world.mixed_dir(), "b.jpg", content)
    world.write(world.root_dir("videos"), "unique.mkv", b"unique-video-bytes")
    before = _managed_tree(world)

    report = DuplicateFinder(world.inventory, quick_bytes=4, chunk_bytes=4).find()

    assert report.cancelled is False
    assert len(report.groups) == 1
    assert len(report.groups[0].files) == 2
    assert _managed_tree(world) == before
    assert (world.root_dir("images") / "a.jpg").read_bytes() == content
    assert (world.mixed_dir() / "b.jpg").read_bytes() == content


def test_unread_findings_do_not_count_as_duplicate_conflicts(tmp_path, monkeypatch) -> None:
    # Three identical files; one cannot be read.  Only the readable pair is
    # reported, and the unreadable file is an error rather than a "conflict".
    content = b"conflict-bytes"
    paths = [_write(tmp_path, f"f{index}.jpg", content) for index in range(3)]
    inventory = FakeInventory(files=tuple(_media(path) for path in paths))
    real_open = duplicates_module._open_binary

    def refusing_open(path: Path):
        if Path(path).name == "f1.jpg":
            raise PermissionError(13, "Access is denied", str(path))
        return real_open(path)

    monkeypatch.setattr(duplicates_module, "_open_binary", refusing_open)
    report = DuplicateFinder(inventory, quick_bytes=4, chunk_bytes=4).find()

    assert len(report.groups) == 1
    assert [record.relative_path for record in report.groups[0].files] == ["f0.jpg", "f2.jpg"]
    assert [(Path(error.path).name, error.stage) for error in report.errors] == [
        ("f1.jpg", STAGE_QUICK_HASH)
    ]


def test_finder_validates_parameters_and_group_ordering() -> None:
    inventory = FakeInventory()
    with pytest.raises(ValueError):
        DuplicateFinder(inventory, quick_bytes=0)
    with pytest.raises(ValueError):
        DuplicateFinder(inventory, chunk_bytes=0)
    finder = DuplicateFinder(inventory, quick_bytes=4, chunk_bytes=4)
    assert finder.quick_bytes == 4
    assert finder.chunk_bytes == 4
    assert natural_key("a2") < natural_key("a10")


def test_chunked_hashing_matches_hashlib_for_many_chunk_sizes(tmp_path) -> None:
    content = bytes(range(256)) * 3
    path = _write(tmp_path, "blob.jpg", content)
    copy_path = _write(tmp_path, "blob-copy.jpg", content)
    expected = hashlib.sha256(content).hexdigest()
    for chunk_bytes in (1, 7, 64, 1024):
        for quick_bytes in (1, 16, 4096):
            record = MediaFileRecord(
                path=path,
                relative_path="blob.jpg",
                size_bytes=len(content),
                category="images",
                root_id="library:1",
                volume_key="VOLA",
            )
            duplicate = MediaFileRecord(
                path=copy_path,
                relative_path="blob-copy.jpg",
                size_bytes=len(content),
                category="images",
                root_id="library:1",
                volume_key="VOLA",
            )
            report = DuplicateFinder(
                FakeInventory(files=(record, duplicate)),
                quick_bytes=quick_bytes,
                chunk_bytes=chunk_bytes,
            ).find()
            assert report.cancelled is False
            assert report.errors == ()
            assert len(report.groups) == 1
            assert report.groups[0].digest == expected
            assert report.groups[0].evidence == EVIDENCE_FULL_SHA256
