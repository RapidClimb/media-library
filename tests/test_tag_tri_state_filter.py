"""N-06 tag tri-state filter: include, exclude and any/all combinations."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState, SavedFilterService
from media_library.ui.main_window import MainWindow
from media_library.ui.tag_picker_dialog import TagFilterDialog


def _write(path: Path, data: bytes = b"x" * 12) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context(tmp_path: Path):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha" / "a.txt")
    _write(home / "游戏" / "Beta" / "b.txt")
    _write(home / "游戏" / "Gamma" / "g.txt")
    _write(home / "视频" / "Clip.mp4")
    context = bootstrap(home, console_log=False, online_metadata=False)
    context.library.scan(["games", "videos"])
    return context


def _ids(context) -> dict[str, int]:
    return {item.name: item.id for item in context.library.list_items(None)}


def _tagged_context(context):
    items = _ids(context)
    root = context.tags.create_tag("RPG", "play")
    child = context.tags.create_tag("动作", "play", parent_id=root.id)
    spoiler = context.tags.create_tag("剧透", "highlights")
    context.tags.set_manual_tags(items["Alpha"], [child.id])
    context.tags.set_manual_tags(items["Beta"], [spoiler.id])
    context.tags.set_manual_tags(items["Gamma"], [root.id])
    return items, root, child, spoiler


def test_filter_state_excluded_tags_roundtrip_and_legacy_payload() -> None:
    state = LibraryFilterState(tags=(1, 2), excluded_tags=(3,))
    payload = state.to_dict()
    assert payload["excluded_tags"] == [3]
    assert LibraryFilterState.from_dict(payload) == state
    assert LibraryFilterState(excluded_tags=(3,)).active is True

    legacy = {"category": "games", "tags": [1], "tag_match": "all"}
    restored = LibraryFilterState.from_dict(legacy)
    assert restored.tags == (1,)
    assert restored.excluded_tags == ()

    cleaned = LibraryFilterState.from_dict(
        {"tags": [1, 2, 2, -1, True], "excluded_tags": [2, 3, 3, 0, "x"]}
    )
    assert cleaned.tags == (1,)
    assert cleaned.excluded_tags == (2, 3)


def test_saved_filter_and_smart_collection_preserve_excluded_tags(tmp_path: Path) -> None:
    context = _context(tmp_path)
    _, _, _, spoiler = _tagged_context(context)
    service = SavedFilterService(context.database)
    state = LibraryFilterState(tags=(), excluded_tags=(spoiler.id,), tag_match="all")
    saved = service.save_filter("不含剧透", state)
    assert saved.state.excluded_tags == (spoiler.id,)
    assert service.list_filters()[0].state.excluded_tags == (spoiler.id,)
    smart = service.save_smart_collection("避免剧透", state, query="")
    assert smart.state.excluded_tags == (spoiler.id,)
    assert service.list_smart_collections()[0].state.excluded_tags == (spoiler.id,)
    assert service.smart_collection_warnings(smart.id) == ()

    # Legacy JSON without excluded_tags still loads and produces no warning.
    with context.database.connection() as connection:
        legacy_payload = json.dumps({"category": "all", "tags": []})
        cursor = connection.execute(
            "INSERT INTO saved_filters (name, name_key, payload_json, created_at, updated_at, "
            "is_smart, sort_order, icon) VALUES ('旧标签', '旧标签', ?, "
            "'2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00', 1, 0, '')",
            (legacy_payload,),
        )
        legacy_id = int(cursor.lastrowid or 0)
        cursor = connection.execute(
            "INSERT INTO saved_filters (name, name_key, payload_json, created_at, updated_at, "
            "is_smart, sort_order, icon) VALUES ('坏排除', '坏排除', ?, "
            "'2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00', 1, 0, '')",
            ('{"excluded_tags": ["bad"]}',),
        )
        invalid_id = int(cursor.lastrowid or 0)
        connection.commit()
    assert service.get_filter(legacy_id).state.excluded_tags == ()
    assert service.smart_collection_warnings(legacy_id) == ()
    assert "invalid_condition" in service.smart_collection_warnings(invalid_id)

    context.tags.delete_tag(spoiler.id)
    assert "missing_tag" in service.smart_collection_warnings(smart.id)


def test_library_and_bookmarks_exclude_tags_with_not_exists(tmp_path: Path) -> None:
    context = _context(tmp_path)
    items, root, child, spoiler = _tagged_context(context)
    library = context.library

    def names(**kwargs) -> list[str]:
        return sorted(item.name for item in library.list_items(None, **kwargs))

    assert names(excluded_tag_ids=(root.id,)) == ["Beta", "Clip.mp4"]
    assert names(tag_ids=(root.id,), excluded_tag_ids=(root.id,)) == []
    assert names(tag_ids=(root.id,), tag_match="all", excluded_tag_ids=(spoiler.id,)) == [
        "Alpha",
        "Gamma",
    ]
    assert names(tag_ids=(root.id,), tag_match="any", excluded_tag_ids=(child.id,)) == ["Gamma"]
    assert names(tag_ids=(spoiler.id,), tag_match="any", excluded_tag_ids=(root.id,)) == ["Beta"]
    assert names(tag_ids=(root.id, spoiler.id), tag_match="all", excluded_tag_ids=(root.id,)) == []
    # count_items and query_items_page use the same exclusion semantics.
    assert library.count_items(None, tag_ids=(root.id,), excluded_tag_ids=(spoiler.id,)) == 2
    page = library.query_items_page(
        None, tag_ids=(root.id,), tag_match="any", excluded_tag_ids=(child.id,)
    )
    assert page.total == 1
    assert [item.name for item in page.items] == ["Gamma"]

    first = context.bookmarks.create_bookmark(
        url="https://example.com/one", title="One", description=""
    )
    second = context.bookmarks.create_bookmark(
        url="https://example.com/two", title="Two", description=""
    )
    context.tags.set_bookmark_tags(first.id, [child.id])
    assert [b.id for b in context.bookmarks.list_bookmarks(excluded_tag_ids=(root.id,))] == [
        second.id
    ]
    assert context.bookmarks.list_bookmarks(tag_ids=(root.id,), excluded_tag_ids=(root.id,)) == []


def test_tag_filter_dialog_tri_state_keyboard_and_multiselect(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    context.tags.create_tag("A", "highlights")
    context.tags.create_tag("B", "highlights")
    context.tags.create_tag("C", "highlights")
    ordered = [tag.id for tag in context.tags.list_tags()]
    dialog = TagFilterDialog(context)
    try:
        first = ordered[0]
        checkbox = dialog._checks[first]
        assert checkbox.checkState() == Qt.CheckState.Unchecked
        dialog._cycle_tag(first)
        assert checkbox.checkState() == Qt.CheckState.Checked
        QTest.keyClick(checkbox, Qt.Key.Key_Space)
        assert checkbox.checkState() == Qt.CheckState.PartiallyChecked
        assert "排除" in checkbox.text()
        dialog._cycle_tag(first)
        assert checkbox.checkState() == Qt.CheckState.Unchecked
        assert "排除" not in checkbox.text()

        dialog.show()
        qapp.processEvents()
        QTest.mouseClick(checkbox, Qt.MouseButton.LeftButton)
        assert checkbox.checkState() == Qt.CheckState.Checked
        assert "包含" in checkbox.text()
        dialog._clear_checks()
        dialog._cycle_tag(ordered[0])
        dialog._cycle_tag(ordered[2], shift=True)
        assert [dialog._checks[tag_id].checkState() for tag_id in ordered] == [
            Qt.CheckState.Checked,
            Qt.CheckState.Checked,
            Qt.CheckState.Checked,
        ]
        dialog._cycle_tag(ordered[1], ctrl=True)
        assert dialog._checks[ordered[1]].checkState() == Qt.CheckState.PartiallyChecked
        dialog._apply()
        assert dialog.selected_tag_ids == (ordered[0], ordered[2])
        assert dialog.excluded_tag_ids == (ordered[1],)
        dialog._clear_checks()
        dialog._apply()
        assert dialog.selected_tag_ids == ()
        assert dialog.excluded_tag_ids == ()
    finally:
        dialog.close()


def test_main_window_excluded_tags_chips_persistence_and_smart_collection(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    context = _context(tmp_path)
    items, root, child, spoiler = _tagged_context(context)
    window = MainWindow(context)
    window.resize(1120, 680)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:

        def fake_exec(dialog) -> int:
            dialog._checks[spoiler.id].setCheckState(Qt.CheckState.PartiallyChecked)
            dialog._apply()
            return dialog.result()

        monkeypatch.setattr(TagFilterDialog, "exec", fake_exec)
        window._tag_filter_button.click()
        qapp.processEvents()
        assert window._excluded_tag_ids == [spoiler.id]
        assert sorted(item.name for item in window._model.items()) == [
            "Alpha",
            "Clip.mp4",
            "Gamma",
        ]
        assert window._tag_filter_button.text() == "筛选（1）▾"
        assert "排除" in window._tag_filter_button.toolTip()
        chips = [button.text() for _key, button in window._filter_chips_bar._chips]
        assert any("排除" in text and "剧透" in text for text in chips)
        assert window._settings.view_state.excluded_tags == (spoiler.id,)

        # Removing the excluded chip restores all four entries.
        key = next(
            chip_key
            for chip_key, _button in window._filter_chips_bar._chips
            if chip_key.startswith("tag_exclude:")
        )
        window._remove_filter_chip(key)
        qapp.processEvents()
        assert window._excluded_tag_ids == []
        assert len(window._model.items()) == 4

        # Persisted view state restores the exclusion on the next window.
        window._excluded_tag_ids = [spoiler.id]
        window._after_tag_change()
        qapp.processEvents()
        restored = MainWindow(context)
        restored.resize(1120, 680)
        restored.show()
        qapp.processEvents()
        try:
            assert wait_for_scan(restored) is True
            assert restored._excluded_tag_ids == [spoiler.id]
            assert "Beta" not in [item.name for item in restored._model.items()]
        finally:
            restored.close()

        # Smart collection uses the same excluded_tags condition and count.
        service = SavedFilterService(context.database)
        smart = service.save_smart_collection(
            "不含剧透", LibraryFilterState(excluded_tags=(spoiler.id,)), query=""
        )
        window._reload_saved_filters()
        window._refresh_smart_collection_counts()
        qapp.processEvents()
        assert window._smart_counts[smart.id] == 3
        assert window._smart_warnings[smart.id] == ()
        window._smart_nav_buttons[smart.id].click()
        qapp.processEvents()
        assert sorted(item.name for item in window._model.items()) == [
            "Alpha",
            "Clip.mp4",
            "Gamma",
        ]
        assert window._excluded_tag_ids == [spoiler.id]

        # Saved legacy filter replay keeps include + exclude conditions.
        saved = service.save_filter(
            "根标签但排除动作", LibraryFilterState(tags=(root.id,), excluded_tags=(child.id,))
        )
        window._apply_filter_state(saved.state)
        qapp.processEvents()
        assert sorted(item.name for item in window._model.items()) == ["Gamma"]
    finally:
        window.close()
