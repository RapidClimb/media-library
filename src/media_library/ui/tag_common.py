"""Small shared helpers for tag dialogs and widgets."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

from ..i18n import Translator
from ..tagging import (
    TAG_COLOR_CHOICES,
    TAG_KINDS,
    TAG_NAME_MAX_LENGTH,
    Tag,
    TagError,
)


def make_color_icon(color: str, size: int = 12) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(1, 1, size - 2, size - 2)
    finally:
        painter.end()
    return QIcon(pixmap)


def color_display_name(translator: Translator, color: str) -> str:
    for name, value in TAG_COLOR_CHOICES:
        if value.casefold() == color.casefold():
            return translator.tr(f"tag.color.{name}")
    return color.upper()


def tag_error_text(translator: Translator, exc: Exception) -> str:
    if isinstance(exc, TagError) and exc.code:
        return translator.tr(exc.code, max=TAG_NAME_MAX_LENGTH)
    return translator.tr("tag.error.generic", detail=str(exc))


def group_tags_by_kind(tags: Iterable[Tag]) -> list[tuple[str, list[Tag]]]:
    grouped: dict[str, list[Tag]] = {kind: [] for kind in TAG_KINDS}
    for tag in tags:
        if tag.kind in grouped:
            grouped[tag.kind].append(tag)
    return [(kind, grouped[kind]) for kind in TAG_KINDS if grouped[kind]]
