from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest
from junction_support import create_junction

from media_library.app import bootstrap
from media_library.moving import MoveError, MoveService


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    return bootstrap(tmp_path / "home", console_log=False)


def test_plan_and_same_volume_rename_with_history(tmp_path: Path) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "My Clip.mp4"
    _write(source, b"hello world")
    destination_dir = context.paths.home / "视频"
    plan = context.mover.plan_move(source, destination_dir, "videos")
    assert plan.category == "videos"
    assert plan.source == source.resolve()
    assert plan.destination_dir == destination_dir.resolve()
    assert plan.destination == (destination_dir / "My Clip.mp4").resolve()
    assert plan.conflict_renamed is False
    assert plan.original_name == plan.final_name == "My Clip.mp4"

    result = context.mover.execute_move(plan)
    assert result.status == "completed"
    assert result.method == "rename"
    assert result.file_count == 1
    assert result.bytes_moved == 11
    assert result.message is None
    assert result.record_id is not None
    assert not source.exists()
    assert plan.destination.read_bytes() == b"hello world"

    history = context.mover.recent_history()
    assert len(history) == 1
    record = history[0]
    assert record.id == result.record_id
    assert record.source_path == str(source.resolve())
    assert record.destination_path == str(plan.destination)
    assert record.original_name == "My Clip.mp4"
    assert record.final_name == "My Clip.mp4"
    assert record.category == "videos"
    assert record.method == "rename"
    assert record.conflict_renamed is False
    assert record.status == "completed"
    assert record.file_count == 1
    assert record.bytes_moved == 11
    assert record.message is None
    assert record.started_at and record.finished_at
    reopened = MoveService(context.database, context.paths.inbox_dir)
    assert reopened.recent_history()[0].id == record.id


