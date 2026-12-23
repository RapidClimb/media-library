"""Focused tests for the wrapping detail rows introduced by RV-18."""

from __future__ import annotations

from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from media_library.ui.flow_layout import FlowRow


def test_flow_row_wraps_and_reflows_after_hide(qapp) -> None:
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    row = FlowRow(spacing=8)
    layout.addWidget(row)
    layout.addStretch(1)
    buttons: list[QPushButton] = []
    for text in ("Tags...", "Metadata...", "Refetch", "More"):
        button = QPushButton(text, row)
        row.add_widget(button)
        buttons.append(button)
    host.resize(160, 300)
    host.show()
    qapp.processEvents()
    row.refresh()
    qapp.processEvents()

    assert row.minimumSizeHint().width() <= max(b.sizeHint().width() for b in buttons)
    wrapped_height = row.heightForWidth(160)
    assert wrapped_height > max(b.sizeHint().height() for b in buttons)
    assert row.height() == wrapped_height
    for button in buttons:
        assert button.geometry().right() < row.width()
        assert button.geometry().bottom() < row.height()

    buttons[1].hide()
    buttons[2].hide()
    row.refresh()
    qapp.processEvents()
    assert row.heightForWidth(160) < wrapped_height
    assert row.height() == row.heightForWidth(160)
    for button in buttons:
        if not button.isVisible():
            continue
        assert button.geometry().right() < row.width()
        assert button.geometry().bottom() < row.height()

    host.close()
    host.deleteLater()
    qapp.processEvents()
