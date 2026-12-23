"""Shared Endfield shell building blocks for the app's tool dialogs.

The tool windows used to assemble their own eyebrow / title / description
rows and empty states with hand-tuned margins.  ``DialogHeader`` builds the
shared reading-mode header (wide uppercase eyebrow, 24/800 title, helper copy
capped to the 640 px measure) and ``EmptyState`` renders the two-line empty
state used by the dialogs.  Both rely on object names that
``polish_endfield`` already styles, so they follow theme switches without any
style sheets.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .paint_kit import (
    DIALOG_DESCRIPTION_WIDTH,
    DIALOG_INLINE_GAP,
    DIALOG_TIGHT_GAP,
)


class _CenteredWrappedLabel(QLabel):
    """Centred word-wrapped copy capped to the reading measure.

    Qt ignores ``heightForWidth`` for a label added with an alignment flag,
    so an empty-state description used to receive only one text line of
    height and appeared cut off mid-sentence.  Wrapping height is therefore
    measured with ``QFontMetrics`` and pinned to the width the layout actually
    grants, which keeps the text fully visible in wide and narrow dialogs.
    """

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.setMaximumWidth(DIALOG_DESCRIPTION_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _needed_height(self, width: int) -> int:
        rect = QFontMetrics(self.font()).boundingRect(
            QRect(0, 0, max(1, width), 1_000_000),
            Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter,
            self.text() or " ",
        )
        return max(1, rect.height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(DIALOG_DESCRIPTION_WIDTH, self._needed_height(DIALOG_DESCRIPTION_WIDTH))

    def sync_height(self) -> None:
        width = self.width()
        if width > 0 and self.text():
            needed = self._needed_height(width)
            if self.minimumHeight() != needed or self.maximumHeight() != needed:
                self.setFixedHeight(needed)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.sync_height()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.updateGeometry()
            self.sync_height()


class WrappedLabel(QLabel):
    """Word-wrapped helper copy capped to the reading measure.

    A plain ``QLabel`` capped with ``setMaximumWidth`` is measured by box
    layouts at the *layout's* width, not at the capped width: once the dialog
    is wider than the 640 px measure the layout reserves height for fewer
    lines than the label actually renders at its real width, and the copy is
    clipped at the top and bottom (reproduced on Windows at 150 % scaling in
    Settings -> About).  ``heightForWidth`` is therefore clamped to the
    label's maximum width so layouts always measure the width the label will
    really be given.
    """

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        max_width: int = DIALOG_DESCRIPTION_WIDTH,
    ) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setMaximumWidth(max_width)

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        capped = max(1, min(int(width), self.maximumWidth()))
        return super().heightForWidth(capped)


class DialogHeader:
    """Eyebrow -> title -> description block with an optional trailing widget."""

    def __init__(
        self,
        parent: QWidget,
        *,
        eyebrow: str,
        title: str,
        description: str = "",
        trailing: QWidget | None = None,
    ) -> None:
        self.layout = QHBoxLayout()
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(DIALOG_INLINE_GAP)

        # The text column lives in a real widget: capping the description
        # width on a bare sub-layout would also cap the layout's maximum
        # width and shift the whole header toward the centre of the dialog.
        self.text_widget = QWidget(parent)
        text_column = QVBoxLayout(self.text_widget)
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(DIALOG_TIGHT_GAP)

        self.eyebrow_label = QLabel(eyebrow, self.text_widget)
        self.eyebrow_label.setObjectName("eyebrow")
        text_column.addWidget(self.eyebrow_label)

        self.title_label = QLabel(title, self.text_widget)
        self.title_label.setObjectName("dialogTitle")
        self.title_label.setWordWrap(True)
        text_column.addWidget(self.title_label)

        self.description_label: QLabel | None = None
        if description:
            self.description_label = WrappedLabel(description, self.text_widget)
            self.description_label.setObjectName("dialogDescription")
            text_column.addWidget(self.description_label)
        text_column.addStretch(1)

        self.layout.addWidget(self.text_widget, 1, Qt.AlignmentFlag.AlignTop)
        self.trailing: QWidget | None = None
        if trailing is not None:
            self.add_trailing(trailing)

    def add_trailing(self, widget: QWidget) -> None:
        # Horizontal Maximum keeps the trailing control cluster at its
        # natural width so it never stretches across the header.
        widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)
        self.trailing = widget

    def add_to(self, layout: QVBoxLayout) -> None:
        layout.addLayout(self.layout)


class EmptyState(QWidget):
    """Centered two-line empty state: 18/800 title over 13/400 description."""

    def __init__(
        self,
        title: str = "",
        description: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(DIALOG_INLINE_GAP)
        layout.addStretch(1)
        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("detailEmptyTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)
        self.description_label = _CenteredWrappedLabel(description, self)
        self.description_label.setObjectName("detailEmptyText")
        self.description_label.setVisible(bool(description))
        layout.addWidget(self.description_label, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    def set_text(self, title: str, description: str = "") -> None:
        self.title_label.setText(title)
        self.description_label.setText(description)
        self.description_label.setVisible(bool(description))
        self.description_label.sync_height()

    def text(self) -> str:
        """Return the headline sentence (mirrors ``QLabel.text`` for callers)."""
        return self.title_label.text()


__all__ = ["DialogHeader", "EmptyState", "WrappedLabel"]
