from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.metadata import (
    EffectiveMetadata,
    MetadataCandidate,
    MetadataValidationError,
)


def _make_item(
    tmp_path: Path,
    name: str = "clip.mp3",
    category: str = "voice",
) -> tuple[object, object]:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / {"voice": "音声", "videos": "视频", "games": "游戏"}[category]
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    context.library.scan(categories=[category])
    item = next(item for item in context.library.list_items(category) if item.name == name)
    return context, item


def test_manual_fields_and_effective_metadata(tmp_path: Path) -> None:
    context, item = _make_item(tmp_path)
    metadata = context.metadata
    assert metadata.effective(item.id) == EffectiveMetadata()
    assert metadata.manual_fields(item.id) == {}

    saved = metadata.set_manual_fields(
        item.id,
        {"title": "  My Title  ", "creator": "Circle A", "description": ""},
    )
    assert saved == {"title": "My Title", "creator": "Circle A"}
    effective = metadata.effective(item.id)
    assert dict(effective.fields) == {"title": "My Title", "creator": "Circle A"}
    assert dict(effective.origins) == {"title": "manual", "creator": "manual"}
    assert effective.link is None
    assert effective.has_any is True
    assert effective.title == "My Title"

    metadata.set_manual_fields(item.id, {"creator": None, "release_date": "2026-12-01"})
    assert metadata.manual_fields(item.id) == {
        "title": "My Title",
        "release_date": "2026-12-01",
    }
    effective = metadata.effective(item.id)
    assert "creator" not in effective.fields
    assert "title" in effective.fields
    assert effective.fields["release_date"] == "2026-12-01"

    with pytest.raises(MetadataValidationError):
        metadata.set_manual_fields(item.id, {"unknown": "x"})
    with pytest.raises(MetadataValidationError):
        metadata.set_manual_fields(item.id, {"title": "x" * 301})
    with pytest.raises(MetadataValidationError):
        metadata.set_manual_fields(item.id, {"description": "x" * 6001})
    assert metadata.manual_fields(item.id)["title"] == "My Title"

    metadata.set_manual_fields(item.id, {"title": "   "})
    assert "title" not in metadata.manual_fields(item.id)
    assert "title" not in metadata.effective(item.id).fields
    assert metadata.effective(item.id).title is None
    assert metadata.effective(987654) == EffectiveMetadata()
    assert (
        metadata.effective_many([item.id, 987654])[item.id].fields["release_date"] == "2026-12-01"
    )


def test_effective_many_chunks_large_id_sets_below_sqlite_variable_limit(
    tmp_path: Path, monkeypatch
) -> None:
    context, item = _make_item(tmp_path)
    context.metadata.set_manual_fields(item.id, {"title": "Chunked"})
    original_connect = context.database.connect

    def limited_connect():
        connection = original_connect()
        connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 550)
        return connection

    monkeypatch.setattr(context.database, "connect", limited_connect)
    effective = context.metadata.effective_many([item.id, *range(10_000, 10_600)])
    assert effective[item.id].fields["title"] == "Chunked"


def test_apply_candidate_preserves_manual_and_replaces_provider_fields(
    tmp_path: Path,
) -> None:
    context, item = _make_item(tmp_path)
    metadata = context.metadata
    metadata.set_manual_fields(item.id, {"title": "手动标题", "creator": "手动社团"})
    candidate = MetadataCandidate(
        provider_id="fake",
        provider_item_id="F-001",
        confidence=80,
        reason="test_match",
        title="来源标题",
        original_title="原文标题",
        creator="来源社团",
        release_date="2026-01-02",
        description="来源简介",
        source_url="https://example.test/work/F-001",
    )
    result = metadata.apply_candidate(item.id, candidate)
    assert result.applied_fields == (
        "title",
        "original_title",
        "creator",
        "release_date",
        "description",
    )
    assert result.preserved_manual_fields == ("title", "creator")
    effective = metadata.effective(item.id)
    assert effective.fields["title"] == "手动标题"
    assert effective.fields["creator"] == "手动社团"
    assert effective.fields["original_title"] == "原文标题"
    assert effective.fields["release_date"] == "2026-01-02"
    assert effective.fields["description"] == "来源简介"
    assert effective.origins["title"] == "manual"
    assert effective.origins["creator"] == "manual"
    assert effective.origins["original_title"] == "provider"
    link = effective.link
    assert link is not None
    assert (link.provider_id, link.provider_item_id, link.confidence) == ("fake", "F-001", 80)
    assert link.source_url == "https://example.test/work/F-001"
    assert link.reason == "test_match"
    assert link.bound_at and link.updated_at

    second = MetadataCandidate(
        provider_id="fake2",
        provider_item_id="F-002",
        confidence=90,
        reason="second",
        title="来源标题二",
        original_title="原文二",
        creator="来源社团二",
        description=None,
        release_date=None,
    )
    metadata.apply_candidate(item.id, second)
    effective = metadata.effective(item.id)
    assert effective.fields["title"] == "手动标题"
    assert effective.fields["creator"] == "手动社团"
    assert effective.fields["original_title"] == "原文二"
    assert "description" not in effective.fields
    assert "release_date" not in effective.fields
    assert effective.link is not None and effective.link.provider_item_id == "F-002"
    assert effective.link.confidence == 90

    with pytest.raises(MetadataValidationError):
        metadata.apply_candidate(
            item.id,
            MetadataCandidate(
                provider_id="bad",
                provider_item_id="B-1",
                confidence=50,
                reason="bad",
                title="x" * 301,
            ),
        )
    assert metadata.effective(item.id).link is not None
    assert metadata.effective(item.id).link.provider_item_id == "F-002"

    metadata.clear_binding(item.id)
    effective = metadata.effective(item.id)
    assert effective.link is None
    assert dict(effective.fields) == {"title": "手动标题", "creator": "手动社团"}
    assert all(origin == "manual" for origin in effective.origins.values())

    metadata.clear_manual_fields(item.id)
    assert metadata.effective(item.id) == EffectiveMetadata()


