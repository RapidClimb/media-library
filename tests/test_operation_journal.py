"""B1: operation journal state machine, reconciliation, and integration."""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library import backup as backup_module
from media_library import moving as moving_module
from media_library.app import bootstrap
from media_library.backup import BackupError, BackupService
from media_library.moving import MoveError, MoveService
from media_library.operation_journal import (
    OperationJournal,
    OperationJournalError,
)
from media_library.ui.maintenance_dialog import MaintenanceDialog


def _write(path: Path, data: bytes | str = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)


def _context(tmp_path: Path, name: str = "home"):
    return bootstrap(tmp_path / name, console_log=False)


def _journal(context) -> OperationJournal:
    return OperationJournal(context.database)


def _move_plan(context, name: str = "Clip.mp4", data: bytes = b"payload"):
    source = context.paths.inbox_dir / name
    _write(source, data)
    destination_dir = context.paths.home / "视频"
    return context.mover.plan_move(source, destination_dir, "videos")


def test_state_machine_transitions_idempotency_and_invalid_moves(tmp_path: Path) -> None:
    context = _context(tmp_path)
    journal = _journal(context)

    op_id = journal.begin("demo", "key-1", {"alpha": 1})
    assert journal.begin("demo", "key-1", {"alpha": 999}) == op_id
    with pytest.raises(OperationJournalError):
        journal.begin("other-kind", "key-1", {})

    journal.mark_prepared(op_id)
    journal.mark_prepared(op_id)
    journal.mark_applied(op_id, "first", detail="one")
    journal.mark_applied(op_id, "first", detail="one")
    journal.mark_applied(op_id, "second", detail="two")
    journal.mark_done(op_id)
    journal.mark_done(op_id)

    op = journal.get(op_id)
    assert op is not None and op.state == "done"
    assert op.payload["alpha"] == 1
    assert [r.resource for r in journal.resources(op_id)] == ["first", "second"]

    with pytest.raises(OperationJournalError):
        journal.mark_failed(op_id, "late failure")
    with pytest.raises(OperationJournalError):
        journal.mark_needs_attention(op_id, "late attention")
    with pytest.raises(OperationJournalError):
        journal.mark_applied(op_id, "third")

    failed_id = journal.begin("demo", "key-2", {})
    journal.mark_prepared(failed_id)
    journal.mark_failed(failed_id, "disk full", retryable=True)
    journal.mark_failed(failed_id, "should not overwrite", retryable=False)
    failed = journal.get(failed_id)
    assert failed is not None and failed.state == "failed"
    assert failed.retryable is True and failed.last_error == "disk full"
    with pytest.raises(OperationJournalError):
        journal.mark_done(failed_id)
    with pytest.raises(OperationJournalError):
        journal.mark_prepared(failed_id)

    attention_id = journal.begin("demo", "key-3", {})
    journal.mark_needs_attention(attention_id, "manual review")
    journal.mark_needs_attention(attention_id, "different message")
    attention = journal.get(attention_id)
    assert attention is not None and attention.state == "needs_attention"
    assert attention.last_error == "manual review"
    assert [op.id for op in journal.needs_attention()] == [attention_id]
    with pytest.raises(OperationJournalError):
        journal.mark_done(attention_id)
    with pytest.raises(OperationJournalError):
        journal.mark_prepared(attention_id)

    with pytest.raises(OperationJournalError):
        journal.mark_done(99999)


