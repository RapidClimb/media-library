"""Stage 4 batch 1 (UI-2): converged chrome, filter chips, selection bar and dialogs."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QDialog, QMessageBox

from media_library.activity import ActivityRecord, ActivityService, ActivityStore
from media_library.app import bootstrap
from media_library.filters import LibraryFilterState
from media_library.tasks.jobs import JobEvent
from media_library.ui.activity_panel import (
    ActivityLogDialog,
    ActivityPanelDialog,
    ActivityRow,
)
from media_library.ui.collection_picker_dialog import AddToCollectionDialog
from media_library.ui.endfield_widgets import ChamferButton
from media_library.ui.fulltext_index_dialog import FullTextIndexDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.metadata_health_dialog import MetadataHealthDialog


def _write(path: Path, size: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _settle(qapp, window: MainWindow, timeout: float = 6.0) -> None:
    """Wait until scans, background fingerprints and text indexing are idle."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        task_center = getattr(window, "_task_center", None)
        jobs_busy = bool(task_center and task_center.jobs.active_keys())
        fingerprints_busy = bool(task_center and task_center.fingerprint_active)
        if not jobs_busy and not fingerprints_busy and not window.text_index_active():
            break
        time.sleep(0.01)
    qapp.processEvents()


def _select_row(qapp, window: MainWindow, row: int) -> None:
    index = window._model.index(row, 0)
    window._list_view.selectionModel().setCurrentIndex(
        index,
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
    )
    qapp.processEvents()


def _row_for_name(window: MainWindow, name: str) -> int:
    return next(index for index, item in enumerate(window._model.items()) if item.name == name)


@pytest.fixture
def ui2_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    _write(home / "游戏" / "Beta" / "b.txt", 12)
    _write(home / "视频" / "Clip.mp4", 16)
    context.library.scan()
    context.bookmarks.create_bookmark("https://example.com/alpha", "Alpha Site", "First site")
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    _settle(qapp, window)
    window._clear_selection()
    qapp.processEvents()
    yield window, context
    window.close()
    window.deleteLater()
    qapp.processEvents()


# --------------------------------------------------------------------------- chrome


def test_stage4_chrome_converges_top_controls_and_tools_menu(qapp, ui2_window) -> None:
    window, context = ui2_window
    t = context.translator.tr

    # Standing bars / panels from the old crowded layout are gone.
    for removed in (
        "_metadata_actions_bar",
        "_metadata_group_label",
        "_active_tag_filter_bar",
        "_tag_filter_summary_label",
        "_metadata_progress_panel",
        "_text_index_progress_panel",
        "_bulk_tags_button",
        "_tag_manager_button",
        "_metadata_health_button",
    ):
        assert not hasattr(window, removed), removed

    assert window._metadata_strip.isHidden() is True
    assert window._text_index_strip.isHidden() is True
    assert window._scan_status_label.text() == ""
    assert window._scan_status_label.isHidden() is True

    # Second row only keeps filter, favorites-only, saved filters and sort.
    controls = window._library_controls
    control_buttons = controls.findChildren(ChamferButton)
    assert {button.objectName() for button in control_buttons} >= {"secondaryButton"}
    assert window._tag_filter_button.text() == t("filter.button")
    assert window._favorites_only_button.isCheckable() is True
    assert window._saved_filters_button.text() == t("filter.saved.button")
    assert window._new_bookmark_button.parentWidget() is not controls

    # Secondary tools live in the grouped menu, including the two new entries.
    groups = dict(_tools_groups())
    assert groups["maintain"] == (
        "maintenance",
        "tag_manager",
        "metadata_health",
    )
    assert window._tool_actions_by_key["tag_manager"] is window._tag_manager_action
    assert window._tool_actions_by_key["metadata_health"] is window._metadata_health_action
    assert window._tag_manager_action.text() != ""
    assert window._metadata_health_action.text() != ""
    assert window._tag_manager_action in window._tools_menu.actions()
    assert window._metadata_health_action in window._tools_menu.actions()

    # Search box pairs with an explicit full-text button and new filter scope.
    assert window._search_input.placeholderText() == t("library.search.placeholder_fulltext")
    assert "筛选当前视图" in window._search_input.placeholderText()
    assert window._fulltext_search_button.text() == t("library.search.fulltext_button")
    assert "全文搜索" in window._fulltext_search_button.toolTip()

    # Sidebar exposes the full-text index entry near the bottom.
    assert window._sidebar_index_button.text() == t("sidebar.index.link")
    assert "全文" in window._sidebar_index_button.toolTip()


