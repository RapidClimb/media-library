from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtWidgets import QMessageBox

import media_library.ui.main_window_selection as main_window_module
from media_library.app import bootstrap
from media_library.ui.bookmark_dialog import BookmarkDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.tag_picker_dialog import TagFilterDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def bookmark_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "游戏" / "Alpha" / "a.txt", b"a")
    _write(home / "游戏" / "Beta" / "b.txt", b"b")
    _write(home / "视频" / "Clip.mp4", b"clip")
    context.library.scan()
    tags = {
        "asmr": context.tags.create_tag("ASMR", "highlights"),
        "heal": context.tags.create_tag("癒し", "highlights"),
        "ear": context.tags.create_tag("耳かき", "situations"),
    }
    alpha = context.bookmarks.create_bookmark(
        "https://example.com/alpha", "Alpha Site", "First site", favorite=True
    )
    beta = context.bookmarks.create_bookmark("example.org/beta", "Beta Site", "Second site")
    gamma = context.bookmarks.create_bookmark(
        "https://example.net/gamma", "Gamma Site", "Third site"
    )
    with closing(context.database.connect()) as connection:
        for bookmark, created_at in (
            (alpha, "2026-01-01T00:00:00+00:00"),
            (gamma, "2026-01-02T00:00:00+00:00"),
            (beta, "2026-01-03T00:00:00+00:00"),
        ):
            connection.execute(
                "UPDATE bookmarks SET created_at = ?, updated_at = ? WHERE id = ?",
                (created_at, created_at, bookmark.id),
            )
        connection.commit()
    context.tags.set_bookmark_tags(alpha.id, [tags["asmr"].id, tags["ear"].id])
    context.tags.set_bookmark_tags(beta.id, [tags["asmr"].id])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, tags, {"alpha": alpha.id, "beta": beta.id, "gamma": gamma.id}
    win._game_timer.stop()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _open_bookmarks(win: MainWindow, qapp) -> None:
    win._nav_buttons["bookmarks"].click()
    qapp.processEvents()


def _select_item(win: MainWindow, qapp, name: str) -> None:
    row = next(index for index, item in enumerate(win._model.items()) if item.name == name)
    win._list_view.setCurrentIndex(win._model.index(row, 0))
    qapp.processEvents()


def _set_sort(win: MainWindow, qapp, key: str) -> None:
    win._sort_combo.setCurrentIndex(win._sort_combo.findData(key))
    qapp.processEvents()


