"""Phase 6: full-text source cache, entity search expansion and UI wiring."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import zipfile
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from media_library.app import bootstrap
from media_library.collections import CollectionService
from media_library.database import Database
from media_library.filters import LibraryFilterState, SavedFilterService
from media_library.maintenance import MaintenanceService
from media_library.paths import AppPaths
from media_library.search_index import rebuild_database_index, search_entity_ids, sync_collection
from media_library.settings import AppSettings, SettingsStore
from media_library.text_index import FullTextIndex, TextHit, TextIndexReport, TextSearchCancelled
from media_library.text_sources import (
    CHUNK_CHARS,
    CHUNK_OVERLAP,
    MAX_TEXT_FILE_BYTES,
    SourceTooLarge,
    SourceUnsupported,
    chunk_text,
    chunk_text_with_offsets,
    extract_epub,
    extract_source,
    normalize_text,
    source_kind_for,
)
from media_library.ui.fulltext_hit_dialog import FullTextHitDialog
from media_library.ui.fulltext_search_dialog import FullTextSearchDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.settings_controller import SettingsController
from media_library.ui.settings_dialog import SettingsDialog


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)


def _make_epub(path: Path, chapters: list[tuple[str, str]]) -> None:
    manifest = "".join(
        f'<item id="c{index}" href="ch{index}.xhtml" media-type="application/xhtml+xml"/>'
        for index in range(len(chapters))
    )
    spine = "".join(f'<itemref idref="c{index}"/>' for index in range(len(chapters)))
    container = (
        '<?xml version="1.0"?>'
        '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    opf = (
        '<?xml version="1.0"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        for index, (_name, body) in enumerate(chapters):
            archive.writestr(
                f"OEBPS/ch{index}.xhtml",
                f"<html><head><title>T</title><style>.x{{}}</style></head>"
                f"<body>{body}</body></html>",
            )


def _fake_item(
    item_id: int,
    folder: Path,
    *,
    name: str,
    category: str = "anime",
    kind: str = "folder",
    availability: str = "available",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=item_id,
        availability=availability,
        full_path=str(folder),
        kind=kind,
        name=name,
        category=category,
        relative_path=name,
        effective_title=name,
    )


class _FakeLibrary:
    def __init__(self, items: list[SimpleNamespace]) -> None:
        self.items = items

    def list_items(
        self, category: str | None = None, query: str = "", *, include_mixed_hidden: bool = False
    ) -> list[SimpleNamespace]:
        del category, query, include_mixed_hidden
        return list(self.items)


def _build_index_world(tmp_path: Path) -> SimpleNamespace:
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 24
    connection = database.connect()
    cursor = connection.execute(
        """
        INSERT INTO library_roots (
            category, volume_serial, volume_label, relative_path, last_known_path,
            is_default, created_at
        ) VALUES ('anime', 'VOL1', 'Fake', 'anime', ?, 1, '2026-12-20T00:00:00+00:00')
        """,
        (str(tmp_path / "volume" / "anime"),),
    )
    root_id = int(cursor.lastrowid or 0)
    for item_id, name, category in (
        (1, "Novel", "anime"),
        (2, "Game", "games"),
        (3, "Offline", "anime"),
    ):
        connection.execute(
            """
            INSERT INTO library_items (
                id, root_id, relative_path, name, title, category, kind,
                size_bytes, modified_ns, is_missing, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'folder', NULL, NULL, 0, '2026-12-20T00:00:00+00:00')
            """,
            (item_id, root_id, name, name, name, category),
        )
    connection.commit()
    connection.close()
    novel = tmp_path / "volume" / "anime" / "Novel"
    _write(novel / "a.txt", "The lantern glows beside the quiet river.")
    _write(
        novel / "subs.srt",
        "1\n00:00:01,000 --> 00:00:03,000\nA silent harbor at dawn.\n",
    )
    _write(
        novel / "song.lrc",
        "[ti:Moon]\n[00:01.00]星灯闪烁\n[00:05.50]second verse line\n",
    )
    _write(
        novel / "info.nfo",
        "<?xml version='1.0'?><movie><title>Lantern Night</title><plot>Warm light.</plot></movie>",
    )
    _write(novel / "huge.txt", b"x" * (MAX_TEXT_FILE_BYTES + 1))
    _write(novel / "index.idx", b"\x00\x01binary")
    game = tmp_path / "volume" / "games" / "Game"
    _write(game / "story.txt", "gameonlysecret")
    _write(game / "Game.exe", b"MZ")
    offline = tmp_path / "volume" / "anime" / "Offline"
    _write(offline / "b.txt", "preserve offline cache")
    items = [
        _fake_item(1, novel, name="Novel"),
        _fake_item(2, game, name="Game", category="games"),
        _fake_item(3, offline, name="Offline"),
    ]
    library = _FakeLibrary(items)
    index = FullTextIndex(database, library)  # type: ignore[arg-type]
    return SimpleNamespace(
        database=database,
        paths=paths,
        library=library,
        index=index,
        items=items,
        novel=novel,
        offline=offline,
    )


# ------------------------------------------------------------------ source parsers
def test_text_source_parsers_and_limits(tmp_path: Path) -> None:
    assert source_kind_for("Book.TXT") == "txt"
    assert source_kind_for("novel.epub") == "epub"
    assert source_kind_for("ep01.SRT") == "subtitle"
    assert source_kind_for("track.flac") is None
    assert normalize_text(" a  b \r\n\r\n\r\n c ") == "a b\n\nc"

    srt = tmp_path / "one.srt"
    _write(srt, "1\n00:00:01,000 --> 00:00:02,500\n<i>Hello</i> {\u5b57\u5e55}\nnext line\n")
    assert extract_source(srt, "subtitle") == "Hello\nnext line"

    vtt = tmp_path / "one.vtt"
    _write(vtt, "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nVoice <c>cue</c>\n")
    assert extract_source(vtt, "subtitle") == "Voice cue"

    ass = tmp_path / "one.ass"
    _write(
        ass,
        "[Script Info]\nTitle: Ignored\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\i1}First\\NSecond\n",
    )
    assert extract_source(ass, "subtitle") == "First\nSecond"

    ssa = tmp_path / "one.ssa"
    _write(ssa, "[Events]\nDialogue: Marked=0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Old style\n")
    assert extract_source(ssa, "subtitle") == "Old style"

    microdvd = tmp_path / "one.sub"
    _write(microdvd, "{10}{20}Micro|DVD line\n")
    assert extract_source(microdvd, "subtitle") == "Micro DVD line"

    lrc = tmp_path / "song.lrc"
    _write(lrc, "[ti:Song]\n[ar:Artist]\n[00:01.00][00:02.00]Chorus <b>word</b>\nplain tail\n")
    assert extract_source(lrc, "lrc") == ("ti: Song\nar: Artist\nChorus word\nplain tail")

    nfo = tmp_path / "info.nfo"
    _write(nfo, "<movie><title>Alpha</title><plot>Beta &amp; Gamma</plot></movie>")
    assert extract_source(nfo, "nfo") == "Alpha Beta & Gamma"
    plain_nfo = tmp_path / "plain.nfo"
    _write(plain_nfo, "<b>Plain</b> &amp; easy")
    assert extract_source(plain_nfo, "nfo") == "Plain & easy"

    for suffix in (".idx", ".sup"):
        binary = tmp_path / f"index{suffix}"
        _write(binary, b"anything")
        try:
            extract_source(binary, "subtitle")
        except SourceUnsupported:
            pass
        else:  # pragma: no cover - assertion via raise
            raise AssertionError(f"{suffix} should be unsupported")

    binary_sub = tmp_path / "bin.sub"
    _write(binary_sub, b"\x00\x01\x02")
    try:
        extract_source(binary_sub, "subtitle")
    except SourceUnsupported:
        pass
    else:  # pragma: no cover
        raise AssertionError("binary .sub should be unsupported")

    big = tmp_path / "big.txt"
    _write(big, b"a" * 20)
    try:
        extract_source(big, "txt", max_bytes=10)
    except SourceTooLarge:
        pass
    else:  # pragma: no cover
        raise AssertionError("oversized text should raise SourceTooLarge")


def test_chunk_overlap_and_epub_extraction(tmp_path: Path) -> None:
    text = "a" * (CHUNK_CHARS + 300)
    chunks = chunk_text(text)
    assert len(chunks) == 2
    assert len(chunks[0]) == CHUNK_CHARS
    assert chunks[0][-CHUNK_OVERLAP:] == chunks[1][:CHUNK_OVERLAP]
    assert chunk_text("") == []

    epub = tmp_path / "book.epub"
    _make_epub(
        epub,
        [
            ("one", "<h1>Chapter One</h1><p>Lantern &amp; river.</p><script>bad()</script>"),
            ("two", "<p>Second chapter text.</p>"),
        ],
    )
    extracted = extract_epub(epub)
    assert "Chapter One" in extracted and "Lantern & river." in extracted
    assert "bad()" not in extracted
    assert "Second chapter text." in extracted
    assert extract_source(epub, "epub") == extracted

    broken = tmp_path / "broken.epub"
    _write(broken, b"not a zip")
    try:
        extract_source(broken, "epub")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("broken EPUB should raise ValueError")


def test_text_source_reads_are_bounded_even_if_stat_size_is_stale(
    tmp_path: Path, monkeypatch
) -> None:
    big = tmp_path / "growing.txt"
    _write(big, b"a" * 20)
    real_stat = Path.stat

    def stale_stat(self: Path, *args, **kwargs):
        result = real_stat(self, *args, **kwargs)
        if self == big:
            return SimpleNamespace(
                st_size=5, st_mode=result.st_mode, st_mtime_ns=result.st_mtime_ns
            )
        return result

    monkeypatch.setattr(Path, "stat", stale_stat)
    with pytest.raises(SourceTooLarge):
        extract_source(big, "txt", max_bytes=10)

    monkeypatch.setattr(Path, "stat", real_stat)
    epub = tmp_path / "large-chapter.epub"
    _make_epub(epub, [("one", "<p>" + ("word " * 200) + "</p>")])
    with pytest.raises(SourceTooLarge):
        extract_epub(epub, max_text_bytes=64)


# ------------------------------------------------------------------ index service
def test_fulltext_index_refresh_cache_and_queries(tmp_path: Path) -> None:
    world = _build_index_world(tmp_path)
    index: FullTextIndex = world.index

    report = index.refresh()
    assert (report.discovered, report.indexed, report.skipped) == (7, 5, 2)
    assert report.unchanged == 0 and report.removed == 0 and report.cancelled is False
    stats = index.stats()
    assert (stats.total, stats.indexed, stats.skipped, stats.chunks) == (7, 5, 2, 5)
    assert stats.last_indexed_at is not None

    with closing(world.database.connect()) as connection:
        statuses = {
            (row["item_id"], row["relative_path"]): row["status"]
            for row in connection.execute("SELECT * FROM text_sources")
        }
    assert statuses[(1, "a.txt")] == "indexed"
    assert statuses[(1, "info.nfo")] == "indexed"
    assert statuses[(1, "huge.txt")] == "too_large"
    assert statuses[(1, "index.idx")] == "unsupported"
    assert (2, "game.exe") not in statuses
    assert all(key[1] != "story.txt" for key in statuses)

    assert index.search_hits("lantern")
    assert {hit.relative_path for hit in index.search_hits("lantern")} == {"a.txt", "info.nfo"}
    dawn = index.search_hits("dawn")
    assert len(dawn) == 1 and dawn[0].source_kind == "subtitle" and "dawn" in dawn[0].snippet
    # Two-character queries fall back to LIKE over stored chunks.
    assert [hit.relative_path for hit in index.search_hits("星灯")] == ["song.lrc"]
    assert index.search_hits("gameonlysecret") == []
    assert len(index.search_hits("lantern", limit=1)) == 1
    assert index.search_hits("   ") == []

    # Unchanged sources are skipped on the next incremental run.
    again = index.refresh()
    assert (again.discovered, again.indexed, again.unchanged, again.skipped) == (7, 0, 7, 0)

    # Modifying one file reindexes only that source and drops its old chunks.
    _write(world.novel / "a.txt", "The glacier shines beside the quiet river.")
    changed = index.refresh()
    assert (changed.indexed, changed.unchanged, changed.skipped) == (1, 6, 0)
    assert index.search_hits("glacier")
    assert all(hit.relative_path != "a.txt" for hit in index.search_hits("lantern"))

    # Removing a file prunes its status row and chunks.
    (world.novel / "subs.srt").unlink()
    removed = index.refresh()
    assert removed.removed == 1 and removed.discovered == 6
    assert index.search_hits("harbor") == []

    # An offline item keeps its cached rows so reconnecting does not need a rebuild.
    world.items[2].availability = "offline"
    offline_report = index.refresh()
    assert offline_report.discovered == 5
    assert any(hit.relative_path == "b.txt" for hit in index.search_hits("preserve"))
    assert index.stats().total == 6

    # Cancelling between sources keeps every source already committed.
    _write(world.novel / "a.txt", "The comet appears in the western sky.")
    _write(world.novel / "song.lrc", "[00:01.00]fresh melody line\n")
    state = {"source_done": 0}

    def progress(done: int, total: int, _message: str) -> None:
        if total == 5:
            state["source_done"] = done

    cancelled = index.refresh(progress=progress, cancel=lambda: state["source_done"] >= 1)
    assert cancelled.cancelled is True
    assert cancelled.indexed == 1
    assert index.search_hits("comet")
    assert index.search_hits("fresh melody") == []
    assert [hit.relative_path for hit in index.search_hits("星灯")] == ["song.lrc"]

    # Forced refresh re-reads even unchanged terminal rows.
    forced = index.refresh(force=True)
    assert forced.indexed >= 2
    assert index.search_hits("fresh melody")

    removed_count = index.clear()
    assert removed_count == 6
    assert index.stats().total == 0
    assert index.stats().chunks == 0
    assert index.search_hits("comet") == []


# ------------------------------------------------------------------ entity search / catalog
def _make_real_library(tmp_path: Path) -> SimpleNamespace:
    volume = tmp_path / "volume"
    roots = {
        "anime": volume / "anime",
        "videos": volume / "videos",
        "voice": volume / "voice",
    }
    _write(
        roots["anime"] / "Novel" / "story.txt",
        "The alder lantern glows in the quiet星灯 night.",
    )
    _write(roots["anime"] / "Lantern Notes" / "cover.jpg", b"\xff\xd8\xff")
    _write(roots["videos"] / "Show" / "episode01.mkv", b"video")
    _write(
        roots["videos"] / "Show" / "episode01.srt",
        "1\n00:00:01,000 --> 00:00:02,000\nHarbor signal\n",
    )
    _write(roots["voice"] / "Album" / "track.mp3", b"audio")
    _write(roots["voice"] / "Album" / "lyrics.lrc", "[00:01.00]Moonlit chorus\n")

    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 24
    from media_library.library import LibraryService

    resolver = _Resolver({"VOL1": volume})
    library = LibraryService(database, paths, resolver)
    for category, root in roots.items():
        library.add_root(category, root)
    report = library.scan()
    assert report.error_count == 0
    text_index = FullTextIndex(database, library)
    refresh = text_index.refresh()
    assert refresh.indexed == 3
    return SimpleNamespace(
        database=database, library=library, text_index=text_index, paths=paths, home=home
    )


class _Resolver:
    def __init__(self, mounts: dict[str, Path]) -> None:
        self.mounts = {key: Path(value).resolve() for key, value in mounts.items()}

    def identify(self, path: Path):  # noqa: ANN201 - test double
        from media_library.library import VolumeIdentity

        resolved = Path(path).resolve()
        for serial, mount in self.mounts.items():
            try:
                relative = resolved.relative_to(mount)
            except ValueError:
                continue
            return VolumeIdentity(serial, "Fake", relative.as_posix() if relative.parts else "")
        raise AssertionError(f"unmapped path {resolved}")

    def locate(self, serial: str, fallback_path: Path) -> Path | None:
        del fallback_path
        return self.mounts.get(serial)


def test_catalog_body_search_collections_and_saved_filters(tmp_path: Path) -> None:
    world = _make_real_library(tmp_path)
    library = world.library
    database = world.database

    # Three-character+ queries use FTS and merge text chunks for items.
    items = library.list_items("all", "alder")
    assert [item.name for item in items] == ["Novel"]
    assert library.list_items("all", "alder", include_text=False) == []
    # Two-character queries use the LIKE fallback, still including bodies when allowed.
    assert [item.name for item in library.list_items("all", "星灯")] == ["Novel"]
    assert library.list_items("all", "星灯", include_text=False) == []
    assert [item.name for item in library.list_items("all", "Harbor")] == ["Show"]
    assert [item.name for item in library.list_items("all", "Moonlit")] == ["Album"]
    assert [item.name for item in library.list_items("all", "Lantern Notes")] == ["Lantern Notes"]

    collections = CollectionService(database)
    filters = SavedFilterService(database)
    record = collections.create_collection("Lantern Atlas", "Stories about atlas harbors")
    saved = filters.save_filter("Midnight Lantern", LibraryFilterState())

    with closing(database.connect()) as connection:
        found = search_entity_ids(connection, "atlas", "collection")
        assert found == {record.id}
        assert search_entity_ids(connection, "atlas", "saved_filter") == set()
        assert search_entity_ids(connection, "lantern", "collection") == {record.id}
        assert search_entity_ids(connection, "lantern", "saved_filter") == {saved.id}
        assert search_entity_ids(connection, "alder", "item") == {
            item_id
            for item_id in [
                library.list_items("all", "alder")[0].id,
            ]
        }
        assert search_entity_ids(connection, "alder", "item", include_text=False) == set()

        # A wiped or stale index is rebuilt by ensure() before searching.
        connection.execute("DELETE FROM library_search")
        connection.commit()
        assert search_entity_ids(connection, "lantern", "collection") == {record.id}
        assert search_entity_ids(connection, "lantern", "saved_filter") == {saved.id}

        # Explicit sync refreshes edited names/descriptions.
        connection.execute(
            "UPDATE collections SET name = ?, description = ? WHERE id = ?",
            ("Voyage Diary", "Updated text", record.id),
        )
        sync_collection(connection, record.id)
        connection.commit()
        assert search_entity_ids(connection, "atlas", "collection") == set()
        assert search_entity_ids(connection, "voyage", "collection") == {record.id}

    collections.update_collection(record.id, name="Lantern Atlas", description="Edited harbor")
    with closing(database.connect()) as connection:
        assert search_entity_ids(connection, "harbor", "collection") == {record.id}
    collections.delete_collection(record.id)
    with closing(database.connect()) as connection:
        assert search_entity_ids(connection, "harbor", "collection") == set()
    assert filters.save_filter("Second Name", LibraryFilterState()) is not None
    filters.delete_filter(saved.id)
    with closing(database.connect()) as connection:
        assert search_entity_ids(connection, "lantern", "saved_filter") == set()


def test_fulltext_cache_tables_are_not_candidate_user_data(tmp_path: Path) -> None:
    world = _build_index_world(tmp_path)
    world.index.refresh()
    with closing(world.database.connect()) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT id, favorite, rating FROM library_items WHERE id = 1"
        ).fetchone()
        assert row is not None
        labels = MaintenanceService._candidate_user_data(connection, row)  # type: ignore[arg-type]
    assert labels == []


def test_orphan_text_chunks_are_excluded_before_refresh(tmp_path: Path) -> None:
    world = _build_index_world(tmp_path)
    world.index.refresh()
    with closing(world.database.connect()) as connection:
        assert search_entity_ids(connection, "lantern", "item") == {1}
    assert world.index.search_hits("lantern")
    with closing(world.database.connect()) as connection:
        # Removing the source row leaves its chunks behind until the next
        # refresh; queries must not surface those orphan chunks meanwhile.
        connection.execute("DELETE FROM text_sources WHERE item_id = 1")
        connection.commit()
        assert search_entity_ids(connection, "lantern", "item") == set()
    assert world.index.search_hits("lantern") == []


def test_list_items_filters_large_fts_results_without_parameter_limit(
    tmp_path: Path, monkeypatch
) -> None:
    world = _make_real_library(tmp_path)
    library = world.library
    with closing(world.database.connect()) as connection:
        root_id = int(
            connection.execute(
                "SELECT id FROM library_roots WHERE category = 'anime' LIMIT 1"
            ).fetchone()[0]
        )
        connection.executemany(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind, is_missing, indexed_at
            ) VALUES (?, ?, ?, ?, 'anime', 'folder', 0, '2026-12-20T00:00:00+00:00')
            """,
            [
                (root_id, f"Bulk {index}", f"Bulk {index}", f"commonword {index}")
                for index in range(505)
            ],
        )
        connection.commit()
    rebuild_database_index(world.database)
    original_connect = world.database.connect

    def limited_connect():
        connection = original_connect()
        connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 20)
        return connection

    monkeypatch.setattr(world.database, "connect", limited_connect)
    assert len(library.list_items("all", "commonword")) == 505