def _tools_groups():
    from media_library.ui.main_window_chrome import TOOLS_GROUPS

    return TOOLS_GROUPS


def test_stage4_scan_status_label_only_running_or_error(qapp, ui2_window) -> None:
    window, _context = ui2_window
    assert window._scan_status_label.isHidden() is True

    window._set_scan_status_text("正在扫描 1 / 2")
    qapp.processEvents()
    assert window._scan_status_label.isHidden() is False
    assert window._scan_status_label.text() == "正在扫描 1 / 2"
    assert window._scan_status_label.toolTip() == "正在扫描 1 / 2"

    window._set_scan_status_text("")
    qapp.processEvents()
    assert window._scan_status_label.text() == ""
    assert window._scan_status_label.isHidden() is True


# --------------------------------------------------------------------------- filter chips


def test_stage4_filter_chips_remove_one_by_one_and_clear_all(qapp, ui2_window) -> None:
    window, context = ui2_window
    t = context.translator.tr
    rpg = context.tags.create_tag("RPG", "items")
    pc = context.tags.create_tag("PC", "items")

    state = LibraryFilterState(
        category="all",
        tags=(rpg.id, pc.id),
        rating_min=4,
        year_from=2024,
        creator="valve",
        availability="available",
        completion="finished",
    )
    window._apply_filter_state(state)
    window._after_tag_change()
    qapp.processEvents()

    bar = window._filter_chips_bar
    assert bar.isHidden() is False
    assert window._tag_filter_button.text() == t("filter.button_active", count=7)
    keys = [key for key, _label in bar.chips()]
    assert keys == [
        f"tag:{rpg.id}",
        f"tag:{pc.id}",
        "adv:rating",
        "adv:year",
        "adv:creator",
        "adv:availability",
        "adv:completion",
    ]
    rating_chip = bar.chip_for("adv:rating")
    assert rating_chip is not None
    assert rating_chip.text().startswith(t("filter.summary.rating", value=4))
    assert "×" in rating_chip.text()
    assert bar.clear_button.isHidden() is False

    # Removing one tag chip keeps the other six conditions active.
    tag_chip = bar.chip_for(f"tag:{rpg.id}")
    assert tag_chip is not None
    tag_chip.click()
    qapp.processEvents()
    assert window._selected_tag_ids == [pc.id]
    assert window._rating_min == 4
    assert bar.chip_for(f"tag:{rpg.id}") is None
    assert bar.chip_for(f"tag:{pc.id}") is not None
    assert window._tag_filter_button.text() == t("filter.button_active", count=6)

    # Removing an advanced chip clears only that advanced field.
    year_chip = bar.chip_for("adv:year")
    assert year_chip is not None
    year_chip.click()
    qapp.processEvents()
    assert window._year_from is None and window._year_to is None
    assert window._creator_query == "valve"
    assert window._completion_filter == "finished"
    assert bar.chip_for("adv:year") is None
    assert window._tag_filter_button.text() == t("filter.button_active", count=5)

    # A stale chip key is ignored without touching state.
    window._remove_filter_chip("tag:999999")
    window._remove_filter_chip("adv:does-not-exist")
    qapp.processEvents()
    assert window._tag_filter_button.text() == t("filter.button_active", count=5)

    # Clear-all resets every condition and hides the bar.
    bar.clear_button.click()
    qapp.processEvents()
    assert window._selected_tag_ids == []
    assert window._advanced_filter_active() is False
    assert bar.chips() == []
    assert bar.isHidden() is True
    assert window._tag_filter_button.text() == t("filter.button")


