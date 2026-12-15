"""List model and painted card delegate for the library grid."""

from __future__ import annotations

import logging

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..library import LibraryItem
from .theme import card_palette

logger = logging.getLogger(__name__)

ITEM_ROLE = int(Qt.ItemDataRole.UserRole) + 1
CELL_WIDTH = 228
CELL_HEIGHT = 190

CATEGORY_GRADIENTS: dict[str, tuple[str, str]] = {
    "games": ("#143d48", "#1f7d78"),
    "anime": ("#462c43", "#9d4c68"),
    "videos": ("#1a3457", "#3167a8"),
    "images": ("#352d5a", "#6857a5"),
    "voice": ("#463422", "#a2703b"),
    "inbox": ("#3a3346", "#665778"),
    "bookmarks": ("#202f48", "#3e5e85"),
}
FALLBACK_GRADIENT = ("#23394a", "#2f566a")
_NO_PARENT = QModelIndex()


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
    """Paints a cover placeholder, title, category/type meta, and state badge."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.category_labels: dict[str, str] = {}
        self.cover_labels: dict[str, str] = {}
        self.status_labels: dict[str, str] = {}
        self.folder_label = "Folder"
        self.thumbnails = None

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
        return QSize(CELL_WIDTH, CELL_HEIGHT)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        item = index.data(ITEM_ROLE)
        if not isinstance(item, LibraryItem):
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        palette = card_palette()

        card = QRectF(option.rect).adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            background, border = palette["selected_bg"], palette["selected_border"]
            border_width = 1.4
        elif hovered:
            background, border = palette["hover_bg"], palette["hover_border"]
            border_width = 1.0
        else:
            background, border = palette["card_bg"], palette["card_border"]
            border_width = 1.0

        card_path = QPainterPath()
        card_path.addRoundedRect(card, 14, 14)
        painter.fillPath(card_path, QColor(background))
        painter.setPen(QPen(QColor(border), border_width))
        painter.drawPath(card_path)

        cover = QRectF(card.left() + 9, card.top() + 9, card.width() - 18, 108)
        cover_path = QPainterPath()
        cover_path.addRoundedRect(cover, 10, 10)
        painter.save()
        painter.setClipPath(cover_path)
        start, end = CATEGORY_GRADIENTS.get(item.category, FALLBACK_GRADIENT)
        gradient = QLinearGradient(cover.topLeft(), cover.bottomRight())
        gradient.setColorAt(0.0, QColor(start))
        gradient.setColorAt(1.0, QColor(end))
        painter.fillRect(cover, QBrush(gradient))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 22))
        painter.drawEllipse(QRectF(cover.right() - 68, cover.top() - 12, 96, 96))
        painter.setBrush(QColor(255, 255, 255, 14))
        painter.drawEllipse(QRectF(cover.left() - 32, cover.bottom() - 50, 124, 124))

        icon_drawn = False
        if item.cover_path:
            cover_source = item.cover_path
            thumbnails = self.thumbnails
            if thumbnails is not None:
                try:
                    thumbnail = thumbnails.get_or_create(item.cover_path)
                except Exception:
                    logger.exception("Could not read thumbnail cache for %s", item.cover_path)
                    thumbnail = None
                if thumbnail is not None:
                    cover_source = str(thumbnail)
            cover_pixmap = QPixmap(cover_source)
            if cover_pixmap.isNull() and cover_source != item.cover_path:
                cover_pixmap = QPixmap(item.cover_path)
            if not cover_pixmap.isNull():
                scaled_cover = cover_pixmap.scaled(
                    int(cover.width()),
                    int(cover.height()),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                source = QRectF(
                    max(0.0, (scaled_cover.width() - cover.width()) / 2.0),
                    max(0.0, (scaled_cover.height() - cover.height()) / 2.0),
                    cover.width(),
                    cover.height(),
                )
                painter.drawPixmap(cover, scaled_cover, source)
                icon_drawn = True
        if not icon_drawn and item.icon_path:
            icon_pixmap = QPixmap(item.icon_path)
            if not icon_pixmap.isNull():
                scaled = icon_pixmap.scaled(
                    int(cover.width() - 26),
                    int(cover.height() - 18),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(
                    int(cover.center().x() - scaled.width() / 2),
                    int(cover.center().y() - scaled.height() / 2),
                    scaled,
                )
                icon_drawn = True
        if not icon_drawn:
            cover_font = QFont(option.font)
            cover_font.setPixelSize(22)
            cover_font.setBold(True)
            cover_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
            painter.setFont(cover_font)
            painter.setPen(QColor(255, 255, 255, 232))
            cover_text = self.cover_labels.get(item.category, item.category.upper())
            painter.drawText(
                cover.adjusted(15, 0, -12, 0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                cover_text,
            )
        painter.restore()

        if item.availability != "available":
            painter.save()
            painter.setClipPath(cover_path)
            painter.fillRect(cover, QColor(5, 10, 16, 176))
            status_text = self.status_labels.get(item.availability, item.availability)
            status_font = QFont(option.font)
            status_font.setPixelSize(12)
            status_font.setBold(True)
            painter.setFont(status_font)
            text_width = QFontMetrics(status_font).horizontalAdvance(status_text) + 26
            pill = QRectF(
                cover.center().x() - text_width / 2,
                cover.center().y() - 13,
                text_width,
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
            painter.drawRoundedRect(pill, 13, 13)
            painter.setPen(text_color)
            painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), status_text)
            painter.restore()

        title_font = QFont(option.font)
        title_font.setPixelSize(13)
        title_font.setBold(True)
        painter.setFont(title_font)
        if selected:
            title_color = QColor(palette["title_selected"])
        elif item.availability == "available":
            title_color = QColor(palette["title_available"])
        else:
            title_color = QColor(palette["title_unavailable"])
        painter.setPen(title_color)
        title_rect = QRectF(card.left() + 10, cover.bottom() + 8, card.width() - 20, 20)
        title = QFontMetrics(title_font).elidedText(
            item.effective_title, Qt.TextElideMode.ElideRight, int(title_rect.width())
        )
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            title,
        )

        meta_font = QFont(option.font)
        meta_font.setPixelSize(11)
        painter.setFont(meta_font)
        painter.setPen(QColor(palette["meta_text"]))
        category_label = self.category_labels.get(item.category, item.category)
        kind_label = self.folder_label if item.kind == "folder" else item.kind.upper()
        meta_rect = QRectF(card.left() + 10, title_rect.bottom() + 1, card.width() - 20, 16)
        painter.drawText(
            meta_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            f"{category_label} · {kind_label}",
        )
        painter.restore()
