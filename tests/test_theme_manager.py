"""U12: ThemeManager broadcasts theme changes with weak lifecycle hooks."""

from __future__ import annotations

import gc
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtWidgets import QApplication

from media_library.app import bootstrap
from media_library.i18n import Translator
from media_library.ui.features.shell.app_shell import AppShell
from media_library.ui.main_window import MainWindow
from media_library.ui.theme import (
    ThemeManager,
    active_theme,
    endfield_card_palette,
    set_active_theme,
    theme_manager,
    token_color,
)


class Recorder:
    def __init__(self) -> None:
        self.calls = 0

    def apply_theme(self) -> None:
        self.calls += 1


class FailingRecorder:
    def apply_theme(self) -> None:
        raise RuntimeError("listener failure")


class ThemeWidget(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def apply_theme(self) -> None:
        self.calls += 1


class SpyShell(AppShell):
    calls: list[str] = []

    def apply_theme(self) -> None:
        type(self).calls.append(self.objectName() or "shell")
        super().apply_theme()


def test_theme_manager_single_entry_validates_and_emits() -> None:
    manager = ThemeManager()
    events: list[str] = []
    manager.theme_changed.connect(events.append)
    recorder = Recorder()
    manager.register(recorder)

    assert manager.current == "default"
    assert manager.current_spec.name == "default"
    assert manager.set_theme("dark") is True
    assert manager.current == "dark"
    assert manager.current_spec.name == "dark"
    assert events == ["dark"]
    assert recorder.calls == 1

    assert manager.set_theme("dark") is False
    assert events == ["dark", "dark"]
    assert recorder.calls == 2

    assert manager.set_theme("missing") is True
    assert manager.current == "default"
    assert events == ["dark", "dark", "default"]


def test_theme_manager_disposer_weak_listener_and_destroyed_qobject(qapp) -> None:
    manager = ThemeManager()
    recorder = Recorder()
    dispose = manager.register(recorder)
    manager.set_theme("dark")
    assert recorder.calls == 1
    dispose()
    manager.set_theme("default")
    assert recorder.calls == 1

    weak = Recorder()
    manager.register(weak)
    del weak
    gc.collect()
    manager.set_theme("dark")

    widget = ThemeWidget()
    manager.register(widget)
    manager.set_theme("default")
    assert widget.calls == 1
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert manager.set_theme("dark") is True


def test_theme_manager_cache_invalidation_and_listener_failure_isolation(caplog) -> None:
    invalidations: list[int] = []
    events: list[str] = []
    manager = ThemeManager(cache_invalidator=lambda: invalidations.append(1))
    manager.theme_changed.connect(events.append)
    failing = FailingRecorder()
    manager.register(failing)
    healthy = Recorder()
    manager.register(healthy)

    with caplog.at_level("ERROR"):
        assert manager.set_theme("dark") is True
    assert manager.current == "dark"
    assert events == ["dark"]
    assert healthy.calls == 1
    assert len(invalidations) == 1
    assert "Theme listener" in caplog.text

    manager.shutdown()
    manager.set_theme("default")
    assert healthy.calls == 1
    assert len(invalidations) == 2


def test_old_theme_api_uses_manager_and_invalidates_card_palette_cache() -> None:
    previous = active_theme()
    try:
        set_active_theme("default")
        cached_dark = endfield_card_palette("dark")
        assert theme_manager.current == active_theme() == "default"
        set_active_theme("dark")
        assert active_theme() == "dark"
        assert theme_manager.current_spec.name == "dark"
        assert endfield_card_palette("dark") is not cached_dark
        assert token_color("paper", "default") == "#F3F1EA"
        assert token_color("paper", "dark") != token_color("paper", "default")
        set_active_theme("not-a-theme")
        assert active_theme() == "default"
    finally:
        set_active_theme(previous)


def test_app_shell_registers_and_unregisters_with_theme_manager(qapp) -> None:
    previous = active_theme()
    try:
        set_active_theme("default")
        translator = Translator("zh_CN")
        SpyShell.calls.clear()
        shell = SpyShell(translator=translator, shell_object_name="testShell")
        shell.show()
        set_active_theme("dark")
        assert SpyShell.calls == ["testShell"]
        shell.dispose()
        set_active_theme("default")
        assert SpyShell.calls == ["testShell"]
        shell.close()
        shell.deleteLater()
        qapp.processEvents()
    finally:
        set_active_theme(previous)


def test_main_window_close_unregisters_theme_listener(qapp, tmp_path: Path, wait_for_scan) -> None:
    previous = active_theme()
    window = None
    try:
        context = bootstrap(tmp_path / "home", console_log=False)
        window = MainWindow(context)
        window.show()
        qapp.processEvents()
        assert wait_for_scan(window) is True
        events: list[str] = []
        theme_manager.theme_changed.connect(events.append)
        assert window.set_theme("dark") is True
        qapp.processEvents()
        assert events[-1] == "dark"
        assert active_theme() == "dark"
        assert QApplication.instance() is qapp
        assert window.minimumWidth() == 1120
        window.close()
        qapp.processEvents()
        count_after_close = theme_manager.registered_count
        set_active_theme("default")
        set_active_theme("dark")
        assert theme_manager.registered_count <= count_after_close
    finally:
        if window is not None:
            window.close()
            window.deleteLater()
            qapp.processEvents()
        set_active_theme(previous)
