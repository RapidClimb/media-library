"""Read-only snippet dialog for non-book full-text hits (subtitles / LRC / NFO)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..text_index import TextHit
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, WrappedLabel
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton

if TYPE_CHECKING:
    from ..app import AppContext


class FullTextHitDialog(CenteredDialog):
    """Show the complete indexed snippet of one subtitle / LRC / NFO hit."""

    def __init__(
        self,
        context: AppContext,
        item_title: str,
        hit: TextHit,
        query: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._t = context.translator.tr
        self._hit = hit
        self._query = query.strip()
        self._open_requested = False
        self.setObjectName("fullTextHitDialog")
        self.setWindowTitle(self._t("fulltext.hit.title"))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(560, 420)
        self.resize(640, 480)
        self._build_ui(item_title)
        polish_endfield(self)
        self._fit_to_content()

    def _fit_to_content(self) -> None:
        """Grow the dialog to the height of its wrapped header and rows.

        RV-17: the dialog kept a fixed 640x480 / 560x420 envelope from when
        the header description fit on one line; once it wrapped (and with
        the selectable rows above the snippet) the layout squeezed the
        snippet and let the footer overlap it.  The default height now
        follows the layout, and the minimum height is what the same copy
        needs at the narrowest allowed width.
        """
        root = self.findChild(QWidget, "root")
        layout = root.layout() if root is not None else None
        if layout is None:
            return
        required = max(480, layout.sizeHint().height())
        narrow = layout.heightForWidth(560) if layout.hasHeightForWidth() else 0
        minimum = narrow if narrow > 0 else layout.sizeHint().height()
        self.setMinimumSize(560, max(420, minimum))
        self.resize(640, max(required, minimum))

    @property
    def hit(self) -> TextHit:
        return self._hit

    @property
    def open_requested(self) -> bool:
        return self._open_requested

    def _build_ui(self, item_title: str) -> None:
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

        header = DialogHeader(
            root,
            eyebrow=t("fulltext.hit.badge"),
            title=t("fulltext.hit.title"),
            description=t("fulltext.hit.description"),
        )
        header.add_to(layout)
        layout.addSpacing(16)

        source_label = t(f"fulltext.source.{self._hit.source_kind}")
        rows = [
            ("fulltext.hit.field.item", item_title),
            ("fulltext.hit.field.source", source_label),
            ("fulltext.hit.field.path", self._hit.relative_path),
            ("fulltext.hit.field.chunk", str(self._hit.chunk_index + 1)),
        ]
        for key, value in rows:
            key_label = QLabel(t(key), root)
            key_label.setObjectName("detailKey")
            value_label = WrappedLabel(value, root)
            value_label.setObjectName("detailValue")
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(key_label)
            layout.addSpacing(4)
            layout.addWidget(value_label)
            layout.addSpacing(8)

        snippet_label = QLabel(t("fulltext.hit.field.snippet"), root)
        snippet_label.setObjectName("detailKey")
        layout.addWidget(snippet_label)
        layout.addSpacing(4)
        self._snippet_view = QPlainTextEdit(root)
        self._snippet_view.setObjectName("fulltextHitSnippet")
        self._snippet_view.setReadOnly(True)
        self._snippet_view.setPlainText(self._hit.snippet)
        self._snippet_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._snippet_view.setMinimumHeight(120)
        self._snippet_view.setAccessibleName(t("fulltext.hit.field.snippet"))
        layout.addWidget(self._snippet_view, 1)
        layout.addSpacing(16)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        self._open_button = QPushButton(t("fulltext.hit.open"), root)
        self._open_button.setObjectName("primaryButton")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_item)
        footer.addWidget(self._open_button)
        self._close_button = QPushButton(t("fulltext.hit.close"), root)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.reject)
        footer.addWidget(self._close_button)
        layout.addLayout(footer)

    def _open_item(self) -> None:
        self._open_requested = True
        self.accept()
