from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from storage_support import StorageWorld, make_world

from media_library.storage import (
    DiskUsageRecord,
    DiskUsageReport,
    DiskUsageService,
    StaticVolumeProvider,
    VolumeRecord,
)
from media_library.storage import inventory as inventory_module

_SNAPSHOT_COLUMNS = (
    "volume_key, label, mount_path, total_bytes, used_bytes, free_bytes, "
    "managed_bytes, managed_root_count, media_percent, online, captured_at"
)


def _service(world: StorageWorld, volumes=None) -> DiskUsageService:
    provider = StaticVolumeProvider(world.volumes if volumes is None else volumes)
    return DiskUsageService(world.database, world.paths, world.library, provider)


def _snapshot_rows(world: StorageWorld) -> list[tuple]:
    connection = world.database.connect()
    try:
        rows = connection.execute(
            f"SELECT {_SNAPSHOT_COLUMNS} FROM disk_usage_snapshots ORDER BY volume_key"
        ).fetchall()
    finally:
        connection.close()
    return [tuple(row) for row in rows]


def _file_state(root: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(path.relative_to(root)): (path.stat().st_size, path.read_bytes())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _media_state(world: StorageWorld) -> dict[str, tuple[int, bytes]]:
    """Media files below every managed root (the database under data/ is excluded)."""
    state: dict[str, tuple[int, bytes]] = {}
    for category in ("games", "anime", "videos", "images", "voice"):
        root = world.root_dir(category)
        state.update({f"{category}/{name}": value for name, value in _file_state(root).items()})
    state.update({f"mixed/{name}": value for name, value in _file_state(world.mixed_dir()).items()})
    return state


def _record(report: DiskUsageReport, volume_key: str) -> DiskUsageRecord:
    return next(record for record in report.records if record.volume_key == volume_key)


def _seed_media(world: StorageWorld) -> None:
    world.write(world.root_dir("images"), "a.jpg", b"a" * 10)
    world.write(world.root_dir("images"), "b.jpg", b"b" * 20)
    world.write(world.root_dir("videos"), "v.mkv", b"v" * 30)
    world.write(world.root_dir("games"), "game.exe", b"g" * 40)
    world.write(world.root_dir("games"), "data.bin", b"d" * 50)
    world.write(world.mixed_dir(), "m.mp3", b"m" * 5)


def test_scan_aggregates_managed_bytes_and_commits_snapshots(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    _seed_media(world)
    before = _media_state(world)
    service = _service(world)

    report = service.scan()

    assert isinstance(report, DiskUsageReport)
    assert report.cancelled is False
    assert report.committed is True
    assert report.errors == ()
    assert report.unassigned_managed_bytes == 0
    assert report.unassigned_managed_root_count == 0
    assert report.online_records == report.records
    assert report.previous_records == ()
    assert report.has_previous_data is False
    assert [record.volume_key for record in report.records] == ["VOLA", "VOLB"]

    vol_a = _record(report, "VOLA")
    # 10 + 20 (images) + 30 (videos) + 40 + 50 (games, counted as managed bytes) + 5 (mixed)
    assert vol_a.managed_bytes == 155
    # Five default library roots plus the mixed-collections folder.
    assert vol_a.managed_root_count == 6
    assert (vol_a.label, vol_a.mount_path) == ("Volume A", str(world.vol_a))
    assert (vol_a.total_bytes, vol_a.used_bytes, vol_a.free_bytes) == (1000, 400, 600)
    assert vol_a.media_percent == pytest.approx(15.5)
    assert vol_a.used_percent == pytest.approx(40.0)
    assert vol_a.online is True
    assert vol_a.from_previous_snapshot is False
    assert vol_a.is_cached is False
    assert vol_a.captured_at == report.captured_at
    assert vol_a.captured_at

    vol_b = _record(report, "VOLB")
    assert (vol_b.managed_bytes, vol_b.managed_root_count) == (0, 0)
    assert vol_b.media_percent == pytest.approx(0.0)
    assert vol_b.used_percent == pytest.approx(25.0)
    assert vol_b.online is True
    assert vol_b.from_previous_snapshot is False

    rows = _snapshot_rows(world)
    assert len(rows) == 2
    stored = {row[0]: row for row in rows}
    assert stored["VOLA"][1:] == (
        "Volume A",
        str(world.vol_a),
        1000,
        400,
        600,
        155,
        6,
        pytest.approx(15.5),
        1,
        vol_a.captured_at,
    )
    assert stored["VOLB"][6:10] == (0, 0, 0.0, 1)

    # A read-only overview: every media file is still present with identical bytes.
    assert _media_state(world) == before


def test_identical_root_registration_is_not_counted_twice(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    images_dir = world.root_dir("images")
    world.write(images_dir, "pic.jpg", b"p" * 10)
    world.write(images_dir, "clip.mkv", b"v" * 20)
    service = _service(world)

    first = service.scan()
    assert first.committed is True
    before = _record(first, "VOLA")
    assert (before.managed_bytes, before.managed_root_count) == (30, 6)

    # Register the very same folder again under another category.
    world.library.add_root("videos", images_dir)
    second = service.scan()

    after = _record(second, "VOLA")
    assert second.committed is True
    assert (after.managed_bytes, after.managed_root_count) == (30, 6)
    assert after.managed_bytes == before.managed_bytes
    assert after.managed_root_count == before.managed_root_count


def test_nested_root_bytes_are_counted_only_through_the_parent(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    outer = (world.vol_a / "outer").resolve()
    inner = outer / "inner"
    inner.mkdir(parents=True)
    (outer / "parent.mkv").write_bytes(b"v" * 40)
    (inner / "nested.jpg").write_bytes(b"i" * 7)
    world.library.add_root("videos", outer)
    world.library.add_root("images", inner)
    service = _service(world)

    report = service.scan()

    vol_a = _record(report, "VOLA")
    # One extra effective root (outer); the nested images root is covered.
    assert vol_a.managed_root_count == 7  # games, anime, videos, images, voice, mixed, outer
    assert vol_a.managed_bytes == 47
    assert report.committed is True


def test_offline_volume_reports_previous_snapshot_and_is_kept(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    _seed_media(world)
    # Put a managed root on volume B so its snapshot carries non-zero data.
    world.library.add_root("images", world.vol_b)
    world.write(world.vol_b, "b_pic.jpg", b"B" * 12)
    service = _service(world)

    first = service.scan()
    assert first.committed is True
    first_b = _record(first, "VOLB")
    assert (first_b.managed_bytes, first_b.managed_root_count) == (12, 1)
    assert first_b.media_percent == pytest.approx(0.6)
    assert first_b.online is True
    first_a = _record(first, "VOLA")
    first_rows = _snapshot_rows(world)

    # The cached view flags every stored record as previous data.
    cached = service.load_cached_report()
    assert cached.committed is False
    assert cached.cancelled is False
    assert cached.online_records == ()
    assert len(cached.records) == 2
    assert all(record.from_previous_snapshot for record in cached.records)
    assert all(record.is_cached for record in cached.records)
    assert all(record.online is False for record in cached.records)
    cached_a = _record(cached, "VOLA")
    cached_b = _record(cached, "VOLB")
    assert cached_a.managed_bytes == first_a.managed_bytes
    assert cached_b.managed_bytes == 12
    assert cached_b.captured_at == first_b.captured_at

    # Volume B is unplugged; volume A gets one more file.
    world.resolver.remove("VOLB")
    world.write(world.root_dir("voice"), "new.flac", b"n" * 7)
    offline_service = _service(world, [world.volumes[0]])

    second = offline_service.scan()

    assert second.committed is True
    assert second.cancelled is False
    assert [record.volume_key for record in second.records] == ["VOLA", "VOLB"]
    online_a = _record(second, "VOLA")
    assert online_a.online is True
    assert online_a.from_previous_snapshot is False
    assert online_a.managed_bytes == first_a.managed_bytes + 7  # voice root gained 7 bytes
    assert online_a.managed_root_count == 6

    offline_b = _record(second, "VOLB")
    assert offline_b.online is False
    assert offline_b.from_previous_snapshot is True
    assert offline_b.is_cached is True
    assert (offline_b.managed_bytes, offline_b.managed_root_count) == (12, 1)
    assert offline_b.media_percent == pytest.approx(0.6)
    assert offline_b.captured_at == first_b.captured_at
    assert (offline_b.label, offline_b.mount_path) == ("Volume B", str(world.vol_b))
    assert (offline_b.total_bytes, offline_b.used_bytes, offline_b.free_bytes) == (
        2000,
        500,
        1500,
    )
    assert second.has_previous_data is True
    assert second.previous_records == (offline_b,)

    # Volume B's stored row is preserved (and the online column stays as captured).
    rows_after = _snapshot_rows(world)
    stored = {row[0]: row for row in rows_after}
    old = {row[0]: row for row in first_rows}
    assert stored["VOLB"] == old["VOLB"]
    assert stored["VOLA"][6] == first_a.managed_bytes + 7
    assert stored["VOLA"][10] == online_a.captured_at
    assert stored["VOLA"][9] == 1


def test_cancelled_scan_does_not_overwrite_previous_snapshot(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    _seed_media(world)
    service = _service(world)
    first = service.scan()
    assert first.committed is True
    rows_before = _snapshot_rows(world)

    # Immediate cancellation.
    world.write(world.root_dir("voice"), "extra.flac", b"x" * 99)
    cancelled = service.scan(is_cancelled=lambda: True)
    assert cancelled.cancelled is True
    assert cancelled.committed is False
    assert cancelled.online_records == ()
    # Only the previous snapshot is shown, flagged as cached.
    assert {record.volume_key for record in cancelled.records} == {"VOLA", "VOLB"}
    assert all(record.from_previous_snapshot for record in cancelled.records)
    assert _snapshot_rows(world) == rows_before
    # The media file written for the test is intact; nothing was cleaned up.
    assert (world.root_dir("voice") / "extra.flac").read_bytes() == b"x" * 99

    # Cancellation in the middle of the walk (after the first progress tick).
    state_cancel = {"cancel": False}

    def progress(done: int, total: int, message: str) -> None:
        state_cancel["cancel"] = True

    mid = service.scan(is_cancelled=lambda: state_cancel["cancel"], progress=progress)
    assert mid.cancelled is True
    assert mid.committed is False
    assert mid.online_records == ()
    assert _snapshot_rows(world) == rows_before

    # The untouched files (other than the extra voice file) are still there.
    assert (world.root_dir("images") / "a.jpg").read_bytes() == b"a" * 10


def test_failed_scan_with_read_errors_does_not_overwrite_snapshot(
    tmp_path, resolver_class, monkeypatch
) -> None:
    world = make_world(tmp_path, resolver_class)
    _seed_media(world)
    service = _service(world)
    first = service.scan()
    assert first.committed is True
    rows_before = _snapshot_rows(world)

    # Add a locked folder and make it unreadable for the duration of one scan.
    world.write(world.root_dir("videos"), "locked/secret.mkv", b"s" * 7)
    locked = world.root_dir("videos") / "locked"
    real_read = inventory_module._read_directory

    def guarded_read(directory: Path):
        if Path(directory) == locked:
            raise PermissionError(13, "Access is denied", str(directory))
        return real_read(directory)

    with monkeypatch.context() as patch:
        patch.setattr(inventory_module, "_read_directory", guarded_read)
        failed = service.scan()

    assert failed.cancelled is False
    assert failed.committed is False
    assert len(failed.errors) == 1
    assert failed.errors[0].path == str(locked)
    # The scan reports what it saw plus cached offline volumes, but nothing is written.
    online = _record(failed, "VOLA")
    assert online.online is True
    assert online.from_previous_snapshot is False
    assert online.managed_bytes == 155  # the unreadable folder was not counted
    assert failed.committed is False
    assert _snapshot_rows(world) == rows_before

    # Once the folder is readable again the next scan commits normally.
    recovered = service.scan()
    assert recovered.committed is True
    assert recovered.errors == ()
    assert _record(recovered, "VOLA").managed_bytes == 155 + 7
    assert _snapshot_rows(world) != rows_before


def test_snapshot_write_is_atomic_when_one_volume_fails(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    _seed_media(world)
    service = _service(world)
    assert service.scan().committed is True
    rows_before = _snapshot_rows(world)

    connection = world.database.connect()
    try:
        connection.execute(
            """
            CREATE TRIGGER fail_snapshot
            BEFORE UPDATE ON disk_usage_snapshots
            WHEN NEW.volume_key = 'VOLB'
            BEGIN
                SELECT RAISE(ABORT, 'boom');
            END
            """
        )
        connection.commit()
    finally:
        connection.close()

    # More data on volume A would update its row; the volume B update aborts.
    world.write(world.root_dir("voice"), "extra.flac", b"e" * 21)
    with pytest.raises(sqlite3.Error):
        service.scan()

    # The whole transaction rolled back: volume A's row was not updated either.
    assert _snapshot_rows(world) == rows_before

    connection = world.database.connect()
    try:
        connection.execute("DROP TRIGGER fail_snapshot")
        connection.commit()
    finally:
        connection.close()
    recovered = service.scan()
    assert recovered.committed is True
    assert _record(recovered, "VOLA").managed_bytes == 155 + 21
    assert _snapshot_rows(world) != rows_before


def test_zero_capacity_volume_has_zero_media_percent(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    zero = VolumeRecord("VOLA", "Zero", str(world.vol_a), 0, 0, 0)
    world.write(world.root_dir("images"), "a.jpg", b"a" * 10)
    report = _service(world, [zero]).scan()

    assert report.committed is True
    record = _record(report, "VOLA")
    assert record.managed_bytes == 10
    assert record.total_bytes == 0
    assert record.media_percent == 0.0
    assert record.used_percent == 0.0
    assert _snapshot_rows(world)[0][8] == 0.0


def test_cached_report_is_empty_before_first_scan(tmp_path, resolver_class) -> None:
    world = make_world(tmp_path, resolver_class)
    service = _service(world)
    cached = service.load_cached_report()
    assert cached.records == ()
    assert cached.committed is False
    assert cached.has_previous_data is False


def test_managed_root_without_a_known_volume_is_reported_as_unassigned(
    tmp_path, resolver_class
) -> None:
    world = make_world(tmp_path, resolver_class)
    world.write(world.root_dir("images"), "a.jpg", b"a" * 10)
    provider_volumes = [VolumeRecord("VOLA", "Volume A", str(world.vol_b), 500, 100, 400)]
    report = _service(world, provider_volumes).scan()

    assert report.committed is True
    # VOLA (mounted on volume B's path) has no managed roots; roots on volume A
    # cannot be attributed to any listed volume.
    record = _record(report, "VOLA")
    assert (record.managed_bytes, record.managed_root_count) == (0, 0)
    assert report.unassigned_managed_bytes == 10
    # Five default library roots plus the mixed folder, all outside the listed volume.
    assert report.unassigned_managed_root_count == 6
