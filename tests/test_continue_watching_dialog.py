"""Offscreen UI tests for continue-watching, completion filters, and manual marks (schema v15)."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState
from media_library.ui.continue_watching_dialog import ContinueWatchingDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.tag_picker_dialog import TagFilterDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _prepare(
    tmp_path: Path, names: tuple[str, ...] = ("Alpha", "Beta", "Gamma")
) -> tuple[object, dict[str, object]]:
    home = tmp_path / "home"
    for name in names:
        _write(home / "视频" / name / "ep 1.mp4", b"video")
    context = bootstrap(home, console_log=False)
    context.library.scan(["videos"])
    items = {item.name: item for item in context.library.list_items("videos")}
    return context, items


def _set_position_time(context, item_id: int, stamp: str) -> None:
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE playback_positions SET updated_at = ? WHERE item_id = ?", (stamp, item_id)
        )
        connection.commit()


def _model_names(window: MainWindow) -> list[str]:
    return [window._model.item(row).name for row in range(window._model.rowCount())]


# --------------------------------------------------------------------- dialog


def test_continue_watching_dialog_lists_entries_and_reports_selection(qapp, tmp_path: Path) -> None:
    context, items = _prepare(tmp_path)
    positions = context.playback_positions
    positions.save(items["Alpha"].id, "ep 1.mp4", 50.0, 200.0)  # 25%
    positions.save(items["Beta"].id, "ep 1.mp4", 100.0, 200.0)  # 50%
    positions.save(items["Gamma"].id, "ep 1.mp4", 40.0, 200.0)  # finished below
    _set_position_time(context, items["Alpha"].id, "2026-12-17T10:00:00+00:00")
    _set_position_time(context, items["Beta"].id, "2026-12-17T11:00:00+00:00")
    _set_position_time(context, items["Gamma"].id, "2026-12-17T12:00:00+00:00")
    context.playback_completion.mark_completed(items["Gamma"].id)

    dialog = ContinueWatchingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        assert [entry.item_id for entry in dialog.entries] == [items["Beta"].id, items["Alpha"].id]
        assert dialog._list.count() == 2
        first = dialog._list.item(0).text()
        assert "Beta" in first
        assert "50%" in first and "01:40" in first and "03:20" in first
        assert "2026.12.17" in first
        second = dialog._list.item(1).text()
        assert "Alpha" in second and "25%" in second and "00:50" in second
        assert dialog._summary_label.text().startswith("2 个可续播条目")
        assert dialog._open_button.isEnabled() is True
        assert dialog.windowTitle() == "继续观看"
        assert dialog._list.currentRow() == 0
        line = dialog._list.fontMetrics().lineSpacing()
        assert dialog._list.item(0).sizeHint().height() >= 2 * line
        assert dialog._list.item(1).sizeHint().height() >= 2 * line

        # Selecting another row and activating the primary button reports that id.
        dialog._list.setCurrentRow(1)
        qapp.processEvents()
        assert dialog._open_button.isEnabled() is True
        dialog._open_button.click()
        qapp.processEvents()
        assert dialog.selected_item_id == items["Alpha"].id
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
        # The dialog is read-only: positions and completion are untouched.
        assert positions.get(items["Beta"].id) is not None
        assert positions.get(items["Gamma"].id) is not None
        assert context.playback_completion.is_completed(items["Gamma"].id) is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_continue_watching_dialog_empty_state(qapp, tmp_path: Path) -> None:
    context, _items = _prepare(tmp_path, names=("Alpha",))
    dialog = ContinueWatchingDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.entries == []
        assert dialog._list.count() == 0
        assert dialog._list.isVisible() is False
        assert dialog._empty_label.isVisible() is True
        assert "暂无" in dialog._empty_label.text()
        assert dialog._summary_label.text() == "暂无可续播的条目"
        assert dialog._open_button.isEnabled() is False
        dialog._open_selected()
        assert dialog.selected_item_id is None
        assert dialog.result() != int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_continue_watching_dialog_skips_offline_root_items(
    qapp, tmp_path: Path, resolver_class
) -> None:
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    drive.mkdir()
    resolver = resolver_class({"HOME": home, "VOL1": drive})
    _write(home / "视频" / "Online Pack" / "ep 1.mp4", b"video")
    _write(drive / "videos" / "Offline Pack" / "ep 1.mp4", b"video")
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    context.library.add_root("videos", drive / "videos")
    context.library.scan(["videos"])
    items = {item.name: item for item in context.library.list_items("videos")}
    context.playback_positions.save(items["Online Pack"].id, "ep 1.mp4", 50.0, 200.0)
    context.playback_positions.save(items["Offline Pack"].id, "ep 1.mp4", 60.0, 200.0)

    both_online = ContinueWatchingDialog(context)
    try:
        assert {entry.item_id for entry in both_online.entries} == {
            items["Online Pack"].id,
            items["Offline Pack"].id,
        }
    finally:
        both_online.close()
        both_online.deleteLater()
        qapp.processEvents()

    resolver.remove("VOL1")
    after_unplug = ContinueWatchingDialog(context)
    try:
        assert [entry.item_id for entry in after_unplug.entries] == [items["Online Pack"].id]
    finally:
        after_unplug.close()
        after_unplug.deleteLater()
        qapp.processEvents()


def test_continue_watching_dialog_language_switch_uses_english(qapp, tmp_path: Path) -> None:
    context, items = _prepare(tmp_path, names=("Alpha",))
    context.playback_positions.save(items["Alpha"].id, "ep 1.mp4", 50.0, 200.0)
    context.translator.set_language("en")
    dialog = ContinueWatchingDialog(context)
    try:
        assert dialog.windowTitle() == "Continue watching"
        assert dialog._open_button.text() == "Open item"
        assert dialog._summary_label.text().startswith("1 resumable item")
        assert "Watched 25%" in dialog._list.item(0).text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------- filter dialog


def test_tag_filter_dialog_completion_field_round_trip(qapp, tmp_path: Path) -> None:
    context, _items = _prepare(tmp_path, names=("Alpha",))
    dialog = TagFilterDialog(context, advanced={"completion": "finished"})
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._completion_combo.currentData() == "finished"
        assert dialog.completion == "finished"
        assert dialog._completion_combo.accessibleName() == "完成状态"
        labels = [dialog._completion_combo.itemText(i) for i in range(3)]
        assert labels == ["全部", "已看完", "未看完"]

        dialog._completion_combo.setCurrentIndex(dialog._completion_combo.findData("unfinished"))
        dialog._apply()
        assert dialog.completion == "unfinished"
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    invalid = TagFilterDialog(context, advanced={"completion": "bogus"})
    try:
        assert invalid.completion == "all"
        assert invalid._completion_combo.currentData() == "all"
        invalid._completion_combo.setCurrentIndex(invalid._completion_combo.findData("finished"))
        invalid._clear_checks()
        assert invalid._completion_combo.currentData() == "all"
        invalid._apply()
        assert invalid.completion == "all"
    finally:
        invalid.close()
        invalid.deleteLater()
        qapp.processEvents()

    bookmarks = TagFilterDialog(
        context, advanced={"completion": "finished"}, advanced_enabled=False
    )
    try:
        assert bookmarks._completion_combo.isEnabled() is False
        assert bookmarks._completion_combo in bookmarks._advanced_widgets
    finally:
        bookmarks.close()
        bookmarks.deleteLater()
        qapp.processEvents()

    context.translator.set_language("en")
    english = TagFilterDialog(context)
    try:
        assert english.windowTitle() == "Filter by tags"
        assert english._completion_combo.accessibleName() == "Completion"
        assert [english._completion_combo.itemText(i) for i in range(3)] == [
            "All",
            "Finished",
            "Unfinished",
        ]
    finally:
        english.close()
        english.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------- main window


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    context, items = _prepare(tmp_path)
    context.playback_positions.save(items["Alpha"].id, "ep 1.mp4", 50.0, 200.0)
    context.playback_positions.save(items["Beta"].id, "ep 1.mp4", 100.0, 200.0)
    context.playback_completion.mark_completed(items["Beta"].id)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, items
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_main_window_completion_filter_summary_and_persistence(qapp, window, monkeypatch) -> None:
    win, items = window
    del items
    assert _model_names(win) == ["Alpha", "Beta", "Gamma"]
    assert win._completion_filter == "all"

    def choose(value: str):
        def fake_exec(dialog):
            dialog._completion_combo.setCurrentIndex(dialog._completion_combo.findData(value))
            dialog._apply()
            return int(QDialog.DialogCode.Accepted)

        return fake_exec

    monkeypatch.setattr(TagFilterDialog, "exec", choose("finished"))
    win._tag_filter_button.click()
    qapp.processEvents()
    assert win._completion_filter == "finished"
    assert _model_names(win) == ["Beta"]
    assert win._filter_chips_bar.isVisible() is True
    chip = win._filter_chips_bar.chip_for("adv:completion")
    assert chip is not None and "完成状态：已看完" in chip.text()
    assert win._tag_filter_button.text() == "筛选（1）▾"
    assert win._results_label.text().startswith("找到") and "1" in win._results_label.text()
    assert win._context.settings_store.load().view_state.completion == "finished"

    monkeypatch.setattr(TagFilterDialog, "exec", choose("unfinished"))
    win._tag_filter_button.click()
    qapp.processEvents()
    assert win._completion_filter == "unfinished"
    assert _model_names(win) == ["Alpha", "Gamma"]
    chip = win._filter_chips_bar.chip_for("adv:completion")
    assert chip is not None and "完成状态：未看完" in chip.text()
    assert win._context.settings_store.load().view_state.completion == "unfinished"

    win._filter_chips_bar.clear_button.click()
    qapp.processEvents()
    assert win._completion_filter == "all"
    assert _model_names(win) == ["Alpha", "Beta", "Gamma"]
    assert win._filter_chips_bar.isVisible() is False
    assert win._tag_filter_button.text() == "筛选 ▾"
    assert win._context.settings_store.load().view_state.completion == "all"

    # Restoring a saved state also filters and persists through the same fields.
    win._apply_filter_state(LibraryFilterState(completion="finished"))
    qapp.processEvents()
    assert win._completion_filter == "finished"
    assert _model_names(win) == ["Beta"]
    assert win._current_filter_state().completion == "finished"
    win._apply_filter_state(LibraryFilterState())
    qapp.processEvents()
    assert _model_names(win) == ["Alpha", "Beta", "Gamma"]


def test_main_window_continue_watching_button_opens_item_and_clears_filters(
    qapp, window, monkeypatch
) -> None:
    import media_library.ui.main_window_actions as main_window_module

    win, items = window
    calls: list[object] = []

    class FakeContinueWatchingDialog:
        def __init__(self, context_arg, parent) -> None:
            calls.append((context_arg is win._context, parent is win))
            self.selected_item_id = items["Alpha"].id

        def exec(self) -> int:
            calls.append("exec")
            return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(main_window_module, "ContinueWatchingDialog", FakeContinueWatchingDialog)
    assert win._continue_button.text() == "继续 1 ▾"
    assert win._continue_button.accessibleName() == "继续观看与阅读，共 1 项"
    assert win._continue_button.isEnabled() is True
    assert win._continue_watching_action.text() == "继续观看（1）…"
    assert win._continue_watching_action.isVisible() is True
    assert win._continue_reading_action.isVisible() is False

    # Put the window in a state where Alpha is hidden by every filter layer.
    win._nav_buttons["games"].click()
    qapp.processEvents()
    win._search_input.setText("no-such-item")
    qapp.processEvents()
    win._apply_filter_state(LibraryFilterState(completion="finished", favorites_only=True))
    assert _model_names(win) == []

    win._continue_watching_action.trigger()
    qapp.processEvents()
    assert calls[0] == (True, True)
    assert calls[1] == "exec"
    assert win._current_category == "videos"
    assert win._nav_buttons["videos"].isChecked() is True
    assert win._search_input.text() == ""
    assert win._completion_filter == "all"
    assert win._selected_tag_ids == []
    assert win._favorites_only is False
    assert win._current_item is not None and win._current_item.id == items["Alpha"].id
    assert _model_names(win) == ["Alpha", "Beta", "Gamma"]
    assert win._model.item(win._list_view.currentIndex().row()).id == items["Alpha"].id
    assert "3" in win._results_label.text()


def test_main_window_manual_completion_toggle_updates_detail_button_and_filter(
    qapp, window
) -> None:
    win, items = window
    # Beta starts finished; Alpha does not.
    win._list_view.setCurrentIndex(win._model.index(0, 0))  # Alpha
    qapp.processEvents()
    assert win._current_item is not None and win._current_item.id == items["Alpha"].id
    assert win._completion_button.isVisible() is True
    assert win._completion_button.text() == "标记已看完"
    assert "已看完" not in win._detail_values["activity"].text()

    win._completion_button.click()
    qapp.processEvents()
    assert win._context.playback_completion.is_completed(items["Alpha"].id) is True
    assert win._current_item is not None and win._current_item.id == items["Alpha"].id
    assert win._completion_button.text() == "标记未看完"
    assert "已看完" in win._detail_values["activity"].text()
    assert win._completion_button.toolTip() == "清除已看完状态，让此条目重新计为未看完。"

    win._completion_button.click()
    qapp.processEvents()
    assert win._context.playback_completion.is_completed(items["Alpha"].id) is False
    assert win._completion_button.text() == "标记已看完"
    assert "已看完" not in win._detail_values["activity"].text()

    # Language switch retranslates the toolbar entry and the detail button. Alpha
    # is still selected, so its toggle button is rebuilt with the English label.
    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._continue_button.text() == "Continue 1 ▾"
    assert win._continue_watching_action.text() == "Continue watching (1)…"
    assert win._current_item is not None and win._current_item.id == items["Alpha"].id
    assert win._completion_button.text() == "Mark finished"
    win.set_language("zh_CN")
    qapp.processEvents()
    assert win._continue_button.text() == "继续 1 ▾"
    assert win._continue_watching_action.text() == "继续观看（1）…"
