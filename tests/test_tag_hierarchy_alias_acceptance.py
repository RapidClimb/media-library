"""N-08 acceptance: tag hierarchy, aliases, smart collections and import/export."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState, SavedFilterService
from media_library.ui.main_window import MainWindow
from media_library.ui.tag_manager_dialog import TagEditorDialog, TagManagerDialog
from media_library.ui.tag_picker_dialog import TagAssignmentDialog, TagFilterDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _world(tmp_path: Path, name: str = "home"):
    home = tmp_path / name
    _write(home / "游戏" / "Quest One" / "Quest One.exe", b"quest")
    _write(home / "游戏" / "Task Two" / "Task Two.exe", b"task")
    _write(home / "游戏" / "Other Three" / "Other Three.exe", b"other")
    _write(home / "视频" / "Clip.mp4", b"clip")
    context = bootstrap(home, console_log=False, online_metadata=False)
    context.library.scan(["games", "videos"])
    items = {item.name: item for item in context.library.list_items("all")}
    return context, home, items


def _tags(context):
    tags = context.tags
    root = tags.create_tag("Aether", "play")
    root = tags.save_tag(
        root.id,
        name="Aether",
        kind="play",
        color=root.color,
        aliases=["Elder Rune", "星灯"],
    )
    child = tags.create_tag("Aether Child", "play", parent_id=root.id)
    child = tags.save_tag(
        child.id,
        name="Aether Child",
        kind="play",
        color=child.color,
        parent_id=root.id,
        aliases=["ChildAlias"],
    )
    grandchild = tags.create_tag("Aether Leaf", "play", parent_id=child.id)
    other = tags.create_tag("Short", "situations")
    return root, child, grandchild, other


def test_tag_hierarchy_alias_acceptance_service_filters_and_search(tmp_path: Path) -> None:
    context, _home, items = _world(tmp_path)
    root, child, grandchild, other = _tags(context)
    tags = context.tags
    library = context.library
    tags.set_manual_tags(items["Quest One"].id, [root.id, child.id])
    tags.set_manual_tags(items["Task Two"].id, [child.id])
    tags.set_manual_tags(items["Other Three"].id, [grandchild.id, other.id])

    # Subtree filtering for include / exclude, counts and pages.
    assert {item.name for item in library.list_items("all", tag_ids=[root.id])} == {
        "Quest One",
        "Task Two",
        "Other Three",
    }
    assert {item.name for item in library.list_items("all", tag_ids=[child.id])} == {
        "Quest One",
        "Task Two",
        "Other Three",
    }
    assert {item.name for item in library.list_items("all", tag_ids=[grandchild.id])} == {
        "Other Three"
    }
    assert {item.name for item in library.list_items("all", excluded_tag_ids=[root.id])} == {
        "Clip.mp4"
    }
    assert {
        item.name
        for item in library.list_items("all", tag_ids=[child.id], excluded_tag_ids=[other.id])
    } == {"Quest One", "Task Two"}
    assert {
        item.name
        for item in library.list_items("all", tag_ids=[child.id, other.id], tag_match="any")
    } == {"Quest One", "Task Two", "Other Three"}
    assert {
        item.name
        for item in library.list_items("all", tag_ids=[child.id, other.id], tag_match="all")
    } == {"Other Three"}
    assert library.count_items("all", tag_ids=[root.id]) == 3
    page = library.query_items_page("all", tag_ids=[child.id], excluded_tag_ids=[other.id])
    assert page.total == 2
    assert {item.name for item in page.items} == {"Quest One", "Task Two"}

    # Alias search hits only the items / bookmarks linked to the owning tag.
    assert {item.name for item in library.list_items("all", "Elder Rune")} == {"Quest One"}
    assert {item.name for item in library.list_items("all", "ChildAlias")} == {
        "Quest One",
        "Task Two",
    }
    bookmark = context.bookmarks.create_bookmark(
        url="https://example.com/aether", title="Aether Bookmark", description=""
    )
    tags.set_bookmark_tags(bookmark.id, [root.id, child.id])
    assert [entry.id for entry in context.bookmarks.list_bookmarks("ChildAlias")] == [bookmark.id]
    assert {tag.name for tag in tags.tags_for_bookmark(bookmark.id)} == {
        "Aether",
        "Aether Child",
    }

    # Saved filters and smart collections keep tag references through rename.
    service = SavedFilterService(context.database)
    preset = service.save_filter(
        "Aether preset",
        LibraryFilterState(tags=(root.id,), excluded_tags=(other.id,)),
    )
    smart = service.save_smart_collection(
        "Aether smart",
        LibraryFilterState(tags=(root.id,), excluded_tags=(other.id,)),
        query="",
    )
    assert service.get_filter(preset.id).state.tags == (root.id,)
    assert service.smart_collection_warnings(smart.id) == ()

    renamed = tags.save_tag(
        root.id,
        name="Aether Prime",
        kind="play",
        color=root.color,
        aliases=["Elder Rune", "星灯"],
    )
    assert renamed.name == "Aether Prime" and renamed.aliases == ("Elder Rune", "星灯")
    assert {item.name for item in library.list_items("all", "Elder Rune")} == {"Quest One"}
    assert {item.name for item in library.list_items("all", "Aether Prime")} == {"Quest One"}
    assert service.get_filter(preset.id).state.tags == (root.id,)
    assert service.smart_collection_warnings(smart.id) == ()
    renamed_state = service.get_filter(preset.id).state
    assert {
        item.name
        for item in library.list_items(
            "all",
            tag_ids=list(renamed_state.tags),
            excluded_tag_ids=list(renamed_state.excluded_tags),
        )
    } == {"Quest One", "Task Two"}

    # Merging rewrites saved filters / smart collections and moves aliases, children and links.
    target = tags.create_tag("Aether Core", "play")
    dedupe_preset = service.save_filter(
        "Aether dedupe",
        LibraryFilterState(tags=(root.id, target.id), excluded_tags=(other.id,)),
    )
    result = tags.merge_tags(root.id, target.id)
    assert result.moved_manual == 1
    assert result.moved_bookmark_links == 1
    assert tags.get_tag(child.id).parent_id == target.id
    assert tags.get_tag(grandchild.id).parent_id == child.id
    assert tags.get_tag(target.id).aliases == ("Elder Rune", "星灯")
    assert {item.name for item in library.list_items("all", "Elder Rune")} == {"Quest One"}
    assert {item.name for item in library.list_items("all", "Aether Prime")} == set()
    assert {item.name for item in library.list_items("all", tag_ids=[target.id])} == {
        "Quest One",
        "Task Two",
        "Other Three",
    }
    assert [entry.id for entry in context.bookmarks.list_bookmarks("Elder Rune")] == [bookmark.id]
    merged_preset = service.get_filter(preset.id)
    merged_smart = service.get_filter(smart.id)
    assert merged_preset.state.tags == (target.id,)
    assert merged_preset.state.excluded_tags == (other.id,)
    assert merged_smart.state.tags == (target.id,)
    assert service.smart_collection_warnings(smart.id) == ()
    deduped = service.get_filter(dedupe_preset.id)
    assert deduped.state.tags == (target.id,)
    assert deduped.state.excluded_tags == (other.id,)

    # Metadata JSON export keeps hierarchy / aliases / links, and import leaves them intact.
    exported = context.backup_service.export_metadata()
    payload = json.loads(exported.read_text(encoding="utf-8"))
    tables = payload["tables"]
    assert {row["name"] for row in tables["tags"]} >= {
        "Aether Core",
        "Aether Child",
        "Aether Leaf",
    }
    tag_rows = {row["name"]: row for row in tables["tags"]}
    assert tag_rows["Aether Child"]["parent_id"] == tag_rows["Aether Core"]["id"]
    assert tag_rows["Aether Leaf"]["parent_id"] == tag_rows["Aether Child"]["id"]
    assert {row["alias"] for row in tables["tag_aliases"]} >= {"Elder Rune", "星灯", "ChildAlias"}
    assert any(row["tag_id"] == tag_rows["Aether Core"]["id"] for row in tables["item_tags"])
    assert any(row["tag_id"] == tag_rows["Aether Child"]["id"] for row in tables["bookmark_tags"])
    preview = context.backup_service.preview_metadata_import(exported)
    assert preview.matched_items >= 1
    context.backup_service.import_metadata(exported)
    assert tags.get_tag(child.id).parent_id == target.id
    assert "Elder Rune" in tags.get_tag(target.id).aliases

    # Full backup restores the same tag hierarchy, aliases and links in a fresh home.
    package = context.backup_service.backup_full()
    restored_context = bootstrap(tmp_path / "restored-home", console_log=False)
    restored_context.backup_service.restore_full_backup(package)
    restored_tags = {tag.name: tag for tag in restored_context.tags.list_tags()}
    assert restored_tags["Aether Child"].parent_id == restored_tags["Aether Core"].id
    assert restored_tags["Aether Leaf"].parent_id == restored_tags["Aether Child"].id
    assert restored_tags["Aether Core"].aliases == ("Elder Rune", "星灯")
    assert {item.name for item in restored_context.library.list_items("all", "Elder Rune")} == {
        "Quest One"
    }
    restored_bookmark = restored_context.bookmarks.list_bookmarks("Elder Rune")
    assert [entry.title for entry in restored_bookmark] == ["Aether Bookmark"]

    # Deleting the parent only detaches children; stale smart collection reports a warning.
    tags.delete_tag(target.id)
    assert tags.get_tag(child.id).parent_id is None
    assert tags.get_tag(grandchild.id).parent_id == child.id
    assert tags.get_tag(child.id).name == "Aether Child"
    assert "missing_tag" in service.smart_collection_warnings(smart.id)


def test_tag_hierarchy_alias_ui_prompts_and_accessibility_three_languages(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    context, _home, items = _world(tmp_path)
    root, child, _grandchild, _other = _tags(context)
    meta = context.tags.create_tag("Meta Tag", "characters")
    meta = context.tags.save_tag(
        meta.id,
        name="Meta Tag",
        kind="characters",
        color=meta.color,
        aliases=["MetaAlias"],
    )
    quest = items["Quest One"]
    clip = items["Clip.mp4"]
    context.tags.set_manual_tags(quest.id, [root.id, child.id])
    context.tags.set_metadata_tags(clip.id, [meta.id])

    # Search by alias returns the item while the detail panel shows original tag names.
    assert [item.id for item in context.library.list_items("all", "Elder Rune")] == [quest.id]
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        row = next(
            index for index, item in enumerate(window._model.items()) if item.name == "Quest One"
        )
        window._list_view.setCurrentIndex(window._model.index(row, 0))
        qapp.processEvents()
        detail_tags = window._detail_values["tags"].text()
        assert "Aether" in detail_tags and "Aether Child" in detail_tags
        assert "Elder Rune" not in detail_tags and "ChildAlias" not in detail_tags
    finally:
        window._game_timer.stop()
        window.close()
        window.deleteLater()
        qapp.processEvents()

    for language in ("zh_CN", "en", "ja"):
        context.translator.set_language(language)
        t = context.translator.tr
        root_tip = t("tag.assign.alias_tooltip", aliases="Elder Rune, 星灯")
        meta_tip = t("tag.assign.alias_tooltip", aliases="MetaAlias")
        metadata_suffix = t("tag.assign.metadata_suffix")

        assignment = TagAssignmentDialog(context, [clip])
        filter_dialog = TagFilterDialog(context, [root.id], "all")
        manager = TagManagerDialog(context)
        editor = TagEditorDialog(context, context.tags.get_tag(root.id))
        try:
            header_assignment = assignment._checks[meta.id]
            assert header_assignment.isEnabled() is False
            assert header_assignment.accessibleName() == "Meta Tag" + metadata_suffix
            assert header_assignment.accessibleDescription() == meta_tip
            assert header_assignment.toolTip() == (
                t("tag.assign.metadata_tooltip") + "\n" + meta_tip
            )

            filter_check = filter_dialog._checks[root.id]
            assert filter_check.toolTip() == root_tip
            assert filter_check.accessibleDescription() == root_tip
            assert filter_check.accessibleName() == "Aether" + t("tag.filter.state_included")
            filter_dialog._set_tag_state(root.id, Qt.CheckState.PartiallyChecked)
            assert filter_check.accessibleName() == "Aether" + t("tag.filter.state_excluded")

            root_row = manager._list.item(manager._rows[root.id])
            assert root_tip in root_row.toolTip()
            assert root_row.data(Qt.ItemDataRole.AccessibleTextRole).endswith(root_tip)
            assert root_row.data(Qt.ItemDataRole.AccessibleDescriptionRole) == root_row.toolTip()
            child_row = manager._list.item(manager._rows[child.id])
            assert t("tag.manage.item_alias_tooltip", aliases="ChildAlias") in child_row.toolTip()

            assert editor._aliases_input.text() == "Elder Rune, 星灯"
            assert editor._aliases_input.accessibleName() == t("tag.editor.aliases")
        finally:
            for dialog in (assignment, filter_dialog, manager, editor):
                dialog.close()
                dialog.deleteLater()
            qapp.processEvents()
