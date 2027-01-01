"""Text (TXT / EPUB / DOCX) view for the in-app reader.

Mixin extracted from :mod:`media_library.ui.reader_dialog`: reading column,
contents panel, font / leading / measure settings, search highlight and
keyboard paging.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..reader import locate_in_book, text_locator
from .endfield import token_color
from .endfield_widgets import ThemedFrame
from .paint_kit import ui_font
from .reader_view_base import ReaderViewMixinBase, coerce_index


class ReaderTextViewMixin(ReaderViewMixinBase):
    """Reading column, contents panel and text navigation."""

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

    def _setup_text(self, saved: dict[str, object] | None) -> None:
        content = self._content
        if content is None or not content.chapters:
            self._show_message(self._t("reader.empty"), kind="empty")
            return
        chapter_index = 0
        char = 0
        if saved is not None and saved.get("kind") == "text":
            chapter_index = min(coerce_index(saved.get("chapter")), len(content.chapters) - 1)
            char = coerce_index(saved.get("char"))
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
        if self._pending_text_char is not None and self.isVisible() and not self._restore_scheduled:
            # Async load finishes after showEvent, so queue the saved-position
            # restore here when the dialog is already on screen.
            self._restore_scheduled = True
            QTimer.singleShot(0, self._restore_text_position)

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

    def _go_chapter(self, delta: int) -> None:
        content = self._content
        if content is None or content.is_comic or not content.chapters:
            return
        target = self._chapter_index + delta
        if target < 0 or target >= len(content.chapters):
            return
        self._go_chapter_to(target)

    def _change_font(self, delta: int) -> None:
        target = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, self._font_size + delta))
        if target == self._font_size:
            return
        self._font_size = target
        self._apply_font()
        self._persist_reader_preferences()

    def _on_font_preset_selected(self, index: int) -> None:
        if index < 0:
            return
        value = self._font_preset_combo.itemData(index)
        if not isinstance(value, int) or isinstance(value, bool):
            return
        if value == self._font_size:
            return
        self._font_size = max(self.MIN_FONT_SIZE, min(self.MAX_FONT_SIZE, value))
        self._apply_font()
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
        self._sync_font_preset_combo()

    def _sync_font_preset_combo(self) -> None:
        combo = getattr(self, "_font_preset_combo", None)
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        values = sorted({*self.FONT_PRESETS, self._font_size})
        for value in values:
            combo.addItem(self._t("reader.font_preset_item", size=value), value)
        index = combo.findData(self._font_size)
        if index >= 0:
            combo.setCurrentIndex(index)
        combo.setAccessibleName(
            self._t("reader.font_preset_accessible_value", size=self._font_size)
        )
        combo.blockSignals(False)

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
