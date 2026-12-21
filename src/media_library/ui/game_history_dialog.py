"""Recent completed game launch sessions for one game item."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_clock, format_local_time

if TYPE_CHECKING:
    from ..games import GameService
    from ..i18n import Translator
    from ..library import LibraryItem


class GameHistoryDialog(CenteredDialog):
    """Show the stored, completed launch history of one game."""

    def __init__(
        self,
        games: GameService,
        item: LibraryItem,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._games = games
        self._item = item
        self._t = translator.tr
        self.setObjectName("gameHistoryDialog")
        self.setWindowTitle(self._t("game.history.window_title", title=item.effective_title))
        self.setModal(True)
        self.setMinimumSize(640, 440)
        self.resize(820, 580)
        self._build_ui()
        polish_endfield(self)
        self._populate()
        self._center_on_parent(parent)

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

        close_button = QPushButton(t("game.history.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.close)
        header = DialogHeader(
            root,
            eyebrow=t("game.history.badge"),
            title=self._item.effective_title,
            trailing=close_button,
        )
        self._header = header
        header.add_to(layout)
        layout.addSpacing(12)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(16)

        self._list = QListWidget(root)
        self._list.setObjectName("trackList")
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._list.setWordWrap(False)
        layout.addWidget(self._list, 1)

        self._empty_state = EmptyState(parent=root)
        self._empty_state.hide()
        layout.addWidget(self._empty_state, 1)

    def _populate(self) -> None:
        stats = self._games.stats(self._item.id)
        sessions = self._games.recent_sessions(self._item.id, limit=200)
        if not sessions:
            empty_text = self._t("game.history.empty")
            self._summary_label.setText(empty_text)
            self._summary_label.hide()
            self._list.hide()
            self._empty_state.set_text(empty_text, self._t("game.history.empty_hint"))
            self._empty_state.show()
            return
        self._empty_state.hide()
        self._summary_label.show()
        self._summary_label.setText(
            self._t(
                "game.history.summary",
                count=stats.session_count,
                total=format_clock(stats.total_seconds),
            )
        )
        for record in sessions:
            text = self._t(
                "game.history.entry",
                start=format_local_time(record.started_at),
                end=format_local_time(record.ended_at),
                duration=format_clock(record.duration_seconds),
            )
            item = QListWidgetItem(text)
            if record.executable_relative_path:
                item.setToolTip(record.executable_relative_path)
            self._list.addItem(item)
        self._list.show()
