"""Semantic label tones: attention stays ink in both themes, never red or yellow."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QLabel

from media_library.ui.endfield_polish import set_text_tone
from media_library.ui.theme import active_theme, set_active_theme, token_color

UI_DIR = Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui"

TONE_DIALOGS = (
    "dialog_base.py",
    "collections_dialog.py",
    "game_actions_dialog.py",
    "maintenance_dialog.py",
    "move_dialog.py",
    "tag_manager_dialog.py",
    "tag_picker_dialog.py",
    "bookmark_dialog.py",
)


@pytest.fixture
def restore_theme():
    previous = active_theme()
    try:
        yield
    finally:
        set_active_theme(previous)


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_attention_tone_is_ink_in_both_themes(qapp, restore_theme, theme):
    set_active_theme(theme)
    label = QLabel("保存失败：权限不足")
    try:
        set_text_tone(label, "attention")
        assert label.property("endfieldTone") == "attention"
        color = label.palette().color(QPalette.ColorRole.WindowText)
        assert color == QColor(token_color("ink", theme))
        assert color != QColor(token_color("danger", theme))
        assert color != QColor(token_color("signal", theme))
    finally:
        label.deleteLater()


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_muted_tone_is_ink2_in_both_themes(qapp, restore_theme, theme):
    set_active_theme(theme)
    label = QLabel("说明文字")
    try:
        set_text_tone(label, "muted")
        assert label.palette().color(QPalette.ColorRole.WindowText) == QColor(
            token_color("ink2", theme)
        )
    finally:
        label.deleteLater()


def _tone_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    literals: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_set_text_tone = (isinstance(func, ast.Name) and func.id == "set_text_tone") or (
            isinstance(func, ast.Attribute) and func.attr == "set_text_tone"
        )
        if not is_set_text_tone:
            continue
        tone = node.args[1] if len(node.args) > 1 else None
        if tone is None:
            tone = next((kw.value for kw in node.keywords if kw.arg == "tone"), None)
        if tone is None:
            continue
        pending = [tone]
        while pending:
            inner = pending.pop()
            # Condition operands such as ``tone == "error"`` are not tone values.
            if isinstance(inner, ast.Compare):
                continue
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                literals.append(inner.value)
                continue
            pending.extend(ast.iter_child_nodes(inner))
    return literals


@pytest.mark.parametrize("filename", TONE_DIALOGS)
def test_dialogs_only_pass_ink_semantic_tones(filename):
    literals = _tone_literals(UI_DIR / filename)
    assert literals, f"{filename} should set at least one literal tone"
    assert "danger" not in literals
    assert "accent" not in literals
    assert "attention" in literals
    assert set(literals) <= {"ink", "muted", "attention"}


def test_tag_manager_header_color_comes_from_ink2_token():
    source = (UI_DIR / "tag_manager_dialog.py").read_text(encoding="utf-8")
    assert "#8fb5ca" not in source.lower()
    assert 'token_color("ink2", active_theme())' in source
