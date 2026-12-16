"""Dark, Steam-inspired palette and stylesheet for the desktop shell."""

from __future__ import annotations

import colorsys
import re
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from .branding import make_app_icon
from .endfield import endfield_card_palette, endfield_override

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
QPushButton#settingsSidebarButton {
    color: #9db0c4;
    background-color: transparent;
    border: none;
    border-radius: 10px;
    padding: 11px 14px;
    text-align: left;
    font-size: 14px;
    font-weight: 500;
}
QPushButton#settingsSidebarButton:hover {
    background-color: #152636;
    color: #dceaf6;
}
QPushButton#settingsSidebarButton:pressed {
    background-color: #193442;
    color: #f0fcfa;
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
QPushButton#primaryButton {
    color: #06231f;
    background-color: #5ad5c6;
    border: none;
    border-radius: 9px;
    padding: 9px 22px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton#primaryButton:hover {
    background-color: #76e4d6;
}
QPushButton#primaryButton:pressed {
    background-color: #40b9b0;
}
QPushButton#primaryButton:disabled {
    color: #84a0a2;
    background-color: #284648;
}
QPushButton#secondaryButton {
    color: #cfe1ef;
    background-color: #152636;
    border: 1px solid #263d51;
    border-radius: 9px;
    padding: 8px 13px;
    font-size: 13px;
}
QPushButton#secondaryButton:hover {
    color: #f0fbff;
    background-color: #1c3447;
    border-color: #3c657c;
}
QPushButton#secondaryButton:pressed {
    background-color: #122838;
}
QPushButton#secondaryButton:disabled {
    color: #5f768a;
    background-color: #101c29;
    border-color: #1b2c3c;
}
QPushButton#miniButton {
    color: #bfe4e1;
    background-color: #162b38;
    border: 1px solid #2a4858;
    border-radius: 7px;
    padding: 4px 9px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#miniButton:hover {
    color: #f0fffc;
    background-color: #1d3a4a;
    border-color: #3f6b7e;
}
QPushButton#miniButton:pressed {
    background-color: #102531;
}
QPushButton#miniButton:disabled {
    color: #5f768a;
    background-color: #101c29;
    border-color: #1b2c3c;
}
QLineEdit#searchInput {
    color: #e3eef7;
    background-color: #101d2a;
    border: 1px solid #233a4d;
    border-radius: 10px;
    padding: 8px 12px;
    font-size: 13px;
    selection-background-color: #1e4b54;
    selection-color: #f3fffd;
}
QLineEdit#searchInput:focus {
    border-color: #4dafb1;
    background-color: #122230;
}
QLineEdit#searchInput:disabled {
    color: #5f7589;
    background-color: #0c1721;
}
QLabel#resultsLabel {
    color: #d6e5f1;
    font-size: 13px;
    font-weight: 600;
}
QLabel#scanStatus {
    color: #7e98ae;
    font-size: 12px;
}
QLabel#gameStatus {
    color: #ffdaa2;
    background-color: #3a2c1a;
    border-radius: 9px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QListView#libraryView {
    background-color: transparent;
    border: none;
    outline: 0;
}
QListView#libraryView::item {
    background-color: transparent;
    border: none;
}
QListView#libraryView QScrollBar:vertical,
QListWidget#rootsList QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QListView#libraryView QScrollBar::handle:vertical,
QListWidget#rootsList QScrollBar::handle:vertical {
    background-color: #2a4257;
    border-radius: 4px;
    min-height: 28px;
}
QListView#libraryView QScrollBar::add-line:vertical,
QListView#libraryView QScrollBar::sub-line:vertical,
QListWidget#rootsList QScrollBar::add-line:vertical,
QListWidget#rootsList QScrollBar::sub-line:vertical {
    height: 0;
    width: 0;
}
QListView#libraryView QScrollBar::add-page:vertical,
QListView#libraryView QScrollBar::sub-page:vertical,
QListWidget#rootsList QScrollBar::add-page:vertical,
QListWidget#rootsList QScrollBar::sub-page:vertical {
    background: transparent;
}
QFrame#itemDetailPanel {
    background-color: #0f1b27;
    border: 1px solid #203446;
    border-radius: 16px;
}
QScrollArea#detailScroll {
    background: transparent;
    border: none;
}
QScrollArea#detailScroll > QWidget > QWidget {
    background: transparent;
}
QScrollArea#detailScroll QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px 0;
}
QScrollArea#detailScroll QScrollBar::handle:vertical {
    background-color: #2a4257;
    border-radius: 4px;
    min-height: 28px;
}
QScrollArea#detailScroll QScrollBar::add-line:vertical,
QScrollArea#detailScroll QScrollBar::sub-line:vertical {
    height: 0;
    width: 0;
}
QScrollArea#detailScroll QScrollBar::add-page:vertical,
QScrollArea#detailScroll QScrollBar::sub-page:vertical {
    background: transparent;
}
QLabel#detailTitle {
    color: #f3f9fd;
    font-size: 21px;
    font-weight: 700;
}
QLabel#availabilityBadge {
    color: #a5e9e1;
    background-color: #12313a;
    border-radius: 9px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#availabilityBadge[state="offline"] {
    color: #ffe1a6;
    background-color: #3b2e17;
}
QLabel#availabilityBadge[state="missing"] {
    color: #ffc1c1;
    background-color: #421f27;
}
QLabel#detailKey {
    color: #6f879c;
    font-size: 11px;
    font-weight: 600;
}
QLabel#detailValue {
    color: #c6d9e8;
    font-size: 12px;
}
QLabel#detailEmptyTitle {
    color: #d3e2ef;
    font-size: 16px;
    font-weight: 600;
}
QLabel#detailEmptyText {
    color: #7f97ad;
    font-size: 12px;
}
QFrame#detailDivider {
    background-color: #1d3142;
    border: none;
    min-height: 1px;
    max-height: 1px;
}
QFrame#emptyState {
    background-color: #0d1925;
    border: 1px dashed #294257;
    border-radius: 16px;
}
QLabel#emptyTitle {
    color: #e9f3fb;
    font-size: 22px;
    font-weight: 700;
}
QLabel#emptyDescription {
    color: #91a8bc;
    font-size: 13px;
}
QLabel#emptyRootsHeading {
    color: #6f879c;
    font-size: 11px;
    font-weight: 700;
}
QLabel#emptyRoots {
    color: #a9bfd3;
    font-size: 12px;
}
QDialog#rootsDialog {
    background-color: #0c1621;
}
QLabel#dialogTitle {
    color: #f4f9fd;
    font-size: 24px;
    font-weight: 700;
}
QLabel#dialogDescription {
    color: #91a8bc;
    font-size: 13px;
}
QLabel#fieldLabel {
    color: #879db3;
    font-size: 12px;
}
QLabel#dialogHint {
    color: #6f889d;
    font-size: 11px;
}
QComboBox#categoryCombo {
    color: #e8f2fa;
    background-color: #132230;
    border: 1px solid #263c50;
    border-radius: 9px;
    padding: 8px 34px 8px 12px;
    min-width: 150px;
    font-size: 13px;
}
QComboBox#categoryCombo:hover,
QComboBox#categoryCombo:focus {
    border-color: #4cabb1;
}
QComboBox#categoryCombo::drop-down {
    border: none;
    width: 32px;
}
QComboBox#categoryCombo::down-arrow {
    image: none;
    width: 0;
    height: 0;
}
QComboBox#categoryCombo QAbstractItemView {
    color: #e3eff8;
    background-color: #132230;
    border: 1px solid #294157;
    outline: 0;
    padding: 6px;
    selection-color: #f2fdfc;
    selection-background-color: #1d4553;
}
QListWidget#rootsList {
    color: #d1e1ee;
    background-color: #0b1621;
    border: 1px solid #22384b;
    border-radius: 10px;
    padding: 5px;
    outline: 0;
    font-size: 12px;
}
QListWidget#rootsList::item {
    padding: 10px 8px;
    border-radius: 7px;
}
QListWidget#rootsList::item:selected {
    background-color: #193a46;
    color: #f0fcfa;
}
QListWidget#rootsList::item:hover {
    background-color: #142838;
}
QPushButton#secondaryButton:checked {
    color: #f0fcfa;
    background-color: #193442;
    border-color: #4dafb1;
}
QPushButton#favoriteButton {
    color: #ffd58a;
    background-color: transparent;
    border: 1px solid #3e3524;
    border-radius: 8px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#favoriteButton:hover {
    background-color: #1e2430;
    border-color: #8a6a2c;
}
QPushButton#favoriteButton:checked {
    color: #ffe3a8;
    background-color: #332b1c;
    border-color: #9e7631;
}
QLabel#sortLabel {
    color: #8fa8be;
    font-size: 12px;
}
QToolTip {
    color: #eaf4fb;
    background-color: #132230;
    border: 1px solid #294157;
    padding: 4px;
}
QFrame#metadataProgressPanel {
    background-color: #0e1c29;
    border: 1px solid #24495b;
    border-radius: 10px;
}
QLabel#metadataProgressLabel {
    color: #c9e7f5;
    font-size: 12px;
    font-weight: 600;
}
QProgressBar#metadataProgress {
    background-color: #163040;
    border: none;
    border-radius: 4px;
    min-height: 8px;
    max-height: 8px;
}
QProgressBar#metadataProgress::chunk {
    background-color: #5ad5c6;
    border-radius: 4px;
}
"""

LAB_STYLE = (
    APP_STYLE
    + """
