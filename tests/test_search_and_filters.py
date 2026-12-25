from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.filters import FilterError, LibraryFilterState, SavedFilterService
from media_library.library import LibraryError
from media_library.metadata import MetadataCandidate
from media_library.search_index import SHORT_TABLE
from media_library.search_index import rebuild as rebuild_search_index
from media_library.tagging import TagError


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "游戏" / "Portal 2" / "Game.exe")
    _write(home / "音声" / "RJ01234567 夜の作品.mp3")
    _write(home / "视频" / "Some Clip.mp4")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    return context, home


def test_fts_search_uses_effective_metadata_aliases_and_short_fallback(tmp_path: Path) -> None:
    context, _home = _context(tmp_path)
    portal = next(item for item in context.library.list_items() if item.name == "Portal 2")
    voice = next(item for item in context.library.list_items() if item.category == "voice")
    metadata = context.metadata
    metadata.set_manual_fields(
        portal.id,
        {
            "title": "Portal 2 Deluxe",
            "creator": "Valve Studio",
            "release_date": "2011-04-19",
            "description": "A puzzle game about portals",
            "artists": "Ellen Artist",
            "voice_actors": "Narrator Voice",
        },
    )
    assert context.library.list_items("all", "Portal")[0].id == portal.id
    assert context.library.list_items("all", "Deluxe")[0].id == portal.id
    assert context.library.list_items("all", "Valve")[0].id == portal.id
    assert context.library.list_items("all", "Ellen")[0].id == portal.id
    assert context.library.list_items("all", "Narrator")[0].id == portal.id
    assert context.library.list_items("all", "portals")[0].id == portal.id

    metadata.apply_candidate(
        portal.id,
        MetadataCandidate(
            "steam",
            "10",
            90,
            "test",
            title="Zelda Secret",
            original_title="Hidden Original",
            creator="Provider Studio",
        ),
    )
    # Manual title wins in the search index just like it does in the detail view.
    assert context.library.list_items("all", "Zelda") == []
    assert context.library.list_items("all", "Deluxe")[0].id == portal.id
    # Non-overridden provider fields (original title) are searchable; overridden
    # provider creator stays hidden by the manual creator.
    assert context.library.list_items("all", "Original")[0].id == portal.id
    assert context.library.list_items("all", "Provider") == []

    tag = context.tags.create_tag("ASMR", "highlights")
    context.tags.add_tag_alias(tag.id, "同人音声")
    context.tags.set_manual_tags(portal.id, [tag.id])
    assert context.library.list_items("all", "同人音声")[0].id == portal.id
    assert context.library.list_items("all", "同人")[0].id == portal.id  # short LIKE fallback

    # Short (1-2 char) queries fall back to LIKE and still match filenames/titles.
    assert context.library.list_items("all", "夜の")[0].id == voice.id

    bookmark = context.bookmarks.create_bookmark(
        "https://example.org/reading-list", "Portal Notes", "valve archive", tag_ids=[tag.id]
    )
    assert [entry.id for entry in context.bookmarks.list_bookmarks(query="Portal")] == [bookmark.id]
    assert [entry.id for entry in context.bookmarks.list_bookmarks(query="archive")] == [
        bookmark.id
    ]
    assert [entry.id for entry in context.bookmarks.list_bookmarks(query="同人")] == [bookmark.id]
    context.bookmarks.update_bookmark(
        bookmark.id,
        url=bookmark.url,
        title="Valve Fieldbook",
        description=bookmark.description,
        icon_filename=bookmark.icon_filename,
    )
    assert context.bookmarks.list_bookmarks(query="Portal") == []
    assert [entry.id for entry in context.bookmarks.list_bookmarks(query="Fieldbook")] == [
        bookmark.id
    ]

    # Deleting the FTS rows is self-healing: the next long query rebuilds them.
    connection = context.database.connect()
    try:
        connection.execute("DELETE FROM library_search")
        connection.commit()
    finally:
        connection.close()
    assert context.library.list_items("all", "Portal")[0].id == portal.id
    assert [entry.id for entry in context.bookmarks.list_bookmarks(query="Fieldbook")] == [
        bookmark.id
    ]


