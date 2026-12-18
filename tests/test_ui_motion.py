"""Reduced-motion policy and the ChamferButton hover wipe.

Animations are stepped with ``setCurrentTime`` so the assertions do not depend
on wall-clock timing under the offscreen Qt platform.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from PySide6.QtCore import QAbstractAnimation, QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from media_library.ui import motion
from media_library.ui.endfield_widgets import ChamferButton, VideoSurface
from media_library.ui.paint_kit import widget_token


@pytest.fixture
def reduce_motion_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", "0")


@pytest.fixture
def make_button(qapp: QApplication) -> Iterator[Callable[..., ChamferButton]]:
    created: list[ChamferButton] = []

    def make(object_name: str, text: str = "HOVER TEST") -> ChamferButton:
        button = ChamferButton(text)
        button.setObjectName(object_name)
        button.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        button.resize(button.sizeHint())
        created.append(button)
        return button

    try:
        yield make
    finally:
        for button in created:
            button._wipe_animation.stop()
            button.close()
            button.deleteLater()
        qapp.processEvents()


def _render(button: ChamferButton) -> QImage:
    image = QImage(button.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    button.render(image)
    return image


def _enter(button: ChamferButton) -> None:
    point = QPointF(1.0, 1.0)
    button.enterEvent(QEnterEvent(point, point, point))


def _luma(color: QColor) -> float:
    return 0.2126 * color.red() + 0.7152 * color.green() + 0.0722 * color.blue()


def _wipe_extent(image: QImage, signal: QColor) -> int:
    """Return how many pixel columns the signal wipe covers on a text-free row."""
    columns = [x for x in range(image.width()) if image.pixelColor(x, 4) == signal]
    assert columns
    assert columns[0] <= 3, "the wipe must start at the left edge"
    assert columns == list(range(columns[0], columns[-1] + 1))
    return columns[-1] + 1


def _band_lumas(
    image: QImage, x_start: int, x_end: int, *, y_start: int, y_end: int
) -> list[float]:
    return [
        _luma(image.pixelColor(x, y)) for x in range(x_start, x_end) for y in range(y_start, y_end)
    ]


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_reduce_motion_env_turns_animations_off(monkeypatch, value):
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", value)
    assert motion.reduce_motion_requested() is True
    assert motion.animations_enabled() is False


@pytest.mark.parametrize("value", ["0", "false", "no", "off"])
def test_reduce_motion_env_can_keep_animations_on(monkeypatch, value):
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", value)
    assert motion.reduce_motion_requested() is False
    assert motion.animations_enabled() is True


def test_reduce_motion_without_override_follows_the_platform(monkeypatch):
    monkeypatch.delenv("MEDIA_LIBRARY_REDUCE_MOTION", raising=False)
    monkeypatch.setattr(motion.sys, "platform", "linux")
    assert motion.reduce_motion_requested() is False
    assert motion.animations_enabled() is True


@pytest.mark.parametrize(
    ("object_name", "rest_background"),
    [
        ("primaryButton", "ink"),
        ("secondaryButton", "chip"),
        ("miniButton", "chip"),
    ],
)
def test_hover_wipes_signal_in_from_the_left(
    qapp, reduce_motion_off, make_button, object_name, rest_background
):
    button = make_button(object_name)
    animation = button._wipe_animation
    assert animation.parent() is button
    signal = widget_token(button, "signal")
    rest_color = widget_token(button, rest_background)
    rest = _render(button)
    assert rest.pixelColor(6, 4) == rest_color
    assert rest.pixelColor(button.width() - 6, 4) == rest_color

    _enter(button)
    assert animation.state() == QAbstractAnimation.State.Running
    assert animation.duration() == motion.WIPE_MS

    animation.pause()
    animation.setCurrentTime(animation.duration() // 2)
    qapp.processEvents()
    progress = button._wipe_progress
    assert 0.05 < progress < 0.95
    mid = _render(button)
    assert mid.pixelColor(6, 4) == signal
    assert mid.pixelColor(button.width() - 6, 4) == rest_color
    extent = _wipe_extent(mid, signal)
    assert 0 < extent < button.width()
    expected_edge = 0.5 + (button.width() - 1.0) * progress
    assert extent == pytest.approx(expected_edge, abs=2.5)

    # The label keeps its contrast on both sides of the moving edge.
    top = button.height() // 4
    bottom = button.height() - top
    left = _band_lumas(mid, 4, int(expected_edge) - 2, y_start=top, y_end=bottom)
    right = _band_lumas(mid, int(expected_edge) + 3, button.width() - 4, y_start=top, y_end=bottom)
    assert min(left) < 90.0
    if object_name == "primaryButton":
        # The resting label is paper light, so it must still be light over ink.
        assert max(right) > 150.0
    else:
        # Secondary and mini keep their ink label on the paper chip side.
        assert min(right) < 90.0

    animation.resume()
    animation.setCurrentTime(animation.duration())
    qapp.processEvents()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert button._wipe_progress == 1.0
    hovered = _render(button)
    assert hovered.pixelColor(6, 4) == signal
    assert hovered.pixelColor(button.width() - 6, 4) == signal
    hover_band = _band_lumas(hovered, 4, button.width() - 4, y_start=top, y_end=bottom)
    assert min(hover_band) < 90.0

    button.leaveEvent(QEvent(QEvent.Type.Leave))
    assert animation.state() == QAbstractAnimation.State.Running
    assert animation.duration() == motion.exit_duration(motion.WIPE_MS)
    animation.setCurrentTime(animation.duration())
    qapp.processEvents()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert button._wipe_progress == 0.0
    assert _render(button) == rest


def test_reduce_motion_jumps_to_the_final_state_without_running_animation(
    qapp, monkeypatch, make_button
):
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", "true")
    button = make_button("secondaryButton")
    animation = button._wipe_animation
    signal = widget_token(button, "signal")
    rest = _render(button)

    _enter(button)
    qapp.processEvents()
    assert button._wipe_progress == 1.0
    assert animation.state() == QAbstractAnimation.State.Stopped
    hovered = _render(button)
    assert hovered.pixelColor(6, 4) == signal
    assert hovered.pixelColor(button.width() - 6, 4) == signal

    button.click()
    qapp.processEvents()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert _render(button) == hovered

    button.leaveEvent(QEvent(QEvent.Type.Leave))
    qapp.processEvents()
    assert button._wipe_progress == 0.0
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert _render(button) == rest


def test_disabled_button_drops_a_running_wipe_and_does_not_animate_hover(
    qapp, reduce_motion_off, make_button
):
    button = make_button("secondaryButton")
    animation = button._wipe_animation
    rest_color = widget_token(button, "chip")
    disabled_color = widget_token(button, "paper")

    _enter(button)
    animation.pause()
    animation.setCurrentTime(animation.duration() // 2)
    assert 0.05 < button._wipe_progress < 0.95

    button.setEnabled(False)
    qapp.processEvents()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert button._wipe_progress == 0.0
    assert _render(button).pixelColor(6, 4) == disabled_color

    _enter(button)
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert button._wipe_progress == 0.0

    button.setEnabled(True)
    assert _render(button).pixelColor(6, 4) == rest_color


def test_checked_secondary_stays_solid_signal_instead_of_wiping(
    qapp, reduce_motion_off, make_button
):
    button = make_button("secondaryButton")
    button.setCheckable(True)
    animation = button._wipe_animation
    signal = widget_token(button, "signal")

    button.setChecked(True)
    _enter(button)
    assert animation.state() == QAbstractAnimation.State.Stopped
    checked = _render(button)
    assert checked.pixelColor(6, 4) == signal
    assert checked.pixelColor(button.width() - 6, 4) == signal

    # A hover wipe that was already mid-flight is hidden under the checked face.
    button.setChecked(False)
    _enter(button)
    animation.pause()
    animation.setCurrentTime(animation.duration() // 2)
    assert 0.05 < button._wipe_progress < 0.95
    button.setChecked(True)
    assert animation.state() == QAbstractAnimation.State.Stopped
    checked = _render(button)
    assert checked.pixelColor(6, 4) == signal
    assert checked.pixelColor(button.width() - 6, 4) == signal


def test_reenabled_button_under_the_pointer_restores_the_hover_face(
    qapp, reduce_motion_off, make_button
):
    class HoverButton(ChamferButton):
        def underMouse(self) -> bool:  # noqa: N802 - Qt override
            return True

    button = HoverButton("HOVER TEST")
    button.setObjectName("secondaryButton")
    button.resize(button.sizeHint())
    button.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    try:
        button.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
        button._wipe_animation.pause()
        button._wipe_animation.setCurrentTime(button._wipe_animation.duration())
        assert button._wipe_progress == 1.0

        button.setEnabled(False)
        qapp.processEvents()
        assert button._wipe_progress == 0.0
        assert button._wipe_animation.state() == QAbstractAnimation.State.Stopped

        button.setEnabled(True)
        qapp.processEvents()
        # Re-enabling under the pointer starts the wipe again instead of
        # leaving a hovered button stuck on its resting face.
        assert button._wipe_animation.state() == QAbstractAnimation.State.Running
        assert button._wipe_animation.endValue() == 1.0
        button._wipe_animation.setCurrentTime(button._wipe_animation.duration())
        assert button._wipe_progress == 1.0
        assert _render(button).pixelColor(button.width() - 4, 4) == widget_token(button, "signal")
    finally:
        button._wipe_animation.stop()
        button.close()
        button.deleteLater()
        qapp.processEvents()


def test_mouse_click_on_checkable_button_settles_the_wipe_state(
    qapp, reduce_motion_off, make_button
):
    class HoverButton(ChamferButton):
        def underMouse(self) -> bool:  # noqa: N802 - Qt override
            return True

    button = HoverButton("HOVER TEST")
    button.setObjectName("secondaryButton")
    button.setCheckable(True)
    button.resize(button.sizeHint())
    button.show()
    qapp.processEvents()
    try:
        button.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
        button._wipe_animation.pause()
        button._wipe_animation.setCurrentTime(button._wipe_animation.duration() // 2)
        assert 0.05 < button._wipe_progress < 0.95

        QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
        qapp.processEvents()
        assert button.isChecked() is True
        assert button._wipe_animation.state() == QAbstractAnimation.State.Stopped
        # Sample an interior pixel away from the focus keyline (the clicked
        # button now has keyboard focus) and away from the centred label.
        interior = (8, button.height() // 2)
        assert _render(button).pixelColor(*interior) == widget_token(button, "signal")

        QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
        qapp.processEvents()
        assert button.isChecked() is False
        # The pointer is still over the button, so the resting face is the
        # yellow hover face (progress 1) rather than a stale mid-wipe value.
        assert button._wipe_progress == 1.0
        assert button._wipe_animation.state() == QAbstractAnimation.State.Stopped
    finally:
        button._wipe_animation.stop()
        button.close()
        button.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("object_name", ["themeChoiceButton", "navButton"])
def test_choice_and_nav_do_not_wipe(qapp, reduce_motion_off, make_button, object_name):
    button = make_button(object_name, "Option")
    animation = button._wipe_animation
    _enter(button)
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert button._wipe_progress == 0.0


def test_video_surface_paints_the_command_token(qapp):
    surface = VideoSurface()
    try:
        surface.resize(8, 8)
        image = QImage(surface.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        surface.render(image)
        assert image.pixelColor(4, 4) == widget_token(surface, "command")
    finally:
        surface.deleteLater()
        qapp.processEvents()
