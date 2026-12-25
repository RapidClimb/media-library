"""Stage 6 regressions: shared commands, Endfield menus, palette, help and workspace."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog
from ui_layout_audit import audit_layout, format_findings

from media_library.app import bootstrap
from media_library.ui.collections_dialog import CollectionItemPickerDialog
from media_library.ui.command_palette import (
    KIND_COMMAND,
    KIND_HEADER,
    ROLE_KIND,
    ROLE_RESOLUTION,
    CommandPaletteDialog,
)
from media_library.ui.command_registry import (
    SURFACE_CARD,
    SURFACE_DETAIL,
    SURFACE_FILTERS,
    SURFACE_HELP,
    SURFACE_NAV,
    SURFACE_PALETTE,
    SURFACE_TOOLS,
    CommandContext,
    CommandRegistry,
    CommandSpec,
)
from media_library.ui.endfield_menu import EndfieldMenu
from media_library.ui.main_window import MIXED_VIEW, NAV_ENTRIES, MainWindow
from media_library.ui.main_window_commands import TOOL_COMMANDS
from media_library.ui.shortcut_help_dialog import ShortcutHelpDialog


def _fake_tr(table: dict[str, str]):
    def tr(key: str, **kwargs) -> str:
        text = table.get(key, key)
        return text.format(**kwargs) if kwargs else text

    return tr


# ---------------------------------------------------------------------- registry


def test_command_registry_resolves_groups_search_and_destructive_filter() -> None:
    tr = _fake_tr(
        {
            "cmd.open": "Open",
            "cmd.delete": "Delete",
            "cmd.off": "Offline action",
            "cmd.dyn": "Dynamic",
            "kw.open": "file folder",
            "kw.delete": "file remove",
            "reason.off": "needs an item",
            "command.group.navigation": "Navigation",
            "command.group.library": "Library",
            "command.group.organize": "Organize",
        }
    )
    registry = CommandRegistry(tr)
    calls: list[object] = []
    registry.extend(
        [
            CommandSpec(
                id="a.open",
                title_key="cmd.open",
                group="library",
                action=lambda ctx: calls.append(ctx.item),
                shortcut="Ctrl+O",
                keywords=("launch",),
                keyword_keys=("kw.open",),
                surfaces=frozenset({SURFACE_PALETTE, SURFACE_CARD}),
            ),
            CommandSpec(
                id="a.delete",
                title_key="cmd.delete",
                group="organize",
                destructive=True,
                keyword_keys=("kw.delete",),
                surfaces=frozenset({SURFACE_PALETTE}),
            ),
            CommandSpec(
                id="a.off",
                title_key="cmd.off",
                group="library",
                surfaces=frozenset({SURFACE_PALETTE}),
                enabled=lambda _ctx: False,
                disabled_reason_key="reason.off",
            ),
            CommandSpec(
                id="a.dyn",
                title_key="cmd.dyn",
                group="navigation",
                surfaces=frozenset({SURFACE_PALETTE}),
                enabled=lambda _ctx: False,
                disabled_reason=lambda _ctx: "dynamic reason",
                checked=lambda _ctx: True,
                title=lambda ctx: f"Item {ctx.item}",
            ),
        ]
    )
    with pytest.raises(ValueError):
        registry.register(CommandSpec(id="a.open", title_key="cmd.open", group="library"))

    assert [spec.id for spec in registry.specs(SURFACE_PALETTE)] == [
        "a.dyn",
        "a.open",
        "a.off",
        "a.delete",
    ]
    assert registry.specs(SURFACE_CARD) == [registry.require("a.open")]
    assert [
        (group, [spec.id for spec in specs]) for group, specs in registry.grouped(SURFACE_PALETTE)
    ] == [
        ("navigation", ["a.dyn"]),
        ("library", ["a.open", "a.off"]),
        ("organize", ["a.delete"]),
    ]
    assert registry.group_label("library") == "Library"
    assert registry.get("missing") is None
    with pytest.raises(KeyError):
        registry.require("missing")

    off = registry.resolve(registry.require("a.off"))
    assert off.enabled is False
    assert off.reason == "needs an item"
    assert off.checked is False
    dyn = registry.resolve(registry.require("a.dyn"), CommandContext(item="X"))
    assert dyn.title == "Item X"
    assert dyn.enabled is False
    assert dyn.reason == "dynamic reason"
    assert dyn.checked is True

    # Search is multi-token AND across localized title, keywords and ids, and
    # never exposes destructive commands.
    assert [r.spec.id for r in registry.search("FILE launch")] == ["a.open"]
    assert [r.spec.id for r in registry.search("open", surface=SURFACE_PALETTE)] == ["a.open"]
    assert registry.search("delete") == []
    assert registry.search("remove") == []
    assert registry.search("zzz-no-match") == []
    registry.require("a.open").action(CommandContext(item=7))
    assert calls == [7]


# ---------------------------------------------------------------------- EndfieldMenu


def test_endfield_menu_uses_registry_resolution_and_state(qapp) -> None:
    tr = _fake_tr(
        {
            "cmd.fav": "Favorite",
            "cmd.off": "Offline",
            "reason.off": "not available now",
            "command.group.library": "Library",
        }
    )
    registry = CommandRegistry(tr)
    triggered: list[object] = []
    registry.register(
        CommandSpec(
            id="item.fav",
            title_key="cmd.fav",
            group="library",
            shortcut="Ctrl+B",
            surfaces=frozenset({SURFACE_CARD}),
            checked=lambda _ctx: True,
            action=lambda ctx: triggered.append(ctx.item),
        )
    )
    registry.register(
        CommandSpec(
            id="item.off",
            title_key="cmd.off",
            group="library",
            surfaces=frozenset({SURFACE_CARD}),
            enabled=lambda _ctx: False,
            disabled_reason_key="reason.off",
        )
    )
    menu = EndfieldMenu()
    assert isinstance(menu, EndfieldMenu)
    assert menu.objectName() == "endfieldMenu"
    assert menu.styleSheet() == ""

    header = menu.add_header("Library")
    assert header.isSeparator()
    fav = menu.add_command(registry, registry.require("item.fav"), context=CommandContext(item="X"))
    assert fav.text() == "Favorite"
    assert fav.isCheckable() is True
    assert fav.isChecked() is True
    assert fav.shortcut() == QKeySequence("Ctrl+B")
    assert fav.data() == "item.fav"
    off = menu.add_command(registry, registry.require("item.off"), context=CommandContext(item="X"))
    assert off.isEnabled() is False
    assert off.toolTip() == "not available now"
    assert off.statusTip() == "not available now"
    note = menu.add_disabled_note("Nothing else")
    assert note.isEnabled() is False
    assert menu.actions() == [header, fav, off, note]

    fav.trigger()
    off.trigger()
    assert triggered == ["X"]


# ---------------------------------------------------------------------- window fixture


@pytest.fixture
def stage6_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False, online_metadata=False)
    library_root = tmp_path / "library"
    files = (
        ("games", "Alpha", "Alpha/Game.exe"),
        ("videos", "Clip", "Clip/video.mp4"),
        ("images", "Album", "Album/pic.png"),
    )
    for category, _name, relative in files:
        path = library_root / category / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        context.library.add_root(category, library_root / category)
    context.library.scan()
    items = list(context.library.list_items("all"))
    game_item = next(item for item in items if item.category == "games")
    video_item = next(item for item in items if item.category == "videos")
    image_item = next(item for item in items if item.category == "images")
    first_collection = context.collections.create_collection("收藏一")
    context.collections.add_items(first_collection.id, [game_item.id, image_item.id])
    context.collections.create_collection("收藏二")
    mixed = context.mixed.create_collection("混合主题")
    context.mixed.add_library_items(mixed.id, [game_item.id, video_item.id])

    win = MainWindow(context)
    win.resize(1120, 680)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True

    yield SimpleNamespace(
        win=win,
        context=context,
        game_item=game_item,
        video_item=video_item,
        image_item=image_item,
        collection=first_collection,
        mixed=mixed,
    )
    win.close()
    win.deleteLater()
    qapp.processEvents()


# ---------------------------------------------------------------------- window wiring


def test_main_window_registers_shared_commands_and_shortcuts(stage6_window) -> None:
    win: MainWindow = stage6_window.win
    registry: CommandRegistry = win._commands

    nav_specs = [spec for spec in registry.specs(SURFACE_NAV) if spec.shortcut]
    assert len(nav_specs) == 14
    for index, category in enumerate(NAV_ENTRIES, start=1):
        spec = registry.require(f"nav.{category}")
        assert spec.shortcut == f"Ctrl+{index}"
        assert SURFACE_NAV in spec.surfaces
        button = win._nav_buttons[category]
        assert f"Ctrl+{index}" in button.toolTip()

    for command_id, shortcut in (
        ("nav.focus_search", "Ctrl+F"),
        ("nav.settings", "Ctrl+,"),
        ("nav.command_palette", "Ctrl+K"),
        ("nav.shortcut_help", "F1"),
        ("library.scan", "F5"),
    ):
        assert registry.require(command_id).shortcut == shortcut
    assert "Ctrl+K" in win._tools_button.toolTip()
    assert "F1" in win._tools_button.toolTip()
    assert "命令面板" in win._tools_button.toolTip()
    assert "快捷键帮助" in win._tools_button.toolTip()

    assert [spec.id for spec in registry.specs(SURFACE_TOOLS)] == [
        f"tools.{meta.key}" for meta in TOOL_COMMANDS
    ]
    assert len(registry.specs(SURFACE_TOOLS)) == 10

    item_ids = [spec.id for spec in registry.specs(SURFACE_CARD)]
    assert item_ids == [
        "item.primary",
        "item.open_folder",
        "item.copy_path",
        "item.favorite",
        "item.add_collection",
        "item.tags",
        "item.completion",
    ]
    assert [spec.id for spec in registry.specs(SURFACE_DETAIL)] == item_ids
    for spec in registry.specs(SURFACE_CARD):
        assert spec.destructive is False
        assert SURFACE_PALETTE in spec.surfaces
        assert spec.enabled is not None
    assert registry.require("filters.save_current").surfaces >= frozenset({SURFACE_FILTERS})

    # Tool action labels and disabled state stay synchronized with the registry.
    assert win._manage_action.text() == "管理目录…"
    assert win._tools_section_actions["ingest"].text() == "入库"
    assert win._tools_section_actions["maintain"].text() == "资料与维护"
    assert win._tools_section_actions["find"].text() == "查找与阅读"
    for action in win._tool_actions_by_key.values():
        assert action.isEnabled() is True


def test_card_and_detail_menus_share_ids_state_and_actions(stage6_window, qapp) -> None:
    win: MainWindow = stage6_window.win
    context = stage6_window.context
    item = stage6_window.video_item

    card_menu = win._build_item_command_menu(SURFACE_CARD, item)
    detail_menu = win._build_item_command_menu(SURFACE_DETAIL, item)
    assert isinstance(card_menu, EndfieldMenu)
    assert isinstance(detail_menu, EndfieldMenu)

    def headers(menu: EndfieldMenu) -> list[str]:
        return [action.text() for action in menu.actions() if action.isSeparator()]

    def commands(menu: EndfieldMenu):
        return [action for action in menu.actions() if not action.isSeparator()]

    assert headers(card_menu) == ["馆藏操作", "整理", "阅读 / 播放"]
    assert headers(detail_menu) == headers(card_menu)
    card_actions = commands(card_menu)
    detail_actions = commands(detail_menu)
    expected_ids = [
        "item.primary",
        "item.open_folder",
        "item.copy_path",
        "item.favorite",
        "item.add_collection",
        "item.tags",
        "item.completion",
    ]
    assert [action.data() for action in card_actions] == expected_ids
    assert [action.data() for action in detail_actions] == expected_ids
    assert [action.text() for action in card_actions] == [
        action.text() for action in detail_actions
    ]
    assert all("删除" not in action.text() for action in card_actions)
    favorite = next(action for action in card_actions if action.data() == "item.favorite")
    completion = next(action for action in detail_actions if action.data() == "item.completion")
    assert favorite.isCheckable() is True and favorite.isChecked() is False
    assert completion.isCheckable() is True and completion.isChecked() is False

    favorite.trigger()
    qapp.processEvents()
    updated = next(i for i in context.library.list_items("all") if i.id == item.id)
    assert updated.is_favorite is True
    fresh_card = win._build_item_command_menu(SURFACE_CARD, updated)
    fresh_detail = win._build_item_command_menu(SURFACE_DETAIL, updated)
    fresh_fav_card = next(
        action for action in commands(fresh_card) if action.data() == "item.favorite"
    )
    fresh_fav_detail = next(
        action for action in commands(fresh_detail) if action.data() == "item.favorite"
    )
    assert fresh_fav_card.isChecked() is True
    assert fresh_fav_detail.isChecked() is True
    assert fresh_fav_card.text() == fresh_fav_detail.text() != favorite.text()

    completion.trigger()
    qapp.processEvents()
    assert context.playback_completion.is_completed(item.id) is True
    fresh_completion = next(
        action
        for action in commands(win._build_item_command_menu(SURFACE_DETAIL, updated))
        if action.data() == "item.completion"
    )
    assert fresh_completion.isChecked() is True
    assert fresh_completion.text() != completion.text()

    # The detail "more" button opens the same detail-surface menu for the item.
    assert win._more_button.text() == "更多"
    assert "更多操作" in win._more_button.toolTip()
    seen: list[tuple[str, object]] = []
    original_builder = win._build_item_command_menu

    def capture(surface, it):
        seen.append((surface, it))
        return original_builder(surface, it)

    win._build_item_command_menu = capture  # type: ignore[method-assign]
    win._current_item = updated
    original_exec = EndfieldMenu.exec
    EndfieldMenu.exec = lambda self, *args, **kwargs: None  # type: ignore[method-assign]
    try:
        win._show_detail_more_menu()
    finally:
        EndfieldMenu.exec = original_exec  # type: ignore[method-assign]
        win._build_item_command_menu = original_builder  # type: ignore[method-assign]
    assert seen == [(SURFACE_DETAIL, updated)]


# ---------------------------------------------------------------------- palette / help


def test_command_palette_search_keyboard_and_execution(stage6_window, qapp) -> None:
    win: MainWindow = stage6_window.win
    executed: list[tuple[str, CommandContext]] = []
    dialog = CommandPaletteDialog(
        win._commands,
        win._t,
        context=CommandContext(item=None, source=SURFACE_PALETTE),
        on_execute=lambda resolution, ctx: executed.append((resolution.spec.id, ctx)),
        parent=win,
    )
    dialog.show()
    qapp.processEvents()
    try:
        visible = dialog.visible_resolutions()
        ids = [resolution.spec.id for resolution in visible]
        assert "nav.all" in ids
        assert "item.favorite" in ids
        assert "tools.reader" in ids
        assert "filters.save_current" in ids
        assert len(ids) == len(set(ids))
        assert dialog.list_widget.count() == len(visible) + sum(
            1
            for index in range(dialog.list_widget.count())
            if dialog.list_widget.item(index).data(ROLE_KIND) == KIND_HEADER
        )
        assert dialog.current_resolution() is not None
        assert dialog.current_resolution().spec.id == "nav.all"

        # Group headers are never selectable; Down moves to a command row.
        first_row = dialog.list_widget.currentRow()
        assert dialog.list_widget.item(first_row).data(ROLE_KIND) == KIND_COMMAND
        QTest.keyClick(dialog.list_widget, Qt.Key.Key_Down)
        qapp.processEvents()
        second_row = dialog.list_widget.currentRow()
        assert second_row > first_row
        assert dialog.list_widget.item(second_row).data(ROLE_KIND) == KIND_COMMAND
        assert isinstance(dialog.current_resolution(), object)

        # Searching uses the registry's localized titles and keywords.
        dialog.set_query("喜欢")
        qapp.processEvents()
        favorite_results = dialog.visible_resolutions()
        assert [resolution.spec.id for resolution in favorite_results] == ["item.favorite"]
        dialog.set_query("收藏")
        qapp.processEvents()
        assert [resolution.spec.id for resolution in dialog.visible_resolutions()] == [
            "item.favorite",
            "item.add_collection",
        ]

        dialog.set_query("no-such-command-xyz")
        qapp.processEvents()
        assert dialog.visible_resolutions() == []
        assert dialog.current_resolution() is None
        assert dialog.list_widget.count() == 1
        assert dialog.list_widget.item(0).data(ROLE_KIND) == "empty"
        assert dialog.status_label.text() == "↑↓ 选择 / Enter 执行 / Esc 关闭"

        dialog.set_query("")
        qapp.processEvents()
        assert dialog.current_resolution() is not None
        assert dialog.current_resolution().spec.id == "nav.all"
        QTest.keyClick(dialog.list_widget, Qt.Key.Key_Return)
        qapp.processEvents()
        assert len(executed) == 1
        assert executed[0][0] == "nav.all"
        assert dialog.result() == int(QDialog.DialogCode.Accepted)
    finally:
        dialog.close()

    # Escape closes without executing.
    closed: list[tuple[str, CommandContext]] = []
    escape_dialog = CommandPaletteDialog(
        win._commands,
        win._t,
        on_execute=lambda resolution, ctx: closed.append((resolution.spec.id, ctx)),
        parent=win,
    )
    escape_dialog.show()
    qapp.processEvents()
    QTest.keyClick(escape_dialog.list_widget, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert closed == []
    assert escape_dialog.isVisible() is False
    escape_dialog.close()


def test_command_palette_shows_disabled_reason_and_skips_destructive(stage6_window, qapp) -> None:
    win: MainWindow = stage6_window.win
    win._nav_buttons[MIXED_VIEW].click()
    qapp.processEvents()

    dialog = CommandPaletteDialog(win._commands, win._t, parent=win)
    dialog.show()
    qapp.processEvents()
    try:
        dialog.set_query("筛选")
        qapp.processEvents()
        results = dialog.visible_resolutions()
        target = next(r for r in results if r.spec.id == "filters.save_current")
        assert target.enabled is False
        row = next(
            index
            for index in range(dialog.list_widget.count())
            if (
                dialog.list_widget.item(index).data(ROLE_RESOLUTION) is not None
                and dialog.list_widget.item(index).data(ROLE_RESOLUTION).spec.id
                == "filters.save_current"
            )
        )
        dialog.list_widget.setCurrentRow(row)
        qapp.processEvents()
        assert dialog.status_label.text() == "不可用：当前视图不支持保存筛选方案"
        assert dialog._activate_current() is False
        assert dialog.isVisible() is True
    finally:
        dialog.close()

    # A destructive registry entry is filtered out of palette search.
    tr = _fake_tr({"cmd.del": "Delete forever", "cmd.ok": "Safe action"})
    registry = CommandRegistry(tr)
    registry.extend(
        [
            CommandSpec(
                id="x.safe",
                title_key="cmd.ok",
                group="library",
                surfaces=frozenset({SURFACE_PALETTE}),
            ),
            CommandSpec(
                id="x.delete",
                title_key="cmd.del",
                group="library",
                destructive=True,
                surfaces=frozenset({SURFACE_PALETTE}),
            ),
        ]
    )
    local = CommandPaletteDialog(registry, tr, parent=win)
    local.show()
    qapp.processEvents()
    try:
        assert [r.spec.id for r in local.visible_resolutions()] == ["x.safe"]
        local.set_query("Delete forever")
        qapp.processEvents()
        assert local.visible_resolutions() == []
    finally:
        local.close()


def test_shortcut_help_uses_registry_grouped_order(stage6_window, qapp) -> None:
    win: MainWindow = stage6_window.win
    registry: CommandRegistry = win._commands
    dialog = ShortcutHelpDialog(registry, win._t, win, parent=win)
    dialog.show()
    qapp.processEvents()
    try:
        expected_groups: list[str] = []
        expected_rows: list[tuple[str, str, str]] = []
        for group, specs in registry.grouped(SURFACE_HELP):
            entries = [spec for spec in specs if spec.shortcut]
            if not entries:
                continue
            expected_groups.append(group)
            for spec in entries:
                resolution = registry.resolve(spec)
                expected_rows.append((group, resolution.title, spec.shortcut))
        assert dialog.groups() == expected_groups
        assert dialog.shortcut_rows() == expected_rows
        assert dialog.tree.topLevelItemCount() == len(expected_groups)
        for top_index, group in enumerate(expected_groups):
            top = dialog.tree.topLevelItem(top_index)
            assert top.text(0) == registry.group_label(group)
            children = [top.child(i) for i in range(top.childCount())]
            group_rows = [row for row in expected_rows if row[0] == group]
            assert [(child.text(0), child.text(1)) for child in children] == [
                (title, shortcut) for _group, title, shortcut in group_rows
            ]
        shortcuts = dialog.rendered_shortcuts()
        for shortcut in (
            "Ctrl+1",
            "Ctrl+9",
            "Ctrl+F",
            "Ctrl+,",
            "Ctrl+K",
            "F1",
            "F5",
            "Space",
            "Esc",
        ):
            assert shortcut in shortcuts
        assert len(shortcuts) == len(set(shortcuts))
        assert dialog.tree.columnWidth(1) >= 80
        assert dialog.tree.currentItem() is None

        win.set_language("en")
        qapp.processEvents()
        english = ShortcutHelpDialog(registry, win._t, win, parent=win)
        try:
            assert english.rendered_shortcuts() == shortcuts
            assert (
                english.shortcut_rows()[0][1] == registry.resolve(registry.require("nav.all")).title
            )
        finally:
            english.close()
    finally:
        dialog.close()


# ---------------------------------------------------------------------- workspace


def test_collections_workspace_tabs_embedded_operations_receipt_and_layout(
    stage6_window, qapp, monkeypatch
) -> None:
    win: MainWindow = stage6_window.win
    qapp.processEvents()
    assert win._collections_workspace_instance is None
    win._nav_buttons[MIXED_VIEW].click()
    qapp.processEvents()
    ws = win._collections_workspace
    panel = ws.virtual_panel

    assert win._stack.currentWidget() is ws
    assert ws.current_tab == "virtual"
    assert panel.objectName() == "collectionsWorkspacePanel"
    assert panel._header is None
    assert panel.collection_count == 2
    assert win._results_label.text() == "共 2 个合集"
    assert ws._virtual_tab_button.isChecked() is True
    assert ws._mixed_tab_button.isChecked() is False
    assert ws._virtual_tab_button.text() == "虚拟合集"
    assert ws._mixed_tab_button.text() == "混合合集"
    # The full-width workspace hides the detail dossier and its toggle.
    assert win._detail_panel.isVisible() is False
    assert win._detail_toggle_button.isVisible() is False

    changes: list[int] = []
    tab_events: list[str] = []
    ws.contentChanged.connect(lambda: changes.append(1))
    ws.tabChanged.connect(lambda tab: tab_events.append(tab))
    panel._new_name_edit.setText("第三合集")
    panel._create_button.click()
    qapp.processEvents()
    assert panel.collection_count == 3
    assert ws.result_count == 3
    assert win._results_label.text() == "共 3 个合集"
    assert changes

    ws._mixed_tab_button.click()
    qapp.processEvents()
    assert ws.current_tab == "mixed"
    assert ws._stack.currentWidget() is ws.mixed_page
    assert win._stack.currentWidget() is ws
    assert ws.result_count == ws.mixed_page.card_count == 1
    assert win._results_label.text() == "共 1 个条目"
    assert win._detail_panel.isVisible() is False
    assert tab_events[-1] == "mixed"

    ws._virtual_tab_button.click()
    qapp.processEvents()
    assert ws.current_tab == "virtual"
    assert ws._stack.currentWidget() is panel
    assert win._results_label.text() == "共 3 个合集"
    assert tab_events[-1] == "virtual"

    ws.open_mixed(stage6_window.mixed.id)
    qapp.processEvents()
    assert ws.current_tab == "mixed"
    assert ws.mixed_page.current_collection_id == stage6_window.mixed.id
    ws.open_virtual(stage6_window.collection.id)
    qapp.processEvents()
    assert ws.current_tab == "virtual"
    assert panel.current_collection_id == stage6_window.collection.id

    # Embedded member changes still produce an undo receipt for the window.
    picker_calls: list[CollectionItemPickerDialog] = []

    def fake_picker_exec(picker):
        picker_calls.append(picker)
        target = stage6_window.video_item.id
        for row in range(picker._items_list.count()):
            entry = picker._items_list.item(row)
            if entry.data(Qt.ItemDataRole.UserRole) == target:
                entry.setCheckState(Qt.CheckState.Checked)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(CollectionItemPickerDialog, "exec", fake_picker_exec)
    receipts: list[object] = []
    ws.receiptRecorded.connect(lambda receipt: receipts.append(receipt))
    panel._add_button.click()
    qapp.processEvents()
    assert picker_calls
    assert len(receipts) == 1
    assert win._last_receipt is receipts[0]
    member_ids = [
        panel._members_list.item(row).data(Qt.ItemDataRole.UserRole)
        for row in range(panel._members_list.count())
    ]
    assert stage6_window.video_item.id in member_ids
    assert ws.result_count == 3

    # Return to the library restores the user's detail panel preference.
    win._nav_buttons["all"].click()
    qapp.processEvents()
    assert win._detail_panel.isVisible() is True
    assert win._detail_toggle_button.isVisible() is True

    # The compact embedded form fits 1120x680 in all three languages.
    for language in ("zh_CN", "en", "ja"):
        win.set_language(language)
        win._nav_buttons[MIXED_VIEW].click()
        qapp.processEvents()
        ws.set_tab("virtual", force=True)
        qapp.processEvents()
        findings = audit_layout(win)
        assert not findings, format_findings(
            f"collections workspace [{language}] at 1120x680", findings
        )
        ws.set_tab("mixed")
        qapp.processEvents()
        findings = audit_layout(win)
        assert not findings, format_findings(
            f"mixed collections tab [{language}] at 1120x680", findings
        )
