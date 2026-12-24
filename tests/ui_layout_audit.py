"""Layout audit helpers for high-DPI dialog regression checks.

The helpers walk a rendered widget tree and report geometry defects that a
plain ``QWidget.grab()`` at 100 % offscreen scaling misses:

* wrapped labels whose allocated height is smaller than ``heightForWidth``
  (the Windows 150 % "About" clipping regression);
* buttons whose width is below their ``sizeHint`` (clipped labels);
* visible children that overflow their parent widget's rectangle outside of
  scroll areas;
* single-line labels whose text is wider/taller than their box, or whose text
  shapes with .notdef tofu glyphs (RV-8 / RV-9 / RV-17);
* semantic colour-token contrast ratios in both themes (RV-7 / RV-14 / RV-17);
* scroll pages wider than their viewport (RV-18 / RV-26);
* multi-line list rows shorter than their wrapped text (RV-20 / RV-26);
* stretched empty-state labels and multi-row / orphaned selection bar
  layouts (RV-19 / RV-21 / RV-26).

They are shared by ``tests/test_ui_layout_audit.py`` (offscreen pytest) and
``scripts/ui_layout_smoke.py`` (real Windows platform at 100/125/150 %).
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QLabel,
    QListWidget,
    QScrollArea,
    QWidget,
)

from media_library.ui.dialog_scaffold import EmptyState, WrappedLabel

_MAX_WIDGET_SIZE = 16777215  # QWIDGETSIZE_MAX
_TOLERANCE = 1


@dataclass(frozen=True)
class LayoutFinding:
    """One geometry defect in a rendered widget tree."""

    kind: str
    widget: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.kind}] {self.widget}: {self.detail}"


def _describe(widget: QWidget) -> str:
    name = widget.objectName()
    cls = type(widget).__name__
    return f"{cls}({name})" if name else cls


def audit_wrapped_labels(root: QWidget) -> list[LayoutFinding]:
    """Flag visible wrapped labels that cannot fit their text in their height."""
    findings: list[LayoutFinding] = []
    for label in root.findChildren(QLabel):
        if not label.isVisibleTo(root):
            continue
        if not label.wordWrap():
            continue
        capped = isinstance(label, WrappedLabel) or label.maximumWidth() < _MAX_WIDGET_SIZE
        if not capped:
            continue
        if not label.text().strip():
            continue
        width = label.width()
        height = label.height()
        if width <= 0 or height <= 0:
            continue
        needed = label.heightForWidth(width)
        if needed > height + _TOLERANCE:
            findings.append(
                LayoutFinding(
                    "wrapped-label-clipped",
                    _describe(label),
                    f"height {height} < heightForWidth({width}) {needed}",
                )
            )
    return findings


def _nav_elided(button: QAbstractButton) -> str | None:
    """Return the elided label of a nav ChamferButton when it does not fit."""
    from PySide6.QtGui import QFontMetrics

    from media_library.ui.endfield_widgets import button_font, elide, text_width

    raw = button.text().strip()
    label = raw
    if button.objectName() in {"navButton", "settingsNavButton"}:
        parts = raw.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            label = parts[1]
    label = label.replace("&&", "&")
    count = getattr(button, "_nav_count", "")
    count_font = button_font("", size=11, weight=700)
    badge_width = max(34, QFontMetrics(count_font).horizontalAdvance(count) + 14) if count else 0
    # Painted geometry in ChamferButton._paint_nav: 14px inset + 26px code
    # column + 4px gap on the left, 12px inset and optional badge on the right.
    label_width = button.width() - 14 - 26 - 4 - 12 - (badge_width + 8 if count else 0)
    label_font = button_font(label, size=13, weight=800 if button.isChecked() else 600)
    if label_width <= 0:
        return label
    if text_width(label, label_font) <= label_width + _TOLERANCE:
        return None
    elided = elide(label, label_font, label_width)
    return elided if elided != label else None


def audit_button_clipping(root: QWidget) -> list[LayoutFinding]:
    """Flag visible buttons narrower than the width their text needs."""
    findings: list[LayoutFinding] = []
    for button in root.findChildren(QAbstractButton):
        if not button.isVisibleTo(root):
            continue
        if not button.text().strip():
            continue
        if type(button).__name__ == "ChamferButton" and button._kind() == "nav":
            # Nav rows paint an elided label inside a fixed-width rail; their
            # sizeHint (196px) is a design constant, not the text requirement.
            elided = _nav_elided(button)
            if elided is not None:
                findings.append(
                    LayoutFinding(
                        "button-clipped",
                        _describe(button),
                        f"nav label elided to {elided!r} (text {button.text()!r})",
                    )
                )
            continue
        hint = button.sizeHint().width()
        available = button.width()
        if available + _TOLERANCE < min(hint, button.maximumWidth()):
            findings.append(
                LayoutFinding(
                    "button-clipped",
                    _describe(button),
                    f"width {available} < sizeHint {hint} (text {button.text()!r})",
                )
            )
    return findings


def _inside_scroll_area(widget: QWidget, root: QWidget) -> bool:
    parent = widget.parentWidget()
    while parent is not None and parent is not root:
        if isinstance(parent, QAbstractScrollArea):
            return True
        parent = parent.parentWidget()
    return False


def audit_child_overflow(root: QWidget) -> list[LayoutFinding]:
    """Flag visible widgets extending past their parent's rectangle."""
    findings: list[LayoutFinding] = []
    for widget in root.findChildren(QWidget):
        if not widget.isVisibleTo(root):
            continue
        parent = widget.parentWidget()
        if parent is None:
            continue
        if isinstance(widget, QAbstractScrollArea) or _inside_scroll_area(widget, root):
            continue
        rect = parent.rect()
        geometry = widget.geometry()
        over_right = geometry.right() - rect.right()
        over_bottom = geometry.bottom() - rect.bottom()
        over_left = rect.left() - geometry.left()
        over_top = rect.top() - geometry.top()
        worst = max(over_right, over_bottom, over_left, over_top)
        if worst > _TOLERANCE:
            findings.append(
                LayoutFinding(
                    "child-overflow",
                    _describe(widget),
                    (
                        f"geometry {geometry.x()},{geometry.y()} "
                        f"{geometry.width()}x{geometry.height()} overflows "
                        f"{_describe(parent)} {parent.width()}x{parent.height()} "
                        f"by {worst}px"
                    ),
                )
            )
    return findings


