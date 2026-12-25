"""Stage 4 batch 3 (work package C): compact list view and header sorting."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt

from media_library.app import bootstrap
from media_library.library import LibraryItem
from media_library.ui.library_view import (
    TABLE_COLUMNS,
    LibraryListModel,
    next_table_sort_key,
    table_sort_indicator,
)
from media_library.ui.main_window import MainWindow


def _write(path: Path, size: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _item(
    item_id: int,
    title: str,
    *,
    category: str = "games",
    availability: str = "available",
    rating: int = 0,
    favorite: bool = False,
    size_bytes: int | None = 1024,
    modified_ns: int | None = 1_767_225_600_000_000_000,
) -> LibraryItem:
    return LibraryItem(
        id=item_id,
        root_id=1,
        category=category,
        relative_path=title,
        name=title,
        title=title,
        kind="folder",
        size_bytes=size_bytes,
        modified_ns=modified_ns,
        indexed_at="2026-12-18T00:00:00+00:00",
        is_missing=availability == "missing",
        availability=availability,
        root_path="C:/Library",
        full_path=f"C:/Library/{title}",
        is_favorite=favorite,
        rating=rating,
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


def _select(window: MainWindow, row: int, *, additive: bool = False) -> None:
    view = window._active_catalog_view()
    flags = QItemSelectionModel.SelectionFlag.Select
    if view is window._table_view:
        flags |= QItemSelectionModel.SelectionFlag.Rows
    index = window._model.index(row, 0)
    if not additive:
        view.setCurrentIndex(index)
    view.selectionModel().select(index, flags)


def _row_for_name(window: MainWindow, name: str) -> int:
    return next(index for index, item in enumerate(window._model.items()) if item.name == name)


@pytest.fixture
def compact_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", 8)
    _write(home / "游戏" / "Beta" / "b.txt", 12)
    _write(home / "视频" / "Clip.mp4", 16)
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    context.library.set_rating(items["Clip.mp4"].id, 5)
    context.library.set_rating(items["Beta"].id, 1)
    context.library.set_favorite(items["Beta"].id, True)
    context.bookmarks.create_bookmark("https://example.com/alpha", "Alpha Site", "First site")
    context.bookmarks.create_bookmark("https://example.com/zed", "Zed Site", "Second site")
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    _settle(qapp, window)
    window._clear_selection()
    qapp.processEvents()
    yield window, context
    window.close()
    window.deleteLater()
    qapp.processEvents()


# --------------------------------------------------------------------------- model


def test_compact_table_model_exposes_seven_localized_columns_without_queries(qapp) -> None:
    model = LibraryListModel()
    assert model.columnCount() == 7
    assert TABLE_COLUMNS == (
        "title",
        "category",
        "status",
        "rating",
        "favorite",
        "size",
        "modified",
    )
    model.set_texts(
        headers=("标题", "分类", "状态", "评分", "收藏", "大小", "修改时间"),
        category_labels={"games": "游戏"},
        status_labels={"available": "可用", "offline": "离线", "missing": "文件缺失"},
        favorite_accessible_yes="已收藏",
        favorite_accessible_no="未收藏",
        unrated_accessible="未评分",
        sort_tooltip="点击切换升序或降序",
    )
    model.set_items(
        [
            _item(
                1,
                "Alpha",
                rating=4,
                favorite=True,
                size_bytes=2048,
                modified_ns=1_767_225_600_000_000_000,
            ),
            _item(2, "Beta", availability="missing", size_bytes=None, modified_ns=None),
        ]
    )
    assert model.rowCount() == 2
    headers = [model.headerData(column, Qt.Orientation.Horizontal) for column in range(7)]
    assert headers == ["标题", "分类", "状态", "评分", "收藏", "大小", "修改时间"]
    assert model.data(model.index(0, 0)) == "Alpha"  # card grid reads column 0 title
    assert model.data(model.index(0, 1)) == "游戏"
    assert model.data(model.index(0, 2)) == "可用"
    assert model.data(model.index(0, 3)) == "4/5"
    assert model.data(model.index(0, 4)) == "★"
    assert model.data(model.index(0, 5)) == "2.0 KB"
    assert model.data(model.index(0, 6)).count(".") == 2
    assert model.data(model.index(1, 2)) == "文件缺失"
    assert model.data(model.index(1, 3)) == "—"
    assert model.data(model.index(1, 4)) == "—"
    assert model.data(model.index(1, 5)) == "—"
    assert model.data(model.index(1, 6)) == "—"
    # Accessible text spells out symbols and unrated cells.
    assert model.data(model.index(0, 4), Qt.ItemDataRole.AccessibleTextRole) == "已收藏"
    assert model.data(model.index(1, 4), Qt.ItemDataRole.AccessibleTextRole) == "未收藏"
    assert model.data(model.index(1, 3), Qt.ItemDataRole.AccessibleTextRole) == "未评分"
    widths = model.column_widths()
    assert len(widths) == 7 and all(width > 0 for width in widths)
    model.replace_item(1, _item(2, "Beta", rating=2))
    assert model.data(model.index(1, 3)) == "2/5"


def test_table_header_sort_mapping_toggles_ascending_and_descending() -> None:
    # Inactive columns start in their natural direction, repeated clicks flip.
    assert next_table_sort_key("default", 0) == "title"
    assert next_table_sort_key("title", 0) == "title_desc"
    assert next_table_sort_key("title_desc", 0) == "title"
    assert next_table_sort_key("title_desc", 3) == "rating_desc"
    assert next_table_sort_key("rating_desc", 3) == "rating_asc"
    assert next_table_sort_key("rating_asc", 4) == "favorite_first"
    assert next_table_sort_key("favorite_first", 4) == "favorite_last"
    assert next_table_sort_key("default", 5) == "size"
    assert next_table_sort_key("size", 5) == "size_asc"
    assert next_table_sort_key("default", 6) == "modified"
    assert next_table_sort_key("modified", 6) == "modified_asc"
    assert next_table_sort_key("default", 1) == "category_desc"
    assert next_table_sort_key("category_desc", 1) == "default"
    assert next_table_sort_key("default", 2) == "status_asc"
    assert next_table_sort_key("status_asc", 2) == "status_desc"
    assert table_sort_indicator("default") == (1, True)
    assert table_sort_indicator("rating_desc") == (3, False)
    assert table_sort_indicator("recent") is None


# --------------------------------------------------------------------------- UI switching


def test_cards_and_compact_list_preserve_filter_selection_and_detail(qapp, compact_window) -> None:
    window, context = compact_window
    assert window._catalog_view_mode == "cards"
    assert window._stack.currentWidget() is window._list_view
    assert window._view_cards_button.isHidden() is False
    assert window._view_compact_button.isHidden() is False
    assert window._view_cards_button.isChecked() is True

    # Clearing multi-selection keeps the current detail but switching views
    # must not invent a selected row.
    window._clear_selection()
    qapp.processEvents()
    assert window._selected_items() == []
    window._view_compact_button.click()
    qapp.processEvents()
    assert window._selected_items() == []
    assert window._selection_bar.isHidden() is True
    assert window._current_item is not None
    current_id = window._current_item.id
    window._view_cards_button.click()
    qapp.processEvents()
    assert window._selected_items() == []
    assert window._current_item is not None and window._current_item.id == current_id

    # Filter with an in-view query and select two rows with Beta current.
    window._search_input.setText("a")
    qapp.processEvents()
    assert [item.name for item in window._model.items()] == ["Alpha", "Beta"]
    _select(window, _row_for_name(window, "Beta"))
    _select(window, _row_for_name(window, "Alpha"), additive=True)
    qapp.processEvents()
    alpha_id = next(item.id for item in window._model.items() if item.name == "Alpha")
    beta_id = next(item.id for item in window._model.items() if item.name == "Beta")
    assert {item.id for item in window._selected_items()} == {alpha_id, beta_id}
    assert window._current_item is not None and window._current_item.id == beta_id
    assert window._detail_stack.currentIndex() == 1

    window._view_compact_button.click()
    qapp.processEvents()
    assert window._catalog_view_mode == "compact"
    assert window._settings_ctl.store.load().library_view_mode == "compact"
    assert window._stack.currentWidget() is window._table_view
    assert window._view_compact_button.isChecked() is True
    assert window._search_input.text() == "a"
    assert [item.name for item in window._model.items()] == ["Alpha", "Beta"]
    assert {item.id for item in window._selected_items()} == {alpha_id, beta_id}
    assert window._current_item is not None and window._current_item.id == beta_id
    assert window._detail_stack.currentIndex() == 1
    assert window._selection_bar.isHidden() is False
    assert window._selection_bar.count_label.text() == context.translator.tr(
        "selection.count", count=2
    )
    # Table header reflects the sort and cells are readable through the model.
    assert window._table_view.model().columnCount() == 7
    header = window._table_view.horizontalHeader()
    assert all(header.sectionSize(column) > 0 for column in range(7))
    assert header.sort_indicator() == (1, True)  # default catalog order = category asc

    window._view_cards_button.click()
    qapp.processEvents()
    assert window._catalog_view_mode == "cards"
    assert window._settings_ctl.store.load().library_view_mode == "cards"
    assert window._stack.currentWidget() is window._list_view
    assert window._search_input.text() == "a"
    assert [item.name for item in window._model.items()] == ["Alpha", "Beta"]
    assert {item.id for item in window._selected_items()} == {alpha_id, beta_id}
    assert window._current_item is not None and window._current_item.id == beta_id
    assert window._detail_stack.currentIndex() == 1


def test_compact_header_sort_matches_sort_menu_and_service(qapp, compact_window) -> None:
    window, context = compact_window
    window._view_compact_button.click()
    window._search_input.setText("")
    qapp.processEvents()
    assert window._stack.currentWidget() is window._table_view

    window._table_view.horizontalHeader().sectionClicked.emit(0)
    qapp.processEvents()
    assert window._sort_key == "title"
    assert window._sort_combo.currentData() == "title"
    assert window._table_view.horizontalHeader().sort_indicator() == (0, True)
    expected = [item.id for item in context.library.list_items(None, sort="title")]
    assert [item.id for item in window._model.items()] == expected

    window._table_view.horizontalHeader().sectionClicked.emit(0)
    qapp.processEvents()
    assert window._sort_key == "title_desc"
    assert window._sort_combo.currentData() == "title_desc"
    assert window._table_view.horizontalHeader().sort_indicator() == (0, False)
    expected = [item.id for item in context.library.list_items(None, sort="title_desc")]
    assert [item.id for item in window._model.items()] == expected
    assert context.settings_store.load().view_state.sort == "title_desc"

    window._table_view.horizontalHeader().sectionClicked.emit(3)
    qapp.processEvents()
    assert window._sort_key == "rating_desc"
    assert window._sort_combo.currentData() == "rating_desc"
    assert window._table_view.horizontalHeader().sort_indicator() == (3, False)
    expected = [item.id for item in context.library.list_items(None, sort="rating_desc")]
    assert [item.id for item in window._model.items()] == expected

    window._table_view.horizontalHeader().sectionClicked.emit(3)
    qapp.processEvents()
    assert window._sort_key == "rating_asc"
    expected = [item.id for item in context.library.list_items(None, sort="rating_asc")]
    assert [item.id for item in window._model.items()] == expected

    for column, first_key, second_key in (
        (1, "default", "category_desc"),
        (2, "status_asc", "status_desc"),
        (4, "favorite_first", "favorite_last"),
        (5, "size", "size_asc"),
        (6, "modified", "modified_asc"),
    ):
        window._table_view.horizontalHeader().sectionClicked.emit(column)
        qapp.processEvents()
        assert window._sort_key == first_key, column
        assert window._sort_combo.currentData() == first_key
        expected = [item.id for item in context.library.list_items(None, sort=first_key)]
        assert [item.id for item in window._model.items()] == expected
        window._table_view.horizontalHeader().sectionClicked.emit(column)
        qapp.processEvents()
        assert window._sort_key == second_key, column
        assert window._sort_combo.currentData() == second_key
        expected = [item.id for item in context.library.list_items(None, sort=second_key)]
        assert [item.id for item in window._model.items()] == expected

    # Choosing the same order from the sort menu updates the table indicator.
    index = window._sort_combo.findData("title_desc")
    assert index >= 0
    window._sort_combo.setCurrentIndex(index)
    qapp.processEvents()
    assert window._sort_key == "title_desc"
    assert window._table_view.horizontalHeader().sort_indicator() == (0, False)
    expected = [item.id for item in context.library.list_items(None, sort="title_desc")]
    assert [item.id for item in window._model.items()] == expected


def test_bookmark_compact_view_and_unsupported_pages(qapp, compact_window) -> None:
    window, context = compact_window
    window._view_compact_button.click()
    qapp.processEvents()
    assert window._stack.currentWidget() is window._table_view

    window._nav_buttons["bookmarks"].click()
    qapp.processEvents()
    assert window._current_category == "bookmarks"
    # N-16: each category starts with its own layout (cards until changed).
    assert window._stack.currentWidget() is window._list_view
    assert window._catalog_view_mode == "cards"
    window._view_compact_button.click()
    qapp.processEvents()
    assert window._stack.currentWidget() is window._table_view
    assert window._view_compact_button.isChecked() is True
    assert window._sort_combo.findData("size") == -1
    assert window._sort_combo.findData("title_desc") >= 0
    assert window._sort_combo.findData("favorite_last") >= 0
    assert window._sort_combo.findData("modified_asc") >= 0
    assert window._model.rowCount() == 2

    window._table_view.horizontalHeader().sectionClicked.emit(0)
    qapp.processEvents()
    assert window._sort_key == "title"
    expected = [-bookmark.id for bookmark in context.bookmarks.list_bookmarks(sort="title")]
    assert [item.id for item in window._model.items()] == expected
    window._table_view.horizontalHeader().sectionClicked.emit(0)
    qapp.processEvents()
    assert window._sort_key == "title_desc"
    expected = [-bookmark.id for bookmark in context.bookmarks.list_bookmarks(sort="title_desc")]
    assert [item.id for item in window._model.items()] == expected
    # Columns with no bookmark sort semantics ignore clicks.
    window._table_view.horizontalHeader().sectionClicked.emit(5)
    qapp.processEvents()
    assert window._sort_key == "title_desc"

    # The images and mixed-collection pages keep their dedicated card pages.
    window._nav_buttons["images"].click()
    qapp.processEvents()
    assert window._current_category == "images"
    assert window._supports_compact_view() is False
    assert window._view_compact_button.isHidden() is True
    assert window._stack.currentWidget() is window._image_page
    assert window._catalog_view_mode == "cards"  # images has its own layout entry

    window._nav_buttons["mixed"].click()
    _settle(qapp, window)
    assert window._current_category == "mixed"
    assert window._view_compact_button.isHidden() is True
    assert window._stack.currentWidget() is window._collections_workspace

    window._nav_buttons["all"].click()
    _settle(qapp, window)
    assert window._catalog_view_mode == "compact"
    assert window._stack.currentWidget() is window._table_view
    assert window._view_compact_button.isHidden() is False
    assert window._view_compact_button.isChecked() is True


def test_compact_view_mode_restores_after_restart(qapp, compact_window, wait_for_scan) -> None:
    window, context = compact_window
    window._view_compact_button.click()
    qapp.processEvents()
    assert context.settings_store.load().library_view_mode == "compact"
    window.close()
    window.deleteLater()
    qapp.processEvents()

    restarted = MainWindow(context)
    restarted.show()
    qapp.processEvents()
    assert wait_for_scan(restarted) is True
    _settle(qapp, restarted)
    try:
        assert restarted._catalog_view_mode == "compact"
        assert restarted._view_compact_button.isChecked() is True
        assert restarted._stack.currentWidget() is restarted._table_view
        assert restarted._model.rowCount() == 3
    finally:
        restarted.close()
        restarted.deleteLater()
        qapp.processEvents()


def test_compact_layout_audit_across_languages_and_minimum_size(qapp, compact_window) -> None:
    from ui_layout_audit import audit_layout, format_findings

    window, _context = compact_window
    window._view_compact_button.click()
    qapp.processEvents()
    try:
        for language in ("zh_CN", "en", "ja"):
            assert window.set_language(language) is True
            qapp.processEvents()
            for width, height in ((1120, 680), (1280, 800), (1600, 900)):
                window.resize(width, height)
                qapp.processEvents()
                if window._model.rowCount() > 0:
                    window._table_view.setCurrentIndex(window._model.index(0, 0))
                    qapp.processEvents()
                findings = audit_layout(window)
                assert findings == [], format_findings(
                    f"Compact view at {width}x{height} [{language}]", findings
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


def test_compact_large_catalog_uses_async_paged_query(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    import media_library.ui.main_window_catalog as catalog_module

    home = tmp_path / "home"
    for index in range(8):
        _write(home / "视频" / f"作品 {index:02d}.mp4", 8)
    monkeypatch.setattr(catalog_module, "CATALOG_ASYNC_THRESHOLD", 2)
    monkeypatch.setattr(catalog_module, "CATALOG_PAGE_SIZE", 3)
    monkeypatch.setattr(catalog_module, "CATALOG_SEARCH_DEBOUNCE_MS", 10)
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window) is True
        _settle(qapp, window)
        window._view_compact_button.click()
        qapp.processEvents()
        assert window._stack.currentWidget() is window._table_view

        window._search_input.setText("作品 0")
        qapp.processEvents()
        _settle(qapp, window)
        assert window.catalog_query_active() is False
        assert window._catalog_result_total == 8
        assert window._model.rowCount() == 3  # first page only, never all 8 at once
        assert window.last_catalog_query_ms is not None

        # Loading more follows the active compact table's scroll position.
        window._maybe_load_more_catalog(window._table_view.verticalScrollBar().maximum())
        _settle(qapp, window)
        assert window._model.rowCount() == 6
        window._maybe_load_more_catalog(window._table_view.verticalScrollBar().maximum())
        _settle(qapp, window)
        assert window._model.rowCount() == 8
        assert window._catalog_loaded_total == 8
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
