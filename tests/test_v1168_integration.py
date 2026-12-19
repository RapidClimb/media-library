from __future__ import annotations

import time
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QPushButton

from media_library.app import bootstrap
from media_library.storage import DiskUsageRecord, DiskUsageReport
from media_library.ui.collections_dialog import CollectionItemPickerDialog
from media_library.ui.main_window import ALL_VIEW, MainWindow
from media_library.ui.main_window_chrome import MIXED_VIEW
from media_library.ui.settings_dialog import SettingsDialog


class _FakeDiskService:
    def __init__(self) -> None:
        self.record = DiskUsageRecord(
            volume_key="v1",
            label="Data",
            mount_path="D:/",
            total_bytes=1000,
            used_bytes=600,
            free_bytes=400,
            managed_bytes=250,
            managed_root_count=2,
            media_percent=25.0,
            online=True,
            captured_at="2026-12-19T12:00:00+00:00",
        )

    def load_cached_report(self):
        return DiskUsageReport(records=(), captured_at="", committed=False)

    def scan(self, *, is_cancelled=None, progress=None):
        del is_cancelled
        if progress:
            progress(1, 1, "inventory")
        return DiskUsageReport(
            records=(self.record,),
            captured_at=self.record.captured_at,
            committed=True,
        )


def _image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (10, 8), "red").save(path)


