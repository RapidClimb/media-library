"""Minimal gamepad polling for the full-screen game view.

PySide6 does not ship QtGamepad, so the Windows build reads XInput state via
``ctypes`` directly. The poller only exposes edge-triggered actions; when the
DLL or a controller is unavailable it silently returns no actions, keeping
keyboard and mouse navigation fully functional.
"""

from __future__ import annotations

import ctypes
import sys
from enum import StrEnum
from typing import Any, Protocol


class GamepadAction(StrEnum):
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    CONFIRM = "confirm"
    BACK = "back"


class GamepadPoller(Protocol):
    def poll(self) -> list[GamepadAction]: ...


_DPAD_UP = 0x0001
_DPAD_DOWN = 0x0002
_DPAD_LEFT = 0x0004
_DPAD_RIGHT = 0x0008
_BUTTON_A = 0x1000
_BUTTON_B = 0x2000
_STICK_THRESHOLD = 16000

_ACTION_BITS: tuple[tuple[GamepadAction, int], ...] = (
    (GamepadAction.UP, _DPAD_UP),
    (GamepadAction.DOWN, _DPAD_DOWN),
    (GamepadAction.LEFT, _DPAD_LEFT),
    (GamepadAction.RIGHT, _DPAD_RIGHT),
    (GamepadAction.CONFIRM, _BUTTON_A),
    (GamepadAction.BACK, _BUTTON_B),
)


class _XInputGamepad(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class _XInputState(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", ctypes.c_uint),
        ("Gamepad", _XInputGamepad),
    ]


def _load_xinput_get_state() -> Any:
    if sys.platform != "win32":
        return None
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is None:
        return None
    for library_name in ("xinput1_4.dll", "xinput1_3.dll", "XInput9_1_0.dll"):
        try:
            library = win_dll(library_name)
            function = library.XInputGetState
            function.argtypes = [ctypes.c_uint, ctypes.POINTER(_XInputState)]
            function.restype = ctypes.c_uint
            return function
        except (OSError, AttributeError):
            continue
    return None


class XInputGamepadPoller:
    """Polls controller 0 and emits edge-triggered menu actions."""

    def __init__(self, *, controller_index: int = 0) -> None:
        self._controller_index = int(controller_index)
        self._get_state = _load_xinput_get_state()
        self._previous_mask = 0

    @property
    def available(self) -> bool:
        return self._get_state is not None

    def read_mask(self) -> int:
        if self._get_state is None:
            return 0
        state = _XInputState()
        try:
            result = self._get_state(self._controller_index, ctypes.byref(state))
        except OSError:
            return 0
        if result != 0:
            return 0
        gamepad = state.Gamepad
        mask = int(gamepad.wButtons)
        if gamepad.sThumbLY >= _STICK_THRESHOLD:
            mask |= _DPAD_UP
        elif gamepad.sThumbLY <= -_STICK_THRESHOLD:
            mask |= _DPAD_DOWN
        if gamepad.sThumbLX <= -_STICK_THRESHOLD:
            mask |= _DPAD_LEFT
        elif gamepad.sThumbLX >= _STICK_THRESHOLD:
            mask |= _DPAD_RIGHT
        return mask

    def poll(self) -> list[GamepadAction]:
        mask = self.read_mask()
        newly_pressed = mask & ~self._previous_mask
        self._previous_mask = mask
        if not newly_pressed:
            return []
        return [action for action, bit in _ACTION_BITS if newly_pressed & bit]