def test_payload_and_error_redaction_never_store_credentials(tmp_path: Path, caplog) -> None:
    context = _context(tmp_path)
    journal = _journal(context)
    payload = {
        "source_path": "/media/item",
        "password": "super-secret-password",
        "nested": {
            "api_token": "token-value",
            "note": "password=hunter2 authorization: Bearer abc",
            "blob": b"\x00\x01\x02",
        },
        "proxy": "https://user:pass@example.test/api",
    }
    op_id = journal.begin("demo", "redaction", payload)
    stored = journal.get(op_id)
    assert stored is not None
    encoded = json.dumps(stored.payload)
    for secret in (
        "super-secret-password",
        "token-value",
        "hunter2",
        "Bearer abc",
        "user:pass@",
        "\\u0000",
    ):
        assert secret not in encoded
    assert stored.payload["password"] == "[redacted]"
    assert stored.payload["nested"]["api_token"] == "[redacted]"
    assert stored.payload["nested"]["blob"] == "[binary omitted]"

    journal.mark_failed(
        op_id,
        "download token=secret-token password=another-secret failed",
        retryable=True,
    )
    failed = journal.get(op_id)
    assert failed is not None
    assert "secret-token" not in failed.last_error
    assert "another-secret" not in failed.last_error
    assert "[redacted]" in failed.last_error

    long_op = journal.begin("demo", "large-string", {"blob": "x" * (70 * 1024)})
    stored_long = journal.get(long_op)
    assert stored_long is not None and len(stored_long.payload["blob"]) <= 1000


def test_payload_size_limit_is_enforced(tmp_path: Path) -> None:
    context = _context(tmp_path)
    journal = _journal(context)
    # Each string is capped at 1,000 chars by sanitisation; 120 keys exceed 64 KiB.
    with pytest.raises(OperationJournalError, match="size limit"):
        journal.begin("demo", "large-map", {f"key{i}": "y" * 1000 for i in range(120)})


def test_move_journal_success_and_idempotent_retry(tmp_path: Path) -> None:
    context = _context(tmp_path)
    plan = _move_plan(context, "Episode.mp4", b"video-bytes")
    result = context.mover.execute_move(plan, idempotency_key="move-1")
    assert result.status == "completed" and result.operation_id is not None
    op = _journal(context).get(result.operation_id)
    assert op is not None and op.kind == "move" and op.state == "done"
    assert op.payload["source_path"] == str(plan.source)
    assert op.payload["destination_path"] == str(plan.destination)
    assert op.payload["record_id"] == result.record_id
    resources = _journal(context).resources(op.id)
    assert [item.resource for item in resources] == ["filesystem"]
    assert resources[0].detail == "rename:completed"

    history_count = len(context.mover.recent_history())
    retry = context.mover.execute_move(plan, idempotency_key="move-1")
    assert retry.record_id == result.record_id
    assert retry.operation_id == result.operation_id
    assert retry.status == "completed"
    assert len(context.mover.recent_history()) == history_count

    other = _move_plan(context, "Other.mp4", b"other")
    with pytest.raises(MoveError, match="different move"):
        context.mover.execute_move(other, idempotency_key="move-1")
    assert len(context.mover.recent_history()) == history_count


def test_move_failure_records_failed_operation_and_retry_is_blocked(
    tmp_path: Path, monkeypatch
) -> None:
    context = _context(tmp_path)
    plan = _move_plan(context, "Locked.mp4")

    def fail_rename(src, dst):
        raise PermissionError(errno.EACCES, "simulated denied rename")

    monkeypatch.setattr("media_library.moving.os.rename", fail_rename)
    with pytest.raises(MoveError):
        context.mover.execute_move(plan, idempotency_key="move-fail")
    op = _journal(context).get_by_key("move-fail")
    assert op is not None and op.state == "failed"
    assert op.retryable is True and "PermissionError" in op.last_error
    assert plan.source.exists() and not plan.destination.exists()
    assert context.mover.recent_history()[0].status == "failed"
    assert _journal(context).needs_attention() == ()

    with pytest.raises(MoveError, match="already failed"):
        context.mover.execute_move(plan, idempotency_key="move-fail")
    assert len(context.mover.recent_history()) == 1


