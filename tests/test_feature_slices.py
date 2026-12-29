"""U9 feature-slice manifest, entry-point and import-direction guard."""

from __future__ import annotations

import json
from pathlib import Path

from test_architecture_guard import PROJECT_ROOT, _load_guard

from media_library.ui.features import FEATURE_SLICES
from media_library.ui.features.shell.surfaces import DEFAULT_SURFACE_REGISTRY


def test_feature_slices_manifest_matches_repository_slices() -> None:
    ui = PROJECT_ROOT / "src" / "media_library" / "ui"
    features = ui / "features"
    actual = {
        path.name
        for path in features.iterdir()
        if path.is_dir() and path.name != "__pycache__" and not path.name.startswith(".")
    }
    assert set(FEATURE_SLICES) == actual
    assert {"common", "images", "mixed", "shell", "storage", "theme"} <= set(FEATURE_SLICES)
    guard = _load_guard()
    assert guard.feature_slice_violations(ui) == []
    # Every registered surface is still discoverable without private imports.
    assert {"all", "images", "mixed", "unavailable"} <= {
        spec.key for spec in DEFAULT_SURFACE_REGISTRY.all()
    }


def test_feature_slice_guard_accepts_minimal_fake_feature(tmp_path: Path) -> None:
    guard = _load_guard()
    ui = tmp_path / "ui"
    features = ui / "features"
    demo = features / "demo"
    demo.mkdir(parents=True)
    (features / "__init__.py").write_text(
        '"""Fake feature manifest."""\n\nFEATURE_SLICES = {"demo": ("page",)}\n',
        encoding="utf-8",
    )
    (demo / "__init__.py").write_text(
        '"""Demo feature slice (test-only example)."""\n\n'
        "from .page import DemoPage\n\n"
        '__all__ = ["DemoPage"]\n',
        encoding="utf-8",
    )
    (demo / "page.py").write_text("class DemoPage:\n    surface_id = 'demo'\n", encoding="utf-8")
    assert guard.feature_slice_violations(ui) == []


def test_feature_slice_guard_rejects_unregistered_missing_and_main_window_imports(
    tmp_path: Path,
) -> None:
    guard = _load_guard()
    ui = tmp_path / "ui"
    features = ui / "features"
    (features / "good").mkdir(parents=True)
    (features / "rogue").mkdir(parents=True)
    (features / "missing").mkdir(parents=True)
    (features / "__init__.py").write_text(
        '"""Manifest."""\nFEATURE_SLICES = {"good": ("page", "ghost"), "missing": ("entry",)}\n',
        encoding="utf-8",
    )
    (features / "good" / "__init__.py").write_text('"""Good slice."""\n', encoding="utf-8")
    (features / "good" / "page.py").write_text(
        "from ...main_window import MainWindow\n", encoding="utf-8"
    )
    (features / "rogue" / "__init__.py").write_text('"""Rogue."""\n', encoding="utf-8")
    violations = guard.feature_slice_violations(ui)
    assert any("unregistered UI feature slice: ui/features/rogue" in item for item in violations)
    assert any("ui/features/good/ghost.py is missing" in item for item in violations)
    assert any("missing __init__.py" in item for item in violations)
    assert any("main-window internals" in item and "good/page.py" in item for item in violations)

    # The repository baseline remains valid and has no private-reference growth.
    baseline = json.loads(
        (PROJECT_ROOT / "scripts" / "architecture_baseline.json").read_text(encoding="utf-8")
    )
    assert baseline["private_reference_total"] == sum(baseline["private_test_references"].values())
    assert guard.feature_slice_violations(PROJECT_ROOT / "src" / "media_library" / "ui") == []
