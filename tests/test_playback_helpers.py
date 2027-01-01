from __future__ import annotations

from media_library.ui.formatting import format_clock


def test_format_clock() -> None:
    assert format_clock(None) == "--:--"
    assert format_clock(0) == "00:00"
    assert format_clock(7.9) == "00:07"
    assert format_clock(61.2) == "01:01"
    assert format_clock(3661.0) == "1:01:01"
    assert format_clock(-3) == "00:00"
