"""Reading / watch queue dialog (N-04) opened from the continue menu."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton
from .reading_queue_panel import ReadingQueuePanel

if TYPE_CHECKING:
    from ..app import AppContext


class ReadingQueueDialog(CenteredDialog):
    """Modal wrapper around :class:`ReadingQueuePanel` opened from the continue menu."""

    receiptRecorded = Signal(object)
    openItemRequested = Signal(int)

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self.selected_item_id: int | None = None
        self.setObjectName("readingQueueDialog")
        self.setWindowTitle(self._t("queue.title"))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(900, 620)
        self.resize(1080, 740)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)
        close_button = ChamferButton(self)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.setText(self._t("queue.close"))
        close_button.clicked.connect(self.reject)
        header = DialogHeader(
            self,
            eyebrow=self._t("queue.badge"),
            title=self._t("queue.title"),
            description=self._t("queue.description"),
            trailing=close_button,
        )
        header.add_to(layout)
        layout.addSpacing(12)
        self.panel = ReadingQueuePanel(context, self)
        self.panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.panel.receiptRecorded.connect(self.receiptRecorded)
        self.panel.openItemRequested.connect(self._on_open_requested)
        layout.addWidget(self.panel, 1)
        polish_endfield(self)
        self._center_on_parent(parent)

    def _on_open_requested(self, item_id: int) -> None:
        self.selected_item_id = item_id
        self.accept()
