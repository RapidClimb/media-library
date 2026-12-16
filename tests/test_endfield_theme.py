from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from media_library.ui.endfield import endfield_tokens
from media_library.ui.endfield_style import EndfieldStyle, endfield_palette
from media_library.ui.endfield_widgets import ChamferButton
from media_library.ui.theme import card_palette


def test_endfield_palettes_have_single_signal_and_paper_tokens() -> None:
    light = endfield_tokens("default")
    dark = endfield_tokens("dark")
    assert light["paper"] == "#F4F4F2"
    assert dark["paper"] == "#191919"
    assert light["signal"] == dark["signal"] == "#FFFA00"
    assert light["trace"] == "#161616" and dark["trace"] == "#FFFA00"
    assert light["on_signal"] == dark["on_signal"] == "#161616"
    assert light["paper"] != dark["paper"]


def test_card_palette_and_styles_use_endfield_tokens(qapp) -> None:
    light = card_palette("default")
    dark = card_palette("dark")
    assert light["selected_bg"] == "#FFFA00"
    assert light["title_selected"] == "#161616"
    assert dark["selected_bg"] == "#FFFA00"
    assert dark["card_bg"] == "#222222"
    assert isinstance(qapp.style(), EndfieldStyle)
    assert endfield_palette("default").window().color().name().upper() == "#F4F4F2"
    assert endfield_palette("dark").window().color().name().upper() == "#191919"


def test_saira_font_and_license_are_bundled() -> None:
    fonts = Path(__file__).resolve().parents[1] / "src" / "media_library" / "assets" / "fonts"
    assert (fonts / "Saira.ttf").is_file()
    assert (fonts / "Saira.ttf").stat().st_size > 100_000
    assert "SIL OPEN FONT LICENSE" in (fonts / "Saira-OFL.txt").read_text(encoding="utf-8")


def test_chamfer_button_paints_transparent_cut_corner(qapp) -> None:
    button = ChamferButton("扫描媒体库")
    button.setObjectName("primaryButton")
    button.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    button.resize(button.sizeHint())
    image = QImage(button.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    button.render(image)
    assert image.pixelColor(button.width() - 1, button.height() - 1).alpha() == 0
    assert image.pixelColor(button.width() // 2, button.height() // 2).alpha() > 0


def test_source_tree_has_no_qt_stylesheets() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "media_library"
    findings: list[str] = []
    for path in sorted(source.rglob("*.py")):
        content = path.read_text(encoding="utf-8")
        for marker in ("setStyleSheet(", "style_for(", "QStyleSheetStyle"):
            if marker in content:
                findings.append(f"{path.name}: {marker}")
    assert findings == []
