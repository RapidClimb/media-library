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


def _text_source_rows(context) -> list[tuple[int, str, str, str]]:
    connection = sqlite3.connect(context.paths.database_path)
    try:
        rows = connection.execute(
            "SELECT item_id, relative_path, source_kind, status "
            "FROM text_sources ORDER BY item_id, relative_path"
        ).fetchall()
    finally:
        connection.close()
    return [(int(row[0]), str(row[1]), str(row[2]), str(row[3])) for row in rows]


def _hit_paths(index: FullTextIndex, query: str) -> list[tuple[int, str]]:
    return [(hit.item_id, hit.relative_path) for hit in index.search_hits(query, limit=500)]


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


def test_fulltext_refresh_rewalks_folder_without_reextracting_unchanged_sources(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    _write(folder / "story.txt", "first searchable lantern passage")
    _write(folder / "episode.srt", "1\n00:00:01,000 --> 00:00:02,000\nhello\n")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 2

    walks: list[str] = []
    extracted: list[str] = []
    original_walk = text_index_module.walk_without_links
    original_extract = text_index_module.extract_source

    def counting_walk(path, **kwargs):
        walks.append(str(path))
        return original_walk(path, **kwargs)

    def counting_extract(path, source_kind, *, relative_path=None):
        extracted.append(str(relative_path))
        return original_extract(path, source_kind, relative_path=relative_path)

    monkeypatch.setattr(text_index_module, "walk_without_links", counting_walk)
    monkeypatch.setattr(text_index_module, "extract_source", counting_extract)
    unchanged = index.refresh()
    assert (unchanged.indexed, unchanged.unchanged) == (0, 2)
    assert walks == [str(folder)]
    assert extracted == []

    story = folder / "story.txt"
    story.write_text("second searchable glacier passage with more bytes", encoding="utf-8")
    modified = index.refresh()
    assert (modified.indexed, modified.unchanged) == (1, 1)
    assert extracted == ["story.txt"]
    assert len(walks) == 2

    added = folder / "notes.txt"
    added.write_text("newly added comet note", encoding="utf-8")
    located = index.refresh()
    assert (located.indexed, located.unchanged) == (1, 2)
    assert extracted == ["story.txt", "notes.txt"]
    assert len(walks) == 3
    assert [hit.relative_path for hit in index.search_hits("comet")] == ["notes.txt"]


def test_fulltext_refresh_discovers_nested_add_delete_and_rename(tmp_path: Path) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    nested = folder / "Season 1"
    _write(nested / "episode.txt", "nested lantern anchor passage")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1
    assert [hit.relative_path for hit in index.search_hits("lantern")] == ["Season 1/episode.txt"]
    root_mtime = folder.stat().st_mtime_ns

    added_path = nested / "added.txt"
    _write(added_path, "nested cometmarker addition")
    added = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (added.discovered, added.indexed, added.unchanged, added.removed) == (2, 1, 1, 0)
    assert [hit.relative_path for hit in index.search_hits("cometmarker")] == ["Season 1/added.txt"]

    episode = nested / "episode.txt"
    episode.write_text(
        "nested glacierchanged rewritten passage with a longer tail", encoding="utf-8"
    )
    modified = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (modified.discovered, modified.indexed, modified.unchanged, modified.removed) == (
        2,
        1,
        1,
        0,
    )
    assert [hit.relative_path for hit in index.search_hits("glacierchanged")] == [
        "Season 1/episode.txt"
    ]
    assert index.search_hits("lantern") == []

    renamed_path = nested / "renamed.txt"
    added_path.rename(renamed_path)
    renamed = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (renamed.discovered, renamed.indexed, renamed.unchanged, renamed.removed) == (
        2,
        1,
        1,
        1,
    )
    assert [hit.relative_path for hit in index.search_hits("cometmarker")] == [
        "Season 1/renamed.txt"
    ]
    assert index.stats().total == 2

    renamed_path.unlink()
    deleted = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (deleted.discovered, deleted.indexed, deleted.unchanged, deleted.removed) == (
        1,
        0,
        1,
        1,
    )
    assert index.search_hits("cometmarker") == []
    assert index.stats().total == 1

    markers = ("glacierchanged", "cometmarker", "lantern")
    before_rows = _text_source_rows(context)
    before_hits = {marker: _hit_paths(index, marker) for marker in markers}
    assert index.clear() == 1
    rebuilt = index.refresh()
    assert (rebuilt.indexed, rebuilt.unchanged) == (1, 0)
    assert _text_source_rows(context) == before_rows
    assert {marker: _hit_paths(index, marker) for marker in markers} == before_hits
    stats = index.stats()
    assert (stats.total, stats.indexed) == (1, 1)
    assert len(_text_source_rows(context)) == stats.total


def test_fulltext_refresh_discovers_new_nested_directory_and_directory_rename(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    season = folder / "Season 1"
    _write(season / "existing.txt", "anchor rootmarker passage")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1
    root_mtime = folder.stat().st_mtime_ns

    extras = season / "Extras"
    _write(extras / "inside.txt", "deep nebula passage")
    nested_added = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (nested_added.discovered, nested_added.indexed, nested_added.unchanged) == (2, 1, 1)
    assert [hit.relative_path for hit in index.search_hits("nebula")] == [
        "Season 1/Extras/inside.txt"
    ]

    bonus = season / "Bonus"
    extras.rename(bonus)
    directory_renamed = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (
        directory_renamed.discovered,
        directory_renamed.indexed,
        directory_renamed.unchanged,
        directory_renamed.removed,
    ) == (2, 1, 1, 1)
    assert [hit.relative_path for hit in index.search_hits("nebula")] == [
        "Season 1/Bonus/inside.txt"
    ]

    lower_bonus = season / "bonus"
    bonus.rename(lower_bonus)
    case_renamed = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (
        case_renamed.discovered,
        case_renamed.indexed,
        case_renamed.unchanged,
        case_renamed.removed,
    ) == (2, 1, 1, 1)
    assert [hit.relative_path for hit in index.search_hits("nebula")] == [
        "Season 1/bonus/inside.txt"
    ]

    before_rows = _text_source_rows(context)
    before_hits = {marker: _hit_paths(index, marker) for marker in ("nebula", "rootmarker")}
    before_stats = index.stats()
    assert index.clear() == 2
    rebuilt = index.refresh()
    assert (rebuilt.indexed, rebuilt.unchanged) == (2, 0)
    assert _text_source_rows(context) == before_rows
    assert {marker: _hit_paths(index, marker) for marker in before_hits} == before_hits
    assert (index.stats().total, index.stats().indexed) == (2, 2)
    assert len(_text_source_rows(context)) == before_stats.total


def test_fulltext_refresh_cancels_and_resumes_nested_discovery(tmp_path: Path) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    season = folder / "Season 1"
    _write(season / "seed.txt", "seed lantern passage")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1
    for number in range(30):
        _write(
            season / f"E{number:02d}.txt",
            f"batchmarker item{number:02d} payload {number}",
        )

    state = {"cancel": False}

    def progress(done: int, total: int, message: str) -> None:
        if total == 31 and done == 25 and message.endswith(".txt"):
            state["cancel"] = True

    cancelled = index.refresh(progress=progress, cancel=lambda: state["cancel"])
    assert cancelled.cancelled is True
    assert (cancelled.discovered, cancelled.indexed, cancelled.unchanged) == (31, 25, 0)
    assert index.stats().indexed == 26
    assert index.search_hits("item29") == []

    resumed = index.refresh()
    assert resumed.cancelled is False
    assert (resumed.discovered, resumed.indexed, resumed.unchanged) == (31, 5, 26)
    stats = index.stats()
    assert (stats.total, stats.indexed) == (31, 31)
    assert len(_text_source_rows(context)) == stats.total == 31
    assert [hit.relative_path for hit in index.search_hits("item29")] == ["Season 1/E29.txt"]

    markers = ("item00", "item29", "lantern")
    before_rows = _text_source_rows(context)
    before_hits = {marker: _hit_paths(index, marker) for marker in markers}
    assert index.clear() == 31
    rebuilt = index.refresh()
    assert (rebuilt.indexed, rebuilt.unchanged) == (31, 0)
    assert _text_source_rows(context) == before_rows
    assert {marker: _hit_paths(index, marker) for marker in markers} == before_hits


def test_fulltext_refresh_isolates_nested_changes_across_roots(tmp_path: Path) -> None:
    home = tmp_path / "home"
    videos_nested = home / "视频" / "剧集" / "Season 1"
    anime_nested = home / "番剧" / "Show" / "Season 1"
    _write(videos_nested / "a.txt", "alpha video rootmarker")
    _write(anime_nested / "b.txt", "beta anime rootmarker")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 2
    videos_root_mtime = (home / "视频" / "剧集").stat().st_mtime_ns
    anime_root_mtime = (home / "番剧" / "Show").stat().st_mtime_ns

    _write(videos_nested / "added.txt", "video nestedadd passage")
    report = index.refresh()
    assert (home / "视频" / "剧集").stat().st_mtime_ns == videos_root_mtime
    assert (home / "番剧" / "Show").stat().st_mtime_ns == anime_root_mtime
    assert (report.discovered, report.indexed, report.unchanged) == (3, 1, 2)
    assert [hit.relative_path for hit in index.search_hits("nestedadd")] == ["Season 1/added.txt"]
    assert len(_hit_paths(index, "rootmarker")) == 2
    assert index.stats().total == 3


def test_fulltext_refresh_ignores_junction_added_inside_nested_directory(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    season = folder / "Season 1"
    _write(season / "own.txt", "local nested lantern passage")
    outside = tmp_path / "outside"
    _write(outside / "secret.txt", "outside secret glacier passage")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1
    root_mtime = folder.stat().st_mtime_ns

    create_junction(outside, season / "linked")
    report = index.refresh()
    assert folder.stat().st_mtime_ns == root_mtime
    assert (report.discovered, report.indexed, report.unchanged, report.removed) == (
        1,
        0,
        1,
        0,
    )
    assert index.stats().total == 1
    assert index.search_hits("glacier") == []
    assert [hit.relative_path for hit in index.search_hits("lantern")] == ["Season 1/own.txt"]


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
