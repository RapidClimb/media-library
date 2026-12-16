from __future__ import annotations

from media_library.app import bootstrap
from media_library.ui.main_window import MainWindow


def test_empty_state_wrapped_copy_gets_full_height_and_width(qapp, tmp_path, wait_for_scan) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        window._nav_buttons["bookmarks"].click()
        qapp.processEvents()
        description = window._empty_description
        assert "不下载网页正文，也不创建文件夹。" in description.text()
        assert description.isHidden() is False
        # QLabel with an item alignment gets its sizeHint width and a stale
        # word-wrap height; the copy must use the card width and show all lines.
        assert description.width() >= 300
        assert description.height() >= description.heightForWidth(description.width())
        assert description.height() >= description.sizeHint().height()

        window._nav_buttons["images"].click()
        qapp.processEvents()
        roots = window._empty_roots
        assert str(tmp_path) in roots.text()
        assert roots.isHidden() is False
        assert roots.width() >= 300
        assert roots.height() >= roots.heightForWidth(roots.width())
        assert "扫描媒体库" in description.text()
        assert description.height() >= description.heightForWidth(description.width())

        # A larger window lets the copy expand up to its 580px cap without a
        # stale, previously clipped height surviving the navigation.
        window.resize(1440, 900)
        qapp.processEvents()
        assert description.width() <= 580 and description.width() >= 500
        assert description.height() >= description.heightForWidth(description.width())

        window._nav_buttons["bookmarks"].click()
        qapp.processEvents()
        assert "不下载网页正文，也不创建文件夹。" in description.text()
        assert description.height() >= description.heightForWidth(description.width())
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