# ------------------------------------------------------------------ settings / controller
def test_fulltext_setting_round_trip_defaults_and_errors(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "config.json"
    store = SettingsStore(path)
    assert AppSettings().fulltext_search_enabled is True
    assert store.load().fulltext_search_enabled is True

    store.save(AppSettings(language="en", fulltext_search_enabled=False))
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 13
    assert raw["fulltext_search_enabled"] is False
    assert store.load().fulltext_search_enabled is False

    path.write_text(
        '{"schema_version": 10, "language": "en", "fulltext_search_enabled": "no"}',
        encoding="utf-8",
    )
    assert store.load().fulltext_search_enabled is True

    context = bootstrap(tmp_path / "home", console_log=False)
    controller = SettingsController(context)
    assert controller.set_fulltext_search_enabled(False) is True
    assert context.settings.fulltext_search_enabled is False
    assert context.settings_store.load().fulltext_search_enabled is False
    assert controller.last_error_key is None

    def fail_save(_settings: AppSettings) -> None:
        raise OSError("read only")

    monkeypatch.setattr(context.settings_store, "save", fail_save)
    assert controller.set_fulltext_search_enabled(True) is False
    assert controller.last_error_key == "error.save_fulltext"
    assert controller.settings.fulltext_search_enabled is False


# ------------------------------------------------------------------ dialogs / window
def _wait_index_idle(qapp, window: MainWindow, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not window.text_index_active():
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def _wait_search(qapp, dialog: FullTextSearchDialog, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._search_thread is None:
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def _make_window_world(qapp, tmp_path: Path) -> tuple[MainWindow, Path]:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "番剧" / "Novel" / "story.txt", "alpha lantern drifts across the harbor")
    _write(home / "番剧" / "Novel" / "cover.jpg", b"\xff\xd8\xff")
    _write(home / "番剧" / "Lantern Notes" / "cover.jpg", b"\xff\xd8\xff")
    window = MainWindow(context)
    window.show()
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        if window._scan_started_once and not window._scanning:
            break
        time.sleep(0.01)
    assert _wait_index_idle(qapp, window) is True
    # The empty-library scan may trigger the index before files were discovered.
    if context.text_index.stats().total == 0:
        assert window.start_text_index() is True
        assert _wait_index_idle(qapp, window) is True
    window.text_index_changed.emit()
    qapp.processEvents()
    return window, home


def test_fulltext_dialog_groups_results_and_handles_disabled(qapp, tmp_path: Path) -> None:
    window, _home = _make_window_world(qapp, tmp_path)
    try:
        context = window._context
        items = context.library.list_items("all", "Lantern Notes")
        assert items
        collection = context.collections.create_collection(
            "Lantern Atlas", "Stories about lantern harbors"
        )
        context.collections.add_items(collection.id, [items[0].id])
        saved = SavedFilterService(context.database).save_filter(
            "Lantern favorites", LibraryFilterState()
        )

        dialog = FullTextSearchDialog(context, window, initial_query="lantern")
        try:
            assert _wait_search(qapp, dialog) is True
            assert dialog.result_counts == {
                "body": 1,
                "item": 1,
                "collection": 1,
                "filter": 1,
            }
            assert dialog._list.count() == 4
            kinds = [
                dialog._list.item(index).data(Qt.ItemDataRole.UserRole)[0]
                for index in range(dialog._list.count())
            ]
            assert kinds == ["item", "item", "collection", "filter"]

            # Empty queries and misses show their dedicated empty states.
            dialog._query_input.setText("")
            dialog.search()
            assert dialog._empty_state.isVisible() or not dialog._empty_state.isHidden()
            assert not dialog._list.isVisible()
            dialog._query_input.setText("nothingmatchesthis")
            dialog.search()
            assert _wait_search(qapp, dialog) is True
            assert dialog.result_counts == {"body": 0, "item": 0, "collection": 0, "filter": 0}

            dialog._query_input.setText("lantern")
            dialog.search()
            assert _wait_search(qapp, dialog) is True
            dialog._list.setCurrentRow(2)
            dialog._open_selected()
            assert dialog.activated_kind == "collection"
            assert dialog.activated_id == collection.id
        finally:
            dialog.deleteLater()
            qapp.processEvents()

        filter_dialog = FullTextSearchDialog(context, window, initial_query="lantern")
        try:
            assert _wait_search(qapp, filter_dialog) is True
            filter_dialog._list.setCurrentRow(3)
            filter_dialog._open_selected()
            assert filter_dialog.activated_kind == "filter"
            assert filter_dialog.activated_id == saved.id
        finally:
            filter_dialog.deleteLater()
            qapp.processEvents()

        # Disabling hides body hits and shows the closed state.
        context.settings = replace(context.settings, fulltext_search_enabled=False)
        disabled = FullTextSearchDialog(context, window, initial_query="lantern")
        try:
            assert disabled._query_input.isEnabled() is False
            assert disabled.result_counts == {"body": 0, "item": 0, "collection": 0, "filter": 0}
            assert not disabled._empty_state.isHidden()
            assert disabled._summary_label.text() == context.translator.tr(
                "fulltext.disabled.summary"
            )
        finally:
            disabled.deleteLater()
            qapp.processEvents()

        # Chinese locale uses the same non-empty disabled copy and real stats line.
        context.settings = replace(context.settings, fulltext_search_enabled=True)
        zh_dialog = FullTextSearchDialog(context, window)
        try:
            assert zh_dialog._summary_label.text() == context.translator.tr(
                "fulltext.index.summary",
                indexed=context.text_index.stats().indexed,
                chunks=context.text_index.stats().chunks,
                skipped=context.text_index.stats().skipped,
            )
        finally:
            zh_dialog.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_settings_dialog_fulltext_card_and_window_wiring(qapp, tmp_path: Path) -> None:
    window, home = _make_window_world(qapp, tmp_path)
    try:
        stats = window._context.text_index.stats()
        assert stats.total == 1 and stats.indexed == 1
        assert window._search_input.placeholderText() == (
            "筛选当前视图：标题、正文、合集或筛选方案…"
        )
        assert window._text_index_strip.isHidden()
        assert window._fulltext_search_action.text() == "全文搜索…"
        assert window._fulltext_search_action.isEnabled()
        assert window._fulltext_search_action in window._tools_menu.actions()
        assert window._fulltext_search_action in window._tool_actions

        dialog = SettingsDialog(window._context, window)
        dialog.show()
        dialog._show_section("sources")
        qapp.processEvents()
        try:
            assert dialog._fulltext_checkbox.isChecked() is True
            status = dialog._fulltext_status_label.text()
            assert "文本源 1" in status and "已索引 1" in status
            assert dialog._fulltext_clear_button.isEnabled() is True
            assert dialog._fulltext_start_button.isEnabled() is True

            dialog._fulltext_start_button.click()
            assert dialog._fulltext_message_label.isVisible()
            assert _wait_index_idle(qapp, window) is True
            assert dialog._fulltext_status_label.text().startswith("文本源 1")

            dialog._fulltext_clear_button.click()
            assert window._context.text_index.stats().total == 0
            assert dialog._fulltext_message_label.text() == "全文索引缓存已清空。"
            assert dialog._fulltext_clear_button.isEnabled() is False

            dialog._fulltext_checkbox.click()
            qapp.processEvents()
            assert window._context.settings.fulltext_search_enabled is False
            assert window._settings.fulltext_search_enabled is False
            assert window._search_input.placeholderText() == "筛选当前视图的标题或文件名…"
            assert dialog._fulltext_start_button.isEnabled() is False
            assert dialog._fulltext_status_label.text().startswith("全文搜索已关闭")
            saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
            assert saved["fulltext_search_enabled"] is False

            dialog._fulltext_checkbox.click()
            qapp.processEvents()
            assert window._context.settings.fulltext_search_enabled is True
            assert window._search_input.placeholderText() == (
                "筛选当前视图：标题、正文、合集或筛选方案…"
            )
            assert _wait_index_idle(qapp, window) is True
            assert window._context.text_index.stats().total == 1
        finally:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()

        # Cancelling through the host API leaves the completed state truthful.
        assert window.cancel_text_index() is False
        assert window.text_index_active() is False
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_window_text_index_progress_panel_and_cancel(qapp, tmp_path: Path, monkeypatch) -> None:
    window, _home = _make_window_world(qapp, tmp_path)
    try:
        entered = threading.Event()

        def slow_refresh(*, force=False, progress=None, cancel=None) -> TextIndexReport:
            del force
            entered.set()
            for _ in range(200):
                if cancel is not None and cancel():
                    return TextIndexReport(cancelled=True)
                if progress is not None:
                    progress(1, 2, "slow-path")
                time.sleep(0.01)
            return TextIndexReport(discovered=2, indexed=2)

        monkeypatch.setattr(window._context.text_index, "refresh", slow_refresh)
        assert window.start_text_index(force=True) is True
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not entered.is_set():
            qapp.processEvents()
            time.sleep(0.01)
        assert entered.is_set()
        qapp.processEvents()
        assert window.text_index_active() is True
        assert window._text_index_strip.isHidden() is False
        assert window._text_index_strip_label.text() == "正在建立全文索引 1/2"
        assert window._text_index_strip_label.toolTip() == "slow-path"
        assert window._text_index_cancel_button.isEnabled() is True
        assert "全文索引 1/2" in window._scan_status_label.text()

        assert window.cancel_text_index() is True
        assert _wait_index_idle(qapp, window) is True
        assert window.text_index_was_cancelled() is True
        assert window._text_index_strip.isHidden() is True
        # Stopped recaps are not part of the single-line status any more.
        assert window._scan_status_label.text() == ""
        assert window._search_input.placeholderText() == (
            "筛选当前视图：标题、正文、合集或筛选方案…"
        )
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


# ------------------------------------------------------------------ v1.17.0 offsets / jump
def test_chunk_text_with_offsets_matches_chunk_text() -> None:
    body = "alpha " * 100 + "\n\n" + "beta " * 300 + "\n" + "gamma"
    chunks = chunk_text(body)
    pairs = chunk_text_with_offsets(body)
    assert [piece for piece, _offset in pairs] == chunks
    assert pairs[0][1] >= 0
    for piece, offset in pairs:
        assert body[offset : offset + len(piece)] == piece


def test_hits_carry_absolute_offsets_and_stale_rows_are_rebuilt(tmp_path: Path) -> None:
    folder = tmp_path / "volume" / "anime" / "Novel"
    folder.mkdir(parents=True)
    body = "甲" * (CHUNK_CHARS + 50) + " NeedleToken " + "tail " * 120
    _write(folder / "long.txt", body)
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 24
    with closing(database.connect()) as connection:
        cursor = connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path, last_known_path,
                is_default, created_at
            ) VALUES ('anime', 'VOL1', 'Fake', 'anime', ?, 1, '2026-12-20T00:00:00+00:00')
            """,
            (str(tmp_path / "volume" / "anime"),),
        )
        connection.execute(
            """
            INSERT INTO library_items (
                id, root_id, relative_path, name, title, category, kind, is_missing, indexed_at
            ) VALUES (1, ?, 'Novel', 'Novel', 'Novel', 'anime', 'folder', 0,
                      '2026-12-20T00:00:00+00:00')
            """,
            (int(cursor.lastrowid or 0),),
        )
        connection.commit()
    index = FullTextIndex(database, _FakeLibrary([_fake_item(1, folder, name="Novel")]))
    report = index.refresh()
    assert report.indexed == 1
    normalized = normalize_text(body)
    expected = normalized.casefold().find("needletoken")
    assert expected > CHUNK_CHARS
    hits = index.search_hits("needletoken")
    assert len(hits) == 1
    hit = hits[0]
    assert hit.chunk_index >= 1
    assert hit.chunk_offset > 0
    assert hit.chunk_offset <= hit.match_offset == expected
    with closing(database.connect()) as connection:
        offsets = json.loads(
            connection.execute("SELECT chunk_offsets_json FROM text_sources").fetchone()[0]
        )
        assert offsets[hit.chunk_index] == hit.chunk_offset
        connection.execute("UPDATE text_sources SET chunk_offsets_json = ''")
        connection.commit()
    again = index.refresh()
    assert again.indexed == 1 and again.unchanged == 0
    assert index.search_hits("needletoken")[0].match_offset == expected


def test_search_dialog_hit_row_exposes_offset_hit_and_hint(qapp, tmp_path: Path) -> None:
    window, _home = _make_window_world(qapp, tmp_path)
    try:
        context = window._context
        dialog = FullTextSearchDialog(context, window, initial_query="lantern")
        try:
            assert _wait_search(qapp, dialog) is True
            first = dialog._list.item(0)
            data = first.data(Qt.ItemDataRole.UserRole)
            assert data[0] == "item" and isinstance(data[2], TextHit)
            hit = data[2]
            assert hit.source_kind == "txt"
            assert hit.match_offset > 0
            assert context.translator.tr("fulltext.result.hint.jump") in first.text()
            dialog._list.setCurrentRow(0)
            dialog._open_selected()
            assert dialog.activated_kind == "item"
            assert dialog.activated_hit == hit
            assert dialog.activated_query == "lantern"
        finally:
            dialog.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_fulltext_hit_dialog_shows_snippet_and_reports_open(qapp, tmp_path: Path) -> None:
    window, _home = _make_window_world(qapp, tmp_path)
    try:
        context = window._context
        hit = TextHit(
            item_id=1,
            source_kind="subtitle",
            relative_path="subs.srt",
            chunk_index=1,
            snippet="…完整命中片段 alpha lantern…",
            chunk_offset=40,
            match_offset=47,
        )
        dialog = FullTextHitDialog(context, "Lantern Notes", hit, "lantern", window)
        try:
            dialog.show()
            qapp.processEvents()
            assert dialog._snippet_view.toPlainText() == hit.snippet
            assert dialog._open_button.text() == context.translator.tr("fulltext.hit.open")
            dialog._open_button.click()
            qapp.processEvents()
            assert dialog.open_requested is True
            assert dialog.result() == int(dialog.DialogCode.Accepted)
        finally:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_search_dialog_short_query_is_cancellable_and_discards_stale_results(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    window, _home = _make_window_world(qapp, tmp_path)
    try:
        context = window._context
        started = threading.Event()

        def slow(query, *, limit=60, cancel=None):
            del query, limit
            started.set()
            for _ in range(500):
                if cancel is not None and cancel():
                    raise TextSearchCancelled()
                time.sleep(0.01)
            return []

        monkeypatch.setattr(context.text_index, "search_hits", slow)
        dialog = FullTextSearchDialog(context, window)
        try:
            dialog._query_input.setText("la")
            dialog.search()
            deadline = time.monotonic() + 3.0
            while not started.is_set() and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            assert started.is_set()
            assert dialog._summary_label.text() == context.translator.tr(
                "fulltext.search.short_scanning"
            )
            assert not dialog._cancel_button.isHidden()
            dialog._cancel_search()
            assert dialog._summary_label.text() == context.translator.tr(
                "fulltext.search.cancelled"
            )
            assert not dialog._empty_state.isHidden()
            deadline = time.monotonic() + 3.0
            while dialog._threads and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            assert dialog._threads == []
        finally:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()

        original = context.text_index.search_hits
        gate = threading.Event()
        first_started = threading.Event()

        def gated(query, *, limit=60, cancel=None):
            if query == "lantern":
                first_started.set()
                gate.wait(3.0)
            return original(query, limit=limit, cancel=cancel)

        monkeypatch.setattr(context.text_index, "search_hits", gated)
        dialog = FullTextSearchDialog(context, window)
        try:
            dialog._query_input.setText("lantern")
            dialog.search()
            deadline = time.monotonic() + 3.0
            while not first_started.is_set() and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            assert first_started.is_set()
            dialog._query_input.setText("")
            dialog.search()
            gate.set()
            deadline = time.monotonic() + 3.0
            while dialog._threads and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            qapp.processEvents()
            assert dialog._list.count() == 0
            assert dialog.result_counts == {"body": 0, "item": 0, "collection": 0, "filter": 0}
        finally:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_settings_rebuild_button_requests_force_rebuild(qapp, tmp_path: Path, monkeypatch) -> None:
    window, _home = _make_window_world(qapp, tmp_path)
    try:
        calls: list[bool] = []
        monkeypatch.setattr(
            window,
            "start_text_index",
            lambda *, force=False: calls.append(force) or True,
        )
        dialog = SettingsDialog(window._context, window)
        try:
            dialog.show()
            dialog._show_section("sources")
            qapp.processEvents()
            assert dialog._fulltext_rebuild_button.isEnabled() is True
            assert dialog._fulltext_rebuild_button.text() == "重建索引"
            dialog._fulltext_rebuild_button.click()
            qapp.processEvents()
            assert calls == [True]
            assert dialog._fulltext_message_label.text() == "已开始重建全文索引。"
        finally:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_window_routes_book_hit_to_reader_jump_and_subtitle_hit_to_snippet(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import media_library.ui.main_window_fulltext as fulltext_window

    window, home = _make_window_world(qapp, tmp_path)
    try:
        context = window._context
        _write(
            home / "番剧" / "Novel" / "subs.srt", "1\n00:00:01,000 --> 00:00:02,000\nlantern song\n"
        )
        window.start_text_index(force=True)
        assert _wait_index_idle(qapp, window) is True
        hits = context.text_index.search_hits("lantern", limit=20)
        book_hit = next(hit for hit in hits if hit.source_kind == "txt")
        sub_hit = next(hit for hit in hits if hit.source_kind == "subtitle")

        reader_calls: list[tuple[tuple, dict]] = []

        class FakeReader:
            def __init__(self, *args, **kwargs):
                reader_calls.append((args, kwargs))

        executed: list[object] = []
        monkeypatch.setattr(fulltext_window, "ReaderDialog", FakeReader)
        monkeypatch.setattr(
            fulltext_window, "exec_and_release", lambda dialog: executed.append(dialog)
        )

        class FakeSearch:
            def __init__(self, *args, **kwargs):
                self.activated_kind = "item"
                self.activated_id = book_hit.item_id
                self.activated_hit = book_hit
                self.activated_query = "lantern"

        monkeypatch.setattr(fulltext_window, "FullTextSearchDialog", FakeSearch)
        window._open_fulltext_search()
        assert len(reader_calls) == 1
        args, kwargs = reader_calls[0]
        assert args[0] is context and args[2] is window
        assert Path(args[1]).name == "story.txt"
        assert kwargs == {
            "item_id": book_hit.item_id,
            "relative_path": "story.txt",
            "jump_query": "lantern",
            "jump_char": book_hit.match_offset,
        }
        assert len(executed) == 2  # search dialog + reader

        snippet_calls: list[tuple[tuple, dict]] = []

        class FakeSnippet:
            open_requested = False

            def __init__(self, *args, **kwargs):
                snippet_calls.append((args, kwargs))

        monkeypatch.setattr(fulltext_window, "FullTextHitDialog", FakeSnippet)

        class FakeSubSearch(FakeSearch):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.activated_id = sub_hit.item_id
                self.activated_hit = sub_hit

        monkeypatch.setattr(fulltext_window, "FullTextSearchDialog", FakeSubSearch)
        window._open_fulltext_search()
        assert len(snippet_calls) == 1
        args, kwargs = snippet_calls[0]
        assert args[0] is context and args[2] == sub_hit and args[3] == "lantern"
        assert window._current_item is not None and window._current_item.id == sub_hit.item_id
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
