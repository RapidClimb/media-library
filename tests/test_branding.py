from __future__ import annotations

from PySide6.QtCore import QSize

from media_library.ui import branding
from media_library.ui.branding import BRAND_MARK_SIZE, BrandMark, make_app_icon


def test_catgirl_branding_assets_are_used(qapp) -> None:
    assert branding.APP_ICON_FILE.is_file()
    assert branding.BRAND_MARK_FILE.is_file()
    icon = make_app_icon()
    assert not icon.isNull()
    sizes = {size.width() for size in icon.availableSizes()}
    assert {16, 24, 32, 48, 64, 128, 256} <= sizes

    mark = BrandMark()
    # The top-left brand mark uses the transparent artwork at 48x48, uncropped.
    assert BRAND_MARK_SIZE == 48
    assert mark.size() == QSize(48, 48)
    assert not mark._pixmap.isNull()
    assert mark._pixmap.width() == mark._pixmap.height()
