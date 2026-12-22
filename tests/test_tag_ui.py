from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QMessageBox

from media_library.app import bootstrap
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_chrome import MIXED_VIEW
from media_library.ui.tag_manager_dialog import TagEditorDialog, TagManagerDialog
from media_library.ui.tag_picker_dialog import TagAssignmentDialog, TagFilterDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def tag_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", b"a")
    _write(home / "游戏" / "Beta" / "b.txt", b"b")
    _write(home / "视频" / "Clip.mp4", b"clip")
    _write(home / "视频" / "Holiday 2026.mp4", b"holiday")
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    tags = {
        "asmr": context.tags.create_tag("ASMR", "highlights", "#5ad5c6"),
        "heal": context.tags.create_tag("癒し", "highlights", "#f5c56b"),
        "ear": context.tags.create_tag("耳かき", "situations", "#7fc8ff"),
        "maid": context.tags.create_tag("メイド", "characters", "#e3a7d8"),
    }
    context.tags.set_manual_tags(
        items["Alpha"].id, [tags["asmr"].id, tags["ear"].id, tags["heal"].id]
    )
    context.tags.set_manual_tags(items["Beta"].id, [tags["asmr"].id])
    context.tags.set_manual_tags(items["Clip.mp4"].id, [tags["ear"].id])
    context.tags.set_metadata_tags(items["Clip.mp4"].id, [tags["maid"].id])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home, tags
    win._game_timer.stop()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select_window_item(win: MainWindow, qapp, name: str) -> None:
    row = next(index for index, item in enumerate(win._model.items()) if item.name == name)
    win._list_view.setCurrentIndex(win._model.index(row, 0))
    qapp.processEvents()


def test_tag_filter_combines_any_all_category_search_and_clear(
    qapp, tag_window, monkeypatch
) -> None:
    win, context, _home, tags = tag_window
    assert win._tag_filter_button.isHidden() is False
    assert "tag_manager" in win._tool_actions_by_key
    assert win._selection_bar.isHidden() is False
    assert win._selection_bar.count_label.text() == "已选 1 项"
    assert win._selection_bar.tags_button.isEnabled() is True
    assert win._filter_chips_bar.isHidden() is True
    assert win._results_label.text() == "共 4 个条目"

    def auto_filter_exec(selected_ids, mode):
        def fake_exec(dialog) -> int:
            for tag_id, checkbox in dialog._checks.items():
                checkbox.setChecked(tag_id in selected_ids)
            if mode == "all":
                dialog._all_radio.setChecked(True)
            else:
                dialog._any_radio.setChecked(True)
            dialog._apply()
            return dialog.result()

        return fake_exec

    monkeypatch.setattr(
        TagFilterDialog, "exec", auto_filter_exec({tags["asmr"].id, tags["ear"].id}, "any")
    )
    win._tag_filter_button.click()
    qapp.processEvents()
    assert win._selected_tag_ids == [tags["asmr"].id, tags["ear"].id]
    assert win._tag_match_mode == "any"
    assert win._filter_chips_bar.isHidden() is False
    assert win._tag_filter_button.text() == "筛选（2）▾"
    chip_texts = [button.text() for _key, button in win._filter_chips_bar._chips]
    assert any("标签：ASMR" in text for text in chip_texts)
    assert any("标签：耳かき" in text for text in chip_texts)
    tooltip = win._tag_filter_button.toolTip()
    assert "标签筛选（任一满足）" in tooltip
    assert "ASMR" in tooltip and "耳かき" in tooltip
    assert win._results_label.text() == "找到 3 个条目"
    assert [item.name for item in win._model.items()] == [
        "Alpha",
        "Beta",
        "Clip.mp4",
    ]

    win._search_input.setText("Beta")
    qapp.processEvents()
    assert win._results_label.text() == "找到 1 个条目"
    assert [item.name for item in win._model.items()] == ["Beta"]
    win._search_input.clear()
    qapp.processEvents()

    win._nav_buttons["videos"].click()
    qapp.processEvents()
    assert win._results_label.text() == "找到 1 个条目"
    assert [item.name for item in win._model.items()] == ["Clip.mp4"]
    assert win._filter_chips_bar.isHidden() is False

    monkeypatch.setattr(
        TagFilterDialog, "exec", auto_filter_exec({tags["asmr"].id, tags["ear"].id}, "all")
    )
    win._tag_filter_button.click()
    qapp.processEvents()
    assert win._tag_match_mode == "all"
    assert "全部满足" in win._tag_filter_button.toolTip()
    assert win._results_label.text() == "找到 0 个条目"
    assert win._model.rowCount() == 0
    assert win._stack.currentWidget() is win._empty_state
    assert win._empty_title.text() == "没有符合当前标签筛选的条目"
    assert win._empty_roots.isHidden() is True

    win._filter_chips_bar.clear_button.click()
    qapp.processEvents()
    assert win._selected_tag_ids == []
    assert win._filter_chips_bar.isHidden() is True
    assert win._tag_filter_button.text() == "筛选 ▾"
    assert win._results_label.text() == "共 2 个条目"
    assert [item.name for item in win._model.items()] == ["Clip.mp4", "Holiday 2026.mp4"]

    win._nav_buttons[MIXED_VIEW].click()
    qapp.processEvents()
    assert win._tag_filter_button.isHidden() is True
    assert "tag_manager" in win._tool_actions_by_key
    assert win._selection_bar.isHidden() is True
    assert win._filter_chips_bar.isHidden() is True