def test_manual_candidate_validation(tmp_path: Path) -> None:
    context, item = _make_item(tmp_path)
    metadata = context.metadata
    for confidence in (-1, 101):
        with pytest.raises(ValueError):
            MetadataCandidate("p", "i", confidence, "r")
    with pytest.raises(ValueError):
        MetadataCandidate("", "i", 50, "r")
    with pytest.raises(ValueError):
        MetadataCandidate("p", "", 50, "r")
    with pytest.raises(ValueError):
        MetadataCandidate("p", "i", True, "r")
    with pytest.raises(ValueError):
        MetadataCandidate("p", "i", 50, "r", source_url="ftp://example.test/x")
    candidate = MetadataCandidate(
        "p", "i", 0, "r", title="  T  ", original_title="  ", description=None
    )
    assert candidate.field_values() == {"title": "T"}
    metadata.apply_candidate(item.id, candidate)
    assert metadata.effective(item.id).link is not None


def test_library_title_search_and_display_use_effective_metadata_title(
    tmp_path: Path,
) -> None:
    context, item = _make_item(tmp_path, "original clip.mp3")
    metadata = context.metadata
    library = context.library
    assert item.title == "original clip"
    assert item.effective_title == "original clip"
    assert library.list_items("voice", "original clip")[0].id == item.id

    metadata.set_manual_fields(item.id, {"title": "全新标题 Unique"})
    found = library.list_items("voice", "全新标题")
    assert [entry.id for entry in found] == [item.id]
    assert found[0].title == "original clip"
    assert found[0].display_title == "全新标题 Unique"
    assert found[0].effective_title == "全新标题 Unique"
    assert library.list_items("voice", "Unique")[0].display_title == "全新标题 Unique"
    assert isinstance(library.list_items("voice")[0].display_title, str)

    metadata.apply_candidate(
        item.id,
        MetadataCandidate(
            "fake", "F-9", 77, "test_match", title="来源显示标题", creator="来源社团"
        ),
    )
    assert library.list_items("voice")[0].effective_title == "全新标题 Unique"
    assert library.list_items("voice", "来源显示标题") == []
    metadata.set_manual_fields(item.id, {"title": ""})
    assert library.list_items("voice")[0].effective_title == "来源显示标题"
    assert library.list_items("voice", "来源显示标题")[0].display_title == "来源显示标题"
    metadata.clear_binding(item.id)
    assert library.list_items("voice")[0].display_title is None
    assert library.list_items("voice", "来源显示标题") == []


def test_metadata_rows_cascade_when_item_is_removed(tmp_path: Path) -> None:
    context, item = _make_item(tmp_path)
    context.metadata.set_manual_fields(item.id, {"creator": "Circle"})
    context.metadata.apply_candidate(
        item.id, MetadataCandidate("p", "I-1", 60, "r", title="Provider title")
    )
    with closing(context.database.connect()) as connection:
        connection.execute("DELETE FROM library_items WHERE id = ?", (item.id,))
        connection.commit()
        fields = connection.execute("SELECT COUNT(*) AS c FROM item_metadata_fields").fetchone()[
            "c"
        ]
        links = connection.execute("SELECT COUNT(*) AS c FROM item_metadata_links").fetchone()["c"]
    assert fields == 0
    assert links == 0
    assert context.metadata.effective(item.id) == EffectiveMetadata()
