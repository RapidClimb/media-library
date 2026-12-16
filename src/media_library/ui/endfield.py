"""Endfield-flavoured industrial UI tokens and stylesheet overrides.

Design rules followed here (inspired by clean industrial sci-fi, not using any
game assets): off-white paper / ink, one acid-yellow signal used as a fill,
zero border radii, thin rules, wide uppercase Latin labels and real numbers.
Both light and dark are complete themes; the sidebar is a fixed dark command
rail in both.
"""

from __future__ import annotations

from string import Template

END_LIGHT: dict[str, str] = {
    "paper": "#F4F4F2",
    "panel": "#FFFFFF",
    "ink": "#161616",
    "ink2": "#5C5C5C",
    "rule": "#D9D9D6",
    "chip": "#E4E4E0",
    "signal": "#FFFA00",
    "on_signal": "#161616",
    "trace": "#161616",
    "danger": "#B3261E",
    "command": "#161616",
    "command_text": "#EDEDED",
    "command_muted": "#A3A3A3",
    "command_line": "#353535",
    "command_hover": "#2A2A2A",
    "tri_a": "#FF00F0",
    "tri_b": "#FFFA00",
    "tri_c": "#00FFA2",
}

END_DARK: dict[str, str] = {
    "paper": "#191919",
    "panel": "#222222",
    "ink": "#EDEDED",
    "ink2": "#A3A3A3",
    "rule": "#353535",
    "chip": "#2E2E2E",
    "signal": "#FFFA00",
    "on_signal": "#161616",
    "trace": "#FFFA00",
    "danger": "#FF8A7A",
    "command": "#111111",
    "command_text": "#EDEDED",
    "command_muted": "#A3A3A3",
    "command_line": "#353535",
    "command_hover": "#242424",
    "tri_a": "#FF00F0",
    "tri_b": "#FFFA00",
    "tri_c": "#00FFA2",
}


def endfield_tokens(theme: str | None = None) -> dict[str, str]:
    if theme not in {"default", "dark"}:
        from .theme import active_theme

        theme = active_theme()
    name = "dark" if theme == "dark" else "default"
    return dict(END_DARK if name == "dark" else END_LIGHT)


def token_color(key: str, theme: str | None = None) -> str:
    return endfield_tokens(theme).get(key, "#161616")


def endfield_card_palette(theme: str | None = None) -> dict[str, str]:
    t = endfield_tokens(theme)
    return {
        "card_bg": t["panel"],
        "card_border": t["rule"],
        "hover_bg": t["chip"],
        "hover_border": t["ink"],
        "selected_bg": t["signal"],
        "selected_border": t["signal"],
        "title_selected": t["on_signal"],
        "title_available": t["ink"],
        "title_unavailable": t["ink2"],
        "meta_text": t["ink2"],
        "offline_bg": t["chip"],
        "offline_text": t["ink2"],
        "missing_bg": t["signal"],
        "missing_text": t["on_signal"],
        "cover_bg": t["chip"],
        "cover_ink": t["ink2"],
    }


def _sub(template: str, theme: str | None = None) -> str:
    return Template(template).substitute(endfield_tokens(theme))


