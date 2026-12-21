"""In-app reader for TXT/EPUB books and CBZ/ZIP comics with saved positions.

Reading page brief (constraint brief before markup)
---------------------------------------------------
Primary   the text body (17 px / 400, 185 % leading, 640 px reading measure) or
          the comic page image.
Secondary the nearby contents: the "目录" toggle (only for books with at least
          two TOC entries) and its side list, previous/next chapter (or page),
          the chapter / page counter, and the "已读 x %" progress readout.
Tertiary  the reading settings in the header (A−, A+, 行距, 版心) and close.
          One primary action per page: the single accent colour is a fill only
          (checked state, selected list row); cut corners mark pressable
          controls; everything else uses 1 px rules and 4/8/12/16/24/32 gaps.

Positions are stored per library item + relative path (schema v21) when the
book is opened from the library, and per normalised absolute path otherwise.
Saving is defensive: a failing database write must never stop the reader from
closing or turning a page.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QKeyEvent,
    QKeySequence,
    QPixmap,
    QResizeEvent,
    QShortcut,
    QShowEvent,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..reader import (
    BookContent,
    ReaderError,
    ReadingPosition,
    ReadingPositions,
    TocEntry,
    comic_locator,
    load_book,
    locate_in_book,
    read_comic_page,
    text_locator,
)
from .dialog_base import CenteredDialog
from .endfield import token_color
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ThemedFrame
from .paint_kit import ui_font

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


def _coerce_index(value: object, default: int = 0) -> int:
    """Best-effort non-negative index from a locator value."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    if isinstance(value, str):
        try:
            return max(0, int(value.strip()))
        except ValueError:
            return default
    return default


