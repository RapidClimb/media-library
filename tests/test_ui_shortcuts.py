"""Keyboard shortcuts for the main library window."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QKeySequence

from media_library.app import bootstrap
from media_library.ui.main_window import MainWindow


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    context = bootstrap(tmp_path / "home", console_log=False)
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win, 10.0) is True
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _shortcut(window: MainWindow, sequence: str):
    expected = QKeySequence(sequence)
    shortcut = next((item for item in window._shortcuts if item.key() == expected), None)
    assert shortcut is not None, f"missing shortcut {sequence}"
    return shortcut


def test_main_window_registers_search_scan_and_category_shortcuts(qapp, window: MainWindow) -> None:
    assert len(window._shortcuts) == 14
    for sequence in (
        "Ctrl+F",
        "F5",
        "Ctrl+,",
        "Ctrl+K",
        "F1",
        "Ctrl+1",
        "Ctrl+2",
        "Ctrl+8",
        "Ctrl+9",
    ):
        _shortcut(window, sequence)


def test_shortcuts_navigate_categories_and_select_search_text(qapp, window: MainWindow) -> None:
    _shortcut(window, "Ctrl+2").activated.emit()
    qapp.processEvents()
    assert window.current_category == "games"
    assert window._nav_buttons["games"].isChecked() is True

    _shortcut(window, "Ctrl+1").activated.emit()
    qapp.processEvents()
    assert window.current_category == "all"
    assert window._nav_buttons["all"].isChecked() is True

    _shortcut(window, "Ctrl+9").activated.emit()
    qapp.processEvents()
    assert window.current_category == "inbox"

    window._search_input.setText("archive")
    window._search_input.deselect()
    _shortcut(window, "Ctrl+F").activated.emit()
    qapp.processEvents()
    assert window._search_input.selectedText() == "archive"