def _layout_contains_widget(layout, widget: QWidget) -> bool:
    """Return True when *widget* is placed by *layout* or one of its sub-layouts."""
    if layout is None:
        return False
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is widget:
            return True
        sub_layout = item.layout()
        if sub_layout is not None and _layout_contains_widget(sub_layout, widget):
            return True
    return False


def audit_sibling_overlap(root: QWidget) -> list[LayoutFinding]:
    """Flag visible layout-managed siblings whose rectangles intersect.

    Dialogs can be shorter than their content (for example 1040x720 at 150 %
    DPI).  When a box layout runs out of height it overlaps items instead of
    clipping them, which a size check alone cannot see.  Only widgets placed
    by their parent's layout are compared, so deliberately free-floating
    overlays (manually positioned children) are ignored.
    """
    findings: list[LayoutFinding] = []
    seen_pairs: set[tuple[int, int]] = set()
    parents: list[QWidget] = [root]
    parents.extend(root.findChildren(QWidget))
    for parent in parents:
        layout = parent.layout()
        if layout is None or (parent is not root and not parent.isVisibleTo(root)):
            continue
        children = [
            child
            for child in parent.findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly
            )
            if child.isVisibleTo(root)
            and child.width() > 0
            and child.height() > 0
            and _layout_contains_widget(layout, child)
        ]
        for index, first in enumerate(children):
            for second in children[index + 1 :]:
                pair = (id(first), id(second))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                intersection = first.geometry().intersected(second.geometry())
                if intersection.width() > _TOLERANCE and intersection.height() > _TOLERANCE:
                    findings.append(
                        LayoutFinding(
                            "sibling-overlap",
                            f"{_describe(first)} / {_describe(second)}",
                            (
                                f"overlap {intersection.width()}x{intersection.height()}px "
                                f"inside {_describe(parent)} "
                                f"({first.geometry().x()},{first.geometry().y()} "
                                f"{first.width()}x{first.height()} vs "
                                f"{second.geometry().x()},{second.geometry().y()} "
                                f"{second.width()}x{second.height()})"
                            ),
                        )
                    )
    return findings


