from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from junction_support import create_junction
from PIL import Image

from media_library.app import bootstrap
from media_library.ui.endfield_widgets import ChamferButton
from media_library.ui.features.mixed import MixedCollectionsPage
from media_library.ui.features.mixed.mixed_manager_dialog import MixedCollectionsManagerDialog


def _image(path: Path, color: str = "red") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (12, 8), color).save(path)


def _env(tmp_path: Path):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    root = context.mixed.ensure_root()
    _image(root / "旅行" / "2.jpg", "blue")
    _image(root / "旅行" / "10.jpg", "green")
    (root / "旅行" / "混合子目录").mkdir()
    _image(root / "旅行" / "混合子目录" / "a.jpg", "yellow")
    (root / "旅行" / "混合子目录" / "voice.mp3").write_bytes(b"audio")
    context.mixed.create_collection("空合集")
    context.mixed.scan()
    page = MixedCollectionsPage(context)
    page.show()
    return context, page


def test_mixed_managed_media_discovery_does_not_follow_directory_junctions(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mp4").write_bytes(b"video")
    folder = tmp_path / "member"
    folder.mkdir()
    (folder / "own.mp4").write_bytes(b"video")
    create_junction(outside, folder / "linked")
    member = SimpleNamespace(full_path=str(folder), category="videos")

    files = MixedCollectionsPage._discover_managed_files(None, member)

    assert [media.relative_path for media in files] == ["own.mp4"]


def test_mixed_page_root_collection_filter_and_nested_folder(qapp, tmp_path: Path) -> None:
    context, page = _env(tmp_path)
    try:
        assert len(page._grid_row_keys) == 1
        assert page.manage_button.isVisible() is True
        assert page.manage_button.objectName() == "primaryButton"
        assert not hasattr(page, "new_button")
        assert not hasattr(page, "refresh_button")
        # The empty collection stays in the manager but not on the directory page.
        assert "空合集" not in {item.title for item in page._grid_model.items()}
        collection = next(
            record for record in context.mixed.list_collections() if record.name == "旅行"
        )
        page._activate_card(f"collection:{collection.id}")
        assert page.current_collection_id == collection.id
        assert page.filter_combo.isVisible() is True
        keys = list(page._grid_row_keys)
        assert len(keys) == 3  # 2 images + one mixed-type subfolder

        page.filter_combo.setCurrentIndex(page.filter_combo.findData("images"))
        qapp.processEvents()
        assert len(page._grid_row_keys) == 2
        assert all(page._members[key].category == "images" for key in page._grid_row_keys)
        page.filter_combo.setCurrentIndex(page.filter_combo.findData("all"))
        qapp.processEvents()

        folder_key = next(key for key, member in page._members.items() if member.is_folder)
        page._activate_card(folder_key)
        assert len(page._node_stack) == 1
        assert {member.name for member in page._members.values()} == {
            "a.jpg",
            "voice.mp3",
        }
        page.go_back()
        assert page._node_stack == []
        page.go_back()
        assert page.current_collection_id is None
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_mixed_manager_lists_empty_and_members(qapp, tmp_path: Path) -> None:
    context, page = _env(tmp_path)
    try:
        dialog = MixedCollectionsManagerDialog(context, page)
        dialog.show()
        qapp.processEvents()
        visible_buttons = [b.text() for b in dialog.findChildren(ChamferButton) if b.isVisible()]
        assert len(visible_buttons) <= 6
        assert len(dialog._collection_menu.actions()) == 3
        assert len(dialog._item_menu.actions()) == 5
        assert dialog.collection_list.count() == 2
        texts = [dialog.collection_list.item(i).text() for i in range(2)]
        assert any("空合集" in text for text in texts)
        assert any("旅行" in text for text in texts)
        # Select 旅行 and inspect its members.
        row = next(i for i, text in enumerate(texts) if "旅行" in text)
        dialog.collection_list.setCurrentRow(row)
        qapp.processEvents()
        member_ids = [
            dialog.members_list.item(i).data(256) for i in range(dialog.members_list.count())
        ]
        assert len(member_ids) == 3
        dialog.members_list.setCurrentRow(0)
        cover_id = dialog.members_list.selectedItems()[0].data(256)
        dialog._set_cover()
        qapp.processEvents()
        record = next(
            record for record in context.mixed.list_collections() if record.name == "旅行"
        )
        assert record.cover_node_id == cover_id
        dialog._clear_cover()
        qapp.processEvents()
        record = context.mixed.get_collection(record.id)
        assert record.cover_node_id is None
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_mixed_linked_game_shows_shared_game_playtime(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    game_dir = home / "游戏" / "Quest"
    game_dir.mkdir(parents=True, exist_ok=True)
    (game_dir / "Quest.exe").write_bytes(b"game")
    context.library.scan(["games"])
    game_item = next(item for item in context.library.list_items("games") if item.name == "Quest")
    collection = context.mixed.create_collection("混合")
    assert context.mixed.add_library_items(collection.id, [game_item.id]) == 1
    context.games.record_session(
        game_item.id,
        "2026-12-19T10:00:00.000000+00:00",
        "2026-12-19T10:02:05.000000+00:00",
        125.0,
        "Quest.exe",
        0,
    )
    page = MixedCollectionsPage(context)
    try:
        page.open_collection(collection.id)
        game_member = next(
            member for member in page._members.values() if member.category == "games"
        )
        assert game_member.source_kind != "managed"
        subtitle = page._member_subtitle(game_member)
        assert "02:05" in subtitle
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()