def _index_rows(context) -> tuple[list[tuple], list[tuple]]:
    connection = context.database.connect()
    try:
        search_rows = [
            (str(row[0]), str(row[1]), " ".join(str(row[2]).split()))
            for row in connection.execute(
                "SELECT entity_type, entity_id, text FROM library_search "
                "ORDER BY entity_type, entity_id"
            ).fetchall()
        ]
        short_rows = [
            tuple(row)
            for row in connection.execute(
                f"SELECT entity_type, entity_id, tokens FROM {SHORT_TABLE} "
                "ORDER BY entity_type, entity_id"
            ).fetchall()
        ]
    finally:
        connection.close()
    return search_rows, short_rows


def test_tag_mutations_keep_incremental_search_index_equivalent_to_rebuild(
    tmp_path: Path,
) -> None:
    context, _home = _context(tmp_path)
    items = context.library.list_items()
    portal = next(item for item in items if item.name == "Portal 2")
    voice = next(item for item in items if item.category == "voice")
    bookmark = context.bookmarks.create_bookmark(
        "https://example.org/tagged", "Tagged Bookmark", "tagged description"
    )
    tags = context.tags
    alpha = tags.create_tag("Alpha", "highlights")
    beta = tags.create_tag("Beta", "highlights")

    tags.set_manual_tags(portal.id, [alpha.id])
    tags.set_metadata_tags(voice.id, [alpha.id])
    tags.set_bookmark_tags(bookmark.id, [alpha.id])
    tags.add_tags_to_items([portal.id], [beta.id])
    tags.apply_manual_tag_change([portal.id], [beta.id], action="remove")
    tags.replace_manual_tags_with_snapshot(portal.id, [alpha.id, beta.id])
    removed = tags.apply_manual_tag_change([portal.id], [alpha.id], action="remove")
    assert removed.success_count == 1
    assert tags.restore_manual_tag_snapshot(removed)
    tags.update_tag(alpha.id, name="Alpha Renamed")
    tags.save_tag(alpha.id, name="Alpha Saved", kind="highlights", aliases=["Alias One"])
    tags.add_tag_alias(alpha.id, "Alias Two")
    assert [item.id for item in context.library.list_items("all", "Alias Two")] == [
        portal.id,
        voice.id,
    ]
    assert [entry.id for entry in context.bookmarks.list_bookmarks(query="Alias Two")] == [
        bookmark.id
    ]
    gamma = tags.create_tag("Gamma", "highlights")
    tags.add_tags_to_items([voice.id], [gamma.id])
    tags.set_bookmark_tags(bookmark.id, [gamma.id])
    merged = tags.merge_tags(gamma.id, alpha.id)
    assert merged.moved_manual == 1
    assert merged.moved_bookmark_links == 1
    tags.delete_tag(beta.id)
    assert [tag.name for tag in context.tags.tags_for_item(portal.id)] == ["Alpha Saved"]
    assert [tag.name for tag in context.tags.tags_for_bookmark(bookmark.id)] == ["Alpha Saved"]

    incremental = _index_rows(context)
    connection = context.database.connect()
    try:
        rebuild_search_index(connection)
        connection.commit()
    finally:
        connection.close()
    # Freshly scanned rows omit empty trailing tag slots; only token text matters.
    assert incremental == _index_rows(context)