# ---------------------------------------------------------------- RV-17 guards
def audit_label_fit(root: QWidget) -> list[LayoutFinding]:
    """Flag visible single-line labels whose text is wider than their box.

    RV-9 / RV-10 showed that Qt happily clips a non-wrapping QLabel (detail
    keys, sidebar brand) without any geometry warning.  ElidedLabel and
    word-wrapped / WrappedLabel copy are excluded: the former elides on
    purpose and the latter is covered by :func:`audit_wrapped_labels`.

    Width is measured with ``QFontMetrics.horizontalAdvance`` (Qt's own layout
    metric, including letter-spacing and fallback shaping) rather than the
    conservative per-em CJK budget estimate in ``paint_kit.text_width``: that
    estimate deliberately over-reserves width for layout budgets and reports
    false positives on native DirectWrite proportional kana advances.
    """
    from media_library.ui.endfield_widgets import ElidedLabel

    findings: list[LayoutFinding] = []
    for label in root.findChildren(QLabel):
        if not label.isVisibleTo(root) or label.wordWrap():
            continue
        if isinstance(label, ElidedLabel):
            continue
        text = label.text()
        if not text.strip():
            continue
        if label.textFormat() == Qt.TextFormat.RichText or (
            text.lstrip().startswith("<") and ">" in text
        ):
            continue
        width = label.contentsRect().width()
        height = label.height()
        if width <= 0 or height <= 0:
            continue
        needed = QFontMetrics(label.font()).horizontalAdvance(text)
        if needed > width + _TOLERANCE:
            findings.append(
                LayoutFinding(
                    "label-clipped",
                    _describe(label),
                    f"text needs {needed}px > width {width} (text {text!r})",
                )
            )
        needed_height = min(label.sizeHint().height(), QFontMetrics(label.font()).height())
        if height + _TOLERANCE < needed_height:
            findings.append(
                LayoutFinding(
                    "label-clipped",
                    _describe(label),
                    f"height {height} < line height {needed_height} (text {text!r})",
                )
            )
    return findings


def missing_glyphs(text: str, font: QFont) -> tuple[int, tuple[str, ...]]:
    """Return ``(glyph 0 count, families)`` when shaping *text* with *font*.

    RV-8: ``QFontMetrics.inFontUcs4`` consults one family and misses Qt's
    per-run fallback, so it cannot see a tofu box.  ``QTextLayout`` does the
    real shaping: a glyph index of 0 (.notdef) is exactly the box users saw
    for "继续 2 ▾" (the caret fell into Saira, which lacks U+25BE).

    Shape with the widget's own QFont rather than rebuilding one from
    pixel size / weight / families: a rebuilt font loses the Saira variable
    width axis value (wdth 125 on wide labels), and offscreen Qt then routes
    every CJK glyph to Saira's .notdef instead of the fallback family.
    """
    from PySide6.QtGui import QTextLayout

    missing = 0
    families: set[str] = set()
    for line_text in text.splitlines() or [text]:
        if not line_text:
            continue
        layout = QTextLayout(line_text, font)
        layout.beginLayout()
        line = layout.createLine()
        if line.isValid():
            line.setLineWidth(1_000_000)
        layout.endLayout()
        for run in line.glyphRuns():
            zeros = sum(1 for glyph in run.glyphIndexes() if glyph == 0)
            if zeros:
                missing += zeros
                families.add(run.rawFont().familyName())
    return missing, tuple(sorted(families))


def _missing_for(text: str, font: QFont) -> tuple[int, tuple[str, ...]]:
    return missing_glyphs(text, font)


def audit_glyph_coverage(root: QWidget) -> list[LayoutFinding]:
    """Flag visible text that shapes with .notdef glyphs (tofu boxes).

    RV-8: push-button labels drop a trailing ``▾`` first because it is
    painted as a small triangle; tooltips are plain-text widgets and are
    checked with the UI tooltip font.
    """
    from media_library.ui.paint_kit import button_text, split_button_caret, ui_font

    findings: list[LayoutFinding] = []

    def check(widget: QWidget, text: str, font: QFont, source: str) -> None:
        if not text.strip():
            return
        missing, families = _missing_for(text, font)
        if missing:
            findings.append(
                LayoutFinding(
                    "glyph-missing",
                    _describe(widget),
                    f"{source}: {missing} tofu glyph(s) via {', '.join(families)} in {text!r}",
                )
            )

    for widget in [root, *root.findChildren(QWidget)]:
        if not widget.isVisibleTo(root):
            continue
        if isinstance(widget, QAbstractButton):
            label = split_button_caret(button_text(widget.text()))[0]
            check(widget, label, widget.font(), "label")
        elif isinstance(widget, QLabel):
            text = widget.text()
            if not (text.lstrip().startswith("<") and ">" in text):
                check(widget, text, widget.font(), "label")
        tooltip = widget.toolTip()
        if tooltip:
            check(widget, tooltip, ui_font(13, 500), "tooltip")
    return findings