def test_bookmark_view_detail_search_favorite_and_controls(
    qapp, bookmark_window, monkeypatch
) -> None:
    win, context, _tags, ids = bookmark_window
    _open_bookmarks(win, qapp)
    assert win._page_title.text() == "网站书签"
    assert win._results_label.text() == "共 3 个条目"
    assert [item.name for item in win._model.items()] == [
        "Beta Site",
        "Gamma Site",
        "Alpha Site",
    ]
    assert [item.id for item in win._model.items()] == [
        -ids["beta"],
        -ids["gamma"],
        -ids["alpha"],
    ]
    assert win._tag_filter_button.isHidden() is False
    assert "tag_manager" in win._tool_actions_by_key
    assert win._selection_bar.isHidden() is True
    assert win._new_bookmark_button.isHidden() is False
    assert win._delete_bookmark_button.isHidden() is False
    assert win._favorites_only_button.isHidden() is False
    assert win._sort_combo.isHidden() is False
    assert win._search_input.isEnabled() is True

    _select_item(win, qapp, "Alpha Site")
    assert win._detail_title.text() == "Alpha Site"
    assert win._detail_cover.text() == "网站书签"
    assert win._detail_status.text() == "书签"
    assert win._play_button.text() == "打开网站"
    assert win._play_button.isHidden() is False
    assert win._detail_values["location"].text() == "https://example.com/alpha"
    assert win._detail_values["description"].text() == "First site"
    assert win._detail_field_widgets["description"].isHidden() is False
    assert win._detail_values["root"].text() == ""
    assert win._detail_field_widgets["root"].isHidden() is True
    assert win._detail_field_widgets["indexed"].isHidden() is True
    assert win._detail_field_widgets["metadata"].isHidden() is True
    assert win._metadata_button.isHidden() is True
    assert win._item_tags_button.isHidden() is True
    assert win._bookmark_edit_button.isHidden() is False
    assert "特色 / 卖点: ASMR" in win._detail_values["tags"].text()
    assert "情境 / 类型: 耳かき" in win._detail_values["tags"].text()
    assert win._favorite_button.isChecked() is True
    assert win._favorite_button.text() == "★ 已收藏"
    assert win._favorite_button.isHidden() is False

    opened: list[str] = []
    monkeypatch.setattr(
        main_window_module.QDesktopServices,
        "openUrl",
        lambda url: opened.append(url.toString()) or True,
    )
    win._play_button.click()
    qapp.processEvents()
    assert opened == ["https://example.com/alpha"]

    win._search_input.setText("beta")
    qapp.processEvents()
    assert win._results_label.text() == "找到 1 个条目"
    assert [item.name for item in win._model.items()] == ["Beta Site"]
    win._search_input.clear()
    qapp.processEvents()
    assert win._model.rowCount() == 3

    # Favorite toggle updates the button state and filters the bookmark view.
    _select_item(win, qapp, "Alpha Site")
    win._favorite_button.click()
    qapp.processEvents()
    assert context.bookmarks.get_bookmark(ids["alpha"]).favorite is False
    assert win._favorite_button.isChecked() is False
    assert win._favorite_button.text() == "☆ 收藏"
    win._favorites_only_button.click()
    qapp.processEvents()
    assert win._favorites_only_button.isChecked() is True
    assert win._results_label.text() == "找到 0 个条目"
    assert win._empty_title.text() == "没有收藏的内容"
    win._favorites_only_button.click()
    qapp.processEvents()
    assert win._results_label.text() == "共 3 个条目"

    # Restore favorite on Alpha so later checks can see one.
    _select_item(win, qapp, "Alpha Site")
    win._favorite_button.click()
    qapp.processEvents()
    assert context.bookmarks.get_bookmark(ids["alpha"]).favorite is True


def test_bookmark_view_sort_and_tag_filter_combine_with_search(
    qapp, bookmark_window, monkeypatch
) -> None:
    win, _context, tags, _ids = bookmark_window
    _open_bookmarks(win, qapp)
    assert win._sort_combo.currentData() == "default"
    _set_sort(win, qapp, "title")
    assert [item.name for item in win._model.items()] == [
        "Alpha Site",
        "Beta Site",
        "Gamma Site",
    ]
    _set_sort(win, qapp, "favorite_first")
    assert [item.name for item in win._model.items()] == [
        "Alpha Site",
        "Beta Site",
        "Gamma Site",
    ]
    _set_sort(win, qapp, "recent")
    assert [item.name for item in win._model.items()] == [
        "Beta Site",
        "Gamma Site",
        "Alpha Site",
    ]
    # The size option is not offered in the bookmark view.
    assert win._sort_combo.findData("size") == -1

    def auto_filter_exec(selected_ids, mode):
        def fake_exec(dialog) -> int:
            for tag_id, checkbox in dialog._checks.items():
                checkbox.setChecked(tag_id in selected_ids)
            if mode == "all":
                dialog._all_radio.setChecked(True)
            else:
                dialog._any_radio.setChecked(True)
            dialog._apply()
            return dialog.result()

        return fake_exec

    monkeypatch.setattr(
        TagFilterDialog,
        "exec",
        auto_filter_exec({tags["asmr"].id, tags["ear"].id}, "any"),
    )
    win._tag_filter_button.click()
    qapp.processEvents()
    assert win._results_label.text() == "找到 2 个条目"
    assert [item.name for item in win._model.items()] == ["Beta Site", "Alpha Site"]
    assert win._filter_chips_bar.isHidden() is False
    chip_texts = [button.text() for _key, button in win._filter_chips_bar._chips]
    assert any("ASMR" in text for text in chip_texts)

    win._search_input.setText("alpha")
    qapp.processEvents()
    assert win._results_label.text() == "找到 1 个条目"
    assert [item.name for item in win._model.items()] == ["Alpha Site"]
    win._search_input.clear()
    qapp.processEvents()

    monkeypatch.setattr(
        TagFilterDialog,
        "exec",
        auto_filter_exec({tags["asmr"].id, tags["ear"].id}, "all"),
    )
    win._tag_filter_button.click()
    qapp.processEvents()
    assert win._results_label.text() == "找到 1 个条目"
    assert [item.name for item in win._model.items()] == ["Alpha Site"]
    win._filter_chips_bar.clear_button.click()
    qapp.processEvents()
    assert win._results_label.text() == "共 3 个条目"
    assert win._filter_chips_bar.isHidden() is True

    # Switching between library and bookmark views restores each category's own
    # sort option set (N-16: per-category layout memory).
    win._nav_buttons["games"].click()
    qapp.processEvents()
    assert win._sort_combo.findData("size") >= 0
    assert "tag_manager" in win._tool_actions_by_key
    # Switching back to the library auto-selects the first row, so the
    # library-only selection bar is available again.
    assert win._selection_bar.isHidden() is False
    _set_sort(win, qapp, "size")
    win._nav_buttons["bookmarks"].click()
    qapp.processEvents()
    assert win._sort_combo.findData("size") == -1
    # The bookmark view kept the sort chosen there instead of inheriting games' size sort.
    assert win._sort_combo.currentData() == "recent"


