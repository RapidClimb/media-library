from __future__ import annotations

from pathlib import Path

from PIL import Image

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState
from media_library.ui.main_window import MainWindow
from media_library.ui.tag_picker_dialog import TagFilterDialog


def _write(path: Path, data: bytes | int = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else b"x" * data)


def _window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.exe", 10)
    _write(home / "游戏" / "Beta.exe", 20)
    _write(home / "音声" / "Track.mp3", 30)
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    return window, context


def test_rating_widget_is_media_only_and_drives_sorting(qapp, tmp_path, wait_for_scan) -> None:
    window, context = _window(qapp, tmp_path, wait_for_scan)
    try:
        items = {item.name: item for item in context.library.list_items()}
        context.metadata.set_manual_fields(items["Alpha.exe"].id, {"creator": "Valve"})
        context.metadata.set_manual_fields(items["Beta.exe"].id, {"creator": "Valve"})
        window._reload_items(preserve_selection=True)
        qapp.processEvents()

        # Current item is Alpha (default sort). Clicking the 4th star emits a
        # user change and persists the 0-5 rating on the media item only.
        window._rating_widget._set_from_user(4)
        qapp.processEvents()
        assert context.library.list_items("games")[0].rating == 4
        assert window._current_item is not None and window._current_item.rating == 4
        assert window._rating_widget.value() == 4

        window._sort_combo.setCurrentIndex(window._sort_combo.findData("rating_desc"))
        qapp.processEvents()
        assert window._sort_key == "rating_desc"
        assert window._model.items()[0].name == "Alpha.exe"
        window._nav_buttons["games"].click()
        qapp.processEvents()
        assert window._sort_combo.findData("rating_asc") >= 0
        assert window._sort_combo.findData("rating_desc") >= 0

        # Bookmarks have no rating row and the bookmark view drops rating sort.
        context.bookmarks.create_bookmark("https://example.org/example", "Example")
        window._nav_buttons["bookmarks"].click()
        qapp.processEvents()
        assert window._current_category == "bookmarks"
        assert window._rating_row_widget.isHidden() is True
        assert window._sort_combo.findData("rating_desc") == -1
        assert window._sort_key == "default"
        window._rating_widget._set_from_user(5)
        qapp.processEvents()
        assert context.bookmarks.list_bookmarks()[0].favorite is False
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_rating_click_keeps_detail_open_and_updates_in_place(qapp, tmp_path, wait_for_scan) -> None:
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.exe", 10)
    _write(home / "游戏" / "Beta.exe", 20)
    for album in ("AlbumA", "AlbumB"):
        image = home / "图片" / album / "cover.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (12, 8), "red").save(image)
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        # Library grid: rating updates the row in place, the dossier stays open
        # on the same item and the model is not reset.
        window._nav_buttons["games"].click()
        qapp.processEvents()
        resets: list[str] = []
        window._model.modelReset.connect(lambda: resets.append("reset"))
        assert window._current_item is not None
        current = window._current_item
        assert window._detail_stack.currentIndex() == 1
        window._rating_widget._set_from_user(4)
        qapp.processEvents()
        assert resets == []
        assert window._detail_stack.currentIndex() == 1
        assert window._current_item is not None
        assert window._current_item.id == current.id and window._current_item.rating == 4
        assert window._model.item(0) is not None and window._model.item(0).rating == 4
        assert window._rating_widget.value() == 4
        ratings = {item.name: item.rating for item in context.library.list_items("games")}
        assert ratings["Alpha.exe"] == 4 and ratings["Beta.exe"] == 0

        # Rating sort depends on the new value: the item is preserved across
        # the reorder and the dossier stays open on it.
        window._sort_combo.setCurrentIndex(window._sort_combo.findData("rating_desc"))
        qapp.processEvents()
        assert window._model.items()[0].name == "Alpha.exe"
        beta_row = next(
            row for row, item in enumerate(window._model.items()) if item.name == "Beta.exe"
        )
        window._list_view.setCurrentIndex(window._model.index(beta_row, 0))
        qapp.processEvents()
        window._rating_widget._set_from_user(5)
        qapp.processEvents()
        assert [item.name for item in window._model.items()][:2] == ["Beta.exe", "Alpha.exe"]
        assert window._current_item is not None and window._current_item.name == "Beta.exe"
        assert window._current_item.rating == 5
        assert window._detail_stack.currentIndex() == 1
        assert window._detail_title.text() == "Beta"

        # Image page: the dossier borrows the library row. Clicking a star
        # must not rebuild the page / drop the selection and close the detail.
        window._nav_buttons["images"].click()
        qapp.processEvents()
        page = window._image_page
        assert page.card_count == 2
        row_a = next(
            row for row, item in enumerate(page._grid_model.items()) if item.name == "AlbumA"
        )
        row_b = next(
            row for row, item in enumerate(page._grid_model.items()) if item.name == "AlbumB"
        )
        key_a = page._grid_row_keys[row_a]
        page.grid.setCurrentIndex(page._grid_model.index(row_a, 0))
        qapp.processEvents()
        assert window._detail_stack.currentIndex() == 1
        assert window._current_item is not None and window._current_item.id >= 0
        album_id = window._current_item.id
        assert window._rating_row_widget.isVisible() is True

        window._rating_widget._set_from_user(3)
        qapp.processEvents()
        assert window._detail_stack.currentIndex() == 1
        assert window._current_item is not None and window._current_item.id == album_id
        assert window._current_item.rating == 3
        assert window._rating_widget.value() == 3
        assert window._detail_title.text() == "AlbumA"
        assert page.current_card_key() == key_a
        assert page.grid.currentIndex().row() == row_a
        image_ratings = {item.id: item.rating for item in context.library.list_items("images")}
        assert image_ratings[album_id] == 3

        # The cached lookup was refreshed: another card and back shows the rating.
        page.grid.setCurrentIndex(page._grid_model.index(row_b, 0))
        qapp.processEvents()
        assert window._current_item is not None and window._current_item.id != album_id
        assert window._rating_widget.value() == 0
        page.grid.setCurrentIndex(page._grid_model.index(row_a, 0))
        qapp.processEvents()
        assert window._current_item is not None and window._current_item.id == album_id
        assert window._rating_widget.value() == 3

        # Favourite on the image dossier rebuilds the page (preserve_selection)
        # yet keeps the same card selected and its dossier open.
        window._favorite_button.click()
        qapp.processEvents()
        assert window._detail_stack.currentIndex() == 1
        assert window._current_item is not None and window._current_item.id == album_id
        assert window._current_item.is_favorite is True
        assert page.current_card_key() == key_a
        assert page.grid.currentIndex().row() == row_a
        favorites = {item.id: item.is_favorite for item in context.library.list_items("images")}
        assert favorites[album_id] is True
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_advanced_filter_dialog_state_saved_filters_and_restart(
    qapp, tmp_path, wait_for_scan, monkeypatch
) -> None:
    window, context = _window(qapp, tmp_path, wait_for_scan)
    try:
        items = {item.name: item for item in context.library.list_items()}
        context.metadata.set_manual_fields(
            items["Alpha.exe"].id,
            {
                "creator": "Valve",
                "release_date": "2024-05-01",
                "artists": "Ellen",
                "voice_actors": "Narrator",
            },
        )
        context.metadata.set_manual_fields(
            items["Beta.exe"].id, {"creator": "Other", "release_date": "2018-01-01"}
        )
        context.metadata.set_manual_fields(
            items["Track.mp3"].id, {"creator": "Valve", "release_date": "2025-02-02"}
        )
        context.library.set_rating(items["Alpha.exe"].id, 5)
        context.library.set_rating(items["Track.mp3"].id, 4)
        window._reload_items(preserve_selection=True)
        qapp.processEvents()

        def fake_exec(dialog: TagFilterDialog) -> int:
            assert dialog._advanced_enabled is True
            dialog._rating_filter_combo.setCurrentIndex(dialog._rating_filter_combo.findData(4))
            dialog._year_from_edit.setText("2024")
            dialog._creator_input.setText("valve")
            dialog._artists_input.setText("ellen")
            dialog._availability_combo.setCurrentIndex(
                dialog._availability_combo.findData("available")
            )
            dialog._apply()
            return dialog.result()

        monkeypatch.setattr(TagFilterDialog, "exec", fake_exec)
        window._tag_filter_button.click()
        qapp.processEvents()
        assert window._rating_min == 4
        assert window._year_from == 2024 and window._year_to is None
        assert window._creator_query == "valve"
        assert window._artists_query == "ellen"
        assert window._availability_filter == "available"
        assert window._tag_filter_button.text() == "筛选（5）▾"
        assert window._filter_chips_bar.isHidden() is False
        chip_texts = [button.text() for _key, button in window._filter_chips_bar._chips]
        assert any("评分 ≥ 4 星" in text for text in chip_texts)
        assert any("2024 年及以后" in text for text in chip_texts)
        assert window._filter_chips_bar.chip_for("adv:rating") is not None
        assert window._filter_chips_bar.chip_for("adv:creator") is not None
        assert [item.name for item in window._model.items()] == ["Alpha.exe"]
        assert window._results_label.text() == "找到 1 个条目"

        window._sort_combo.setCurrentIndex(window._sort_combo.findData("rating_desc"))
        qapp.processEvents()
        saved = window._save_current_filter("Valve Complete")
        assert saved is not None
        assert [entry.name for entry in window._saved_filters] == ["Valve Complete"]

        window._apply_filter_state(LibraryFilterState())
        qapp.processEvents()
        assert window._rating_min == 0 and window._creator_query == ""
        assert window._model.rowCount() == 3
        window._load_saved_filter(saved.id)
        qapp.processEvents()
        assert window._current_category == "all"
        assert window._rating_min == 4 and window._year_from == 2024
        assert window._artists_query == "ellen"
        assert window._sort_key == "rating_desc"
        assert [item.name for item in window._model.items()] == ["Alpha.exe"]

        # View state is written to settings immediately on filter changes.
        persisted = context.settings_store.load().view_state
        assert persisted.rating_min == 4 and persisted.creator == "valve"
        assert persisted.artists == "ellen" and persisted.sort == "rating_desc"
        window._delete_saved_filter(saved.id)
        assert window._saved_filters == []

        window.close()
        qapp.processEvents()
        restarted = MainWindow(context)
        restarted.show()
        qapp.processEvents()
        assert wait_for_scan(restarted) is True
        try:
            assert restarted._rating_min == 4
            assert restarted._year_from == 2024
            assert restarted._creator_query == "valve"
            assert restarted._artists_query == "ellen"
            assert restarted._sort_key == "rating_desc"
            assert restarted._filter_chips_bar.isHidden() is False
            assert restarted._tag_filter_button.text() == "筛选（5）▾"
            assert [item.name for item in restarted._model.items()] == ["Alpha.exe"]
        finally:
            restarted.close()
            restarted.deleteLater()
            qapp.processEvents()
        return
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