CONTRAST_TEXT_MIN = 4.5
CONTRAST_NON_TEXT_MIN = 3.0
# (state, foreground token, background token, minimum ratio)
CONTRAST_PAIRS: tuple[tuple[str, str, str, float], ...] = (
    # ordinary text on the three surfaces
    ("normal", "ink", "paper", CONTRAST_TEXT_MIN),
    ("normal", "ink", "panel", CONTRAST_TEXT_MIN),
    ("normal", "ink", "chip", CONTRAST_TEXT_MIN),
    ("normal", "ink2", "paper", CONTRAST_TEXT_MIN),
    ("normal", "ink2", "panel", CONTRAST_TEXT_MIN),
    ("normal", "ink2", "chip", CONTRAST_TEXT_MIN),
    # command rail and menu overlays
    ("normal", "command_text", "command", CONTRAST_TEXT_MIN),
    ("normal", "command_muted", "command", CONTRAST_TEXT_MIN),
    ("normal", "command_text", "command_hover", CONTRAST_TEXT_MIN),
    ("normal", "command_muted", "command_hover", CONTRAST_TEXT_MIN),
    # danger copy
    ("normal", "danger", "paper", CONTRAST_TEXT_MIN),
    ("normal", "danger", "panel", CONTRAST_TEXT_MIN),
    ("normal", "danger", "chip", CONTRAST_TEXT_MIN),
    # selected rows / cards / signal fills (RV-7, RV-13)
    ("selected", "ink", "chip", CONTRAST_TEXT_MIN),
    ("selected", "ink2", "chip", CONTRAST_TEXT_MIN),
    ("selected", "ink", "panel", CONTRAST_TEXT_MIN),
    ("selected", "ink2", "panel", CONTRAST_TEXT_MIN),
    ("selected", "on_signal", "signal", 7.0),
    # disabled copy stays ink2 on paper / panel / chip (same ratios as muted)
    ("disabled", "ink2", "paper", CONTRAST_TEXT_MIN),
    ("disabled", "ink2", "panel", CONTRAST_TEXT_MIN),
    ("disabled", "ink2", "chip", CONTRAST_TEXT_MIN),
    # non-text indicators: focus brackets, selection trace bar / card border,
    # empty rating stars (RV-14), capacity progress fill below warning (RV-15)
    ("non-text", "trace", "paper", CONTRAST_NON_TEXT_MIN),
    ("non-text", "trace", "panel", CONTRAST_NON_TEXT_MIN),
    ("non-text", "trace", "chip", CONTRAST_NON_TEXT_MIN),
    ("non-text", "ink2", "panel", CONTRAST_NON_TEXT_MIN),
    ("non-text", "ink", "panel", CONTRAST_NON_TEXT_MIN),
)


def _relative_luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = []
    for index in (0, 2, 4):
        channel = int(value[index : index + 2], 16) / 255.0
        channels.append(
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        )
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG 2.x contrast ratio between two ``#RRGGBB`` colours."""
    high, low = sorted(
        (_relative_luminance(foreground), _relative_luminance(background)), reverse=True
    )
    return (high + 0.05) / (low + 0.05)


def audit_contrast(theme: str | None = None) -> list[LayoutFinding]:
    """Check the semantic foreground / background tokens for both themes."""
    from media_library.ui.endfield import endfield_tokens

    themes = (theme,) if theme else ("default", "dark")
    findings: list[LayoutFinding] = []
    for name in themes:
        tokens = endfield_tokens(name)
        for state, foreground, background, minimum in CONTRAST_PAIRS:
            ratio = contrast_ratio(tokens[foreground], tokens[background])
            if ratio + 1e-6 < minimum:
                findings.append(
                    LayoutFinding(
                        "contrast-low",
                        f"{name}/{state} {foreground} on {background}",
                        f"{ratio:.2f}:1 < {minimum}:1",
                    )
                )
    return findings


def audit_scroll_content_width(root: QWidget) -> list[LayoutFinding]:
    """Flag vertical scroll pages whose content is wider than the viewport.

    RV-18: the detail dossier's en / ja rows pushed ``detail_page`` past the
    332 px rail while horizontal scrolling was disabled, so the right side of
    values and footer buttons was silently clipped.  Any resizable scroll page
    with horizontal scrolling off must keep its content no wider than viewport.
    """
    findings: list[LayoutFinding] = []
    areas: list[QScrollArea] = []
    if isinstance(root, QScrollArea):
        areas.append(root)
    areas.extend(root.findChildren(QScrollArea))
    for area in areas:
        if not area.isVisibleTo(root):
            continue
        if area.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
            continue
        content = area.widget()
        if content is None or not content.isVisibleTo(root):
            continue
        viewport = area.viewport()
        if content.width() > viewport.width() + _TOLERANCE:
            findings.append(
                LayoutFinding(
                    "scroll-content-overflow",
                    _describe(area),
                    (
                        f"content {content.width()}px > viewport {viewport.width()}px "
                        f"({_describe(content)})"
                    ),
                )
            )
    return findings


