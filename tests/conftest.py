from __future__ import annotations

import gc
import os
import time
from pathlib import Path

# Must be set before Qt creates a QGuiApplication; keeps tests off the desktop.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Unit tests never contact DLsite; new metadata tests inject a fake client explicitly.
os.environ.setdefault("MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE", "1")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from media_library import credentials
from media_library.library import LibraryError, VolumeIdentity
from media_library.ui.theme import apply_app_style


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    apply_app_style(app)
    yield app


@pytest.fixture(autouse=True)
def memory_credential_store(monkeypatch):
    """Keep tests off the developer's real Windows Credential Manager."""
    store = credentials.MemoryCredentialStore()
    monkeypatch.setattr(credentials, "default_credential_store", lambda: store)
    return store


@pytest.fixture(autouse=True)
def _flush_deferred_deletes():
    """Complete deleteLater() after each test.

    ``processEvents()`` alone does not dispatch DeferredDelete events posted
    from the same event-loop level, so closed test windows otherwise stay
    alive for the whole session; after ~950 UI tests the accumulated widgets
    exhaust Qt's offscreen font database (Latin glyphs fall back to tofu).
    """
    yield
    app = QApplication.instance()
    if app is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        # Tests that forget deleteLater() leave hidden top-level windows
        # behind.  Reap them so they cannot hold fonts and pixmaps for the
        # rest of the session; visible module-scoped windows are preserved.
        # Popups owned by a parent (QMenu like toolsMenu / continueMenu and
        # combo-box popup frames) are also "top-level" to Qt, but deleting
        # them invalidates the live window's actions (RV-17 run): only reap
        # windows without a parent widget.
        for widget in app.topLevelWidgets():
            if not widget.isVisible() and widget.parentWidget() is None:
                widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    gc.collect()


class FakeVolumeResolver:
    """In-memory volume table for testing offline and drive-letter changes."""

    def __init__(self, mounts: dict[str, Path] | None = None) -> None:
        self.mounts: dict[str, Path] = {
            serial: Path(mount) for serial, mount in (mounts or {}).items()
        }

    def register(self, serial: str, mount: Path) -> None:
        self.mounts[serial] = Path(mount)

    def remove(self, serial: str) -> None:
        self.mounts.pop(serial, None)

    def identify(self, path: Path) -> VolumeIdentity:
        resolved = Path(path).resolve()
        for serial, mount in self.mounts.items():
            mount_path = Path(mount).resolve()
            try:
                relative = resolved.relative_to(mount_path)
            except ValueError:
                continue
            relative_text = "" if relative == Path(".") else relative.as_posix()
            return VolumeIdentity(
                serial=serial, label=f"Fake {serial}", relative_path=relative_text
            )
        raise LibraryError(f"No fake volume is registered for {resolved}")

    def locate(self, volume_serial: str, fallback_path: Path) -> Path | None:
        del fallback_path
        mount = self.mounts.get(volume_serial)
        return Path(mount) if mount is not None else None


@pytest.fixture
def resolver_class():
    return FakeVolumeResolver


@pytest.fixture
def wait_for_scan(qapp):
    def _wait(window, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            qapp.processEvents()
            if window._scan_started_once and not window._scanning:
                qapp.processEvents()
                return True
            time.sleep(0.01)
        return False

    return _wait