def test_mainwindow_images_mixed_nav_badges_and_hidden_count(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    _image(home / "图片" / "a.png")
    _image(home / "图片" / "b.png")
    (home / "视频" / "clip.mp4").parent.mkdir(parents=True, exist_ok=True)
    (home / "视频" / "clip.mp4").write_bytes(b"video")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    builtin = context.collections.create_collection("内置图片合集")
    context.collections.add_items(builtin.id, [items["a.png"].id])
    mixed = context.mixed.create_collection("主题")
    context.mixed.add_library_items(mixed.id, [items["a.png"].id, items["clip.mp4"].id])
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window) is True
        window._nav_buttons["videos"].click()
        qapp.processEvents()
        assert window._current_item is None
        assert window._hidden_mixed_button.isVisible() is True
        assert "1" in window._hidden_mixed_button.text()
        assert window._model.rowCount() == 0

        window._nav_buttons[ALL_VIEW].click()
        qapp.processEvents()
        by_name = {item.name: item for item in window._model.items()}
        assert "图片合集" in by_name["a.png"].badges and "混合合集" in by_name["a.png"].badges
        # Select the item in the grid, then inspect the clickable memberships.
        row = next(
            index
            for index, item in enumerate(window._model.items())
            if item.id == items["a.png"].id
        )
        window._list_view.setCurrentIndex(window._model.index(row, 0))
        qapp.processEvents()
        membership = window._detail_values["membership"].text()
        assert "内置图片合集" in membership
        assert "主题" in membership
        assert 'href="collection:' in membership and 'href="mixed:' in membership
        assert window._detail_field_widgets["location"].isHidden() is True
        assert window._open_folder_button.isHidden() is False

        window._nav_buttons["images"].click()
        qapp.processEvents()
        assert window._stack.currentWidget() is window._image_page
        titles = {item.title for item in window._image_page._grid_model.items()}
        assert "b" in titles and "内置图片合集" in titles
        assert window._image_page.hidden_button.isVisible() is True
        assert "1" in window._image_page.hidden_button.text()
        image_row = next(
            row
            for row, item in enumerate(window._image_page._grid_model.items())
            if item.name == "b.png"
        )
        window._image_page.grid.setCurrentIndex(window._image_page._grid_model.index(image_row, 0))
        qapp.processEvents()
        assert window._current_item is not None
        assert window._current_item.id == items["b.png"].id
        assert window._detail_title.text() == "b"
        assert window._detail_stack.currentIndex() == 1

        detail_panel = window._detail_panel
        assert detail_panel.isVisible() is True
        collapsed_width = window._stack.width()
        window._detail_toggle_button.click()
        qapp.processEvents()
        assert detail_panel.isVisible() is False
        assert window._detail_toggle_button.text() == "展开详情"
        assert window._stack.width() > collapsed_width
        window._detail_toggle_button.click()
        qapp.processEvents()
        assert detail_panel.isVisible() is True
        assert window._detail_toggle_button.text() == "收起详情"

        window._nav_buttons[MIXED_VIEW].click()
        qapp.processEvents()
        assert window._stack.currentWidget() is window._mixed_page
        assert window._page_title.text() == "混合合集"
        assert not hasattr(window, "_disk_usage_action")
        context.disk_usage = _FakeDiskService()  # type: ignore[assignment]
        settings = SettingsDialog(context, window)
        settings.show()
        try:
            settings._show_section("storage")
            qapp.processEvents()
            assert settings._disk_usage_title.isVisible() is True
            panel = settings._disk_usage_panel
            assert panel.isVisible() is True
            assert not hasattr(settings, "_disk_usage_button")
            # Disk usage sits in the lower half, below the backup/restore row.
            assert (
                settings._disk_usage_title.geometry().top()
                > settings._diagnostics_button.geometry().bottom()
            )
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not panel._report:
                qapp.processEvents()
                time.sleep(0.01)
            texts = [label.text() for label in panel.findChildren(panel.status_label.__class__)]
            assert any("Data" in text for text in texts)
        finally:
            settings.close()
            settings.deleteLater()
            qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_image_picker_allowed_ids_and_description_override(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    _image(home / "图片" / "a.png")
    _image(home / "图片" / "b.png")
    context = bootstrap(home, console_log=False)
    context.library.scan()
    items = {item.id: item for item in context.library.list_items("all")}
    selected = [item.id for item in items.values() if item.name == "a.png"]
    picker = CollectionItemPickerDialog(
        context.library,
        existing_item_ids=(),
        translator=context.translator,
        allowed_item_ids=selected,
        description_override="只列出可添加的图片；已排除 1 项。",
    )
    try:
        assert [item.id for item in picker._items] == selected
        texts = [label.text() for label in picker.findChildren(type(picker._count_label))]
        assert "只列出可添加的图片；已排除 1 项。" in texts
    finally:
        picker.close()
        picker.deleteLater()
        qapp.processEvents()


def test_uncategorized_category_is_restored(qapp, tmp_path: Path, wait_for_scan) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    (context.paths.inbox_dir / "Loose Clip.mp4").write_bytes(b"video")
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window) is True
        button = window._nav_buttons["inbox"]
        assert button.accessibleName() == "未分类"
        button.click()
        qapp.processEvents()
        assert window._page_title.text() == "未分类"
        assert [item.name for item in window._model.items()] == ["Loose Clip.mp4"]
        assert window._move_history_button.isVisible() is True
        assert not hasattr(window, "_move_history_action")
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_image_selection_long_root_path_and_actions_fit(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    root = (
        home
        / "图片"
        / "一个非常非常长的媒体库目录名称用于验证省略显示"
        / "第二层同样很长的目录名称继续延伸"
        / "第三层目录"
    )
    _image(root / "photo.png")
    context = bootstrap(home, console_log=False)
    context.library.add_root("images", root)
    context.library.scan()
    window = MainWindow(context)
    window.resize(1120, 680)
    window.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(window) is True
        window._nav_buttons["images"].click()
        qapp.processEvents()
        photo_row = next(
            row
            for row, item in enumerate(window._image_page._grid_model.items())
            if item.name == "photo.png"
        )
        window._image_page.grid.setCurrentIndex(window._image_page._grid_model.index(photo_row, 0))
        qapp.processEvents()
        root_label = window._detail_values["root"]
        assert root_label.__class__.__name__ == "ElidedLabel"
        assert root_label.text() == str(root)
        assert root_label.toolTip() == str(root / "photo.png")
        detail_scroll = window._detail_stack.widget(1)
        detail_page = detail_scroll.widget()
        assert detail_page.minimumSizeHint().width() <= detail_scroll.viewport().width()
        for button in window._detail_panel.findChildren(QPushButton):
            if button.isVisible():
                left = button.mapTo(window._detail_panel, button.rect().topLeft()).x()
                assert left + button.width() <= window._detail_panel.width()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
