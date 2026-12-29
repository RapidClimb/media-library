"""N-12 F3: big-screen game browser layout, focus, gamepad and launch rules."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ui_layout_audit import audit_layout, format_findings

from media_library.app import bootstrap
from media_library.ui.game_fullscreen_dialog import (
    CARD_MIN_HEIGHT,
    CARD_MIN_WIDTH,
    MIN_FULLSCREEN_SIZE,
    GameFullscreenDialog,
)
from media_library.ui.gamepad_input import GamepadAction, XInputGamepadPoller
from media_library.ui.paint_kit import set_ui_language

AUDIT_LANGUAGES = ("zh_CN", "en", "ja")


def _write(path: Path, data: bytes = b"MZ") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _settle(app: QApplication, budget_ms: int = 50) -> None:
    deadline = time.monotonic() + budget_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


class FakeGamepadPoller:
    def __init__(self) -> None:
        self.queue: list[list[GamepadAction]] = []

    def poll(self) -> list[GamepadAction]:
        return self.queue.pop(0) if self.queue else []


@pytest.fixture
def games_env(tmp_path: Path):
    home = tmp_path / "home"
    for name in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon"):
        _write(home / "游戏" / name / f"{name}.exe")
    context = bootstrap(home, console_log=False)
    context.library.scan(["games"])
    items = context.library.list_items("games", sort="title")
    cover = tmp_path / "cover.png"
    Image.new("RGB", (320, 180), (70, 110, 220)).save(cover)
    items = [
        replace(item, cover_path=str(cover)) if index == 0 else item
        for index, item in enumerate(items)
    ]
    context.game_progress.set_status(items[0].id, "cleared")
    context.game_progress.set_status(items[2].id, "in_progress")
    context.games.record_session(
        items[1].id,
        "2026-12-23T10:00:00+00:00",
        "2026-12-23T10:02:00+00:00",
        120.0,
        f"{items[1].name}.exe",
        0,
    )
    return context, items


def _dialog(context, items, *, poller=None, active=None, launched=None):
    active_ids = active if active is not None else set()
    launched_list = launched if launched is not None else []

    def launch(item):
        launched_list.append(item)
        active_ids.add(item.id)

    dialog = GameFullscreenDialog(
        context,
        items,
        None,
        launch_callback=launch,
        is_active=lambda item_id: item_id in active_ids,
        gamepad_poller=poller if poller is not None else FakeGamepadPoller(),
    )
    return dialog, active_ids, launched_list


def _focus(app: QApplication):
    return app.focusWidget()


def test_fullscreen_three_languages_min_size_layout_and_no_auto_launch(qapp, games_env) -> None:
    context, items = games_env
    launched: list[object] = []
    try:
        assert MIN_FULLSCREEN_SIZE == (760, 600)
        for language in AUDIT_LANGUAGES:
            context.translator.set_language(language)
            set_ui_language(language)
            dialog = GameFullscreenDialog(
                context, items, None, launch_callback=lambda item: launched.append(item)
            )
            assert dialog.minimumWidth() == MIN_FULLSCREEN_SIZE[0]
            assert dialog.minimumHeight() == MIN_FULLSCREEN_SIZE[1]
            assert dialog.windowModality() == Qt.WindowModality.ApplicationModal
            dialog.show()
            _settle(qapp)
            assert dialog.windowTitle() == context.translator.tr("game.fullscreen.title")
            assert dialog._close_button.text() == context.translator.tr("game.fullscreen.close")
            assert dialog._launch_button.text() == context.translator.tr("game.launch.button")
            assert dialog._history_button.text() == context.translator.tr("game.history.button")
            assert len(dialog.cards) == 5
            for width, height in ((760, 600), (1120, 760)):
                dialog.resize(
                    max(width, dialog.minimumWidth()), max(height, dialog.minimumHeight())
                )
                _settle(qapp)
                assert (dialog.width(), dialog.height()) == (width, height)
                assert dialog._grid is not None
                expected_columns = 2 if width < 900 else 3
                assert dialog._grid.columns == expected_columns
                for card in dialog.cards:
                    assert card.width() >= CARD_MIN_WIDTH
                    assert card.height() >= CARD_MIN_HEIGHT
                    assert card.isVisible() is True
                findings = audit_layout(dialog)
                assert findings == [], format_findings(
                    f"GameFullscreenDialog at {width}x{height} [{language}]", findings
                )
            # Opening and focusing cards never launches a game.
            assert launched == []
            dialog._focus_widget(dialog.cards[0])
            QTest.keyClick(dialog.cards[0], Qt.Key.Key_Return)
            QTest.keyClick(dialog.cards[0], Qt.Key.Key_Space)
            _settle(qapp)
            assert launched == []
            assert dialog.selected_index == 0
            dialog.close()
            dialog.deleteLater()
            _settle(qapp)
    finally:
        context.translator.set_language("zh_CN")
        set_ui_language("zh_CN")


def test_fullscreen_keyboard_focus_chain_navigation_and_explicit_launch(qapp, games_env) -> None:
    context, items = games_env
    dialog, active, launched = _dialog(context, items)
    try:
        dialog.show()
        _settle(qapp)
        assert dialog.selected_index == 0
        assert _focus(qapp) is dialog.cards[0]
        assert dialog.cards[0].selected is True

        # Right/Left move by one card; Up/Down move by row; Home/End jump.
        QTest.keyClick(dialog.cards[0], Qt.Key.Key_Right)
        _settle(qapp, 10)
        assert dialog.selected_index == 1
        assert _focus(qapp) is dialog.cards[1]
        QTest.keyClick(dialog.cards[1], Qt.Key.Key_Down)
        _settle(qapp, 10)
        assert dialog.selected_index == 4
        assert _focus(qapp) is dialog.cards[4]
        QTest.keyClick(dialog.cards[4], Qt.Key.Key_Up)
        _settle(qapp, 10)
        assert dialog.selected_index == 1
        QTest.keyClick(dialog.cards[1], Qt.Key.Key_End)
        _settle(qapp, 10)
        assert dialog.selected_index == 4
        QTest.keyClick(dialog.cards[4], Qt.Key.Key_Home)
        _settle(qapp, 10)
        assert dialog.selected_index == 0

        # Tab order: cards -> launch -> history -> close -> cards; Shift+Tab reverses.
        QTest.keyClick(dialog.cards[0], Qt.Key.Key_Tab)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog.cards[1]
        QTest.keyClick(dialog.cards[1], Qt.Key.Key_Backtab)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog.cards[0]
        QTest.keyClick(dialog.cards[0], Qt.Key.Key_Backtab)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog._close_button
        QTest.keyClick(dialog._close_button, Qt.Key.Key_Tab)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog.cards[0]

        # Down from the last card row lands on the first enabled action button.
        QTest.keyClick(dialog.cards[0], Qt.Key.Key_Down)
        _settle(qapp, 10)
        assert dialog.selected_index == 3
        QTest.keyClick(dialog.cards[3], Qt.Key.Key_Down)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog._launch_button
        QTest.keyClick(dialog._launch_button, Qt.Key.Key_Right)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog._history_button
        QTest.keyClick(dialog._history_button, Qt.Key.Key_Left)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog._launch_button
        QTest.keyClick(dialog._launch_button, Qt.Key.Key_Up)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog.cards[dialog.selected_index]

        # Card confirm only selects; explicit launch button confirm launches.
        QTest.keyClick(dialog.cards[3], Qt.Key.Key_Return)
        _settle(qapp, 10)
        assert launched == []
        assert dialog.selected_index == 3
        dialog._focus_widget(dialog._launch_button)
        QTest.keyClick(dialog._launch_button, Qt.Key.Key_Return)
        _settle(qapp)
        assert [item.id for item in launched] == [items[3].id]
        assert active == {items[3].id}
        assert dialog._launch_button.isEnabled() is False
        assert dialog._launch_button.text() == context.translator.tr("game.launch.running")

        # Esc exits without launching anything else.
        QTest.keyClick(dialog._launch_button, Qt.Key.Key_Escape)
        _settle(qapp)
        assert dialog.isVisible() is False
        assert len(launched) == 1
    finally:
        dialog.close()
        dialog.deleteLater()
        _settle(qapp)


def test_fullscreen_gamepad_navigation_confirm_back_and_xinput_edges(qapp, games_env) -> None:
    context, items = games_env
    poller = FakeGamepadPoller()
    dialog, active, launched = _dialog(context, items, poller=poller)
    try:
        dialog.show()
        _settle(qapp)
        assert _focus(qapp) is dialog.cards[0]

        poller.queue.append([GamepadAction.RIGHT])
        dialog._poll_gamepad()
        _settle(qapp, 10)
        assert dialog.selected_index == 1
        assert _focus(qapp) is dialog.cards[1]

        poller.queue.append([GamepadAction.DOWN])
        dialog._poll_gamepad()
        _settle(qapp, 10)
        assert dialog.selected_index == 4

        poller.queue.append([GamepadAction.CONFIRM])
        dialog._poll_gamepad()
        _settle(qapp, 10)
        assert launched == []
        assert dialog.selected_index == 4

        dialog._focus_widget(dialog._launch_button)
        poller.queue.append([GamepadAction.CONFIRM])
        dialog._poll_gamepad()
        _settle(qapp)
        assert [item.id for item in launched] == [items[4].id]
        assert active == {items[4].id}
        assert _focus(qapp) is dialog._history_button

        poller.queue.append([GamepadAction.BACK])
        dialog._poll_gamepad()
        _settle(qapp)
        assert dialog.isVisible() is False
    finally:
        dialog.close()
        dialog.deleteLater()
        _settle(qapp)

    # XInput edge-triggering: two polls without a new press emit nothing.
    xinput = XInputGamepadPoller()
    masks = [
        0x0001,  # UP
        0x0001,  # still UP -> no action
        0x1000,  # A while UP is released -> CONFIRM
        0x1000,  # still A -> no action
        0x0000,  # release
        0x0001 | 0x1000,  # UP + A together
    ]
    iterator = iter(masks)
    xinput.read_mask = lambda: next(iterator, 0)  # type: ignore[method-assign]
    assert xinput.poll() == [GamepadAction.UP]
    assert xinput.poll() == []
    assert xinput.poll() == [GamepadAction.CONFIRM]
    assert xinput.poll() == []
    assert xinput.poll() == []
    assert xinput.poll() == [GamepadAction.UP, GamepadAction.CONFIRM]
    assert isinstance(xinput.available, bool)


def test_fullscreen_empty_state_history_and_disabled_launch(qapp, games_env, monkeypatch) -> None:
    context, items = games_env
    empty, _active, _launched = _dialog(context, [])
    try:
        empty.show()
        _settle(qapp)
        assert empty.cards == ()
        assert empty.selected_item is None
        assert empty._launch_button.isHidden() is True
        assert empty._history_button.isHidden() is True
        assert empty._close_button.isHidden() is False
        assert _focus(qapp) is empty._close_button
        for width, height in ((760, 600), (1120, 760)):
            empty.resize(width, height)
            _settle(qapp)
            findings = audit_layout(empty)
            assert findings == [], format_findings(
                f"Empty GameFullscreenDialog at {width}x{height}", findings
            )
        QTest.keyClick(empty._close_button, Qt.Key.Key_Escape)
        _settle(qapp)
        assert empty.isVisible() is False
    finally:
        empty.close()
        empty.deleteLater()
        _settle(qapp)

    offline_item = replace(items[1], availability="offline")
    active = {items[2].id}
    dialog, _active_ids, launched = _dialog(
        context, [offline_item, items[2], items[3]], active=active
    )
    history_calls: list[tuple] = []

    class FakeHistoryDialog:
        def __init__(self, games, item, translator, parent):
            history_calls.append((games, item, translator, parent))

        def exec(self):
            return 0

    monkeypatch.setattr(
        "media_library.ui.game_fullscreen_dialog.GameHistoryDialog", FakeHistoryDialog
    )
    try:
        dialog.show()
        _settle(qapp)
        # Offline item: launch disabled, history works; Down skips the disabled launch button.
        assert dialog._launch_button.isEnabled() is False
        assert dialog._launch_button.toolTip() == context.translator.tr(
            "game.fullscreen.unavailable"
        )
        QTest.keyClick(dialog.cards[0], Qt.Key.Key_Down)
        _settle(qapp, 10)
        assert _focus(qapp) is dialog._history_button
        QTest.keyClick(dialog._history_button, Qt.Key.Key_Return)
        _settle(qapp)
        assert len(history_calls) == 1
        assert history_calls[0][1].id == offline_item.id
        assert history_calls[0][2] is context.translator
        assert history_calls[0][3] is dialog
        assert launched == []

        # Active item: launch is disabled and labelled as running.
        dialog.focus_card(1)
        _settle(qapp, 10)
        assert dialog.selected_index == 1
        assert dialog._launch_button.isEnabled() is False
        assert dialog._launch_button.text() == context.translator.tr("game.launch.running")
        QTest.keyClick(dialog._launch_button, Qt.Key.Key_Return)
        _settle(qapp)
        assert launched == []
    finally:
        dialog.close()
        dialog.deleteLater()
        _settle(qapp)


def test_fullscreen_active_badge_uses_theme_semantic_roles(qapp, games_env) -> None:
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QColor, QImage

    from media_library.ui.endfield import endfield_card_palette
    from media_library.ui.game_fullscreen_cards import GameFullscreenCard
    from media_library.ui.paint_kit import text_width, ui_font
    from media_library.ui.rendering import fullscreen_badge_rect, fullscreen_card_geometry
    from media_library.ui.theme import active_theme, set_active_theme

    context, items = games_env
    previous_theme = active_theme()
    card = GameFullscreenCard(
        0,
        items[0],
        status_text="RUNNING",
        last_started_text="",
        total_text="",
        unavailable_text="",
        accessible_text="tile",
        active=True,
    )
    card.resize(QSize(280, CARD_MIN_HEIGHT))
    try:
        for theme in ("default", "dark"):
            set_active_theme(theme)
            palette = endfield_card_palette(theme)
            background: list[tuple[str, bool, int]] = []
            for active in (False, True):
                card.set_active(active)
                image = QImage(card.size(), QImage.Format.Format_ARGB32)
                image.fill(QColor(0, 0, 0, 0))
                card.render(image)
                cover_height = int(
                    fullscreen_card_geometry(card.width(), card.height()).cover.height()
                )
                geometry = fullscreen_badge_rect(
                    width=card.width(),
                    cover_height=cover_height,
                    measured_text_width=float(text_width("RUNNING", ui_font(11, 600))),
                    kind="status",
                )
                sample = image.pixelColor(int(geometry.left()) + 5, int(geometry.top()) + 5)
                expected = palette["selected_bg"] if active else palette["offline_bg"]
                assert sample.name().lower() == QColor(expected).name().lower()
                background.append((theme, active, sample.rgb()))
            assert background[0][2] != background[1][2]
        # Geometry and accessibility contract remain unchanged.
        assert card.accessibleName() == "tile"
        assert card.minimumWidth() == CARD_MIN_WIDTH
    finally:
        set_active_theme(previous_theme)
        card.close()
        card.deleteLater()
        _settle(qapp)