def _list_item_font(view: QListWidget, item) -> QFont:
    font = item.font()
    return font if font.family() else view.font()


def _required_list_row_height(view: QListWidget, item) -> int:
    text = item.text()
    if not text.strip():
        return 0
    metrics = QFontMetrics(_list_item_font(view, item))
    line_height = max(1, metrics.lineSpacing())
    lines = max(1, len(text.split("\n")))
    needed = line_height * lines
    if view.wordWrap():
        width = max(1, view.viewport().width() - 24)
        bounds = metrics.boundingRect(
            QRect(0, 0, width, 1_000_000),
            int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere),
            text,
        )
        needed = max(needed, bounds.height())
    # Single-line rows are covered by label / button fit checks.  Only rows
    # that genuinely need more than one line are guarded here.
    if needed <= line_height:
        return 0
    return needed


def audit_multiline_list_rows(root: QWidget) -> list[LayoutFinding]:
    """Flag multi-line QListWidget rows shorter than their text requires.

    RV-20: collection and member entries contain two lines separated by ``\n``
    but Qt's default 30 px row height only paints the first line.  The guard
    also honours an attached item widget's minimum height, because two-line
    rows are painted by ``TwoLineRowWidget`` over their item rectangle.
    """
    findings: list[LayoutFinding] = []
    views: list[QListWidget] = []
    if isinstance(root, QListWidget):
        views.append(root)
    views.extend(root.findChildren(QListWidget))
    for view in views:
        if not view.isVisibleTo(root):
            continue
        for row in range(view.count()):
            item = view.item(row)
            if item is None or item.isHidden():
                continue
            needed = _required_list_row_height(view, item)
            if needed <= 0:
                continue
            widget = view.itemWidget(item)
            if widget is not None and widget.minimumHeight() > 0:
                needed = max(needed, widget.minimumHeight())
            rect = view.visualItemRect(item)
            if rect.height() <= 0:
                continue
            if rect.height() + _TOLERANCE < needed:
                findings.append(
                    LayoutFinding(
                        "list-row-height",
                        _describe(view),
                        (
                            f"row {row} height {rect.height()}px < required {needed}px "
                            f"(text {item.text()!r})"
                        ),
                    )
                )
    return findings


def _natural_label_height(label: QLabel) -> int:
    metrics = QFontMetrics(label.font())
    if label.wordWrap():
        width = max(1, label.contentsRect().width() or label.width())
        bounds = metrics.boundingRect(
            QRect(0, 0, width, 1_000_000),
            int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere),
            label.text() or " ",
        )
        return max(1, bounds.height())
    return max(label.sizeHint().height(), metrics.lineSpacing())


def audit_empty_state_geometry(root: QWidget) -> list[LayoutFinding]:
    """Flag vertically stretched labels in empty states (RV-19).

    An empty ``MoveHistoryDialog`` used to stretch its single remaining label
    to 263 px tall because the empty-state branch had no alignment stretch.
    EmptyState headings and descriptions (and the detail panel's named empty
    labels) must stay at their natural text height.
    """
    findings: list[LayoutFinding] = []
    labels: list[QLabel] = []
    seen: set[int] = set()

    def add(label: QLabel | None) -> None:
        if label is None or id(label) in seen or not label.isVisibleTo(root):
            return
        seen.add(id(label))
        labels.append(label)

    states: list[EmptyState] = []
    if isinstance(root, EmptyState):
        states.append(root)
    states.extend(root.findChildren(EmptyState))
    for state in states:
        if not state.isVisibleTo(root):
            continue
        add(state.title_label)
        add(state.description_label)

    empty_names = {"detailEmptyTitle", "detailEmptyText"}
    for label in root.findChildren(QLabel):
        if label.objectName() in empty_names:
            add(label)

    for label in labels:
        if not label.text().strip():
            continue
        width = label.width()
        height = label.height()
        if width <= 0 or height <= 0:
            continue
        needed = _natural_label_height(label)
        if needed > 0 and height > needed + _TOLERANCE:
            findings.append(
                LayoutFinding(
                    "empty-state-label-stretched",
                    _describe(label),
                    f"height {height}px > natural {needed}px (text {label.text()!r})",
                )
            )
    return findings


