"""Stage 2 P1-3 regressions: scan and full-text refresh only touch changes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from junction_support import create_junction

from media_library import text_index as text_index_module
from media_library.app import bootstrap
from media_library.text_index import FullTextIndex


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _context_with_files(tmp_path: Path, count: int, *, prefix: str = "笔记"):
    home = tmp_path / "home"
    for index in range(count):
        _write(
            home / "视频" / f"{prefix} {index:02d}.txt",
            f"unique marker token{index:02d} 正文内容 {index}",
        )
    context = bootstrap(home, console_log=False)
    report = context.library.scan()
    assert report.error_count == 0
    return context


def test_scan_skips_sync_item_when_nothing_changed_and_only_syncs_changes(
    tmp_path: Path, monkeypatch
) -> None:
    import media_library.library.service as service_module

    context = _context_with_files(tmp_path, 3)
    synced: list[int] = []
    inserted: list[int] = []
    original_sync = service_module.sync_items
    original_insert = service_module.insert_items

    def counting_sync(connection, item_ids: list[int]) -> None:
        synced.extend(int(item_id) for item_id in item_ids)
        original_sync(connection, item_ids)

    def counting_insert(connection, item_ids: list[int]) -> None:
        inserted.extend(int(item_id) for item_id in item_ids)
        original_insert(connection, item_ids)

    monkeypatch.setattr(service_module, "sync_items", counting_sync)
    monkeypatch.setattr(service_module, "insert_items", counting_insert)
    assert context.library.scan().error_count == 0
    assert synced == [] and inserted == []

    target = tmp_path / "home" / "视频" / "笔记 01.txt"
    target.write_text("changed content with a different length " * 4, encoding="utf-8")
    assert context.library.scan().error_count == 0
    # Size/content refresh does not touch the search index (title fields unchanged).
    assert synced == [] and inserted == []
    changed = next(
        item for item in context.library.list_items("videos") if item.name == target.name
    )
    assert changed.size_bytes == target.stat().st_size

    renamed = target.with_name("笔记 01 改名.txt")
    target.rename(renamed)
    assert context.library.scan().error_count == 0
    updated = next(
        item for item in context.library.list_items("videos") if item.name == renamed.name
    )
    assert updated.id != changed.id
    # A renamed path is a new row: only that one row is bulk-inserted.
    assert inserted == [updated.id] and synced == []

    upper = renamed.with_name("笔记 01 改名.TXT")
    renamed.rename(upper)
    assert context.library.scan().error_count == 0
    assert inserted == [updated.id] and synced == [updated.id]

    upper.unlink()
    assert context.library.scan().error_count == 0
    assert inserted == [updated.id] and synced == [updated.id]
    connection = sqlite3.connect(context.paths.database_path)
    try:
        missing_flag = connection.execute(
            "SELECT is_missing FROM library_items WHERE id = ?", (updated.id,)
        ).fetchone()
    finally:
        connection.close()
    assert missing_flag is not None and bool(missing_flag[0])


def test_scan_reuses_parent_directory_listing_for_single_file_covers(
    tmp_path: Path, monkeypatch
) -> None:
    import media_library.metadata.local_sources as local_sources

    calls: dict[Path, int] = {}
    original = local_sources._scandir_files

    def counting(directory: Path) -> dict[str, str]:
        calls[directory] = calls.get(directory, 0) + 1
        return original(directory)

    monkeypatch.setattr(local_sources, "_scandir_files", counting)
    _context_with_files(tmp_path, 6)
    assert calls.get(tmp_path / "home" / "视频") == 1


def test_fulltext_refresh_no_change_and_single_change_write_only_changed_sources(
    tmp_path: Path, monkeypatch
) -> None:
    context = _context_with_files(tmp_path, 3)
    index = context.text_index
    stored: list[str] = []
    original_store = FullTextIndex._store_source

    def counting_store(connection, candidate, existing_id, **kwargs):
        stored.append(candidate.relative_path)
        return original_store(connection, candidate, existing_id, **kwargs)

    monkeypatch.setattr(FullTextIndex, "_store_source", staticmethod(counting_store))

    first = index.refresh()
    assert first.indexed == 3
    assert sorted(stored) == ["笔记 00.txt", "笔记 01.txt", "笔记 02.txt"]
    stored.clear()

    again = index.refresh()
    assert (again.indexed, again.unchanged, again.skipped) == (0, 3, 0)
    assert stored == []

    target = tmp_path / "home" / "视频" / "笔记 02.txt"
    target.write_text("totally new searchable glacier passage", encoding="utf-8")
    changed = index.refresh()
    assert (changed.indexed, changed.unchanged, changed.skipped) == (1, 2, 0)
    assert stored == ["笔记 02.txt"]
    assert [hit.relative_path for hit in index.search_hits("glacier")] == ["笔记 02.txt"]
    assert [hit.relative_path for hit in index.search_hits("token00")] == ["笔记 00.txt"]
    assert index.search_hits("token02") == []


def test_fulltext_extracts_before_taking_the_write_transaction(tmp_path: Path, monkeypatch) -> None:
    context = _context_with_files(tmp_path, 2)
    index = context.text_index
    original_extract = text_index_module.extract_source
    lock_ok: list[bool] = []

    def checking_extract(path, source_kind, *, relative_path=None):
        probe = sqlite3.connect(context.paths.database_path, timeout=0.05)
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.commit()
            lock_ok.append(True)
        finally:
            probe.close()
        return original_extract(path, source_kind, relative_path=relative_path)

    monkeypatch.setattr(text_index_module, "extract_source", checking_extract)
    report = index.refresh()
    assert report.indexed == 2
    assert lock_ok == [True, True]


def test_fulltext_refresh_reuses_unchanged_folder_listing(tmp_path: Path, monkeypatch) -> None:
    import os
    import time

    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    _write(folder / "story.txt", "first searchable lantern passage")
    _write(folder / "episode.srt", "1\n00:00:01,000 --> 00:00:02,000\nhello\n")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 2

    walks: list[str] = []
    original_walk = text_index_module.walk_without_links

    def counting_walk(path, **kwargs):
        walks.append(str(path))
        return original_walk(path, **kwargs)

    monkeypatch.setattr(text_index_module, "walk_without_links", counting_walk)
    unchanged = index.refresh()
    assert (unchanged.indexed, unchanged.unchanged) == (0, 2)
    assert walks == []

    story = folder / "story.txt"
    story.write_text("second searchable glacier passage with more bytes", encoding="utf-8")
    modified = index.refresh()
    assert (modified.indexed, modified.unchanged) == (1, 1)
    assert walks == []

    added = folder / "notes.txt"
    added.write_text("newly added comet note", encoding="utf-8")
    bump = time.time() + 5
    os.utime(folder, (bump, bump))
    inserted = index.refresh()
    assert (inserted.indexed, inserted.unchanged) == (1, 2)
    assert len(walks) == 1
    assert len(index.search_hits("comet")) == 1


def test_fulltext_refresh_does_not_index_files_below_directory_junctions(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "Show"
    _write(folder / "own.txt", "local searchable lantern passage")
    outside = tmp_path / "outside"
    _write(outside / "secret.txt", "outside searchable glacier passage")
    create_junction(outside, folder / "linked")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index

    report = index.refresh()

    assert report.indexed == 1
    assert index.stats().total == 1
    assert index.search_hits("glacier") == []
    assert [hit.relative_path for hit in index.search_hits("lantern")] == ["own.txt"]


def test_batched_fulltext_refresh_cancels_between_batches_and_resumes(
    tmp_path: Path,
) -> None:
    context = _context_with_files(tmp_path, 30)
    index = context.text_index

    state = {"cancel": False}

    def progress(done: int, total: int, message: str) -> None:
        if total == 30 and done == 25 and message.endswith(".txt"):
            state["cancel"] = True

    cancelled = index.refresh(progress=progress, cancel=lambda: state["cancel"])
    assert cancelled.cancelled is True
    assert cancelled.indexed == 25
    assert index.stats().indexed == 25
    assert [hit.relative_path for hit in index.search_hits("token25")] == []

    resumed = index.refresh()
    assert resumed.cancelled is False
    assert (resumed.indexed, resumed.unchanged) == (5, 25)
    assert index.stats().total == 30
    assert index.stats().indexed == 30
    assert len(index.search_hits("token29")) == 1


def test_single_source_store_failure_is_isolated_and_retryable(tmp_path: Path, monkeypatch) -> None:
    context = _context_with_files(tmp_path, 3)
    index = context.text_index
    original_store = FullTextIndex._store_source

    def flaky_store(connection, candidate, existing_id, **kwargs):
        if candidate.relative_path == "笔记 01.txt" and kwargs.get("status") == "indexed":
            raise sqlite3.OperationalError("simulated disk error")
        return original_store(connection, candidate, existing_id, **kwargs)

    monkeypatch.setattr(FullTextIndex, "_store_source", staticmethod(flaky_store))
    report = index.refresh()
    assert (report.indexed, report.skipped) == (2, 1)
    stats = index.stats()
    assert (stats.total, stats.indexed, stats.skipped) == (3, 2, 1)
    connection = sqlite3.connect(context.paths.database_path)
    try:
        row = connection.execute(
            "SELECT status, detail FROM text_sources WHERE relative_path = ?",
            ("笔记 01.txt",),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None and row[0] == "error" and "simulated disk error" in row[1]
    assert [hit.relative_path for hit in index.search_hits("token00")] == ["笔记 00.txt"]
    assert [hit.relative_path for hit in index.search_hits("token02")] == ["笔记 02.txt"]
    assert index.search_hits("token01") == []

    monkeypatch.setattr(FullTextIndex, "_store_source", staticmethod(original_store))
    retried = index.refresh(force=True)
    assert (retried.indexed, retried.skipped) == (3, 0)
    assert index.stats().indexed == 3
    assert [hit.relative_path for hit in index.search_hits("token01")] == ["笔记 01.txt"]
