"""The header readout band must not move when category titles change width."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_chrome import HEADER_TITLE_WIDTH, NAV_ENTRIES
from media_library.ui.paint_kit import text_width


@pytest.fixture
def window(qapp, tmp_path: Path, wait_for_scan):
    context = bootstrap(tmp_path / "home", console_log=False)
    win = MainWindow(context)
    win.resize(1120, 800)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win, 10.0) is True
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _assert_stable_across_categories(qapp, window: MainWindow, expected) -> None:
    title_column = window._title_column
    for category in NAV_ENTRIES:
        window._on_category_clicked(category)
        qapp.processEvents()
        assert window._telemetry_bar.geometry() == expected, category
        assert title_column.geometry().width() == HEADER_TITLE_WIDTH
        title = window._page_title.text()
        assert title
        # Every localized category title fits inside the reserved column.
        assert text_width(title, window._page_title.font()) <= HEADER_TITLE_WIDTH


def test_telemetry_band_geometry_is_identical_for_every_category(qapp, window) -> None:
    qapp.processEvents()
    initial = window._telemetry_bar.geometry()
    assert window._title_column.width() == HEADER_TITLE_WIDTH
    _assert_stable_across_categories(qapp, window, initial)

    window.set_language("en")
    qapp.processEvents()
    _assert_stable_across_categories(qapp, window, initial)


def test_toolbar_width_and_readout_stay_stable_at_minimum_height(qapp, window) -> None:
    window.resize(1120, 680)
    qapp.processEvents()
    expected = window._telemetry_bar.geometry()
    if window._telemetry_bar.isHidden():
        # An empty library hides the telemetry band; the title column and
        # toolbar width still need to stay fixed across categories.
        assert window._library_is_empty()
    else:
        assert expected.width() > 300
    for category in ("games", "bookmarks", "mixed", "all"):
        window._on_category_clicked(category)
        qapp.processEvents()
        assert window._telemetry_bar.geometry() == expected
        assert window._search_input.width() >= 420