def test_stage4_tag_only_chips_and_tooltip_summaries(qapp, ui2_window) -> None:
    window, context = ui2_window
    t = context.translator.tr
    tag = context.tags.create_tag("RPG", "items")
    window._apply_filter_state(LibraryFilterState(category="all", tags=(tag.id,), tag_match="all"))
    window._after_tag_change()
    qapp.processEvents()
    bar = window._filter_chips_bar
    assert bar.isHidden() is False
    assert [key for key, _label in bar.chips()] == [f"tag:{tag.id}"]
    tooltip = window._tag_filter_button.toolTip()
    assert t("tag.filter.active_summary", mode=t("tag.filter.match_all"), tags="RPG") in tooltip
    # The chip label carries the tag name, not the raw id.
    chip = bar.chip_for(f"tag:{tag.id}")
    assert chip is not None and "RPG" in chip.text()
    chip.click()
    qapp.processEvents()
    assert bar.isHidden() is True
    assert window._selected_tag_ids == []


# --------------------------------------------------------------------------- selection bar


def test_stage4_selection_bar_actions_disabled_reasons_and_completion(qapp, ui2_window) -> None:
    window, context = ui2_window
    t = context.translator.tr

    assert window._selection_bar.isHidden() is True

    # Selecting a game: batch tags / collections / metadata available, no completion action.
    _select_row(qapp, window, _row_for_name(window, "Alpha"))
    bar = window._selection_bar
    assert bar.isHidden() is False
    assert bar.count_label.text() == t("selection.count", count=1)
    assert bar.tags_button.isEnabled() is True
    assert bar.collections_button.isEnabled() is True
    assert bar.metadata_button.isEnabled() is True
    assert bar.complete_button.isHidden() is True
    assert bar.clear_button.isEnabled() is True

    # The bar is anchored inside the library stack near its bottom edge.
    stack = window._stack
    geometry = bar.geometry()
    assert geometry.left() == 12
    assert geometry.width() == max(240, stack.width() - 24)
    assert geometry.bottom() <= stack.height() - 12
    assert geometry.bottom() >= stack.height() - 14
    assert bar.height() >= bar.height_for_width(geometry.width())
    # Narrower widths wrap buttons onto additional rows.
    assert bar.height_for_width(260) > bar.height_for_width(1200)

    # Bookmark view: the library-only selection bar stays hidden even with a
    # bookmark selected (bookmark deletion has its own grid-header action).
    window._clear_selection()
    window._nav_buttons["bookmarks"].click()
    qapp.processEvents()
    assert window._model.rowCount() == 1
    _select_row(qapp, window, 0)
    assert bar.isHidden() is True
    assert window._delete_bookmark_button.isEnabled() is True
    window._clear_selection()
    qapp.processEvents()
    assert bar.isHidden() is True
    assert window._selected_items() == []

    # Back to the library: batch finish toggles for tracked categories (videos).
    window._nav_buttons["all"].click()
    qapp.processEvents()
    _select_row(qapp, window, _row_for_name(window, "Clip.mp4"))
    assert bar.isHidden() is False
    assert bar.complete_button.isHidden() is False
    assert bar.complete_button.isEnabled() is True
    assert bar.complete_button.text() == t("selection.complete")

    clip = next(item for item in window._model.items() if item.name == "Clip.mp4")
    bar.complete_button.click()
    qapp.processEvents()
    assert context.playback_completion.is_completed(clip.id) is True
    assert bar.isHidden() is False
    assert bar.complete_button.text() == t("selection.uncomplete")

    bar.complete_button.click()
    qapp.processEvents()
    assert context.playback_completion.is_completed(clip.id) is False
    assert bar.complete_button.text() == t("selection.complete")


