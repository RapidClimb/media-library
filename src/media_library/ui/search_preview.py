"""Responsive preview pane for full-text search results (N-09).

The pane owns keyword matching/highlighting and the local action buttons.  It
does not navigate or write anything; ``FullTextSearchDialog`` translates the
``action_requested`` signal into its existing activation protocol.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QColor,
    QPalette,
    QTextCharFormat,
    QTextCursor,
    QTextOption,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .endfield import token_color
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ElidedLabel, ToneFrame
from .paint_kit import SPACE_SCALE, TYPE_SCALE, ui_font, widget_theme


@dataclass(frozen=True, slots=True)
class PreviewData:
    """One result rendered by :class:`SearchPreviewPane`."""

    kind: str
    title: str
    meta: str = ""
    path: str = ""
    snippet: str = ""
    can_reveal: bool = False
    can_locate: bool = False


def keyword_ranges(text: str, query: str) -> list[tuple[int, int]]:
    """Return merged, ordered ``(start, end)`` spans for every query token.

    Matching is case-insensitive for Latin text and exact for CJK; spans use
    offsets into the original ``text`` (``re.IGNORECASE`` keeps indices
    stable even when case folding would change string length).
    """
    if not text or not query.strip():
        return []
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in query.split():
        token = raw.strip()
        key = token.casefold()
        if token and key not in seen:
            seen.add(key)
            tokens.append(token)
    spans: list[tuple[int, int]] = []
    for token in tokens:
        pattern = re.compile(re.escape(token), re.IGNORECASE)
        spans.extend((match.start(), match.end()) for match in pattern.finditer(text))
    if not spans:
        return []
    spans.sort()
    merged: list[tuple[int, int]] = [spans[0]]
    for start, end in spans[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


class SearchPreviewPane(ToneFrame):
    """Preview surface with highlighted matches and result actions."""

    action_requested = Signal(str)

    def __init__(self, translator: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = translator
        self.setObjectName("searchPreviewPane")
        self._data: PreviewData | None = None
        self._query = ""
        self._ranges: list[tuple[int, int]] = []
        self._match_index = 0
        self._match_format = QTextCharFormat()
        self._current_format = QTextCharFormat()
        self._build_ui()
        self.set_result(None, "")

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            SPACE_SCALE["md"], SPACE_SCALE["md"], SPACE_SCALE["md"], SPACE_SCALE["md"]
        )
        layout.setSpacing(SPACE_SCALE["xs"])

        self._title_label = ElidedLabel(self, mode=Qt.TextElideMode.ElideRight)
        self._title_label.setObjectName("searchPreviewTitle")
        layout.addWidget(self._title_label)

        self._meta_label = ElidedLabel(self, mode=Qt.TextElideMode.ElideRight)
        self._meta_label.setObjectName("searchPreviewMeta")
        layout.addWidget(self._meta_label)

        self._path_label = ElidedLabel(self, mode=Qt.TextElideMode.ElideMiddle)
        self._path_label.setObjectName("searchPreviewPath")
        self._path_label.setAccessibleName(t("fulltext.hit.field.path"))
        layout.addWidget(self._path_label)

        self._snippet_view = QPlainTextEdit(self)
        self._snippet_view.setObjectName("searchPreviewSnippet")
        self._snippet_view.setReadOnly(True)
        self._snippet_view.setFrameShape(QFrame.Shape.NoFrame)
        self._snippet_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self._snippet_view.document().setDefaultTextOption(option)
        self._snippet_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._snippet_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._snippet_view.setMinimumHeight(48)
        self._snippet_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._snippet_view.setAccessibleName(t("fulltext.hit.field.snippet"))
        self._snippet_view.setToolTip(t("fulltext.preview.snippet_tooltip"))
        layout.addWidget(self._snippet_view, 1)

        match_row = QHBoxLayout()
        match_row.setContentsMargins(0, 0, 0, 0)
        match_row.setSpacing(SPACE_SCALE["xs"])
        self._match_label = QLabel(self)
        self._match_label.setObjectName("searchPreviewCounter")
        match_row.addWidget(self._match_label, 1)
        self._prev_button = self._make_button(t("fulltext.preview.prev"), "miniButton")
        self._prev_button.setToolTip(t("fulltext.preview.prev_tooltip"))
        self._prev_button.clicked.connect(self.previous_match)
        match_row.addWidget(self._prev_button)
        self._next_button = self._make_button(t("fulltext.preview.next"), "miniButton")
        self._next_button.setToolTip(t("fulltext.preview.next_tooltip"))
        self._next_button.clicked.connect(self.next_match)
        match_row.addWidget(self._next_button)
        layout.addLayout(match_row)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(SPACE_SCALE["xs"])
        self._open_button = self._make_button(t("fulltext.preview.open"), "miniButton")
        self._open_button.setToolTip(t("fulltext.preview.open_tooltip"))
        self._open_button.clicked.connect(lambda: self._emit_action("open"))
        actions.addWidget(self._open_button)
        self._reveal_button = self._make_button(t("fulltext.preview.reveal"), "miniButton")
        self._reveal_button.clicked.connect(lambda: self._emit_action("reveal"))
        actions.addWidget(self._reveal_button)
        self._locate_button = self._make_button(t("fulltext.preview.locate"), "miniButton")
        self._locate_button.clicked.connect(lambda: self._emit_action("locate"))
        actions.addWidget(self._locate_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self._title_label.setFont(ui_font(TYPE_SCALE["body"], 700))
        self._meta_label.setFont(ui_font(TYPE_SCALE["small"], 400))
        self._path_label.setFont(ui_font(TYPE_SCALE["small"], 400))
        self._match_label.setFont(ui_font(TYPE_SCALE["small"], 600))

    def _make_button(self, text: str, object_name: str) -> QPushButton:
        button = QPushButton(text, self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAccessibleName(text)
        return button

    # ------------------------------------------------------------------ state
    @property
    def match_count(self) -> int:
        return len(self._ranges)

    @property
    def current_match_number(self) -> int:
        return self._match_index + 1 if self._ranges else 0

    @property
    def data(self) -> PreviewData | None:
        return self._data

    def apply_polish(self) -> None:
        """Re-apply the larger snippet typography after ``polish_endfield``."""
        theme = widget_theme(self)
        self._snippet_view.setFont(ui_font(TYPE_SCALE["body"], 500))
        palette = self._snippet_view.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(token_color("panel", theme)))
        palette.setColor(QPalette.ColorRole.Text, QColor(token_color("ink", theme)))
        self._snippet_view.setPalette(palette)
        self._match_format = QTextCharFormat()
        self._match_format.setBackground(QColor(token_color("signal", theme)))
        self._match_format.setForeground(QColor(token_color("on_signal", theme)))
        self._current_format = QTextCharFormat()
        self._current_format.setBackground(QColor(token_color("ink", theme)))
        self._current_format.setForeground(QColor(token_color("panel", theme)))
        if self._data is not None:
            self._apply_highlights(scroll=False)

    def set_result(self, data: PreviewData | None, query: str) -> None:
        self._data = data
        self._query = query.strip()
        self._ranges = []
        self._match_index = 0
        t = self._t
        if data is None:
            empty = t("fulltext.preview.empty")
            self._title_label.setText(empty)
            self._title_label.setToolTip("")
            self._meta_label.clear()
            self._meta_label.hide()
            self._path_label.clear()
            self._path_label.setToolTip("")
            self._path_label.hide()
            self._snippet_view.clear()
            self._match_label.clear()
            self._match_label.hide()
            self._open_button.setEnabled(False)
            self._reveal_button.setEnabled(False)
            self._locate_button.setEnabled(False)
            self._open_button.setToolTip(empty)
            self._reveal_button.setToolTip(t("fulltext.preview.reveal_unavailable"))
            self._locate_button.setToolTip(t("fulltext.preview.locate_unavailable"))
            self._prev_button.setEnabled(False)
            self._next_button.setEnabled(False)
            self._prev_button.setToolTip(t("fulltext.preview.no_matches"))
            self._next_button.setToolTip(t("fulltext.preview.no_matches"))
            self._snippet_view.setExtraSelections([])
            return

        self._title_label.setText(data.title)
        self._title_label.setToolTip(data.title)
        self._meta_label.setText(data.meta)
        self._meta_label.setToolTip(data.meta)
        self._meta_label.setVisible(bool(data.meta))
        self._path_label.setText(data.path)
        self._path_label.setToolTip(data.path)
        self._path_label.setVisible(bool(data.path))
        snippet = data.snippet or t("fulltext.preview.metadata_only")
        self._snippet_view.setPlainText(snippet)
        self._ranges = keyword_ranges(snippet, self._query)
        self._open_button.setEnabled(True)
        self._open_button.setToolTip(t("fulltext.preview.open_tooltip"))
        self._reveal_button.setEnabled(bool(data.can_reveal))
        self._reveal_button.setToolTip(
            t("fulltext.preview.reveal_tooltip")
            if data.can_reveal
            else t("fulltext.preview.reveal_unavailable")
        )
        self._locate_button.setEnabled(bool(data.can_locate))
        self._locate_button.setToolTip(
            t("fulltext.preview.locate_tooltip")
            if data.can_locate
            else t("fulltext.preview.locate_unavailable")
        )
        self._match_label.show()
        self._apply_highlights(scroll=True)

    def _apply_highlights(self, *, scroll: bool) -> None:
        selections: list[QTextEdit.ExtraSelection] = []
        doc = self._snippet_view.document()
        for index, (start, end) in enumerate(self._ranges):
            selection = QTextEdit.ExtraSelection()
            cursor = QTextCursor(doc)
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection.cursor = cursor
            selection.format = (
                self._current_format if index == self._match_index else self._match_format
            )
            selections.append(selection)
        self._snippet_view.setExtraSelections(selections)
        t = self._t
        if self._ranges:
            self._match_label.setText(
                t(
                    "fulltext.preview.match",
                    current=self._match_index + 1,
                    total=len(self._ranges),
                )
            )
            self._prev_button.setEnabled(True)
            self._next_button.setEnabled(True)
            self._prev_button.setToolTip(t("fulltext.preview.prev_tooltip"))
            self._next_button.setToolTip(t("fulltext.preview.next_tooltip"))
            if scroll:
                start, end = self._ranges[self._match_index]
                cursor = QTextCursor(doc)
                cursor.setPosition(start)
                cursor.setPosition(end)
                self._snippet_view.setTextCursor(cursor)
                self._snippet_view.ensureCursorVisible()
        else:
            self._match_label.setText(t("fulltext.preview.no_matches"))
            self._prev_button.setEnabled(False)
            self._next_button.setEnabled(False)
            self._prev_button.setToolTip(t("fulltext.preview.no_matches"))
            self._next_button.setToolTip(t("fulltext.preview.no_matches"))
            self._snippet_view.setTextCursor(QTextCursor(doc))

    def previous_match(self) -> None:
        if not self._ranges:
            return
        self._match_index = (self._match_index - 1) % len(self._ranges)
        self._apply_highlights(scroll=True)

    def next_match(self) -> None:
        if not self._ranges:
            return
        self._match_index = (self._match_index + 1) % len(self._ranges)
        self._apply_highlights(scroll=True)

    def _emit_action(self, action: str) -> None:
        if self._data is None:
            return
        self.action_requested.emit(action)