def test_directory_and_file_conflicts_keep_both_without_overwriting(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    source_dir = context.paths.inbox_dir / "Pack"
    _write(source_dir / "a.txt", b"new-a")
    _write(source_dir / "sub" / "b.bin", b"new-b")
    (source_dir / "empty").mkdir()
    existing_dir = context.paths.home / "游戏" / "Pack"
    _write(existing_dir / "existing.txt", b"original")

    plan = context.mover.plan_move(source_dir, existing_dir.parent, "games")
    assert plan.conflict_renamed is True
    assert plan.original_name == "Pack"
    assert plan.final_name == "Pack (2)"
    assert plan.destination == existing_dir.parent.resolve() / "Pack (2)"
    result = context.mover.execute_move(plan)
    assert result.status == "completed"
    assert result.method == "rename"
    assert result.file_count == 2
    assert result.bytes_moved == len(b"new-a") + len(b"new-b")
    assert not source_dir.exists()
    assert (existing_dir / "existing.txt").read_bytes() == b"original"
    assert (plan.destination / "a.txt").read_bytes() == b"new-a"
    assert (plan.destination / "sub" / "b.bin").read_bytes() == b"new-b"
    assert (plan.destination / "empty").is_dir()
    record = context.mover.recent_history()[0]
    assert record.conflict_renamed is True
    assert record.original_name == "Pack"
    assert record.final_name == "Pack (2)"
    assert record.file_count == 2

    source_file = context.paths.inbox_dir / "clip.mp3"
    _write(source_file, b"new audio")
    existing_file = context.paths.home / "音声" / "clip.mp3"
    _write(existing_file, b"old audio")
    file_plan = context.mover.plan_move(source_file, existing_file.parent, "voice")
    assert file_plan.conflict_renamed is True
    assert file_plan.final_name == "clip (2).mp3"
    file_result = context.mover.execute_move(file_plan)
    assert file_result.status == "completed"
    assert existing_file.read_bytes() == b"old audio"
    assert file_plan.destination.read_bytes() == b"new audio"
    latest = context.mover.recent_history()[0]
    assert latest.final_name == "clip (2).mp3"
    assert latest.conflict_renamed is True
    assert latest.category == "voice"


def test_simulated_cross_volume_copy_verifies_then_deletes_source(
    tmp_path: Path, monkeypatch
) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Cross Pack"
    _write(source / "a.bin", b"abc")
    _write(source / "sub" / "b.bin", b"defgh")
    (source / "empty").mkdir()
    destination_dir = context.paths.home / "视频"
    plan = context.mover.plan_move(source, destination_dir, "videos")
    real_rename = os.rename
    calls: list[tuple[Path, Path]] = []

    def fake_rename(src, dst):
        calls.append((Path(src), Path(dst)))
        if Path(src) == plan.source:
            raise OSError(errno.EXDEV, "simulated cross-device link")
        return real_rename(src, dst)

    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    result = context.mover.execute_move(plan)
    assert result.method == "copy_verify_delete"
    assert result.status == "completed"
    assert result.file_count == 2
    assert result.bytes_moved == len(b"abc") + len(b"defgh")
    assert len(calls) == 2
    assert calls[0][0] == plan.source
    assert calls[1][1] == plan.destination
    assert ".media-library-tmp-" in calls[1][0].name
    assert not source.exists()
    assert (plan.destination / "a.bin").read_bytes() == b"abc"
    assert (plan.destination / "sub" / "b.bin").read_bytes() == b"defgh"
    assert (plan.destination / "empty").is_dir()
    assert list(destination_dir.glob(".Cross Pack*.media-library-tmp-*")) == []
    record = context.mover.recent_history()[0]
    assert record.method == "copy_verify_delete"
    assert record.status == "completed"
    assert record.file_count == 2
    assert record.bytes_moved == 8


def test_move_refuses_a_folder_that_contains_a_directory_junction(tmp_path: Path) -> None:
    context = _context(tmp_path)
    outside = tmp_path / "outside"
    _write(outside / "outside-secret.bin", b"outside-only")
    source = context.paths.inbox_dir / "Linked Pack"
    _write(source / "keep.bin", b"keep")
    create_junction(outside, source / "linked")
    destination_dir = context.paths.home / "视频"
    plan = context.mover.plan_move(source, destination_dir, "videos")

    with pytest.raises(MoveError, match="reparse"):
        context.mover.execute_move(plan)

    assert (source / "keep.bin").read_bytes() == b"keep"
    assert (source / "linked").is_junction()
    assert (outside / "outside-secret.bin").read_bytes() == b"outside-only"
    assert not plan.destination.exists()
    assert context.mover.recent_history() == []


def test_undo_refuses_a_destination_that_now_contains_a_directory_junction(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Pack"
    _write(source / "keep.bin", b"keep")
    destination_dir = context.paths.home / "游戏"
    moved = context.mover.execute_move(context.mover.plan_move(source, destination_dir, "games"))
    assert moved.record_id is not None
    outside = tmp_path / "outside"
    _write(outside / "outside-secret.bin", b"outside-only")
    create_junction(outside, destination_dir / "Pack" / "linked")

    with pytest.raises(MoveError, match="reparse"):
        context.mover.undo_move(moved.record_id)

    assert not source.exists()
    assert (destination_dir / "Pack" / "keep.bin").read_bytes() == b"keep"
    assert (destination_dir / "Pack" / "linked").is_junction()
    assert (outside / "outside-secret.bin").read_bytes() == b"outside-only"


def test_verification_failure_keeps_source_and_records_failed(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Broken Copy.bin"
    _write(source, b"original data")
    destination_dir = context.paths.home / "视频"
    plan = context.mover.plan_move(source, destination_dir, "videos")
    real_rename = os.rename

    def fake_rename(src, dst):
        if Path(src) == plan.source:
            raise OSError(errno.EXDEV, "simulated cross-device link")
        return real_rename(src, dst)

    def corrupt_copy(src, dst, *args, **kwargs):
        Path(dst).write_bytes(b"corrupted")

    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    monkeypatch.setattr("media_library.moving.shutil.copy2", corrupt_copy)
    with pytest.raises(MoveError):
        context.mover.execute_move(plan)
    assert source.read_bytes() == b"original data"
    assert not plan.destination.exists()
    assert list(destination_dir.glob(".Broken Copy*.media-library-tmp-*")) == []
    record = context.mover.recent_history()[0]
    assert record.status == "failed"
    assert record.method == "copy_verify_delete"
    assert record.file_count == 0
    assert record.bytes_moved == 0
    assert record.message
    assert record.destination_path == str(plan.destination)


def test_invalid_plans_and_race_never_overwrite(tmp_path: Path) -> None:
    context = _context(tmp_path)
    inbox = context.paths.inbox_dir
    source = inbox / "race.mp4"
    _write(source, b"source")
    destination_dir = context.paths.home / "视频"
    with pytest.raises(MoveError):
        context.mover.plan_move(source, destination_dir, "not-a-category")
    with pytest.raises(MoveError):
        context.mover.plan_move(source, destination_dir / "missing", "videos")
    outside = tmp_path / "outside.mp4"
    _write(outside)
    with pytest.raises(MoveError):
        context.mover.plan_move(outside, destination_dir, "videos")
    with pytest.raises(MoveError):
        context.mover.plan_move(tmp_path / "nope.mp4", destination_dir, "videos")

    folder = inbox / "Self Folder"
    (folder / "inside").mkdir(parents=True)
    with pytest.raises(MoveError):
        context.mover.plan_move(folder, folder / "inside", "videos")
    with pytest.raises(MoveError):
        context.mover.plan_move(folder, folder, "videos")

    plan = context.mover.plan_move(source, destination_dir, "videos")
    _write(plan.destination, b"appeared meanwhile")
    with pytest.raises(MoveError):
        context.mover.execute_move(plan)
    assert source.read_bytes() == b"source"
    assert plan.destination.read_bytes() == b"appeared meanwhile"
    assert context.mover.recent_history() == []


def test_undo_move_restores_the_inbox_tree_and_verifies_content(tmp_path: Path) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Pack"
    _write(source / "a.bin", b"abc")
    _write(source / "sub" / "b.bin", b"defgh")
    destination_dir = context.paths.home / "游戏"
    plan = context.mover.plan_move(source, destination_dir, "games")
    moved = context.mover.execute_move(plan)
    assert moved.status == "completed"
    record = context.mover.recent_history()[0]
    assert context.mover.undo_block_reason(record) is None

    undone = context.mover.undo_move(record.id)
    assert undone.record_id == record.id
    assert undone.restored_path == plan.source
    assert undone.moved_from == plan.destination
    assert undone.method == "rename"
    assert undone.file_count == 2
    assert undone.bytes_moved == 8
    assert (plan.source / "a.bin").read_bytes() == b"abc"
    assert (plan.source / "sub" / "b.bin").read_bytes() == b"defgh"
    assert not plan.destination.exists()
    # The original history row stays; a second undo is refused because the
    # moved item is no longer at its recorded destination.
    assert len(context.mover.recent_history()) == 1
    assert context.mover.undo_block_reason(record) == "destination_missing"
    with pytest.raises(MoveError):
        context.mover.undo_move(record.id)


def test_undo_move_never_overwrites_an_occupied_inbox_path(tmp_path: Path) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Clip.bin"
    _write(source, b"original")
    plan = context.mover.plan_move(source, context.paths.home / "视频", "videos")
    context.mover.execute_move(plan)
    record = context.mover.recent_history()[0]
    _write(source, b"new arrival")

    assert context.mover.undo_block_reason(record) == "source_occupied"
    with pytest.raises(MoveError):
        context.mover.undo_move(record.id)
    assert source.read_bytes() == b"new arrival"
    assert plan.destination.read_bytes() == b"original"


def test_undo_move_restores_conflict_renamed_destination_to_original_name(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    destination_dir = context.paths.home / "视频"
    _write(destination_dir / "Episode.mp4", b"old")
    source = context.paths.inbox_dir / "Episode.mp4"
    _write(source, b"new")
    plan = context.mover.plan_move(source, destination_dir, "videos")
    assert plan.conflict_renamed is True
    moved = context.mover.execute_move(plan)
    assert moved.status == "completed"
    assert plan.destination.name == "Episode (2).mp4"
    record = context.mover.recent_history()[0]
    assert context.mover.undo_block_reason(record) is None

    undone = context.mover.undo_move(record.id)
    assert undone.restored_path == (context.paths.inbox_dir / "Episode.mp4").resolve()
    assert (context.paths.inbox_dir / "Episode.mp4").read_bytes() == b"new"
    assert not plan.destination.exists()
    assert (destination_dir / "Episode.mp4").read_bytes() == b"old"


def test_undo_move_supports_cross_volume_copy_verify_delete(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Cross Undo"
    _write(source / "a.bin", b"abc")
    _write(source / "sub" / "b.bin", b"defgh")
    plan = context.mover.plan_move(source, context.paths.home / "视频", "videos")
    real_rename = os.rename

    def fake_rename(src, dst):
        if Path(src) == plan.destination and Path(dst) == plan.source:
            raise OSError(errno.EXDEV, "simulated cross-device link")
        return real_rename(src, dst)

    moved = context.mover.execute_move(plan)
    assert moved.status == "completed"
    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    record = context.mover.recent_history()[0]
    undone = context.mover.undo_move(record.id)
    assert undone.method == "copy_verify_delete"
    assert (plan.source / "a.bin").read_bytes() == b"abc"
    assert (plan.source / "sub" / "b.bin").read_bytes() == b"defgh"
    assert not plan.destination.exists()
