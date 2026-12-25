"""Custom-painted Endfield controls and chrome.

The application deliberately uses no Qt style sheets. These widgets paint the
shell: cut-corner buttons, the dark command rail, the telemetry strip, search
field, banners and painted surfaces. The widget hierarchy and click behaviour
stay ordinary Qt so accessibility, keyboard navigation and tests keep working.

Implementation lives in the cohesive sibling modules and is re-exported here
so existing imports stay stable.
"""

from __future__ import annotations

from .endfield_buttons import ChamferButton
from .endfield_chrome import (
    CommandRail,
    CornerPanel,
    EmptyCanvas,
    RailNote,
    SearchLineEdit,
    StarRating,
    TechBackdrop,
    ToneFrame,
)
from .endfield_labels import (
    AccentTitle,
    BadgeLabel,
    CoverLabel,
    ElidedLabel,
    ThemedFrame,
    VideoSurface,
)
from .endfield_telemetry import Hairline, SignalBar, TelemetryBar

# Compatibility re-exports: sibling modules import these paint helpers from here.
from .paint_kit import button_font as button_font
from .paint_kit import elide as elide
from .paint_kit import elide_middle as elide_middle
from .paint_kit import text_width as text_width

__all__ = [
    "AccentTitle",
    "BadgeLabel",
    "ChamferButton",
    "CommandRail",
    "CornerPanel",
    "CoverLabel",
    "EmptyCanvas",
    "ElidedLabel",
    "Hairline",
    "RailNote",
    "SearchLineEdit",
    "SignalBar",
    "StarRating",
    "TechBackdrop",
    "TelemetryBar",
    "ThemedFrame",
    "ToneFrame",
    "VideoSurface",
]