def test_main_window_new_edit_delete_bookmark_flow(qapp, bookmark_window, monkeypatch) -> None:
    win, context, tags, _ids = bookmark_window
    _open_bookmarks(win, qapp)

    def fake_new_exec(dialog: BookmarkDialog) -> int:
        dialog._url_input.setText("example.dev/new")
        dialog._title_input.setText("New Site")
        dialog._description_input.setPlainText("Fresh description")
        dialog._tag_checks[tags["heal"].id].setChecked(True)
        dialog._submit()
        return dialog.result()

    monkeypatch.setattr(BookmarkDialog, "exec", fake_new_exec)
    win._new_bookmark_button.click()
    qapp.processEvents()
    new_bookmark = next(
        bookmark for bookmark in context.bookmarks.list_bookmarks() if bookmark.title == "New Site"
    )
    assert new_bookmark.url == "https://example.dev/new"
    assert [tag.name for tag in new_bookmark.tags] == ["癒し"]
    assert win._model.rowCount() == 4
    assert win._results_label.text() == "共 4 个条目"
    assert win._detail_title.text() == "New Site"
    assert "New Site" in [item.name for item in win._model.items()]

    def fake_edit_exec(dialog: BookmarkDialog) -> int:
        assert dialog._bookmark is not None
        assert dialog._bookmark.id == new_bookmark.id
        dialog._title_input.setText("New Site Edited")
        dialog._tag_checks[tags["heal"].id].setChecked(False)
        dialog._tag_checks[tags["asmr"].id].setChecked(True)
        dialog._submit()
        return dialog.result()

    monkeypatch.setattr(BookmarkDialog, "exec", fake_edit_exec)
    win._bookmark_edit_button.click()
    qapp.processEvents()
    edited = context.bookmarks.get_bookmark(new_bookmark.id)
    assert edited.title == "New Site Edited"
    assert [tag.name for tag in edited.tags] == ["ASMR"]
    assert win._detail_title.text() == "New Site Edited"
    assert "特色 / 卖点: ASMR" in win._detail_values["tags"].text()
    assert win._model.rowCount() == 4

    monkeypatch.setattr(
        "media_library.ui.main_window.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    win._delete_bookmark_button.click()
    qapp.processEvents()
    assert new_bookmark.id not in {bookmark.id for bookmark in context.bookmarks.list_bookmarks()}
    assert win._model.rowCount() == 3
    assert win._results_label.text() == "共 3 个条目"
    assert win._current_item is not None
    assert win._model.rowCount() == 3


def test_bookmark_dialog_validation_icon_and_english(qapp, bookmark_window, tmp_path: Path) -> None:
    _win, context, tags, _ids = bookmark_window
    dialog = BookmarkDialog(context)
    try:
        dialog.show()
        qapp.processEvents()
        dialog._url_input.setText("")
        dialog._submit()
        assert dialog.saved_bookmark is None
        assert dialog._error_label.text() == "网址不能为空。"
        dialog._url_input.setText("javascript:alert(1)")
        dialog._submit()
        assert dialog.saved_bookmark is None
        assert dialog._error_label.text() == "只支持 http 或 https 网址。"
        dialog._url_input.setText("example.net/icon")
        dialog._title_input.setText("")
        source = tmp_path / "favicon.png"
        Image.new("RGBA", (40, 40), (255, 50, 100, 255)).save(source)
        filename = context.bookmarks.import_icon(source)
        dialog._icon_filename = filename
        dialog._update_icon_preview()
        assert dialog._icon_preview.pixmap() is not None
        assert not dialog._icon_preview.pixmap().isNull()
        dialog._tag_checks[tags["ear"].id].setChecked(True)
        dialog._submit()
        assert dialog.saved_bookmark is not None
        saved = dialog.saved_bookmark
        assert saved.url == "https://example.net/icon"
        assert saved.title == "example.net"
        assert saved.icon_filename == filename
        assert [tag.name for tag in saved.tags] == ["耳かき"]
        assert dialog.result() == 1
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    context.translator.set_language("en")
    english = BookmarkDialog(context)
    try:
        assert english.windowTitle() == "New website bookmark"
        assert english._save_button.text() == "Create bookmark"
        assert english._url_input.placeholderText() == "https://example.com"
    finally:
        english.close()
        english.deleteLater()
        qapp.processEvents()


def test_library_favorite_and_sort_controls(qapp, bookmark_window) -> None:
    win, context, _tags, _ids = bookmark_window
    win._nav_buttons["games"].click()
    qapp.processEvents()
    assert [item.name for item in win._model.items()] == ["Alpha", "Beta"]
    _select_item(win, qapp, "Alpha")
    assert win._favorite_button.isChecked() is False
    win._favorite_button.click()
    qapp.processEvents()
    assert context.library.list_items("games", favorites_only=True)[0].name == "Alpha"
    assert win._favorite_button.isChecked() is True
    assert win._favorite_button.text() == "★ 已收藏"
    win._favorites_only_button.click()
    qapp.processEvents()
    assert [item.name for item in win._model.items()] == ["Alpha"]
    assert win._results_label.text() == "找到 1 个条目"
    assert win._favorites_only_button.isChecked() is True
    win._favorites_only_button.click()
    qapp.processEvents()
    assert [item.name for item in win._model.items()] == ["Alpha", "Beta"]
    _set_sort(win, qapp, "favorite_first")
    assert [item.name for item in win._model.items()] == ["Alpha", "Beta"]
    _set_sort(win, qapp, "title")
    assert [item.name for item in win._model.items()] == ["Alpha", "Beta"]


def test_bookmark_dialog_icon_picker_wires_file_dialog_and_preview(
    qapp, bookmark_window, tmp_path: Path, monkeypatch
) -> None:
    _win, context, _tags, _ids = bookmark_window
    source = tmp_path / "favicon.png"
    Image.new("RGBA", (80, 40), (40, 200, 120, 255)).save(source)
    dialog = BookmarkDialog(context)
    try:
        monkeypatch.setattr(
            "media_library.ui.bookmark_dialog.QFileDialog.getOpenFileName",
            lambda *args, **kwargs: (str(source), ""),
        )
        dialog._choose_icon()
        qapp.processEvents()
        first_filename = dialog._icon_filename
        assert first_filename is not None
        first_path = context.bookmarks.icon_path(first_filename)
        assert first_path is not None and first_path.is_file()
        assert dialog._remove_icon_button.isEnabled() is True
        assert dialog._icon_preview.pixmap() is not None
        assert not dialog._icon_preview.pixmap().isNull()
        # Choosing another image discards the pending, still-unattached one.
        dialog._choose_icon()
        second_filename = dialog._icon_filename
        second_path = context.bookmarks.icon_path(second_filename)
        assert second_filename != first_filename
        assert second_path is not None and second_path.is_file()
        assert not first_path.exists()
        dialog._remove_icon()
        assert dialog._icon_filename is None
        assert dialog._remove_icon_button.isEnabled() is False
        assert dialog._icon_preview.text() == "自动"
        assert not second_path.exists()

        # Cancelling the dialog must not leave an imported icon behind either.
        dialog._choose_icon()
        cancelled_filename = dialog._icon_filename
        cancelled_path = context.bookmarks.icon_path(cancelled_filename)
        assert cancelled_path is not None and cancelled_path.is_file()
        dialog.reject()
        assert not cancelled_path.exists()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
