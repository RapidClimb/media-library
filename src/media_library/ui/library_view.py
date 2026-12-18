"""List model and painted card delegate for the library grid."""

from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..library import LibraryItem
from .motion import ROW_MS, animations_enabled, make_animation, mech_curve
from .paint_kit import cut_path, draw_corner_brackets, elide, widget_theme
from .paint_kit import text_width as measure_text
from .paint_kit import ui_font as _font
from .theme import card_palette

logger = logging.getLogger(__name__)

ITEM_ROLE = int(Qt.ItemDataRole.UserRole) + 1
CELL_WIDTH = 240
CELL_HEIGHT = 196
GRID_TARGET_WIDTH = 244
GRID_MIN_WIDTH = 214
# QListView reserves the vertical-scrollbar extent while wrapping items, so
# column fitting uses the whole list width minus that reserve. Using the list
# width (not the viewport) keeps the column count stable when the scrollbar
# appears or disappears.
GRID_SCROLL_RESERVE = 18
COVER_CACHE_LIMIT = 64
_NO_PARENT = QModelIndex()


def fit_grid_size(available_width: int, *, cell_height: int = CELL_HEIGHT) -> QSize:
    """Pick a fluid column count for the available grid width.

    Cards target ~244px; when the nearest column count would squeeze them
    below ``GRID_MIN_WIDTH`` the grid drops a column instead of clipping.
    """
    width = max(1, int(available_width))
    columns = max(1, int(width / GRID_TARGET_WIDTH + 0.5))
    while columns > 1 and width // columns < GRID_MIN_WIDTH:
        columns -= 1
    return QSize(max(1, width // columns), cell_height)


class LibraryGridView(QListView):
    """Icon-mode grid whose cell width follows the viewport width."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._selection_animation: QVariantAnimation | None = None
        self._selection_value = 1.0
        self._animated_row: int | None = None

    def selection_progress(self, row: int) -> float:
        """Return the 0..1 landing progress of the current row's selection trace.

        Every other row — and any row once the animation has finished, or when
        motion is reduced — reports 1.0 (the fully landed state).
        """
        if row == self._animated_row and self._selection_animation is not None:
            return max(0.0, min(1.0, self._selection_value))
        return 1.0

    def _stop_selection_animation(self) -> None:
        animation = self._selection_animation
        self._selection_animation = None
        self._animated_row = None
        self._selection_value = 1.0
        if animation is not None:
            animation.stop()
            animation.deleteLater()

    def _update_row(self, row: int | None) -> None:
        """Repaint one card and its surrounding focus brackets, not the whole grid."""
        model = self.model()
        if row is None or model is None:
            self.viewport().update()
            return
        rect = self.visualRect(model.index(row, 0))
        if rect.isValid():
            self.viewport().update(rect)
        else:
            self.viewport().update()

    def _on_selection_value(self, value: object) -> None:
        if self.sender() is not self._selection_animation:
            return
        if isinstance(value, (int, float)):
            self._selection_value = max(0.0, min(1.0, float(value)))
        else:
            self._selection_value = 1.0
        self._update_row(self._animated_row)

    def _on_selection_finished(self) -> None:
        animation = self.sender()
        if animation is not self._selection_animation:
            return
        row = self._animated_row
        self._selection_animation = None
        self._animated_row = None
        self._selection_value = 1.0
        if animation is not None:
            animation.deleteLater()
        self._update_row(row)

    def currentChanged(  # noqa: N802 - Qt override
        self, current: QModelIndex, previous: QModelIndex
    ) -> None:
        """Animate a newly current row; initial population lands fully."""
        super().currentChanged(current, previous)
        self._stop_selection_animation()
        fresh_selection = (
            animations_enabled()
            and current.isValid()
            and previous.isValid()
            and current.model() is previous.model()
            and current.row() != previous.row()
        )
        if not fresh_selection:
            self.viewport().update()
            return
        self._animated_row = current.row()
        self._selection_value = 0.0
        animation = make_animation(
            self,
            start=0.0,
            end=1.0,
            duration_ms=ROW_MS,
            curve=mech_curve(),
        )
        animation.valueChanged.connect(self._on_selection_value)
        animation.finished.connect(self._on_selection_finished)
        self._selection_animation = animation
        animation.start()
        self.viewport().update()

    def reset(self) -> None:  # noqa: N802 - Qt override
        """Drop a running landing animation when the model is replaced."""
        self._stop_selection_animation()
        super().reset()
        self.viewport().update()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_columns()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._fit_columns()

    def _fit_columns(self) -> None:
        width = self.width() - GRID_SCROLL_RESERVE
        if width <= 0:
            return
        size = fit_grid_size(width, cell_height=CELL_HEIGHT)
        delegate = self.itemDelegate()
        if hasattr(delegate, "set_cell_width"):
            delegate.set_cell_width(size.width())
        if self.gridSize() != size:
            self.setGridSize(size)
            self.scheduleDelayedItemsLayout()


class LibraryListModel(QAbstractListModel):
    """Holds the currently filtered library items for the grid view."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[LibraryItem] = []

    def rowCount(self, parent: QModelIndex = _NO_PARENT) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: ANN201
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        item = self._items[index.row()]
        if role == ITEM_ROLE:
            return item
        if role == Qt.ItemDataRole.DisplayRole:
            return item.effective_title
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{item.name}\n{item.full_path}"
        return None

    def set_items(self, items: list[LibraryItem] | tuple[LibraryItem, ...]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def item(self, row: int) -> LibraryItem | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def items(self) -> tuple[LibraryItem, ...]:
        return tuple(self._items)


class LibraryCardDelegate(QStyledItemDelegate):
    """Paints the Endfield index card: full-bleed cover, title band, file no.

    Placeholder covers invert to ink-on-yellow when selected, so the active
    record is readable at a glance without relying on a thin outline alone.
    The current record lands a trace strip on its left edge and steps its
    title band right, while keyboard focus draws registration brackets on any
    focused card.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.category_labels: dict[str, str] = {}
        self.cover_labels: dict[str, str] = {}
        self.status_labels: dict[str, str] = {}
        self.folder_label = "Folder"
        self.thumbnails = None
        self._cell_width = CELL_WIDTH
        # Decoded + scaled cover art is cached per delegate (small LRU). Without
        # it every selection-animation frame re-decoded every visible cover.
        self._cover_cache: OrderedDict[tuple[str, int, int, int, int], QPixmap] = OrderedDict()

    def set_cell_width(self, width: int) -> None:
        """Fluid card width, driven by :class:`LibraryGridView` on resize."""
        width = max(1, int(width))
        if width == self._cell_width:
            return
        self._cell_width = width
        self.sizeHintChanged.emit(QModelIndex())

    def set_texts(
        self,
        *,
        category_labels: dict[str, str],
        cover_labels: dict[str, str],
        status_labels: dict[str, str],
        folder_label: str,
    ) -> None:
        self.category_labels = category_labels
        self.cover_labels = cover_labels
        self.status_labels = status_labels
        self.folder_label = folder_label

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        del option, index
        return QSize(self._cell_width, CELL_HEIGHT)

    # ------------------------------------------------------------------ painting
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        item = index.data(ITEM_ROLE)
        if not isinstance(item, LibraryItem):
            return
        palette = card_palette(widget_theme(option.widget))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        progress = 1.0
        widget = option.widget
        if isinstance(widget, LibraryGridView):
            progress = max(0.0, min(1.0, widget.selection_progress(index.row())))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        card = QRectF(option.rect).adjusted(4, 4, -4, -4)
        if selected:
            background, border, border_width = (
                palette["selected_bg"],
                palette["selected_border"],
                2.0,
            )
        elif hovered:
            background, border, border_width = palette["hover_bg"], palette["hover_border"], 1.0
        else:
            background, border, border_width = palette["card_bg"], palette["card_border"], 1.0
        path = cut_path(card, 12.0)
        painter.fillPath(path, QColor(background))
        painter.setPen(QPen(QColor(border), border_width))
        painter.drawPath(path)

        cover = QRectF(card.left() + 2, card.top() + 2, card.width() - 4, 114)
        cover_caption = self._paint_cover(painter, item, cover, palette, selected, index.row())
        if cover_caption:
            self._paint_cover_caption(painter, cover_caption, cover, palette, selected)
        if item.availability != "available":
            self._paint_status_overlay(painter, item, cover, palette)

        # The current record lands a 4px ink trace down the left of its yellow
        # title band and steps the text band right. Both are driven by the same
        # progress so the move settles together; the cut-corner path keeps the
        # strip inside the card.
        shift = 6.0 * progress if selected else 0.0
        if selected:
            trace_top = cover.bottom() + 2.0
            trace_height = max(0.0, (card.bottom() - 2.0 - trace_top) * progress)
            if trace_height > 0.0:
                painter.save()
                painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
                painter.fillRect(
                    QRectF(card.left() + 2.0, trace_top, 4.0, trace_height),
                    QColor(palette["title_selected"]),
                )
                painter.restore()

        title_font = _font(13, 800)
        painter.setFont(title_font)
        if selected:
            title_color = QColor(palette["title_selected"])
        elif item.availability == "available":
            title_color = QColor(palette["title_available"])
        else:
            title_color = QColor(palette["title_unavailable"])
        painter.setPen(title_color)
        text_width_available = max(1.0, card.width() - 22.0 - shift)
        title_rect = QRectF(
            card.left() + 11.0 + shift,
            cover.bottom() + 9,
            text_width_available,
            20,
        )
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(item.effective_title, title_font, title_rect.width()),
        )

        meta_font = _font(10, 600)
        painter.setFont(meta_font)
        meta_color = QColor(palette["title_selected"] if selected else palette["meta_text"])
        if selected:
            meta_color.setAlpha(190)
        painter.setPen(meta_color)
        category_label = self.category_labels.get(item.category, item.category)
        meta_rect = QRectF(
            card.left() + 11.0 + shift,
            title_rect.bottom() + 1,
            text_width_available,
            15,
        )
        left_text = f"No.{index.row() + 1:03d} / {category_label}"
        kind_label = self.folder_label if item.kind == "folder" else item.kind.upper()
        kind_font = _font(10, 600, width=125)
        kind_width = min(
            measure_text(kind_label, kind_font),
            meta_rect.width() * 0.42,
        )
        painter.setFont(kind_font)
        painter.drawText(
            meta_rect,
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            elide(kind_label, kind_font, kind_width),
        )
        painter.setFont(meta_font)
        left_width = max(1.0, meta_rect.width() - kind_width - 8.0)
        painter.drawText(
            QRectF(meta_rect.left(), meta_rect.top(), left_width, 15),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(left_text, meta_font, left_width),
        )
        if focused:
            # Registration brackets show keyboard focus on both selected and
            # unselected cards. They sit just outside the card on the viewport
            # panel, so plain ink (light) / near-white (dark) is the legible
            # choice for both states; title_selected would vanish on the dark
            # panel background around a yellow selected card.
            draw_corner_brackets(
                painter,
                QRectF(option.rect).adjusted(1.2, 1.2, -1.2, -1.2),
                color=QColor(palette["title_available"]),
                length=9.0,
                width=1.8,
            )
        painter.restore()

    def _paint_cover(
        self,
        painter: QPainter,
        item: LibraryItem,
        cover: QRectF,
        palette: dict[str, str],
        selected: bool,
        row: int,
    ) -> str | None:
        """Paint the cover area; return a caption to overlay on real art."""
        painter.save()
        painter.setClipRect(cover)
        placeholder_bg = QColor(palette["title_selected"] if selected else palette["cover_bg"])
        painter.fillRect(cover, placeholder_bg)
        drew_art = False

        if item.cover_path:
            cover_pixmap = self._cover_pixmap(item.cover_path, cover.toRect().size())
            if not cover_pixmap.isNull():
                painter.drawPixmap(cover.toRect(), cover_pixmap)
                drew_art = True
        if not drew_art and item.icon_path:
            icon_pixmap = QPixmap(item.icon_path)
            if not icon_pixmap.isNull():
                scaled = icon_pixmap.scaled(
                    int(cover.width() - 40),
                    int(cover.height() - 26),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(
                    int(cover.center().x() - scaled.width() / 2),
                    int(cover.center().y() - scaled.height() / 2),
                    scaled,
                )
                drew_art = True
        if drew_art:
            painter.restore()
            return self.cover_labels.get(item.category, item.category.upper())

        # Placeholder: large file number as a drafting watermark, plus category.
        number_font = _font(34, 800)
        painter.setFont(number_font)
        watermark = QColor(palette["selected_bg"] if selected else palette["cover_ink"])
        watermark.setAlpha(58 if selected else 44)
        painter.setPen(watermark)
        painter.drawText(
            QRectF(cover.left() + 8, cover.top() + 6, cover.width() - 16, 44),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
            f"{row + 1:03d}",
        )
        hatch = QColor(palette["selected_bg"] if selected else palette["cover_ink"])
        hatch.setAlpha(38 if selected else 34)
        painter.setPen(QPen(hatch, 1.0))
        painter.drawLine(
            QPointF(cover.left(), cover.bottom() - 24), QPointF(cover.left() + 28, cover.bottom())
        )
        painter.drawLine(
            QPointF(cover.left(), cover.bottom() - 16), QPointF(cover.left() + 44, cover.bottom())
        )
        cover_font = _font(14, 800, width=125)
        painter.setFont(cover_font)
        painter.setPen(QColor(palette["selected_bg"] if selected else palette["cover_ink"]))
        caption = self.cover_labels.get(item.category, item.category.upper())
        painter.drawText(
            QRectF(cover.left() + 14, cover.bottom() - 36, cover.width() - 28, 22),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(f"// {caption}", cover_font, cover.width() - 28),
        )
        painter.restore()
        return None

    def _cover_pixmap(self, cover_path: str, target: QSize) -> QPixmap:
        source = cover_path
        thumbnails = self.thumbnails
        if thumbnails is not None:
            try:
                thumbnail = thumbnails.get_or_create(cover_path)
            except Exception:
                logger.exception("Could not read thumbnail cache for %s", cover_path)
                thumbnail = None
            if thumbnail is not None:
                source = str(thumbnail)
        try:
            info = Path(source).stat()
            signature = (int(info.st_mtime_ns), int(info.st_size))
        except OSError:
            signature = (0, 0)
        key = (source, target.width(), target.height(), signature[0], signature[1])
        cached = self._cover_cache.pop(key, None)
        if cached is not None:
            self._cover_cache[key] = cached
            return cached
        pixmap = QPixmap(source)
        if pixmap.isNull() and source != cover_path:
            pixmap = QPixmap(cover_path)
        if pixmap.isNull():
            return pixmap
        scaled = pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = max(0, (scaled.width() - target.width()) // 2)
        y = max(0, (scaled.height() - target.height()) // 2)
        result = scaled.copy(x, y, target.width(), target.height())
        self._cover_cache[key] = result
        while len(self._cover_cache) > COVER_CACHE_LIMIT:
            self._cover_cache.popitem(last=False)
        return result

    @staticmethod
    def _paint_cover_caption(
        painter: QPainter,
        caption: str,
        cover: QRectF,
        palette: dict[str, str],
        selected: bool,
    ) -> None:
        """A dark label block keeps the category readable over any artwork."""
        font = _font(11, 700, width=125)
        painter.save()
        painter.setFont(font)
        width = min(cover.width() - 20, measure_text(caption, font) + 22)
        block = QRectF(cover.left() + 8, cover.bottom() - 28, width, 20)
        background = QColor(palette["selected_bg"] if selected else palette["title_selected"])
        background.setAlpha(235)
        painter.fillRect(block, background)
        painter.setPen(QColor(palette["title_selected"] if selected else palette["selected_bg"]))
        painter.drawText(
            block,
            int(Qt.AlignmentFlag.AlignCenter),
            elide(caption, font, block.width() - 8),
        )
        painter.restore()

    def _paint_status_overlay(
        self,
        painter: QPainter,
        item: LibraryItem,
        cover: QRectF,
        palette: dict[str, str],
    ) -> None:
        painter.save()
        painter.setClipRect(cover)
        scrim = QColor(palette["title_selected"])
        scrim.setAlpha(150)
        painter.fillRect(cover, scrim)
        status_text = self.status_labels.get(item.availability, item.availability)
        status_font = _font(12, 700)
        painter.setFont(status_font)
        pill_width = measure_text(status_text, status_font) + 26
        pill = QRectF(
            cover.center().x() - pill_width / 2,
            cover.center().y() - 13,
            pill_width,
            26,
        )
        if item.availability == "offline":
            pill_color, text_color = (
                QColor(palette["offline_bg"]),
                QColor(palette["offline_text"]),
            )
        else:
            pill_color, text_color = (
                QColor(palette["missing_bg"]),
                QColor(palette["missing_text"]),
            )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pill_color)
        painter.drawRect(pill)
        painter.setPen(text_color)
        painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), status_text)
        painter.restore()