_APP_OVERRIDE = """
/* ============ Endfield UI: main window surfaces ============ */
QWidget#root, QStackedWidget, QWidget#libraryStack, QScrollArea#detailScroll,
QScrollArea#detailScroll > QWidget > QWidget {
    background-color: $paper;
    border: none;
    border-radius: 0px;
}
QFrame#sidebar {
    background-color: $command;
    border: none;
    border-right: 1px solid $command_line;
    border-radius: 0px;
}
QLabel#brandTitle {
    color: $command_text;
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 1px;
}
QLabel#brandTagline {
    color: $command_muted;
    font-size: 11px;
}
QLabel#sectionLabel {
    color: $command_muted;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.2px;
    padding-left: 14px;
}
QPushButton#navButton {
    color: $command_text;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 0px;
    padding: 11px 14px;
    text-align: left;
    font-size: 14px;
    font-weight: 600;
}
QPushButton#navButton:hover {
    background-color: $command_hover;
    color: $command_text;
}
QPushButton#navButton:checked {
    background-color: $signal;
    color: $on_signal;
    border-color: $signal;
    border-left: 4px solid $signal;
    padding-left: 11px;
    font-weight: 800;
}
QPushButton#settingsSidebarButton {
    color: $command_text;
    background-color: transparent;
    border: 1px solid $command_line;
    border-radius: 0px;
    padding: 10px 14px;
    text-align: left;
    font-size: 14px;
    font-weight: 600;
}
QPushButton#settingsSidebarButton:hover {
    background-color: $signal;
    color: $on_signal;
    border-color: $signal;
}
QPushButton#settingsSidebarButton:pressed {
    background-color: $command_hover;
    color: $command_text;
}
QFrame#sidebarNote {
    background-color: transparent;
    border: 1px solid $command_line;
    border-radius: 0px;
}
QLabel#sidebarNoteTitle {
    color: $command_text;
    font-size: 12px;
    font-weight: 700;
}
QLabel#sidebarNoteBody {
    color: $command_muted;
    font-size: 11px;
}
QLabel#sidebarStage {
    color: $command_muted;
    font-size: 11px;
}
QFrame#signalStrip {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 $tri_a, stop:0.333 $tri_a, stop:0.333 $signal,
        stop:0.666 $signal, stop:0.666 $tri_c, stop:1 $tri_c);
    border: none;
    border-radius: 0px;
}
QLabel#eyebrow {
    color: $ink2;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.4px;
}
QLabel#pageTitle {
    color: $ink;
    font-size: 36px;
    font-weight: 800;
    border-left: 8px solid $signal;
    padding-left: 14px;
}
QLabel#languageLabel, QLabel#sortLabel {
    color: $ink2;
    font-size: 12px;
}
QComboBox#languageCombo, QComboBox#categoryCombo {
    color: $ink;
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 7px 30px 7px 10px;
    font-size: 13px;
}
QComboBox#languageCombo:hover, QComboBox#languageCombo:focus,
QComboBox#categoryCombo:hover, QComboBox#categoryCombo:focus {
    border-color: $ink;
}
QComboBox#languageCombo QAbstractItemView, QComboBox#categoryCombo QAbstractItemView {
    color: $ink;
    background-color: $panel;
    border: 1px solid $ink;
    border-radius: 0px;
    outline: 0;
    padding: 4px;
    selection-color: $on_signal;
    selection-background-color: $signal;
}
QPushButton#primaryButton {
    color: $on_signal;
    background-color: $signal;
    border: 1px solid $signal;
    border-radius: 0px;
    padding: 9px 18px;
    font-size: 13px;
    font-weight: 800;
}
QPushButton#primaryButton:hover {
    color: $on_signal;
    background-color: $signal;
    border: 1px solid $ink;
}
QPushButton#primaryButton:pressed {
    color: $panel;
    background-color: $ink;
    border-color: $ink;
}
QPushButton#primaryButton:disabled {
    color: $ink2;
    background-color: $chip;
    border-color: $chip;
}
QPushButton#secondaryButton {
    color: $ink;
    background-color: $chip;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#secondaryButton:hover {
    color: $on_signal;
    background-color: $signal;
    border-color: $signal;
}
QPushButton#secondaryButton:pressed {
    color: $panel;
    background-color: $ink;
    border-color: $ink;
}
QPushButton#secondaryButton:disabled {
    color: $ink2;
    background-color: $paper;
    border-color: $rule;
}
QPushButton#miniButton {
    color: $ink;
    background-color: $chip;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#miniButton:hover {
    background-color: $signal;
    color: $on_signal;
    border-color: $signal;
}
QPushButton#miniButton:disabled {
    color: $ink2;
    background-color: $paper;
    border-color: $rule;
}
QLineEdit#searchInput {
    color: $ink;
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 11px 13px;
    font-size: 13px;
    selection-background-color: $signal;
    selection-color: $on_signal;
}
QLineEdit#searchInput:focus {
    border: 1px solid $ink;
    background-color: $panel;
}
QLineEdit#searchInput:disabled {
    color: $ink2;
    background-color: $chip;
    border-color: $rule;
}
QLabel#resultsLabel, QLabel#scanStatus, QLabel#gameStatus {
    color: $ink2;
    font-size: 12px;
}
QListView#libraryView {
    background-color: $paper;
    border: none;
    border-radius: 0px;
    outline: 0;
}
QListView#libraryView::item {
    border: none;
    padding: 0px;
}
QListView#libraryView QScrollBar:vertical, QScrollArea#detailScroll QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QListView#libraryView QScrollBar::handle:vertical,
QScrollArea#detailScroll QScrollBar::handle:vertical {
    background-color: $ink;
    border-radius: 0px;
    min-height: 28px;
}
QFrame#itemDetailPanel {
    background-color: $panel;
    border: 1px solid $rule;
    border-top: 5px solid $ink;
    border-radius: 0px;
}
QLabel#detailTitle {
    color: $ink;
    font-size: 22px;
    font-weight: 800;
}
QLabel#availabilityBadge {
    color: $ink2;
    background-color: $chip;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 4px 9px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#availabilityBadge[state="offline"],
QLabel#availabilityBadge[state="missing"] {
    color: $on_signal;
    background-color: $signal;
    border-color: $signal;
}
QLabel#detailKey {
    color: $ink2;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
}
QLabel#detailValue {
    color: $ink;
    font-size: 12px;
}
QLabel#detailEmptyTitle {
    color: $ink;
    font-size: 20px;
    font-weight: 800;
}
QLabel#detailEmptyText {
    color: $ink2;
    font-size: 12px;
}
QFrame#detailDivider {
    background-color: $rule;
    max-height: 1px;
    border: none;
}
QFrame#emptyState {
    background-color: transparent;
    border: 1px dashed $rule;
    border-radius: 0px;
}
QLabel#emptyTitle {
    color: $ink;
    font-size: 28px;
    font-weight: 800;
}
QLabel#emptyDescription, QLabel#emptyRoots, QLabel#emptyRootsHeading {
    color: $ink2;
    font-size: 13px;
}
QFrame#metadataProgressPanel {
    background-color: $panel;
    border: 1px solid $rule;
    border-left: 5px solid $signal;
    border-radius: 0px;
}
QLabel#metadataProgressLabel {
    color: $ink;
    font-size: 12px;
    font-weight: 600;
}
QProgressBar#metadataProgress {
    color: transparent;
    background-color: $chip;
    border: none;
    border-radius: 0px;
}
QProgressBar#metadataProgress::chunk {
    background-color: $signal;
    border-radius: 0px;
}
QPushButton#favoriteButton {
    color: $ink;
    background-color: $chip;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#favoriteButton:hover {
    background-color: $signal;
    color: $on_signal;
    border-color: $signal;
}
QPushButton#favoriteButton:checked {
    color: $on_signal;
    background-color: $signal;
    border-color: $signal;
}
QFrame#tagFilterBar {
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
}
QLabel#tagFilterSummary {
    color: $ink;
    font-size: 12px;
    font-weight: 700;
}
QRadioButton#tagMatchRadio {
    color: $ink;
    spacing: 7px;
    font-size: 12px;
}
/* ============ Settings / guide / dialogs ============ */
QDialog#settingsDialog, QWidget#settingsRoot, QDialog#guideDialog, QWidget#guideRoot,
QDialog#rootsDialog, QDialog#metadataDialog, QDialog#moveDialog, QDialog#bookmarkDialog,
QDialog#tagManagerDialog, QDialog#tagAssignmentDialog, QDialog#tagEditorDialog,
QDialog#tagFilterDialog, QDialog#mergeTagDialog, QDialog#gameHistoryDialog,
QDialog#moveHistoryDialog {
    background-color: $paper;
    color: $ink;
}
QFrame#settingsSidebar {
    background-color: $command;
    border: none;
    border-right: 1px solid $command_line;
}
QLabel#settingsSidebarTitle {
    color: $command_text;
    font-size: 22px;
    font-weight: 800;
}
QPushButton#settingsNavButton {
    color: $command_text;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 0px;
    padding: 10px 12px;
    text-align: left;
    font-size: 13px;
    font-weight: 700;
}
QPushButton#settingsNavButton:hover {
    background-color: $command_hover;
    color: $command_text;
}
QPushButton#settingsNavButton:checked {
    background-color: $signal;
    color: $on_signal;
    border-color: $signal;
    border-left: 4px solid $signal;
    padding-left: 9px;
}
QLabel#settingsVersionLabel {
    color: $command_muted;
    font-size: 11px;
}
QLabel#settingsPageTitle {
    color: $ink;
    font-size: 30px;
    font-weight: 800;
    border-left: 8px solid $signal;
    padding-left: 12px;
}
QLabel#settingsIntro {
    color: $ink2;
    font-size: 13px;
}
QFrame#settingsCard {
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
}
QLabel#settingsSectionTitle {
    color: $ink;
    font-size: 15px;
    font-weight: 800;
}
QLabel#settingsHint, QLabel#guideBody {
    color: $ink2;
    font-size: 12px;
}
QCheckBox#settingsCheck {
    color: $ink;
    font-size: 12px;
    spacing: 7px;
}
QPushButton#themeChoiceButton {
    color: $ink;
    background-color: $paper;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 14px 18px;
    font-size: 14px;
    font-weight: 700;
    text-align: left;
}
QPushButton#themeChoiceButton:hover {
    background-color: $chip;
    border-color: $ink;
}
QPushButton#themeChoiceButton:checked {
    color: $on_signal;
    background-color: $signal;
    border: 1px solid $signal;
}
QLabel#aboutVersionLabel {
    color: $ink;
    font-size: 18px;
    font-weight: 800;
    border-left: 5px solid $signal;
    padding-left: 10px;
}
QLabel#guideSectionTitle {
    color: $ink;
    font-size: 17px;
    font-weight: 800;
    border-bottom: 1px solid $rule;
    padding-top: 8px;
    padding-bottom: 5px;
}
QScrollArea#settingsScroll, QScrollArea#guideScroll {
    background: transparent;
    border: none;
}
QScrollArea#settingsScroll > QWidget > QWidget, QWidget#guideContent {
    background: transparent;
}
QDialog#rootsDialog QLabel, QDialog#metadataDialog QLabel, QDialog#moveDialog QLabel,
QDialog#bookmarkDialog QLabel, QDialog#tagManagerDialog QLabel,
QDialog#tagAssignmentDialog QLabel, QDialog#tagEditorDialog QLabel,
QDialog#tagFilterDialog QLabel, QDialog#mergeTagDialog QLabel,
QDialog#gameHistoryDialog QLabel, QDialog#moveHistoryDialog QLabel {
    color: $ink;
}
QLabel#dialogDescription, QLabel#dialogHint, QLabel#fieldLabel,
QLabel#metadataHint, QLabel#metadataStatus, QLabel#metadataBinding,
QLabel#moveWarning, QLabel#hintLabel {
    color: $ink2;
    font-size: 12px;
}
QLabel#dialogTitle {
    color: $ink;
    font-size: 24px;
    font-weight: 800;
}
QFrame#metadataPanel {
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
}
QLineEdit#metadataInput, QLineEdit#metadataLookupInput,
QPlainTextEdit#metadataDescription {
    color: $ink;
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 6px 8px;
    selection-background-color: $signal;
    selection-color: $on_signal;
}
QLineEdit#metadataInput:focus, QLineEdit#metadataLookupInput:focus,
QPlainTextEdit#metadataDescription:focus {
    border-color: $ink;
    background-color: $panel;
}
QListWidget#rootsList, QListWidget#candidateList, QListWidget#tagList {
    color: $ink;
    background-color: $panel;
    border: 1px solid $rule;
    border-radius: 0px;
    padding: 4px;
    outline: 0;
    font-size: 12px;
}
QListWidget#rootsList::item, QListWidget#candidateList::item, QListWidget#tagList::item {
    padding: 7px 6px;
    border-radius: 0px;
}
QListWidget#rootsList::item:selected, QListWidget#candidateList::item:selected,
QListWidget#tagList::item:selected {
    background-color: $signal;
    color: $on_signal;
}
QListWidget#rootsList::item:hover, QListWidget#candidateList::item:hover,
QListWidget#tagList::item:hover {
    background-color: $chip;
    color: $ink;
}
QPushButton#secondaryButton:checked {
    color: $on_signal;
    background-color: $signal;
    border-color: $signal;
}
"""