def audit_selection_bar_geometry(root: QWidget) -> list[LayoutFinding]:
    """Flag multi-row / orphaned selection action bars at default widths.

    RV-21: at 1120 px windows the selection bar used to wrap into 2-3 rows
    with orphan buttons and a ragged height.  At or above its single-row
    minimum width every visible item must share one row, stay inside the bar,
    and keep Clear selection pinned to the right margin.
    """
    from media_library.ui.paint_kit import SPACE_SCALE as S
    from media_library.ui.selection_bar import _SINGLE_ROW_MIN_WIDTH, SelectionActionBar

    findings: list[LayoutFinding] = []
    bars: list[SelectionActionBar] = []
    if isinstance(root, SelectionActionBar):
        bars.append(root)
    bars.extend(root.findChildren(SelectionActionBar))
    for bar in bars:
        if not bar.isVisibleTo(root) or bar.width() <= 0 or bar.height() <= 0:
            continue
        if bar.width() < _SINGLE_ROW_MIN_WIDTH:
            continue
        visible = [
            widget
            for widget in (
                bar.count_label,
                bar.tags_button,
                bar.collections_button,
                bar.metadata_button,
                bar.complete_button,
                bar.more_button,
                bar.clear_button,
            )
            if widget.isVisible()
        ]
        if not visible:
            continue
        rows: list[list[QWidget]] = []
        row_centers: list[int] = []
        for widget in visible:
            center = widget.geometry().center().y()
            for index, row_center in enumerate(row_centers):
                if abs(center - row_center) <= 2:
                    rows[index].append(widget)
                    break
            else:
                row_centers.append(center)
                rows.append([widget])
        if len(rows) > 1:
            orphan_rows = sum(1 for widgets in rows if len(widgets) == 1)
            findings.append(
                LayoutFinding(
                    "selection-bar-orphan-row",
                    _describe(bar),
                    (f"{len(rows)} rows at width {bar.width()}px ({orphan_rows} orphan row(s))"),
                )
            )
        if bar.clear_button.isVisible():
            clear = bar.clear_button.geometry()
            expected_right = bar.width() - S["md"]
            if abs((clear.x() + clear.width()) - expected_right) > _TOLERANCE:
                findings.append(
                    LayoutFinding(
                        "selection-bar-clear-unpinned",
                        _describe(bar),
                        (f"clear right edge {clear.x() + clear.width()}px != {expected_right}px"),
                    )
                )
        for index, first in enumerate(visible):
            for second in visible[index + 1 :]:
                intersection = first.geometry().intersected(second.geometry())
                if intersection.width() > _TOLERANCE and intersection.height() > _TOLERANCE:
                    findings.append(
                        LayoutFinding(
                            "selection-bar-overlap",
                            _describe(bar),
                            (
                                f"{_describe(first)} overlaps {_describe(second)} by "
                                f"{intersection.width()}x{intersection.height()}px"
                            ),
                        )
                    )
    return findings


def audit_layout(root: QWidget) -> list[LayoutFinding]:
    """Run all layout, text-fit, glyph and contrast checks on activated geometry."""
    from PySide6.QtCore import QCoreApplication, QEvent

    # Qt flushes LayoutRequest before painting.  Async row rebuilds (e.g.
    # DiskUsagePanel._render on job completion) can run inside the final
    # processEvents() of a settle loop and leave LayoutRequest queued; deliver
    # them and drain resulting resize/layout events so audits see the geometry
    # that will actually be painted rather than a pre-activation frame.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
    QCoreApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
    findings: list[LayoutFinding] = []
    findings.extend(audit_wrapped_labels(root))
    findings.extend(audit_label_fit(root))
    findings.extend(audit_button_clipping(root))
    findings.extend(audit_child_overflow(root))
    findings.extend(audit_sibling_overlap(root))
    findings.extend(audit_scroll_content_width(root))
    findings.extend(audit_multiline_list_rows(root))
    findings.extend(audit_empty_state_geometry(root))
    findings.extend(audit_selection_bar_geometry(root))
    findings.extend(audit_glyph_coverage(root))
    findings.extend(audit_contrast())
    return findings