@pytest.mark.parametrize("language", ("zh_CN", "en", "ja"))
@pytest.mark.parametrize(
    ("width", "height"), ((1120, 680), (1280, 800)), ids=("1120x680", "1280x800")
)
def test_stage4_selection_bar_keeps_single_row_without_orphan(
    qapp, ui2_window, language: str, width: int, height: int
) -> None:
    """RV-21: every target language and default size keeps a 54 px single row."""
    window, _context = ui2_window
    assert window.set_language(language) is True
    qapp.processEvents()
    window.resize(width, height)
    qapp.processEvents()
    for name in ("Alpha", "Clip.mp4"):
        _select_row(qapp, window, _row_for_name(window, name))
        qapp.processEvents()
        bar = window._selection_bar
        assert bar.isHidden() is False
        assert bar.height_for_width(bar.width()) == 54
        assert bar.height() == 54
        visible = [
            bar.count_label,
            bar.tags_button,
            bar.collections_button,
            bar.metadata_button,
            bar.complete_button,
            bar.clear_button,
        ]
        visible = [widget for widget in visible if widget.isVisible()]
        assert bar.more_button.isVisible() == bool(bar._overflow_buttons)
        if bar.more_button.isVisible():
            visible.append(bar.more_button)
        assert bar.count_label in visible and bar.clear_button in visible
        for widget in visible:
            geometry = widget.geometry()
            assert geometry.top() >= 8
            assert geometry.bottom() < bar.height() - 8
        clear = bar.clear_button.geometry()
        assert clear.x() + clear.width() == bar.width() - 12
        for widget in visible:
            if widget is bar.clear_button:
                continue
            assert widget.geometry().right() < clear.left()
        bar_geometry = bar.geometry()
        assert bar_geometry.x() == 12
        assert bar_geometry.y() + bar_geometry.height() <= window._stack.height() - 12


def test_stage4_selection_bar_overflow_menu_reaches_hidden_actions(qapp, ui2_window) -> None:
    """RV-21: narrow widths move lower-priority actions into the More menu."""
    window, context = ui2_window
    t = context.translator.tr
    assert window.set_language("en") is True
    window.resize(1120, 680)
    qapp.processEvents()
    _select_row(qapp, window, _row_for_name(window, "Clip.mp4"))
    qapp.processEvents()
    bar = window._selection_bar
    assert bar.more_button.isVisible() is True
    assert bar.collections_button.isVisible() is False
    assert bar.metadata_button.isVisible() is False
    assert bar.complete_button.isVisible() is False
    clip = next(item for item in window._model.items() if item.name == "Clip.mp4")
    assert context.playback_completion.is_completed(clip.id) is False
    menu = bar._build_more_menu()
    try:
        actions = {action.text(): action for action in menu.actions()}
        assert set(actions) == {
            t("selection.collections"),
            t("selection.metadata"),
            t("selection.complete"),
        }
        assert actions[t("selection.collections")].isEnabled() is True
        assert actions[t("selection.collections")].toolTip() == t("selection.collections_tooltip")
        actions[t("selection.complete")].trigger()
        qapp.processEvents()
        assert context.playback_completion.is_completed(clip.id) is True
    finally:
        menu.deleteLater()
        qapp.processEvents()

    # Disabled reasons travel with the action into the overflow menu.
    bar.set_state(
        count=1,
        tags_enabled=True,
        tags_reason="",
        collections_enabled=True,
        collections_reason="",
        metadata_enabled=False,
        metadata_reason=t("selection.disabled.metadata"),
        complete_visible=True,
        complete_enabled=True,
        complete_reason="",
    )
    qapp.processEvents()
    menu = bar._build_more_menu()
    try:
        actions = {action.text(): action for action in menu.actions()}
        metadata = actions[t("selection.metadata")]
        assert metadata.isEnabled() is False
        assert metadata.toolTip() == t("selection.disabled.metadata")
    finally:
        menu.deleteLater()
        qapp.processEvents()