def test_tag_manager_create_edit_merge_delete_flow(qapp, tag_window, monkeypatch) -> None:
    _win, context, _home, tags = tag_window
    manager = TagManagerDialog(context)
    manager.show()
    qapp.processEvents()
    try:
        assert manager._summary_label.text() == "共 4 个标签 / 6 条标签关联"
        assert len(manager._rows) == 4
        header_texts = [
            manager._list.item(row).text()
            for row in range(manager._list.count())
            if manager._list.item(row).data(Qt.ItemDataRole.UserRole) is None
            and manager._list.item(row).text() != "还没有标签。点击“新建标签…”创建第一个标签。"
        ]
        assert any("特色 / 卖点" in text and "こだわり/アピール" in text for text in header_texts)
        assert context.translator.tr("tag.kind.mania") == "R-18G / 猎奇"

        def fake_editor_exec(dialog: TagEditorDialog) -> int:
            if dialog._tag is None:
                dialog._name_input.setText("新标签")
                dialog._kind_combo.setCurrentIndex(dialog._kind_combo.findData("situations"))
                dialog._color_combo.setCurrentIndex(dialog._color_combo.findData("#ff9eaa"))
            else:
                dialog._name_input.setText("新标签改名")
                dialog._kind_combo.setCurrentIndex(dialog._kind_combo.findData("highlights"))
            dialog._submit()
            return dialog.result()

        monkeypatch.setattr(TagEditorDialog, "exec", fake_editor_exec)
        manager._new_button.click()
        qapp.processEvents()
        created = next(tag for tag in context.tags.list_tags() if tag.name == "新标签")
        assert created.kind == "situations" and created.color == "#ff9eaa"
        assert manager._selected_tag_id == created.id
        assert "已更新" in manager._status_label.text()

        manager._edit_button.click()
        qapp.processEvents()
        edited = context.tags.get_tag(created.id)
        assert edited.name == "新标签改名" and edited.kind == "highlights"
        assert manager._selected_tag_id == created.id
        assert "共 5 个标签" in manager._summary_label.text()

        # Merge the manual links of 耳かき into ASMR (Clip gains ASMR; Alpha dedupes).
        manager._list.setCurrentRow(manager._rows[tags["ear"].id])
        qapp.processEvents()
        assert manager._merge_button.isEnabled() is True

        def fake_merge_exec(dialog) -> int:
            assert dialog._source.id == tags["ear"].id
            index = dialog._target_combo.findData(tags["asmr"].id)
            dialog._target_combo.setCurrentIndex(index)
            dialog._submit()
            return dialog.result()

        monkeypatch.setattr(
            "media_library.ui.tag_manager_dialog.MergeTagDialog.exec",
            fake_merge_exec,
        )
        manager._merge_button.click()
        qapp.processEvents()
        assert manager._selected_tag_id == tags["asmr"].id
        assert tags["ear"].id not in {tag.id for tag in context.tags.list_tags()}
        assert "已将“耳かき”合并到“ASMR”" in manager._status_label.text()
        moved_names = {
            item.name: [(tag.name, tag.origins) for tag in context.tags.tags_for_item(item.id)]
            for item in context.library.list_items("all")
        }
        assert ("ASMR", ("manual",)) in moved_names["Clip.mp4"]
        assert ("ASMR", ("manual",)) in moved_names["Alpha"]

        # Delete the metadata-only tag on Clip; items and remaining tags survive.
        before_items = [item.id for item in context.library.list_items("all")]
        manager._list.setCurrentRow(manager._rows[tags["maid"].id])
        qapp.processEvents()
        monkeypatch.setattr(
            "media_library.ui.tag_manager_dialog.QMessageBox.question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
        )
        manager._delete_button.click()
        qapp.processEvents()
        assert tags["maid"].id not in {tag.id for tag in context.tags.list_tags()}
        assert [item.id for item in context.library.list_items("all")] == before_items
        assert [
            tag.name
            for tag in context.tags.tags_for_item(
                next(
                    item.id for item in context.library.list_items("all") if item.name == "Clip.mp4"
                )
            )
        ] == ["ASMR"]
        assert "共 3 个标签" in manager._summary_label.text()
        assert manager._list.currentItem() is not None
        assert manager._list.currentItem().data(Qt.ItemDataRole.UserRole) == tags["asmr"].id
    finally:
        manager.close()
        manager.deleteLater()
        qapp.processEvents()


