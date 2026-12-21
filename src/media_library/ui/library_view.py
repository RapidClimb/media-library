"""List model and painted card delegate for the library grid."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..library import LibraryItem
from .cover_loader import CoverArtLoader
from .motion import ROW_MS, animations_enabled, make_animation, mech_curve
from .paint_kit import cut_path, draw_corner_brackets, elide, widget_theme
from .paint_kit import text_width as measure_text
from .paint_kit import ui_font as _font
from .theme import card_palette

if TYPE_CHECKING:
    from ..thumbnails import ThumbnailCache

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
WHEEL_SCROLL_STEP = 56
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

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        """Use a steady, slower pixel step for mouse-wheel scrolling.

        Qt's icon-mode default can skip a large part of a dense grid per notch.
        High-resolution touchpads keep their native pixel deltas; classic wheel
        notches use a bounded pixel step instead.
        """
        angle = event.angleDelta().y()
        if angle and not event.pixelDelta().y():
            bar = self.verticalScrollBar()
            steps = angle / 120.0
            bar.setValue(bar.value() - round(steps * WHEEL_SCROLL_STEP))
            event.accept()
            return
        super().wheelEvent(event)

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

    def append_items(self, items: list[LibraryItem] | tuple[LibraryItem, ...]) -> int:
        """Append a following page without resetting the whole model."""
        incoming = list(items)
        if not incoming:
            return 0
        first = len(self._items)
        last = first + len(incoming) - 1
        self.beginInsertRows(QModelIndex(), first, last)
        self._items.extend(incoming)
        self.endInsertRows()
        return len(incoming)

    def item(self, row: int) -> LibraryItem | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def replace_item(self, row: int, item: LibraryItem) -> None:
        """Swap one row in place and repaint it without resetting the model."""
        if 0 <= row < len(self._items):
            self._items[row] = item
            index = self.index(row, 0)
            self.dataChanged.emit(index, index)

    def items(self) -> tuple[LibraryItem, ...]:
        return tuple(self._items)


class LibraryCardDelegate(QStyledItemDelegate):
    """Paints the Endfield index card: full-bleed cover, title band, file no.

    The active record fills its title band with the single signal colour and
    switches the band copy to ink. Selection is carried by that filled band
    and a trace border rather than yellow text on an ink surface. Keyboard
    focus draws registration brackets on any focused card.
    """

    cover_ready = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.category_labels: dict[str, str] = {}
        self.cover_labels: dict[str, str] = {}
        self.status_labels: dict[str, str] = {}
        self.folder_label = "Folder"
        self._cell_width = CELL_WIDTH
        self._cover_loader = CoverArtLoader(parent=self)
        self._cover_loader.changed.connect(self.cover_ready.emit)

    @property
    def thumbnails(self) -> ThumbnailCache | None:
        return self._cover_loader.thumbnails

    @thumbnails.setter
    def thumbnails(self, value: ThumbnailCache | None) -> None:
        self._cover_loader.thumbnails = value

    def invalidate_cover_cache(self) -> None:
        """Drop decoded artwork after a coherent catalog change."""
        self._cover_loader.invalidate()

    def set_cell_width(self, width: int) -> None:
        """Fluid card width, driven by :class:`LibraryGridView` on resize."""
        width = max(1, int(width))
        if width == self._cell_width:
            return
        self._cell_width = width
        # Old-size cover requests are stale after a resize; next paint
        # schedules the new dimensions with newest-first priority.
        self._cover_loader.cancel_outstanding()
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
                palette["card_bg"],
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
        self._paint_cover(painter, item, cover, palette, index.row(), widget)
        if item.availability != "available":
            self._paint_status_overlay(painter, item, cover, palette)
        if item.badges:
            self._paint_badges(painter, item, cover, palette, selected)

        # The selected record uses a solid signal title band with ink text
        # (and its existing numbering) instead of the old left trace strip.
        shift = 0.0
        if selected:
            band_top = cover.bottom() + 2.0
            band_height = max(0.0, (card.bottom() - 2.0 - band_top) * progress)
            painter.save()
            painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
            painter.fillRect(
                QRectF(card.left() + 2.0, band_top, card.width() - 4.0, band_height),
                QColor(palette["selected_bg"]),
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

        meta_font = _font(11, 600)
        painter.setFont(meta_font)
        # Ink on the signal band: never grey or yellow text on a coloured fill.
        meta_color = QColor(palette["title_selected"] if selected else palette["meta_text"])
        painter.setPen(meta_color)
        meta_rect = QRectF(
            card.left() + 11.0 + shift,
            title_rect.bottom() + 1,
            text_width_available,
            15,
        )
        category_label = self.category_labels.get(item.category, item.category)
        left_text = f"No.{index.row() + 1:03d} / {category_label}"
        kind_label = self.folder_label if item.kind == "folder" else item.kind.upper()
        kind_font = _font(11, 600, width=125)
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
        row: int,
        widget: object | None = None,
    ) -> None:
        """Paint the cover area: real art stays clean; placeholder gets a label."""
        dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
        painter.save()
        painter.setClipRect(cover)
        placeholder_bg = QColor(palette["cover_bg"])
        painter.fillRect(cover, placeholder_bg)
        drew_art = False

        if item.cover_path:
            cover_pixmap = self._cover_pixmap(
                item.cover_path,
                cover.toRect().size(),
                fit="cover",
                use_thumbnail=True,
                device_pixel_ratio=dpr,
            )
            if cover_pixmap is not None and not cover_pixmap.isNull():
                painter.drawPixmap(cover.toRect(), cover_pixmap)
                drew_art = True
        if not drew_art and item.icon_path:
            icon_pixmap = self._cover_pixmap(
                item.icon_path,
                QSize(max(1, int(cover.width() - 40)), max(1, int(cover.height() - 26))),
                fit="contain",
                use_thumbnail=False,
                device_pixel_ratio=dpr,
            )
            if icon_pixmap is not None and not icon_pixmap.isNull():
                logical_w = icon_pixmap.width() / max(1.0, icon_pixmap.devicePixelRatio())
                logical_h = icon_pixmap.height() / max(1.0, icon_pixmap.devicePixelRatio())
                painter.drawPixmap(
                    int(cover.center().x() - logical_w / 2),
                    int(cover.center().y() - logical_h / 2),
                    icon_pixmap,
                )
                drew_art = True
        if drew_art:
            painter.restore()
            return

        # Placeholder: large file number as a drafting watermark, plus category.
        number_font = _font(38, 800)
        painter.setFont(number_font)
        watermark = QColor(palette["cover_ink"])
        watermark.setAlpha(44)
        painter.setPen(watermark)
        painter.drawText(
            QRectF(cover.left() + 8, cover.top() + 6, cover.width() - 16, 44),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
            f"{row + 1:03d}",
        )
        hatch = QColor(palette["cover_ink"])
        hatch.setAlpha(34)
        painter.setPen(QPen(hatch, 1.0))
        painter.drawLine(
            QPointF(cover.left(), cover.bottom() - 24), QPointF(cover.left() + 28, cover.bottom())
        )
        painter.drawLine(
            QPointF(cover.left(), cover.bottom() - 16), QPointF(cover.left() + 44, cover.bottom())
        )
        cover_font = _font(15, 800, width=125)
        painter.setFont(cover_font)
        painter.setPen(QColor(palette["cover_ink"]))
        caption = self.cover_labels.get(item.category, item.category.upper())
        painter.drawText(
            QRectF(cover.left() + 14, cover.bottom() - 36, cover.width() - 28, 22),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(f"// {caption}", cover_font, cover.width() - 28),
        )
        painter.restore()

    def _cover_pixmap(
        self,
        source: str,
        target: QSize,
        *,
        fit: str = "cover",
        use_thumbnail: bool = True,
        device_pixel_ratio: float = 1.0,
    ) -> QPixmap | None:
        """Read only the in-memory cover cache; schedule a worker on a miss."""
        return self._cover_loader.lookup(
            source,
            target.width(),
            target.height(),
            fit=fit,
            use_thumbnail=use_thumbnail,
            device_pixel_ratio=device_pixel_ratio,
        )

    def _paint_badges(
        self,
        painter,
        item,
        cover: QRectF,
        palette: dict[str, str],
        selected: bool,
    ) -> None:
        """Paint compact collection membership badges in the cover's top-left."""
        font = _font(11, 700, width=125)
        measure_font = font
        painter.save()
        painter.setClipRect(cover)
        x = cover.left() + 8.0
        y = cover.top() + 8.0
        for text in item.badges[:2]:
            width = min(cover.width() - 16.0, measure_text(text, measure_font) + 14.0)
            rect = QRectF(x, y, width, 20.0)
            painter.fillRect(
                rect,
                QColor(palette["selected_bg"] if selected else palette["title_selected"]),
            )
            painter.setFont(font)
            painter.setPen(QColor(palette["title_selected"] if selected else palette["label_text"]))
            painter.drawText(
                rect, int(Qt.AlignmentFlag.AlignCenter), elide(text, font, width - 6.0)
            )
            x += width + 5.0
            if x >= cover.right() - 40.0:
                break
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
        status_font = _font(13, 700)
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
