"""Apply Endfield typography and tones without Qt style sheets.

QSS used to own label fonts, muted colours and input/editor palettes. After
removing QSS these roles are applied programmatically; ``polish_endfield`` is
idempotent and is called after building a window and after theme changes.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QRadioButton,
    QScrollArea,
    QWidget,
)

from .endfield import token_color
from .endfield_widgets import CommandRail
from .paint_kit import LABEL_WIDTH, UI_BASE_WIDTH, widget_theme
from .paint_kit import ui_font as _font

# objectName -> (pixel size, weight)
_LABEL_FONTS: dict[str, tuple[int, int]] = {
    "brandTitle": (20, 800),
    "brandTagline": (11, 400),
    "sectionLabel": (10, 700),
    "sidebarNoteTitle": (12, 700),
    "sidebarNoteBody": (11, 400),
    "sidebarStage": (11, 400),
    "eyebrow": (11, 700),
    "pageTitle": (38, 800),
    "settingsPageTitle": (30, 800),
    "settingsSidebarTitle": (22, 800),
    "settingsVersionLabel": (11, 400),
    "dialogTitle": (24, 800),
    "dialogDescription": (12, 400),
    "dialogHint": (12, 400),
    "fieldLabel": (12, 600),
    "detailTitle": (23, 800),
    "detailCover": (20, 800),
    "detailEmptyTitle": (20, 800),
    "detailEmptyText": (12, 400),
    "detailKey": (10, 700),
    "detailValue": (12, 400),
    "availabilityBadge": (11, 700),
    "emptyTitle": (28, 800),
    "emptyDescription": (13, 400),
    "emptyRoots": (13, 400),
    "emptyRootsHeading": (13, 400),
    "resultsLabel": (13, 700),
    "scanStatus": (12, 400),
    "gameStatus": (12, 400),
    "sortLabel": (12, 500),
    "languageLabel": (12, 500),
    "metadataProgressLabel": (12, 600),
    "metadataHint": (12, 400),
    "metadataStatus": (12, 400),
    "metadataBinding": (12, 400),
    "metadataGroupLabel": (10, 700),
    "moveWarning": (12, 400),
    "hintLabel": (12, 400),
    "sectionHeading": (12, 700),
    "tagFilterSummary": (12, 600),
    "settingsIntro": (13, 400),
    "settingsSectionTitle": (15, 800),
    "settingsHint": (12, 400),
    "aboutVersionLabel": (18, 800),
    "guideSectionTitle": (17, 800),
    "guideBody": (13, 400),
    "playerHeaderTitle": (16, 800),
    "playerContext": (11, 400),
    "playlistTitle": (16, 800),
    "playlistContext": (11, 400),
    "footerHeading": (11, 700),
    "optionLabel": (11, 600),
    "abLoopLabel": (11, 400),
    "stateBadge": (11, 700),
    "timeLabel": (11, 600),
    "imageName": (14, 700),
    "imageCounter": (12, 400),
    "labTitle": (18, 800),
    "labSubtitle": (12, 400),
    "engineChip": (11, 700),
}

_MUTED = {
    "brandTagline",
    "sectionLabel",
    "sidebarNoteBody",
    "sidebarStage",
    "eyebrow",
    "resultsLabel",
    "scanStatus",
    "gameStatus",
    "sortLabel",
    "languageLabel",
    "settingsIntro",
    "settingsHint",
    "settingsVersionLabel",
    "dialogDescription",
    "dialogHint",
    "fieldLabel",
    "metadataHint",
    "metadataStatus",
    "metadataBinding",
    "metadataGroupLabel",
    "moveWarning",
    "hintLabel",
    "detailEmptyText",
    "detailKey",
    "emptyDescription",
    "emptyRoots",
    "emptyRootsHeading",
    "guideBody",
    "playerContext",
    "playlistContext",
    "footerHeading",
    "optionLabel",
    "abLoopLabel",
    "labSubtitle",
    "imageCounter",
}

# Uppercase Latin labels (eyebrows, section tags, field keys) use the wider
# 125% Saira width axis; Chinese fallback glyphs are unaffected.
_WIDE_LABELS = {
    "brandTagline",
    "sectionLabel",
    "eyebrow",
    "metadataGroupLabel",
    "footerHeading",
    "detailKey",
    "settingsVersionLabel",
    "sidebarStage",
}

_TONE_COLOR = {
    "ink": "ink",
    "muted": "ink2",
    "attention": "ink",
}


def _color(theme: str | None, key: str) -> QColor:
    return QColor(token_color(key, theme))


def _in_command_rail(label: QLabel) -> bool:
    parent = label.parentWidget()
    while parent is not None:
        if isinstance(parent, CommandRail):
            return True
        parent = parent.parentWidget()
    return False


def _label_color(label: QLabel, theme: str | None) -> QColor:
    tone = label.property("endfieldTone")
    if isinstance(tone, str) and tone in _TONE_COLOR:
        return _color(theme, _TONE_COLOR[tone])
    if _in_command_rail(label):
        if label.objectName() in {"brandTitle", "sidebarNoteTitle", "settingsSidebarTitle"}:
            return _color(theme, "command_text")
        return _color(theme, "command_muted")
    if label.objectName() in _MUTED:
        return _color(theme, "ink2")
    return _color(theme, "ink")


def _apply_label_palette(label: QLabel, theme: str | None) -> None:
    palette = label.palette()
    color = _label_color(label, theme)
    palette.setColor(QPalette.ColorRole.WindowText, color)
    palette.setColor(QPalette.ColorRole.Text, color)
    label.setPalette(palette)


def set_text_tone(label: QLabel, tone: str) -> None:
    """Set a semantic label tone (ink / muted / attention) without QSS.

    ``attention`` deliberately renders as ink: the accent colour is a fill
    only and red is reserved for destructive actions. Status wording carries
    the meaning; the text stays readable on both themes.
    """
    if tone not in _TONE_COLOR:
        raise ValueError(f"Unknown text tone: {tone!r}")
    label.setProperty("endfieldTone", tone)
    _apply_label_palette(label, widget_theme(label))


def polish_endfield(root: QWidget) -> None:
    """Apply Endfield fonts, label tones and widget palettes to a widget tree."""
    theme = widget_theme(root)

    for label in root.findChildren(QLabel):
        if label.objectName() in {"availabilityBadge", "stateBadge"}:
            size_weight = _LABEL_FONTS.get(label.objectName())
            if size_weight is not None:
                label.setFont(_font(size_weight[0], size_weight[1]))
            continue
        size_weight = _LABEL_FONTS.get(label.objectName())
        if size_weight is not None:
            label.setFont(
                _font(
                    size_weight[0],
                    size_weight[1],
                    width=LABEL_WIDTH if label.objectName() in _WIDE_LABELS else UI_BASE_WIDTH,
                )
            )
        else:
            label.setFont(_font(13, 400))
        _apply_label_palette(label, theme)

    for edit in root.findChildren(QLineEdit):
        edit.setFont(_font(13, 400))
    for editor in root.findChildren(QPlainTextEdit):
        editor.setFont(_font(13, 400))
        palette = editor.palette()
        palette.setColor(QPalette.ColorRole.Base, _color(theme, "panel"))
        palette.setColor(QPalette.ColorRole.Text, _color(theme, "ink"))
        editor.setPalette(palette)
    for combo in root.findChildren(QComboBox):
        combo.setFont(_font(13, 600))
    # Check/radio labels are laid out by the base style from their font
    # metrics; without an explicit Endfield font, CJK labels measure too
    # narrowly and collide with the indicator or get clipped.
    for checkbox in root.findChildren(QCheckBox):
        checkbox.setFont(_font(12, 400))
    for radio in root.findChildren(QRadioButton):
        radio.setFont(_font(12, 400))
    for view in root.findChildren(QAbstractItemView):
        # QListWidget inherits QAbstractItemView; the loop may visit it twice,
        # which is fine because the settings below are idempotent.
        if isinstance(view, QListWidget) or view.objectName() in {
            "trackList",
            "tagList",
            "candidateList",
            "rootsList",
        }:
            view.setFont(_font(12, 400))
            palette = view.palette()
            palette.setColor(QPalette.ColorRole.Base, _color(theme, "panel"))
            palette.setColor(QPalette.ColorRole.Text, _color(theme, "ink"))
            view.setPalette(palette)
    for progress in root.findChildren(QProgressBar):
        progress.setFont(_font(11, 500))
        palette = progress.palette()
        palette.setColor(QPalette.ColorRole.WindowText, _color(theme, "ink"))
        progress.setPalette(palette)
    for scroll in root.findChildren(QScrollArea):
        background = (
            _color(theme, "panel")
            if scroll.objectName() == "detailScroll"
            else _color(theme, "paper")
        )
        palette = scroll.palette()
        palette.setColor(QPalette.ColorRole.Base, background)
        palette.setColor(QPalette.ColorRole.Window, background)
        scroll.setPalette(palette)
        viewport = scroll.viewport()
        vp = viewport.palette()
        vp.setColor(QPalette.ColorRole.Base, background)
        vp.setColor(QPalette.ColorRole.Window, background)
        viewport.setPalette(vp)
