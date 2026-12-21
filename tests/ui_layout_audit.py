"""Layout audit helpers for high-DPI dialog regression checks.

The helpers walk a rendered widget tree and report geometry defects that a
plain ``QWidget.grab()`` at 100 % offscreen scaling misses:

* wrapped labels whose allocated height is smaller than ``heightForWidth``
  (the Windows 150 % "About" clipping regression);
* buttons whose width is below their ``sizeHint`` (clipped labels);
* visible children that overflow their parent widget's rectangle outside of
  scroll areas.

They are shared by ``tests/test_ui_layout_audit.py`` (offscreen pytest) and
``scripts/ui_layout_smoke.py`` (real Windows platform at 100/125/150 %).
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QLabel,
    QWidget,
)

from media_library.ui.dialog_scaffold import WrappedLabel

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


def audit_layout(root: QWidget) -> list[LayoutFinding]:
    """Run all layout checks and return every finding."""
    findings: list[LayoutFinding] = []
    findings.extend(audit_wrapped_labels(root))
    findings.extend(audit_button_clipping(root))
    findings.extend(audit_child_overflow(root))
    findings.extend(audit_sibling_overlap(root))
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
        "update_check": lambda: UpdateCheckDialog(context, window),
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