def test_move_history_failure_is_finalized_by_reconciliation(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    plan = _move_plan(context, "Recover.mp4", b"recover-me")
    original_record_on = MoveService._record_on

    def broken_record_on(self, *args, **kwargs):
        raise sqlite3.OperationalError("simulated history write failure")

    monkeypatch.setattr(MoveService, "_record_on", broken_record_on)
    result = context.mover.execute_move(plan, idempotency_key="move-history-fail")
    assert result.record_id is None
    assert result.status == "completed"
    assert plan.destination.exists() and not plan.source.exists()
    assert context.mover.recent_history() == []
    journal = _journal(context)
    op = journal.get_by_key("move-history-fail")
    assert op is not None and op.state == "applied"

    monkeypatch.setattr(MoveService, "_record_on", original_record_on)
    report = journal.reconcile()
    assert report.finalized == (op.id,)
    assert journal.get(op.id).state == "done"
    history = context.mover.recent_history()
    assert len(history) == 1
    record = history[0]
    assert record.status == "completed" and record.file_count == 1
    assert record.source_path == str(plan.source)
    assert record.destination_path == str(plan.destination)
    assert journal.get(op.id).payload["record_id"] == record.id

    again = journal.reconcile()
    assert not again.changed
    assert len(context.mover.recent_history()) == 1


def test_partial_copy_keeps_partial_history_and_journal_and_reconciles(
    tmp_path: Path, monkeypatch
) -> None:
    context = _context(tmp_path)
    source = context.paths.inbox_dir / "Partial Pack"
    _write(source / "a.bin", b"abc")
    destination_dir = context.paths.home / "视频"
    plan = context.mover.plan_move(source, destination_dir, "videos")
    real_rename = os.rename

    def fake_rename(src, dst):
        if Path(src) == plan.source:
            raise OSError(errno.EXDEV, "simulated cross-device link")
        return real_rename(src, dst)

    real_remove = moving_module._remove_path

    def fail_source_cleanup(path):
        if Path(path) == plan.source:
            raise OSError("simulated locked source")
        return real_remove(path)

    monkeypatch.setattr("media_library.moving.os.rename", fake_rename)
    monkeypatch.setattr(moving_module, "_remove_path", fail_source_cleanup)
    result = context.mover.execute_move(plan, idempotency_key="partial-move")
    assert result.status == "partial" and result.method == "copy_verify_delete"
    assert source.exists() and plan.destination.exists()
    record = context.mover.recent_history()[0]
    assert record.status == "partial" and "Source cleanup failed" in (record.message or "")
    journal = _journal(context)
    op = journal.get_by_key("partial-move")
    assert op is not None and op.state == "done"
    assert op.payload["status"] == "partial"
    assert journal.resources(op.id)[0].detail == "copy_verify_delete:partial"

    # Simulated crash after the journal recorded partial but before history/done.
    crash_plan = _move_plan(context, "CrashPartial.bin", b"xy")
    _write(crash_plan.destination, b"xy")
    crash_op = journal.begin(
        "move",
        "partial-crash",
        {
            "category": "videos",
            "source_path": str(crash_plan.source),
            "destination_path": str(crash_plan.destination),
            "original_name": crash_plan.original_name,
            "final_name": crash_plan.final_name,
            "conflict_renamed": False,
            "method": "copy_verify_delete",
            "status": "partial",
            "file_count": 1,
            "bytes_moved": 2,
            "message": "Source cleanup failed: simulated",
            "started_at": "2026-01-01T00:00:00+00:00",
        },
    )
    journal.mark_applied(crash_op, "filesystem", detail="copy_verify_delete:partial")
    report = journal.reconcile()
    assert crash_op in report.finalized
    assert journal.get(crash_op).state == "done"
    crash_history = [
        row
        for row in context.mover.recent_history()
        if row.destination_path == str(crash_plan.destination)
    ]
    assert len(crash_history) == 1 and crash_history[0].status == "partial"


def test_reconciliation_never_replays_untrusted_paths_and_finalizes_completed_move(
    tmp_path: Path, caplog
) -> None:
    context = _context(tmp_path)
    journal = _journal(context)
    plan = _move_plan(context, "NeverReplay.mp4", b"keep-source")
    interrupted = journal.begin(
        "move",
        "interrupted-intent",
        {
            "category": "videos",
            "source_path": str(plan.source),
            "destination_path": str(plan.destination),
            "original_name": plan.original_name,
            "final_name": plan.final_name,
            "conflict_renamed": False,
            "started_at": "2026-01-01T00:00:00+00:00",
        },
    )
    journal.mark_prepared(interrupted)
    report = journal.reconcile()
    assert report.failed == (interrupted,)
    op = journal.get(interrupted)
    assert op is not None and op.state == "failed" and op.retryable is True
    assert plan.source.read_bytes() == b"keep-source"
    assert not plan.destination.exists()
    assert context.mover.recent_history() == []
    assert not journal.reconcile().changed

    completed_plan = _move_plan(context, "AlreadyMoved.mp4", b"done")
    _write(completed_plan.destination, b"done")
    completed_plan.source.unlink()
    completed = journal.begin(
        "move",
        "completed-crash",
        {
            "category": "videos",
            "source_path": str(completed_plan.source),
            "destination_path": str(completed_plan.destination),
            "original_name": completed_plan.original_name,
            "final_name": completed_plan.final_name,
            "conflict_renamed": False,
            "started_at": "2026-01-01T00:00:01+00:00",
        },
    )
    journal.mark_prepared(completed)
    journal.mark_applied(completed, "filesystem", detail="rename:completed")
    report = journal.reconcile()
    assert report.finalized == (completed,)
    row = next(
        item
        for item in context.mover.recent_history()
        if item.destination_path == str(completed_plan.destination)
    )
    assert row.status == "completed" and row.file_count == 1 and row.bytes_moved == 4

    unknown = journal.begin("mystery", "unknown-1", {"secret": "password=abc"})
    report = journal.reconcile()
    assert report.attention == (unknown,)
    assert journal.get(unknown).state == "needs_attention"
    assert not journal.reconcile().changed
    assert "password=abc" not in caplog.text


def test_undo_journal_success_idempotency_and_reconciliation(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    plan = _move_plan(context, "Undo.mp4", b"undo-bytes")
    moved = context.mover.execute_move(plan)
    assert moved.record_id is not None
    journal = _journal(context)

    undone = context.mover.undo_move(moved.record_id, idempotency_key="undo-1")
    assert undone.operation_id is not None
    assert plan.source.read_bytes() == b"undo-bytes"
    assert not plan.destination.exists()
    op = journal.get(undone.operation_id)
    assert op is not None and op.kind == "undo" and op.state == "done"
    assert op.payload["history_record_id"] == moved.record_id
    assert journal.resources(op.id)[0].detail == "rename:completed"

    retry = context.mover.undo_move(moved.record_id, idempotency_key="undo-1")
    assert retry.operation_id == undone.operation_id
    assert retry.file_count == 1 and retry.bytes_moved == len(b"undo-bytes")
    assert plan.source.read_bytes() == b"undo-bytes"

    # Crash after undo rename but before journal finalization.
    source = context.paths.inbox_dir / "UndoCrash.bin"
    _write(source, b"restored")
    destination = context.paths.home / "视频" / "UndoCrash.bin"
    pending = journal.begin(
        "undo",
        "undo-crash-done",
        {
            "history_record_id": 999,
            "source_path": str(destination),
            "destination_path": str(source),
            "started_at": "2026-01-01T00:00:02+00:00",
        },
    )
    journal.mark_prepared(pending)
    journal.mark_applied(pending, "filesystem", detail="rename:completed")
    report = journal.reconcile()
    assert pending in report.finalized
    assert journal.get(pending).state == "done"


def test_undo_failure_records_retryable_failure_without_moving(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    plan = _move_plan(context, "UndoFail.bin", b"still-moved")
    moved = context.mover.execute_move(plan)
    assert moved.record_id is not None

    def fail_rename(src, dst):
        raise PermissionError(errno.EACCES, "simulated denied undo rename")

    monkeypatch.setattr("media_library.moving.os.rename", fail_rename)
    with pytest.raises(MoveError):
        context.mover.undo_move(moved.record_id, idempotency_key="undo-fail")
    op = _journal(context).get_by_key("undo-fail")
    assert op is not None and op.state == "failed" and op.retryable is True
    assert plan.destination.read_bytes() == b"still-moved"
    assert not plan.source.exists()
    with pytest.raises(MoveError, match="already failed"):
        context.mover.undo_move(moved.record_id, idempotency_key="undo-fail")


def _world(tmp_path: Path, name: str, folder: str = "星灯物語"):
    home = tmp_path / name
    media = home / "游戏" / folder / "Game.exe"
    _write(media, b"game")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    return context, home, media


def _metadata_payload(context, item, fields: list[dict]) -> dict:
    with closing(context.database.connect()) as connection:
        root = connection.execute(
            "SELECT id, category, volume_serial, relative_path FROM library_roots WHERE id = ?",
            (item.root_id,),
        ).fetchone()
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
            "library_items": [
                {
                    "id": item.id,
                    "root_id": item.root_id,
                    "relative_path": item.relative_path,
                    "name": item.name,
                    "category": item.category,
                }
            ],
            "item_metadata_fields": fields,
        },
    }


def test_metadata_export_and_import_journal_and_failure_paths(tmp_path: Path, monkeypatch) -> None:
    context, _home, _media = _world(tmp_path, "metadata-world")
    journal = _journal(context)
    exported = context.backup_service.export_metadata()
    assert exported.is_file()
    export_ops = journal.list_operations(kind="metadata-export")
    assert len(export_ops) == 1 and export_ops[0].state == "done"
    assert journal.resources(export_ops[0].id)[0].resource == "export"
    portable = context.backup_service.export_portable_metadata(archive=True)
    assert portable.package.is_file()
    portable_ops = journal.list_operations(kind="portable-export")
    assert len(portable_ops) == 1 and portable_ops[0].state == "done"

    item = context.library.list_items()[0]
    payload = _metadata_payload(
        context,
        item,
        [
            {
                "item_id": item.id,
                "field": "creator",
                "origin": "provider",
                "value": "Secret Studio Value",
                "provider_id": "steam",
                "updated_at": "2025-01-01T00:00:00+00:00",
            }
        ],
    )
    source = tmp_path / "metadata.json"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    result = context.backup_service.import_metadata(source)
    assert result.applied_fields == 1
    import_ops = journal.list_operations(kind="metadata-import")
    assert len(import_ops) == 1 and import_ops[0].state == "done"
    assert journal.resources(import_ops[0].id)[0].resource == "metadata"
    stored_payload = json.dumps(import_ops[0].payload)
    assert "Secret Studio Value" not in stored_payload
    assert import_ops[0].payload["applied_fields"] == 1

    def boom(connection, ids):
        raise RuntimeError("simulated sync failure password=hidden-secret")

    monkeypatch.setattr(backup_module, "sync_items", boom)
    failing_payload = _metadata_payload(
        context,
        item,
        [
            {
                "item_id": item.id,
                "field": "description",
                "origin": "local",
                "value": "should roll back",
                "updated_at": "2025-01-02T00:00:00+00:00",
            }
        ],
    )
    source.write_text(json.dumps(failing_payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(RuntimeError, match="simulated sync failure"):
        context.backup_service.import_metadata(source)
    failed_import = journal.list_operations(kind="metadata-import")[0]
    assert failed_import.state == "failed" and failed_import.retryable is True
    assert "hidden-secret" not in failed_import.last_error
    with closing(context.database.connect()) as connection:
        row = connection.execute(
            "SELECT 1 FROM item_metadata_fields "
            "WHERE item_id = ? AND field = 'description' AND origin = 'local'",
            (item.id,),
        ).fetchone()
    assert row is None

    def fail_write(destination, payload):
        raise OSError("simulated export disk full")

    monkeypatch.setattr(backup_module, "write_json_atomic", fail_write)
    destination = tmp_path / "failed-export.json"
    with pytest.raises(BackupError, match="Could not export metadata"):
        context.backup_service.export_metadata(destination)
    failed_export = journal.list_operations(kind="metadata-export")[0]
    assert failed_export.state == "failed" and failed_export.retryable is True
    assert not destination.exists()


def test_full_restore_records_resources_and_failure_not_done(tmp_path: Path, monkeypatch) -> None:
    source, _source_home, _source_media = _world(tmp_path, "full-source")
    source.settings_store.save(dataclasses.replace(source.settings_store.load(), language="en"))
    _write(source.paths.covers_dir / "cover.png", b"cover-bytes")
    package = source.backup_service.backup_full()

    target, _target_home, _target_media = _world(tmp_path, "full-target", folder="旧作品")
    _write(target.paths.covers_dir / "old.png", b"old")
    target.backup_service.restore_full_backup(package)
    target_journal = _journal(target)
    restore_ops = target_journal.list_operations(kind="full-restore")
    assert len(restore_ops) == 1 and restore_ops[0].state == "done"
    resources = [item.resource for item in target_journal.resources(restore_ops[0].id)]
    assert resources[0] == "database"
    assert "settings" in resources and "covers" in resources
    assert (target.paths.covers_dir / "cover.png").read_bytes() == b"cover-bytes"
    assert restore_ops[0].payload["safety_backup_name"].endswith(".mlfull.zip")

    failing_target, _home, _media = _world(tmp_path, "full-fail-target", folder="保留作品")
    real_copy = BackupService._copy_atomic

    def fail_config(self, source_file, destination_file):
        if Path(destination_file).name == "config.json":
            raise OSError("simulated config write failure")
        return real_copy(self, source_file, destination_file)

    monkeypatch.setattr(BackupService, "_copy_atomic", fail_config)
    with pytest.raises(BackupError, match="Could not restore full backup"):
        failing_target.backup_service.restore_full_backup(package)
    failed_ops = _journal(failing_target).list_operations(kind="full-restore")
    assert len(failed_ops) == 1
    assert failed_ops[0].state in ("failed", "needs_attention")
    assert "database" in [r.resource for r in _journal(failing_target).resources(failed_ops[0].id)]


def test_startup_reconciles_and_maintenance_dialog_shows_needs_attention(
    tmp_path: Path, qapp
) -> None:
    context = _context(tmp_path, "startup")
    journal = _journal(context)
    _write(context.paths.inbox_dir / "Startup.mp4", b"startup")
    plan = context.mover.plan_move(
        context.paths.inbox_dir / "Startup.mp4", context.paths.home / "视频", "videos"
    )
    completed = journal.begin(
        "move",
        "startup-completed",
        {
            "category": "videos",
            "source_path": str(plan.source),
            "destination_path": str(plan.destination),
            "original_name": plan.original_name,
            "final_name": plan.final_name,
            "conflict_renamed": False,
            "started_at": "2026-01-01T00:00:03+00:00",
        },
    )
    journal.mark_prepared(completed)
    _write(plan.destination, b"startup")
    plan.source.unlink()

    restarted = bootstrap(context.paths.home, console_log=False)
    restarted_journal = _journal(restarted)
    assert restarted_journal.get(completed).state == "done"
    assert any(
        row.destination_path == str(plan.destination) for row in restarted.mover.recent_history()
    )

    mystery = restarted_journal.begin("mystery", "dialog-attention", {})
    restarted_journal.mark_needs_attention(mystery, "manual review required")
    dialog = MaintenanceDialog(restarted)
    try:
        assert not dialog._attention_label.isHidden()
        text = dialog._attention_label.text()
        assert "1" in text and "mystery" in text
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def _force_active_state(context, op_id: int, state: str) -> None:
    connection = context.database.connect()
    try:
        connection.execute("UPDATE operations SET state = ? WHERE id = ?", (state, op_id))
        connection.commit()
    finally:
        connection.close()


def test_metadata_export_reconcile_verifies_atomic_destination(tmp_path: Path) -> None:
    context = _context(tmp_path, "export-reconcile")
    journal = _journal(context)

    completed = context.backup_service.export_metadata(tmp_path / "complete.json")
    done_op = journal.list_operations(kind="metadata-export")[0]
    assert Path(completed) == Path(str(done_op.payload["destination_path"]))
    _force_active_state(context, done_op.id, "prepared")
    report = journal.reconcile()
    assert done_op.id in report.finalized and journal.get(done_op.id).state == "done"
    assert not journal.reconcile().changed

    missing_target = tmp_path / "missing.json"
    missing_op = journal.begin(
        "metadata-export",
        "export-missing",
        {"format": "metadata-json", "version": 2, "destination_path": str(missing_target)},
    )
    journal.mark_prepared(missing_op)

    corrupt_target = tmp_path / "corrupt.json"
    _write(corrupt_target, "{broken")
    corrupt_op = journal.begin(
        "metadata-export",
        "export-corrupt",
        {"format": "metadata-json", "version": 2, "destination_path": str(corrupt_target)},
    )
    journal.mark_prepared(corrupt_op)

    legacy_op = journal.begin("metadata-export", "export-legacy", {"version": 2})

    report = journal.reconcile()
    assert missing_op in report.failed and corrupt_op in report.attention
    assert legacy_op in report.attention
    assert journal.get(missing_op).state == "failed"
    assert journal.get(missing_op).retryable is True
    assert not missing_target.exists()
    assert journal.get(corrupt_op).state == "needs_attention"
    assert journal.get(legacy_op).state == "needs_attention"


def test_portable_export_reconcile_verifies_atomic_destination(tmp_path: Path) -> None:
    context, _home, _media = _world(tmp_path, "portable-reconcile")
    journal = _journal(context)

    zip_result = context.backup_service.export_portable_metadata(
        tmp_path / "portable.zip", archive=True
    )
    zip_op = journal.list_operations(kind="portable-export")[0]
    assert Path(str(zip_op.payload["destination_path"])) == zip_result.package
    _force_active_state(context, zip_op.id, "applied")

    dir_result = context.backup_service.export_portable_metadata(
        tmp_path / "portable-dir", archive=False
    )
    dir_ops = [op for op in journal.list_operations(kind="portable-export") if op.id != zip_op.id]
    dir_op = dir_ops[0]
    assert Path(str(dir_op.payload["destination_path"])) == dir_result.package
    _force_active_state(context, dir_op.id, "intent")

    report = journal.reconcile()
    assert {zip_op.id, dir_op.id} <= set(report.finalized)
    assert journal.get(zip_op.id).state == "done"
    assert journal.get(dir_op.id).state == "done"

    missing_zip = tmp_path / "missing.zip"
    missing_zip_op = journal.begin(
        "portable-export",
        "portable-missing-zip",
        {
            "format": "portable-metadata",
            "archive": True,
            "destination_path": str(missing_zip),
        },
    )
    bad_zip_target = tmp_path / "bad.zip"
    _write(bad_zip_target, b"not a zip archive")
    bad_zip_op = journal.begin(
        "portable-export",
        "portable-bad-zip",
        {
            "format": "portable-metadata",
            "archive": True,
            "destination_path": str(bad_zip_target),
        },
    )
    partial_dir = tmp_path / "partial-dir"
    _write(partial_dir / "manifest.json", '{"format": "wrong"}')
    partial_dir_op = journal.begin(
        "portable-export",
        "portable-partial-dir",
        {
            "format": "portable-metadata",
            "archive": False,
            "destination_path": str(partial_dir),
        },
    )

    report = journal.reconcile()
    assert missing_zip_op in report.failed
    assert bad_zip_op in report.attention and partial_dir_op in report.attention
    assert journal.get(missing_zip_op).retryable is True
    assert journal.get(bad_zip_op).state == "needs_attention"
    assert journal.get(partial_dir_op).state == "needs_attention"

    # A directory with a valid manifest but a missing sidecar must not auto-finalize.
    missing_sidecar_dir = tmp_path / "missing-sidecar-dir"
    source_dir = dir_result.package
    _write(missing_sidecar_dir / "manifest.json", (source_dir / "manifest.json").read_bytes())
    manifest = json.loads((missing_sidecar_dir / "manifest.json").read_text(encoding="utf-8"))
    items = manifest["items"]
    assert items, "expected at least one exported sidecar"
    sidecar_op = journal.begin(
        "portable-export",
        "portable-missing-sidecar",
        {
            "format": "portable-metadata",
            "archive": False,
            "destination_path": str(missing_sidecar_dir),
        },
    )
    report = journal.reconcile()
    assert sidecar_op in report.attention
    assert journal.get(sidecar_op).state == "needs_attention"


def test_export_reconcile_rejects_malformed_targets(tmp_path: Path) -> None:
    context = _context(tmp_path, "export-malformed")
    journal = _journal(context)
    candidates: list[tuple[str, dict[str, object], Path]] = []

    dir_target = tmp_path / "export-is-dir"
    dir_target.mkdir()
    candidates.append(
        (
            "metadata-export",
            {"destination_path": str(dir_target)},
            dir_target,
        )
    )

    empty_target = tmp_path / "empty.json"
    _write(empty_target, b"")
    candidates.append(("metadata-export", {"destination_path": str(empty_target)}, empty_target))

    non_table_json = tmp_path / "not-tables.json"
    _write(non_table_json, '{"format": "media-library-metadata", "version": 2, "tables": []}')
    candidates.append(
        ("metadata-export", {"destination_path": str(non_table_json)}, non_table_json)
    )

    bad_manifests = [
        "{broken-json",
        json.dumps({"format": "wrong", "version": 1, "items": []}),
        json.dumps({"format": "media-library-portable-metadata", "version": 1, "items": {}}),
        json.dumps({"format": "media-library-portable-metadata", "version": 1, "items": [1]}),
        json.dumps(
            {
                "format": "media-library-portable-metadata",
                "version": 1,
                "items": [{"sidecar": "../escape.xmp", "size": 1}],
            }
        ),
        json.dumps(
            {
                "format": "media-library-portable-metadata",
                "version": 1,
                "items": [{"sidecar": "a.xmp", "size": True}],
            }
        ),
    ]
    bad_dirs: list[Path] = []
    for index, text in enumerate(bad_manifests):
        folder = tmp_path / f"bad-manifest-{index}"
        _write(folder / "manifest.json", text)
        bad_dirs.append(folder)
        candidates.append(
            (
                "portable-export",
                {"archive": False, "destination_path": str(folder)},
                folder,
            )
        )

    # Valid sidecar exists but with the wrong byte size on disk.
    size_dir = tmp_path / "wrong-sidecar-size"
    _write(size_dir / "sub" / "a.xmp", b"12345")
    _write(
        size_dir / "manifest.json",
        json.dumps(
            {
                "format": "media-library-portable-metadata",
                "version": 1,
                "items": [{"sidecar": "sub/a.xmp", "size": 3}],
            }
        ),
    )
    candidates.append(
        ("portable-export", {"archive": False, "destination_path": str(size_dir)}, size_dir)
    )

    op_ids: list[int] = []
    for index, (kind, extra, _target) in enumerate(candidates):
        payload: dict[str, object] = {
            "format": "metadata-json" if kind == "metadata-export" else "portable-metadata",
            **extra,
        }
        op_id = journal.begin(kind, f"malformed-export-{index}", payload)
        journal.mark_prepared(op_id)
        op_ids.append(op_id)

    report = journal.reconcile()
    assert set(op_ids) <= set(report.attention)
    for op_id in op_ids:
        assert journal.get(op_id).state == "needs_attention"
