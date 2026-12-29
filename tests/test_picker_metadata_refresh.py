"""F-07 picker cancel semantics and F-14 metadata import host refresh."""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QDialog, QLabel

from media_library.app import bootstrap
from media_library.backup import MetadataImportResult
from media_library.metadata.models import MetadataCandidate
from media_library.ui.endfield_widgets import ChamferButton
from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.features.images import image_page as image_page_module
from media_library.ui.features.mixed import MixedCollectionsPage
from media_library.ui.features.mixed import mixed_manager_dialog as mixed_dialog_module
from media_library.ui.features.mixed.mixed_manager_dialog import MixedCollectionsManagerDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.settings_dialog import SettingsDialog


def _image(path: Path, color: str = "red") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (12, 8), color).save(path)


class _FakePicker:
    def __init__(self, item_ids: list[int], result: QDialog.DialogCode) -> None:
        self._item_ids = item_ids
        self._result = result

    def exec(self) -> QDialog.DialogCode:
        return self._result

    def selected_item_ids(self) -> list[int]:
        return list(self._item_ids)


def test_f07_image_add_pictures_ignores_selection_when_picker_cancelled(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    _image(home / "图片" / "solo.png")
    _image(home / "图片" / "旅行" / "2.jpg", "blue")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    items = {entry.name: entry for entry in context.library.list_items("all")}
    item = items["solo.png"]
    album = context.collections.create_collection("旅行合集")
    album = context.collections.update_collection(album.id, name="旅行合集", cover_item_id=None)
    context.collections.add_items(album.id, [items["旅行"].id])
    widget = ImageBrowserWidget(context)
    widget.show()
    changes: list[bool] = []
    widget.changed.connect(lambda: changes.append(True))
    try:
        assert f"collection:{album.id}" in widget.card_keys
        widget.activate_card(f"collection:{album.id}")
        assert widget.add_button.isVisible() is True
        monkeypatch.setattr(
            image_page_module,
            "CollectionItemPickerDialog",
            lambda *args, **kwargs: _FakePicker([item.id], QDialog.DialogCode.Rejected),
        )
        widget.add_button.click()
        qapp.processEvents()
        members = context.collections.list_members(album.id)
        assert [member.item_id for member in members] == [items["旅行"].id]
        assert changes == []

        monkeypatch.setattr(
            image_page_module,
            "CollectionItemPickerDialog",
            lambda *args, **kwargs: _FakePicker([item.id], QDialog.DialogCode.Accepted),
        )
        widget.add_button.click()
        qapp.processEvents()
        members = context.collections.list_members(album.id)
        assert sorted(member.item_id for member in members) == sorted([items["旅行"].id, item.id])
        assert changes == [True]
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_f07_mixed_add_members_ignores_selection_when_picker_cancelled(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    game_dir = home / "游戏" / "Quest"
    game_dir.mkdir(parents=True, exist_ok=True)
    (game_dir / "Quest.exe").write_bytes(b"game")
    context = bootstrap(home, console_log=False)
    context.library.scan(["games"])
    item = next(item for item in context.library.list_items("games") if item.name == "Quest")
    collection = context.mixed.create_collection("混合合集")
    page = MixedCollectionsPage(context)
    dialog = MixedCollectionsManagerDialog(context, page)
    dialog.show()
    qapp.processEvents()
    add_button = next(
        button
        for button in dialog.findChildren(ChamferButton)
        if button.text() == context.translator.tr("mixed.manager.add_members")
    )
    try:
        dialog.collection_list.setCurrentRow(0)
        qapp.processEvents()
        monkeypatch.setattr(
            mixed_dialog_module,
            "CollectionItemPickerDialog",
            lambda *args, **kwargs: _FakePicker([item.id], QDialog.DialogCode.Rejected),
        )
        add_button.click()
        qapp.processEvents()
        assert context.mixed.list_root_members(collection.id) == []

        monkeypatch.setattr(
            mixed_dialog_module,
            "CollectionItemPickerDialog",
            lambda *args, **kwargs: _FakePicker([item.id], QDialog.DialogCode.Accepted),
        )
        add_button.click()
        qapp.processEvents()
        members = context.mixed.list_root_members(collection.id)
        assert [member.library_item_id for member in members] == [item.id]
    finally:
        dialog.close()
        dialog.deleteLater()
        page.close()
        page.deleteLater()
        qapp.processEvents()


def _window_with_game(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    game_dir = home / "游戏" / "Old Title"
    game_dir.mkdir(parents=True, exist_ok=True)
    (game_dir / "Old Title.exe").write_bytes(b"game")
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    item = next(entry for entry in context.library.list_items("games") if entry.name == "Old Title")
    return context, window, item


def test_f14_metadata_import_refreshes_host_and_detail(qapp, tmp_path: Path, wait_for_scan) -> None:
    context, window, item = _window_with_game(qapp, tmp_path, wait_for_scan)
    try:
        detail_title = window.findChild(QLabel, "detailTitle")
        assert detail_title is not None
        assert detail_title.text() == "Old Title"

        context.metadata.apply_candidate(
            item.id,
            MetadataCandidate(
                provider_id="local",
                provider_item_id="test",
                confidence=100,
                reason="manual test",
                title="New Title",
                creator="Studio X",
            ),
        )
        result = MetadataImportResult(
            source=tmp_path / "metadata.json",
            matched_items=1,
            applied_fields=2,
            skipped_conflicts=0,
            changed_item_ids=(item.id,),
        )
        assert window.apply_metadata_import_result(result) is True
        qapp.processEvents()
        assert detail_title.text() == "New Title"
        assert any(
            entry.effective_title == "New Title" for entry in context.library.list_items("games")
        )

        empty = MetadataImportResult(
            source=tmp_path / "metadata.json",
            matched_items=1,
            applied_fields=2,
            skipped_conflicts=0,
            changed_item_ids=(),
        )
        assert window.apply_metadata_import_result(empty) is False
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_f14_settings_dialog_emits_metadata_imported_signal(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    dialog = SettingsDialog(context, window)
    received: list[MetadataImportResult] = []
    dialog.metadataImported.connect(received.append)
    result = MetadataImportResult(
        source=tmp_path / "metadata.json",
        matched_items=1,
        applied_fields=1,
        skipped_conflicts=0,
        changed_item_ids=(1,),
    )
    dialog.metadataImported.emit(result)
    assert received == [result]
    dialog.close()
    dialog.deleteLater()
    window.close()
    window.deleteLater()
    qapp.processEvents()
