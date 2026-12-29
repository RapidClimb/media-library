"""U3: ThemeSpec registry, legacy theme API and component catalog baseline."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget

from media_library.ui import theme
from media_library.ui.endfield import (
    END_DARK,
    END_LIGHT,
    endfield_card_palette,
    endfield_tokens,
    is_theme_name,
    theme_spec,
    token_color,
)
from media_library.ui.endfield_style import endfield_palette
from media_library.ui.features.theme import (
    COLOR_ROLES,
    DEFAULT_THEME_LAYOUT,
    DEFAULT_THEME_MOTION,
    DEFAULT_THEME_REGISTRY,
    ThemeMotion,
    ThemeRegistry,
    ThemeSpec,
)
from media_library.ui.motion import EXIT_RATIO, PAGE_MS, ROW_MS, WIPE_MS
from media_library.ui.paint_kit import SPACE_SCALE, TYPE_SCALE, widget_theme, widget_token
from media_library.ui.theme import active_theme, card_palette, set_active_theme

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "src" / "media_library" / "ui"
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
DATACLASS_COLOR_ALLOWLIST = {
    "branding.py",
    "endfield_telemetry.py",
    "features/theme/spec.py",
}
CORE_THEME_MODULES = (
    "endfield.py",
    "theme.py",
    "endfield_style.py",
    "paint_kit.py",
    "endfield_polish.py",
)


@pytest.fixture
def restore_theme():
    previous = active_theme()
    try:
        yield
    finally:
        set_active_theme(previous)


def _preview_spec(**overrides) -> ThemeSpec:
    dark = theme_spec("dark")
    values: dict[str, object] = {
        "name": "preview",
        "label_key": "settings.theme.dark",
        "is_dark": True,
        "colors": dict(dark.colors),
        "layout": DEFAULT_THEME_LAYOUT,
        "motion": DEFAULT_THEME_MOTION,
    }
    values.update(overrides)
    return ThemeSpec(**values)


def test_theme_registry_exposes_semantic_specs_and_layout_motion_refs() -> None:
    assert DEFAULT_THEME_REGISTRY.names() == ("default", "dark") == theme.THEMES
    default = theme_spec("default")
    dark = theme_spec("dark")
    assert default.name == "default" and default.label_key == "settings.theme.default"
    assert dark.name == "dark" and dark.label_key == "settings.theme.dark"
    assert default.is_dark is False and dark.is_dark is True

    for spec in (default, dark):
        assert tuple(spec.colors) == COLOR_ROLES
        assert set(spec.colors) == set(COLOR_ROLES)
        assert all(HEX_COLOR.fullmatch(value) for value in spec.colors.values())
        assert spec.layout.type_scale == TYPE_SCALE
        assert spec.layout.space_scale == SPACE_SCALE
        assert isinstance(spec.motion, ThemeMotion)

    assert default.colors == END_LIGHT
    assert dark.colors == END_DARK
    assert default.motion == ThemeMotion(
        row_ms=ROW_MS, wipe_ms=WIPE_MS, page_ms=PAGE_MS, exit_ratio=EXIT_RATIO
    )
    assert default.layout is DEFAULT_THEME_LAYOUT
    assert default.motion == dark.motion == DEFAULT_THEME_MOTION

    with pytest.raises(TypeError):
        default.colors["paper"] = "#000000"
    with pytest.raises(FrozenInstanceError):
        dark.is_dark = False


def test_theme_spec_validation_and_isolated_registry_extension() -> None:
    dark = theme_spec("dark")
    base_colors = dict(dark.colors)

    missing = dict(base_colors)
    missing.pop("signal")
    with pytest.raises(ValueError):
        _preview_spec(colors=missing)
    with pytest.raises(ValueError):
        _preview_spec(colors={**base_colors, "extra": "#000000"})
    with pytest.raises(ValueError):
        _preview_spec(colors={**base_colors, "signal": "yellow"})
    with pytest.raises(ValueError):
        _preview_spec(name=" preview ")

    preview = _preview_spec(colors={**base_colors, "signal": "#00AA66"})
    isolated = DEFAULT_THEME_REGISTRY.with_spec(preview)
    assert isolated.names() == ("default", "dark", "preview")
    assert isolated.spec("preview").color("signal") == "#00AA66"
    assert isolated.resolve("missing").name == "default"
    assert DEFAULT_THEME_REGISTRY.names() == ("default", "dark")
    assert not DEFAULT_THEME_REGISTRY.contains("preview")
    with pytest.raises(ValueError):
        DEFAULT_THEME_REGISTRY.with_spec(preview).with_spec(preview)
    with pytest.raises(ValueError):
        ThemeRegistry([preview], default_name="default")


def test_legacy_theme_api_stays_compatible(qapp, restore_theme) -> None:
    assert endfield_tokens("default") == END_LIGHT
    assert endfield_tokens("dark") == END_DARK
    assert token_color("signal", "dark") == "#FFFA00"
    assert token_color("missing-role", "default") == END_LIGHT["ink"]
    assert card_palette("dark") == endfield_card_palette("dark") == theme.card_palette("dark")
    assert endfield_palette("dark").window().color().name().upper() == "#1B1A17"
    assert endfield_palette("default").window().color().name().upper() == "#F3F1EA"
    assert is_theme_name("dark") and not is_theme_name("bogus") and not is_theme_name(None)

    set_active_theme("dark")
    assert active_theme() == "dark"
    assert endfield_tokens() == END_DARK
    assert endfield_tokens("bogus") == END_DARK
    assert token_color("paper") == END_DARK["paper"]
    assert endfield_card_palette()["card_bg"] == END_DARK["panel"]
    set_active_theme("bogus")
    assert active_theme() == "default"

    widget = QWidget()
    try:
        set_active_theme("default")
        widget.setProperty("endfieldTheme", "dark")
        assert widget_theme(widget) == "dark"
        assert widget_token(widget, "paper") == QColor(END_DARK["paper"])
        widget.setProperty("endfieldTheme", "bogus")
        assert widget_theme(widget) == "default"
        assert widget_token(widget, "paper") == QColor(END_LIGHT["paper"])
    finally:
        widget.deleteLater()


def test_card_palette_values_derive_from_theme_spec() -> None:
    for name in ("default", "dark"):
        spec = theme_spec(name)
        palette = endfield_card_palette(name)
        assert palette == {
            "card_bg": spec.color("panel"),
            "card_border": spec.color("rule"),
            "hover_bg": spec.color("chip"),
            "hover_border": spec.color("ink"),
            "selected_bg": spec.color("signal"),
            "selected_border": spec.color("trace"),
            "title_selected": spec.color("on_signal"),
            "title_available": spec.color("ink"),
            "title_unavailable": spec.color("ink2"),
            "label_text": spec.color("command_text"),
            "meta_text": spec.color("ink2"),
            "offline_bg": spec.color("chip"),
            "offline_text": spec.color("ink2"),
            "missing_bg": spec.color("signal"),
            "missing_text": spec.color("on_signal"),
            "cover_bg": spec.color("chip"),
            "cover_ink": spec.color("ink2"),
        }


def test_core_ui_sources_have_no_hardcoded_colors_or_theme_name_branches() -> None:
    color_violations: list[str] = []
    for path in sorted(UI_DIR.rglob("*.py")):
        relative = path.relative_to(UI_DIR).as_posix()
        if relative in DATACLASS_COLOR_ALLOWLIST:
            continue
        source = path.read_text(encoding="utf-8")
        if HEX_COLOR.search(source):
            color_violations.append(f"{relative}: hex colour literal")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name != "QColor" or len(node.args) < 3:
                continue
            if any(isinstance(arg, ast.Constant) is False for arg in node.args[:4]):
                continue
            values = [arg.value for arg in node.args[:4] if isinstance(arg, ast.Constant)]
            if not all(isinstance(value, int) for value in values):
                continue
            if any(value != 0 for value in values):
                color_violations.append(f"{relative}:{node.lineno}: QColor({values})")
    assert color_violations == []

    for relative in CORE_THEME_MODULES:
        source = (UI_DIR / relative).read_text(encoding="utf-8")
        literals = re.findall(r"[\"'](?:default|dark)[\"']", source)
        assert literals == [], f"{relative} still branches on literal theme names: {literals}"


def _run_catalog(output: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    script = ROOT / "scripts" / "ui_component_catalog.py"
    assert script.is_file(), "scripts/ui_component_catalog.py must exist"
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONUTF8"] = "1"
    env["MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE"] = "1"
    return subprocess.run(
        [sys.executable, str(script), "--output", str(output), *extra],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        check=False,
    )


def test_component_catalog_generates_18_audited_baselines_and_is_repeatable(tmp_path) -> None:
    output = tmp_path / "catalog"
    result = _run_catalog(output)
    assert result.returncode == 0, result.stdout + result.stderr
    manifest_path = output / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest["entries"]
    assert manifest["schema"] == 1
    assert manifest["finding_count"] == 0
    assert len(entries) == 18
    combos = {(entry["theme"], entry["language"], entry["scale_percent"]) for entry in entries}
    assert combos == {
        (theme_name, language, scale)
        for theme_name in ("default", "dark")
        for language in ("zh_CN", "en", "ja")
        for scale in (100, 125, 150)
    }
    dimensions: dict[tuple[str, str, int], tuple[int, int]] = {}
    for entry in entries:
        assert entry["findings"] == []
        screenshot = output / entry["screenshot"]
        assert screenshot.is_file(), entry["screenshot"]
        payload = screenshot.read_bytes()
        assert len(payload) > 1_000
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
        assert entry["width"] > 0 and entry["height"] > 0
        dimensions[(entry["theme"], entry["language"], entry["scale_percent"])] = (
            entry["width"],
            entry["height"],
        )
    width_100 = dimensions[("default", "zh_CN", 100)][0]
    width_125 = dimensions[("default", "zh_CN", 125)][0]
    width_150 = dimensions[("default", "zh_CN", 150)][0]
    assert width_125 > width_100 and width_150 > width_125

    second = tmp_path / "catalog_repeat"
    repeat = _run_catalog(second, "--scales", "1", "--themes", "default", "--languages", "zh_CN")
    assert repeat.returncode == 0, repeat.stdout + repeat.stderr
    repeat_entry = json.loads((second / "manifest.json").read_text(encoding="utf-8"))["entries"][0]
    original = next(
        entry
        for entry in entries
        if entry["theme"] == "default"
        and entry["language"] == "zh_CN"
        and entry["scale_percent"] == 100
    )
    assert repeat_entry["sha256"] == original["sha256"]
    assert repeat_entry["width"] == original["width"]
    assert repeat_entry["height"] == original["height"]

    production_sources = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "src" / "media_library").rglob("*.py")
    )
    assert "ui_component_catalog" not in production_sources