class ReaderDialog(CenteredDialog):
    """Show a book or comic page by page and remember where reading stopped.

    When ``item_id`` and ``relative_path`` are given the position follows the
    library item (and survives the root moving); otherwise it is keyed by the
    normalised absolute path. Both fall back to each other, so a position
    saved before the book was part of the library is picked up on first open.
    """

    MIN_FONT_SIZE = 11
    MAX_FONT_SIZE = 36
    DEFAULT_FONT_SIZE = 17
    FONT_STEP = 2
    # Reading measure: the text column stays at 40rem (640 px at the default
    # 17 px body, about 38 CJK glyphs per line) on wide windows and shrinks
    # fluidly on narrower ones.  The measure widens with the font so A+ keeps
    # roughly the same characters per line; 版心 cycles between three widths.
    MEASURE_WIDTH = 640
    MEASURE_PADDING = 32
    MEASURE_WIDTHS = (520, 640, 760)
    MEASURE_KEYS = ("narrow", "normal", "wide")
    DEFAULT_MEASURE_INDEX = 1
    LINE_HEIGHT_PERCENT = 185
    LINE_HEIGHT_PERCENTS = (160, 185, 210)
    LINE_SPACING_KEYS = ("tight", "normal", "loose")
    DEFAULT_LINE_SPACING_INDEX = 1
    TOC_WIDTH = 240
    TOC_MAX_LEVEL = 3

    def __init__(
        self,
        context: AppContext,
        path: Path | str,
        parent: QWidget | None = None,
        *,
        item_id: int | None = None,
        relative_path: str = "",
        jump_query: str = "",
        jump_char: int | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._path = Path(path)
        self._t = context.translator.tr
        self._positions = ReadingPositions(context.database)
        self._item_id = (
            int(item_id) if isinstance(item_id, int) and not isinstance(item_id, bool) else None
        )
        self._relative_path = (
            relative_path if self._item_id is not None and isinstance(relative_path, str) else ""
        )
        self._content: BookContent | None = None
        self._error: str | None = None
        self._message_kind: str | None = None
        self._chapter_index = 0
        self._page_index = 0
        self._font_size = self.DEFAULT_FONT_SIZE
        self._line_spacing_index = self.DEFAULT_LINE_SPACING_INDEX
        self._line_height_percent = self.LINE_HEIGHT_PERCENT
        self._measure_index = self.DEFAULT_MEASURE_INDEX
        self._measure_width = self.MEASURE_WIDTH
        settings = getattr(context, "settings", None)
        if settings is not None:
            stored_font = getattr(settings, "reader_font_size", self.DEFAULT_FONT_SIZE)
            if (
                isinstance(stored_font, int)
                and not isinstance(stored_font, bool)
                and self.MIN_FONT_SIZE <= stored_font <= self.MAX_FONT_SIZE
            ):
                self._font_size = stored_font
            stored_line = getattr(settings, "reader_line_height", self.LINE_HEIGHT_PERCENT)
            if stored_line in self.LINE_HEIGHT_PERCENTS:
                self._line_spacing_index = self.LINE_HEIGHT_PERCENTS.index(stored_line)
                self._line_height_percent = stored_line
            stored_measure = getattr(settings, "reader_measure", self.MEASURE_WIDTH)
            if stored_measure in self.MEASURE_WIDTHS:
                self._measure_index = self.MEASURE_WIDTHS.index(stored_measure)
                self._measure_width = stored_measure
        self._progress_percent = 0.0
        self._toc_entries: tuple[TocEntry, ...] = ()
        self._toc_items: list[QListWidgetItem] = []
        self._toc_visible = False
        self._page_pixmap: QPixmap | None = None
        self._page_load_error: str | None = None
        self._scaled_target: QSize | None = None
        self._pending_text_char: int | None = None
        self._restore_scheduled = False
        self._jump_query = jump_query.strip() if isinstance(jump_query, str) else ""
        self._jump_char = (
            max(0, jump_char)
            if isinstance(jump_char, int) and not isinstance(jump_char, bool)
            else None
        )
        self._highlight_active = False
        self._jump_chapter_index: int | None = None
        self._jump_anchor_char = 0

        self.setObjectName("readerDialog")
        self.setWindowTitle(self._t("reader.window_title", title=self._path.stem))
        self.setModal(True)
        self.setMinimumSize(880, 620)
        self.resize(1100, 800)
        self._build_ui()
        polish_endfield(self)
        self._load()
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ public state
    @property
    def path(self) -> Path:
        return self._path

    @property
    def item_id(self) -> int | None:
        return self._item_id

    @property
    def relative_path(self) -> str:
        return self._relative_path

    @property
    def content(self) -> BookContent | None:
        return self._content

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def is_comic(self) -> bool:
        return self._content is not None and self._content.is_comic

    @property
    def chapter_index(self) -> int:
        return self._chapter_index

    @property
    def page_index(self) -> int:
        return self._page_index

    @property
    def progress_percent(self) -> float:
        return self._progress_percent

    @property
    def font_size(self) -> int:
        return self._font_size

    @property
    def line_height_percent(self) -> int:
        return self._line_height_percent

    @property
    def measure_width(self) -> int:
        return self._measure_width

    @property
    def toc_visible(self) -> bool:
        return self._toc_visible

    # ------------------------------------------------------------------ construction
    def _button(self, text: str, parent: QWidget) -> QPushButton:
        button = QPushButton(text, parent)
        button.setObjectName("secondaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.setDefault(False)
        return button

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

        header = QHBoxLayout()
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        badge = QLabel(t("reader.badge"), root)
        badge.setObjectName("eyebrow")
        self._title_label = QLabel(self._path.stem, root)
        self._title_label.setObjectName("dialogTitle")
        self._title_label.setWordWrap(True)
        heading.addWidget(badge)
        heading.addWidget(self._title_label)
        header.addLayout(heading, 1)

        # Reading settings: text-only, so they live in the header cluster and
        # hide entirely for comics.
        self._text_settings = QWidget(root)
        settings_bar = QHBoxLayout(self._text_settings)
        settings_bar.setContentsMargins(0, 0, 0, 0)
        settings_bar.setSpacing(8)
        self._font_smaller_button = self._button("A−", self._text_settings)
        self._font_smaller_button.setToolTip(t("reader.font_smaller"))
        self._font_smaller_button.setAccessibleName(t("reader.font_smaller"))
        self._font_smaller_button.clicked.connect(lambda: self._change_font(-self.FONT_STEP))
        self._font_larger_button = self._button("A+", self._text_settings)
        self._font_larger_button.setToolTip(t("reader.font_larger"))
        self._font_larger_button.setAccessibleName(t("reader.font_larger"))
        self._font_larger_button.clicked.connect(lambda: self._change_font(self.FONT_STEP))
        self._line_spacing_button = self._button("", self._text_settings)
        self._line_spacing_button.setToolTip(t("reader.line_spacing_tooltip"))
        self._line_spacing_button.setAccessibleName(t("reader.line_spacing_tooltip"))
        self._line_spacing_button.clicked.connect(self._cycle_line_spacing)
        self._measure_button = self._button("", self._text_settings)
        self._measure_button.setToolTip(t("reader.measure_tooltip"))
        self._measure_button.setAccessibleName(t("reader.measure_tooltip"))
        self._measure_button.clicked.connect(self._cycle_measure)
        settings_bar.addWidget(self._font_smaller_button)
        settings_bar.addWidget(self._font_larger_button)
        settings_bar.addWidget(self._line_spacing_button)
        settings_bar.addWidget(self._measure_button)
        header.addWidget(self._text_settings, 0, Qt.AlignmentFlag.AlignTop)

        self._close_button = self._button(t("reader.close"), root)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(12)

        # Text controls: contents toggle, chapter navigation and progress.
        self._text_controls = QWidget(root)
        text_bar = QHBoxLayout(self._text_controls)
        text_bar.setContentsMargins(0, 0, 0, 0)
        text_bar.setSpacing(8)
        self._toc_button = self._button(t("reader.toc"), self._text_controls)
        self._toc_button.setCheckable(True)
        self._toc_button.setToolTip(t("reader.toc_toggle_tooltip"))
        self._toc_button.setAccessibleName(t("reader.toc"))
        self._toc_button.toggled.connect(self._on_toc_toggled)
        self._toc_button.hide()
        self._chapter_prev_button = self._button(t("reader.chapter_prev"), self._text_controls)
        self._chapter_prev_button.clicked.connect(lambda: self._go_chapter(-1))
        self._chapter_counter_label = QLabel(self._text_controls)
        self._chapter_counter_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._chapter_counter_label.setMinimumWidth(110)
        self._chapter_next_button = self._button(t("reader.chapter_next"), self._text_controls)
        self._chapter_next_button.clicked.connect(lambda: self._go_chapter(1))
        text_bar.addWidget(self._toc_button)
        text_bar.addWidget(self._chapter_prev_button)
        text_bar.addWidget(self._chapter_counter_label)
        text_bar.addWidget(self._chapter_next_button)
        text_bar.addStretch(1)
        self._text_progress_label = self._make_progress_label(self._text_controls)
        text_bar.addWidget(self._text_progress_label)
        layout.addWidget(self._text_controls)

        # Comic controls: page navigation, hint and progress.
        self._comic_controls = QWidget(root)
        comic_bar = QHBoxLayout(self._comic_controls)
        comic_bar.setContentsMargins(0, 0, 0, 0)
        comic_bar.setSpacing(8)
        self._prev_page_button = self._button(t("reader.prev_page"), self._comic_controls)
        self._prev_page_button.clicked.connect(lambda: self._go_page(-1))
        self._page_counter_label = QLabel(self._comic_controls)
        self._page_counter_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_counter_label.setMinimumWidth(110)
        self._next_page_button = self._button(t("reader.next_page"), self._comic_controls)
        self._next_page_button.clicked.connect(lambda: self._go_page(1))
        self._comic_hint_label = QLabel(t("reader.hint"), self._comic_controls)
        self._comic_hint_label.setObjectName("metadataHint")
        self._comic_progress_label = self._make_progress_label(self._comic_controls)
        comic_bar.addWidget(self._prev_page_button)
        comic_bar.addWidget(self._page_counter_label)
        comic_bar.addWidget(self._next_page_button)
        comic_bar.addStretch(1)
        comic_bar.addWidget(self._comic_hint_label)
        comic_bar.addWidget(self._comic_progress_label)
        layout.addWidget(self._comic_controls)
        layout.addSpacing(8)

        self._stack = QStackedWidget(root)
        self._build_text_page()
        self._build_comic_page()
        self._message_label = QLabel(self._stack)
        self._message_label.setObjectName("readerMessage")
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message_label.setWordWrap(True)
        self._message_label.setMinimumSize(420, 320)
        self._stack.addWidget(self._message_label)
        layout.addWidget(self._stack, 1)

        self._text_settings.hide()
        self._text_controls.hide()
        self._comic_controls.hide()
        self._install_comic_shortcuts()
        self._stack.setCurrentWidget(self._message_label)

    def _make_progress_label(self, parent: QWidget) -> QLabel:
        label = QLabel(parent)
        label.setObjectName("readerProgress")
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setAccessibleName(self._t("reader.progress_accessible"))
        return label

    def _build_text_page(self) -> None:
        t = self._t
        self._text_page = QWidget(self._stack)
        page_layout = QHBoxLayout(self._text_page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        # Contents side panel: collapsed by default so the page stays quiet.
        self._toc_panel = ThemedFrame(self._text_page)
        self._toc_panel.setObjectName("readerToc")
        self._toc_panel.setFixedWidth(self.TOC_WIDTH)
        toc_layout = QVBoxLayout(self._toc_panel)
        toc_layout.setContentsMargins(16, 16, 16, 16)
        toc_layout.setSpacing(8)
        self._toc_badge = QLabel(t("reader.toc_badge"), self._toc_panel)
        self._toc_badge.setObjectName("eyebrow")
        self._toc_title = QLabel(t("reader.toc"), self._toc_panel)
        self._toc_title.setObjectName("readerTocTitle")
        self._toc_list = QListWidget(self._toc_panel)
        self._toc_list.setObjectName("readerTocList")
        self._toc_list.setAccessibleName(t("reader.toc_accessible"))
        self._toc_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._toc_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._toc_list.setWordWrap(True)
        self._toc_list.setFrameShape(QFrame.Shape.NoFrame)
        self._toc_list.itemClicked.connect(self._on_toc_item_chosen)
        self._toc_list.itemActivated.connect(self._on_toc_item_chosen)
        toc_layout.addWidget(self._toc_badge)
        toc_layout.addWidget(self._toc_title)
        toc_layout.addWidget(self._toc_list, 1)
        self._toc_panel.hide()
        page_layout.addWidget(self._toc_panel)

        page_layout.addStretch(1)

        # The reading column: a paper panel holding the chapter heading and
        # the text body, capped at the reading measure and centred on the page.
        self._text_column = ThemedFrame(self._text_page)
        self._text_column.setObjectName("readerPaper")
        self._text_column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._text_column.setMaximumWidth(self.MEASURE_WIDTH + 2 * self.MEASURE_PADDING)
        text_layout = QVBoxLayout(self._text_column)
        text_layout.setContentsMargins(
            self.MEASURE_PADDING,
            self.MEASURE_PADDING,
            self.MEASURE_PADDING,
            self.MEASURE_PADDING,
        )
        text_layout.setSpacing(12)
        self._chapter_title_label = QLabel("", self._text_column)
        self._chapter_title_label.setObjectName("readerChapterTitle")
        self._chapter_title_label.setWordWrap(True)
        self._chapter_title_label.hide()
        text_layout.addWidget(self._chapter_title_label)
        self._text_edit = QPlainTextEdit(self._text_column)
        self._text_edit.setObjectName("readerText")
        self._text_edit.setReadOnly(True)
        self._text_edit.setFrameShape(QFrame.Shape.NoFrame)
        self._text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._text_edit.setTabChangesFocus(True)
        self._text_edit.setAccessibleName(t("reader.text_accessible"))
        self._text_edit.document().setDocumentMargin(0)
        self._text_edit.verticalScrollBar().valueChanged.connect(self._on_text_scrolled)
        self._text_edit.installEventFilter(self)
        self._text_edit.viewport().installEventFilter(self)
        text_layout.addWidget(self._text_edit, 1)

        page_layout.addWidget(self._text_column, 64)
        page_layout.addStretch(1)
        self._stack.addWidget(self._text_page)

    def _build_comic_page(self) -> None:
        t = self._t
        self._comic_page = QWidget(self._stack)
        comic_layout = QVBoxLayout(self._comic_page)
        comic_layout.setContentsMargins(0, 0, 0, 0)
        self._page_label = QLabel(self._comic_page)
        self._page_label.setObjectName("readerPage")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setWordWrap(True)
        self._page_label.setMinimumSize(420, 320)
        self._page_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._page_label.setAccessibleName(t("reader.page_accessible"))
        # The label gets its final geometry only after the dialog is laid
        # out / shown, so rescale whenever the label itself is resized.
        self._page_label.installEventFilter(self)
        comic_layout.addWidget(self._page_label)
        self._stack.addWidget(self._comic_page)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        page_label = getattr(self, "_page_label", None)
        if watched is page_label and event.type() == QEvent.Type.Resize:
            self._rescale_page()
        edit = getattr(self, "_text_edit", None)
        if edit is not None and watched in (edit, edit.viewport()):
            if event.type() == QEvent.Type.ShortcutOverride and self._is_text_nav_key(event):
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress and self._handle_text_key(event):
                return True
        return super().eventFilter(watched, event)

    def _install_comic_shortcuts(self) -> None:
        bindings: list[tuple[str, object]] = [
            ("Left", lambda: self._go_page(-1)),
            ("PgUp", lambda: self._go_page(-1)),
            ("Right", lambda: self._go_page(1)),
            ("PgDown", lambda: self._go_page(1)),
            ("Home", lambda: self._go_page_to(0)),
            ("End", lambda: self._go_page_to(len(self._content.pages) - 1 if self._content else 0)),
        ]
        self._comic_shortcuts: list[QShortcut] = []
        for sequence, slot in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.setEnabled(False)
            shortcut.activated.connect(slot)
            self._comic_shortcuts.append(shortcut)

    def _enable_comic_shortcuts(self, enabled: bool) -> None:
        for shortcut in self._comic_shortcuts:
            shortcut.setEnabled(enabled)

    # ------------------------------------------------------------------ loading
    def _load(self) -> None:
        try:
            content = load_book(self._path)
        except ReaderError as exc:
            self._show_error(str(exc))
            return
        except Exception as exc:  # a broken file must never crash the dialog
            logger.exception("Unexpected failure while opening %s", self._path)
            self._show_error(str(exc))
            return
        self._content = content
        title = content.title or self._path.stem
        self.setWindowTitle(self._t("reader.window_title", title=title))
        self._title_label.setText(title)
        if content.is_empty:
            self._show_message(self._t("reader.empty"), kind="empty")
            return
        saved = self._parse_saved_position()
        if content.is_comic:
            self._setup_comic(saved)
        else:
            self._setup_text(saved)

    def _read_position(self) -> ReadingPosition | None:
        if self._item_id is not None and self._relative_path:
            position = self._positions.get_for_item(self._item_id, self._relative_path)
            if position is not None:
                return position
        return self._positions.get(self._path)

    def _parse_saved_position(self) -> dict[str, object] | None:
        try:
            position = self._read_position()
        except Exception:
            logger.exception("Could not read reading position for %s", self._path)
            return None
        if position is None:
            return None
        try:
            data = json.loads(position.locator)
        except (TypeError, ValueError):
            logger.warning("Ignoring malformed reading locator for %s", self._path)
            return None
        return data if isinstance(data, dict) else None

    def _show_message(self, text: str, *, kind: str) -> None:
        self._message_kind = kind
        self._message_label.setText(text)
        self._stack.setCurrentWidget(self._message_label)
        self._text_controls.hide()
        self._comic_controls.hide()
        self._text_settings.hide()
        self._set_toc_visible(False)
        self._toc_panel.hide()
        self._enable_comic_shortcuts(False)

    def _show_error(self, detail: str) -> None:
        self._error = detail
        text = (
            self._t("reader.error_message", detail=detail)
            if detail.strip()
            else self._t("reader.error_title")
        )
        self._show_message(text, kind="error")

    def _setup_text(self, saved: dict[str, object] | None) -> None:
        content = self._content
        if content is None or not content.chapters:
            self._show_message(self._t("reader.empty"), kind="empty")
            return
        chapter_index = 0
        char = 0
        if saved is not None and saved.get("kind") == "text":
            chapter_index = min(_coerce_index(saved.get("chapter")), len(content.chapters) - 1)
            char = _coerce_index(saved.get("char"))
        if self._jump_query or self._jump_char is not None:
            located = locate_in_book(content, self._jump_query, self._jump_char)
            if located is not None:
                chapter_index, char = located
                self._highlight_active = bool(self._jump_query)
                self._jump_chapter_index = chapter_index
                self._jump_anchor_char = char
        self._chapter_index = chapter_index
        self._pending_text_char = char if char > 0 else None
        self._message_kind = None
        self._stack.setCurrentWidget(self._text_page)
        self._text_settings.show()
        self._text_controls.show()
        self._comic_controls.hide()
        self._enable_comic_shortcuts(False)
        self._setup_toc()
        self._update_setting_buttons()
        self._apply_font()
        self._load_chapter()

    def _load_chapter(self) -> None:
        content = self._content
        if content is None or not content.chapters:
            return
        index = max(0, min(self._chapter_index, len(content.chapters) - 1))
        self._chapter_index = index
        chapter = content.chapters[index]
        self._text_edit.setPlainText(chapter.text)
        self._apply_font()
        self._apply_line_height()
        self._apply_search_highlights()
        self._text_edit.verticalScrollBar().setValue(0)
        self._chapter_title_label.setText(chapter.title)
        self._chapter_title_label.setVisible(bool(chapter.title))
        self._update_chapter_controls()
        self._refresh_toc_current()
        self._update_progress()

    def _update_chapter_controls(self) -> None:
        content = self._content
        if content is None:
            return
        total = len(content.chapters)
        multi = total > 1
        self._chapter_prev_button.setVisible(multi)
        self._chapter_counter_label.setVisible(multi)
        self._chapter_next_button.setVisible(multi)
        self._chapter_counter_label.setText(
            self._t("reader.chapter_counter", index=self._chapter_index + 1, total=total)
        )
        self._chapter_prev_button.setEnabled(self._chapter_index > 0)
        self._chapter_next_button.setEnabled(self._chapter_index < total - 1)

    def _setup_comic(self, saved: dict[str, object] | None) -> None:
        content = self._content
        if content is None or not content.pages:
            self._show_message(self._t("reader.empty"), kind="empty")
            return
        page_index = 0
        if saved is not None and saved.get("kind") == "comic":
            page_index = min(_coerce_index(saved.get("index")), len(content.pages) - 1)
        self._page_index = page_index
        self._message_kind = None
        self._stack.setCurrentWidget(self._comic_page)
        self._text_settings.hide()
        self._text_controls.hide()
        self._toc_button.hide()
        self._set_toc_visible(False)
        self._comic_controls.show()
        self._enable_comic_shortcuts(True)
        self._load_comic_page()

    # ------------------------------------------------------------------ contents (EPUB TOC)
    def _setup_toc(self) -> None:
        content = self._content
        entries = tuple(content.toc) if content is not None else ()
        self._toc_entries = entries
        self._toc_list.clear()
        self._toc_items = []
        multi = len(entries) >= 2
        self._toc_button.setVisible(multi)
        if not multi:
            self._set_toc_visible(False)
            return
        for position, entry in enumerate(entries, start=1):
            level = max(0, min(int(entry.level), self.TOC_MAX_LEVEL))
            indent = "    " * level
            row = QListWidgetItem(f"{indent}{position:02d}  {entry.title}")
            row.setData(Qt.ItemDataRole.UserRole, entry.chapter)
            row.setToolTip(entry.title)
            self._toc_list.addItem(row)
            self._toc_items.append(row)
        self._toc_button.setEnabled(True)

    def _set_toc_visible(self, visible: bool) -> None:
        self._toc_visible = bool(visible) and bool(self._toc_items)
        self._toc_panel.setVisible(self._toc_visible)
        if self._toc_button.isChecked() != self._toc_visible:
            self._toc_button.blockSignals(True)
            self._toc_button.setChecked(self._toc_visible)
            self._toc_button.blockSignals(False)
        if self._toc_visible:
            self._refresh_toc_current()

    def _on_toc_toggled(self, checked: bool) -> None:
        self._set_toc_visible(bool(checked))

    def _on_toc_item_chosen(self, item: QListWidgetItem) -> None:
        chapter = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(chapter, int) and not isinstance(chapter, bool):
            self._go_chapter_to(chapter)

    def _refresh_toc_current(self) -> None:
        if not self._toc_items:
            return
        target: int | None = None
        for position, row in enumerate(self._toc_items):
            chapter = row.data(Qt.ItemDataRole.UserRole)
            is_current = chapter == self._chapter_index
            row.setFont(ui_font(13, 700 if is_current else 400))
            if is_current and target is None:
                target = position
        if target is not None:
            self._toc_list.setCurrentRow(target)
            if self._toc_visible:
                self._toc_list.scrollToItem(self._toc_items[target])

    def _go_chapter_to(self, target: int) -> None:
        content = self._content
        if content is None or content.is_comic or not content.chapters:
            return
        target = max(0, min(int(target), len(content.chapters) - 1))
        if target == self._chapter_index:
            return
        self._save_position()
        self._chapter_index = target
        self._pending_text_char = None
        if self._highlight_active and target != self._jump_chapter_index:
            self._highlight_active = False
        self._load_chapter()
        self._save_position()

    # ------------------------------------------------------------------ text helpers
    def _change_font(self, delta: int) -> None:
        target = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, self._font_size + delta))
        if target == self._font_size:
            return
        self._font_size = target
        self._apply_font()
        self._update_font_buttons()
        self._persist_reader_preferences()

    def _cycle_line_spacing(self) -> None:
        self._line_spacing_index = (self._line_spacing_index + 1) % len(self.LINE_HEIGHT_PERCENTS)
        self._line_height_percent = self.LINE_HEIGHT_PERCENTS[self._line_spacing_index]
        self._apply_line_height()
        self._update_setting_buttons()
        self._update_progress()
        self._persist_reader_preferences()

    def _cycle_measure(self) -> None:
        self._measure_index = (self._measure_index + 1) % len(self.MEASURE_WIDTHS)
        self._measure_width = self.MEASURE_WIDTHS[self._measure_index]
        self._apply_font()
        self._update_setting_buttons()
        self._update_progress()
        self._persist_reader_preferences()

    def _persist_reader_preferences(self) -> None:
        """Persist the global reader layout (font size / leading / measure).

        A failing settings write must never interrupt reading, matching the
        defensive strategy used when saving reading positions.
        """
        context = self._context
        store = getattr(context, "settings_store", None)
        settings = getattr(context, "settings", None)
        if store is None or settings is None:
            return
        try:
            candidate = replace(
                settings,
                reader_font_size=self._font_size,
                reader_line_height=self._line_height_percent,
                reader_measure=self._measure_width,
            )
            if candidate == settings:
                return
            store.save(candidate)
            context.settings = candidate
        except Exception:
            logger.exception("Could not persist reader layout preference")

    def _apply_font(self) -> None:
        self._text_edit.setFont(ui_font(self._font_size, 400))
        measure = int(round(self._measure_width * self._font_size / self.DEFAULT_FONT_SIZE))
        self._text_column.setMaximumWidth(measure + 2 * self.MEASURE_PADDING)
        self._update_font_buttons()

    def _apply_line_height(self) -> None:
        document = self._text_edit.document()
        cursor = QTextCursor(document)
        cursor.select(QTextCursor.SelectionType.Document)
        block_format = QTextBlockFormat()
        block_format.setLineHeight(
            float(self._line_height_percent),
            QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
        )
        cursor.mergeBlockFormat(block_format)

    def _apply_search_highlights(self) -> None:
        """Highlight every visible match of the full-text jump query.

        Only the located chapter is highlighted; navigating to another chapter
        clears the highlight.  The colour uses the single accent fill
        (``signal`` / ``on_signal``) so it stays within the Endfield palette.
        """
        if (
            not self._highlight_active
            or not self._jump_query
            or self._jump_chapter_index != self._chapter_index
        ):
            self._text_edit.setExtraSelections([])
            return
        text = self._text_edit.toPlainText()
        folded = text.casefold()
        needle = self._jump_query.casefold()
        if not needle:
            self._text_edit.setExtraSelections([])
            return
        background = QColor(token_color("signal"))
        foreground = QColor(token_color("on_signal"))
        selections: list[QTextEdit.ExtraSelection] = []
        search_from = 0
        while len(selections) < 500:
            found = folded.find(needle, search_from)
            if found < 0:
                break
            cursor = QTextCursor(self._text_edit.document())
            cursor.setPosition(found)
            cursor.setPosition(
                found + max(1, len(self._jump_query)), QTextCursor.MoveMode.KeepAnchor
            )
            fmt = QTextCharFormat()
            fmt.setBackground(background)
            fmt.setForeground(foreground)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = fmt
            selections.append(selection)
            search_from = found + 1
        self._text_edit.setExtraSelections(selections)

    def _update_font_buttons(self) -> None:
        self._font_smaller_button.setEnabled(self._font_size > self.MIN_FONT_SIZE)
        self._font_larger_button.setEnabled(self._font_size < self.MAX_FONT_SIZE)

    def _update_setting_buttons(self) -> None:
        t = self._t
        spacing_key = self.LINE_SPACING_KEYS[self._line_spacing_index]
        spacing_text = t("reader.line_spacing", value=t(f"reader.line_spacing.{spacing_key}"))
        self._line_spacing_button.setText(spacing_text)
        self._line_spacing_button.setAccessibleName(spacing_text)
        measure_key = self.MEASURE_KEYS[self._measure_index]
        measure_text = t("reader.measure", value=t(f"reader.measure.{measure_key}"))
        self._measure_button.setText(measure_text)
        self._measure_button.setAccessibleName(measure_text)

    def _current_text_char(self) -> int:
        # Before the queued restore ran the scrollbar is still at the top;
        # keep the pending character so an immediate close cannot clobber it.
        if self._pending_text_char is not None and self._text_edit.verticalScrollBar().value() == 0:
            return self._pending_text_char
        position = self._text_edit.cursorForPosition(QPoint(0, 0)).position()
        return max(0, int(position))

    def _update_progress(self) -> None:
        content = self._content
        if content is None or self._message_kind is not None:
            return
        if content.is_comic:
            if not content.pages:
                return
            index = max(0, min(self._page_index, len(content.pages) - 1))
            percent = (index + 1) / len(content.pages) * 100.0
        else:
            if not content.chapters:
                return
            index = max(0, min(self._chapter_index, len(content.chapters) - 1))
            chapter = content.chapters[index]
            char = min(self._current_text_char(), len(chapter.text))
            before = sum(len(item.text) for item in content.chapters[:index])
            total = max(1, content.total_chars)
            percent = min(100.0, max(0.0, (before + char) / total * 100.0))
        self._progress_percent = percent
        text = self._t("reader.progress", percent=f"{percent:.0f}")
        self._text_progress_label.setText(text)
        self._comic_progress_label.setText(text)

    def _on_text_scrolled(self, _value: int) -> None:
        self._update_progress()

    def _restore_text_position(self) -> None:
        self._restore_scheduled = False
        pending = self._pending_text_char
        if pending is None or self._content is None or self._content.is_comic:
            return
        if not self.isVisible():
            # The dialog was closed before the queued restore ran; keep the
            # pending character so an immediate close cannot overwrite it.
            return
        self._pending_text_char = None
        text = self._text_edit.toPlainText()
        block = self._text_edit.document().findBlock(min(pending, len(text)))
        if block.isValid():
            self._text_edit.verticalScrollBar().setValue(block.blockNumber())
        self._update_progress()

    def _save_text_position(self) -> None:
        content = self._content
        if content is None or not content.chapters:
            return
        index = max(0, min(self._chapter_index, len(content.chapters) - 1))
        chapter = content.chapters[index]
        char = min(self._current_text_char(), len(chapter.text))
        before = sum(len(item.text) for item in content.chapters[:index])
        total = max(1, content.total_chars)
        percent = min(100.0, max(0.0, (before + char) / total * 100.0))
        self._persist(text_locator(index, char), percent)

    # ------------------------------------------------------------------ keyboard paging
    @staticmethod
    def _has_blocking_modifier(event: QKeyEvent) -> bool:
        blocked = (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        return bool(event.modifiers() & blocked)

    def _is_text_nav_key(self, event: QKeyEvent) -> bool:
        if self._content is None or self._content.is_comic or self._message_kind is not None:
            return False
        if self._has_blocking_modifier(event):
            return False
        return event.key() in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_PageDown,
            Qt.Key.Key_Space,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
        )

    def _handle_text_key(self, event: QKeyEvent) -> bool:
        if not self._is_text_nav_key(event):
            return False
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
            self._scroll_text_page(-1)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self._scroll_text_page(1)
        elif key == Qt.Key.Key_Home:
            self._text_edit.verticalScrollBar().setValue(0)
            self._update_progress()
        elif key == Qt.Key.Key_End:
            bar = self._text_edit.verticalScrollBar()
            bar.setValue(bar.maximum())
            self._update_progress()
        event.accept()
        return True

    def _scroll_text_page(self, direction: int) -> None:
        """Scroll one screen; crossing a chapter edge turns to the adjacent chapter."""
        content = self._content
        if content is None or content.is_comic or not content.chapters:
            return
        bar = self._text_edit.verticalScrollBar()
        value = bar.value()
        maximum = bar.maximum()
        step = max(1, bar.pageStep())
        if direction < 0:
            if value <= 0:
                if self._chapter_index > 0:
                    self._go_chapter_landing(-1, at_end=True)
                return
            bar.setValue(max(0, value - step))
            return
        if value >= maximum:
            if self._chapter_index < len(content.chapters) - 1:
                self._go_chapter_landing(1, at_end=False)
            return
        bar.setValue(min(maximum, value + step))

    def _go_chapter_landing(self, delta: int, *, at_end: bool) -> None:
        content = self._content
        if content is None or content.is_comic or not content.chapters:
            return
        target = self._chapter_index + delta
        if target < 0 or target >= len(content.chapters):
            return
        self._save_position()
        self._chapter_index = target
        self._pending_text_char = None
        if self._highlight_active and target != self._jump_chapter_index:
            self._highlight_active = False
        self._load_chapter()
        if at_end:
            bar = self._text_edit.verticalScrollBar()
            bar.setValue(bar.maximum())
        self._update_progress()
        self._save_position()

    # ------------------------------------------------------------------ comic helpers
    def _load_comic_page(self) -> None:
        content = self._content
        if content is None or not content.pages:
            return
        index = max(0, min(self._page_index, len(content.pages) - 1))
        self._page_index = index
        name = content.pages[index]
        try:
            data = read_comic_page(self._path, name)
            pixmap = QPixmap()
            if not pixmap.loadFromData(data):
                raise ReaderError(f"invalid image data for {name}")
        except Exception as exc:
            logger.warning("Could not display comic page %s in %s: %s", name, self._path, exc)
            self._page_pixmap = None
            self._page_load_error = str(exc)
            self._scaled_target = None
            self._page_label.setPixmap(QPixmap())
            self._page_label.setText(self._t("reader.page_error", name=Path(name).name))
        else:
            self._page_pixmap = pixmap
            self._page_load_error = None
            self._scaled_target = None
            self._rescale_page()
        self._update_comic_controls()
        self._update_progress()

    def _rescale_page(self) -> None:
        if self._page_pixmap is None or self._page_pixmap.isNull():
            return
        target = self._page_label.size()
        if target.width() <= 1 or target.height() <= 1:
            return
        if target == self._scaled_target:
            return
        scaled = self._page_pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._scaled_target = target
        self._page_label.setPixmap(scaled)

    def _update_comic_controls(self) -> None:
        content = self._content
        if content is None:
            return
        total = len(content.pages)
        self._page_counter_label.setText(
            self._t("reader.page_counter", index=self._page_index + 1, total=total)
        )
        self._prev_page_button.setEnabled(self._page_index > 0)
        self._next_page_button.setEnabled(self._page_index < total - 1)

    def _save_comic_position(self) -> None:
        content = self._content
        if content is None or not content.pages:
            return
        index = max(0, min(self._page_index, len(content.pages) - 1))
        percent = (index + 1) / len(content.pages) * 100.0
        self._persist(comic_locator(index), percent)

    # ------------------------------------------------------------------ navigation
    def _go_chapter(self, delta: int) -> None:
        content = self._content
        if content is None or content.is_comic or not content.chapters:
            return
        target = self._chapter_index + delta
        if target < 0 or target >= len(content.chapters):
            return
        self._go_chapter_to(target)

    def _go_page(self, delta: int) -> None:
        content = self._content
        if content is None or not content.is_comic or not content.pages:
            return
        self._go_page_to(self._page_index + delta)

    def _go_page_to(self, index: int) -> None:
        content = self._content
        if content is None or not content.is_comic or not content.pages:
            return
        target = max(0, min(int(index), len(content.pages) - 1))
        if target == self._page_index:
            return
        self._page_index = target
        self._load_comic_page()
        self._save_position()

    # ------------------------------------------------------------------ persistence
    def _persist(self, locator: str, percent: float) -> None:
        try:
            if self._item_id is not None and self._relative_path:
                self._positions.save_for_item(
                    self._item_id, self._relative_path, self._path, locator, percent
                )
            else:
                self._positions.save(self._path, locator, percent)
        except Exception:
            logger.exception("Could not save reading position for %s", self._path)

    def _save_position(self) -> None:
        if self._content is None or self._message_kind is not None:
            return
        if self._content.is_comic:
            self._save_comic_position()
        else:
            self._save_text_position()

    # ------------------------------------------------------------------ window events
    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._pending_text_char is not None and not self._restore_scheduled:
            self._restore_scheduled = True
            QTimer.singleShot(0, self._restore_text_position)
        if self.is_comic and self._message_kind is None:
            QTimer.singleShot(0, self._rescale_page)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self.is_comic and self._message_kind is None:
            self._rescale_page()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._message_kind is None:
            if self.is_comic:
                if self._has_blocking_modifier(event):
                    super().keyPressEvent(event)
                    return
                key = event.key()
                if key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
                    self._go_page(-1)
                    event.accept()
                    return
                if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
                    self._go_page(1)
                    event.accept()
                    return
                if key == Qt.Key.Key_Home:
                    self._go_page_to(0)
                    event.accept()
                    return
                if key == Qt.Key.Key_End:
                    self._go_page_to(len(self._content.pages) - 1 if self._content else 0)
                    event.accept()
                    return
            elif self._handle_text_key(event):
                return
        super().keyPressEvent(event)

    def done(self, result: int) -> None:
        self._save_position()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._save_position()
        super().closeEvent(event)
