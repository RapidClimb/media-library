"""Small mechanical motion helpers and the reduced-motion policy.

Motion is limited to direct responses to a user action or a state change:
short wipes, a selected-row shift and similar transitions. Nothing loops for
decoration. When Windows asks for reduced motion (SPI_GETCLIENTAREAANIMATION)
or ``MEDIA_LIBRARY_REDUCE_MOTION`` is set to 1/true/yes, every animation is
skipped and widgets jump straight to the final state.
"""

from __future__ import annotations

import ctypes
import os
import sys

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QPropertyAnimation, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from .features.theme import DEFAULT_THEME_MOTION

ROW_MS = DEFAULT_THEME_MOTION.row_ms
WIPE_MS = DEFAULT_THEME_MOTION.wipe_ms
EXIT_RATIO = DEFAULT_THEME_MOTION.exit_ratio
PAGE_MS = DEFAULT_THEME_MOTION.page_ms
MOTION_CURVE_CONTROL1 = DEFAULT_THEME_MOTION.curve_control1
MOTION_CURVE_CONTROL2 = DEFAULT_THEME_MOTION.curve_control2
FADE_FROM = DEFAULT_THEME_MOTION.fade_from
EXIT_MIN_MS = DEFAULT_THEME_MOTION.exit_min_ms

_SPI_GETCLIENTAREAANIMATION = 0x1042


def _env_reduce_motion() -> bool | None:
    raw = os.environ.get("MEDIA_LIBRARY_REDUCE_MOTION", "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return None


def reduce_motion_requested() -> bool:
    """Return True when animations should be disabled.

    An explicit environment override exists for tests and for users who want
    to force motion off. Otherwise the Windows client-area animation setting
    is consulted; non-Windows platforms and API failures keep animations on.
    """
    override = _env_reduce_motion()
    if override is not None:
        return override
    if sys.platform != "win32":
        return False
    try:
        from ctypes import wintypes

        enabled = wintypes.BOOL()
        ok = ctypes.windll.user32.SystemParametersInfoW(
            _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
        )
    except AttributeError, OSError, ValueError:
        return False
    return bool(ok) and not bool(enabled.value)


def animations_enabled() -> bool:
    """Shorthand for ``not reduce_motion_requested()``."""
    return not reduce_motion_requested()


def _bezier_curve(control1: tuple[float, float], control2: tuple[float, float]) -> QEasingCurve:
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(*control1), QPointF(*control2), QPointF(1.0, 1.0))
    return curve


def mech_curve() -> QEasingCurve:
    """Starts slow, stops hard: wipes, fills, tabs and every exit."""
    return _bezier_curve(MOTION_CURVE_CONTROL1, MOTION_CURVE_CONTROL2)


def exit_duration(duration_ms: int) -> int:
    """An exit lasts roughly two thirds of its entrance."""
    return max(EXIT_MIN_MS, int(round(duration_ms * EXIT_RATIO)))


def make_animation(
    parent: QObject,
    *,
    start: float = 0.0,
    end: float = 1.0,
    duration_ms: int,
    curve: QEasingCurve | None = None,
) -> QVariantAnimation:
    animation = QVariantAnimation(parent)
    animation.setStartValue(float(start))
    animation.setEndValue(float(end))
    animation.setDuration(max(0, int(duration_ms)))
    animation.setEasingCurve(curve if curve is not None else mech_curve())
    return animation


def fade_in(widget: QWidget, duration_ms: int = PAGE_MS) -> QPropertyAnimation | None:
    """Briefly fade page content in when motion is allowed.

    Large grids are never animated item-by-item: this is one effect on the
    page container. Reduced motion jumps directly to fully opaque.
    """
    if not animations_enabled():
        effect = widget.graphicsEffect()
        if isinstance(effect, QGraphicsOpacityEffect):
            effect.setOpacity(1.0)
        return None
    effect = widget.graphicsEffect()
    if not isinstance(effect, QGraphicsOpacityEffect):
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
    effect.setOpacity(FADE_FROM)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(max(0, int(duration_ms)))
    animation.setStartValue(FADE_FROM)
    animation.setEndValue(1.0)
    animation.setEasingCurve(mech_curve())
    animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    return animation


__all__ = [
    "EXIT_MIN_MS",
    "EXIT_RATIO",
    "FADE_FROM",
    "MOTION_CURVE_CONTROL1",
    "MOTION_CURVE_CONTROL2",
    "ROW_MS",
    "WIPE_MS",
    "PAGE_MS",
    "animations_enabled",
    "exit_duration",
    "fade_in",
    "make_animation",
    "mech_curve",
    "reduce_motion_requested",
]
