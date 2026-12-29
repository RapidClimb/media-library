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
    "brandTitle": (18, 800),
    "brandTagline": (11, 400),
    "sectionLabel": (11, 700),
    "sidebarNoteTitle": (13, 700),
    "sidebarNoteBody": (11, 400),
    "sidebarStage": (11, 400),
    "eyebrow": (11, 700),
    "pageTitle": (38, 800),
    "settingsPageTitle": (30, 800),
    "settingsSidebarTitle": (24, 800),
    "settingsVersionLabel": (11, 400),
    "dialogTitle": (24, 800),
    "dialogDescription": (13, 400),
    "dialogHint": (13, 400),
    "fieldLabel": (13, 600),
    "detailTitle": (24, 800),
    "detailCover": (18, 800),
    "detailEmptyTitle": (18, 800),
    "detailEmptyText": (13, 400),
    "detailKey": (11, 700),
    "detailValue": (13, 400),
    "listRowPrimary": (13, 600),
    "listRowSecondary": (11, 400),
    "listRowTertiary": (11, 400),
    "availabilityBadge": (11, 700),
    "emptyTitle": (30, 800),
    "emptyDescription": (13, 400),
    "emptyRoots": (13, 400),
    "emptyRootsHeading": (13, 400),
    "resultsLabel": (13, 700),
    "scanStatus": (13, 400),
    "gameStatus": (13, 400),
    "sortLabel": (13, 500),
    "languageLabel": (13, 500),
    "metadataProgressLabel": (13, 600),
    "textIndexProgressLabel": (13, 600),
    "metadataHint": (13, 400),
    "metadataStatus": (13, 400),
    "metadataBinding": (13, 400),
    "metadataGroupLabel": (11, 700),
    "activityRowTitle": (13, 700),
    "activityRowStatus": (11, 700),
    "activityRowProgressLabel": (11, 400),
    "activityRowSummary": (13, 400),
    "activityRowMeta": (11, 400),
    "activitySummary": (13, 600),
    "activityEmpty": (13, 400),
    "selectionCount": (13, 700),
    "tagDropLabel": (13, 600),
    "receiptAction": (13, 700),
    "receiptSummary": (13, 600),
    "receiptStatus": (13, 600),
    "receiptDetails": (13, 400),
    "textIndexStatus": (13, 400),
    "healthSyncStatus": (13, 400),
    "dropHintLabel": (13, 600),
    "moveWarning": (13, 400),
    "hintLabel": (13, 400),
    "sectionHeading": (13, 700),
    "tagFilterSummary": (13, 600),
    "settingsIntro": (13, 400),
    "settingsSectionTitle": (15, 800),
    "settingsItemTitle": (13, 700),
    "settingsMetric": (13, 600),
    "settingsHint": (13, 400),
    "aboutVersionLabel": (18, 800),
    "guideSectionTitle": (18, 800),
    "guideBody": (13, 400),
    "playerHeaderTitle": (15, 800),
    "playerNowMeta": (11, 600),
    "playerContext": (11, 400),
    "playlistTitle": (15, 800),
    "playlistContext": (11, 400),
    "footerHeading": (11, 700),
    "optionLabel": (11, 600),
    "playerOptionValue": (13, 700),
    "playerNotice": (11, 600),
    "abLoopLabel": (11, 400),
    "stateBadge": (11, 700),
    "timeLabel": (11, 600),
    "imageName": (13, 700),
    "imageCounter": (13, 400),
    "compareCellName": (13, 600),
    "compareCellMeta": (11, 600),
    "compareInfo": (13, 600),
    "labTitle": (18, 800),
    "labSubtitle": (13, 400),
    "engineChip": (11, 700),
    # Reader page roles (reading mode: chapter heading over 17px body).
    "readerChapterTitle": (18, 800),
    "readerComicTitle": (18, 800),
    "readerMessage": (15, 600),
    "readerPage": (15, 600),
    "readerProgress": (13, 700),
    "readerTocTitle": (15, 800),
    # Dialog status / summary roles (stage-1 UI audit: these use to fall back
    # to 13/400 ink and flatten the hierarchy of older dialogs).
    "collectionsCoverLabel": (11, 400),
    "collectionsEmpty": (13, 400),
    "collectionsListHint": (13, 400),
    "collectionsMembersHint": (13, 400),
    "collectionsStats": (13, 400),
    "collectionsStatus": (13, 400),
    "collectionsWorkspaceDescription": (13, 400),
    "commandPaletteStatus": (13, 400),
    "collectionPickerCount": (13, 400),
    "collectionPickerMessage": (13, 400),
    "duplicatesErrors": (13, 400),
    "duplicatesStatus": (13, 400),
    "duplicatesSummary": (13, 400),
    "duplicatePagesStatus": (13, 400),
    "duplicatePagesSummary": (13, 400),
    "duplicatePagesIssues": (13, 400),
    "similarErrors": (13, 400),
    "similarStatus": (13, 400),
    "similarSummary": (13, 400),
    "decisionSelection": (13, 400),
    "decisionStatus": (13, 400),
    "cleanupSummary": (13, 400),
    "cleanupStatus": (13, 400),
    "unavailableSummary": (13, 600),
    "unavailableEmptyTitle": (18, 800),
    "unavailableEmptyDescription": (13, 400),
    "gameActionTrackingHint": (13, 400),
    "gameActionsStatus": (13, 400),
    "imageBreadcrumb": (13, 400),
    "imageHeaderCounter": (11, 600),
    "imageWrapHint": (13, 400),
    "imageZoom": (11, 600),
    "importPreviewRootsHint": (13, 400),
    "importPreviewCandidatesHint": (13, 400),
    "importPreviewSelectedRoots": (13, 600),
    "importPreviewExeReason": (13, 400),
    "importPreviewSummary": (13, 400),
    "importPreviewStatus": (13, 400),
    "maintenanceAttentionSummary": (13, 600),
    "maintenanceRootsSummary": (13, 600),
    "maintenanceMissingSummary": (13, 600),
    "maintenanceFingerprintSummary": (13, 600),
    "maintenanceFingerprintStats": (13, 600),
    "maintenanceMissingHint": (13, 400),
    "maintenanceCandidateHint": (13, 400),
    "maintenanceFingerprintStatus": (13, 400),
    "maintenanceStatus": (13, 400),
    "moveHistoryStatus": (13, 400),
    "queueNextLabel": (13, 600),
    "queueHintLabel": (13, 400),
    "queueStatusLabel": (13, 400),
    "searchPreviewTitle": (15, 700),
    "searchPreviewMeta": (13, 400),
    "searchPreviewPath": (13, 400),
    "searchPreviewCounter": (13, 600),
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
    "listRowSecondary",
    "listRowTertiary",
    "emptyDescription",
    "emptyRoots",
    "emptyRootsHeading",
    "guideBody",
    "playerContext",
    "playerNowMeta",
    "playlistContext",
    "searchPreviewMeta",
    "searchPreviewPath",
    "footerHeading",
    "optionLabel",
    "playerNotice",
    "abLoopLabel",
    "labSubtitle",
    "imageCounter",
    "compareCellMeta",
    "readerMessage",
    # Secondary dialog copy: hints, status lines and summaries read as ink2
    # instead of competing with the primary content.
    "collectionsCoverLabel",
    "collectionsEmpty",
    "collectionsListHint",
    "collectionsMembersHint",
    "collectionsStats",
    "collectionsStatus",
    "collectionsWorkspaceDescription",
    "collectionPickerCount",
    "collectionPickerMessage",
    "receiptSummary",
    "receiptStatus",
    "receiptDetails",
    "duplicatesStatus",
    "duplicatesSummary",
    "duplicatePagesStatus",
    "duplicatePagesSummary",
    "duplicatePagesIssues",
    "similarStatus",
    "similarSummary",
    "decisionSelection",
    "decisionStatus",
    "cleanupSummary",
    "cleanupStatus",
    "unavailableSummary",
    "unavailableEmptyDescription",
    "gameActionTrackingHint",
    "gameActionsStatus",
    "imageBreadcrumb",
    "imageWrapHint",
    "importPreviewRootsHint",
    "importPreviewCandidatesHint",
    "importPreviewExeReason",
    "importPreviewSummary",
    "importPreviewStatus",
    "maintenanceMissingHint",
    "maintenanceCandidateHint",
    "maintenanceFingerprintStatus",
    "maintenanceStatus",
    "moveHistoryStatus",
    "textIndexStatus",
    "healthSyncStatus",
    "activityRowMeta",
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
    "playerNowMeta",
}

_TONE_COLOR = {
    "ink": "ink",
    "muted": "ink2",
    "attention": "ink",
    # Text that sits on the signal fill (selected rows, highlighted panels):
    # white ink on signal yellow is only 1.15:1 in dark mode, so selected rows flip
    # their labels to the same foreground the palette uses for HighlightedText.
    "on_signal": "on_signal",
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
        checkbox.setFont(_font(13, 400))
    for radio in root.findChildren(QRadioButton):
        radio.setFont(_font(13, 400))
    for view in root.findChildren(QAbstractItemView):
        # QListWidget inherits QAbstractItemView; the loop may visit it twice,
        # which is fine because the settings below are idempotent.
        if isinstance(view, QListWidget) or view.objectName() in {
            "trackList",
            "tagList",
            "candidateList",
            "rootsList",
        }:
            view.setFont(_font(13, 400))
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
            if scroll.objectName() in {"detailScroll", "playerSideScroll"}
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
