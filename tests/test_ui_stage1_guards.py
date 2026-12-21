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
PLAYER_HEADER_ALLOWED = {"endfield_polish.py", "player_dialog.py"}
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
