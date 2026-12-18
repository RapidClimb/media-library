"""Palette cleanup regressions for the player surface and the roots dialog.

The product uses one accent (``signal``) and one set of theme tokens. These
tests keep the player's seek bar, its glyphs and the roots dialog's offline
row from drifting back to their old local amber / beige / grey literals.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtWidgets import QToolButton

from media_library.app import bootstrap
from media_library.ui import player_widgets
from media_library.ui.endfield import token_color
from media_library.ui.paint_kit import widget_theme, widget_token
from media_library.ui.player_widgets import SeekBar

UI_DIR = Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui"
CLEANED_FILES = ("player_widgets.py", "player_dialog.py", "roots_dialog.py")
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def _render(widget: SeekBar) -> QImage:
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    widget.render(image)
    return image


def _dark_seek_bar() -> SeekBar:
    bar = SeekBar()
    bar.setProperty("endfieldTheme", "dark")
    bar.resize(400, 22)
    bar.set_duration(100.0)
    bar.setValue(500)
    return bar


def test_player_and_roots_sources_use_tokens_instead_of_local_colors() -> None:
    for name in CLEANED_FILES:
        source = (UI_DIR / name).read_text(encoding="utf-8")
        assert HEX_COLOR.findall(source) == [], f"{name} still contains a local hex colour"
        assert "drawRoundedRect" not in source, f"{name} still paints rounded rectangles"
        assert "drawEllipse" not in source, f"{name} still paints an ellipse"

    widgets_source = (UI_DIR / "player_widgets.py").read_text(encoding="utf-8")
    assert "#e7b52f" not in widgets_source.lower()
    assert "231, 181, 47" not in widgets_source
    assert "QColor(231" not in widgets_source
    # The amber second accent constant is gone rather than merely renamed.
    assert "ACCENT" not in widgets_source
    assert player_widgets.ICON_COLOR == token_color("command_text", "dark")
    # Seekbar colours come from the shared per-widget theme lookup.
    for key in ("signal", "rule", "ink", "ink2"):
        assert f'widget_token(self, "{key}")' in widgets_source

    roots_source = (UI_DIR / "roots_dialog.py").read_text(encoding="utf-8")
    assert "#d8b37a" not in roots_source.lower()
    assert 'widget_token(self, "ink2")' in roots_source


def test_seekbar_dark_progress_is_signal_and_handle_is_a_square_ink_block(qapp) -> None:
    bar = _dark_seek_bar()
    image = _render(bar)
    assert widget_theme(bar) == "dark"

    signal = QColor(token_color("signal", "dark"))
    assert signal.name().lower() == "#fffa00"
    old_amber = QColor("#e7b52f")
    track = QColor(token_color("rule", "dark"))
    ink = QColor(token_color("ink", "dark"))

    # Elapsed portion is the single signal accent; the remainder stays muted.
    assert image.pixelColor(100, 11) == signal
    assert image.pixelColor(100, 11) != old_amber
    assert image.pixelColor(100, 10) == signal
    assert image.pixelColor(300, 11) == track
    # The fill runs from the left track edge up to the handle; the handle covers
    # its own six columns and the unelapsed track resumes right after it.
    assert image.pixelColor(6, 11) == signal
    assert image.pixelColor(196, 11) == signal
    assert image.pixelColor(197, 11) == ink
    assert image.pixelColor(203, 11) == track
    assert not any(
        image.pixelColor(x, y) == old_amber
        for y in range(image.height())
        for x in range(image.width())
    )

    # The handle is a solid 6 x 16 ink block: every row has the same full-width
    # run, so its silhouette cannot be a rounded capsule or an ellipse.
    handle = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y) == ink
    ]
    xs = sorted({x for x, _ in handle})
    ys = sorted({y for _, y in handle})
    assert len(xs) == 6 and len(ys) == 16
    assert xs == list(range(xs[0], xs[0] + 6))
    assert ys == list(range(ys[0], ys[0] + 16))
    assert len(handle) == 6 * 16
    for y in ys:
        assert [x for x, row_y in handle if row_y == y] == xs
    expected_left = round(bar.x_for_value(500) - bar.HANDLE_WIDTH / 2.0)
    assert xs == list(range(expected_left, expected_left + 6))
    bar.deleteLater()


def test_seekbar_disabled_state_drops_signal_for_muted_ink(qapp) -> None:
    bar = _dark_seek_bar()
    bar.setEnabled(False)
    image = _render(bar)

    signal = QColor(token_color("signal", "dark"))
    ink2 = QColor(token_color("ink2", "dark"))
    assert not any(
        image.pixelColor(x, y) == signal
        for y in range(image.height())
        for x in range(image.width())
    )
    # Elapsed fill and handle both fall back to the muted text token.
    assert image.pixelColor(100, 11) == ink2
    assert image.pixelColor(200, 4) == ink2
    bar.deleteLater()


def test_seekbar_hover_preview_blends_signal_and_uses_ink_tick(qapp) -> None:
    bar = _dark_seek_bar()
    bar._hover_value = 750
    image = _render(bar)

    signal = QColor(token_color("signal", "dark"))
    track = QColor(token_color("rule", "dark"))
    ink = QColor(token_color("ink", "dark"))
    preview = image.pixelColor(250, 11)
    # A translucent signal preview over the track: tinted, but not the solid fill.
    assert preview != track
    assert preview != signal
    assert preview.red() > preview.blue()
    tick_x = round(bar.x_for_value(750))
    assert image.pixelColor(tick_x, 4) == ink
    bar.deleteLater()


def test_player_icon_buttons_keep_dark_token_hierarchy(qapp) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    calls: list[tuple[str, int, str]] = []

    def record(name: str, size: int, color: str) -> QIcon:
        calls.append((name, size, color))
        return QIcon()

    fake_dialog = SimpleNamespace(_icon=record)
    primary = QToolButton()
    primary.setObjectName("playPauseButton")
    secondary = QToolButton()
    secondary.setObjectName("mediaButton")
    PlayerDialog._set_icon_button(fake_dialog, primary, "play", "播放")
    PlayerDialog._set_icon_button(fake_dialog, secondary, "stop", "停止")

    assert calls == [
        ("play", 26, token_color("ink", "dark")),
        ("stop", 20, token_color("ink2", "dark")),
    ]
    assert token_color("ink", "dark") != token_color("ink2", "dark")
    assert primary.text() == "播放"
    assert secondary.text() == "停止"


def test_roots_dialog_offline_row_uses_theme_muted_ink(qapp, tmp_path, resolver_class) -> None:
    from media_library.ui.roots_dialog import RootsDialog

    drive = tmp_path / "drive"
    home = drive / "home"
    resolver = resolver_class({"VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    dialog = RootsDialog(context.library, context.translator, initial_category="games")
    try:
        assert dialog._roots_list.count() == 1
        online_item = dialog._roots_list.item(0)
        assert online_item.foreground().style() == Qt.BrushStyle.NoBrush

        resolver.remove("VOL1")
        dialog._reload_roots()
        offline_item = dialog._roots_list.item(0)
        assert "离线" in offline_item.text()
        assert offline_item.foreground().color() == widget_token(dialog, "ink2")
        assert offline_item.foreground().color() != QColor("#d8b37a")
    finally:
        dialog.close()
        dialog.deleteLater()
