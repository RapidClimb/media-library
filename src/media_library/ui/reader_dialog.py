"""In-app reader for TXT/EPUB books and CBZ/ZIP comics with saved positions."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QPixmap, QResizeEvent, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..reader import (
    BookContent,
    ReaderError,
    ReadingPositions,
    comic_locator,
    load_book,
    read_comic_page,
    text_locator,
)
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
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


class ReaderDialog(QDialog):
    """Show a book or comic page by page and remember where reading stopped.

    Reading positions are stored per normalised absolute path in the
    ``reading_positions`` table.  Saving is defensive: a failing database write
    must never stop the reader from closing or turning a page.
    """

    MIN_FONT_SIZE = 11
    MAX_FONT_SIZE = 36
    DEFAULT_FONT_SIZE = 16
    FONT_STEP = 2

    def __init__(
        self, context: AppContext, path: Path | str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._path = Path(path)
        self._t = context.translator.tr
        self._positions = ReadingPositions(context.database)
        self._content: BookContent | None = None
        self._error: str | None = None
        self._message_kind: str | None = None
        self._chapter_index = 0
        self._page_index = 0
        self._font_size = self.DEFAULT_FONT_SIZE
        self._page_pixmap: QPixmap | None = None
        self._page_load_error: str | None = None
        self._pending_text_char: int | None = None
        self._restore_scheduled = False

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
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        badge = QLabel(t("reader.badge"), root)
        badge.setObjectName("eyebrow")
        self._title_label = QLabel(self._path.stem, root)
        self._title_label.setObjectName("playerHeaderTitle")
        self._title_label.setWordWrap(True)
        heading.addWidget(badge)
        heading.addWidget(self._title_label)
        header.addLayout(heading, 1)
        self._close_button = self._button(t("reader.close"), root)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(10)

        # Text controls: chapter navigation and font size.
        self._text_controls = QWidget(root)
        text_bar = QHBoxLayout(self._text_controls)
        text_bar.setContentsMargins(0, 0, 0, 0)
        text_bar.setSpacing(8)
        self._chapter_prev_button = self._button(t("reader.chapter_prev"), self._text_controls)
        self._chapter_prev_button.clicked.connect(lambda: self._go_chapter(-1))
        self._chapter_counter_label = QLabel(self._text_controls)
        self._chapter_counter_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._chapter_counter_label.setMinimumWidth(110)
        self._chapter_next_button = self._button(t("reader.chapter_next"), self._text_controls)
        self._chapter_next_button.clicked.connect(lambda: self._go_chapter(1))
        text_bar.addWidget(self._chapter_prev_button)
        text_bar.addWidget(self._chapter_counter_label)
        text_bar.addWidget(self._chapter_next_button)
        text_bar.addStretch(1)
        self._font_smaller_button = self._button("A−", self._text_controls)
        self._font_smaller_button.setToolTip(t("reader.font_smaller"))
        self._font_smaller_button.setAccessibleName(t("reader.font_smaller"))
        self._font_smaller_button.clicked.connect(lambda: self._change_font(-self.FONT_STEP))
        self._font_larger_button = self._button("A+", self._text_controls)
        self._font_larger_button.setToolTip(t("reader.font_larger"))
        self._font_larger_button.setAccessibleName(t("reader.font_larger"))
        self._font_larger_button.clicked.connect(lambda: self._change_font(self.FONT_STEP))
        text_bar.addWidget(self._font_smaller_button)
        text_bar.addWidget(self._font_larger_button)
        layout.addWidget(self._text_controls)

        # Comic controls: page navigation and counter.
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
        comic_bar.addWidget(self._prev_page_button)
        comic_bar.addWidget(self._page_counter_label)
        comic_bar.addWidget(self._next_page_button)
        comic_bar.addStretch(1)
        comic_bar.addWidget(self._comic_hint_label)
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

        self._text_controls.hide()
        self._comic_controls.hide()
        self._install_comic_shortcuts()
        self._stack.setCurrentWidget(self._message_label)

    def _build_text_page(self) -> None:
        t = self._t
        self._text_page = QWidget(self._stack)
        text_layout = QVBoxLayout(self._text_page)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(6)
        self._chapter_title_label = QLabel("", self._text_page)
        self._chapter_title_label.setObjectName("readerChapterTitle")
        self._chapter_title_label.setWordWrap(True)
        self._chapter_title_label.hide()
        text_layout.addWidget(self._chapter_title_label)
        self._text_edit = QPlainTextEdit(self._text_page)
        self._text_edit.setObjectName("readerText")
        self._text_edit.setReadOnly(True)
        self._text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._text_edit.setTabChangesFocus(True)
        self._text_edit.setAccessibleName(t("reader.text_accessible"))
        text_layout.addWidget(self._text_edit, 1)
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
        comic_layout.addWidget(self._page_label)
        self._stack.addWidget(self._comic_page)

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
            shortcut.activated.connect(slot)  # type: ignore[arg-type]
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

    def _parse_saved_position(self) -> dict[str, object] | None:
        try:
            position = self._positions.get(self._path)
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
        self._chapter_index = chapter_index
        self._pending_text_char = char if char > 0 else None
        self._message_kind = None
        self._stack.setCurrentWidget(self._text_page)
        self._text_controls.show()
        self._comic_controls.hide()
        self._enable_comic_shortcuts(False)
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
        self._text_edit.verticalScrollBar().setValue(0)
        self._chapter_title_label.setText(chapter.title)
        self._chapter_title_label.setVisible(bool(chapter.title))
        self._update_chapter_controls()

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
        self._text_controls.hide()
        self._comic_controls.show()
        self._enable_comic_shortcuts(True)
        self._load_comic_page()

    # ------------------------------------------------------------------ text helpers
    def _change_font(self, delta: int) -> None:
        target = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, self._font_size + delta))
        if target == self._font_size:
            return
        self._font_size = target
        self._apply_font()
        self._update_font_buttons()

    def _apply_font(self) -> None:
        self._text_edit.setFont(ui_font(self._font_size, 400))
        self._update_font_buttons()

    def _update_font_buttons(self) -> None:
        self._font_smaller_button.setEnabled(self._font_size > self.MIN_FONT_SIZE)
        self._font_larger_button.setEnabled(self._font_size < self.MAX_FONT_SIZE)

    def _current_text_char(self) -> int:
        # Before the queued restore ran the scrollbar is still at the top;
        # keep the pending character so an immediate close cannot clobber it.
        if self._pending_text_char is not None and self._text_edit.verticalScrollBar().value() == 0:
            return self._pending_text_char
        position = self._text_edit.cursorForPosition(QPoint(0, 0)).position()
        return max(0, int(position))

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
            self._page_label.setPixmap(QPixmap())
            self._page_label.setText(self._t("reader.page_error", name=Path(name).name))
        else:
            self._page_pixmap = pixmap
            self._page_load_error = None
            self._rescale_page()
        self._update_comic_controls()

    def _rescale_page(self) -> None:
        if self._page_pixmap is None or self._page_pixmap.isNull():
            return
        target = self._page_label.size()
        if target.width() <= 1 or target.height() <= 1:
            return
        scaled = self._page_pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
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
        self._save_position()
        self._chapter_index = target
        self._pending_text_char = None
        self._load_chapter()
        self._save_position()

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

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self.is_comic and self._message_kind is None:
            self._rescale_page()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.is_comic and self._message_kind is None:
            key = event.key()
            blocked = (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
            )
            if not (event.modifiers() & blocked):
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
        super().keyPressEvent(event)

    def done(self, result: int) -> None:
        self._save_position()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._save_position()
        super().closeEvent(event)

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())
