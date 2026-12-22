"""Typography and semantic-tone rules for the Endfield UI variant."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtGui import QFontMetricsF, QPalette
from PySide6.QtWidgets import QLabel, QWidget

from media_library.ui.endfield import endfield_tokens
from media_library.ui.endfield_polish import (
    _LABEL_FONTS,
    _MUTED,
    _TONE_COLOR,
    polish_endfield,
    set_text_tone,
)
from media_library.ui.paint_kit import (
    LABEL_WIDTH,
    SPACE_SCALE,
    TYPE_SCALE,
    UI_BASE_WIDTH,
    button_font,
    contains_cjk,
    ui_font,
)


def test_label_roles_and_spacing_use_the_shared_scale() -> None:
    sizes = {size for size, _weight in _LABEL_FONTS.values()}
    assert sizes == set(TYPE_SCALE.values()) == {11, 13, 15, 18, 24, 30, 38}
    assert tuple(SPACE_SCALE.values()) == (4, 8, 12, 16, 24, 32)


def test_ui_locales_use_slash_or_bar_instead_of_middle_dot() -> None:
    locales = Path(__file__).resolve().parents[1] / "src" / "media_library" / "locales"
    for name in ("zh_CN.json", "en.json", "ja.json"):
        assert "·" not in (locales / name).read_text(encoding="utf-8")


def _advance(font, text: str) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def test_saira_width_axis_expands_latin_labels(qapp) -> None:
    normal = ui_font(20, 600, width=100)
    base = ui_font(20, 600, width=UI_BASE_WIDTH)
    wide = ui_font(20, 600, width=LABEL_WIDTH)
    assert normal.families()[0] == "Saira"
    sample = "MEDIA LIBRARY 2026"
    assert _advance(base, sample) > _advance(normal, sample)
    assert _advance(wide, "LIBRARY") > _advance(base, "LIBRARY")


def test_tabular_figures_keep_changing_numbers_from_shifting(qapp) -> None:
    font = ui_font(14, 600)
    widths = {_advance(font, digit * 5) for digit in "0123456789"}
    assert len(widths) == 1


def test_language_font_stack_uses_japanese_gothic_fallback(qapp) -> None:
    from media_library.ui.paint_kit import set_ui_language, ui_families

    set_ui_language("ja")
    try:
        assert ui_families() == [
            "Saira",
            "Segoe UI",
            "Yu Gothic UI",
            "Meiryo UI",
            "Microsoft YaHei UI",
        ]
        assert ui_font(13, 500).families()[:3] == ["Saira", "Segoe UI", "Yu Gothic UI"]
        assert contains_cjk("コピー") is True
    finally:
        set_ui_language("zh_CN")
    assert ui_font(13, 600).families()[:3] == ["Saira", "Segoe UI", "Microsoft YaHei UI"]


def test_button_font_uses_regular_weight_for_dense_cjk_button_labels(qapp) -> None:
    # Microsoft YaHei UI maps weight 600/700 to Bold; dense characters such as
    # 管 in 管理目录 merge strokes at 13px. CJK button labels use regular 500,
    # while Latin-only labels keep the heavier Saira face.
    assert contains_cjk("管理目录") is True
    assert contains_cjk("Scan library") is False
    for weight in (600, 700, 800):
        assert button_font("管理目录", weight=weight).weight() == 500
    assert button_font("Scan", weight=700).weight() == 700
    assert button_font("Yes", size=13, weight=600).weight() == 600
    assert button_font("管理目录", size=11, weight=600).pixelSize() == 11


def test_polish_uses_wide_label_axis_for_uppercase_eyebrows_only(qapp) -> None:
    parent = QWidget()
    eyebrow = QLabel("eyebrow", parent)
    eyebrow.setObjectName("eyebrow")
    value = QLabel("value", parent)
    value.setObjectName("resultsLabel")
    polish_endfield(parent)
    eyebrow_width = _advance(eyebrow.font(), "COLLECTION")
    assert eyebrow_width == _advance(ui_font(11, 700, width=LABEL_WIDTH), "COLLECTION")
    assert eyebrow_width != _advance(ui_font(11, 700, width=UI_BASE_WIDTH), "COLLECTION")
    assert _advance(value.font(), "COLLECTION") == _advance(
        ui_font(13, 700, width=UI_BASE_WIDTH), "COLLECTION"
    )


def test_attention_and_muted_tones_are_readable_ink_not_signal_or_red(qapp) -> None:
    assert set(_TONE_COLOR) == {"ink", "muted", "attention", "on_signal"}
    assert set(_TONE_COLOR.values()) == {"ink", "ink2", "on_signal"}
    parent = QWidget()
    label = QLabel("status", parent)
    for theme, ink, muted, on_signal in (
        ("default", "#161616", "#5C5C5C", "#161616"),
        ("dark", "#EDEDED", "#A3A3A3", "#161616"),
    ):
        parent.setProperty("endfieldTheme", theme)
        set_text_tone(label, "attention")
        assert label.palette().color(QPalette.ColorRole.WindowText).name().upper() == ink
        set_text_tone(label, "muted")
        assert label.palette().color(QPalette.ColorRole.WindowText).name().upper() == muted
        # Selected rows sit on the signal fill; their labels switch to the
        # on_signal ink so dark mode clears 16:1 instead of white-on-yellow.
        set_text_tone(label, "on_signal")
        assert label.palette().color(QPalette.ColorRole.WindowText).name().upper() == on_signal
    with pytest.raises(ValueError, match="Unknown text tone"):
        set_text_tone(label, "danger")


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[index : index + 2], 16) / 255.0 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_archive_palette_contrast_rules() -> None:
    for theme in ("default", "dark"):
        tokens = endfield_tokens(theme)
        # The ink text placed on an accent fill is always highly readable;
        # secondary text is readable on paper/panel.
        assert _contrast(tokens["on_signal"], tokens["signal"]) >= 7.0
        assert _contrast(tokens["ink2"], tokens["paper"]) >= 4.5
        assert _contrast(tokens["ink2"], tokens["panel"]) >= 4.5
        # The accent itself must never be used as light-theme text or a hairline:
        # it has almost no contrast against either light surface.
        if theme == "default":
            assert _contrast(tokens["signal"], tokens["paper"]) < 1.5
            assert _contrast(tokens["signal"], tokens["panel"]) < 1.5
            assert _contrast(tokens["trace"], tokens["paper"]) >= 10.0
        else:
            assert tokens["trace"] == tokens["signal"]
            assert _contrast(tokens["trace"], tokens["paper"]) >= 10.0


def _label_object_names() -> dict[str, set[str]]:
    """Static label objectNames declared in ``ui/`` (name -> files)."""
    ui_dir = Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui"
    pattern = re.compile(r"(\w+)\s*=\s*(?:[\w.]+\.)?(?:QLabel|ElidedLabel|WrappedLabel)\(")
    found: dict[str, set[str]] = {}
    for path in sorted(ui_dir.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            var = match.group(1)
            tail = text[match.end() : match.end() + 1800]
            named = re.search(
                rf"{re.escape(var)}\.setObjectName\(\s*[\"']([^\"']+)[\"']",
                tail,
            )
            if named:
                found.setdefault(named.group(1), set()).add(path.name)
    return found


def test_every_static_label_has_a_typography_role() -> None:
    # New dialogs must register label objectNames in ``_LABEL_FONTS`` instead
    # of silently falling back to 13/400 ink.
    names = _label_object_names()
    assert len(names) >= 90
    missing = {name: sorted(files) for name, files in names.items() if name not in _LABEL_FONTS}
    assert missing == {}
    for name in names:
        assert name in _LABEL_FONTS


def test_lazily_built_workspaces_are_polished_after_opening(qapp, tmp_path: Path) -> None:
    # RV-1 guard: pages built after MainWindow.__init__ are not covered by the
    # startup polish_endfield(self) call, so every lazily opened workspace must
    # still end up with pixel-sized role fonts from the shared type scale.
    from media_library.app import bootstrap
    from media_library.ui.main_window import ALL_VIEW, MIXED_VIEW, MainWindow

    win = MainWindow(bootstrap(tmp_path / "home", console_log=False))
    try:
        assert win.current_category == ALL_VIEW
        for category in ("images", MIXED_VIEW):
            win._nav_buttons[category].click()
            qapp.processEvents()
        labels = win.findChildren(QLabel)
        assert labels
        allowed_sizes = set(TYPE_SCALE.values())
        for label in labels:
            size = label.font().pixelSize()
            assert size in allowed_sizes, f"{label.objectName()}: unpolished pixel size {size}"
            role = _LABEL_FONTS.get(label.objectName())
            if role is not None:
                assert (size, label.font().weight()) == role, label.objectName()
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_secondary_dialog_copy_registers_as_muted() -> None:
    muted = {
        "collectionsCoverLabel",
        "collectionsEmpty",
        "collectionsListHint",
        "collectionsMembersHint",
        "collectionsStats",
        "collectionsStatus",
        "collectionPickerCount",
        "collectionPickerMessage",
        "duplicatesStatus",
        "duplicatesSummary",
        "similarStatus",
        "similarSummary",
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
    }
    assert muted <= _MUTED


def test_all_text_background_token_pairs_meet_contrast() -> None:
    normal_pairs = (
        ("ink", "paper"),
        ("ink", "panel"),
        ("ink", "chip"),
        ("ink2", "paper"),
        ("ink2", "panel"),
        ("ink2", "chip"),
        ("danger", "paper"),
        ("danger", "panel"),
        ("on_signal", "signal"),
        ("command_text", "command"),
        ("command_text", "command_hover"),
        ("command_muted", "command"),
        ("command_muted", "command_hover"),
    )
    for theme in ("default", "dark"):
        tokens = endfield_tokens(theme)
        for foreground, background in normal_pairs:
            ratio = _contrast(tokens[foreground], tokens[background])
            assert ratio >= 4.5, f"{theme}: {foreground} on {background} = {ratio:.2f}"
        # The trace line only needs 3:1 as a non-text indicator, but the
        # archive palette actually clears 10:1 in both themes.
        assert _contrast(tokens["trace"], tokens["paper"]) >= 3.0
        assert _contrast(tokens["trace"], tokens["panel"]) >= 3.0