def test_stage4_selection_metadata_limit_and_collection_picker(
    qapp, ui2_window, monkeypatch
) -> None:
    window, context = ui2_window
    t = context.translator.tr
    record = context.collections.create_collection("合辑 A")
    _select_row(qapp, window, _row_for_name(window, "Alpha"))
    bar = window._selection_bar
    alpha = next(item for item in window._model.items() if item.name == "Alpha")

    # The bar's collection button opens the picker, adds the item, and reloads.
    opened: list[AddToCollectionDialog] = []

    def fake_exec(dialog: AddToCollectionDialog):
        opened.append(dialog)
        dialog._list.setCurrentRow(0)
        assert dialog._add_button.isEnabled() is True
        dialog._add_selected()
        return dialog.result()

    monkeypatch.setattr(AddToCollectionDialog, "exec", fake_exec)
    bar.collections_button.click()
    qapp.processEvents()
    assert len(opened) == 1
    dialog = opened[0]
    assert [item.id for item in dialog._items] == [alpha.id]
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.added_count == 1 and dialog.skipped_count == 0
    assert dialog.collection_id == record.id
    assert dialog.collection_name == "合辑 A"
    members = context.collections.list_members(record.id)
    assert [member.item_id for member in members] == [alpha.id]

    # Adding the same item again is reported as skipped / already present.
    duplicate = AddToCollectionDialog(context, [alpha], window)
    try:
        duplicate.show()
        qapp.processEvents()
        assert duplicate._add_button.isEnabled() is True
        duplicate._add_selected()
        assert duplicate.added_count == 0
        assert duplicate.result() == QDialog.DialogCode.Rejected
        assert t("collection_picker.status.already", count=1) == duplicate._status_label.text()
    finally:
        duplicate.close()
        duplicate.deleteLater()

    # Creating a new collection from the picker selects it and enables the action.
    picker = AddToCollectionDialog(context, [alpha], window)
    try:
        picker.show()
        qapp.processEvents()
        picker._new_name_edit.setText("")
        picker._create_collection()
        assert picker._status_label.text() != ""
        picker._new_name_edit.setText("新建合集")
        picker._create_collection()
        qapp.processEvents()
        selected = picker._selected_collection()
        assert selected is not None and selected.name == "新建合集"
        assert picker._add_button.isEnabled() is True
        picker._cancel_button.click()
        assert picker.result() == QDialog.DialogCode.Rejected
    finally:
        picker.close()
        picker.deleteLater()

    # More than 30 selected items disables batch metadata with a reason.
    window._list_view.selectionModel().clearSelection()
    for row in range(window._model.rowCount()):
        index = window._model.index(row, 0)
        window._list_view.selectionModel().select(
            index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        )
    window._update_selection_bar()
    qapp.processEvents()
    assert bar.count_label.text() == t("selection.count", count=3)
    assert bar.metadata_button.isEnabled() is True

    # A synthetic state check covers the disabled-reason contract at >30 items.
    bar.set_state(
        count=31,
        tags_enabled=True,
        collections_enabled=True,
        metadata_enabled=False,
        metadata_reason=t("selection.disabled.metadata"),
        complete_visible=True,
        complete_enabled=True,
    )
    assert bar.metadata_button.isEnabled() is False
    assert bar.metadata_button.accessibleDescription() == t("selection.disabled.metadata")
    assert bar.metadata_button.toolTip() == t("selection.disabled.metadata")


# --------------------------------------------------------------------------- search scope


def test_stage4_search_enter_filters_current_view_and_button_opens_fulltext(
    qapp, ui2_window, monkeypatch
) -> None:
    window, _context = ui2_window
    calls: list[str] = []
    monkeypatch.setattr(
        window, "_open_fulltext_search", lambda initial_query="": calls.append(initial_query)
    )

    window._search_input.setText("Alpha")
    qapp.processEvents()
    window._search_input.returnPressed.emit()
    qapp.processEvents()
    assert [item.name for item in window._model.items()] == ["Alpha"]
    assert calls == []  # Enter never jumps to full-text search.

    window._search_input.setText("")
    window._search_input.returnPressed.emit()
    qapp.processEvents()
    assert window._model.rowCount() == 3
    assert calls == []

    window._search_input.setText("Clip")
    qapp.processEvents()
    window._fulltext_search_button.click()
    qapp.processEvents()
    assert calls == ["Clip"]