def format_findings(label: str, findings: list[LayoutFinding]) -> str:
    lines = [f"{label}: {len(findings)} finding(s)"]
    lines.extend(f"  {finding}" for finding in findings)
    return "\n".join(lines)


# ---------------------------------------------------------------- shared scenario
# Both the pytest regression tests and ``scripts/ui_layout_smoke.py`` build the
# same seeded environment, window and dialog catalogue here so a defect found
# offscreen can be reproduced at real Windows DPI scaling.

AUDIT_LANGUAGES = ("zh_CN", "en", "ja")
AUDIT_DIALOG_SIZES = ((1000, 820), (860, 640), (1240, 960))
AUDIT_WINDOW_SIZES = ((1280, 800), (1120, 680), (1600, 900))
SETTINGS_SECTIONS = ("interface", "network", "sources", "storage", "about")


def _write_file(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)


def seed_audit_home(home) -> None:
    """Write a compact multi-category library used by the layout audits."""
    _write_file(home / "游戏" / "Orbit Foundry" / "Game.exe", b"exe")
    _write_file(
        home / "游戏" / "Orbit Foundry" / "notes.nfo",
        "<title>Orbit Foundry</title><plot>一座漂浮在云海上的铸造厂。</plot>",
    )
    _write_file(home / "视频" / "Clip" / "episode 1.mp4", b"x" * 1024)
    _write_file(home / "音声" / "Voice Album" / "track01.mp3", b"x" * 1024)
    _write_file(home / "待整理" / "inbox clip.mp4", b"x" * 1024)
    chronicle = home / "番剧" / "Coastal Chronicle"
    _write_file(chronicle / "episode01.mkv", b"x" * 1024)
    chapter = (
        "夜里落过一场雨，甲板上的灯影被水汽揉成一片模糊的黄。船从旧码头缓缓离岸，"
        "岸上的人声像退潮一样低下去，只剩轮机在舱底不停地数着节拍。\n\n"
    ) * 8
    _write_file(
        chronicle / "story.txt",
        "\n\n".join(f"第{index}章\n\n{chapter}" for index in (1, 2, 3)),
    )
    _write_file(
        chronicle / "episode01.srt",
        "1\n00:00:01,000 --> 00:00:03,000\n灯塔在雾里亮起\n\n",
    )
    _write_file(home / "阅读" / "夜航船.txt", chapter * 3)


def create_audit_env(home):
    """Bootstrap *home* (already seeded) and add tags, bookmark and positions."""
    from types import SimpleNamespace

    from media_library.app import bootstrap
    from media_library.reader import ReadingPositions, text_locator

    context = bootstrap(home, console_log=False)
    context.library.scan()
    context.text_index.refresh()
    items = context.library.list_items()
    game_item = next(item for item in items if item.name == "Orbit Foundry")
    voice_item = next(item for item in items if item.name == "Voice Album")
    story_item = next(item for item in items if item.name == "Coastal Chronicle")

    tag = context.tags.create_tag("ASMR", "highlights", "#5ad5c6")
    context.tags.set_manual_tags(voice_item.id, [tag.id])
    context.bookmarks.create_bookmark(
        "https://example.org/field-notes",
        "Field Notes — 设计参考",
        "长期收藏的工业设计与字体资料。",
        favorite=True,
        tag_ids=[tag.id],
    )
    collection = context.collections.create_collection("周末清单", "一些条目")
    context.collections.add_items(collection.id, [game_item.id, voice_item.id])
    positions = ReadingPositions(context.database)
    positions.save(home / "阅读" / "夜航船.txt", text_locator(0, 10), 12.0)
    positions.save_for_item(
        story_item.id,
        "story.txt",
        home / "番剧" / "Coastal Chronicle" / "story.txt",
        text_locator(0, 20),
        20.0,
    )
    return SimpleNamespace(
        home=home,
        context=context,
        items=items,
        game_item=game_item,
        voice_item=voice_item,
        story_item=story_item,
        inbox_file=home / "待整理" / "inbox clip.mp4",
    )


def create_audit_window(app, env):
    """Create the main window and wait until its initial scan has finished."""
    import time

    from media_library.ui.main_window import MainWindow

    window = MainWindow(env.context)
    window.resize(1280, 800)
    window.show()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        app.processEvents()
        if window._scan_started_once and not window._scanning:
            break
        time.sleep(0.01)
    app.processEvents()
    return window


