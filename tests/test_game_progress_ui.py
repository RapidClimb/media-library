"""N-12 F1/F2/F3 wiring: detail status, filters, badges, receipts and launch routing."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from media_library.app import bootstrap
from media_library.ui.main_window import MainWindow
from media_library.ui.tag_picker_dialog import TagFilterDialog


def _write(path: Path, data: bytes = b"MZ") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def game_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    for name in ("Alpha", "Beta", "Star Quest"):
        _write(home / "游戏" / name / f"{name.replace(' ', '')}.exe")
    context = bootstrap(home, console_log=False)
    context.library.scan(["games"])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home
    win._game_timer.stop()
    for active in list(win._active_games.values()):
        active.process.close_tracking()
    win._active_games.clear()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select(win: MainWindow, qapp, name: str):
    win._nav_buttons["games"].click()
    qapp.processEvents()
    items = win._model.items()
    row = next(index for index, item in enumerate(items) if item.name == name)
    win._list_view.setCurrentIndex(win._model.index(row, 0))
    qapp.processEvents()
    return win._model.item(row)


def test_game_detail_progress_combo_receipt_undo_badges_and_languages(
    qapp, game_window, monkeypatch
) -> None:
    win, context, _home = game_window
    t = context.translator.tr
    bar = win._receipt_bar
    item = _select(win, qapp, "Star Quest")
    combo = win._game_progress_combo
    field = win._detail_field_widgets["game_progress"]
    assert field.isHidden() is False
    assert combo.isEnabled() is True
    assert combo.currentData() is None
    assert win._detail_values["game_progress"].text() == t("game.progress.unset")
    assert win._game_fullscreen_button.isHidden() is False
    assert win._game_fullscreen_button.text() == "大屏模式"

    cleared_index = combo.findData("cleared")
    assert cleared_index >= 0
    combo.setCurrentIndex(cleared_index)
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) == "cleared"
    assert combo.currentData() == "cleared"
    detail_text = win._detail_values["game_progress"].text()
    assert "已通关" in detail_text and "更新于" in detail_text
    assert bar.isHidden() is False
    assert bar._action_label.text() == t("receipt.action.game_progress_set_cleared")
    assert bar._undo_button.isEnabled() is True
    model_item = next(entry for entry in win._model.items() if entry.id == item.id)
    assert model_item.badges[0] == "已通关"

    bar._undo_button.click()
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) is None
    assert combo.currentData() is None
    assert win._detail_values["game_progress"].text() == t("game.progress.unset")
    model_item = next(entry for entry in win._model.items() if entry.id == item.id)
    assert "已通关" not in model_item.badges

    # Latest-only: undo restores the immediately previous status.
    combo.setCurrentIndex(combo.findData("planned"))
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) == "planned"
    combo.setCurrentIndex(combo.findData("completed"))
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) == "completed"
    assert bar._action_label.text() == t("receipt.action.game_progress_set_completed")
    bar._undo_button.click()
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) == "planned"
    assert combo.currentData() == "planned"

    # Clear through the combo is undoable too.
    combo.setCurrentIndex(combo.findData(None))
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) is None
    assert bar._action_label.text() == t("receipt.action.game_progress_clear")
    bar._undo_button.click()
    qapp.processEvents()
    assert context.game_progress.status_for(item.id) == "planned"

    # Non-game items hide the game progress field.
    _select(win, qapp, "Star Quest")
    assert win._game_fullscreen_button.isHidden() is False
    for language, key_text, button_text, status_text in (
        ("en", "Game status", "Big screen mode", "Planned"),
        ("ja", "ゲームの進行状況", "大画面表示", "予定"),
    ):
        assert win.set_language(language) is True
        qapp.processEvents()
        assert win._detail_key_labels["game_progress"].text() == key_text
        assert win._game_fullscreen_button.text() == button_text
        assert combo.currentData() == "planned"
        assert combo.currentText() == status_text
    assert win.set_language("zh_CN") is True
    qapp.processEvents()

    warnings: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    win._set_game_progress_status(item, "bogus")
    qapp.processEvents()
    assert len(warnings) == 1
    assert warnings[0][1] == "无法更新游戏状态"
    assert warnings[0][2] == "不支持的游戏状态。"
    assert combo.currentData() == "planned"


def test_game_progress_filter_sort_chips_and_controller_query(qapp, game_window) -> None:
    win, context, _home = game_window
    items = {item.name: item for item in context.library.list_items("games")}
    context.game_progress.set_status(items["Star Quest"].id, "cleared")
    context.game_progress.set_status(items["Alpha"].id, "planned")
    context.games.record_session(
        items["Beta"].id,
        "2026-12-23T10:00:00+00:00",
        "2026-12-23T10:01:00+00:00",
        60.0,
        "Beta.exe",
        0,
    )
    win._nav_buttons["games"].click()
    qapp.processEvents()

    win._game_status_filter = "cleared"
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    assert [item.name for item in win._model.items()] == ["Star Quest"]
    assert win._advanced_filter_count() >= 1
    assert "游戏状态：已通关" in win._advanced_summary()
    chips = dict(win._advanced_filter_chips())
    assert chips.get("adv:game_status") == "游戏状态：已通关"

    # The Qt-free controller snapshot must forward game_status to the library query.
    request = win._build_catalog_query(generation=1, preserve_selection=False)
    assert request.game_status == "cleared"
    page_items, total = win._catalog_ctl.query_page(request)
    assert [item.name for item in page_items] == ["Star Quest"]
    assert total == 1

    win._remove_filter_chip("adv:game_status")
    qapp.processEvents()
    assert win._game_status_filter == "all"
    assert {item.name for item in win._model.items()} == {"Alpha", "Beta", "Star Quest"}

    # New sort choices are exposed in the sort menu and route through the catalog.
    sort_keys = [win._sort_combo.itemData(i) for i in range(win._sort_combo.count())]
    assert "game_status" in sort_keys and "game_recent" in sort_keys
    win._sort_combo.setCurrentIndex(win._sort_combo.findData("game_status"))
    qapp.processEvents()
    assert win._sort_key == "game_status"
    assert [item.name for item in win._model.items()] == ["Alpha", "Star Quest", "Beta"]
    win._sort_combo.setCurrentIndex(win._sort_combo.findData("game_recent"))
    qapp.processEvents()
    assert win._sort_key == "game_recent"
    assert [item.name for item in win._model.items()] == ["Beta", "Alpha", "Star Quest"]
    win._sort_combo.setCurrentIndex(win._sort_combo.findData("title"))
    qapp.processEvents()


def test_f1_mixed_collection_game_launch_routes_through_main_window(
    qapp, game_window, monkeypatch
) -> None:
    win, context, _home = game_window
    game_item = next(
        item for item in context.library.list_items("games") if item.name == "Star Quest"
    )
    collection = context.mixed.create_collection("混合")
    assert context.mixed.add_library_items(collection.id, [game_item.id]) == 1
    context.mixed.scan()
    workspace = win._collections_workspace
    mixed_page = workspace.mixed_page
    mixed_page.open_collection(collection.id)
    qapp.processEvents()
    game_key = next(
        key for key, member in mixed_page._members.items() if member.category == "games"
    )
    launched: list[object] = []
    managed_calls: list[object] = []
    monkeypatch.setattr(win, "_launch_game_item", lambda item: launched.append(item))
    monkeypatch.setattr(mixed_page, "_launch_managed", lambda member: managed_calls.append(member))
    mixed_page._activate_card(game_key)
    qapp.processEvents()
    assert [item.id for item in launched] == [game_item.id]
    assert managed_calls == []


def test_f3_detail_button_opens_fullscreen_dialog_with_all_games(
    qapp, game_window, monkeypatch
) -> None:
    win, context, _home = game_window
    _select(win, qapp, "Star Quest")
    calls: list[tuple] = []
    instances: list[object] = []

    class FakeDialog:
        def __init__(self, context_arg, items, parent, **kwargs):
            calls.append((context_arg, list(items), parent, kwargs))
            self.shown_fullscreen = False
            self.executed = False
            instances.append(self)

        def showFullScreen(self):  # noqa: N802 - Qt method name
            self.shown_fullscreen = True

        def exec(self):
            self.executed = True
            return 0

    monkeypatch.setattr("media_library.ui.main_window_games.GameFullscreenDialog", FakeDialog)
    win._game_fullscreen_button.click()
    qapp.processEvents()
    assert len(calls) == 1
    dialog_context, items, parent, kwargs = calls[0]
    assert dialog_context is context
    assert parent is win
    assert {item.name for item in items} == {"Alpha", "Beta", "Star Quest"}
    assert callable(kwargs["launch_callback"])
    assert callable(kwargs["is_active"])
    # The active predicate must read live window state, not a launch-time snapshot.
    target = next(item for item in items if item.name == "Star Quest")
    assert kwargs["is_active"](target.id) is False
    win._active_games[target.id] = object()
    try:
        assert kwargs["is_active"](target.id) is True
    finally:
        win._active_games.pop(target.id, None)
    assert len(instances) == 1
    assert instances[0].shown_fullscreen is True
    assert instances[0].executed is True


def test_tag_filter_dialog_game_status_field_round_trip(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    dialog = TagFilterDialog(context, advanced={"game_status": "cleared"})
    t = context.translator.tr
    try:
        dialog.show()
        qapp.processEvents()
        combo = dialog._game_status_combo
        assert combo in dialog._advanced_widgets
        assert combo.currentData() == "cleared"
        assert dialog.game_status == "cleared"
        assert combo.accessibleName() == t("game.progress.key")
        labels = [combo.itemText(i) for i in range(combo.count())]
        assert labels == [
            t("filter.game_status.all"),
            t("filter.game_status.unset"),
            t("game.progress.status.in_progress"),
            t("game.progress.status.cleared"),
            t("game.progress.status.completed"),
            t("game.progress.status.dropped"),
            t("game.progress.status.planned"),
        ]
        combo.setCurrentIndex(combo.findData("unset"))
        dialog._apply()
        assert dialog.game_status == "unset"
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    invalid = TagFilterDialog(context, advanced={"game_status": "bogus"})
    try:
        assert invalid.game_status == "all"
        assert invalid._game_status_combo.currentData() == "all"
        invalid._game_status_combo.setCurrentIndex(invalid._game_status_combo.findData("completed"))
        invalid._clear_checks()
        assert invalid._game_status_combo.currentData() == "all"
        invalid._apply()
        assert invalid.game_status == "all"
    finally:
        invalid.close()
        invalid.deleteLater()
        qapp.processEvents()
