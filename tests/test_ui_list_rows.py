"""List-row typography keeps a clear primary and secondary hierarchy."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem

from media_library.ui.endfield import token_color
from media_library.ui.endfield_style import EndfieldStyle
from media_library.ui.list_rows import (
    PRIMARY_SIZE,
    SECONDARY_SIZE,
    RowWidgetDelegate,
    apply_two_line_row,
    split_row_text,
)


def test_split_row_text_keeps_first_line_primary() -> None:
    assert split_row_text("夜航船\n已读 42% / 2026-12-20") == (
        "夜航船",
        "已读 42% / 2026-12-20",
    )
    assert split_row_text("单行标题") == ("单行标题", "")


def test_two_line_row_primary_is_bold_ink_and_secondary_is_muted(qapp) -> None:
    widget = QListWidget()
    item = QListWidgetItem("夜航船\n已读 42%")
    widget.addItem(item)
    row = apply_two_line_row(widget, item)
    primary = row.layout().itemAt(0).widget()
    secondary = row.layout().itemAt(1).widget()
    assert primary.font().pixelSize() == PRIMARY_SIZE[0]
    assert primary.font().weight() == PRIMARY_SIZE[1]
    assert primary.property("endfieldTone") == "ink"
    assert secondary.font().pixelSize() == SECONDARY_SIZE[0]
    assert secondary.font().weight() == SECONDARY_SIZE[1]
    assert secondary.property("endfieldTone") == "muted"
    assert row.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert item.text() == "夜航船\n已读 42%"
    assert item.sizeHint().height() == row.minimumHeight()
    assert isinstance(widget.itemDelegate(), RowWidgetDelegate)
    widget.close()


def test_selected_row_keeps_ink_labels_on_chip_with_a_trace_bar(qapp) -> None:
    # RV-7 + RV-13: a selected row is a chip surface (#E7E3D8 light / #302D28
    # dark) with a 4 px left trace bar, so the row widget's labels keep ink /
    # muted instead of flipping to white-on-yellow (1.15:1 in dark mode).
    list_widget = QListWidget()
    list_widget.resize(320, 160)
    item = QListWidgetItem("夜航船\n已读 42%")
    list_widget.addItem(item)
    row = apply_two_line_row(list_widget, item)
    primary = row.layout().itemAt(0).widget()
    secondary = row.layout().itemAt(1).widget()
    assert primary.property("endfieldTone") == "ink"
    assert secondary.property("endfieldTone") == "muted"

    style = EndfieldStyle()
    list_widget.setStyle(style)
    delegate = list_widget.itemDelegate()
    image = QImage(320, 60, QImage.Format.Format_ARGB32)
    index = list_widget.model().index(0, 0)

    def paint(selected: bool) -> None:
        image.fill(QColor(0, 0, 0, 0))
        painter = QPainter(image)
        option = QStyleOptionViewItem()
        option.state = QStyle.StateFlag.State_Enabled | (
            QStyle.StateFlag.State_Selected if selected else QStyle.StateFlag.State_None
        )
        option.rect = list_widget.visualItemRect(item)
        try:
            delegate.paint(painter, option, index)
        finally:
            painter.end()

    paint(selected=False)
    assert row._selected is False
    assert primary.property("endfieldTone") == "ink"
    assert secondary.property("endfieldTone") == "muted"

    paint(selected=True)
    assert row._selected is True
    assert primary.property("endfieldTone") == "ink"
    assert secondary.property("endfieldTone") == "muted"
    for label in (primary, secondary):
        assert label.palette().color(QPalette.ColorRole.WindowText).name().upper() != "#FFFFFF"
    chip, trace, signal = (
        token_color("chip", "default"),
        token_color("trace", "default"),
        token_color("signal", "default"),
    )
    assert image.pixelColor(1, 10) == QColor(trace)
    assert image.pixelColor(3, 10) == QColor(trace)
    assert image.pixelColor(4, 10) == QColor(chip)
    assert image.pixelColor(8, 10) == QColor(chip)
    assert image.pixelColor(200, 10) == QColor(chip)
    assert _count(image, signal) == 0

    paint(selected=False)
    assert row._selected is False
    assert primary.property("endfieldTone") == "ink"
    assert secondary.property("endfieldTone") == "muted"
    list_widget.close()


def _count(image: QImage, color: str) -> int:
    target = QColor(color).rgb()
    return sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixel(x, y) == target
    )