def test_advanced_filters_rating_and_availability(tmp_path: Path) -> None:
    context, home = _context(tmp_path)
    library = context.library
    portal = next(item for item in library.list_items() if item.name == "Portal 2")
    voice = next(item for item in library.list_items() if item.category == "voice")
    clip = next(item for item in library.list_items() if item.category == "videos")
    context.metadata.set_manual_fields(
        portal.id,
        {
            "creator": "Valve Studio",
            "release_date": "2011-04-19",
            "artists": "Ellen Artist",
            "voice_actors": "Narrator Voice",
        },
    )
    context.metadata.set_manual_fields(
        voice.id,
        {"creator": "Kagerou Circle", "release_date": "2024-11-02"},
    )
    context.metadata.set_manual_fields(clip.id, {"release_date": "2019-01-01"})
    assert library.set_rating(portal.id, 5) == 5
    assert library.set_rating(voice.id, 3) == 3
    with pytest.raises(LibraryError):
        library.set_rating(portal.id, 6)
    with pytest.raises(LibraryError):
        library.set_rating(99999, 4)

    def ids(items) -> set[int]:
        return {item.id for item in items}

    assert ids(library.list_items("all", rating_min=4)) == {portal.id}
    assert ids(library.list_items("all", year_from=2020)) == {voice.id}
    assert ids(library.list_items("all", year_from=2010, year_to=2019)) == {portal.id, clip.id}
    assert ids(library.list_items("all", creator="valve")) == {portal.id}
    assert ids(library.list_items("all", artists="ellen")) == {portal.id}
    assert ids(library.list_items("all", voice_actors="narrator")) == {portal.id}
    combined = library.list_items("all", rating_min=3, creator="kagerou", year_from=2024)
    assert [item.id for item in combined] == [voice.id]

    assert [item.id for item in library.list_items("all", sort="rating_desc")][:2] == [
        portal.id,
        voice.id,
    ]
    assert [item.id for item in library.list_items("all", sort="rating_asc")][0] == voice.id
    assert [item.id for item in library.list_items("all", sort="rating_asc")][-1] == clip.id

    (home / "音声" / "RJ01234567 夜の作品.mp3").unlink()
    library.scan()
    assert ids(library.list_items("all", availability="missing")) == {voice.id}
    assert voice.id not in ids(library.list_items("all", availability="available"))
    assert ids(library.list_items("all", availability="available")) == {portal.id, clip.id}


def test_tag_hierarchy_aliases_merge_and_filter_semantics(tmp_path: Path) -> None:
    context, _home = _context(tmp_path)
    tags = context.tags
    items = {item.name: item for item in context.library.list_items()}
    rpg = tags.create_tag("RPG", "play")
    action = tags.create_tag("动作RPG", "play", parent_id=rpg.id)
    souls = tags.create_tag("类魂", "play", parent_id=action.id)
    short = tags.create_tag("短篇", "situations")

    with pytest.raises(TagError) as excinfo:
        tags.create_tag("错误类别", "play", parent_id=short.id)
    assert excinfo.value.code == "tag.error.parent_kind"
    with pytest.raises(TagError) as excinfo:
        tags.update_tag(rpg.id, parent_id=souls.id)
    assert excinfo.value.code == "tag.error.parent_cycle"
    with pytest.raises(TagError) as excinfo:
        tags.update_tag(rpg.id, parent_id=rpg.id)
    assert excinfo.value.code == "tag.error.parent_self"
    with pytest.raises(TagError) as excinfo:
        tags.update_tag(rpg.id, kind="situations")
    assert excinfo.value.code == "tag.error.kind_in_use"

    rpg = tags.add_tag_alias(rpg.id, "角色扮演")
    assert "角色扮演" in rpg.aliases
    with pytest.raises(TagError) as excinfo:
        tags.add_tag_alias(short.id, "角色扮演")
    assert excinfo.value.code == "tag.error.alias_duplicate"
    with pytest.raises(TagError) as excinfo:
        tags.add_tag_alias(short.id, "RPG")
    assert excinfo.value.code == "tag.error.alias_duplicate"
    with pytest.raises(TagError) as excinfo:
        tags.create_tag("角色扮演", "play")
    assert excinfo.value.code == "tag.error.duplicate"

    tags.set_manual_tags(items["Portal 2"].id, [souls.id, short.id])
    tags.set_manual_tags(items["RJ01234567 夜の作品.mp3"].id, [rpg.id])
    tags.set_manual_tags(items["Some Clip.mp4"].id, [short.id])

    by_parent = context.library.list_items("all", tag_ids=[rpg.id])
    assert {item.name for item in by_parent} == {"Portal 2", "RJ01234567 夜の作品.mp3"}
    only_direct = context.library.list_items("all", tag_ids=[action.id])
    assert {item.name for item in only_direct} == {"Portal 2"}
    all_match = context.library.list_items("all", tag_ids=[rpg.id, short.id], tag_match="all")
    assert {item.name for item in all_match} == {"Portal 2"}
    any_match = context.library.list_items("all", tag_ids=[rpg.id, short.id], tag_match="any")
    assert len(any_match) == 3

    # Aliases are searchable through FTS as well.
    found = context.library.list_items("all", "角色扮演")
    assert {item.name for item in found} == {"RJ01234567 夜の作品.mp3"}

    # Merging moves children and aliases, rejects self-merge, and keeps search in sync.
    with pytest.raises(TagError) as excinfo:
        tags.merge_tags(rpg.id, rpg.id)
    assert excinfo.value.code == "tag.error.same_merge"
    target = tags.create_tag("角色扮演游戏", "play")
    tags.merge_tags(rpg.id, target.id)
    assert all(tag.id != rpg.id for tag in tags.list_tags())
    assert tags.get_tag(action.id).parent_id == target.id
    assert tags.get_tag(souls.id).parent_id == action.id
    assert "角色扮演" in tags.get_tag(target.id).aliases
    # The merged item link keeps the alias searchable on the target tag.
    assert {item.name for item in context.library.list_items("all", "角色扮演")} == {
        "RJ01234567 夜の作品.mp3"
    }

    # Deleting a parent detaches children instead of deleting tags/links.
    tags.delete_tag(target.id)
    assert tags.get_tag(action.id).parent_id is None
    assert tags.get_tag(souls.id).parent_id == action.id


