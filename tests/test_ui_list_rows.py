"""List-row typography keeps a clear primary and secondary hierarchy."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QListWidgetItem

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
