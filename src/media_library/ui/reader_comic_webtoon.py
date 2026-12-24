"""Continuous vertical (webtoon) comic view (N-02).

The widget keeps only placeholders for every page and asks the dialog to
decode pages near the viewport; decoded images live in a small LRU cache
owned by the reader mixin.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTextOption
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

from .endfield import token_color
from .paint_kit import ui_font, widget_token


class ComicWebtoonCanvas(QWidget):
    """Fixed-size painted canvas with one placeholder rect per page."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._widths: list[int] = []
        self._heights: list[int] = []
        self._offsets: list[int] = []
        self._images: dict[int, QImage] = {}
        self._errors: dict[int, str] = {}
        self._loading_text = ""
        self.setMouseTracking(True)

    def page_count(self) -> int:
        return len(self._heights)

    def page_size(self, index: int) -> QSize:
        if not 0 <= index < len(self._heights):
            return QSize(1, 1)
        return QSize(max(1, self._widths[index]), max(1, self._heights[index]))

    def page_rect(self, index: int) -> QRect:
        if not 0 <= index < len(self._heights):
            return QRect()
        width = max(1, self._widths[index])
        height = max(1, self._heights[index])
        x = max(0, (self.width() - width) // 2)
        return QRect(x, self._offsets[index], width, height)

    def target_rect(self, index: int) -> QRectF:
        """Return the fitted image rect inside ``page_rect`` in canvas coordinates."""
        rect = self.page_rect(index)
        image = self._images.get(index)
        size = image.size() if image is not None and not image.isNull() else rect.size()
        target = self._fit_image(size, rect.size())
        x = rect.x() + (rect.width() - target.width()) / 2.0
        y = rect.y() + (rect.height() - target.height()) / 2.0
        return QRectF(x, y, float(target.width()), float(target.height()))

    def page_top(self, index: int) -> int:
        if not self._heights:
            return 0
        clamped = max(0, min(index, len(self._heights) - 1))
        return self._offsets[clamped]

    def page_at(self, y: int) -> int:
        if not self._heights:
            return 0
        target = max(0, int(y))
        for index, offset in enumerate(self._offsets):
            bottom = offset + self._heights[index]
            if target < bottom:
                return index
        return len(self._heights) - 1

    def configure(self, widths: Sequence[int], heights: Sequence[int]) -> None:
        self._widths = [max(1, int(width)) for width in widths]
        self._heights = [max(1, int(height)) for height in heights]
        offsets: list[int] = []
        total = 0
        for height in self._heights:
            offsets.append(total)
            total += height
        self._offsets = offsets
        canvas_width = max([1, *self._widths])
        self.setFixedSize(canvas_width, max(1, total))
        self.update()

    def set_image(self, index: int, image: QImage) -> None:
        self._images[index] = image
        self._errors.pop(index, None)
        self.update(self.page_rect(index).adjusted(0, 0, 1, 1))

    def remove_image(self, index: int) -> None:
        if index in self._images:
            self._images.pop(index, None)
            self.update(self.page_rect(index).adjusted(0, 0, 1, 1))

    def set_error(self, index: int, message: str) -> None:
        self._images.pop(index, None)
        self._errors[index] = message
        self.update(self.page_rect(index).adjusted(0, 0, 1, 1))

    def clear_images(self) -> None:
        self._images.clear()
        self._errors.clear()
        self.update()

    def clear_all(self) -> None:
        self._widths = []
        self._heights = []
        self._offsets = []
        self._images.clear()
        self._errors.clear()
        self.setFixedSize(1, 1)
        self.update()

    def loaded_indices(self) -> set[int]:
        return set(self._images)

    def error_indices(self) -> set[int]:
        return set(self._errors)

    def visible_indices(self, top: int, height: int, padding: int) -> list[int]:
        if not self._heights:
            return []
        pad = max(0, int(padding))
        start_y = max(0, int(top) - pad)
        # Inclusive last pixel inside the window so padding=0 never includes the
        # next slot that starts exactly at the viewport's bottom edge.
        end_y = max(start_y, int(top) + max(1, int(height)) - 1 + pad)
        first = self.page_at(start_y)
        last = self.page_at(end_y)
        return list(range(first, last + 1))

    def set_loading_text(self, text: str) -> None:
        self._loading_text = text
        self.update()

    def paintEvent(self, event) -> None:  # noqa: ANN001 - Qt virtual
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(token_color("paper")))
        if not self._heights:
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setFont(ui_font(13, 500))
        text_color = QColor(token_color("ink2"))
        border_color = QColor(token_color("rule"))
        panel_color = QColor(token_color("panel"))
        for index in range(len(self._heights)):
            rect = self.page_rect(index)
            image = self._images.get(index)
            if image is not None and not image.isNull():
                target = self.target_rect(index)
                painter.drawImage(target, image, QRectF(0.0, 0.0, image.width(), image.height()))
                # Frame the fitted target rect, not the full-width page slot.
                tx = int(target.left() + 0.5)
                ty = int(target.top() + 0.5)
                tw = max(1, int(round(target.width())))
                th = max(1, int(round(target.height())))
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
                painter.setPen(QPen(widget_token(self, "rule"), 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(tx, ty, tw - 1, th - 1)
                painter.restore()
                continue
            painter.fillRect(rect, panel_color)
            painter.setPen(QPen(border_color, 1))
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
            message = self._errors.get(index, self._loading_text)
            if message:
                painter.setPen(text_color)
                option = QTextOption()
                option.setAlignment(Qt.AlignmentFlag.AlignCenter)
                option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
                painter.drawText(rect.adjusted(12, 12, -12, -12), message, option)

    @staticmethod
    def _fit_image(natural: QSize, bounds: QSize) -> QSize:
        if natural.width() <= 0 or natural.height() <= 0:
            return bounds
        if bounds.width() <= 0 or bounds.height() <= 0:
            return natural
        if natural.width() * bounds.height() >= bounds.width() * natural.height():
            width = max(1, bounds.width())
            return QSize(width, max(1, round(width * natural.height() / natural.width())))
        height = max(1, bounds.height())
        return QSize(max(1, round(height * natural.width() / natural.height())), height)


class ComicWebtoonView(QScrollArea):
    """Scroll area around :class:`ComicWebtoonCanvas` with lazy page signals."""

    MAX_PREFETCH_PAGES = 8

    pageRequested = Signal(int)
    anchorChanged = Signal(int)
    userScrolled = Signal()
    viewWidthChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("comicWebtoonView")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._canvas = ComicWebtoonCanvas(self)
        self.setWidget(self._canvas)
        self._last_anchor = -1
        self._last_width = 0
        self._layout_pending = False
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

    @property
    def canvas(self) -> ComicWebtoonCanvas:
        return self._canvas

    def configure(self, widths: Sequence[int], heights: Sequence[int]) -> None:
        self._canvas.configure(widths, heights)
        self.verticalScrollBar().setPageStep(max(1, self.viewport().height()))
        self.verticalScrollBar().setSingleStep(max(24, self.viewport().height() // 8))
        self._emit_visible()

    def clear(self) -> None:
        self._canvas.clear_all()
        self._last_anchor = -1

    def scroll_ratio(self) -> float:
        bar = self.verticalScrollBar()
        maximum = bar.maximum()
        return bar.value() / maximum if maximum > 0 else 0.0

    def scroll_to_ratio(self, ratio: float) -> None:
        bar = self.verticalScrollBar()
        clamped = max(0.0, min(1.0, float(ratio)))
        bar.setValue(round(clamped * bar.maximum()))

    def scroll_to_page(self, index: int, *, top_align: bool = True) -> None:
        bar = self.verticalScrollBar()
        if top_align:
            bar.setValue(self._canvas.page_top(index))
        else:
            rect = self._canvas.page_rect(index)
            bar.setValue(max(0, rect.center().y() - self.viewport().height() // 2))

    def current_page_index(self) -> int:
        return self._canvas.page_at(self.verticalScrollBar().value())

    def visible_page_indices(self, padding: int | None = None) -> list[int]:
        if padding is None:
            padding = self.viewport().height()
        return self._canvas.visible_indices(
            self.verticalScrollBar().value(), self.viewport().height(), padding
        )

    def set_loading_text(self, text: str) -> None:
        self._canvas.set_loading_text(text)

    def set_image(self, index: int, image: QImage) -> None:
        self._canvas.set_image(index, image)

    def set_error(self, index: int, message: str) -> None:
        self._canvas.set_error(index, message)

    def remove_image(self, index: int) -> None:
        self._canvas.remove_image(index)

    def loaded_indices(self) -> set[int]:
        return self._canvas.loaded_indices()

    def error_indices(self) -> set[int]:
        return self._canvas.error_indices()

    def prefetch_page_indices(self) -> list[int]:
        """Strictly visible pages first, then nearest ±1 screen pages up to the cap."""
        visible = self.visible_page_indices(0)
        if not visible:
            return []
        visible_set = set(visible)
        anchor = self.current_page_index()
        neighbors = sorted(
            (index for index in self.visible_page_indices() if index not in visible_set),
            key=lambda index: abs(index - anchor),
        )
        room = max(0, self.MAX_PREFETCH_PAGES - len(visible))
        return [*visible, *neighbors[:room]]

    def request_visible(self) -> None:
        for index in self.prefetch_page_indices():
            self.pageRequested.emit(index)

    def _on_scroll(self, _value: int) -> None:
        anchor = self.current_page_index()
        if anchor != self._last_anchor:
            self._last_anchor = anchor
            self.anchorChanged.emit(anchor)
        self.request_visible()
        self.userScrolled.emit()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt virtual
        super().resizeEvent(event)
        self._maybe_emit_width()

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt virtual
        super().showEvent(event)
        self._maybe_emit_width()
        if not self._layout_pending:
            self._layout_pending = True
            QTimer.singleShot(0, self._after_show)

    def _after_show(self) -> None:
        self._layout_pending = False
        self._emit_visible()

    def _maybe_emit_width(self) -> None:
        width = self.viewport().width()
        if width > 0 and width != self._last_width:
            self._last_width = width
            self.viewWidthChanged.emit(width)

    def _emit_visible(self) -> None:
        self.request_visible()
