"""Pixel checks for EndfieldStyle keyboard focus and trace-colour painting.

Options are built by hand and painted into an offscreen QImage, the same
approach as the combo rendering checks in tests/test_window_chrome.py.  That
keeps the keyboard-focus assertions deterministic: no window activation or
real keyboard input is required.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import (
    QStyle,
    QStyleOption,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStyleOptionProgressBar,
    QStyleOptionSlider,
    QStyleOptionToolButton,
    QWidget,
)

from media_library.ui.endfield import token_color
from media_library.ui.endfield_style import EndfieldStyle

LIGHT = "default"
DARK = "dark"
SF = QStyle.StateFlag
PE = QStyle.PrimitiveElement
CE = QStyle.ControlElement
CC = QStyle.ComplexControl
SC = QStyle.SubControl


def _widget(theme: str, object_name: str = "") -> QWidget:
    widget = QWidget()
    widget.setProperty("endfieldTheme", theme)
    if object_name:
        widget.setObjectName(object_name)
    return widget


def _token(theme: str, key: str) -> QColor:
    return QColor(token_color(key, theme))


def _paint(width: int, height: int, draw: Callable[[QPainter], None]) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    try:
        draw(painter)
    finally:
        painter.end()
    return image


def _rgb_near(actual: QColor, expected: QColor, tolerance: int = 8) -> bool:
    return (
        actual.alpha() > 0
        and abs(actual.red() - expected.red()) <= tolerance
        and abs(actual.green() - expected.green()) <= tolerance
        and abs(actual.blue() - expected.blue()) <= tolerance
    )


def _count_near(image: QImage, color: QColor, tolerance: int = 8) -> int:
    return sum(
        _rgb_near(image.pixelColor(x, y), color, tolerance)
        for y in range(image.height())
        for x in range(image.width())
    )


def _changed_pixels(first: QImage, second: QImage) -> int:
    assert first.size() == second.size()
    return sum(
        first.pixelColor(x, y) != second.pixelColor(x, y)
        for y in range(first.height())
        for x in range(first.width())
    )


def _contrast_ratio(first: QColor, second: QColor) -> float:
    def luminance(color: QColor) -> float:
        def linear(value: float) -> float:
            if value <= 0.04045:
                return value / 12.92
            return ((value + 0.055) / 1.055) ** 2.4

        return (
            0.2126 * linear(color.redF())
            + 0.7152 * linear(color.greenF())
            + 0.0722 * linear(color.blueF())
        )

    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


@pytest.mark.parametrize(
    ("theme", "expected"),
    [(LIGHT, "#161616"), (DARK, "#FFFA00")],
    ids=["light-ink", "dark-yellow"],
)
def test_input_focus_underline_uses_trace_not_signal(qapp, theme: str, expected: str) -> None:
    style = EndfieldStyle()
    widget = _widget(theme)

    def frame(*, focused: bool) -> QImage:
        option = QStyleOption()
        option.rect = QRect(0, 0, 220, 36)
        option.state = SF.State_Enabled
        if focused:
            option.state |= SF.State_HasFocus
        return _paint(
            220,
            36,
            lambda painter: style.drawPrimitive(PE.PE_PanelLineEdit, option, painter, widget),
        )

    idle = frame(focused=False)
    focused = frame(focused=True)
    underline = focused.pixelColor(110, 34)
    assert underline == _token(theme, "trace")
    assert underline == QColor(expected)
    assert idle.pixelColor(110, 34) == _token(theme, "panel")
    assert _changed_pixels(idle, focused) > 200
    if theme == LIGHT:
        assert underline != _token(theme, "signal")
        assert _count_near(focused, _token(theme, "signal"), tolerance=2) == 0
    else:
        assert underline == _token(theme, "signal")


def _slider_option(*, focused: bool) -> QStyleOptionSlider:
    option = QStyleOptionSlider()
    option.rect = QRect(0, 0, 220, 24)
    option.orientation = Qt.Orientation.Horizontal
    option.minimum = 0
    option.maximum = 100
    option.sliderPosition = 60
    option.sliderValue = 60
    option.state = SF.State_Enabled
    if focused:
        option.state |= SF.State_HasFocus
    return option


def _render_slider(style: EndfieldStyle, widget: QWidget, *, focused: bool) -> QImage:
    option = _slider_option(focused=focused)
    return _paint(
        220,
        24,
        lambda painter: style.drawComplexControl(CC.CC_Slider, option, painter, widget),
    )


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_slider_track_uses_trace_and_focus_adds_keyline(qapp, theme: str) -> None:
    style = EndfieldStyle()
    widget = _widget(theme)
    geometry_option = _slider_option(focused=False)
    groove = style.subControlRect(CC.CC_Slider, geometry_option, SC.SC_SliderGroove, widget)
    handle = style.subControlRect(CC.CC_Slider, geometry_option, SC.SC_SliderHandle, widget)

    idle = _render_slider(style, widget, focused=False)
    fill_x = (groove.left() + handle.center().x()) // 2
    fill_pixel = idle.pixelColor(fill_x, groove.center().y())
    assert fill_pixel == _token(theme, "trace")
    assert idle.pixelColor(handle.center().x() + 30, groove.center().y()) == _token(theme, "chip")
    assert idle.pixelColor(handle.center().x(), groove.center().y()) == _token(theme, "ink")
    if theme == LIGHT:
        # The light theme's trace is ink.  The filled track must never be the
        # signal yellow that is effectively invisible on the light paper.
        assert fill_pixel == QColor("#161616")
        assert fill_pixel != _token(theme, "signal")

    focused = _render_slider(style, widget, focused=True)
    assert _changed_pixels(idle, focused) > 200
    assert idle.pixelColor(110, 3).alpha() == 0
    assert focused.pixelColor(110, 3) == _token(theme, "trace")
    assert focused.pixelColor(110, 20) == _token(theme, "trace")
    # Focus only adds the ring: the groove and handle paints are unchanged.
    assert focused.pixelColor(fill_x, groove.center().y()) == fill_pixel
    assert focused.pixelColor(handle.center().x(), groove.center().y()) == _token(theme, "ink")


PUSH_CASES = [
    pytest.param(LIGHT, None, "", "chip", "ink", id="light-idle"),
    pytest.param(DARK, None, "", "chip", "ink", id="dark-idle"),
    pytest.param(
        LIGHT, SF.State_MouseOver, "", "signal", "on_signal", id="light-hover-signal-fill"
    ),
    pytest.param(DARK, SF.State_MouseOver, "", "signal", "on_signal", id="dark-hover-signal-fill"),
    pytest.param(DARK, SF.State_On, "", "signal", "on_signal", id="dark-checked-signal-fill"),
    pytest.param(LIGHT, None, "primaryButton", "ink", "paper", id="light-primary"),
    pytest.param(DARK, None, "primaryButton", "ink", "paper", id="dark-primary"),
    pytest.param(LIGHT, SF.State_Sunken, "", "ink", "paper", id="light-pressed"),
    pytest.param(DARK, SF.State_Sunken, "", "ink", "paper", id="dark-pressed"),
]


@pytest.mark.parametrize(
    ("theme", "extra_state", "object_name", "fill_token", "ring_token"), PUSH_CASES
)
def test_push_button_focus_keyline_is_visible_on_every_fill(
    qapp,
    theme: str,
    extra_state: QStyle.StateFlag | None,
    object_name: str,
    fill_token: str,
    ring_token: str,
) -> None:
    style = EndfieldStyle()
    widget = _widget(theme, object_name)

    def frame(*, focused: bool) -> QImage:
        option = QStyleOptionButton()
        option.rect = QRect(0, 0, 160, 36)
        option.text = "OK"
        option.state = SF.State_Enabled
        if extra_state is not None:
            option.state |= extra_state
        if focused:
            option.state |= SF.State_HasFocus
        return _paint(
            160,
            36,
            lambda painter: style.drawControl(CE.CE_PushButton, option, painter, widget),
        )

    idle = frame(focused=False)
    focused = frame(focused=True)
    assert idle.pixelColor(80, 3) == _token(theme, fill_token)
    assert focused.pixelColor(80, 3) == _token(theme, ring_token)
    assert _changed_pixels(idle, focused) > 200
    # The keyline must stay readable on chip, ink, pressed and yellow fills.
    assert _contrast_ratio(_token(theme, ring_token), _token(theme, fill_token)) >= 3.0


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_combo_focus_adds_trace_underline_but_hover_does_not(qapp, theme: str) -> None:
    style = EndfieldStyle()
    widget = _widget(theme)

    def frame(state: QStyle.StateFlag) -> QImage:
        option = QStyleOptionComboBox()
        option.rect = QRect(0, 0, 220, 34)
        option.currentText = "Sample"
        option.state = state
        return _paint(
            220,
            34,
            lambda painter: style.drawComplexControl(CC.CC_ComboBox, option, painter, widget),
        )

    idle = frame(SF.State_Enabled)
    hovered = frame(SF.State_Enabled | SF.State_MouseOver)
    focused = frame(SF.State_Enabled | SF.State_HasFocus)
    assert idle.pixelColor(110, 32) == _token(theme, "panel")
    assert hovered.pixelColor(110, 32) == _token(theme, "panel")
    assert focused.pixelColor(110, 32) == _token(theme, "trace")
    assert hovered.pixelColor(110, 33) == _token(theme, "ink")
    assert _changed_pixels(idle, focused) > 200
    if theme == LIGHT:
        assert focused.pixelColor(110, 32) != _token(theme, "signal")
        assert _count_near(focused, _token(theme, "signal"), tolerance=2) == 0


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_check_label_focus_underline_uses_trace(qapp, theme: str) -> None:
    style = EndfieldStyle()
    widget = _widget(theme)

    def frame(*, focused: bool) -> QImage:
        option = QStyleOptionButton()
        option.rect = QRect(0, 0, 180, 26)
        option.text = "选项"
        option.state = SF.State_Enabled
        if focused:
            option.state |= SF.State_HasFocus
        return _paint(
            180,
            26,
            lambda painter: style.drawControl(CE.CE_CheckBox, option, painter, widget),
        )

    idle = frame(focused=False)
    focused = frame(focused=True)
    assert idle.pixelColor(140, 25).alpha() == 0
    assert focused.pixelColor(140, 25) == _token(theme, "trace")
    assert _changed_pixels(idle, focused) > 100


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_frame_focus_rect_brackets_use_trace(qapp, theme: str) -> None:
    style = EndfieldStyle()
    widget = _widget(theme)
    # Qt only asks for PE_FrameFocusRect while a control is focused, so the
    # option carries State_HasFocus here.
    option = QStyleOption()
    option.rect = QRect(0, 0, 120, 40)
    option.state = SF.State_HasFocus
    focused = _paint(
        120,
        40,
        lambda painter: style.drawPrimitive(PE.PE_FrameFocusRect, option, painter, widget),
    )
    brackets = focused.pixelColor(5, 1)
    assert _rgb_near(brackets, _token(theme, "trace"))
    assert brackets.alpha() > 100
    assert _count_near(focused, _token(theme, "trace")) > 40
    if theme == LIGHT:
        # Light-theme focus is ink, never the low-contrast signal yellow.
        assert brackets.alpha() > 0
        assert (brackets.red(), brackets.green(), brackets.blue()) == (0x16, 0x16, 0x16)
        assert _count_near(focused, _token(theme, "signal")) == 0
    else:
        # Dark-theme focus is the yellow trace; the light ink token is unused.
        assert (brackets.red(), brackets.green(), brackets.blue()) == (0xFF, 0xFA, 0x00)
        assert _count_near(focused, _token(theme, "ink")) == 0


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_frame_focus_rect_on_a_selected_row_uses_ink_on_signal(qapp, theme: str) -> None:
    """A selected row is filled signal; dark-theme trace (= signal) would vanish."""
    style = EndfieldStyle()
    widget = _widget(theme)
    option = QStyleOption()
    option.rect = QRect(0, 0, 120, 40)
    option.state = SF.State_HasFocus | SF.State_Selected
    image = _paint(
        120,
        40,
        lambda painter: style.drawPrimitive(PE.PE_FrameFocusRect, option, painter, widget),
    )
    brackets = image.pixelColor(5, 1)
    assert _rgb_near(brackets, _token(theme, "on_signal"))
    assert _count_near(image, _token(theme, "on_signal")) > 40
    if theme == DARK:
        assert _count_near(image, _token(theme, "trace")) == 0


TOOL_CASES = [
    pytest.param(LIGHT, None, "trace", id="light-idle"),
    pytest.param(DARK, None, "trace", id="dark-idle"),
    pytest.param(LIGHT, SF.State_MouseOver, "trace", id="light-hover"),
    pytest.param(DARK, SF.State_MouseOver, "trace", id="dark-hover"),
    pytest.param(LIGHT, SF.State_On, "trace", id="light-checked"),
    pytest.param(DARK, SF.State_On, "trace", id="dark-checked"),
]


@pytest.mark.parametrize(("theme", "extra_state", "ring_token"), TOOL_CASES)
def test_toolbutton_focus_keyline_stays_visible(
    qapp, theme: str, extra_state: QStyle.StateFlag | None, ring_token: str
) -> None:
    style = EndfieldStyle()
    widget = _widget(theme)

    def frame(*, focused: bool) -> QImage:
        option = QStyleOptionToolButton()
        option.rect = QRect(0, 0, 40, 34)
        option.state = SF.State_Enabled
        if extra_state is not None:
            option.state |= extra_state
        if focused:
            option.state |= SF.State_HasFocus
        return _paint(
            40,
            34,
            lambda painter: style.drawComplexControl(CC.CC_ToolButton, option, painter, widget),
        )

    idle = frame(focused=False)
    focused = frame(focused=True)
    assert focused.pixelColor(20, 3) == _token(theme, ring_token)
    assert focused.pixelColor(20, 30) == _token(theme, ring_token)
    assert idle.pixelColor(20, 3) != focused.pixelColor(20, 3)
    assert _changed_pixels(idle, focused) > 100


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_checked_toolbutton_keeps_its_icon_contrast_on_a_chip_fill(qapp, theme: str) -> None:
    """Active tool buttons mark themselves with a trace bar, never a yellow fill."""
    style = EndfieldStyle()
    widget = _widget(theme)
    option = QStyleOptionToolButton()
    option.rect = QRect(0, 0, 40, 34)
    option.state = SF.State_Enabled | SF.State_On
    image = _paint(
        40,
        34,
        lambda painter: style.drawComplexControl(CC.CC_ToolButton, option, painter, widget),
    )
    assert image.pixelColor(20, 5) == _token(theme, "chip")
    assert image.pixelColor(20, 10) == _token(theme, "chip")
    assert image.pixelColor(20, 20) == _token(theme, "chip")
    if theme == LIGHT:
        assert _count_near(image, _token(theme, "signal")) == 0
    trace = _token(theme, "trace")
    assert any(image.pixelColor(x, 31) == trace for x in range(8, 33)), (
        "active trace bar at the bottom edge is missing"
    )


def test_signal_fills_are_preserved(qapp) -> None:
    """Focus fixes must not turn checked/progress/button fills into trace."""
    style = EndfieldStyle()
    yellow = QColor("#FFFA00")

    def checked_indicator(widget: QWidget) -> QImage:
        indicator = QStyleOptionButton()
        indicator.rect = QRect(0, 0, 16, 16)
        indicator.state = SF.State_Enabled | SF.State_On
        return _paint(
            16,
            16,
            lambda painter: style.drawPrimitive(
                PE.PE_IndicatorCheckBox, indicator, painter, widget
            ),
        )

    def half_progress(widget: QWidget) -> QImage:
        progress = QStyleOptionProgressBar()
        progress.rect = QRect(0, 0, 120, 10)
        progress.minimum = 0
        progress.maximum = 100
        progress.progress = 50
        progress.state = SF.State_Enabled
        return _paint(
            120,
            10,
            lambda painter: style.drawControl(CE.CE_ProgressBarContents, progress, painter, widget),
        )

    def hovered_button(widget: QWidget) -> QImage:
        button = QStyleOptionButton()
        button.rect = QRect(0, 0, 160, 36)
        button.text = "OK"
        button.state = SF.State_Enabled | SF.State_MouseOver
        return _paint(
            160,
            36,
            lambda painter: style.drawControl(CE.CE_PushButton, button, painter, widget),
        )

    for theme in (LIGHT, DARK):
        widget = _widget(theme)
        assert checked_indicator(widget).pixelColor(6, 5) == yellow
        bar = half_progress(widget)
        assert bar.pixelColor(20, 5) == yellow
        assert bar.pixelColor(80, 5) == _token(theme, "chip")
        assert hovered_button(widget).pixelColor(20, 16) == yellow