def test_single_tag_editor_protects_metadata_and_preserves_manual(qapp, tag_window) -> None:
    _win, context, _home, tags = tag_window
    items = {item.name: item for item in context.library.list_items("all")}

    alpha_dialog = TagAssignmentDialog(context, [items["Alpha"]])
    try:
        alpha_dialog.show()
        qapp.processEvents()
        assert alpha_dialog._checks[tags["asmr"].id].isChecked() is True
        assert alpha_dialog._checks[tags["ear"].id].isChecked() is True
        assert alpha_dialog._checks[tags["heal"].id].isChecked() is True
        assert alpha_dialog._checks[tags["maid"].id].isChecked() is False
        alpha_dialog._checks[tags["heal"].id].setChecked(False)
        alpha_dialog._checks[tags["maid"].id].setChecked(True)
        alpha_dialog._submit()
        assert alpha_dialog.saved is True
        assert alpha_dialog.result() == 1
        names = {tag.name for tag in context.tags.tags_for_item(items["Alpha"].id)}
        assert names == {"ASMR", "耳かき", "メイド"}
    finally:
        alpha_dialog.close()
        alpha_dialog.deleteLater()
        qapp.processEvents()

    clip_dialog = TagAssignmentDialog(context, [items["Clip.mp4"]])
    try:
        assert clip_dialog._checks[tags["maid"].id].isChecked() is True
        assert clip_dialog._checks[tags["maid"].id].isEnabled() is False
        assert "（元数据）" in clip_dialog._checks[tags["maid"].id].text()
        assert tags["maid"].id in clip_dialog._read_only_tag_ids
        clip_dialog._checks[tags["asmr"].id].setChecked(True)
        clip_dialog._submit()
        by_name = {tag.name: tag for tag in context.tags.tags_for_item(items["Clip.mp4"].id)}
        assert by_name["ASMR"].origins == ("manual",)
        assert by_name["メイド"].origins == ("metadata",)
        # A future metadata re-match must not clear manual ASMR.
        context.tags.set_metadata_tags(items["Clip.mp4"].id, [tags["heal"].id])
        by_name = {tag.name: tag for tag in context.tags.tags_for_item(items["Clip.mp4"].id)}
        assert by_name["ASMR"].origins == ("manual",)
        assert "メイド" not in by_name and by_name["癒し"].origins == ("metadata",)
    finally:
        clip_dialog.close()
        clip_dialog.deleteLater()
        qapp.processEvents()


