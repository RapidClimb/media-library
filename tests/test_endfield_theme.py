from __future__ import annotations

from pathlib import Path

from media_library.ui.endfield import endfield_tokens
from media_library.ui.theme import card_palette, style_for


def test_endfield_palettes_have_single_signal_and_paper_tokens() -> None:
    light = endfield_tokens("default")
    dark = endfield_tokens("dark")
    assert light["paper"] == "#F4F4F2"
    assert dark["paper"] == "#191919"
    assert light["signal"] == dark["signal"] == "#FFFA00"
    assert light["trace"] == "#161616" and dark["trace"] == "#FFFA00"
    assert light["on_signal"] == dark["on_signal"] == "#161616"
    assert light["paper"] != dark["paper"]


def test_card_palette_and_styles_use_endfield_tokens() -> None:
    light = card_palette("default")
    dark = card_palette("dark")
    assert light["selected_bg"] == "#FFFA00"
    assert light["title_selected"] == "#161616"
    assert dark["selected_bg"] == "#FFFA00"
    assert dark["card_bg"] == "#222222"
    assert "QFrame#signalStrip" in style_for("app", "default")
    assert "border-radius: 0px" in style_for("app", "default")
    assert "#191919" in style_for("app", "dark")


def test_saira_font_and_license_are_bundled() -> None:
    fonts = Path(__file__).resolve().parents[1] / "src" / "media_library" / "assets" / "fonts"
    assert (fonts / "Saira.ttf").is_file()
    assert (fonts / "Saira.ttf").stat().st_size > 100_000
    assert "SIL OPEN FONT LICENSE" in (fonts / "Saira-OFL.txt").read_text(encoding="utf-8")