QFrame#videoFrame {
    background-color: #03070c;
    border: 1px solid #22384b;
    border-radius: 16px;
}
QWidget#videoSurface {
    background-color: #000000;
}
QLabel#labTitle {
    color: #f4f9fd;
    font-size: 30px;
    font-weight: 700;
}
QLabel#labSubtitle {
    color: #94aabf;
    font-size: 13px;
}
QLabel#engineChip {
    color: #9ce2da;
    background-color: #112a36;
    border: 1px solid #244654;
    border-radius: 14px;
    padding: 7px 13px;
    font-size: 12px;
    font-weight: 600;
}
QFrame#transportBar {
    background-color: #111f2c;
    border: 1px solid #22384b;
    border-radius: 14px;
}
QLabel#stateBadge {
    color: #a5e9e1;
    background-color: #12313a;
    border-radius: 9px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#stateBadge[state="paused"] {
    color: #ffe1a6;
    background-color: #3b2e17;
}
QLabel#stateBadge[state="ended"] {
    color: #c7d6e4;
    background-color: #223240;
}
QLabel#stateBadge[state="error"] {
    color: #ffc1c1;
    background-color: #421f27;
}
QLabel#timeLabel {
    color: #d5e4f1;
    font-size: 13px;
    font-weight: 600;
}
QProgressBar#playbackProgress {
    background-color: #172a3a;
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}
QProgressBar#playbackProgress::chunk {
    background-color: #5ad5c6;
    border-radius: 3px;
}
QLabel#hintLabel {
    color: #6c8398;
    font-size: 11px;
}
QFrame#sidePanel {
    background-color: #0f1b27;
    border: 1px solid #203446;
    border-radius: 16px;
}
QLabel#sectionHeading {
    color: #6f879c;
    font-size: 11px;
    font-weight: 700;
}
QPushButton#sampleButton {
    color: #bfd4e5;
    background-color: #10202e;
    border: 1px solid #1a2e40;
    border-radius: 10px;
    padding: 9px 12px;
    text-align: left;
    font-size: 13px;
}
QPushButton#sampleButton:hover {
    color: #edf8ff;
    background-color: #162b3c;
    border-color: #2b4a60;
}
QPushButton#sampleButton:checked {
    color: #f0fcfa;
    background-color: #193a46;
    border-color: #3d8586;
    font-weight: 600;
}
QFrame#detailPanel {
    background-color: #0c1722;
    border: 1px solid #1d3142;
    border-radius: 12px;
}
QLabel#detailKey {
    color: #6f879c;
    font-size: 11px;
    font-weight: 600;
}
QLabel#detailValue {
    color: #c4d7e6;
    font-size: 12px;
}
QPlainTextEdit#logView {
    color: #8ca9bf;
    background-color: #0a131d;
    border: 1px solid #1d3142;
    border-radius: 10px;
    padding: 7px;
    font-size: 11px;
    selection-background-color: #1c4050;
    selection-color: #eef9ff;
}
"""
)

PLAYER_STYLE = (
    LAB_STYLE
    + """
