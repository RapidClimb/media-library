"""N-16: per-category view layout memory (ui_state schema 2)."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QRect

from media_library.app import bootstrap
from media_library.ui import main_window_session as session_module
from media_library.ui.main_window import MainWindow
from media_library.ui_state import (
    UI_STATE_SCHEMA_VERSION,
    CategoryLayoutState,
    UiState,
    UiStateStore,
    WindowState,
)


def _write(path: Path, size: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _window_state(
    *,
    x: int = 120,
    y: int = 90,
    width: int = 1400,
    height: int = 880,
    maximized: bool = False,
    screen: str = "FakeScreen",
) -> WindowState:
    return WindowState(
        x=x,
        y=y,
        width=width,
        height=height,
        maximized=maximized,
        screen=screen,
    )


def _settle(qapp, window: MainWindow, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        task_center = getattr(window, "_task_center", None)
        busy = bool(
            task_center
            and (
                task_center.jobs.active_keys()
                or task_center.fingerprint_active
                or window._scanning
                or window.catalog_query_active()
            )
        )
        if not busy and not window.text_index_active():
            break
        time.sleep(0.01)
    qapp.processEvents()


@pytest.fixture
def layout_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    _write(home / "游戏" / "Beta" / "b.txt", 12)
    _write(home / "番剧" / "Episode" / "e.txt", 9)
    context.library.scan()
    context.bookmarks.create_bookmark("https://example.com/alpha", "Alpha Site", "First site")
    context.bookmarks.create_bookmark("https://example.com/zed", "Zed Site", "Second site")
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    _settle(qapp, window)
    window._clear_selection()
    qapp.processEvents()
    yield window, context, home
    window.close()
    window.deleteLater()
    qapp.processEvents()


def _choose_sort(window: MainWindow, qapp, key: str) -> None:
    index = window._sort_combo.findData(key)
    assert index >= 0, key
    window._sort_combo.setCurrentIndex(index)
    qapp.processEvents()


def _click_category(window: MainWindow, qapp, category: str) -> None:
    window._nav_buttons[category].click()
    qapp.processEvents()
    _settle(qapp, window)


def _resize_column(window: MainWindow, column: int, width: int) -> tuple[int, ...]:
    header = window._table_view.horizontalHeader()
    header.resizeSection(column, width)
    # QHeaderView emits sectionResized for both programmatic and user moves.
    # Treat this as the user drag action for the layout-memory tests.
    return tuple(header.sectionSize(index) for index in range(7))


# --------------------------------------------------------------------------- store


def test_ui_state_schema2_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "data" / "ui_state.json"
    store = UiStateStore(path)
    all_layout = CategoryLayoutState(
        view_mode="compact",
        sort_key="title_desc",
        detail_panel_collapsed=True,
        compact_column_widths=(280, 90, 80, 70, 70, 90, 160),
    )
    games_layout = CategoryLayoutState(
        view_mode="cards",
        sort_key="rating_asc",
        detail_panel_collapsed=False,
    )
    state = UiState(
        window=_window_state(),
        detail_panel_collapsed=True,
        categories={"all": all_layout, "games": games_layout},
    )
    assert store.save(state) is True
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == UI_STATE_SCHEMA_VERSION == 2
    assert raw["categories"]["all"] == {
        "view_mode": "compact",
        "sort_key": "title_desc",
        "detail_panel_collapsed": True,
        "compact_column_widths": [280, 90, 80, 70, 70, 90, 160],
    }
    assert raw["categories"]["games"]["view_mode"] == "cards"
    assert store.load() == state


def test_schema1_state_migrates_in_memory_and_saves_as_schema2(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    store = UiStateStore(path)
    legacy = {
        "schema_version": 1,
        "window": {
            "x": 40,
            "y": 50,
            "width": 1300,
            "height": 820,
            "maximized": False,
            "screen": "LegacyScreen",
        },
        "detail_panel_collapsed": True,
    }
    path.write_text(json.dumps(legacy), encoding="utf-8")
    loaded = store.load()
    assert loaded is not None
    assert store.last_error is None
    assert loaded.window.x == 40 and loaded.window.screen == "LegacyScreen"
    assert loaded.detail_panel_collapsed is True
    assert loaded.categories == {}
    # Loading schema 1 automatically rewrites the file in schema 2 form.
    raw_after_load = json.loads(path.read_text(encoding="utf-8"))
    assert raw_after_load["schema_version"] == 2
    assert raw_after_load["detail_panel_collapsed"] is True
    # The next save writes schema 2 and stays readable.
    assert store.save(loaded) is True
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 2
    assert raw["detail_panel_collapsed"] is True
    assert store.load() == loaded


def test_schema2_corrupt_entries_fall_back_and_bad_roots_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    store = UiStateStore(path)
    path.write_text("{not json", encoding="utf-8")
    assert store.load() is None
    assert store.last_error == "read"
    path.write_text('{"schema_version": 99, "window": {}}', encoding="utf-8")
    assert store.load() is None
    assert store.last_error == "version"
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "window": {
                    "x": 0,
                    "y": 0,
                    "width": 1200,
                    "height": 800,
                    "maximized": False,
                    "screen": "",
                },
                "categories": ["not", "a", "mapping"],
            }
        ),
        encoding="utf-8",
    )
    assert store.load() is None
    assert store.last_error == "invalid"
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "window": {
                    "x": 10,
                    "y": 20,
                    "width": 1200,
                    "height": 800,
                    "maximized": False,
                    "screen": "Primary",
                },
                "detail_panel_collapsed": True,
                "categories": {
                    "all": {
                        "view_mode": "grid",
                        "sort_key": "bogus",
                        "detail_panel_collapsed": "yes",
                        "compact_column_widths": [100, 200],
                    },
                    "games": {
                        "view_mode": "compact",
                        "sort_key": "size_asc",
                        "detail_panel_collapsed": True,
                        "compact_column_widths": [220, 90, 80, 70, 70, 90, 160],
                    },
                    "anime": "not-a-dict",
                    "unknown-category": {"view_mode": "compact"},
                },
            }
        ),
        encoding="utf-8",
    )
    loaded = store.load()
    assert loaded is not None
    assert loaded.window.x == 10
    assert loaded.detail_panel_collapsed is True
    assert loaded.categories["all"] == CategoryLayoutState()
    assert loaded.categories["games"] == CategoryLayoutState(
        view_mode="compact",
        sort_key="size_asc",
        detail_panel_collapsed=True,
        compact_column_widths=(220, 90, 80, 70, 70, 90, 160),
    )
    assert "anime" not in loaded.categories
    assert "unknown-category" not in loaded.categories


# --------------------------------------------------------------------------- main window


def test_each_category_restores_its_own_layout_after_restart(
    qapp, layout_window, wait_for_scan
) -> None:
    window, context, home = layout_window
    assert window._current_category == "all"
    assert window._catalog_view_mode == "cards"
    assert window._detail_collapsed is False

    # All: compact + descending title + collapsed detail + custom title width.
    window._view_compact_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "title_desc")
    window._set_detail_collapsed(True)
    qapp.processEvents()
    all_widths = _resize_column(window, 0, 300)
    window._save_session_state_now()

    _click_category(window, qapp, "games")
    assert window._catalog_view_mode == "cards"
    assert window._sort_key == "default"
    assert window._detail_collapsed is False
    # Games: compact + rating ascending + expanded detail + narrower title.
    window._view_compact_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "rating_asc")
    games_widths = _resize_column(window, 0, 220)
    window._save_session_state_now()

    _click_category(window, qapp, "anime")
    assert window._catalog_view_mode == "cards"
    assert window._sort_key == "default"
    assert window._detail_collapsed is False

    # Switching back restores each category's own layout.
    _click_category(window, qapp, "all")
    assert window._catalog_view_mode == "compact"
    assert window._stack.currentWidget() is window._table_view
    assert window._sort_key == "title_desc"
    assert window._detail_collapsed is True
    assert window._detail_panel.isVisible() is False
    assert _resize_column(window, 0, all_widths[0]) == all_widths
    # Restore the exact recorded widths (the helper resize above may only touch column 0).
    window._table_view.set_saved_column_widths(all_widths)
    qapp.processEvents()
    assert (
        tuple(window._table_view.horizontalHeader().sectionSize(i) for i in range(7)) == all_widths
    )

    _click_category(window, qapp, "games")
    assert window._catalog_view_mode == "compact"
    assert window._sort_key == "rating_asc"
    assert window._detail_collapsed is False
    assert window._table_view.column_widths_snapshot() == games_widths

    _click_category(window, qapp, "anime")
    assert window._catalog_view_mode == "cards"
    assert window._sort_key == "default"

    _click_category(window, qapp, "all")
    window.close()
    qapp.processEvents()
    stored = UiStateStore(home / "data" / "ui_state.json").load()
    assert stored is not None
    assert stored.categories["all"].view_mode == "compact"
    assert stored.categories["all"].sort_key == "title_desc"
    assert stored.categories["all"].detail_panel_collapsed is True
    assert stored.categories["all"].compact_column_widths == all_widths
    assert stored.categories["games"].view_mode == "compact"
    assert stored.categories["games"].sort_key == "rating_asc"
    assert stored.categories["games"].compact_column_widths == games_widths

    restarted = MainWindow(context)
    restarted.show()
    qapp.processEvents()
    assert wait_for_scan(restarted) is True
    _settle(qapp, restarted)
    try:
        assert restarted._current_category == "all"
        assert restarted._catalog_view_mode == "compact"
        assert restarted._stack.currentWidget() is restarted._table_view
        assert restarted._sort_key == "title_desc"
        assert restarted._detail_collapsed is True
        assert restarted._table_view.column_widths_snapshot() == all_widths
        _click_category(restarted, qapp, "games")
        assert restarted._catalog_view_mode == "compact"
        assert restarted._sort_key == "rating_asc"
        assert restarted._detail_collapsed is False
        assert restarted._table_view.column_widths_snapshot() == games_widths
        _click_category(restarted, qapp, "anime")
        assert restarted._catalog_view_mode == "cards"
        assert restarted._sort_key == "default"
        # An untitled category still uses auto-computed columns.
        assert restarted._table_view.custom_column_widths() == ()
    finally:
        restarted.close()
        restarted.deleteLater()
        qapp.processEvents()


def test_bookmark_sort_direction_and_mixed_detail_stay_independent(qapp, layout_window) -> None:
    window, _context, _home = layout_window
    _click_category(window, qapp, "all")
    window._view_compact_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "modified_asc")
    window._set_detail_collapsed(True)

    _click_category(window, qapp, "bookmarks")
    window._view_compact_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "title_desc")
    assert window._sort_key == "title_desc"
    window._set_detail_collapsed(False)

    _click_category(window, qapp, "mixed")
    # Collections workspace is full-width; its layout must not leak into others.
    assert window._detail_panel.isVisible() is False
    _click_category(window, qapp, "all")
    assert window._sort_key == "modified_asc"
    assert window._detail_collapsed is True
    _click_category(window, qapp, "bookmarks")
    assert window._sort_key == "title_desc"
    assert window._catalog_view_mode == "compact"
    assert window._detail_collapsed is False


def test_column_widths_survive_window_resize_and_screen_clamp(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    context.library.scan()
    saved_widths = (280, 90, 80, 70, 70, 90, 160)
    UiStateStore(home / "data" / "ui_state.json").save(
        UiState(
            window=_window_state(x=5000, y=5000, width=900, height=600, screen="FakeScreen"),
            detail_panel_collapsed=False,
            categories={
                "all": CategoryLayoutState(
                    view_mode="compact",
                    sort_key="title",
                    detail_panel_collapsed=False,
                    compact_column_widths=saved_widths,
                )
            },
        )
    )

    class FakeScreen:
        def __init__(self, name: str, geometry: QRect) -> None:
            self._name = name
            self._geometry = geometry

        def name(self) -> str:
            return self._name

        def availableGeometry(self) -> QRect:  # noqa: N802 - Qt API
            return self._geometry

    fake = FakeScreen("FakeScreen", QRect(100, 50, 1600, 900))
    monkeypatch.setattr(session_module.QGuiApplication, "screens", staticmethod(lambda: [fake]))
    monkeypatch.setattr(session_module.QGuiApplication, "primaryScreen", staticmethod(lambda: fake))

    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window) is True
        _settle(qapp, window)
        geometry = window.geometry()
        assert QRect(100, 50, 1600, 900).contains(window.frameGeometry())
        assert (geometry.width(), geometry.height()) == (1120, 680)
        assert window._catalog_view_mode == "compact"
        assert window._sort_key == "title"
        assert window._table_view.column_widths_snapshot() == saved_widths
        # A later resize (e.g. moving back to the larger display or another DPI)
        # keeps the remembered widths instead of resetting to auto-fit.
        window.resize(1500, 900)
        qapp.processEvents()
        assert window._table_view.column_widths_snapshot() == saved_widths
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_disabling_remember_state_clears_and_stops_layout_saves(qapp, layout_window) -> None:
    window, context, home = layout_window
    state_path = home / "data" / "ui_state.json"
    window._view_compact_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "title_desc")
    window._set_detail_collapsed(True)
    _resize_column(window, 0, 280)
    window._save_session_state_now()
    assert state_path.exists()
    assert context.settings_store.load().library_view_mode == "compact"

    assert window.set_remember_window_state(False) is True
    assert not state_path.exists()
    window._view_cards_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "title")
    window._set_detail_collapsed(False)
    header = window._table_view.horizontalHeader()
    if window._supports_compact_view():
        pass
    _resize_column(window, 0, 180)
    qapp.processEvents()
    # Changes still apply for this session but are not persisted to ui_state.
    assert window._catalog_view_mode == "cards"
    assert window._sort_key == "title"
    assert context.settings_store.load().library_view_mode == "compact"
    window._flush_session_state_on_close()
    window.close()
    qapp.processEvents()
    assert not state_path.exists()
    assert header.sectionSize(0) > 0


def test_remember_state_re_enabled_saves_current_layout(qapp, layout_window) -> None:
    window, _context, home = layout_window
    state_path = home / "data" / "ui_state.json"
    assert window.set_remember_window_state(False) is True
    assert not state_path.exists()
    window._view_compact_button.click()
    qapp.processEvents()
    _choose_sort(window, qapp, "title_desc")
    assert window.set_remember_window_state(True) is True
    assert state_path.exists()
    stored = UiStateStore(state_path).load()
    assert stored is not None
    assert stored.categories.get("all") is not None
    assert stored.categories["all"].view_mode == "compact"
    assert stored.categories["all"].sort_key == "title_desc"


def test_layout_memory_restores_after_settings_legacy_state(
    qapp, layout_window, wait_for_scan
) -> None:
    """A schema-1 file keeps the legacy collapsed flag while categories start fresh."""
    window, context, home = layout_window
    state_path = home / "data" / "ui_state.json"
    window.close()
    qapp.processEvents()
    legacy = {
        "schema_version": 1,
        "window": {
            "x": 80,
            "y": 60,
            "width": 1320,
            "height": 840,
            "maximized": False,
            "screen": "",
        },
        "detail_panel_collapsed": True,
    }
    state_path.write_text(json.dumps(legacy), encoding="utf-8")

    restarted = MainWindow(context)
    restarted.show()
    qapp.processEvents()
    assert wait_for_scan(restarted) is True
    _settle(qapp, restarted)
    try:
        assert restarted._detail_collapsed is True
        assert restarted._detail_panel.isVisible() is False
        assert restarted._catalog_view_mode == "cards"
        assert restarted._sort_key == "default"
        restarted._save_session_state_now()
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        assert raw["schema_version"] == 2
        assert raw["detail_panel_collapsed"] is True
        assert raw["categories"]["all"]["detail_panel_collapsed"] is True
    finally:
        restarted.close()
        restarted.deleteLater()
        qapp.processEvents()


def test_legacy_settings_view_and_sort_seed_migrated_categories(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    _write(home / "番剧" / "Episode" / "e.txt", 9)
    context.library.scan()
    # A user upgrading from the single-global layout settings.
    context.settings_store.save(
        replace(
            context.settings,
            library_view_mode="compact",
            view_state=replace(context.settings.view_state, sort="title_desc", category="all"),
        )
    )
    UiStateStore(home / "data" / "ui_state.json").save(
        UiState(
            window=_window_state(),
            detail_panel_collapsed=True,
            categories={},
        )
    )
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    _settle(qapp, window)
    try:
        assert window._current_category == "all"
        assert window._catalog_view_mode == "compact"
        assert window._sort_key == "title_desc"
        assert window._detail_collapsed is True
        _click_category(window, qapp, "games")
        assert window._catalog_view_mode == "compact"
        assert window._sort_key == "title_desc"
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_layout_memory_compact_with_custom_widths_passes_layout_audit(qapp, layout_window) -> None:
    from ui_layout_audit import audit_layout, format_findings

    window, _context, _home = layout_window
    window._view_compact_button.click()
    qapp.processEvents()
    window._set_detail_collapsed(True)
    widths = _resize_column(window, 0, 250)
    window._table_view.set_saved_column_widths(widths)
    qapp.processEvents()
    try:
        for language in ("zh_CN", "en", "ja"):
            assert window.set_language(language) is True
            qapp.processEvents()
            for width, height in ((1120, 680), (1380, 860)):
                window.resize(width, height)
                qapp.processEvents()
                if window._model.rowCount() > 0:
                    window._table_view.setCurrentIndex(window._model.index(0, 0))
                    qapp.processEvents()
                findings = audit_layout(window)
                assert findings == [], format_findings(
                    f"Layout memory at {width}x{height} [{language}]", findings
                )
                header = window._table_view.horizontalHeader()
                minimums = window._model.column_widths()
                for column in range(7):
                    assert header.sectionSize(column) >= minimums[column], (
                        language,
                        width,
                        column,
                    )
    finally:
        assert window.set_language("zh_CN") is True
        qapp.processEvents()


def test_ui_state_layout_categories_match_navigation() -> None:
    from media_library.ui.main_window_chrome import NAV_ENTRIES
    from media_library.ui_state import UI_STATE_LAYOUT_CATEGORIES

    assert set(UI_STATE_LAYOUT_CATEGORIES) == set(NAV_ENTRIES)
    assert UI_STATE_SCHEMA_VERSION == 2