_MEDIA_PLAYER_OVERRIDE = """
/* Endfield dark terminal for the embedded player */
QDialog#playerDialog, QWidget#playerRoot, QWidget#playerStage {
    background-color: #191919;
}
QWidget#videoSurface {
    background-color: #0d0d0d;
}
QFrame#playerControls {
    background-color: #161616;
    border-top: 1px solid #353535;
}
QFrame#playlistPanel {
    background-color: #222222;
    border-left: 1px solid #353535;
}
QFrame#playlistFooter, QFrame#playbackOptions {
    background-color: #191919;
    border-top: 1px solid #353535;
    border-bottom: 1px solid #353535;
}
QListWidget#trackList {
    color: #EDEDED;
    background-color: #222222;
    border-top: 1px solid #353535;
    border-bottom: 1px solid #353535;
}
QListWidget#trackList::item:selected {
    background-color: #FFFA00;
    color: #161616;
}
QListWidget#trackList::item:hover {
    background-color: #2E2E2E;
}
QListWidget#trackList QScrollBar::handle:vertical {
    background-color: #EDEDED;
    border-radius: 0px;
}
QLabel#playlistTitle, QLabel#playerHeaderTitle {
    color: #EDEDED;
}
QLabel#playlistContext, QLabel#playerContext, QLabel#footerHeading, QLabel#optionLabel,
QLabel#abLoopLabel {
    color: #A3A3A3;
}
QPushButton#playerOptionButton {
    color: #EDEDED;
    background-color: #2E2E2E;
    border: 1px solid #353535;
    border-radius: 0px;
}
QPushButton#playerOptionButton:hover {
    background-color: #FFFA00;
    color: #161616;
    border-color: #FFFA00;
}
QComboBox#playerCombo {
    color: #EDEDED;
    background-color: #2E2E2E;
    border: 1px solid #353535;
    border-radius: 0px;
}
QSlider#volumeSlider::sub-page:horizontal {
    background-color: #FFFA00;
    border-radius: 0px;
}
QSlider#volumeSlider::handle:horizontal {
    background-color: #EDEDED;
    border-radius: 0px;
}
QToolButton#mediaButton:hover, QToolButton#playPauseButton:hover {
    background-color: #2E2E2E;
}
QToolButton#mediaButton:pressed, QToolButton#playPauseButton:pressed {
    background-color: #FFFA00;
}
"""


def endfield_override(theme: str | None = None, *, player: bool = False) -> str:
    qss = _sub(_APP_OVERRIDE, theme)
    if player:
        qss += "\n" + _sub(_MEDIA_PLAYER_OVERRIDE, theme)
    return qss
