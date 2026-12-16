"""Recent completed game launch sessions for one game item."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_clock, format_local_time

if TYPE_CHECKING:
    from ..games import GameService
    from ..i18n import Translator
    from ..library import LibraryItem


class GameHistoryDialog(QDialog):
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
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        badge = QLabel(t("game.history.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(self._item.effective_title, root)
        title.setObjectName("playerHeaderTitle")
        title.setWordWrap(True)
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        close_button = QPushButton(t("game.history.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.close)
        header.addWidget(close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(10)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(14)

        self._list = QListWidget(root)
        self._list.setObjectName("trackList")
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._list.setWordWrap(False)
        layout.addWidget(self._list, 1)

    def _populate(self) -> None:
        stats = self._games.stats(self._item.id)
        sessions = self._games.recent_sessions(self._item.id, limit=200)
        if not sessions:
            self._summary_label.setText(self._t("game.history.empty"))
            self._list.hide()
            return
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

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())