def dialog_factories(env, window) -> dict:
    """Return ``name -> factory`` for every audited tool dialog."""
    from media_library.ui.bookmark_dialog import BookmarkDialog
    from media_library.ui.collections_dialog import CollectionsDialog
    from media_library.ui.continue_reading_dialog import ContinueReadingDialog
    from media_library.ui.continue_watching_dialog import ContinueWatchingDialog
    from media_library.ui.fulltext_hit_dialog import FullTextHitDialog
    from media_library.ui.fulltext_search_dialog import FullTextSearchDialog
    from media_library.ui.game_history_dialog import GameHistoryDialog
    from media_library.ui.import_preview_dialog import ImportPreviewDialog
    from media_library.ui.local_metadata_dialog import LocalMetadataDialog
    from media_library.ui.maintenance_dialog import MaintenanceDialog
    from media_library.ui.metadata_batch_dialog import MetadataBatchDialog
    from media_library.ui.metadata_derivation_dialog import MetadataDerivationDialog
    from media_library.ui.metadata_dialog import MetadataDialog
    from media_library.ui.metadata_health_dialog import MetadataHealthDialog
    from media_library.ui.move_dialog import MoveDialog
    from media_library.ui.move_history_dialog import MoveHistoryDialog
    from media_library.ui.roots_dialog import RootsDialog
    from media_library.ui.scan_rules_dialog import ScanRulesDialog
    from media_library.ui.settings_dialog import SettingsDialog
    from media_library.ui.tag_manager_dialog import TagManagerDialog
    from media_library.ui.tag_picker_dialog import TagAssignmentDialog, TagFilterDialog
    from media_library.ui.update_check_dialog import UpdateCheckDialog
    from media_library.update_check import UpdateCheckError

    class _OfflineUpdateChecker:
        def check(self):
            raise UpdateCheckError("unavailable", "layout audit")

    context = env.context
    from media_library.text_index import TextHit

    audit_root_id = context.library.list_roots()[0].id
    sample_hit = TextHit(
        item_id=env.game_item.id,
        source_kind="subtitle",
        relative_path="subtitles/zh.srt",
        chunk_index=2,
        snippet=(
            "A complete indexed subtitle snippet containing the query and enough context to wrap."
        ),
        chunk_offset=120,
        match_offset=126,
    )
    return {
        "settings": lambda: SettingsDialog(context, window),
        "fulltext": lambda: FullTextSearchDialog(context, window),
        "fulltext_hit": lambda: FullTextHitDialog(
            context, env.game_item.effective_title, sample_hit, "query", window
        ),
        "continue_reading": lambda: ContinueReadingDialog(context, window),
        "metadata": lambda: MetadataDialog(context, env.voice_item, window),
        "metadata_batch": lambda: MetadataBatchDialog(context, env.items[:3], window),
        "metadata_derivation": lambda: MetadataDerivationDialog(context, env.game_item, window),
        "metadata_health": lambda: MetadataHealthDialog(context, window),
        "local_metadata": lambda: LocalMetadataDialog(context, env.game_item, window),
        "roots": lambda: RootsDialog(context.library, context.translator, window),
        "scan_rules": lambda: ScanRulesDialog(
            context.library, context.translator, audit_root_id, window
        ),
        "collections": lambda: CollectionsDialog(context, window),
        "maintenance": lambda: MaintenanceDialog(context, window),
        "import_preview": lambda: ImportPreviewDialog(context, window),
        "tag_assignment": lambda: TagAssignmentDialog(context, [env.voice_item], window),
        "tag_filter": lambda: TagFilterDialog(context, [], "any", window),
        "tag_manager": lambda: TagManagerDialog(context, window),
        "bookmark": lambda: BookmarkDialog(context, None, window),
        "move": lambda: MoveDialog(context, str(env.inbox_file), window),
        "move_history": lambda: MoveHistoryDialog(context, window),
        "continue_watching": lambda: ContinueWatchingDialog(context, window),
        "game_history": lambda: GameHistoryDialog(
            context.games, env.game_item, context.translator, window
        ),
        "update_check": lambda: UpdateCheckDialog(context, window, checker=_OfflineUpdateChecker()),
    }


AUDIT_DIALOG_NAMES = (
    "settings",
    "fulltext",
    "fulltext_hit",
    "continue_reading",
    "metadata",
    "metadata_batch",
    "metadata_derivation",
    "metadata_health",
    "local_metadata",
    "roots",
    "scan_rules",
    "collections",
    "maintenance",
    "import_preview",
    "tag_assignment",
    "tag_filter",
    "tag_manager",
    "bookmark",
    "move",
    "move_history",
    "continue_watching",
    "game_history",
    "update_check",
)
