"""Full-screen game browser with large cards and keyboard / gamepad focus."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..games import is_game_launch_candidate
from ..library import LibraryItem
from .cover_loader import CoverArtLoader
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_clock, format_local_time
from .game_fullscreen_cards import (
    CARD_MIN_HEIGHT,
    CARD_MIN_WIDTH,
    MIN_FULLSCREEN_SIZE,
    GameCardGrid,
    GameFullscreenCard,
)
from .game_history_dialog import GameHistoryDialog
from .gamepad_input import GamepadAction, GamepadPoller, XInputGamepadPoller

__all__ = [
    "CARD_MIN_HEIGHT",
    "CARD_MIN_WIDTH",
    "MIN_FULLSCREEN_SIZE",
    "GameCardGrid",
    "GameFullscreenCard",
    "GameFullscreenDialog",
]

logger = logging.getLogger(__name__)


class GameFullscreenDialog(CenteredDialog):
    """Large-card game overview with explicit launch, history and Esc exit."""

    def __init__(
        self,
        context: Any,
        items: Sequence[LibraryItem],
        parent: QWidget | None = None,
        *,
        launch_callback: Callable[[LibraryItem], None] | None = None,
        is_active: Callable[[int], bool] | None = None,
        gamepad_poller: GamepadPoller | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._launch_callback = launch_callback
        self._is_active = is_active or (lambda _item_id: False)
        self._gamepad_poller = (
            gamepad_poller if gamepad_poller is not None else XInputGamepadPoller()
        )
        self._items = [item for item in items if item.category == "games"]
        self._cards: list[GameFullscreenCard] = []
        self._cover_loader = CoverArtLoader(parent=self)
        self._cover_loader.thumbnails = getattr(context, "thumbnails", None)
        self._cover_loader.changed.connect(self._on_cover_ready)
        self._selected_index = 0 if self._items else -1
        self._focused_card_index = self._selected_index
        self._gamepad_timer = QTimer(self)
        self._gamepad_timer.setInterval(90)
        self._gamepad_timer.timeout.connect(self._poll_gamepad)

        self.setObjectName("gameFullscreenDialog")
        self.setWindowTitle(self._t("game.fullscreen.title"))
        self.setModal(True)
        self.setMinimumSize(*MIN_FULLSCREEN_SIZE)
        self.resize(1120, 760)
        self._build_ui()
        self.register_cleanup(self._gamepad_timer.stop, name="game_fullscreen.gamepad_timer")
        self.register_cleanup(self._cover_loader.shutdown, name="game_fullscreen.cover_loader")
        polish_endfield(self)
        self._select_index(self._selected_index)

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)
        self._root = root

        self._close_button = QPushButton(t("game.fullscreen.close"), root)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setAutoDefault(False)
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.setAccessibleName(t("game.fullscreen.close_accessible"))
        self._close_button.clicked.connect(self.close)
        header = DialogHeader(
            root,
            eyebrow=t("game.fullscreen.badge"),
            title=t("game.fullscreen.title"),
            description=t("game.fullscreen.hint"),
            trailing=self._close_button,
        )
        header.add_to(layout)
        layout.addSpacing(16)

        if not self._items:
            self._empty_state = EmptyState(
                t("game.fullscreen.empty"), t("game.fullscreen.empty_hint"), root
            )
            layout.addWidget(self._empty_state, 1)
            self._scroll: QScrollArea | None = None
            self._grid: GameCardGrid | None = None
            self._launch_button = QPushButton(t("game.launch.button"), root)
            self._history_button = QPushButton(t("game.history.button"), root)
            self._launch_button.hide()
            self._history_button.hide()
            self._selected_title = QLabel(root)
            self._selected_meta = QLabel(root)
            self._selected_title.hide()
            self._selected_meta.hide()
            return

        self._scroll = QScrollArea(root)
        self._scroll.setObjectName("gameFullscreenScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        for index, item in enumerate(self._items):
            stats = self._context.games.stats(item.id)
            status = self._context.game_progress.status_for(item.id)
            active = bool(self._is_active(item.id))
            status_text = (
                t("game.launch.running")
                if active
                else (
                    t(f"game.progress.status.{status}")
                    if status is not None
                    else t("game.progress.unset")
                )
            )
            last_text = t(
                "game.last_started",
                value=(
                    format_local_time(stats.last_started_at)
                    if stats.last_started_at
                    else t("game.never")
                ),
            )
            total_text = t("game.total_played", value=format_clock(stats.total_seconds))
            if item.availability == "available":
                unavailable_text = ""
            elif item.availability == "offline":
                unavailable_text = t("library.status.offline")
            else:
                unavailable_text = t("library.status.missing")
            accessible = t(
                "game.fullscreen.card_accessible",
                title=item.effective_title,
                status=status_text,
                total=format_clock(stats.total_seconds),
            )
            card = GameFullscreenCard(
                index,
                item,
                status_text=status_text,
                last_started_text=last_text,
                total_text=total_text,
                unavailable_text=unavailable_text,
                accessible_text=accessible,
                active=active,
                cover_loader=self._cover_loader,
            )
            card.clicked.connect(lambda _checked=False, i=index: self._select_index(i))
            card.cardFocused.connect(self._on_card_focused)
            card.installEventFilter(self)
            self._cards.append(card)

        self._grid = GameCardGrid(self._cards)
        self._scroll.setWidget(self._grid)
        self._scroll.verticalScrollBar().setSingleStep(32)
        layout.addWidget(self._scroll, 1)
        layout.addSpacing(12)

        footer = QWidget(root)
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(16, 12, 16, 12)
        footer_layout.setSpacing(8)
        action_row = QHBoxLayout()
        action_row.setSpacing(12)
        info_column = QVBoxLayout()
        info_column.setSpacing(4)
        self._selected_title = QLabel(footer)
        self._selected_title.setObjectName("sectionHeading")
        self._selected_title.setWordWrap(True)
        self._selected_meta = QLabel(footer)
        self._selected_meta.setObjectName("playerContext")
        self._selected_meta.setWordWrap(True)
        info_column.addWidget(self._selected_title)
        info_column.addWidget(self._selected_meta)
        action_row.addLayout(info_column, 1)
        self._launch_button = QPushButton(t("game.launch.button"), footer)
        self._launch_button.setObjectName("primaryButton")
        self._launch_button.setAutoDefault(False)
        self._launch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._launch_button.setAccessibleName(t("game.fullscreen.launch_accessible"))
        self._launch_button.clicked.connect(self._launch_selected)
        self._launch_button.installEventFilter(self)
        action_row.addWidget(self._launch_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._history_button = QPushButton(t("game.history.button"), footer)
        self._history_button.setObjectName("secondaryButton")
        self._history_button.setAutoDefault(False)
        self._history_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._history_button.setAccessibleName(t("game.fullscreen.history_accessible"))
        self._history_button.clicked.connect(self._open_history)
        self._history_button.installEventFilter(self)
        action_row.addWidget(self._history_button, 0, Qt.AlignmentFlag.AlignVCenter)
        footer_layout.addLayout(action_row)
        layout.addWidget(footer)
        self._footer = footer

        self._close_button.installEventFilter(self)
        self._close_button.setToolTip(t("game.fullscreen.close"))
        for card in self._cards:
            card.setProperty("focusChainIndex", card.index)

    # ------------------------------------------------------------------ selection / actions
    @property
    def selected_item(self) -> LibraryItem | None:
        if 0 <= self._selected_index < len(self._items):
            return self._items[self._selected_index]
        return None

    def _select_index(self, index: int) -> None:
        if not self._items:
            self._selected_index = -1
            return
        index = max(0, min(len(self._items) - 1, int(index)))
        self._selected_index = index
        for card in self._cards:
            card.set_selected(card.index == index)
        self._update_selected_info()
        self._update_selected_actions()

    def _on_card_focused(self, index: int) -> None:
        self._focused_card_index = int(index)
        self._select_index(index)

    def _on_cover_ready(self) -> None:
        for card in self._cards:
            card.update()

    def _selected_stats_text(self, item: LibraryItem) -> str:
        t = self._t
        stats = self._context.games.stats(item.id)
        status = self._context.game_progress.status_for(item.id)
        active = bool(self._is_active(item.id))
        status_text = (
            t("game.launch.running")
            if active
            else (
                t(f"game.progress.status.{status}")
                if status is not None
                else t("game.progress.unset")
            )
        )
        last_text = t(
            "game.last_started",
            value=(
                format_local_time(stats.last_started_at)
                if stats.last_started_at
                else t("game.never")
            ),
        )
        total_text = t("game.total_played", value=format_clock(stats.total_seconds))
        return f"{status_text} / {last_text}\n{total_text}"

    def _update_selected_info(self) -> None:
        item = self.selected_item
        if item is None:
            return
        meta = self._selected_stats_text(item)
        if item.availability == "offline":
            meta = f"{self._t('library.status.offline')} / {meta}"
        elif item.availability == "missing":
            meta = f"{self._t('library.status.missing')} / {meta}"
        self._selected_title.setText(item.effective_title)
        self._selected_meta.setText(meta)
        self._selected_title.setToolTip(item.effective_title)
        self._selected_meta.setToolTip(meta)

    def _update_selected_actions(self) -> None:
        item = self.selected_item
        t = self._t
        if item is None:
            self._launch_button.setEnabled(False)
            self._history_button.setEnabled(False)
            return
        self._history_button.setEnabled(True)
        self._history_button.setToolTip(t("game.history.button"))
        if not is_game_launch_candidate(item):
            self._launch_button.setEnabled(False)
            self._launch_button.setText(t("game.launch.button"))
            self._launch_button.setToolTip(t("game.fullscreen.unavailable"))
        elif self._is_active(item.id):
            self._launch_button.setText(t("game.launch.running"))
            self._launch_button.setEnabled(False)
            self._launch_button.setToolTip(t("game.launch.running"))
        elif item.availability != "available":
            self._launch_button.setText(t("game.launch.button"))
            self._launch_button.setEnabled(False)
            self._launch_button.setToolTip(t("game.fullscreen.unavailable"))
        else:
            self._launch_button.setText(t("game.launch.button"))
            self._launch_button.setEnabled(True)
            self._launch_button.setToolTip(t("game.fullscreen.launch_tooltip"))

    def _launch_selected(self) -> None:
        item = self.selected_item
        if item is None or item.availability != "available" or self._is_active(item.id):
            return
        if not is_game_launch_candidate(item):
            return
        if self._launch_callback is not None:
            self._launch_callback(item)
        self.refresh_state()

    def _open_history(self) -> None:
        item = self.selected_item
        if item is None:
            return
        dialog = GameHistoryDialog(self._context.games, item, self._context.translator, self)
        exec_and_release(dialog)

    def refresh_state(self) -> None:
        """Update active/launch state after the host window launched the selected game."""
        for card in self._cards:
            card.set_active(bool(self._is_active(card.item.id)))
        if self._items:
            self._update_selected_info()
            self._update_selected_actions()

    # ------------------------------------------------------------------ focus navigation
    def _action_buttons(self) -> list[QWidget]:
        return [self._launch_button, self._history_button, self._close_button]

    def _focusable_chain(self) -> list[QWidget]:
        chain: list[QWidget] = [*self._cards]
        for button in self._action_buttons():
            if button.isVisible() and button.isEnabled():
                chain.append(button)
        return chain

    def _active_focus_widget(self) -> QWidget | None:
        widget = QApplication.focusWidget()
        chain = self._focusable_chain()
        if widget is not None and widget in chain:
            return widget
        if not widget and self._cards:
            return self._cards[self._selected_index]
        return widget if widget in self._action_buttons() else None

    def _focus_widget(self, widget: QWidget | None) -> None:
        if widget is None:
            return
        if isinstance(widget, GameFullscreenCard) and self._scroll is not None:
            self._scroll.ensureWidgetVisible(widget, 24, 24)
        widget.setFocus(Qt.FocusReason.TabFocusReason)

    def _cycle_focus(self, step: int) -> None:
        chain = self._focusable_chain()
        if not chain:
            return
        current = self._active_focus_widget()
        if current in chain:
            index = (chain.index(current) + step) % len(chain)
        else:
            index = 0 if step >= 0 else len(chain) - 1
        self._focus_widget(chain[index])

    def _first_action_button(self) -> QWidget | None:
        for button in self._action_buttons():
            if button.isVisible() and button.isEnabled():
                return button
        return None

    def _navigate(self, direction: str) -> None:
        current = self._active_focus_widget()
        if not self._cards:
            buttons = [b for b in self._action_buttons() if b.isVisible() and b.isEnabled()]
            if buttons:
                if current in buttons:
                    index = buttons.index(current) + (1 if direction in ("right", "down") else -1)
                    index %= len(buttons)
                else:
                    index = 0
                self._focus_widget(buttons[index])
            return
        if isinstance(current, GameFullscreenCard) and current in self._cards:
            index = self._cards.index(current)
            columns = self._grid.columns if self._grid is not None else 1
            column = index % columns
            target = index
            if direction == "left" and column > 0:
                target = index - 1
            elif direction == "right" and column < columns - 1 and index + 1 < len(self._cards):
                target = index + 1
            elif direction == "up" and index - columns >= 0:
                target = index - columns
            elif direction == "down":
                if index + columns < len(self._cards):
                    target = index + columns
                else:
                    action = self._first_action_button()
                    if action is not None:
                        self._focus_widget(action)
                    return
            self._focus_widget(self._cards[target])
            self._select_index(target)
            return
        if current in self._action_buttons():
            buttons = [b for b in self._action_buttons() if b.isVisible() and b.isEnabled()]
            if direction in ("left", "right"):
                if current in buttons:
                    delta = -1 if direction == "left" else 1
                    target_button = buttons[(buttons.index(current) + delta) % len(buttons)]
                    self._focus_widget(target_button)
            elif direction == "up":
                target_card = self._cards[self._selected_index]
                self._focus_widget(target_card)
                self._select_index(target_card.index)

    def _confirm_current_focus(self) -> None:
        widget = self._active_focus_widget()
        if isinstance(widget, GameFullscreenCard):
            # Confirm on a card only selects it; launching needs the explicit button.
            self._select_index(widget.index)
            return
        if isinstance(widget, QAbstractButton):
            widget.click()

    def _handle_gamepad_actions(self, actions: Sequence[GamepadAction]) -> None:
        for action in actions:
            if action is GamepadAction.BACK:
                self.close()
                return
            if action is GamepadAction.CONFIRM:
                self._confirm_current_focus()
            else:
                self._navigate(action.value)

    def _poll_gamepad(self) -> None:
        try:
            actions = self._gamepad_poller.poll()
        except Exception:
            logger.exception("Gamepad polling failed")
            return
        if actions:
            self._handle_gamepad_actions(actions)

    # ------------------------------------------------------------------ events
    def _handle_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        modifiers = event.modifiers()
        if key == Qt.Key.Key_Escape:
            self.close()
            return True
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            step = (
                -1
                if key == Qt.Key.Key_Backtab or modifiers & Qt.KeyboardModifier.ShiftModifier
                else 1
            )
            self._cycle_focus(step)
            return True
        if key == Qt.Key.Key_Left:
            self._navigate("left")
            return True
        if key == Qt.Key.Key_Right:
            self._navigate("right")
            return True
        if key == Qt.Key.Key_Up:
            self._navigate("up")
            return True
        if key == Qt.Key.Key_Down:
            self._navigate("down")
            return True
        if key == Qt.Key.Key_Home and self._cards:
            self._focus_widget(self._cards[0])
            self._select_index(0)
            return True
        if key == Qt.Key.Key_End and self._cards:
            last = len(self._cards) - 1
            self._focus_widget(self._cards[last])
            self._select_index(last)
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm_current_focus()
            return True
        return False

    def eventFilter(self, watched: Any, event: QEvent) -> bool:  # Qt override
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if self._handle_key(event):
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # Qt override
        if self._handle_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def _focus_initial(self) -> None:
        if self._cards:
            self._focus_widget(self._cards[self._selected_index])
            self._select_index(self._selected_index)
        else:
            self._focus_widget(self._close_button)

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._gamepad_timer.start()
        QTimer.singleShot(0, self._focus_initial)

    def hideEvent(self, event: Any) -> None:  # Qt override
        self._gamepad_timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------------ test-friendly API
    @property
    def cards(self) -> tuple[GameFullscreenCard, ...]:
        return tuple(self._cards)

    @property
    def selected_index(self) -> int:
        return self._selected_index

    def focus_card(self, index: int) -> None:
        if 0 <= index < len(self._cards):
            self._focus_widget(self._cards[index])
            self._select_index(index)