# --------------------------------------------------------------------------- metadata sync entry


def test_stage4_metadata_health_dialog_hosts_dlsite_sync(qapp, ui2_window, monkeypatch) -> None:
    window, _context = ui2_window
    opened: list[MetadataHealthDialog] = []
    fetch_calls: list[str] = []
    monkeypatch.setattr(window, "_fetch_new_metadata", lambda: fetch_calls.append("new"))
    monkeypatch.setattr(window, "_retry_failed_metadata", lambda: fetch_calls.append("retry"))
    monkeypatch.setattr(
        window,
        "_fetch_all_metadata",
        lambda parent=None: fetch_calls.append(f"all:{parent is not None}"),
    )

    def fake_exec(dialog: MetadataHealthDialog):
        opened.append(dialog)
        dialog.fetch_new_requested.emit()
        dialog.fetch_all_requested.emit()
        dialog.retry_failed_requested.emit()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(MetadataHealthDialog, "exec", fake_exec)
    window._open_metadata_health_dialog()
    qapp.processEvents()
    assert len(opened) == 1
    dialog = opened[0]
    assert dialog._sync_host is window
    assert fetch_calls == ["new", "all:True", "retry"]
    # The sync frame only appears when online DLsite sync is enabled.
    assert dialog._sync_frame.isHidden() is True


# --------------------------------------------------------------------------- full-text index dialog


def test_stage4_fulltext_index_dialog_toggle_start_clear(qapp, ui2_window, monkeypatch) -> None:
    window, context = ui2_window
    t = context.translator.tr
    window.set_fulltext_search_enabled(False)
    qapp.processEvents()

    dialog = FullTextIndexDialog(context, window, window)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog._state_label.text().startswith(t("fulltext.index.disabled"))
        assert dialog._toggle_button.text() == t("fulltext.index.enable_button")
        assert dialog._start_button.isEnabled() is False
        assert dialog._rebuild_button.isEnabled() is False
        assert dialog._cancel_button.isEnabled() is False
        assert dialog._clear_button.isEnabled() is True
        assert dialog._progress_label.isHidden() is True
        assert dialog._progress_bar.isHidden() is True

        # Toggling on persists the setting, updates the search placeholder and enables runs.
        dialog._toggle_button.click()
        qapp.processEvents()
        # Enabling full-text search may start an automatic indexing job; the run
        # buttons are disabled while that job is active and re-enable once it settles.
        _settle(qapp, window)
        assert context.settings.fulltext_search_enabled is True
        assert window._search_input.placeholderText() == t("library.search.placeholder_fulltext")
        assert dialog._state_label.text().startswith(t("fulltext.index.enabled"))
        assert dialog._toggle_button.text() == t("fulltext.index.disable_button")
        assert dialog._start_button.isEnabled() is True
        assert dialog._rebuild_button.isEnabled() is True

        # Rebuild runs against the live host and the dialog refreshes from its signals.
        dialog._rebuild_button.click()
        qapp.processEvents()
        _settle(qapp, window)
        assert window.text_index_active() is False
        assert dialog._start_button.isEnabled() is True
        stats_text = dialog._stats_label.text()
        assert stats_text != ""
        assert stats_text != t("fulltext.index.unavailable")

        # Clearing asks for confirmation; "No" keeps the index, "Yes" clears it.
        clear_calls: list[bool] = []
        original_clear = window.clear_text_index
        monkeypatch.setattr(
            window, "clear_text_index", lambda: clear_calls.append(True) or original_clear()
        )
        monkeypatch.setattr(
            QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.No)
        )
        dialog._clear_button.click()
        qapp.processEvents()
        assert clear_calls == []

        monkeypatch.setattr(
            QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
        )
        dialog._clear_button.click()
        qapp.processEvents()
        assert clear_calls == [True]
        assert dialog._stats_label.text() in (
            t("fulltext.index.not_built"),
            t("fulltext.index.unavailable"),
        )
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_stage4_sidebar_index_button_opens_dialog(qapp, ui2_window, monkeypatch) -> None:
    window, _context = ui2_window
    opened: list[FullTextIndexDialog] = []
    monkeypatch.setattr(
        FullTextIndexDialog,
        "exec",
        lambda dialog: (opened.append(dialog), QDialog.DialogCode.Rejected)[1],
    )
    window._sidebar_index_button.click()
    qapp.processEvents()
    assert len(opened) == 1
    assert opened[0]._host is window


