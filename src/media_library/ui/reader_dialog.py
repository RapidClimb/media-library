"""In-app reader for TXT/EPUB/DOCX books, CBZ/ZIP comics and PDF files.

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

The view-specific behaviour lives in :mod:`.reader_text_view`,
:mod:`.reader_comic_view` and :mod:`.reader_pdf_view`; this module owns the
dialog shell, mode dispatch, shared progress and position persistence.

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

from PySide6.QtCore import QEvent, QObject, QRunnable, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidgetItem,
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..errors import ErrorInfo, to_app_error
from ..reader import (
    BookContent,
    ReaderError,
    ReadingPosition,
    ReadingPositions,
    TocEntry,
)
from .dialog_base import CenteredDialog
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import ElidedLabel
from .features.common.decode_runtime import decode_pool
from .features.common.error_presenter import ErrorPresenter, ErrorScope
from .features.shell.view_state import ViewState
from .pdf_reader_view import PdfReaderView
from .reader_comic_view import (
    ReaderComicViewMixin,
    _ComicDecodeBridge,
    _DecodeToken,
    _OverlayBar,
)
from .reader_pdf_view import ReaderPdfViewMixin
from .reader_text_view import ReaderTextViewMixin

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class _BookLoadBridge(QObject):
    finished = Signal(object)


class _BookLoadTask(QRunnable):
    """Load and probe a book in the W1 worker outside the GUI thread."""

    def __init__(self, *, generation: int, path: Path, bridge: _BookLoadBridge) -> None:
        super().__init__()
        self._generation = generation
        self._path = Path(path)
        self._bridge = bridge

    def run(self) -> None:  # QRunnable override
        content: BookContent | None = None
        page_sizes: tuple[tuple[int, int] | None, ...] | None = None
        error: Exception | None = None
        try:
            from ..media_parse import load_book_isolated

            content = load_book_isolated(self._path)
            if content.is_comic and content.pages:
                from . import reader_comic_view as comic_view_module

                page_sizes = comic_view_module.probe_comic_page_sizes(self._path, content.pages)
        except Exception as exc:  # a broken file must never crash the worker thread
            error = exc
        try:
            self._bridge.finished.emit((self._generation, content, page_sizes, error))
        except RuntimeError:
            pass


class ReaderDialog(ReaderTextViewMixin, ReaderComicViewMixin, ReaderPdfViewMixin, CenteredDialog):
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
    FONT_PRESETS = (14, 17, 20, 24, 28, 32)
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
    OVERLAY_AUTO_HIDE_MS = 2500
    COMIC_EDGE_MARGIN = 8
    COMIC_HEADER_GAP = 4
    COMIC_STACK_GAP = 4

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
        self._error_info: ErrorInfo | None = None
        self._view_generation = 0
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
        self._init_comic_profile()
        self._comic_page_sizes: tuple[tuple[int, int] | None, ...] = ()
        self._comic_spreads: tuple[tuple[int, ...], ...] = ()
        self._comic_group: tuple[int, ...] = ()
        self._comic_spread_index = 0
        self._comic_webtoon_pending: dict[int, _DecodeToken] = {}
        self._comic_webtoon_generation = 0
        self._comic_webtoon_last_config: tuple[int, int, str] | None = None
        self._shut_down = False
        self._progress_percent = 0.0
        self._toc_entries: tuple[TocEntry, ...] = ()
        self._toc_items: list[QListWidgetItem] = []
        self._toc_visible = False
        self._page_pixmap: QPixmap | None = None
        self._page_image: QImage | None = None
        self._page_load_error: str | None = None
        self._scaled_target: QSize | None = None
        self._comic_generation = 0
        self._comic_scale_generation = 0
        self._comic_page_token: _DecodeToken | None = None
        self._comic_scale_token: _DecodeToken | None = None
        self._comic_scale_target: QSize | None = None
        self._comic_pool = decode_pool("comic", max_threads=2)
        self._comic_bridge = _ComicDecodeBridge(self)
        self._comic_bridge.finished.connect(self._on_comic_decode_finished)
        self._load_generation = 0
        self._load_pool = decode_pool("reader-load", max_threads=2)
        self._load_bridge = _BookLoadBridge(self)
        self._load_bridge.finished.connect(self._on_book_loaded)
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
        self._is_pdf = self._path.suffix.lower() == ".pdf"
        self._pdf_view: PdfReaderView | None = None
        self._pdf_ready = False
        self._pdf_pending_page = 0
        self._pdf_pending_ratio = 0.0

        self.setObjectName("readerDialog")
        self.setWindowTitle(self._t("reader.window_title", title=self._path.stem))
        self.setModal(True)
        self.setMouseTracking(True)
        self.setMinimumSize(880, 620)
        self.resize(1100, 800)
        self._build_ui()
        self.register_cleanup(self._close_resources, name="reader.shutdown")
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
    def is_loading(self) -> bool:
        """True while the background worker load or PDF probe is pending."""
        return self.view_state().state == "loading"

    def view_state(self) -> ViewState:
        """Return the parsing UI state pilot for W1 async loading / error (U8)."""
        if self._message_kind == "error":
            state = "error"
        elif self._message_kind == "empty":
            state = "empty"
        elif self._is_pdf:
            state = "ready" if self._pdf_ready else "loading"
        elif self._content is None:
            state = "loading"
        else:
            state = "ready"
        title = getattr(self, "_title_label", None)
        title_text = title.text() if title is not None else self._path.stem
        selection = (self._relative_path or self._path.name,) if self._path.name else ()
        return ViewState(
            surface_id="reader",
            title=title_text,
            title_key="reader.window_title",
            state=state,
            error=self._error or "",
            selection=selection,
            generation=self._view_generation,
        )

    @property
    def is_comic(self) -> bool:
        return self._content is not None and self._content.is_comic

    @property
    def is_pdf(self) -> bool:
        return self._is_pdf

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
        self._root = root
        self._root_layout = layout

        self._header_widget = _OverlayBar(root)
        header = QHBoxLayout(self._header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        self._badge_label = QLabel(t("reader.badge"), self._header_widget)
        self._badge_label.setObjectName("eyebrow")
        self._title_label = QLabel(self._path.stem, self._header_widget)
        self._title_label.setObjectName("dialogTitle")
        self._title_label.setWordWrap(True)
        heading.addWidget(self._badge_label)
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
        self._font_preset_combo = QComboBox(self._text_settings)
        self._font_preset_combo.setAccessibleName(t("reader.font_preset_accessible"))
        self._font_preset_combo.setToolTip(t("reader.font_preset_tooltip"))
        self._font_preset_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._font_preset_combo.currentIndexChanged.connect(self._on_font_preset_selected)
        self._line_spacing_button = self._button("", self._text_settings)
        self._line_spacing_button.setToolTip(t("reader.line_spacing_tooltip"))
        self._line_spacing_button.setAccessibleName(t("reader.line_spacing_tooltip"))
        self._line_spacing_button.clicked.connect(self._cycle_line_spacing)
        self._measure_button = self._button("", self._text_settings)
        self._measure_button.setToolTip(t("reader.measure_tooltip"))
        self._measure_button.setAccessibleName(t("reader.measure_tooltip"))
        self._measure_button.clicked.connect(self._cycle_measure)
        settings_bar.addWidget(self._font_smaller_button)
        settings_bar.addWidget(self._font_preset_combo)
        settings_bar.addWidget(self._font_larger_button)
        settings_bar.addWidget(self._line_spacing_button)
        settings_bar.addWidget(self._measure_button)
        header.addWidget(self._text_settings, 0, Qt.AlignmentFlag.AlignTop)

        self._close_button = self._button(t("reader.close"), self._header_widget)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._header_widget)
        self._header_spacer = QSpacerItem(
            1, 12, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        layout.addItem(self._header_spacer)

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

        # Comic controls: page navigation, hint, progress and mode toggle.
        self._comic_controls = _OverlayBar(root)
        comic_bar = QHBoxLayout(self._comic_controls)
        comic_bar.setContentsMargins(0, 0, 0, 0)
        comic_bar.setSpacing(8)
        self._prev_page_button = self._button(t("reader.prev_page"), self._comic_controls)
        self._prev_page_button.clicked.connect(lambda: self._go_page(-1))
        self._page_counter_label = QLabel(self._comic_controls)
        self._page_counter_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_counter_label.setMinimumWidth(96)
        self._next_page_button = self._button(t("reader.next_page"), self._comic_controls)
        self._next_page_button.clicked.connect(lambda: self._go_page(1))
        self._comic_options_button = self._button(t("reader.comic.options"), self._comic_controls)
        self._comic_options_button.setToolTip(t("reader.comic.options_tooltip"))
        self._comic_options_button.setAccessibleName(t("reader.comic.options"))
        self._comic_options_button.clicked.connect(self._show_comic_options_menu)
        self._comic_hint_label = ElidedLabel(self._comic_controls, mode=Qt.TextElideMode.ElideRight)
        self._comic_hint_label.setObjectName("metadataHint")
        self._comic_hint_label.setMinimumWidth(0)
        self._comic_hint_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self._comic_progress_label = self._make_progress_label(self._comic_controls)
        self._immersive_button = self._button(t("reader.comic.immersive"), self._comic_controls)
        self._immersive_button.setCheckable(True)
        self._immersive_button.setChecked(self._comic_immersive)
        self._immersive_button.setToolTip(t("reader.comic.immersive_tooltip"))
        self._immersive_button.setAccessibleName(t("reader.comic.immersive"))
        self._immersive_button.toggled.connect(self._on_comic_immersive_toggled)
        comic_bar.addWidget(self._prev_page_button)
        comic_bar.addWidget(self._page_counter_label)
        comic_bar.addWidget(self._next_page_button)
        comic_bar.addWidget(self._comic_options_button)
        # Hint is the sole Expanding (stretch=1) item; a stretch=1 spacer here
        # would compete for slack and squeeze the Ignored/Elided hint to 0 px.
        comic_bar.addSpacerItem(
            QSpacerItem(0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        )
        comic_bar.addWidget(self._comic_hint_label, 1)
        comic_bar.addWidget(self._comic_progress_label)
        comic_bar.addWidget(self._immersive_button)
        layout.addWidget(self._comic_controls)
        self._stack_spacer = QSpacerItem(1, 8, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        layout.addItem(self._stack_spacer)

        self._stack = QStackedWidget(root)
        self._build_text_page()
        self._build_comic_page()
        self._pdf_view = PdfReaderView(self._t, self._stack)
        self._pdf_view.ready.connect(self._on_pdf_ready)
        self._pdf_view.error.connect(self._on_pdf_error)
        self._pdf_view.page_changed.connect(self._on_pdf_page_changed)
        self._pdf_view.view_changed.connect(self._update_progress)
        self._stack.addWidget(self._pdf_view)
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
        self._comic_overlay_timer = QTimer(self)
        self._comic_overlay_timer.setSingleShot(True)
        self._comic_overlay_timer.setInterval(self.OVERLAY_AUTO_HIDE_MS)
        self._comic_overlay_timer.timeout.connect(self._hide_comic_overlays)

    def _make_progress_label(self, parent: QWidget) -> QLabel:
        label = QLabel(parent)
        label.setObjectName("readerProgress")
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setAccessibleName(self._t("reader.progress_accessible"))
        return label

    def eventFilter(self, watched, event) -> bool:  # Qt override
        page_label = getattr(self, "_page_label", None)
        if watched is page_label and event.type() == QEvent.Type.Resize:
            self._rescale_page()
        scroll = getattr(self, "_comic_scroll", None)
        if (
            scroll is not None
            and watched is scroll.viewport()
            and event.type() == QEvent.Type.Resize
            and self.is_comic
            and self._message_kind is None
            and not getattr(self, "_comic_webtoon", False)
        ):
            self._rescale_page()
        comic_page = getattr(self, "_comic_page", None)
        webtoon_view = getattr(self, "_comic_webtoon_view", None)
        webtoon_surface = webtoon_view is not None and watched in (
            webtoon_view.viewport(),
            webtoon_view.canvas,
        )
        if (watched in (page_label, comic_page) or webtoon_surface) and event.type() in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
        ):
            if self.is_comic and self._message_kind is None and self._comic_immersive:
                self._show_comic_overlays()
        edit = getattr(self, "_text_edit", None)
        if edit is not None and watched in (edit, edit.viewport()):
            if event.type() == QEvent.Type.ShortcutOverride and self._is_text_nav_key(event):
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress and self._handle_text_key(event):
                return True
        return super().eventFilter(watched, event)

    def _load(self) -> None:
        if self._is_pdf:
            self._setup_pdf()
            return
        self._load_generation += 1
        generation = self._load_generation
        self._show_message(self._t("lab.state.loading"), kind="loading")
        self._load_pool.start(
            _BookLoadTask(generation=generation, path=self._path, bridge=self._load_bridge)
        )

    def _on_book_loaded(self, payload: object) -> None:
        if self._shut_down or not isinstance(payload, tuple) or len(payload) != 4:
            return
        generation, content, page_sizes, error = payload
        if generation != self._load_generation:
            return
        if error is not None:
            self._content = None
            if not isinstance(error, ReaderError):
                logger.error(
                    "Unexpected failure while opening %s: %s",
                    self._path,
                    to_app_error(error).detail or type(error).__name__,
                )
            self._show_error(error)
            return
        if not isinstance(content, BookContent):
            self._content = None
            self._show_error("invalid book payload")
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
            sizes = page_sizes if isinstance(page_sizes, tuple) else None
            self._setup_comic(saved, sizes)
        else:
            self._setup_text(saved)
        self._view_generation += 1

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
        except TypeError, ValueError:
            logger.warning("Ignoring malformed reading locator for %s", self._path)
            return None
        return data if isinstance(data, dict) else None

    def _show_message(self, text: str, *, kind: str) -> None:
        self._message_kind = kind
        self._view_generation += 1
        self._cancel_comic_decode()
        self._comic_overlay_timer.stop()
        self._message_label.setText(text)
        self._stack.setCurrentWidget(self._message_label)
        self._text_controls.hide()
        self._comic_controls.hide()
        self._text_settings.hide()
        self._set_toc_visible(False)
        self._toc_panel.hide()
        self._enable_comic_shortcuts(False)

    def _show_error(self, detail: str | BaseException | ErrorInfo) -> None:
        presenter = ErrorPresenter(self._t)
        described = presenter.describe(detail)
        key = "reader.error_message" if described.detail.strip() else "reader.error_title"
        presentation = presenter.present(
            detail,
            scope=ErrorScope.INLINE,
            target=lambda text: self._show_message(text, kind="error"),
            message_key=key,
        )
        self._error_info = presentation.info
        self._error = presentation.detail

    def _persist_reader_preferences(self) -> None:
        """Persist the global text reader layout (font size / leading / measure).

        Comic preferences are remembered per series / item by
        ``ReaderComicProfileMixin._persist_comic_preference`` (N-03) and never
        write the global settings here.  A failing settings write must never
        interrupt reading, matching the defensive strategy used when saving
        reading positions.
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

    def _update_progress(self) -> None:
        if self._is_pdf:
            if not self._pdf_ready or self._pdf_view is None or self._message_kind is not None:
                return
            percent = self._pdf_view.progress_percent
            self._progress_percent = percent
            text = self._t("reader.progress", percent=f"{percent:.0f}")
            self._text_progress_label.setText(text)
            self._comic_progress_label.setText(text)
            return
        content = self._content
        if content is None or self._message_kind is not None:
            return
        if content.is_comic:
            if not content.pages:
                return
            index = max(0, min(self._page_index, len(content.pages) - 1))
            if getattr(self, "_comic_webtoon", False):
                percent = (index + 1) / len(content.pages) * 100.0
            else:
                group = getattr(self, "_comic_group", ()) or (index,)
                percent = (max(group) + 1) / len(content.pages) * 100.0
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
        if self._is_pdf:
            if self._message_kind is None:
                self._save_pdf_position()
            return
        if self._content is None or self._message_kind is not None:
            return
        if self._content.is_comic:
            self._save_comic_position()
        else:
            self._save_text_position()

    # ------------------------------------------------------------------ window events

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        if self._pending_text_char is not None and not self._restore_scheduled:
            self._restore_scheduled = True
            QTimer.singleShot(0, self._restore_text_position)
        if self.is_comic and self._message_kind is None:
            self._position_comic_overlays()
            if self._comic_immersive:
                self._show_comic_overlays()
            if getattr(self, "_comic_webtoon", False):
                QTimer.singleShot(0, self._initial_webtoon_layout)
            else:
                QTimer.singleShot(0, self._rescale_page)

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        if self.is_comic and self._message_kind is None:
            self._update_comic_hint_visibility()
            self._position_comic_overlays()
            if getattr(self, "_comic_webtoon", False):
                if getattr(self, "_comic_webtoon_layout_ready", False):
                    self._configure_webtoon_layout(preserve_ratio=True)
            else:
                self._rescale_page()

    def mousePressEvent(self, event) -> None:  # Qt override
        if self.is_comic and self._message_kind is None and self._comic_immersive:
            self._show_comic_overlays()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # Qt override
        if self.is_comic and self._message_kind is None and self._comic_immersive:
            self._show_comic_overlays()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event) -> None:  # Qt override
        if self._message_kind is None:
            if self._is_pdf:
                if self._has_blocking_modifier(event):
                    super().keyPressEvent(event)
                    return
                if self._pdf_ready and self._pdf_view is not None:
                    key = event.key()
                    go = False
                    if key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
                        self._pdf_view.go_to_page(self._pdf_view.current_page - 1)
                        go = True
                    elif key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
                        self._pdf_view.go_to_page(self._pdf_view.current_page + 1)
                        go = True
                    elif key == Qt.Key.Key_Home:
                        self._pdf_view.go_to_page(0)
                        go = True
                    elif key == Qt.Key.Key_End:
                        self._pdf_view.go_to_page(self._pdf_view.page_count - 1)
                        go = True
                    if go:
                        event.accept()
                        return
            elif self.is_comic:
                if self._has_blocking_modifier(event):
                    super().keyPressEvent(event)
                    return
                self._show_comic_overlays()
                key = event.key()
                if key == Qt.Key.Key_Left:
                    self._comic_arrow(-1)
                    event.accept()
                    return
                if key == Qt.Key.Key_PageUp:
                    self._go_page(-1)
                    event.accept()
                    return
                if key == Qt.Key.Key_Right:
                    self._comic_arrow(1)
                    event.accept()
                    return
                if key == Qt.Key.Key_PageDown:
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

    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        overlay_timer = getattr(self, "_comic_overlay_timer", None)
        if overlay_timer is not None:
            overlay_timer.stop()
        webtoon_timer = getattr(self, "_comic_webtoon_save_timer", None)
        if webtoon_timer is not None:
            webtoon_timer.stop()
        if self._pdf_view is not None:
            self._pdf_view.shutdown()
        self._cancel_comic_decode()
        try:
            self._comic_bridge.finished.disconnect(self._on_comic_decode_finished)
        except RuntimeError, TypeError:
            pass
        try:
            self._load_bridge.finished.disconnect(self._on_book_loaded)
        except RuntimeError, TypeError:
            pass

    def _close_resources(self) -> None:
        self._save_position()
        self._shutdown()
