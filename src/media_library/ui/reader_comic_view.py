"""Comic page view, overlays and async page decoding for the reader.

Mixin plus the worker runtime classes extracted from
:mod:`media_library.ui.reader_dialog`.  N-02 extends this module with reading
direction, spreads and Webtoon scrolling.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..reader import ReaderError, comic_locator, read_comic_page
from .endfield import token_color
from .paint_kit import ui_font
from .reader_view_base import ReaderViewMixinBase, coerce_index

logger = logging.getLogger(__name__)


class _DecodeToken:
    """Cancellation flag shared between the GUI and a decode worker."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


class _ComicDecodeBridge(QObject):
    """Queues worker results back onto the GUI thread."""

    finished = Signal(object)


class _ComicDecodeTask(QRunnable):
    """Decode / scale a comic page or rescale a cached page off the GUI thread."""

    def __init__(
        self,
        *,
        kind: str,
        generation: int,
        page_index: int,
        target: QSize,
        token: _DecodeToken,
        bridge: _ComicDecodeBridge,
        path: Path | None = None,
        page_name: str = "",
        source_image: QImage | None = None,
    ) -> None:
        super().__init__()
        self._kind = kind
        self._generation = generation
        self._page_index = page_index
        self._target = QSize(target)
        self._token = token
        self._bridge = bridge
        self._path = path
        self._page_name = page_name
        self._source_image = source_image

    def run(self) -> None:  # noqa: D401 - QRunnable override
        original: QImage | None = None
        payload: tuple[str, int, int, QSize, QImage | None, QImage | None, str]
        try:
            if self._token.cancelled:
                return
            if self._kind == "load":
                if self._path is None:
                    raise ReaderError("missing comic path")
                data = read_comic_page(self._path, self._page_name)
                if self._token.cancelled:
                    return
                image = QImage.fromData(data)
                if image.isNull():
                    raise ReaderError(f"invalid image data for {self._page_name}")
                original = image
            else:
                source_image = self._source_image
                if source_image is None or source_image.isNull():
                    raise ReaderError("no decoded comic page to scale")
                image = source_image
            if self._token.cancelled:
                return
            target = self._target
            if target.width() > 1 and target.height() > 1:
                scaled = image.scaled(
                    target,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            else:
                scaled = image
            if self._token.cancelled:
                return
            payload = (
                self._kind,
                self._generation,
                self._page_index,
                target,
                scaled,
                original,
                "",
            )
        except Exception as exc:  # noqa: BLE001 - reported to the page UI
            if self._token.cancelled:
                return
            payload = (
                self._kind,
                self._generation,
                self._page_index,
                self._target,
                None,
                original,
                str(exc),
            )
        self._bridge.finished.emit(payload)


class _OverlayBar(QWidget):
    """Header / control strip that paints a command surface while floating."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.overlay = False

    def set_overlay(self, overlay: bool) -> None:
        self.overlay = bool(overlay)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.overlay:
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(token_color("panel")))
            painter.setPen(QPen(QColor(token_color("rule")), 1.0))
            painter.drawLine(0, 0, self.width(), 0)
            painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        super().paintEvent(event)


class ReaderComicViewMixin(ReaderViewMixinBase):
    """Comic page canvas, immersive overlays and page navigation."""

    def _build_comic_page(self) -> None:
        t = self._t
        self._comic_page = QWidget(self._stack)
        self._comic_page.setMouseTracking(True)
        self._comic_page.installEventFilter(self)
        comic_layout = QVBoxLayout(self._comic_page)
        comic_layout.setContentsMargins(0, 0, 0, 0)
        self._page_label = QLabel(self._comic_page)
        self._page_label.setObjectName("readerPage")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setWordWrap(True)
        self._page_label.setMouseTracking(True)
        self._page_label.setMinimumSize(420, 320)
        self._page_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._page_label.setAccessibleName(t("reader.page_accessible"))
        # The label gets its final geometry only after the dialog is laid
        # out / shown, so rescale whenever the label itself is resized.
        self._page_label.installEventFilter(self)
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
            shortcut.activated.connect(slot)
            self._comic_shortcuts.append(shortcut)

    def _enable_comic_shortcuts(self, enabled: bool) -> None:
        for shortcut in self._comic_shortcuts:
            shortcut.setEnabled(enabled)

    # ------------------------------------------------------------------ loading

    def _setup_comic(self, saved: dict[str, object] | None) -> None:
        content = self._content
        if content is None or not content.pages:
            self._show_message(self._t("reader.empty"), kind="empty")
            return
        page_index = 0
        if saved is not None and saved.get("kind") == "comic":
            page_index = min(coerce_index(saved.get("index")), len(content.pages) - 1)
        self._page_index = page_index
        self._message_kind = None
        self._title_label.setObjectName("readerComicTitle")
        self._title_label.setFont(ui_font(18, 800))
        self._stack.setCurrentWidget(self._comic_page)
        self._text_settings.hide()
        self._text_controls.hide()
        self._toc_button.hide()
        self._set_toc_visible(False)
        self._immersive_button.blockSignals(True)
        self._immersive_button.setChecked(self._comic_immersive)
        self._immersive_button.blockSignals(False)
        self._apply_comic_layout_mode()
        self._enable_comic_shortcuts(True)
        self._load_comic_page()

    # ------------------------------------------------------------------ comic layout / overlays

    def _apply_comic_layout_mode(self, immersive: bool | None = None) -> None:
        if not self.is_comic or self._message_kind is not None:
            return
        mode = self._comic_immersive if immersive is None else bool(immersive)
        layout = self._root_layout
        margin = self.COMIC_EDGE_MARGIN
        layout.setContentsMargins(margin, margin, margin, margin)
        self._badge_label.hide()
        self._text_settings.hide()
        self._text_controls.hide()
        self._toc_panel.hide()
        if mode:
            if layout.indexOf(self._header_widget) != -1:
                layout.removeWidget(self._header_widget)
            if layout.indexOf(self._comic_controls) != -1:
                layout.removeWidget(self._comic_controls)
            self._header_widget.setParent(self._root)
            self._comic_controls.setParent(self._root)
            self._header_widget.set_overlay(True)
            self._comic_controls.set_overlay(True)
            self._comic_hint_label.hide()
            self._header_spacer.changeSize(
                1, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
            )
            self._stack_spacer.changeSize(
                1, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
            )
            self._show_comic_overlays()
        else:
            self._comic_overlay_timer.stop()
            self._header_widget.set_overlay(False)
            self._comic_controls.set_overlay(False)
            self._comic_hint_label.show()
            self._header_spacer.changeSize(
                1,
                self.COMIC_HEADER_GAP,
                QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Fixed,
            )
            self._stack_spacer.changeSize(
                1,
                self.COMIC_STACK_GAP,
                QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Fixed,
            )
            if layout.indexOf(self._header_widget) == -1:
                layout.insertWidget(0, self._header_widget)
            if layout.indexOf(self._comic_controls) == -1:
                insert_at = layout.count()
                for index in range(layout.count()):
                    if layout.itemAt(index) is self._stack_spacer:
                        insert_at = index
                        break
                layout.insertWidget(insert_at, self._comic_controls)
            self._header_widget.show()
            self._comic_controls.show()
        layout.invalidate()
        layout.activate()
        self._position_comic_overlays()
        QTimer.singleShot(0, self._after_comic_layout_changed)

    def _after_comic_layout_changed(self) -> None:
        if self.is_comic and self._message_kind is None:
            self._root_layout.invalidate()
            self._root_layout.activate()
            self._position_comic_overlays()
            self._rescale_page()

    def _position_comic_overlays(self) -> None:
        if not self.is_comic or not self._comic_immersive:
            return
        root = getattr(self, "_root", None)
        if root is None or root.width() <= 0 or root.height() <= 0:
            return
        margin = self.COMIC_EDGE_MARGIN
        width = max(1, root.width() - 2 * margin)
        header_height = max(32, self._header_widget.sizeHint().height())
        controls_height = max(32, self._comic_controls.sizeHint().height())
        self._header_widget.setGeometry(margin, margin, width, header_height)
        self._comic_controls.setGeometry(
            margin,
            max(margin, root.height() - margin - controls_height),
            width,
            controls_height,
        )
        self._header_widget.raise_()
        self._comic_controls.raise_()

    def _show_comic_overlays(self) -> None:
        if not self.is_comic or self._message_kind is not None:
            return
        if not self._comic_immersive:
            self._header_widget.show()
            self._comic_controls.show()
            self._comic_overlay_timer.stop()
            return
        self._header_widget.show()
        self._comic_controls.show()
        self._position_comic_overlays()
        self._comic_overlay_timer.start()

    def _hide_comic_overlays(self) -> None:
        if not self._comic_immersive:
            return
        self._comic_overlay_timer.stop()
        self._header_widget.hide()
        self._comic_controls.hide()

    def _on_comic_immersive_toggled(self, checked: bool) -> None:
        self._comic_immersive = bool(checked)
        if self.is_comic and self._message_kind is None:
            self._apply_comic_layout_mode()
        self._persist_reader_preferences()

    # ------------------------------------------------------------------ contents (EPUB TOC)

    def _cancel_comic_decode(self) -> None:
        self._comic_generation += 1
        if self._comic_page_token is not None:
            self._comic_page_token.cancel()
            self._comic_page_token = None
        self._comic_scale_generation += 1
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
            self._comic_scale_token = None
        self._comic_scale_target = None
        pool = getattr(self, "_comic_pool", None)
        if pool is not None:
            pool.clear()

    def _load_comic_page(self) -> None:
        content = self._content
        if content is None or not content.pages:
            return
        index = max(0, min(self._page_index, len(content.pages) - 1))
        self._page_index = index
        name = content.pages[index]
        self._comic_generation += 1
        generation = self._comic_generation
        if self._comic_page_token is not None:
            self._comic_page_token.cancel()
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
        self._comic_scale_generation += 1
        self._comic_scale_token = None
        self._comic_scale_target = None
        self._page_pixmap = None
        self._page_image = None
        self._page_load_error = None
        self._scaled_target = None
        self._page_label.setPixmap(QPixmap())
        self._page_label.setText(self._t("reader.page_loading"))
        self._update_comic_controls()
        self._update_progress()
        token = _DecodeToken()
        self._comic_page_token = token
        self._comic_pool.start(
            _ComicDecodeTask(
                kind="load",
                generation=generation,
                page_index=index,
                target=self._page_label.size(),
                token=token,
                bridge=self._comic_bridge,
                path=self._path,
                page_name=name,
            )
        )

    def _on_comic_decode_finished(self, payload: object) -> None:
        if self._shut_down or not isinstance(payload, tuple) or len(payload) != 7:
            return
        kind, generation, page_index, target, scaled, original, error = payload
        if not isinstance(kind, str) or not isinstance(page_index, int):
            return
        if not isinstance(target, QSize):
            return
        if kind == "load":
            if generation != self._comic_generation or page_index != self._page_index:
                return
            self._comic_page_token = None
            if error or scaled is None or not isinstance(scaled, QImage) or scaled.isNull():
                self._page_pixmap = None
                self._page_image = None
                self._page_load_error = str(error) if error else "invalid image data"
                self._scaled_target = None
                content = self._content
                name = (
                    content.pages[page_index]
                    if content is not None and 0 <= page_index < len(content.pages)
                    else ""
                )
                logger.warning(
                    "Could not display comic page %s in %s: %s",
                    name,
                    self._path,
                    self._page_load_error,
                )
                self._page_label.setPixmap(QPixmap())
                self._page_label.setText(self._t("reader.page_error", name=Path(name).name))
                return
            if isinstance(original, QImage) and not original.isNull():
                self._page_image = original
                self._page_pixmap = QPixmap.fromImage(original)
            self._page_load_error = None
            self._scaled_target = target
            self._page_label.setText("")
            self._page_label.setPixmap(QPixmap.fromImage(scaled))
            current = self._page_label.size()
            if current.width() > 1 and current.height() > 1 and current != target:
                self._rescale_page()
        elif kind == "scale":
            if generation != self._comic_scale_generation or page_index != self._page_index:
                return
            self._comic_scale_token = None
            self._comic_scale_target = None
            if error or scaled is None or not isinstance(scaled, QImage) or scaled.isNull():
                return
            self._scaled_target = target
            self._page_label.setText("")
            self._page_label.setPixmap(QPixmap.fromImage(scaled))

    def _rescale_page(self) -> None:
        if self._page_image is None or self._page_image.isNull():
            return
        target = self._page_label.size()
        if target.width() <= 1 or target.height() <= 1:
            return
        if target == self._scaled_target:
            return
        if (
            target == self._comic_scale_target
            and self._comic_scale_token is not None
            and not self._comic_scale_token.cancelled
        ):
            return
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
        self._comic_scale_generation += 1
        generation = self._comic_scale_generation
        token = _DecodeToken()
        self._comic_scale_token = token
        self._comic_scale_target = target
        self._comic_pool.start(
            _ComicDecodeTask(
                kind="scale",
                generation=generation,
                page_index=self._page_index,
                target=target,
                token=token,
                bridge=self._comic_bridge,
                source_image=self._page_image,
            )
        )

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

    def _go_page(self, delta: int) -> None:
        content = self._content
        if content is None or not content.is_comic or not content.pages:
            return
        self._go_page_to(self._page_index + delta)

    def _go_page_to(self, index: int) -> None:
        content = self._content
        if content is None or not content.is_comic or not content.pages:
            return
        self._show_comic_overlays()
        target = max(0, min(int(index), len(content.pages) - 1))
        if target == self._page_index:
            return
        self._page_index = target
        self._load_comic_page()
        self._save_position()

    # ------------------------------------------------------------------ persistence
