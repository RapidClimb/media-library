"""Offscreen UI tests for N-05 smart collections pinned to the sidebar."""

from __future__ import annotations

from pathlib import Path

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState, SavedFilterService
from media_library.ui.main_window import MainWindow


def _write(path: Path, data: bytes = b"x" * 12) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha" / "a.txt")
    _write(home / "游戏" / "Beta" / "b.txt")
    _write(home / "视频" / "Clip.mp4")
    context = bootstrap(home, console_log=False, online_metadata=False)
    context.library.scan(["games", "videos"])
    return context


def _window(qapp, context, wait_for_scan) -> MainWindow:
    window = MainWindow(context)
    window.resize(1120, 680)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    return window


def _ids(context) -> dict[str, int]:
    return {item.name: item.id for item in context.library.list_items(None)}


def test_smart_collection_pinned_to_sidebar_applies_and_counts(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    saved = service.save_smart_collection(
        "高分游戏",
        LibraryFilterState(category="games", favorites_only=False),
        query="Alpha",
    )
    window = _window(qapp, context, wait_for_scan)
    try:
        buttons = window._smart_nav_buttons
        assert saved.id in buttons
        button = buttons[saved.id]
        assert "高分游戏" in button.text()
        assert "1" in button.text()
        assert window._smart_counts[saved.id] == 1
        assert window._smart_warnings[saved.id] == ()

        button.click()
        qapp.processEvents()
        assert window._active_smart_collection_id == saved.id
        assert window._current_category == "games"
        assert window._search_input.text() == "Alpha"
        assert window._page_title.text() == "高分游戏"
        assert window._model.rowCount() == 1
        assert window._model.item(0).name == "Alpha"
        assert button.isChecked()

        window._nav_buttons["all"].click()
        qapp.processEvents()
        assert window._active_smart_collection_id is None
        assert window._page_title.text() != "高分游戏"
        # Leaving the collection keeps the applied filters/search as plain view state.
        window._search_input.setText("")
        window._on_search_submitted()
        qapp.processEvents()
        assert window._model.rowCount() == 3
    finally:
        window.close()


def test_save_update_rename_delete_smart_collection_from_ui(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context = _context(tmp_path)
    window = _window(qapp, context, wait_for_scan)
    try:
        window._on_category_clicked("videos")
        window._search_input.setText("Clip")
        saved = window._save_current_smart_collection("视频合集")
        assert saved is not None
        assert saved.is_smart is True
        assert saved.query == "Clip"
        assert saved.state.category == "videos"
        saved_names = [item.name for item in window._filter_service.list_smart_collections()]
        assert saved_names == ["视频合集"]
        assert window._saved_filters == []
        assert saved.id in window._smart_nav_buttons
        assert window._smart_counts[saved.id] == 1

        window._search_input.setText("Nothing")
        updated = window._update_smart_collection_from_current(saved.id)
        assert updated is not None and updated.query == "Nothing"
        assert window._smart_counts[saved.id] == 0

        renamed = window._rename_smart_collection(saved.id, "新视频合集")
        assert renamed is not None and renamed.name == "新视频合集"
        assert "新视频合集" in window._smart_nav_buttons[saved.id].text()

        assert window._delete_smart_collection(saved.id) is True
        assert window._filter_service.list_smart_collections() == []
        assert window._smart_nav_buttons == {}
        assert window._active_smart_collection_id is None
    finally:
        window.close()


def test_smart_collection_count_tracks_tag_and_rating_changes(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context = _context(tmp_path)
    tag = context.tags.create_tag("待玩", "items")
    service = SavedFilterService(context.database)
    tagged = service.save_smart_collection("标签合集", LibraryFilterState(tags=(tag.id,)))
    rated = service.save_smart_collection("高分", LibraryFilterState(rating_min=4))
    window = _window(qapp, context, wait_for_scan)
    try:
        assert window._smart_counts[tagged.id] == 0
        assert window._smart_counts[rated.id] == 0
        item_id = _ids(context)["Alpha"]
        context.tags.set_manual_tags(item_id, [tag.id])
        context.library.set_rating(item_id, 5)
        window._refresh_smart_collection_counts()
        qapp.processEvents()
        assert window._smart_counts[tagged.id] == 1
        assert window._smart_counts[rated.id] == 1
        assert str(window._smart_counts[tagged.id]) in window._smart_nav_buttons[tagged.id].text()

        # Removing the tag makes the saved condition stale: the collection degrades
        # safely and surfaces a warning instead of failing.
        context.tags.delete_tag(tag.id)
        window._refresh_smart_collection_counts()
        qapp.processEvents()
        assert "missing_tag" in window._smart_warnings[tagged.id]
        # The deleted tag condition is dropped (degraded), so the collection falls
        # back to its remaining conditions (all categories) and warns the user.
        assert window._smart_counts[tagged.id] == 3
        assert "失效" in window._smart_nav_buttons[tagged.id].toolTip()
        window._click_smart_collection(tagged.id)
        qapp.processEvents()
        assert "失效" in window._results_label.text()
    finally:
        window.close()


def test_corrupt_smart_payload_degrades_safely_in_ui(qapp, tmp_path: Path, wait_for_scan) -> None:
    context = _context(tmp_path)
    with context.database.connection() as connection:
        cursor = connection.execute(
            "INSERT INTO saved_filters (name, name_key, payload_json, created_at, updated_at, "
            "is_smart, sort_order, icon) VALUES ('损坏合集', '损坏合集', '{not json', "
            "'2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00', 1, 0, '')"
        )
        corrupt_id = int(cursor.lastrowid or 0)
        connection.commit()
    window = _window(qapp, context, wait_for_scan)
    try:
        assert corrupt_id in window._smart_nav_buttons
        assert "corrupt" in window._smart_warnings[corrupt_id]
        assert "失效" in window._smart_nav_buttons[corrupt_id].toolTip()
        window._click_smart_collection(corrupt_id)
        qapp.processEvents()
        assert window._active_smart_collection_id == corrupt_id
        assert window._model.rowCount() == 3
    finally:
        window.close()


def test_legacy_saved_filters_are_not_pinned_as_smart_collections(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context = _context(tmp_path)
    service = SavedFilterService(context.database)
    legacy = service.save_filter("旧方案", LibraryFilterState(favorites_only=True))
    smart = service.save_smart_collection("新合集", LibraryFilterState(category="games"))
    window = _window(qapp, context, wait_for_scan)
    try:
        assert [item.id for item in window._saved_filters] == [legacy.id]
        assert list(window._smart_nav_buttons) == [smart.id]
        assert smart.id not in {item.id for item in window._saved_filters}
    finally:
        window.close()
