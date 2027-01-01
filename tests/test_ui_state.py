from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from media_library.app import bootstrap
from media_library.ui import main_window_session as session_module
from media_library.ui.main_window import MainWindow
from media_library.ui_state import (
    UI_STATE_SCHEMA_VERSION,
    UiState,
    UiStateStore,
    WindowState,
    clamp_window_geometry,
)


class FakeScreen:
    def __init__(self, name: str, geometry: QRect) -> None:
        self._name = name
        self._geometry = geometry

    def name(self) -> str:
        return self._name

    def availableGeometry(self) -> QRect:  # Qt API
        return self._geometry


def _state(
    *,
    x: int = 120,
    y: int = 90,
    width: int = 1400,
    height: int = 880,
    maximized: bool = False,
    screen: str = "FakeScreen",
    collapsed: bool = False,
) -> UiState:
    return UiState(
        window=WindowState(
            x=x, y=y, width=width, height=height, maximized=maximized, screen=screen
        ),
        detail_panel_collapsed=collapsed,
    )


def test_ui_state_round_trips_and_clears(tmp_path: Path) -> None:
    path = tmp_path / "data" / "ui_state.json"
    store = UiStateStore(path)
    state = _state(collapsed=True)
    assert store.save(state) is True
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw == {
        "schema_version": UI_STATE_SCHEMA_VERSION,
        "window": {
            "x": 120,
            "y": 90,
            "width": 1400,
            "height": 880,
            "maximized": False,
            "screen": "FakeScreen",
        },
        "detail_panel_collapsed": True,
        "categories": {},
    }
    assert store.load() == state
    assert store.clear() is True
    assert not path.exists()
    assert store.load() is None