# --------------------------------------------------------------------------- activity panel


def test_stage4_activity_rows_meta_duration_summary_and_fallback_reason(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    t = context.translator.tr
    started = 1_700_000_000.0
    finished = started + 125.0
    failed = ActivityRecord(
        id="fail-1",
        kind="scan",
        title_key="activity.task.scan",
        status="failed",
        started_at=started,
        finished_at=finished,
        error="activity.error.future_unknown_key",
        can_retry=True,
    )
    succeeded = ActivityRecord(
        id="ok-1",
        kind="fingerprints",
        title_key="activity.task.fingerprints",
        status="succeeded",
        started_at=started,
        finished_at=started + 0.4,
    )
    store_path = tmp_path / "activity.json"
    assert ActivityStore(store_path).save([failed, succeeded]) is True
    service = ActivityService(store_path)
    # A live job creates the running record (loaded active rows are marked interrupted).
    service.observe(JobEvent(key="scan:ui2", kind="scan", event="queued"))
    service.observe(JobEvent(key="scan:ui2", kind="scan", event="started"))
    service.observe(JobEvent(key="scan:ui2", kind="scan", event="progress", done=2, total=4))
    active_record = service.active_records()[0]

    panel = ActivityPanelDialog(service, t)
    panel.show()
    qapp.processEvents()
    try:
        assert panel.summary_label.objectName() == "activitySummary"
        assert panel.summary_label.text() == t("activity.summary", active=1, recent=2, failed=1)

        running_row = panel.row_for(active_record.id)
        assert running_row is not None
        assert running_row.meta_label.objectName() == "activityRowMeta"
        assert running_row.meta_label.isHidden() is False
        assert "已运行" in running_row.meta_label.text()
        assert "秒" in running_row.meta_label.text()
        assert running_row.summary_label.isHidden() is True

        failed_row = panel.row_for("fail-1")
        assert failed_row is not None
        stamp = datetime.fromtimestamp(started).strftime("%Y.%m.%d %H:%M")
        duration = t("activity.duration.minutes", minutes=2, seconds=5)
        assert "2 分 5 秒" in duration
        assert failed_row.meta_label.text() == t("activity.meta", started=stamp, duration=duration)
        # Unknown sanitized keys fall back to the generic failure label, never the raw key.
        assert failed_row.summary_label.text() == t("activity.error.failed")
        assert "future_unknown_key" not in failed_row.summary_label.text()
        assert failed_row.summary_label.isHidden() is False

        ok_row = panel.row_for("ok-1")
        assert ok_row is not None
        assert duration not in ok_row.meta_label.text()
        assert ok_row.meta_label.text().endswith(t("activity.duration.seconds", seconds=0))

        log_dialog = ActivityLogDialog(service.record_for("fail-1"), t)
        try:
            log_text = log_dialog.text_view.toPlainText()
            assert f"{t('activity.field.duration')}: {duration}" in log_text
            assert f"{t('activity.field.error')}: {t('activity.error.failed')}" in log_text
        finally:
            log_dialog.close()
            log_dialog.deleteLater()

        # A record without a start time hides the meta line instead of showing "—".
        bare = ActivityRow(service, t, lambda _record: None)
        bare.update_record(ActivityRecord(id="bare", kind="scan", title_key="activity.task.scan"))
        assert bare.meta_label.isHidden() is True
    finally:
        panel.close()
        panel.deleteLater()
        qapp.processEvents()
