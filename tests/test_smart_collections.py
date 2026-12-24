"""Service tests for N-05 smart collections stored in ``saved_filters``."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.filters import FilterError, LibraryFilterState, SavedFilterService


def _write(path: Path, data: bytes = b"x" * 12) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha" / "a.txt")
    _write(home / "游戏" / "Beta" / "b.txt")
    _write(home / "视频" / "Clip.mp4")
    return bootstrap(home, console_log=False, online_metadata=False)


def test_smart_collection_roundtrip_and_legacy_isolation(tmp_path: Path) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    legacy = service.save_filter("旧方案", LibraryFilterState(favorites_only=True))
    state = LibraryFilterState(
        category="games", tags=(1,), favorites_only=True, rating_min=3, completion="finished"
    )
    smart = service.save_smart_collection("  高分游戏  ", state, query="  Alpha  ", icon="star")
    assert smart.name == "高分游戏"
    assert smart.is_smart is True
    assert smart.query == "Alpha"
    assert smart.icon == "star"
    assert smart.state == state
    # The legacy path only lists is_smart = 0 rows.
    assert [item.id for item in service.list_filters()] == [legacy.id]
    assert [item.id for item in service.list_smart_collections()] == [smart.id]
    assert service.get_filter(smart.id).is_smart is True
    # Legacy save_filter updates do not turn a smart row into a legacy one.
    with pytest.raises(FilterError):
        service.save_filter("改坏它", state, filter_id=smart.id)
    assert service.get_filter(smart.id).is_smart is True


def test_smart_collections_sort_order_and_update_preserve_metadata(tmp_path: Path) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    first = service.save_smart_collection("乙", LibraryFilterState(rating_min=2))
    second = service.save_smart_collection("甲", LibraryFilterState(rating_min=4))
    assert [item.id for item in service.list_smart_collections()] == [first.id, second.id]
    reordered = service.reorder_smart_collections([second.id, first.id])
    assert [item.id for item in reordered] == [second.id, first.id]
    assert [item.sort_order for item in reordered] == [0, 1]
    updated = service.save_smart_collection(
        "甲",
        LibraryFilterState(rating_min=5),
        query="new",
        collection_id=second.id,
    )
    assert updated.id == second.id
    assert updated.is_smart is True
    assert updated.sort_order == 0
    assert updated.state.rating_min == 5 and updated.query == "new"
    assert updated.created_at == second.created_at
    with pytest.raises(FilterError) as excinfo:
        service.save_smart_collection("乙", LibraryFilterState())
    assert excinfo.value.code == "filter.error.duplicate"


def test_corrupt_payload_degrades_safely(tmp_path: Path) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    with context.database.connection() as connection:
        cursor = connection.execute(
            "INSERT INTO saved_filters (name, name_key, payload_json, created_at, updated_at, "
            "is_smart, sort_order, icon) VALUES ('坏数据', '坏数据', '{not json', "
            "'2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00', 1, 0, '')"
        )
        corrupt_id = int(cursor.lastrowid or 0)
        connection.commit()
    saved = service.get_filter(corrupt_id)
    assert saved.state == LibraryFilterState()
    assert saved.query == ""
    assert saved.is_smart is True
    assert "corrupt" in service.smart_collection_warnings(corrupt_id)
    assert [item.id for item in service.list_smart_collections()] == [corrupt_id]


def test_missing_tag_and_invalid_condition_warnings(tmp_path: Path) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    tag = context.tags.create_tag("待读", "items")
    saved = service.save_smart_collection("标签合集", LibraryFilterState(tags=(tag.id,)))
    valid_state = service.get_filter(saved.id).state
    assert valid_state.tags == (tag.id,)
    assert service.smart_collection_warnings(saved.id) == ()
    context.tags.delete_tag(tag.id)
    warnings = service.smart_collection_warnings(saved.id)
    assert "missing_tag" in warnings

    with context.database.connection() as connection:
        payload = (
            '{"category":"bogus","tags":[-4],"availability":"weird",'
            '"completion":"odd","sort":"nope","tag_match":"both"}'
        )
        cursor = connection.execute(
            "INSERT INTO saved_filters (name, name_key, payload_json, created_at, updated_at, "
            "is_smart, sort_order, icon) VALUES ('无效', '无效', ?, "
            "'2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00', 1, 0, '')",
            (payload,),
        )
        invalid_id = int(cursor.lastrowid or 0)
        connection.commit()
    invalid_warnings = service.smart_collection_warnings(invalid_id)
    assert "invalid_condition" in invalid_warnings
    # Reading still falls back to safe defaults instead of raising.
    assert service.get_filter(invalid_id).state == LibraryFilterState()


def test_delete_smart_collection_and_unknown_names(tmp_path: Path) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    saved = service.save_smart_collection("临时", LibraryFilterState())
    assert service.delete_filter(saved.id) is True
    assert service.list_smart_collections() == []
    with pytest.raises(FilterError):
        service.get_filter(saved.id)
    with pytest.raises(FilterError) as excinfo:
        service.save_smart_collection("   ", LibraryFilterState())
    assert excinfo.value.code == "filter.error.name_empty"
