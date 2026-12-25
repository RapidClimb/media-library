"""Static guards for the stage-1 Endfield / Refactoring UI alignment sweep.

These guards keep the sweep from regressing: layout gaps stay on the shared
4/8/12/16/24/32 scale, painted fonts stay on the type scale, tool dialogs use
the 24/800 ``dialogTitle`` role instead of the 15/800 player header role, and
dialog eyebrows share one English ``// UPPERCASE`` running head across locales.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

UI_DIR = Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui"
LOCALE_DIR = Path(__file__).resolve().parents[1] / "src" / "media_library" / "locales"

SPACE_SCALE = {0, 4, 8, 12, 16, 24, 32}
TYPE_SCALE = {11, 13, 15, 18, 24, 30, 38}
SPACING_METHODS = {
    "setContentsMargins",
    "setSpacing",
    "addSpacing",
    "setHorizontalSpacing",
    "setVerticalSpacing",
}
FONT_CALLS = {"ui_font", "_font"}
PLAYER_HEADER_ALLOWED = {"endfield_polish.py", "player_dialog.py", "player_dialog_build.py"}
BADGE_EXEMPT_PREFIXES = (
    "stage.badge",
    "hero.eyebrow",
    "settings.eyebrow.",
    "image.page.",
    "mixed.",
    "collection.badge.",
)
EYEBROW_PATTERN = re.compile(r"^// [A-Z0-9 /&+-]+$")


def _ui_sources() -> list[tuple[Path, ast.Module]]:
    return [
        (path, ast.parse(path.read_text(encoding="utf-8"))) for path in sorted(UI_DIR.rglob("*.py"))
    ]


def _int_constants(nodes: list[ast.expr]) -> list[int]:
    return [
        node.value
        for node in nodes
        if isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    ]


def test_ui_layout_spacing_literals_stay_on_the_space_scale() -> None:
    outliers: list[str] = []
    for path, tree in _ui_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in SPACING_METHODS:
                continue
            for value in _int_constants(node.args):
                if value not in SPACE_SCALE:
                    outliers.append(f"{path.name}:{node.lineno} {node.func.attr}({value})")
    assert outliers == []


def test_ui_font_sizes_stay_on_the_type_scale() -> None:
    outliers: list[str] = []
    for path, tree in _ui_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            name = node.func.attr
            if name == "setPixelSize":
                for value in _int_constants(node.args):
                    if value not in TYPE_SCALE:
                        outliers.append(f"{path.name}:{node.lineno} setPixelSize({value})")
            elif name in FONT_CALLS and node.args:
                for value in _int_constants([node.args[0]]):
                    if value not in TYPE_SCALE:
                        outliers.append(f"{path.name}:{node.lineno} {name}({value})")
    assert outliers == []


def test_dialog_headers_no_longer_use_the_player_header_role() -> None:
    offenders = [
        path.name
        for path, tree in _ui_sources()
        if path.name not in PLAYER_HEADER_ALLOWED
        and "playerHeaderTitle" in path.read_text(encoding="utf-8")
        and any(
            isinstance(node, ast.Constant) and node.value == "playerHeaderTitle"
            for node in ast.walk(tree)
        )
    ]
    assert offenders == []


def test_dialog_eyebrows_share_one_english_running_head() -> None:
    zh = json.loads((LOCALE_DIR / "zh_CN.json").read_text(encoding="utf-8"))
    en = json.loads((LOCALE_DIR / "en.json").read_text(encoding="utf-8"))
    ja = json.loads((LOCALE_DIR / "ja.json").read_text(encoding="utf-8"))
    keys = {
        key
        for key in set(zh) | set(en) | set(ja)
        if (key.endswith(".badge") or key.endswith(".eyebrow"))
        and not key.startswith(BADGE_EXEMPT_PREFIXES)
    }
    assert keys, "expected dialog badge keys in the locale files"
    for key in sorted(keys):
        assert key in zh and key in en and key in ja, key
        assert zh[key] == en[key] == ja[key], f"{key}: {zh[key]!r} != {en[key]!r} != {ja[key]!r}"
        assert EYEBROW_PATTERN.match(en[key]), f"{key}: {en[key]!r}"


def test_audit_layout_activates_deferred_layout_requests(qapp) -> None:
    """Deferred ``LayoutRequest`` from async row rebuilds must be flushed before auditing."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
    from ui_layout_audit import audit_layout

    root = QWidget()
    root.setObjectName("auditActivationProbe")
    root.resize(640, 240)
    outer = QVBoxLayout(root)
    card = QWidget(root)
    outer.addWidget(card)
    row = QHBoxLayout(card)
    title = QLabel("存储卷", card)
    title.setObjectName("settingsItemTitle")
    row.addWidget(title, 1)
    metric = QLabel("已用 84.6%", card)
    metric.setObjectName("settingsMetric")
    metric.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
    row.addWidget(metric, 0, Qt.AlignmentFlag.AlignTop)
    try:
        root.show()
        qapp.processEvents()

        # Emulate DiskUsagePanel._render running inside the last processEvents()
        # of a smoke settle loop: role font applied, layout dirtied, child still
        # holding its pre-activation squeezed geometry (native 1.5x measured 7px
        # for zh_CN and 4px for ja while the painted result is 21px).
        metric.setFont(title.font())
        metric.setGeometry(QRect(0, 0, 72, 7))
        card.layout().invalidate()
        outer.invalidate()
        assert metric.height() == 7

        findings = audit_layout(root)
        assert metric.height() > 7, f"deferred layout not activated: height={metric.height()}"
        assert [f.kind for f in findings] == [], findings

        # Real fixed-width clipping must still fail closed after the flush.
        metric.setFixedWidth(24)
        real_findings = audit_layout(root)
        assert any(f.kind == "label-clipped" for f in real_findings), real_findings
    finally:
        root.close()
        root.deleteLater()
        qapp.processEvents()


SQL_STATEMENT_PATTERN = re.compile(
    r"\b(?:SELECT\b[\s\S]*?\bFROM\b|INSERT\s+INTO\b|UPDATE\s+\w+\s+SET\b|DELETE\s+FROM\b"
    r"|CREATE\s+(?:TABLE|INDEX|TRIGGER|VIEW)\b|ALTER\s+TABLE\b|DROP\s+(?:TABLE|INDEX)\b)"
)


def _is_database_handle(node: ast.expr) -> bool:
    while isinstance(node, ast.Attribute):
        if node.attr == "database":
            return True
        node = node.value
    return isinstance(node, ast.Name) and node.id == "database"


def test_ui_layer_does_not_execute_sql_or_open_database_connections() -> None:
    """Business queries belong to services; ui/ only calls their typed APIs."""
    offenders: list[str] = []
    for path, tree in _ui_sources():
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"connect", "connection"}
                and _is_database_handle(node.func.value)
            ):
                offenders.append(f"{path.name}:{node.lineno}: database.{node.func.attr}()")
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and SQL_STATEMENT_PATTERN.search(node.value)
            ):
                offenders.append(f"{path.name}:{node.lineno}: embedded SQL statement")
    assert offenders == [], offenders