def test_main_window_bulk_tags_detail_summary_and_single_editor(
    qapp, tag_window, monkeypatch
) -> None:
    win, context, _home, tags = tag_window
    assert win._detail_field_widgets["tags"].isHidden() is False
    items = {item.name: item for item in context.library.list_items("all")}
    alpha_summary = win._detail_values["tags"].text()
    assert "特色 / 卖点" in alpha_summary and "ASMR" in alpha_summary and "耳かき" in alpha_summary

    _select_window_item(win, qapp, "Clip.mp4")
    clip_summary = win._detail_values["tags"].text()
    assert "メイド（元数据）" in clip_summary
    assert "耳かき" in clip_summary

    # Multi-select: keep Alpha current and add Beta to the selection.
    win._list_view.setCurrentIndex(win._model.index(0, 0))
    qapp.processEvents()
    selection = win._list_view.selectionModel()
    selection.select(
        win._model.index(1, 0),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
    )
    qapp.processEvents()
    assert [item.name for item in win._selected_items()] == ["Alpha", "Beta"]
    assert win._selection_bar.count_label.text() == "已选 2 项"
    assert win._selection_bar.tags_button.isEnabled() is True
    assert win._selection_bar.tags_button.text() == "标签…"

    captured: list[list[str]] = []

    def fake_bulk_exec(dialog: TagAssignmentDialog) -> int:
        captured.append([item.name for item in dialog._items])
        assert dialog._single is False
        dialog._checks[tags["maid"].id].setChecked(True)
        dialog._submit()
        return dialog.result()

    monkeypatch.setattr(TagAssignmentDialog, "exec", fake_bulk_exec)
    win._selection_bar.tags_button.click()
    qapp.processEvents()
    assert captured == [["Alpha", "Beta"]]
    for name in ("Alpha", "Beta"):
        by_name = {tag.name: tag.origins for tag in context.tags.tags_for_item(items[name].id)}
        assert by_name["メイド"] == ("manual",)
    assert "メイド" in win._detail_values["tags"].text()

    # The single-item detail button opens a dialog for the current item only.
    captured.clear()

    def fake_single_exec(dialog: TagAssignmentDialog) -> int:
        captured.append([item.name for item in dialog._items])
        assert dialog._single is True
        dialog._checks[tags["heal"].id].setChecked(True)
        dialog._submit()
        return dialog.result()

    monkeypatch.setattr(TagAssignmentDialog, "exec", fake_single_exec)
    win._item_tags_button.click()
    qapp.processEvents()
    assert captured == [["Alpha"]]
    by_name = {tag.name: tag.origins for tag in context.tags.tags_for_item(items["Alpha"].id)}
    assert by_name["癒し"] == ("manual",)
    assert "癒し" in win._detail_values["tags"].text()

    win._nav_buttons[MIXED_VIEW].click()
    qapp.processEvents()
    assert "tag_manager" in win._tool_actions_by_key
    assert win._tag_filter_button.isHidden() is True
    assert win._selection_bar.isHidden() is True


def test_tag_editor_validation_and_english_dialog_texts(qapp, tag_window) -> None:
    _win, context, _home, tags = tag_window
    dialog = TagEditorDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        dialog._name_input.setText("   ")
        dialog._submit()
        assert dialog.saved_tag is None
        assert dialog._error_label.text() == "标签名不能为空。"
        dialog._name_input.setText("asmr")
        dialog._submit()
        assert dialog.saved_tag is None
        assert "已经有同名标签" in dialog._error_label.text()
        dialog._name_input.setText("  新标签  ")
        dialog._kind_combo.setCurrentIndex(dialog._kind_combo.findData("situations"))
        qapp.processEvents()
        assert "シチュエーション/系統" in dialog._kind_source_label.text()
        dialog._color_combo.setCurrentIndex(dialog._color_combo.findData("#7fc8ff"))
        dialog._submit()
        assert dialog.saved_tag is not None
        assert dialog.saved_tag.name == "新标签"
        assert dialog.saved_tag.kind == "situations"
        assert dialog.saved_tag.color == "#7fc8ff"
        assert dialog.result() == 1
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    context.translator.set_language("en")
    filter_dialog = TagFilterDialog(context, [tags["asmr"].id], "all")
    try:
        assert filter_dialog.windowTitle() == "Filter by tags"
        assert filter_dialog._all_radio.isChecked() is True
        assert filter_dialog._checks[tags["asmr"].id].isChecked() is True
        filter_dialog._apply()
        assert filter_dialog.selected_tag_ids == (tags["asmr"].id,)
        assert filter_dialog.match_mode == "all"
        editor_en = TagEditorDialog(context)
        assert editor_en.windowTitle() == "New tag"
        manager_en = TagManagerDialog(context)
        assert "// TAG MANAGEMENT" in [
            label.text() for label in manager_en.findChildren(type(manager_en._summary_label))
        ]
        manager_en.close()
        manager_en.deleteLater()
        editor_en.close()
        editor_en.deleteLater()
    finally:
        filter_dialog.close()
        filter_dialog.deleteLater()
        qapp.processEvents()