def test_ui_state_rejects_corrupt_unknown_and_invalid_files(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    store = UiStateStore(path)
    path.write_text("{not json", encoding="utf-8")
    assert store.load() is None
    assert store.last_error == "read"
    assert store.save(_state()) is True
    backups = list(tmp_path.glob("ui_state.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"
    path.write_text('{"schema_version": 99, "window": {}}', encoding="utf-8")
    assert store.load() is None
    assert store.last_error == "version"
    path.write_text(
        json.dumps(
            {
                "schema_version": UI_STATE_SCHEMA_VERSION,
                "window": {
                    "x": 0,
                    "y": 0,
                    "width": 0,
                    "height": 800,
                    "maximized": False,
                    "screen": "",
                },
            }
        ),
        encoding="utf-8",
    )
    assert store.load() is None
    assert store.last_error == "invalid"
    path.write_text(
        json.dumps(
            {
                "schema_version": UI_STATE_SCHEMA_VERSION,
                "window": {"x": "0", "y": 0, "width": 800, "height": 800, "maximized": False},
            }
        ),
        encoding="utf-8",
    )
    assert store.load() is None
    path.write_text(
        json.dumps(
            {
                "schema_version": UI_STATE_SCHEMA_VERSION,
                "window": {
                    "x": 0,
                    "y": 0,
                    "width": 800,
                    "height": 800,
                    "maximized": "yes",
                },
            }
        ),
        encoding="utf-8",
    )
    assert store.load() is None


def test_ui_state_write_failure_is_non_fatal(tmp_path: Path, monkeypatch) -> None:
    store = UiStateStore(tmp_path / "ui_state.json")

    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("media_library.ui_state.write_json_atomic", fail)
    assert store.save(_state()) is False
    assert store.last_error == "write"


def test_clamp_window_geometry_keeps_windows_visible() -> None:
    available = (0, 0, 1920, 1080)
    clamped = clamp_window_geometry(WindowState(x=9000, y=9000, width=900, height=500), available)
    assert (clamped.width, clamped.height) == (1120, 680)
    assert (clamped.x, clamped.y) == (1920 - 1120, 1080 - 680)

    negative = clamp_window_geometry(WindowState(x=-2000, y=-40, width=1400, height=900), available)
    assert (negative.x, negative.y, negative.width, negative.height) == (0, 0, 1400, 900)

    oversized = clamp_window_geometry(WindowState(x=10, y=10, width=3000, height=2000), available)
    assert (oversized.x, oversized.y, oversized.width, oversized.height) == (0, 0, 1920, 1080)

    # A secondary monitor may start at negative coordinates.
    secondary = (-1920, 0, 1920, 1080)
    on_secondary = clamp_window_geometry(
        WindowState(x=-1800, y=100, width=1400, height=900), secondary
    )
    assert (on_secondary.x, on_secondary.width) == (-1800, 1400)
    off_secondary = clamp_window_geometry(
        WindowState(x=-500, y=100, width=1400, height=900), secondary
    )
    assert off_secondary.x == -1400


def test_window_restores_clamped_state_and_saves_on_close(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    saved = _state(x=5000, y=5000, width=900, height=600, screen="FakeScreen", collapsed=True)
    UiStateStore(home / "data" / "ui_state.json").save(saved)

    fake = FakeScreen("FakeScreen", QRect(100, 50, 1600, 900))
    monkeypatch.setattr(session_module.QGuiApplication, "screens", staticmethod(lambda: [fake]))
    monkeypatch.setattr(session_module.QGuiApplication, "primaryScreen", staticmethod(lambda: fake))

    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    geometry = window.geometry()
    assert (geometry.x(), geometry.y(), geometry.width(), geometry.height()) == (
        578,
        268,
        1120,
        680,
    )
    assert QRect(100, 50, 1600, 900).contains(window.frameGeometry())
    assert window._detail_collapsed is True
    assert window._detail_panel.isVisible() is False
    assert window._search_input.text() == ""
    assert window._list_view.selectionModel().selectedIndexes() == []

    window.close()
    qapp.processEvents()
    stored = UiStateStore(home / "data" / "ui_state.json").load()
    assert stored is not None
    assert stored.detail_panel_collapsed is True
    assert stored.window.width >= 1120 and stored.window.height >= 680


def test_window_restores_maximized_and_falls_back_to_primary_screen(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    UiStateStore(home / "data" / "ui_state.json").save(
        _state(x=10, y=10, width=1400, height=880, maximized=True, screen="Unplugged")
    )
    primary = FakeScreen("Primary", QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(session_module.QGuiApplication, "screens", staticmethod(lambda: [primary]))
    monkeypatch.setattr(
        session_module.QGuiApplication, "primaryScreen", staticmethod(lambda: primary)
    )
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    assert window.isMaximized() is True
    window.close()
    qapp.processEvents()


def test_disabling_remember_window_state_clears_file_and_defaults(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    # Persist the switch off and leave a stale state file to be cleaned on start.
    from dataclasses import replace

    context.settings_store.save(replace(context.settings, remember_window_state=False))
    stale = UiStateStore(home / "data" / "ui_state.json")
    stale.save(_state())
    primary = FakeScreen("Primary", QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(session_module.QGuiApplication, "screens", staticmethod(lambda: [primary]))
    monkeypatch.setattr(
        session_module.QGuiApplication, "primaryScreen", staticmethod(lambda: primary)
    )
    window = MainWindow(bootstrap(home, console_log=False))
    # Keep the pre-show centering from _restore_session_state; on Windows the
    # first showEvent would otherwise re-centre against the real offscreen screen.
    window._screen_centered_on_show = True
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    assert not (home / "data" / "ui_state.json").exists()
    assert window.geometry().size().width() == 1380
    assert window.geometry().size().height() == 860
    center = window.geometry().center()
    available_center = QRect(0, 0, 1920, 1080).center()
    assert abs(center.x() - available_center.x()) <= 4
    assert abs(center.y() - available_center.y()) <= 4
    assert QRect(0, 0, 1920, 1080).contains(window.frameGeometry())

    window.set_remember_window_state(True)
    assert (home / "data" / "ui_state.json").exists()
    window.set_remember_window_state(False)
    assert not (home / "data" / "ui_state.json").exists()
    window.close()
    qapp.processEvents()
    assert (home / "data" / "config.json").exists()
    assert QApplication.instance() is qapp
