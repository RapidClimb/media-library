"""Read-only PDF view rendered by the W1 worker process.

QtPdf no longer runs in the GUI process: ``media_worker`` probes the document
and renders single pages to bounded images; this widget lays those renders out
as a virtualized continuous vertical scroll with page / zoom controls.  The
view exposes no editing, annotation or link navigation and never executes
JavaScript.
"""

from __future__ import annotations

import bisect
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QStackedLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .endfield_widgets import ChamferButton
from .features.common.decode_runtime import decode_pool
from .reader_view_base import coerce_ratio

PDF_ZOOM_PRESETS = ("fit_page", "fit_width", "100", "125", "150")
DEFAULT_PDF_ZOOM = "fit_page"
PDF_AVAILABLE = True

_MARGIN = 16
_SPACING = 8
_MAX_RENDER_SIDE = 4096
_MAX_RENDER_AREA = 12_000_000
CACHE_BYTE_LIMIT = 192 * 1024 * 1024
_OVERSCAN_PAGES = 2


class _PdfBridge(QObject):
    finished = Signal(object)


class _PdfProbeTask(QRunnable):
    def __init__(
        self,
        *,
        generation: int,
        path: Path,
        bridge: _PdfBridge,
        cancel: threading.Event,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._path = path
        self._bridge = bridge
        self._cancel = cancel

    def run(self) -> None:  # QRunnable override
        if self._cancel.is_set():
            return
        result: object = None
        error: Exception | None = None
        try:
            from ..media_parse import probe_pdf_isolated

            result = probe_pdf_isolated(self._path)
        except Exception as exc:  # reported as an error state
            error = exc
        if self._cancel.is_set():
            return
        try:
            self._bridge.finished.emit(("probe", self._generation, -1, None, result, error))
        except RuntimeError:
            pass


class _PdfRenderTask(QRunnable):
    def __init__(
        self,
        *,
        generation: int,
        path: Path,
        page: int,
        width: int,
        height: int,
        bridge: _PdfBridge,
        cancel: threading.Event,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._path = path
        self._page = page
        self._width = width
        self._height = height
        self._bridge = bridge
        self._cancel = cancel

    def run(self) -> None:  # QRunnable override
        if self._cancel.is_set():
            return
        result: object = None
        error: Exception | None = None
        try:
            from ..media_parse import render_pdf_page_isolated

            result = render_pdf_page_isolated(
                self._path, self._page, width=self._width, height=self._height
            )
        except Exception as exc:  # one failed page render must not crash the view
            error = exc
        if self._cancel.is_set():
            return
        try:
            self._bridge.finished.emit(
                (
                    "render",
                    self._generation,
                    self._page,
                    (self._width, self._height),
                    result,
                    error,
                )
            )
        except RuntimeError:
            pass


class _PdfPageSlot(QWidget):
    """One visible page: image view or a localized error + retry panel."""

    def __init__(self, page: int, tr: Callable[..., str], on_retry: Callable[[int], None]) -> None:
        super().__init__()
        self.page = page
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self.image_label = QLabel(self)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setScaledContents(True)
        self.error_panel = QWidget(self)
        error_layout = QVBoxLayout(self.error_panel)
        error_layout.setContentsMargins(16, 16, 16, 16)
        error_layout.setSpacing(_SPACING)
        error_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label = QLabel(tr("reader.pdf.page_error"), self.error_panel)
        self.error_label.setObjectName("readerMessage")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        self.retry_button = ChamferButton(tr("reader.pdf.retry"), self.error_panel)
        self.retry_button.setObjectName("secondaryButton")
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.setAutoDefault(False)
        self.retry_button.setDefault(False)
        self.retry_button.clicked.connect(lambda: on_retry(page))
        error_layout.addWidget(self.error_label)
        error_layout.addWidget(self.retry_button)
        self._stack.addWidget(self.image_label)
        self._stack.addWidget(self.error_panel)
        self._stack.setCurrentWidget(self.image_label)

    def show_pixmap(self, pixmap: QPixmap) -> None:
        self._stack.setCurrentWidget(self.image_label)
        self.image_label.setPixmap(pixmap)

    def show_error(self) -> None:
        self.image_label.clear()
        self._stack.setCurrentWidget(self.error_panel)

    def show_image(self) -> None:
        self._stack.setCurrentWidget(self.image_label)

    def clear_content(self) -> None:
        self.image_label.clear()


class PdfReaderView(QWidget):
    """Continuous-scroll read-only PDF canvas with compact page / zoom controls."""

    ready = Signal()
    error = Signal(str)
    page_changed = Signal(int, int)
    view_changed = Signal()

    def __init__(self, tr: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._path: Path | None = None
        self._ready = False
        self._announced_ready = False
        self._error_text: str | None = None
        self._zoom_key = DEFAULT_PDF_ZOOM
        self._restore_pending = False
        self._restore_page = 0
        self._restore_ratio = 0.0
        self._restore_attempts = 0
        self._page_sizes: list[tuple[float, float]] = []
        self._display_sizes: list[QSize] = []
        self._page_tops: list[int] = []
        self._page_widgets: dict[int, _PdfPageSlot] = {}
        self._pixmaps: OrderedDict[tuple[int, int, int], QPixmap] = OrderedDict()
        self._cache_bytes = 0
        self._page_errors: dict[int, str] = {}
        self._pending: set[int] = set()
        self._probe_generation = 0
        self._render_generation = 0
        self._probe_cancel = threading.Event()
        self._render_cancel = threading.Event()
        self._current_page = 0
        self._pool = decode_pool("pdf", max_threads=2)
        self._bridge = _PdfBridge(self)
        self._bridge.finished.connect(self._on_task_finished)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._controls = QWidget(self)
        controls_bar = QHBoxLayout(self._controls)
        controls_bar.setContentsMargins(0, 0, 0, 0)
        controls_bar.setSpacing(8)
        self._prev_button = self._button(self._tr("reader.prev_page"), self._controls)
        self._prev_button.clicked.connect(lambda: self.go_to_page(self.current_page - 1))
        self._page_label = QLabel(self._controls)
        self._page_label.setObjectName("readerProgress")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setMinimumWidth(110)
        self._page_label.setAccessibleName(self._tr("reader.progress_accessible"))
        self._next_button = self._button(self._tr("reader.next_page"), self._controls)
        self._next_button.clicked.connect(lambda: self.go_to_page(self.current_page + 1))
        self._zoom_combo = QComboBox(self._controls)
        self._zoom_combo.setAccessibleName(self._tr("reader.pdf.zoom_accessible"))
        self._zoom_combo.setToolTip(self._tr("reader.pdf.zoom_accessible"))
        for key in PDF_ZOOM_PRESETS:
            self._zoom_combo.addItem(self._tr(f"reader.pdf.zoom.{key}"), key)
        self._zoom_combo.currentIndexChanged.connect(self._on_zoom_selected)
        controls_bar.addWidget(self._prev_button)
        controls_bar.addWidget(self._page_label)
        controls_bar.addWidget(self._next_button)
        controls_bar.addStretch(1)
        controls_bar.addWidget(self._zoom_combo)
        layout.addWidget(self._controls)

        self._stack = QStackedWidget(self)
        self._scroll = QScrollArea(self._stack)
        self._scroll.setObjectName("readerPdfView")
        self._scroll.setWidgetResizable(False)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._scroll.setAccessibleName(self._tr("reader.pdf.accessible"))
        self._canvas = QWidget(self._scroll)
        self._scroll.setWidget(self._canvas)
        self._scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self._message_label = QLabel(self._stack)
        self._message_label.setObjectName("readerMessage")
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message_label.setWordWrap(True)
        self._message_label.setMinimumSize(420, 320)
        self._stack.addWidget(self._scroll)
        self._stack.addWidget(self._message_label)
        layout.addWidget(self._stack, 1)

        self._controls.hide()
        self._stack.setCurrentWidget(self._message_label)
        self._message_label.setText("")

    # ------------------------------------------------------------------ public state
    @property
    def scroll_area(self) -> QScrollArea:
        return self._scroll

    @property
    def fit_mode(self) -> str | None:
        if self._zoom_key in ("fit_page", "fit_width"):
            return self._zoom_key
        return None

    @property
    def zoom_factor(self) -> float:
        if not self._page_sizes:
            return 1.0
        width_pt, _height_pt = self._page_sizes[0]
        if self._display_sizes:
            size = self._display_sizes[0]
            if width_pt > 0 and size.width() > 0:
                return size.width() / width_pt
        if self._zoom_key in ("fit_page", "fit_width"):
            return 1.0
        try:
            return int(self._zoom_key) / 100.0
        except ValueError:
            return 1.0

    @property
    def page_count(self) -> int:
        return len(self._page_sizes) if self._ready else 0

    @property
    def current_page(self) -> int:
        if not self._ready or self.page_count <= 0:
            return 0
        return max(0, min(self._current_page, self.page_count - 1))

    @property
    def scroll_ratio(self) -> float:
        bar = self._scroll.verticalScrollBar()
        maximum = bar.maximum()
        if maximum <= 0:
            return 0.0
        return max(0.0, min(1.0, bar.value() / maximum))

    @property
    def zoom_key(self) -> str:
        return self._zoom_key

    @property
    def rendered_pages(self) -> int:
        return len({page for page, _width, _height in self._pixmaps})

    @property
    def error_text(self) -> str | None:
        return self._error_text

    @property
    def progress_percent(self) -> float:
        total = self.page_count
        if total <= 0:
            return 0.0
        return min(100.0, max(0.0, (self.current_page + 1) / total * 100.0))

    @property
    def active_page_widget_count(self) -> int:
        return len(self._page_widgets)

    def cache_snapshot(self) -> dict[str, int]:
        return {
            "count": len(self._pixmaps),
            "bytes": self._cache_bytes,
            "limit": CACHE_BYTE_LIMIT,
            "active_widgets": len(self._page_widgets),
        }

    def page_error(self, page: int) -> str | None:
        return self._page_errors.get(int(page))

    def cached_pages(self) -> tuple[int, ...]:
        return tuple(sorted({page for page, _width, _height in self._pixmaps}))

    def page_top(self, page: int) -> int:
        index = max(0, min(int(page), len(self._page_tops) - 1))
        return self._page_tops[index] if self._page_tops else 0

    def retry_page(self, page: int) -> None:
        if not self._ready or page < 0 or page >= self.page_count:
            return
        self._page_errors.pop(page, None)
        slot = self._page_widgets.get(page)
        if slot is not None:
            slot.clear_content()
            slot.show_image()
        self._ensure_page_widget(page)
        self._schedule_visible_renders()
        self._request_render(page)

    # ------------------------------------------------------------------ opening
    def open_path(self, path: Path | str) -> None:
        self._probe_cancel.set()
        self._render_cancel.set()
        self._path = Path(path)
        self._ready = False
        self._announced_ready = False
        self._error_text = None
        self._restore_pending = False
        self._page_sizes = []
        self._display_sizes = []
        self._page_tops = []
        self._pixmaps.clear()
        self._cache_bytes = 0
        self._page_errors.clear()
        self._pending.clear()
        self._current_page = 0
        self._clear_pages()
        self._probe_generation += 1
        self._render_generation += 1
        self._probe_cancel = threading.Event()
        self._render_cancel = threading.Event()
        self._controls.hide()
        self._message_label.setText(self._tr("reader.pdf.loading"))
        self._stack.setCurrentWidget(self._message_label)
        self._pool.start(
            _PdfProbeTask(
                generation=self._probe_generation,
                path=self._path,
                bridge=self._bridge,
                cancel=self._probe_cancel,
            )
        )

    def restore_position(self, page: int, scroll_ratio: float) -> None:
        self._restore_page = max(0, min(int(page), max(0, self.page_count - 1)))
        ratio = coerce_ratio(scroll_ratio)
        self._restore_ratio = 0.0 if ratio is None else ratio
        self._restore_pending = True
        self._restore_attempts = 0
        QTimer.singleShot(0, self._apply_restore)

    # ------------------------------------------------------------------ actions
    def go_to_page(self, page: int) -> None:
        if not self._ready or self.page_count <= 0:
            return
        target = max(0, min(int(page), self.page_count - 1))
        bar = self._scroll.verticalScrollBar()
        bar.setValue(self._page_tops[target] if target < len(self._page_tops) else 0)
        self._update_current_page(bar.value())
        self._update_page_controls()
        self._schedule_visible_renders()

    def set_zoom_preset(self, key: str) -> None:
        if key not in PDF_ZOOM_PRESETS:
            return
        self._zoom_key = key
        index = self._zoom_combo.findData(key)
        if index >= 0 and self._zoom_combo.currentIndex() != index:
            self._zoom_combo.blockSignals(True)
            self._zoom_combo.setCurrentIndex(index)
            self._zoom_combo.blockSignals(False)
        if self._ready:
            self._page_errors.clear()
            page = self.current_page
            ratio = self.scroll_ratio
            self._apply_zoom_layout()
            self._restore_scroll(page, ratio)
            self._update_page_controls()
            self.view_changed.emit()

    # ------------------------------------------------------------------ internals
    def _button(self, text: str, parent: QWidget) -> ChamferButton:
        button = ChamferButton(text, parent)
        button.setObjectName("secondaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.setDefault(False)
        return button

    def showEvent(self, event) -> None:  # Qt override
        super().showEvent(event)
        if self._ready:
            self._relayout_preserving_position()
        if self._restore_pending:
            self._apply_restore()

    def resizeEvent(self, event) -> None:  # Qt override
        super().resizeEvent(event)
        if self._ready:
            self._relayout_preserving_position()
        if self._restore_pending:
            self._apply_restore()

    def _viewport_size(self) -> tuple[int, int]:
        viewport = self._scroll.viewport().size()
        width = viewport.width()
        height = viewport.height()
        if width <= 64:
            width = max(320, self.width())
        if height <= 64:
            height = max(240, self.height())
        return width, height

    def _display_size_for(self, width_pt: float, height_pt: float) -> QSize:
        viewport_width, viewport_height = self._viewport_size()
        avail_width = max(64.0, float(viewport_width - 2 * _MARGIN - 2))
        avail_height = max(64.0, float(viewport_height - 2 * _MARGIN - 2))
        width_pt = max(1.0, float(width_pt))
        height_pt = max(1.0, float(height_pt))
        if self._zoom_key == "fit_page":
            scale = min(avail_width / width_pt, avail_height / height_pt)
        elif self._zoom_key == "fit_width":
            scale = avail_width / width_pt
        else:
            scale = int(self._zoom_key) / 100.0
        scale = max(0.01, scale)
        return QSize(max(1, round(width_pt * scale)), max(1, round(height_pt * scale)))

    def _apply_zoom_layout(self) -> None:
        display_sizes = [
            self._display_size_for(width_pt, height_pt) for width_pt, height_pt in self._page_sizes
        ]
        tops: list[int] = []
        top = _MARGIN
        for size in display_sizes:
            tops.append(top)
            top += size.height() + _SPACING
        max_width = max((size.width() for size in display_sizes), default=0)
        viewport_width, _ = self._viewport_size()
        canvas_width = max(viewport_width, max_width + 2 * _MARGIN + 2)
        canvas_height = top + _MARGIN if tops else 2 * _MARGIN
        if (
            display_sizes == self._display_sizes
            and tops == self._page_tops
            and self._canvas.width() == canvas_width
            and self._canvas.height() == canvas_height
        ):
            self._rebuild_active_slots()
            return
        self._display_sizes = display_sizes
        self._page_tops = tops
        self._render_cancel.set()
        self._render_generation += 1
        self._render_cancel = threading.Event()
        self._pending.clear()
        self._canvas.setFixedSize(canvas_width, canvas_height)
        self._canvas.adjustSize()
        self._rebuild_active_slots()

    def _render_pixel_size(self, size: QSize) -> tuple[int, int]:
        dpr = float(self.devicePixelRatioF() or 1.0)
        width = max(1, round(size.width() * dpr))
        height = max(1, round(size.height() * dpr))
        scale = 1.0
        if max(width, height) > _MAX_RENDER_SIDE:
            scale = _MAX_RENDER_SIDE / max(width, height)
        if width * height * scale * scale > _MAX_RENDER_AREA:
            scale = min(scale, (_MAX_RENDER_AREA / (width * height)) ** 0.5)
        if scale < 1.0:
            width = max(8, int(width * scale))
            height = max(8, int(height * scale))
        return width, height

    def _cached_pixmap(self, index: int, size: QSize) -> QPixmap | None:
        width, height = self._render_pixel_size(size)
        key = (index, width, height)
        pixmap = self._pixmaps.get(key)
        if pixmap is not None:
            self._pixmaps.move_to_end(key)
        return pixmap

    def _cache_put(self, key: tuple[int, int, int], pixmap: QPixmap) -> None:
        old = self._pixmaps.pop(key, None)
        if old is not None:
            self._cache_bytes -= self._pixmap_bytes(key)
        self._pixmaps[key] = pixmap
        self._cache_bytes += self._pixmap_bytes(key)
        while self._cache_bytes > CACHE_BYTE_LIMIT and len(self._pixmaps) > 1:
            oldest_key, _oldest = self._pixmaps.popitem(last=False)
            self._cache_bytes -= self._pixmap_bytes(oldest_key)
        self._cache_bytes = max(0, self._cache_bytes)

    @staticmethod
    def _pixmap_bytes(key: tuple[int, int, int]) -> int:
        _page, width, height = key
        return max(1, width) * max(1, height) * 4

    def _clear_pages(self) -> None:
        for slot in self._page_widgets.values():
            slot.hide()
            slot.deleteLater()
        self._page_widgets.clear()

    def _visible_range(self) -> tuple[int, int]:
        if not self._page_tops:
            return (0, -1)
        bar = self._scroll.verticalScrollBar()
        top = bar.value()
        bottom = top + max(1, self._scroll.viewport().height())
        first = max(0, bisect.bisect_right(self._page_tops, top) - 1)
        last = min(len(self._page_tops) - 1, bisect.bisect_right(self._page_tops, bottom) - 1)
        if last < first:
            last = first
        return (
            max(0, first - _OVERSCAN_PAGES),
            min(len(self._page_tops) - 1, last + _OVERSCAN_PAGES),
        )

    def _ensure_page_widget(self, page: int) -> _PdfPageSlot | None:
        if page < 0 or page >= len(self._display_sizes):
            return None
        slot = self._page_widgets.get(page)
        if slot is None:
            slot = _PdfPageSlot(page, self._tr, self.retry_page)
            slot.setParent(self._canvas)
            self._page_widgets[page] = slot
        size = self._display_sizes[page]
        canvas_width = max(self._canvas.width(), size.width() + 2 * _MARGIN)
        x = max(_MARGIN, (canvas_width - size.width()) // 2)
        slot.setGeometry(x, self._page_tops[page], size.width(), size.height())
        error = self._page_errors.get(page)
        if error is not None:
            slot.show_error()
        else:
            cached = self._cached_pixmap(page, size)
            if cached is not None:
                slot.show_pixmap(cached)
        slot.show()
        return slot

    def _rebuild_active_slots(self) -> None:
        if not self._ready or not self._page_tops:
            self._clear_pages()
            return
        first, last = self._visible_range()
        wanted = set(range(first, last + 1))
        for page in list(self._page_widgets):
            if page not in wanted:
                slot = self._page_widgets.pop(page)
                slot.clear_content()
                slot.hide()
                slot.deleteLater()
        for page in range(first, last + 1):
            self._ensure_page_widget(page)

    def _relayout_preserving_position(self) -> None:
        if not self._ready:
            return
        page = self.current_page
        ratio = self.scroll_ratio
        self._apply_zoom_layout()
        self._restore_scroll(page, ratio)
        self._update_page_controls()

    def _restore_scroll(self, page: int, ratio: float) -> None:
        if not self._ready or self.page_count <= 0:
            return
        bar = self._scroll.verticalScrollBar()
        target = max(0, min(int(page), self.page_count - 1))
        bar.setValue(self._page_tops[target] if target < len(self._page_tops) else 0)
        maximum = bar.maximum()
        if maximum > 0 and ratio > 0:
            bar.setValue(round(max(0.0, min(1.0, ratio)) * maximum))
        self._update_current_page(bar.value())
        self._schedule_visible_renders()

    def _schedule_visible_renders(self) -> None:
        if not self._ready or self._path is None:
            return
        self._rebuild_active_slots()
        first, last = self._visible_range()
        for index in range(first, last + 1):
            self._request_render(index)

    def _request_render(self, index: int) -> None:
        if self._path is None or index < 0 or index >= len(self._display_sizes):
            return
        if index in self._pending or index in self._page_errors:
            return
        size = self._display_sizes[index]
        if self._cached_pixmap(index, size) is not None:
            self._ensure_page_widget(index)
            return
        width, height = self._render_pixel_size(size)
        if width < 8 or height < 8:
            return
        self._pending.add(index)
        self._pool.start(
            _PdfRenderTask(
                generation=self._render_generation,
                path=self._path,
                page=index,
                width=width,
                height=height,
                bridge=self._bridge,
                cancel=self._render_cancel,
            )
        )

    def _update_current_page(self, scroll_value: int) -> None:
        if not self._ready or not self._page_tops:
            return
        viewport_height = max(1, self._scroll.viewport().height())
        center = scroll_value + viewport_height // 2
        current = bisect.bisect_right(self._page_tops, center) - 1
        current = max(0, min(current, len(self._page_tops) - 1))
        if current != self._current_page:
            self._current_page = current
            self._update_page_controls()
            self.page_changed.emit(self.current_page, self.page_count)

    def _on_scroll_changed(self, value: int) -> None:
        if not self._ready:
            return
        self._update_current_page(value)
        self._schedule_visible_renders()
        self.view_changed.emit()

    def _on_task_finished(self, payload: object) -> None:
        if not isinstance(payload, tuple) or len(payload) != 6:
            return
        kind, generation, page, render_size, data, error = payload
        if kind == "probe":
            self._on_probe_finished(generation, data, error)
            return
        if kind != "render":
            return
        if generation != self._render_generation or self._path is None or not self._ready:
            return
        if isinstance(page, int):
            self._pending.discard(page)
        if not isinstance(page, int) or page < 0 or page >= len(self._display_sizes):
            return
        error_code = self._render_error_code(data, error)
        if error_code is not None:
            self._page_errors[page] = error_code
            slot = self._page_widgets.get(page)
            if slot is None:
                slot = self._ensure_page_widget(page)
            if slot is not None:
                slot.show_error()
            return
        image_bytes = data if isinstance(data, bytes) else getattr(data, "data", None)
        if not isinstance(image_bytes, bytes) or not image_bytes:
            return
        if not isinstance(render_size, tuple) or len(render_size) != 2:
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(image_bytes):
            self._page_errors[page] = "decode_failed"
            slot = self._page_widgets.get(page) or self._ensure_page_widget(page)
            if slot is not None:
                slot.show_error()
            return
        size = self._display_sizes[page]
        requested_width = max(1, int(render_size[0]))
        scale = requested_width / max(1, size.width())
        if abs(scale - 1.0) > 0.01:
            pixmap.setDevicePixelRatio(scale)
        key = (page, requested_width, max(1, int(render_size[1])))
        self._cache_put(key, pixmap)
        slot = self._page_widgets.get(page)
        if slot is None:
            first, last = self._visible_range()
            if first <= page <= last:
                slot = self._ensure_page_widget(page)
        if slot is not None:
            slot.setGeometry(slot.x(), self._page_tops[page], size.width(), size.height())
            slot.show_pixmap(pixmap)

    @staticmethod
    def _render_error_code(data: object, error: object) -> str | None:
        if error is not None:
            return "exception"
        if isinstance(data, bytes):
            return None if data else "empty_result"
        status = getattr(data, "status", None)
        if status == "ok":
            image = getattr(data, "data", None)
            return None if isinstance(image, bytes) and image else "empty_result"
        code = getattr(data, "error_code", "") or status or "render_failed"
        return str(code)

    def _on_probe_finished(self, generation: int, result: object, error: object) -> None:
        if generation != self._probe_generation:
            return
        if error is not None:
            self._set_error(self._tr("reader.pdf.error_corrupt"))
            return
        status = getattr(result, "status", None)
        if status is None and isinstance(result, dict):
            status = result.get("status")
        if status in ("password_required", "encrypted"):
            self._set_error(self._tr("reader.pdf.error_encrypted"))
            return
        if status == "too_many_pages":
            self._set_error(self._tr("reader.pdf.error_too_many_pages"))
            return
        if status in ("unsupported", "unavailable"):
            self._set_error(self._tr("reader.pdf.error_unavailable"))
            return
        if status != "ok":
            self._set_error(self._tr("reader.pdf.error_corrupt"))
            return
        raw_sizes = getattr(result, "sizes", None)
        if raw_sizes is None and isinstance(result, dict):
            raw_sizes = result.get("sizes")
        if not isinstance(raw_sizes, (list, tuple)) or not raw_sizes:
            self._set_error(self._tr("reader.pdf.error_corrupt"))
            return
        page_sizes: list[tuple[float, float]] = []
        for raw in raw_sizes:
            if (
                not isinstance(raw, (list, tuple))
                or len(raw) != 2
                or not all(
                    isinstance(value, (int, float)) and not isinstance(value, bool) for value in raw
                )
            ):
                self._set_error(self._tr("reader.pdf.error_corrupt"))
                return
            page_sizes.append((float(raw[0]), float(raw[1])))
        self._page_sizes = page_sizes
        self._ready = True
        self._error_text = None
        self._apply_zoom_layout()
        self._controls.show()
        self._stack.setCurrentWidget(self._scroll)
        self._sync_zoom_combo()
        self._update_page_controls()
        if not self._announced_ready:
            self._announced_ready = True
            self.ready.emit()
        QTimer.singleShot(0, self._after_ready_layout)

    def _after_ready_layout(self) -> None:
        if not self._ready:
            return
        self._relayout_preserving_position()
        if self._restore_pending:
            self._apply_restore()

    def _sync_zoom_combo(self) -> None:
        index = self._zoom_combo.findData(self._zoom_key)
        if index >= 0 and self._zoom_combo.currentIndex() != index:
            self._zoom_combo.blockSignals(True)
            self._zoom_combo.setCurrentIndex(index)
            self._zoom_combo.blockSignals(False)

    def _set_error(self, detail: str) -> None:
        if not self._ready and self._error_text == detail:
            return
        self._ready = False
        self._error_text = detail
        self._render_cancel.set()
        self._render_generation += 1
        self._render_cancel = threading.Event()
        self._pending.clear()
        self._clear_pages()
        self._controls.hide()
        self._message_label.setText(self._tr("reader.pdf.error_message", detail=detail))
        self._stack.setCurrentWidget(self._message_label)
        self.error.emit(detail)

    def shutdown(self) -> None:
        """Cancel queued probe/render tasks and prevent late callbacks."""
        self._probe_cancel.set()
        self._render_cancel.set()
        self._probe_generation += 1
        self._render_generation += 1
        self._pending.clear()

    def _on_zoom_selected(self, index: int) -> None:
        if index < 0:
            return
        key = self._zoom_combo.itemData(index)
        if isinstance(key, str) and key != self._zoom_key:
            self.set_zoom_preset(key)

    def _update_page_controls(self) -> None:
        count = self.page_count
        if count <= 0:
            self._page_label.setText(self._tr("reader.page_counter", index=0, total=0))
            self._prev_button.setEnabled(False)
            self._next_button.setEnabled(False)
            return
        page = self.current_page
        self._page_label.setText(self._tr("reader.page_counter", index=page + 1, total=count))
        self._prev_button.setEnabled(page > 0)
        self._next_button.setEnabled(page < count - 1)

    def _apply_restore(self) -> None:
        if not self._ready or not self._restore_pending:
            return
        self._restore_attempts = 0
        QTimer.singleShot(0, self._apply_restore_scroll)

    def _apply_restore_scroll(self) -> None:
        if not self._ready or not self._restore_pending:
            return
        bar = self._scroll.verticalScrollBar()
        maximum = bar.maximum()
        if maximum <= 0 and self._restore_attempts < 6:
            self._restore_attempts += 1
            QTimer.singleShot(20, self._apply_restore_scroll)
            return
        if self.page_count > 0:
            target = max(0, min(self._restore_page, self.page_count - 1))
            bar.setValue(self._page_tops[target] if target < len(self._page_tops) else 0)
            maximum = bar.maximum()
            if maximum > 0:
                bar.setValue(round(self._restore_ratio * maximum))
        else:
            bar.setValue(round(self._restore_ratio * maximum))
        self._restore_pending = False
        self._update_current_page(bar.value())
        self._update_page_controls()
        self._schedule_visible_renders()
