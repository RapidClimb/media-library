"""Stage 7 P2-2: two-character CJK bigram indexes and index versioning."""

from __future__ import annotations

import contextlib
from pathlib import Path

from media_library.app import bootstrap
from media_library.search_index import (
    INDEX_VERSION_KEY,
    SHORT_TABLE,
    TEXT_SHORT_TABLE,
    SearchPlan,
    bigram_tokens,
    query_is_indexed,
    query_plan,
    search_entity_ids,
)


def _write(path: Path, data: bytes | str = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "音声" / "同人音声 星灯" / "track.mp3")
    _write(home / "音声" / "夜の作品" / "track.mp3")
    _write(home / "音声" / "Night Album" / "track.mp3")
    _write(
        home / "音声" / "Night Album" / "story.txt",
        "The alder lantern glows beside 星灯 and 物語 notes.",
    )
    context = bootstrap(home, console_log=False)
    context.library.scan()
    context.text_index.refresh()
    return context


def test_bigram_tokens_and_query_plan_route_cjk_short_terms() -> None:
    assert bigram_tokens("夜の作品 星灯, ABC 同人音声") == ("夜の の作 作品 星灯 同人 人音 音声")
    assert bigram_tokens("abc lantern") == ""
    assert query_plan("同人") == SearchPlan(trigram=None, short_tokens=("同人",))
    assert query_plan("夜の") == SearchPlan(trigram=None, short_tokens=("夜の",))
    # Three-character katakana already uses the trigram table.
    assert query_plan("アニメ") == SearchPlan(trigram='"アニメ"', short_tokens=())
    # ASCII two-character tokens stay on the documented LIKE slow path.
    assert query_plan("la") is None
    assert query_is_indexed("星灯") is True
    assert query_is_indexed("la") is False
    mixed = query_plan("星灯 alder")
    assert mixed is not None and mixed.trigram == '"alder"' and mixed.short_tokens == ("星灯",)
    assert query_plan("星 灯") is None  # one-character tokens still need LIKE


def test_two_character_cjk_queries_use_bigram_index_without_count_scan(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items = context.library.list_items()
    voice = next(item for item in items if "同人音声" in item.name)
    night = next(item for item in items if "夜の作品" in item.name)
    album = next(item for item in items if item.name == "Night Album")

    assert [item.id for item in context.library.list_items("all", "同人")] == [voice.id]
    assert [item.id for item in context.library.list_items("all", "夜の")] == [night.id]
    # Body text is matched through the chunk bigram companion as well (物語 only
    # exists inside story.txt, not in any item name).
    assert [item.id for item in context.library.list_items("all", "物語")] == [album.id]

    with contextlib.closing(context.database.connect()) as connection:
        statements: list[str] = []
        connection.set_trace_callback(statements.append)
        ids = search_entity_ids(connection, "同人", "item")
        connection.set_trace_callback(None)
        assert ids is not None and voice.id in ids
        joined = "\n".join(statements)
        assert "app_meta" in joined
        assert SHORT_TABLE in joined
        assert TEXT_SHORT_TABLE in joined
        assert "COUNT(" not in joined.upper()

    with contextlib.closing(context.database.connect()) as connection:
        short_rows = int(connection.execute(f"SELECT COUNT(*) FROM {SHORT_TABLE}").fetchone()[0])
        text_rows = int(
            connection.execute(f"SELECT COUNT(*) FROM {TEXT_SHORT_TABLE}").fetchone()[0]
        )
        assert short_rows >= len(items)
        assert text_rows >= 1


def test_dropped_or_stale_short_index_rebuilds_once_then_falls_back_safely(tmp_path: Path) -> None:
    context = _context(tmp_path)
    voice = next(item for item in context.library.list_items() if "同人音声" in item.name)
    with contextlib.closing(context.database.connect()) as connection:
        connection.execute(f"DROP TABLE {SHORT_TABLE}")
        connection.commit()
        ids = search_entity_ids(connection, "同人", "item")
        assert ids is not None and voice.id in ids
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (SHORT_TABLE,)
        ).fetchone()
        assert exists is not None

        connection.execute(
            "UPDATE app_meta SET value = 'stale' WHERE key = ?", (INDEX_VERSION_KEY,)
        )
        connection.execute(f"DELETE FROM {SHORT_TABLE}")
        connection.commit()
        rebuilt = search_entity_ids(connection, "夜の", "item")
        assert rebuilt is not None and len(rebuilt) == 1

        # With the companion dropped again after a search failure path, the
        # catalog call must still be able to fall back to LIKE.
        connection.execute(f"DROP TABLE {SHORT_TABLE}")
        connection.execute(
            "UPDATE app_meta SET value = 'stale' WHERE key = ?", (INDEX_VERSION_KEY,)
        )
        connection.commit()
        assert search_entity_ids(connection, "同人", "item") is not None


def test_fulltext_two_character_queries_use_short_chunks_and_rebuild(tmp_path: Path) -> None:
    context = _context(tmp_path)
    hits = context.text_index.search_hits("星灯")
    assert hits and "星灯" in hits[0].snippet
    mixed = context.text_index.search_hits("星灯 alder")
    assert mixed and "星灯" in mixed[0].snippet
    japanese = context.text_index.search_hits("物語")
    assert japanese and "物語" in japanese[0].snippet

    with contextlib.closing(context.database.connect()) as connection:
        connection.execute(f"DROP TABLE {TEXT_SHORT_TABLE}")
        connection.commit()
    rebuilt = context.text_index.search_hits("星灯")
    assert rebuilt and "星灯" in rebuilt[0].snippet
    with contextlib.closing(context.database.connect()) as connection:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (TEXT_SHORT_TABLE,)
        ).fetchone()
        assert row is not None

    # A LIKE-only token still returns body hits through the documented fallback.
    single = context.text_index.search_hits("星")
    assert single and "星灯" in single[0].snippet


def test_search_entity_ids_returns_none_for_like_tokens(tmp_path: Path) -> None:
    context = _context(tmp_path)
    with contextlib.closing(context.database.connect()) as connection:
        assert search_entity_ids(connection, "la", "item") is None
        assert search_entity_ids(connection, "星", "item") is None
    try:
        with contextlib.closing(context.database.connect()) as connection:
            search_entity_ids(connection, "同人", "bogus")
    except ValueError as exc:
        assert "Unknown search entity type" in str(exc)
    else:  # pragma: no cover - explicit failure message
        raise AssertionError("expected ValueError for unknown entity type")