def test_library_filter_state_and_saved_filters_round_trip(tmp_path: Path) -> None:
    context, _home = _context(tmp_path)
    raw = {
        "category": "games",
        "tags": [3, 3, -1, "x", True],
        "tag_match": "invalid",
        "favorites_only": 1,
        "rating_min": 9,
        "year_from": 2030,
        "year_to": 2020,
        "creator": "  Valve   Studio  ",
        "artists": "x" * 300,
        "voice_actors": None,
        "availability": "bogus",
        "sort": "bogus",
        "unknown": "ignored",
    }
    state = LibraryFilterState.from_dict(raw)
    assert state.category == "games"
    assert state.tags == (3,)
    assert state.tag_match == "any"
    assert state.favorites_only is False
    assert state.rating_min == 0
    # Years are repaired/ordered and strings are trimmed and capped.
    assert (state.year_from, state.year_to) == (2020, 2030)
    assert state.creator == "Valve Studio"
    assert len(state.artists) == 100
    assert state.voice_actors == ""
    assert state.availability == "all"
    assert state.sort == "default"
    assert LibraryFilterState.from_dict(state.to_dict()) == state
    assert LibraryFilterState.from_dict("garbage") == LibraryFilterState()
    # Malformed JSON may hold unhashable values for enum-like fields; the
    # tolerant loader must fall back instead of raising TypeError.
    for malformed in ({"tag_match": []}, {"tag_match": {}}, {"tag_match": ["all"]}):
        assert LibraryFilterState.from_dict(malformed).tag_match == "any"
    assert state.advanced_active is True

    service = SavedFilterService(context.database)
    saved = service.save_filter("  我的 筛选  ", state)
    assert saved.name == "我的 筛选"
    assert saved.state == state
    assert service.list_filters() == [saved]
    with pytest.raises(FilterError) as excinfo:
        service.save_filter("我的  筛选", LibraryFilterState())
    assert excinfo.value.code == "filter.error.duplicate"
    with pytest.raises(FilterError) as excinfo:
        service.save_filter("   ", LibraryFilterState())
    assert excinfo.value.code == "filter.error.name_empty"
    updated = service.save_filter(
        "新名称", LibraryFilterState(sort="rating_desc"), filter_id=saved.id
    )
    assert updated.name == "新名称" and updated.state.sort == "rating_desc"
    assert service.get_filter(saved.id).state.sort == "rating_desc"
    assert service.delete_filter(saved.id) is True
    assert service.delete_filter(saved.id) is False
    assert service.list_filters() == []
    with pytest.raises(FilterError):
        service.get_filter(saved.id)
