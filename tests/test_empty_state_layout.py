from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from media_library.app import bootstrap
from media_library.ui.dialog_scaffold import WrappedLabel
from media_library.ui.main_window import MainWindow


def test_wrapped_label_is_measured_at_its_capped_width(qapp) -> None:
    """A capped helper label must not be measured at the layout's wider width.

    Qt box layouts ask word-wrapped labels for their height at the layout
    width; a plain QLabel capped to 640 px then reserves fewer lines than it
    renders and clips the copy at the top and bottom (Settings -> About on a
    150 % Windows display). WrappedLabel clamps heightForWidth to its cap.
    """
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    label = WrappedLabel("", host)
    layout.addWidget(label)
    host.resize(900, 600)
    host.show()
    qapp.processEvents()
    label.setText("很长的说明文字用于验证换行高度与上限宽度保持一致" * 10)
    qapp.processEvents()

    assert label.width() == 640
    assert label.maximumWidth() == 640
    assert label.heightForWidth(900) == label.heightForWidth(640)
    assert label.height() >= label.heightForWidth(label.width())

    # Narrower layouts measure the narrower width they really grant.
    host.resize(420, 600)
    qapp.processEvents()
    assert label.width() < 640
    assert label.height() >= label.heightForWidth(label.width())
    host.close()
    host.deleteLater()
    qapp.processEvents()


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

        window._nav_buttons["videos"].click()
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
