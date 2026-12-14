from __future__ import annotations

import os

# Must be set before Qt creates a QGuiApplication; keeps tests off the desktop.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from media_library.ui.theme import apply_app_style


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    apply_app_style(app)
    yield app