def test_bulk_mode_removes_only_manual_links(qapp, tag_window) -> None:
    _win, context, _home, tags = tag_window
    items = {item.name: item for item in context.library.list_items("all")}
    clip_id = items["Clip.mp4"].id
    context.tags.set_metadata_tags(clip_id, [tags["maid"].id, tags["ear"].id])
    dialog = TagAssignmentDialog(context, [items["Alpha"], items["Clip.mp4"]])
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._single is False
        assert dialog._bulk_add_radio.isChecked() is True
        assert dialog._apply_button.text() == "添加标签"
        dialog._bulk_remove_radio.setChecked(True)
        qapp.processEvents()
        assert dialog._title_label.text() == "批量移除标签"
        assert dialog.windowTitle() == "批量移除标签"
        assert "只移除手动关联" in dialog._intro_label.text()
        assert dialog._apply_button.text() == "移除标签"
        dialog._checks[tags["ear"].id].setChecked(True)
        dialog._submit()
        assert dialog.saved is True
        assert dialog.result() == 1
        alpha = {tag.name: tag.origins for tag in context.tags.tags_for_item(items["Alpha"].id)}
        assert "耳かき" not in alpha
        assert alpha["ASMR"] == ("manual",) and alpha["癒し"] == ("manual",)
        clip = {tag.name: tag.origins for tag in context.tags.tags_for_item(clip_id)}
        assert clip["耳かき"] == ("metadata",)
        assert clip["メイド"] == ("metadata",)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_tag_picker_bulk_requires_a_tag_and_tag_manager_shows_empty_state(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "empty-tags-home", console_log=False)
    _write(context.paths.home / "游戏" / "Only Item" / "a.txt", b"a")
    context.library.scan()
    item = context.library.list_items("games")[0]
    dialog = TagAssignmentDialog(context, [item])
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._apply_button.isEnabled() is False
        assert dialog._checks == {}
        dialog._submit()
        assert dialog.saved is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    bulk = TagAssignmentDialog(context, [item, item])
    try:
        assert bulk._single is False
        assert bulk._apply_button.isEnabled() is False
    finally:
        bulk.close()
        bulk.deleteLater()
        qapp.processEvents()

    manager = TagManagerDialog(context)
    try:
        manager.show()
        qapp.processEvents()
        assert manager._rows == {}
        assert manager._summary_label.text() == "共 0 个标签 / 0 条标签关联"
        assert manager._list.count() == 1
        assert manager._edit_button.isEnabled() is False
        assert manager._merge_button.isEnabled() is False
        assert manager._delete_button.isEnabled() is False
        assert manager._new_button.isEnabled() is True
    finally:
        manager.close()
        manager.deleteLater()
        qapp.processEvents()

    filter_dialog = TagFilterDialog(context)
    try:
        assert filter_dialog._checks == {}
        filter_dialog._clear_checks()
        filter_dialog._apply()
        assert filter_dialog.selected_tag_ids == ()
        assert filter_dialog.match_mode == "any"
    finally:
        filter_dialog.close()
        filter_dialog.deleteLater()
        qapp.processEvents()
