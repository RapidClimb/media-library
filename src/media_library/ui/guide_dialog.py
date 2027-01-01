"""In-app feature overview and user guide (bilingual, scrollable)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .dialog_base import CenteredDialog
from .endfield_polish import polish_endfield
from .endfield_widgets import AccentTitle
from .endfield_widgets import ChamferButton as QPushButton

if TYPE_CHECKING:
    from ..app import AppContext

GUIDE_SECTIONS: tuple[str, ...] = (
    "quick_start",
    "library",
    "playback",
    "metadata",
    "tags_bookmarks",
    "organize",
    "backup",
    "settings",
    "faq",
)


class GuideDialog(CenteredDialog):
    """Feature list and day-to-day usage guide opened from Settings."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = context.translator.tr
        self._section_titles: dict[str, QLabel] = {}
        self._section_bodies: dict[str, QLabel] = {}
        self.setObjectName("guideDialog")
        self.setModal(True)
        self.setMinimumSize(760, 560)
        self.resize(880, 760)
        self._build_ui()
        polish_endfield(self)
        self._retranslate()
        context.translator.language_changed.connect(self._on_language_changed)
        self._translator = context.translator
        self.register_cleanup(self._detach_translator, name="guide.detach_translator")

    def _detach_translator(self) -> None:
        try:
            self._translator.language_changed.disconnect(self._on_language_changed)
        except RuntimeError, TypeError:
            pass

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        root = QWidget(self)
        root.setObjectName("guideRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        self._title_label = AccentTitle(root)
        self._title_label.setObjectName("settingsPageTitle")
        header.addWidget(self._title_label, 1)
        self._close_button = QPushButton(root)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self._intro_label = QLabel(root)
        self._intro_label.setObjectName("settingsIntro")
        self._intro_label.setWordWrap(True)
        layout.addWidget(self._intro_label)

        scroll = QScrollArea(root)
        scroll.setObjectName("guideScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        content.setObjectName("guideContent")
        sections_layout = QVBoxLayout(content)
        sections_layout.setContentsMargins(4, 4, 8, 4)
        sections_layout.setSpacing(8)
        for section in GUIDE_SECTIONS:
            title = QLabel(content)
            title.setObjectName("guideSectionTitle")
            title.setWordWrap(True)
            sections_layout.addSpacing(8)
            sections_layout.addWidget(title)
            body = QLabel(content)
            body.setObjectName("guideBody")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            sections_layout.addWidget(body)
            self._section_titles[section] = title
            self._section_bodies[section] = body
        sections_layout.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

    def _on_language_changed(self, _language: str | None = None) -> None:
        self._retranslate()

    def _retranslate(self) -> None:
        t = self._t
        self.setWindowTitle(t("guide.title"))
        self._title_label.setText(t("guide.title"))
        self._close_button.setText(t("settings.close"))
        self._intro_label.setText(t("guide.intro"))
        for section in GUIDE_SECTIONS:
            self._section_titles[section].setText(t(f"guide.{section}.title"))
            self._section_bodies[section].setText(t(f"guide.{section}.body"))
