from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from storage_support import make_world

from media_library.path_identity import canonical_key, natural_key
from media_library.storage import (
    MIXED_ROOT_ID,
    StaticVolumeProvider,
    StorageInventory,
    VolumeRecord,
    WindowsVolumeProvider,
    find_volume_for_path,
)
from media_library.storage import inventory as inventory_module


def _make_directory_link(target: Path, link: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return True
        except (OSError, AttributeError):
            return False
    return False


def _root_by_category(report, category: str):
    return next(root for root in report.roots if root.category == category)


def test_inventory_reports_volumes_roots_and_media_metadata(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    world.write(world.root_dir("images"), "a.jpg", b"12345")
    world.write(world.root_dir("images"), "sub/b.PNG", b"x" * 7)
    world.write(world.root_dir("images"), "notes.txt", b"hello")
    world.write(world.root_dir("videos"), "movie.mkv", b"v" * 11)
    world.write(world.root_dir("videos"), "sub/clip.MP4", b"v" * 12)
    world.write(world.root_dir("videos"), "cover.jpg", b"not-a-video")
    world.write(world.root_dir("voice"), "song.flac", b"a" * 9)
    world.write(world.root_dir("games"), "game.exe", b"e" * 20)
    world.write(world.root_dir("games"), "data.bin", b"d" * 30)
    mixed = world.mixed_dir()
    world.write(mixed, "x.jpg", b"x" * 3)
    world.write(mixed, "y.mp3", b"y" * 4)
    world.write(mixed, "sub/w.webp", b"w" * 6)
    world.write(mixed, "junk.bin", b"j" * 8)
    world.write(mixed, "readme.txt", b"r" * 2)

    report = world.inventory.scan()

    assert report.cancelled is False
    assert report.complete is True
    assert report.errors == ()
    assert report.volumes == world.provider.list_volumes()
    assert len(report.effective_roots) == len(report.roots)

    images_root = _root_by_category(report, "images")
    videos_root = _root_by_category(report, "videos")
    voice_root = _root_by_category(report, "voice")
    games_root = _root_by_category(report, "games")
    anime_root = _root_by_category(report, "anime")
    mixed_root = next(root for root in report.roots if root.root_id == MIXED_ROOT_ID)

    assert images_root.root_id == f"library:{world.library.list_roots('images')[0].id}"
    assert images_root.path == world.root_dir("images")
    assert images_root.volume_key == "VOLA"
    assert images_root.label == "Volume A"
    assert (images_root.size_bytes, images_root.file_count, images_root.error_count) == (
        5 + 7 + 5,
        3,
        0,
    )
    assert (videos_root.size_bytes, videos_root.file_count) == (
        11 + 12 + len(b"not-a-video"),
        3,
    )
    assert (voice_root.size_bytes, voice_root.file_count) == (9, 1)
    # Game installations count towards managed bytes but are not duplicate candidates.
    assert (games_root.size_bytes, games_root.file_count) == (50, 2)
    assert (anime_root.size_bytes, anime_root.file_count) == (0, 0)
    assert mixed_root.category == "mixed"
    assert mixed_root.path == mixed
    assert mixed_root.volume_key == "VOLA"
    assert (mixed_root.size_bytes, mixed_root.file_count) == (3 + 4 + 6 + 8 + 2, 5)
    assert all(root.covered_by is None for root in report.roots)

    assert len(report.files) == 8
    assert report.scanned_files == 8
    records = {record.relative_path: record for record in report.files}
    assert set(records) == {
        "a.jpg",
        "sub/b.PNG",
        "movie.mkv",
        "sub/clip.MP4",
        "song.flac",
        "x.jpg",
        "y.mp3",
        "sub/w.webp",
    }

    image_record = records["a.jpg"]
    assert image_record.path == world.root_dir("images") / "a.jpg"
    assert image_record.size_bytes == 5
    assert image_record.category == "images"
    assert image_record.root_id == images_root.root_id
    assert image_record.volume_key == "VOLA"
    assert image_record.modified_ns == (world.root_dir("images") / "a.jpg").stat().st_mtime_ns
    assert records["sub/b.PNG"].category == "images"
    assert records["sub/b.PNG"].path == world.root_dir("images") / "sub" / "b.PNG"
    assert records["movie.mkv"].category == "videos"
    assert records["sub/clip.MP4"].category == "videos"
    assert records["sub/clip.MP4"].relative_path == "sub/clip.MP4"
    assert records["song.flac"].category == "voice"
    assert records["x.jpg"].category == "images"
    assert records["x.jpg"].root_id == MIXED_ROOT_ID
    assert records["y.mp3"].category == "voice"
    assert records["sub/w.webp"].category == "images"
    assert all(record.volume_key == "VOLA" for record in records.values())
    # Non-media files, and images sitting in a videos root, are not duplicate candidates.
    assert "notes.txt" not in records
    assert "cover.jpg" not in records
    assert "game.exe" not in records
    assert "data.bin" not in records
    assert "junk.bin" not in records
    assert "readme.txt" not in records
    assert list(report.files) == sorted(
        report.files, key=lambda record: (natural_key(record.relative_path), record.root_id)
    )


def test_inventory_only_reads_file_metadata(tmp_path, resolver_class, monkeypatch) -> None:
    world = make_world(tmp_path, resolver_class)
    video = world.write(world.root_dir("videos"), "movie.mkv", b"secret" * 10)

    import builtins

    real_open = builtins.open
    opened: list[str] = []

    def guarded_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    report = world.inventory.scan()

    assert report.cancelled is False
    assert report.files[0].path == video
    assert report.files[0].size_bytes == 60
    assert all(str(video) != path for path in opened)


def test_identical_roots_are_counted_once_but_still_supply_their_media(
    tmp_path, resolver_class
) -> None:
    world = make_world(tmp_path, resolver_class)
    images_dir = world.root_dir("images")
    world.write(images_dir, "pic.jpg", b"p" * 10)
    world.write(images_dir, "clip.mkv", b"v" * 20)
    world.write(images_dir, "notes.txt", b"n" * 3)
    images_root = world.library.list_roots("images")[0]
    videos_root = world.library.add_root("videos", images_dir)

    report = world.inventory.scan()

    assert report.errors == ()
    assert len(report.roots) == 7  # five default roots + the new videos root + mixed
    assert len(report.effective_roots) == 6
    effective = {root.root_id: root for root in report.effective_roots}
    covered = next(root for root in report.roots if root.root_id == f"library:{images_root.id}")
    # The videos registration (category order) is accepted; the identical images root is covered.
    assert covered.covered_by == f"library:{videos_root.id}"
    assert covered.size_bytes == 0
    assert covered.file_count == 0
    accepted = effective[f"library:{videos_root.id}"]
    assert accepted.covered_by is None
    assert (accepted.size_bytes, accepted.file_count) == (33, 3)

    by_root = {(record.root_id, record.relative_path): record for record in report.files}
    assert set(by_root) == {
        (f"library:{videos_root.id}", "clip.mkv"),
        (f"library:{images_root.id}", "pic.jpg"),
    }
    assert by_root[(f"library:{videos_root.id}", "clip.mkv")].category == "videos"
    # The covered images registration still contributes its image candidate exactly once.
    assert by_root[(f"library:{images_root.id}", "pic.jpg")].category == "images"
    # Bytes are counted only once: through the effective root.
    assert sum(root.size_bytes for root in report.effective_roots) == 33


def test_nested_root_is_covered_by_parent_but_adds_its_own_media(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    outer = (world.vol_a / "outer").resolve()
    inner = outer / "inner"
    inner.mkdir(parents=True)
    (outer / "parent.mkv").write_bytes(b"v" * 40)
    (outer / "parent.jpg").write_bytes(b"j" * 5)
    (inner / "nested.jpg").write_bytes(b"i" * 7)
    (inner / "nested.mkv").write_bytes(b"m" * 9)
    outer_root = world.library.add_root("videos", outer)
    inner_root = world.library.add_root("images", inner)

    report = world.inventory.scan()

    assert report.errors == ()
    effective = {root.root_id: root for root in report.effective_roots}
    covered = next(root for root in report.roots if root.root_id == f"library:{inner_root.id}")
    assert covered.covered_by == f"library:{outer_root.id}"
    assert (covered.size_bytes, covered.file_count) == (0, 0)
    assert (
        effective[f"library:{outer_root.id}"].size_bytes,
        effective[f"library:{outer_root.id}"].file_count,
    ) == (61, 4)
    assert sum(root.size_bytes for root in report.effective_roots) == 61

    by_root = {(record.root_id, record.relative_path): record for record in report.files}
    assert set(by_root) == {
        (f"library:{outer_root.id}", "parent.mkv"),
        (f"library:{outer_root.id}", "inner/nested.mkv"),
        (f"library:{inner_root.id}", "nested.jpg"),
    }
    assert by_root[(f"library:{outer_root.id}", "parent.mkv")].category == "videos"
    assert by_root[(f"library:{inner_root.id}", "nested.jpg")].category == "images"


def test_inventory_does_not_follow_symlinks_or_junctions(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    videos = world.root_dir("videos")
    videos_root = world.library.list_roots("videos")[0]
    world.write(videos, "real.mkv", b"r" * 5)
    outside = tmp_path / "outside"
    world.write(outside, "leak.mkv", b"L" * 100)
    world.write(outside, "leak.jpg", b"J" * 50)
    link = videos / "linked"
    if not _make_directory_link(outside, link):
        pytest.skip("Directory links are not available on this system")
    file_alias = videos / "alias.mkv"
    try:
        os.symlink(outside / "leak.mkv", file_alias)
    except (OSError, NotImplementedError):
        pass

    report = world.inventory.scan()

    assert report.cancelled is False
    assert report.errors == ()
    assert [record.relative_path for record in report.files] == ["real.mkv"]
    root = next(item for item in report.roots if item.root_id == f"library:{videos_root.id}")
    assert (root.size_bytes, root.file_count, root.error_count) == (5, 1, 0)
    assert not any("leak" in str(record.path) for record in report.files)


def test_unreadable_directory_records_error_and_scan_continues(
    tmp_path, resolver_class, monkeypatch
) -> None:
    world = make_world(tmp_path, resolver_class)
    videos = world.root_dir("videos")
    videos_root = world.library.list_roots("videos")[0]
    world.write(videos, "ok.mkv", b"o" * 6)
    locked = videos / "locked"
    world.write(locked, "secret.mkv", b"s" * 100)
    world.write(world.root_dir("images"), "cover.jpg", b"c" * 8)
    real_read = inventory_module._read_directory

    def guarded_read(directory: Path):
        if Path(directory) == locked:
            raise PermissionError(13, "Access is denied", str(directory))
        return real_read(directory)

    monkeypatch.setattr(inventory_module, "_read_directory", guarded_read)
    report = world.inventory.scan()

    assert report.cancelled is False
    assert len(report.errors) == 1
    error = report.errors[0]
    assert error.path == str(locked)
    assert "Access is denied" in error.message
    assert error.root_id == f"library:{videos_root.id}"
    assert error.stage == "inventory"
    assert [record.relative_path for record in report.files] == ["cover.jpg", "ok.mkv"]
    root = next(item for item in report.roots if item.root_id == f"library:{videos_root.id}")
    assert (root.size_bytes, root.file_count, root.error_count) == (6, 1, 1)
    # The unreadable subtree was not counted.
    assert all("secret" not in str(record.path) for record in report.files)


def test_unreadable_root_records_error_and_other_roots_still_scan(
    tmp_path, resolver_class, monkeypatch
) -> None:
    world = make_world(tmp_path, resolver_class)
    games = world.root_dir("games")
    world.write(games, "hidden.exe", b"e" * 10)
    world.write(world.root_dir("images"), "cover.jpg", b"c" * 8)
    real_read = inventory_module._read_directory

    def guarded_read(directory: Path):
        if Path(directory) == games:
            raise PermissionError(13, "Access is denied", str(directory))
        return real_read(directory)

    monkeypatch.setattr(inventory_module, "_read_directory", guarded_read)
    report = world.inventory.scan()

    assert report.cancelled is False
    assert len(report.errors) == 1
    assert report.errors[0].path == str(games)
    games_root = _root_by_category(report, "games")
    assert (games_root.size_bytes, games_root.file_count, games_root.error_count) == (0, 0, 1)
    assert [record.relative_path for record in report.files] == ["cover.jpg"]


def test_vanished_file_is_recorded_and_skipped(tmp_path, resolver_class, monkeypatch) -> None:
    world = make_world(tmp_path, resolver_class)
    videos = world.root_dir("videos")
    videos_root = world.library.list_roots("videos")[0]
    world.write(videos, "stays.mkv", b"s" * 4)
    gone = world.write(videos, "gone.mkv", b"g" * 6)
    real_stat = inventory_module._entry_stat

    def guarded_stat(entry):
        if entry.name == "gone.mkv":
            raise FileNotFoundError(2, "The system cannot find the file specified", entry.path)
        return real_stat(entry)

    monkeypatch.setattr(inventory_module, "_entry_stat", guarded_stat)
    report = world.inventory.scan()

    assert report.cancelled is False
    assert len(report.errors) == 1
    assert report.errors[0].path == str(gone)
    assert report.errors[0].stage == "inventory"
    assert [record.relative_path for record in report.files] == ["stays.mkv"]
    root = next(item for item in report.roots if item.root_id == f"library:{videos_root.id}")
    assert (root.size_bytes, root.file_count, root.error_count) == (4, 1, 1)


def test_inventory_cancel_stops_early_and_flags_report(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    world.write(world.root_dir("images"), "a.jpg", b"a")
    world.write(world.root_dir("videos"), "b.mkv", b"b")
    state = {"cancel": False}
    calls: list[tuple[int, int, str]] = []

    def progress(done: int, total: int, message: str) -> None:
        calls.append((done, total, message))
        state["cancel"] = True

    report = world.inventory.scan(is_cancelled=lambda: state["cancel"], progress=progress)

    assert report.cancelled is True
    assert report.complete is False
    assert report.files == ()
    assert len(calls) == 1
    assert calls[0][0] == 0
    assert calls[0][2].startswith("inventory:")
    # Already cancelled before starting: nothing is walked.
    immediate = world.inventory.scan(is_cancelled=lambda: True)
    assert immediate.cancelled is True
    assert immediate.files == ()


def test_offline_roots_are_skipped_without_errors(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    world.write(world.root_dir("images"), "a.jpg", b"a")
    world.resolver.remove("VOLA")  # the whole volume is unplugged

    report = world.inventory.scan()

    assert report.cancelled is False
    assert report.errors == ()
    assert report.files == ()
    # Only the mixed folder (still present on the synthetic local path) is online.
    assert [root.root_id for root in report.roots] == [MIXED_ROOT_ID]
    assert report.effective_roots[0].size_bytes == 0

    # A missing mixed folder is simply offline, not an error.
    shutil.rmtree(world.mixed_dir())
    missing = world.inventory.scan()
    assert missing.cancelled is False
    assert missing.errors == ()
    assert missing.roots == ()
    assert missing.files == ()


def test_find_volume_for_path_prefers_most_specific_mount(tmp_path) -> None:
    outer = tmp_path / "disk"
    nested = outer / "mnt"
    sibling = tmp_path / "other"
    nested.mkdir(parents=True)
    sibling.mkdir()
    outer_volume = VolumeRecord("OUTER", "Outer", str(outer))
    nested_volume = VolumeRecord("NESTED", "Nested", str(nested))
    sibling_volume = VolumeRecord("SIBLING", "Sibling", str(sibling))
    volumes = [outer_volume, nested_volume, sibling_volume]

    assert find_volume_for_path(volumes, outer / "file.mkv") is outer_volume
    assert find_volume_for_path(volumes, nested / "file.mkv") is nested_volume
    assert find_volume_for_path(volumes, sibling / "deep" / "file.mkv") is sibling_volume
    assert find_volume_for_path(volumes, tmp_path / "elsewhere" / "x.mkv") is None
    assert find_volume_for_path([], outer / "file.mkv") is None


def test_volumes_are_attributed_per_mount(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    world.write(world.root_dir("images"), "a.jpg", b"a" * 3)
    world.library.add_root("videos", world.vol_b)
    world.write(world.vol_b, "movie.mkv", b"b" * 4)
    report = world.inventory.scan()

    assert report.errors == ()
    records = {record.relative_path: record for record in report.files}
    assert records["a.jpg"].volume_key == "VOLA"
    assert records["movie.mkv"].volume_key == "VOLB"
    assert records["movie.mkv"].root_id == f"library:{world.library.list_roots('videos')[-1].id}"
    volume_b_root = next(root for root in report.roots if root.path == world.vol_b)
    assert volume_b_root.volume_key == "VOLB"
    assert volume_b_root.category == "videos"


def test_static_volume_provider_keeps_its_values() -> None:
    volumes = [VolumeRecord("K", "Label", "M", 10, 4, 6)]
    provider = StaticVolumeProvider(volumes)
    assert provider.list_volumes() == tuple(volumes)


def test_windows_volume_provider_builds_serial_keys_and_capacities(monkeypatch) -> None:
    monkeypatch.setattr(inventory_module, "_windows_drive_roots", lambda: ("X:\\", "Y:\\", "Z:\\"))

    def fake_read(root: str):
        return {
            "X:\\": ("A1B2C3D4", "System", 1000, 600, 400),
            "Y:\\": ("", "Removable", 500, 100, 400),
            "Z:\\": ("A1B2C3D4", "Duplicate serial", 800, 200, 600),
        }.get(root)

    monkeypatch.setattr(inventory_module, "_windows_read_volume", fake_read)
    volumes = WindowsVolumeProvider().list_volumes()

    assert len(volumes) == 3
    system, removable, duplicate = volumes
    assert system.volume_key == "A1B2C3D4"
    assert (system.label, system.mount_path) == ("System", "X:\\")
    assert (system.total_bytes, system.used_bytes, system.free_bytes) == (1000, 600, 400)
    assert system.online is True
    # No serial: fall back to the canonical mount key.
    assert removable.volume_key == canonical_key("Y:\\")
    assert removable.label == "Removable"
    # A serial collision still yields distinct snapshot keys.
    assert duplicate.volume_key == f"A1B2C3D4@{canonical_key('Z:\\')}"
    assert len({volume.volume_key for volume in volumes}) == 3

    # A not-ready drive is skipped instead of failing the whole enumeration.
    monkeypatch.setattr(inventory_module, "_windows_read_volume", lambda root: None)
    assert WindowsVolumeProvider().list_volumes() == ()


def test_inventory_static_provider_does_not_touch_real_drives(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    other = StaticVolumeProvider([VolumeRecord("ONLY", "Only", str(tmp_path / "not-a-mount"))])
    inventory = StorageInventory(world.library, world.paths, other)
    report = inventory.scan()
    assert report.errors == ()
    assert [volume.volume_key for volume in report.volumes] == ["ONLY"]
    # Roots outside the provided volume still get scanned but have no volume key.
    assert all(root.volume_key == "" for root in report.roots)
