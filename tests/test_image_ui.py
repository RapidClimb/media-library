from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QRect

from media_library.app import bootstrap
from media_library.media_files import MediaFile
from media_library.ui.dialog_base import fit_dialog_to_screen
from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.image_viewer import ImageViewerDialog


def _image(path: Path, color: str = "red") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (12, 8), color).save(path)


def _widget(tmp_path: Path):
    home = tmp_path / "home"
    _image(home / "图片" / "solo.png")
    _image(home / "图片" / "旅行" / "2.jpg", "blue")
    _image(home / "图片" / "旅行" / "10.jpg", "green")
    _image(home / "图片" / "旅行" / "Child" / "a.png", "yellow")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    album = context.collections.create_collection("旅行合集")
    album = context.collections.update_collection(album.id, name="旅行合集", cover_item_id=None)
    context.collections.add_items(album.id, [items["旅行"].id])
    widget = ImageBrowserWidget(context)
    widget.show()
    return context, widget, items, album


def test_image_root_cards_album_layers_and_viewer_scope(qapp, tmp_path: Path, monkeypatch) -> None:
    context, widget, _items, album = _widget(tmp_path)
    seen: list[ImageViewerDialog] = []

    def fake_exec(self) -> int:
        seen.append(self)
        return 0

    monkeypatch.setattr(ImageViewerDialog, "exec", fake_exec)
    try:
        # Root: uncollected image file + the collection card representing its folder.
        root_ids = list(widget._grid_row_keys)
        assert any(key.startswith("item:") for key in root_ids)
        assert f"collection:{album.id}" in root_ids

        widget._activate_card(f"collection:{album.id}")
        assert widget.current_album is not None
        assert widget.current_album.title == "旅行合集"
        assert widget.add_button.isVisible() is True
        assert widget._grid_row_keys == [
            next(key for key in widget._grid_row_keys if key.startswith("folder:"))
        ]

        # Enter the folder: only its direct images are in the viewer loop.
        folder_key = next(iter(widget._grid_row_keys))
        widget._activate_card(folder_key)
        assert [image.name for image in widget.current_album.images] == [
            "2.jpg",
            "10.jpg",
        ]
        widget._activate_card("image:" + widget.current_album.images[1].path)
        assert len(seen) == 1
        assert seen[0].image_count == 2
        assert seen[0].current_index == 1
        assert seen[0]._name_label.text() == "10.jpg"

        widget.go_back()
        assert widget.current_album.title == "旅行合集"
        widget.go_back()
        assert widget.current_album is None
        assert widget.breadcrumb_label.text() == "全部图片"
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_image_root_filters_by_search_and_hidden_count(qapp, tmp_path: Path) -> None:
    context, widget, items, album = _widget(tmp_path)
    try:
        context.mixed.scan()
        mixed_collection = context.mixed.create_collection("主题")
        context.mixed.add_library_items(mixed_collection.id, [items["solo.png"].id])
        widget.refresh("旅行")
        assert widget.card_count == 1
        widget.refresh("")
        assert widget.hidden_button.isVisible() is True
        assert "1" in widget.hidden_button.text()
        assert "solo" not in {item.title for item in widget._grid_model.items()}
        assert f"collection:{album.id}" in widget._grid_row_keys
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_image_viewer_fits_small_scaled_screen(qapp, tmp_path: Path) -> None:
    context, widget, _items, _album = _widget(tmp_path)
    try:
        files = [MediaFile(path=tmp_path / "home" / "图片" / "solo.png", relative_path="solo.png")]
        dialog = ImageViewerDialog(context, None, files, title="旅行相册")
        assert dialog.minimumWidth() <= 640
        assert dialog.minimumHeight() <= 420
        available = QRect(0, 0, 800, 520)
        assert fit_dialog_to_screen(dialog, available=available) is True
        assert dialog.width() <= available.width()
        assert dialog.height() <= available.height()
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()
