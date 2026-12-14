"""Dark, Steam-inspired palette and stylesheet for the desktop shell."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from .branding import make_app_icon

APP_STYLE = """
QWidget#root {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 #091119, stop:0.52 #0d1722, stop:1 #11212d);
}
QFrame#sidebar {
    background-color: #0d1621;
    border: none;
    border-right: 1px solid #1e2e3e;
}
QLabel#brandTitle {
    color: #f3f8fc;
    font-size: 18px;
    font-weight: 700;
}
QLabel#brandTagline {
    color: #8196ab;
    font-size: 11px;
}
QLabel#sectionLabel {
    color: #657d93;
    font-size: 10px;
    font-weight: 700;
    padding-left: 14px;
}
QPushButton#navButton {
    color: #9db0c4;
    background-color: transparent;
    border: none;
    border-radius: 10px;
    padding: 12px 14px;
    text-align: left;
    font-size: 14px;
    font-weight: 500;
}
QPushButton#navButton:hover {
    background-color: #152636;
    color: #dceaf6;
}
QPushButton#navButton:checked {
    background-color: #193442;
    color: #f0fcfa;
    border-left: 3px solid #5ad5c6;
    padding-left: 11px;
    font-weight: 600;
}
QFrame#sidebarNote {
    background-color: #122131;
    border: 1px solid #1f3548;
    border-radius: 14px;
}
QLabel#sidebarNoteTitle {
    color: #cfe7ed;
    font-size: 12px;
    font-weight: 600;
}
QLabel#sidebarNoteBody {
    color: #8199ae;
    font-size: 11px;
}
QLabel#sidebarStage {
    color: #61798f;
    font-size: 11px;
}
QLabel#eyebrow {
    color: #5ad5c6;
    font-size: 11px;
    font-weight: 700;
}
QLabel#pageTitle {
    color: #f4f9fd;
    font-size: 34px;
    font-weight: 700;
}
QLabel#languageLabel {
    color: #8499ae;
    font-size: 12px;
}
QComboBox#languageCombo {
    color: #e8f2fa;
    background-color: #132230;
    border: 1px solid #263c50;
    border-radius: 9px;
    padding: 8px 34px 8px 12px;
    min-width: 112px;
    font-size: 13px;
}
QComboBox#languageCombo:hover,
QComboBox#languageCombo:focus {
    border-color: #4cabb1;
}
QComboBox#languageCombo::drop-down {
    border: none;
    width: 32px;
}
QComboBox#languageCombo::down-arrow {
    image: none;
    width: 0;
    height: 0;
}
QComboBox#languageCombo QAbstractItemView {
    color: #e3eff8;
    background-color: #132230;
    border: 1px solid #294157;
    outline: 0;
    padding: 6px;
    selection-color: #f2fdfc;
    selection-background-color: #1d4553;
}
QFrame#heroCard {
    background-color: #111f2c;
    border: 1px solid #22384b;
    border-radius: 22px;
}
QLabel#heroEyebrow {
    color: #5ad5c6;
    font-size: 11px;
    font-weight: 700;
}
QLabel#heroTitle {
    color: #f6fbff;
    font-size: 30px;
    font-weight: 700;
}
QLabel#heroDescription {
    color: #9bb0c4;
    font-size: 14px;
}
QLabel#heroNumber {
    color: #1c3b48;
    font-size: 140px;
    font-weight: 800;
}
QFrame#statusPanel {
    background-color: #0e1b27;
    border: 1px solid #1e3345;
    border-radius: 14px;
}
QLabel#statusHeading {
    color: #d9e8f3;
    font-size: 13px;
    font-weight: 600;
}
QLabel#statusCheck {
    color: #5ad5c6;
    font-size: 13px;
    font-weight: 700;
}
QLabel#statusItem {
    color: #9eb7c9;
    font-size: 13px;
}
QLabel#nextLabel {
    color: #6f879c;
    font-size: 11px;
    font-weight: 700;
}
QLabel#nextBody {
    color: #b7c9d9;
    font-size: 13px;
}
QToolTip {
    color: #eaf4fb;
    background-color: #132230;
    border: 1px solid #294157;
    padding: 4px;
}
"""


def apply_app_style(app: QApplication) -> None:
    """Use a consistent cross-style base and a readable default font."""
    app.setStyle("Fusion")
    # Keep Latin UI text in Segoe UI and route CJK glyphs to YaHei explicitly.
    # Without the fallback, Windows may pick a serif CJK face for bold headings.
    font = QFont()
    font.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
    font.setPointSize(10)
    app.setFont(font)
    app.setWindowIcon(make_app_icon())
