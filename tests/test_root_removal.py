"""P1-1: taking a library folder out of the library is recoverable."""

from __future__ import annotations

from pathlib import Path

from media_library.app import bootstrap
from media_library.reader import ReadingPositions, text_locator


def _write(path: Path, data: bytes = b"x" * 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_removed_root_hides_items_and_restores_related_data_on_readd(
    tmp_path: Path, resolver_class
) -> None:
    drive = tmp_path / "drive"
    home = drive / "home"
    resolver = resolver_class({"VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    library = context.library
    database = context.database
    default_roots = library.list_roots("games")
    assert len(default_roots) == 1
    root = default_roots[0]
    assert root.resolved_root is not None
    games_dir = root.resolved_root
    _write(games_dir / "Game A" / "Game.exe", b"MZ" + b"x" * 8)
    _write(games_dir / "Game A" / "story.txt", b"hello")
    _write(games_dir / "Game B" / "Game.exe", b"MZ" + b"y" * 8)
    library.scan()
    items = {item.name: item for item in library.list_items("games")}
    assert set(items) == {"Game A", "Game B"}
    item_a = items["Game A"]
    item_b = items["Game B"]

    # Attach every kind of user data that used to be deleted by remove_root.
    library.set_rating(item_a.id, 5)
    library.set_favorite(item_a.id, True)
    context.metadata.set_manual_fields(item_a.id, {"title": "自定义标题"})
    tag = context.tags.create_tag("收藏标签", "items")
    context.tags.set_manual_tags(item_a.id, [tag.id])
    collection = context.collections.create_collection("精选合集", cover_item_id=item_a.id)
    assert context.collections.add_items(collection.id, [item_a.id, item_b.id]) == 2
    context.history.record_session(
        item_a.id, "2026-12-20T10:00:00+00:00", "2026-12-20T10:30:00+00:00", 1800.0
    )
    context.playback_positions.save(item_a.id, "Game.exe", 600.0, 3600.0)
    context.playback_completion.mark_completed(item_a.id)
    context.games.record_session(
        item_a.id,
        "2026-12-20T11:00:00+00:00",
        "2026-12-20T11:15:00+00:00",
        900.0,
        "Game.exe",
        0,
    )
    reading = ReadingPositions(database)
    book_path = games_dir / "Game A" / "story.txt"
    reading.save_for_item(item_a.id, "story.txt", book_path, text_locator(0, 5), 40.0)

    assert library.remove_root(root.id) is True
    assert library.remove_root(root.id) is False

    # Hidden everywhere while the folder is out of the library.
    assert library.list_roots("games") == []
    removed = library.list_roots("games", include_removed=True)
    assert [entry.id for entry in removed] == [root.id]
    assert library.list_items("all") == []
    assert library.list_items("games") == []
    assert library.get_items_by_ids([item_a.id, item_b.id]) == {}
    assert library.counts_by_category()["games"] == 0
    assert library.counts_by_category()["all"] == 0
    assert library.catalog_stats().total == 0

    # Scanning does not revive an inactive root.
    report = library.scan()
    assert root.id not in [result.root_id for result in report.roots]
    assert report.indexed_count == 0
    assert library.list_items("all") == []

    # Collections and history rows are kept but hidden from active views.
    summary = context.collections.get_collection(collection.id)
    assert summary.item_count == 0
    assert context.collections.list_members(collection.id) == []
    assert context.collections.get_collection_stats(collection.id).member_count == 0
    assert context.playback_positions.resumable(roots={}) == []
    assert reading.list_recent(limit=None) == []
    assert (games_dir / "Game A" / "Game.exe").is_file()

    # Raw rows are still present (nothing cascaded away).
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM collection_items").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM playback_sessions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM game_sessions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM reading_positions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM item_tags").fetchone()[0] == 1

    # Adding the same folder again reactivates the same root and all data.
    restored = library.add_root("games", games_dir)
    assert restored.id == root.id
    assert restored.is_default is True
    assert restored.online is True
    assert [entry.id for entry in library.list_roots("games")] == [root.id]
    assert library.list_items("games")
    items_after = {item.name: item for item in library.list_items("games")}
    assert set(items_after) == {"Game A", "Game B"}
    restored_a = items_after["Game A"]
    assert restored_a.id == item_a.id
    assert restored_a.rating == 5
    assert restored_a.is_favorite is True
    assert restored_a.effective_title == "自定义标题"
    assert library.counts_by_category()["games"] == 2
    assert library.catalog_stats().total == 2
    assert [entry.name for entry in context.tags.tags_for_item(item_a.id)] == ["收藏标签"]
    assert [record.id for record in context.collections.list_collections_for_item(item_a.id)] == [
        collection.id
    ]
    assert context.collections.get_collection(collection.id).item_count == 2
    assert {member.item_id for member in context.collections.list_members(collection.id)} == {
        item_a.id,
        item_b.id,
    }
    assert context.collections.get_collection_stats(collection.id).member_count == 2
    assert context.history.stats(item_a.id).session_count == 1
    assert context.history.stats(item_a.id).total_seconds == 1800.0
    assert context.playback_positions.get(item_a.id) is not None
    assert context.playback_completion.is_completed(item_a.id) is True
    assert context.games.stats(item_a.id).session_count == 1
    assert [
        entry.item_id for entry in context.playback_positions.resumable(include_completed=True)
    ] == [item_a.id]
    recent = reading.list_recent(limit=None)
    assert [entry.item_id for entry in recent] == [item_a.id]
    assert recent[0].title is not None

    # Scanning after restore keeps the same identity and associated data.
    library.scan()
    again = {item.name: item for item in library.list_items("games")}["Game A"]
    assert again.id == item_a.id
    assert again.rating == 5
    assert again.effective_title == "自定义标题"
    assert [entry.name for entry in context.tags.tags_for_item(item_a.id)] == ["收藏标签"]
    assert context.collections.get_collection(collection.id).item_count == 2


def test_removed_root_can_be_restored_independently_per_category(
    tmp_path: Path, resolver_class
) -> None:
    drive = tmp_path / "drive"
    home = drive / "home"
    resolver = resolver_class({"VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    library = context.library
    games_root = library.list_roots("games")[0]
    voice_root = library.list_roots("voice")[0]
    assert games_root.resolved_root is not None
    assert voice_root.resolved_root is not None
    games_dir = games_root.resolved_root
    voice_dir = voice_root.resolved_root
    _write(games_dir / "Game A" / "Game.exe")
    _write(voice_dir / "Track A" / "track.mp3")
    library.scan()
    with context.database.connection() as connection:
        connection.execute("UPDATE library_items SET favorite = 1")
        connection.commit()

    assert library.remove_root(games_root.id) is True
    assert [root.id for root in library.list_roots("games")] == []
    assert [root.id for root in library.list_roots("voice")] == [voice_root.id]
    assert [item.name for item in library.list_items("all")] == ["Track A"]

    # A different folder in the same category gets a fresh root; the removed
    # identity stays reserved until its own folder is added again.
    other_dir = drive / "other_games"
    other_dir.mkdir()
    fresh = library.add_root("games", other_dir)
    assert fresh.id != games_root.id
    restored = library.add_root("games", games_dir)
    assert restored.id == games_root.id
    restored_items = {item.name for item in library.list_items("games")}
    assert restored_items == {"Game A"}
    assert library.list_items("games")[0].is_favorite is True
    # Only active roots appear in the catalog count.
    assert library.counts_by_category()["games"] == 1