QDialog#playerDialog, QDialog#imageDialog {
    background-color: #0b131c;
}
QLabel#playerHeaderTitle {
    color: #f4f9fd;
    font-size: 24px;
    font-weight: 700;
}
QLabel#playerContext {
    color: #8fa8be;
    font-size: 12px;
}
QListWidget#trackList {
    color: #cfe0ee;
    background-color: #0b1621;
    border: 1px solid #1e3346;
    border-radius: 10px;
    padding: 5px;
    outline: 0;
    font-size: 12px;
}
QListWidget#trackList::item {
    padding: 9px 7px;
    border-radius: 6px;
}
QListWidget#trackList::item:selected {
    background-color: #193a46;
    color: #f0fcfa;
}
QListWidget#trackList::item:hover {
    background-color: #122434;
}
QListWidget#trackList QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QListWidget#trackList QScrollBar::handle:vertical {
    background-color: #2a4257;
    border-radius: 4px;
    min-height: 28px;
}
QListWidget#trackList QScrollBar::add-line:vertical,
QListWidget#trackList QScrollBar::sub-line:vertical {
    height: 0;
    width: 0;
}
QListWidget#trackList QScrollBar::add-page:vertical,
QListWidget#trackList QScrollBar::sub-page:vertical {
    background: transparent;
}
QLabel#imageCanvas {
    color: #8fa5b8;
    background-color: #05090e;
    border: 1px solid #1e3346;
    border-radius: 14px;
    font-size: 13px;
}
QLabel#imageName {
    color: #cfe1ef;
    font-size: 13px;
    font-weight: 600;
}
QLabel#imageCounter {
    color: #8fa8be;
    font-size: 12px;
}
"""
)

MEDIA_PLAYER_STYLE = """
QDialog#playerDialog {
    background-color: #0d0d0d;
}
QWidget#playerRoot, QWidget#playerStage {
    background-color: #0d0d0d;
}
QWidget#videoSurface {
    background-color: #000000;
}
QFrame#playerControls {
    background-color: #181818;
    border: none;
    border-top: 1px solid #2a2a2a;
}
QToolButton#mediaButton, QToolButton#playPauseButton {
    background-color: transparent;
    border: none;
    border-radius: 3px;
    padding: 0px;
}
QToolButton#mediaButton:hover, QToolButton#playPauseButton:hover {
    background-color: #303030;
}
QToolButton#mediaButton:pressed, QToolButton#playPauseButton:pressed {
    background-color: #464646;
}
QToolButton#mediaButton:checked {
    background-color: #3a3a3a;
}
QToolButton#mediaButton:disabled, QToolButton#playPauseButton:disabled {
    background-color: transparent;
}
QLabel#timeLabel {
    color: #ececec;
    font-size: 13px;
    font-weight: 500;
    padding: 0px 6px;
}
QLabel#stateBadge {
    color: #d8d8d8;
    background-color: #303030;
    border-radius: 3px;
    padding: 3px 7px;
    font-size: 11px;
}
QLabel#stateBadge[state="error"] {
    color: #ffc9c9;
    background-color: #4a2323;
}
QSlider#volumeSlider {
    background: transparent;
}
QSlider#volumeSlider::groove:horizontal {
    height: 3px;
    background-color: #4a4a4a;
    border-radius: 1px;
}
QSlider#volumeSlider::sub-page:horizontal {
    height: 3px;
    background-color: #e7b52f;
    border-radius: 1px;
}
QSlider#volumeSlider::add-page:horizontal {
    height: 3px;
    background-color: #4a4a4a;
    border-radius: 1px;
}
QSlider#volumeSlider::handle:horizontal {
    width: 10px;
    height: 10px;
    margin: -4px 0px;
    border-radius: 5px;
    background-color: #f0f0f0;
}
QSlider#volumeSlider::handle:horizontal:hover {
    background-color: #ffffff;
}
QSlider#volumeSlider:disabled::sub-page:horizontal {
    background-color: #777777;
}
QFrame#playlistPanel {
    background-color: #202020;
    border: none;
    border-left: 1px solid #2e2e2e;
}
QLabel#playlistTitle {
    color: #f1f1f1;
    font-size: 13px;
    font-weight: 600;
}
QLabel#playlistContext {
    color: #9b9b9b;
    font-size: 11px;
}
QListWidget#trackList {
    color: #d8d8d8;
    background-color: #1b1b1b;
    border: none;
    border-top: 1px solid #2c2c2c;
    border-bottom: 1px solid #2c2c2c;
    padding: 4px 6px;
    outline: 0;
    font-size: 12px;
}
QListWidget#trackList::item {
    padding: 8px 6px;
    border-radius: 2px;
}
QListWidget#trackList::item:selected {
    background-color: #3b3b3b;
    color: #ffffff;
}
QListWidget#trackList::item:hover {
    background-color: #2b2b2b;
}
QListWidget#trackList QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QListWidget#trackList QScrollBar::handle:vertical {
    background-color: #464646;
    border-radius: 4px;
    min-height: 28px;
}
QListWidget#trackList QScrollBar::handle:vertical:hover {
    background-color: #5a5a5a;
}
QListWidget#trackList QScrollBar::add-line:vertical,
QListWidget#trackList QScrollBar::sub-line:vertical {
    height: 0px;
    width: 0px;
}
QListWidget#trackList QScrollBar::add-page:vertical,
QListWidget#trackList QScrollBar::sub-page:vertical {
    background: transparent;
}
QFrame#playlistFooter {
    background-color: #1b1b1b;
    border: none;
}
QLabel#footerHeading {
    color: #bcbcbc;
    font-size: 11px;
    font-weight: 600;
}
QLabel#detailKey {
    color: #969696;
    font-size: 11px;
}
QLabel#detailValue {
    color: #d8d8d8;
    font-size: 11px;
}
QFrame#playbackOptions {
    background-color: #1b1b1b;
    border: none;
    border-top: 1px solid #2c2c2c;
    border-bottom: 1px solid #2c2c2c;
}
QLabel#optionLabel {
    color: #a9a9a9;
    font-size: 11px;
}
QComboBox#playerCombo {
    color: #e0e0e0;
    background-color: #2a2a2a;
    border: 1px solid #3a3a3a;
    border-radius: 3px;
    padding: 3px 6px;
    font-size: 11px;
}
QPushButton#playerOptionButton {
    color: #e0e0e0;
    background-color: #2a2a2a;
    border: 1px solid #3a3a3a;
    border-radius: 3px;
    padding: 4px 8px;
    font-size: 11px;
}
QPushButton#playerOptionButton:hover {
    background-color: #3a3a3a;
}
QPushButton#playerOptionButton:checked {
    color: #101010;
    background-color: #e7b52f;
    border-color: #e7b52f;
}
QLabel#abLoopLabel {
    color: #b9b9b9;
    font-size: 11px;
}
"""

METADATA_STYLE = (
    PLAYER_STYLE
    + """
QDialog#metadataDialog {
    background-color: #0b131c;
}
QFrame#metadataPanel {
    background-color: #0f1b27;
    border: 1px solid #203446;
    border-radius: 14px;
}
QLabel#metadataHint {
    color: #8fa8be;
    font-size: 12px;
}
QLabel#metadataStatus {
    color: #8fdccf;
    font-size: 12px;
    font-weight: 600;
}
QLabel#moveWarning {
    color: #ffcc8a;
    font-size: 12px;
    font-weight: 600;
}
QLabel#metadataBinding {
    color: #c4d7e6;
    background-color: #0b1621;
    border: 1px solid #1e3346;
    border-radius: 8px;
    padding: 10px;
    font-size: 12px;
}
QLineEdit#metadataInput, QLineEdit#metadataLookupInput {
    color: #e3eef7;
    background-color: #101d2a;
    border: 1px solid #233a4d;
    border-radius: 8px;
    padding: 7px 10px;
    font-size: 13px;
    selection-background-color: #1e4b54;
    selection-color: #f3fffd;
}
QLineEdit#metadataInput:focus, QLineEdit#metadataLookupInput:focus {
    border-color: #4dafb1;
    background-color: #122230;
}
QPlainTextEdit#metadataDescription {
    color: #e3eef7;
    background-color: #101d2a;
    border: 1px solid #233a4d;
    border-radius: 8px;
    padding: 6px 8px;
    font-size: 13px;
    selection-background-color: #1e4b54;
    selection-color: #f3fffd;
}
QPlainTextEdit#metadataDescription:focus {
    border-color: #4dafb1;
}
QListWidget#candidateList {
    color: #cfe0ee;
    background-color: #0b1621;
    border: 1px solid #1e3346;
    border-radius: 10px;
    padding: 5px;
    outline: 0;
    font-size: 12px;
}
QListWidget#candidateList::item {
    padding: 8px 6px;
    border-radius: 6px;
}
QListWidget#candidateList::item:selected {
    background-color: #193a46;
    color: #f0fcfa;
}
QListWidget#candidateList::item:hover {
    background-color: #122434;
}
QListWidget#candidateList QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QListWidget#candidateList QScrollBar::handle:vertical {
    background-color: #2a4257;
    border-radius: 4px;
    min-height: 28px;
}
QListWidget#candidateList QScrollBar::add-line:vertical,
QListWidget#candidateList QScrollBar::sub-line:vertical {
    height: 0;
    width: 0;
}
QListWidget#candidateList QScrollBar::add-page:vertical,
QListWidget#candidateList QScrollBar::sub-page:vertical {
    background: transparent;
}
QListWidget#tagList {
    color: #cfe0ee;
    background-color: #0b1621;
    border: 1px solid #1e3346;
    border-radius: 10px;
    padding: 5px;
    outline: 0;
    font-size: 12px;
}
QListWidget#tagList::item {
    padding: 7px 7px;
    border-radius: 6px;
}
QListWidget#tagList::item:selected {
    background-color: #193a46;
    color: #f0fcfa;
}
QListWidget#tagList::item:hover {
    background-color: #122434;
}
QFrame#tagFilterBar {
    background-color: #0e1c29;
    border: 1px solid #20384d;
    border-radius: 10px;
}
QLabel#tagFilterSummary {
    color: #c9e2f4;
    font-size: 12px;
    font-weight: 600;
}
QRadioButton#tagMatchRadio {
    color: #d6e6f4;
    spacing: 7px;
    font-size: 12px;
}
QDialog#settingsDialog {
    background-color: #0b131c;
}
QWidget#settingsRoot {
    background-color: #0b131c;
}
QFrame#settingsSidebar {
    background-color: #0f1b27;
    border: none;
    border-right: 1px solid #1e3345;
}
QLabel#settingsSidebarTitle {
    color: #f4f9fd;
    font-size: 22px;
    font-weight: 700;
}
QPushButton#settingsNavButton {
    color: #9db0c4;
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 10px 12px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#settingsNavButton:hover {
    background-color: #152636;
    color: #dceaf6;
}
QPushButton#settingsNavButton:checked {
    background-color: #193442;
    color: #f0fcfa;
    border-left: 3px solid #5ad5c6;
    padding-left: 9px;
}
QLabel#settingsPageTitle {
    color: #f4f9fd;
    font-size: 28px;
    font-weight: 700;
}
QLabel#settingsIntro {
    color: #8fa8be;
    font-size: 13px;
}
QFrame#settingsCard {
    background-color: #111f2c;
    border: 1px solid #22384b;
    border-radius: 12px;
}
QLabel#settingsSectionTitle {
    color: #e4f0fa;
    font-size: 15px;
    font-weight: 700;
}
QLabel#settingsHint {
    color: #7e98ae;
    font-size: 12px;
}
QCheckBox#settingsCheck {
    color: #cfe1ef;
    font-size: 12px;
    spacing: 7px;
}
QPushButton#themeChoiceButton {
    color: #cfe1ef;
    background-color: #142434;
    border: 1px solid #263c50;
    border-radius: 10px;
    padding: 14px 18px;
    font-size: 14px;
    font-weight: 600;
    text-align: left;
}
QPushButton#themeChoiceButton:hover {
    background-color: #1b3144;
    border-color: #3d617a;
}
QPushButton#themeChoiceButton:checked {
    color: #f0fcfa;
    background-color: #173946;
    border: 1px solid #5ad5c6;
}
QLabel#settingsVersionLabel {
    color: #61798f;
    font-size: 11px;
}
QDialog#guideDialog, QWidget#guideRoot {
    background-color: #0b131c;
}
QScrollArea#settingsScroll, QScrollArea#guideScroll {
    background: transparent;
    border: none;
}
QScrollArea#settingsScroll > QWidget > QWidget, QWidget#guideContent {
    background: transparent;
}
QLabel#aboutVersionLabel {
    color: #5ad5c6;
    font-size: 16px;
    font-weight: 700;
}
QLabel#guideSectionTitle {
    color: #e4f0fa;
    font-size: 16px;
    font-weight: 700;
    padding-top: 6px;
}
QLabel#guideBody {
    color: #b7c9d9;
    font-size: 13px;
}
"""
)

THEMES: tuple[str, ...] = ("default", "dark")
_HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}\b")
_CARD_PALETTE_DARK = {
    "card_bg": "#101e2b",
    "card_border": "#1e3245",
    "hover_bg": "#14293a",
    "hover_border": "#31536b",
    "selected_bg": "#183541",
    "selected_border": "#5ad5c6",
    "title_selected": "#f6fcff",
    "title_available": "#dfeaf4",
    "title_unavailable": "#abbccb",
    "meta_text": "#7e98ad",
    "offline_bg": "#302818",
    "offline_text": "#ffda9f",
    "missing_bg": "#3c2028",
    "missing_text": "#ffc1c1",
}


def _invert_hex_lightness(code: str) -> str:
    """Turn a dark-theme colour into a same-hue light-theme colour."""
    red, green, blue = (int(code[index : index + 2], 16) / 255.0 for index in (1, 3, 5))
    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    new_red, new_green, new_blue = colorsys.hls_to_rgb(hue, 1.0 - lightness, saturation)
    return f"#{round(new_red * 255):02x}{round(new_green * 255):02x}{round(new_blue * 255):02x}"


def _to_light_style(style: str) -> str:
    return _HEX_COLOR_RE.sub(lambda match: _invert_hex_lightness(match.group(0)), style)


_DARK_STYLES = {
    "app": APP_STYLE,
    "lab": LAB_STYLE,
    "player": PLAYER_STYLE,
    "metadata": METADATA_STYLE,
}
_LIGHT_STYLES = {kind: _to_light_style(style) for kind, style in _DARK_STYLES.items()}
_active_theme = "default"


def set_active_theme(theme: str) -> None:
    global _active_theme
    _active_theme = theme if theme in THEMES else "default"


def active_theme() -> str:
    return _active_theme


def style_for(kind: str, theme: str | None = None) -> str:
    name = theme or _active_theme
    styles = _LIGHT_STYLES if name == "default" else _DARK_STYLES
    base = styles[kind]
    if kind in {"app", "lab", "player", "metadata"}:
        base += "\n" + endfield_override(name, player=kind in {"player", "metadata"})
    return base


def theme_color(dark_hex: str, theme: str | None = None) -> str:
    name = theme or _active_theme
    return dark_hex if name == "dark" else _invert_hex_lightness(dark_hex)


def card_palette(theme: str | None = None) -> dict[str, str]:
    name = theme or _active_theme
    return endfield_card_palette(name)


def apply_app_style(app: QApplication, theme: str | None = None) -> None:
    """Use a consistent cross-style base and a readable default font."""
    if theme is not None:
        set_active_theme(theme)
    app.setStyle("Fusion")
    font_path = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Saira.ttf"
    if font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))
    # Saira (SIL OFL) gives the wide geometric Latin labels; CJK falls to YaHei.
    font = QFont()
    font.setFamilies(["Saira", "Segoe UI", "Microsoft YaHei UI"])
    font.setPointSize(10)
    app.setFont(font)
    app.setWindowIcon(make_app_icon())
