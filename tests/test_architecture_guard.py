"""B7: architecture guard script, baseline, and CI wiring."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_guard():
    path = PROJECT_ROOT / "scripts" / "check_architecture.py"
    assert path.is_file(), "scripts/check_architecture.py must exist"
    spec = importlib.util.spec_from_file_location("check_architecture", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_architecture_guard_passes_current_repo_and_ci_runs_it() -> None:
    guard = _load_guard()
    baseline_path = PROJECT_ROOT / "scripts" / "architecture_baseline.json"
    assert baseline_path.is_file()
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    assert baseline["schema"] == 1
    assert baseline["ui_flat_modules"]
    assert baseline["ui_mixins"]
    assert baseline["main_window_bases"]
    assert isinstance(baseline["main_window_base_any_annotations"], int)
    assert baseline["main_window_base_any_annotations"] > 0
    assert baseline["private_reference_total"] == sum(baseline["private_test_references"].values())
    assert baseline["private_reference_total"] > 0
    assert guard.check_architecture(PROJECT_ROOT, baseline_path) == []

    workflow = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "name: Test (Windows, Python 3.14)" in workflow
    assert "name: Package and frozen self-check (Windows, Python 3.14)" in workflow
    assert "scripts/check_architecture.py --check" in workflow


def test_architecture_guard_detects_ui_sql_io_and_layout_regressions(
    tmp_path: Path,
) -> None:
    guard = _load_guard()
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    bad = ui_dir / "bad_widget.py"
    bad.write_text(
        """
from pathlib import Path
import shutil
import time
from urllib.request import urlopen


def bad(connection, path: Path) -> None:
    # connection.execute("SELECT 1") in a comment is not a call
    connection.execute("SELECT 1")
    connection.executemany("SELECT 2", [])
    path.read_text(encoding="utf-8")
    path.write_bytes(b"x")
    shutil.copy2(path, path)
    time.sleep(1)
    urlopen("https://example.com")


def docstring_only() -> str:
    return "connection.execute('SELECT 1'); path.read_text()"
""",
        encoding="utf-8",
    )
    violations = guard.ui_call_violations(ui_dir)
    joined = "\n".join(violations)
    for name in (
        "execute",
        "executemany",
        "read_text",
        "write_bytes",
        "copy2",
        "sleep",
        "urlopen",
    ):
        assert name in joined
    assert "bad_widget.py" in joined

    clean = ui_dir / "good_widget.py"
    clean.write_text(
        """
def good(path: str) -> str:
    return path.strip()
""",
        encoding="utf-8",
    )
    bad.unlink()
    assert guard.ui_call_violations(ui_dir) == []

    features = ui_dir / "features"
    (features / "demo").mkdir(parents=True)
    (features / "demo" / "view.py").write_text("VALUE = 1\n", encoding="utf-8")
    flat_violations = guard.ui_layout_violations(
        ui_dir, baseline_flat_modules={"main_window.py", "good_widget.py"}
    )
    assert any("features/demo" in item and "__init__.py" in item for item in flat_violations)
    (features / "demo" / "__init__.py").write_text("", encoding="utf-8")
    (ui_dir / "new_page.py").write_text("VALUE = 2\n", encoding="utf-8")
    flat_violations = guard.ui_layout_violations(
        ui_dir, baseline_flat_modules={"main_window.py", "good_widget.py"}
    )
    assert any("new_page.py" in item for item in flat_violations)
    assert not any("features/demo" in item for item in flat_violations)


def test_architecture_guard_counts_private_refs_and_mixins_and_any(tmp_path: Path) -> None:
    guard = _load_guard()
    test_file = tmp_path / "test_sample.py"
    test_file.write_text(
        """
def test_sample(window, dialog, self):
    window._state = 1
    assert dialog._label.text()
    self._helper()
    assert window.title() == "ok"
""",
        encoding="utf-8",
    )
    counts = guard.private_reference_counts(tmp_path)
    assert counts == {"test_sample.py": 2}
    assert guard.private_reference_violations(tmp_path, {"test_sample.py": 1}, 1) == [
        "test_sample.py: private references 2 > baseline 1"
    ]
    assert guard.private_reference_violations(tmp_path, {"test_sample.py": 3}, 3) == []
    (tmp_path / "test_new.py").write_text(
        "def test_new(window):\n    assert window._new\n", encoding="utf-8"
    )
    assert any(
        "test_new.py" in item
        for item in guard.private_reference_violations(tmp_path, {"test_sample.py": 2}, 2)
    )

    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    base = ui_dir / "main_window_base.py"
    base.write_text(
        """
from typing import Any


class MainWindowMixinBase:
    first: Any
    second: Any
""",
        encoding="utf-8",
    )
    main = ui_dir / "main_window.py"
    main.write_text(
        """
class ExistingMixin:
    pass


class MainWindow(ExistingMixin):
    pass
""",
        encoding="utf-8",
    )
    assert guard.mixin_violations(ui_dir, {"ExistingMixin"}, ["ExistingMixin"]) == []
    (ui_dir / "new_mixin.py").write_text("class NewPageMixin:\n    pass\n", encoding="utf-8")
    assert any(
        "NewPageMixin" in item
        for item in guard.mixin_violations(ui_dir, {"ExistingMixin"}, ["ExistingMixin"])
    )
    main.write_text(
        """
class ExistingMixin:
    pass


class NewPageMixin:
    pass


class MainWindow(ExistingMixin, NewPageMixin):
    pass
""",
        encoding="utf-8",
    )
    assert any(
        "MainWindow" in item
        for item in guard.mixin_violations(ui_dir, {"ExistingMixin"}, ["ExistingMixin"])
    )
    assert guard.any_annotation_count(base) == 2
    assert any("Any" in item for item in guard.any_annotation_violations(base, baseline=1))
    assert guard.any_annotation_violations(base, baseline=2) == []


def test_architecture_guard_rejects_contract_and_baseline_regressions(tmp_path: Path) -> None:
    guard = _load_guard()
    src = tmp_path / "src"
    src.mkdir()
    (src / "errors.py").write_text("from PySide6.QtCore import QObject\n", encoding="utf-8")
    (src / "boundary_contracts.py").write_text(
        """
from dataclasses import dataclass


@dataclass
class MutableDto:
    value: str = ""
""",
        encoding="utf-8",
    )
    violations = guard.contract_violations(src)
    assert any("errors.py" in item for item in violations)
    assert any("MutableDto" in item and "frozen" in item for item in violations)

    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        json.dumps(
            {
                "schema": 1,
                "ui_flat_modules": [],
                "ui_mixins": [],
                "main_window_bases": [],
                "main_window_base_any_annotations": 0,
                "private_test_references": {},
                "private_reference_total": 0,
            }
        ),
        encoding="utf-8",
    )
    assert any("missing" in item for item in guard.check_architecture(tmp_path, baseline))


def test_architecture_guard_keeps_controllers_and_viewmodels_qt_free(tmp_path: Path) -> None:
    guard = _load_guard()
    ui = tmp_path / "ui"
    (ui / "controllers").mkdir(parents=True)
    (ui / "viewmodels").mkdir(parents=True)
    (ui / "controllers" / "clean.py").write_text(
        "from dataclasses import dataclass\n\n\n@dataclass\nclass State:\n    value: int = 0\n",
        encoding="utf-8",
    )
    (ui / "controllers" / "bad_qt.py").write_text(
        "from PySide6.QtWidgets import QWidget\n",
        encoding="utf-8",
    )
    (ui / "viewmodels" / "bad_window.py").write_text(
        "from ..main_window import MainWindow\n",
        encoding="utf-8",
    )
    (ui / "viewmodels" / "bad_shell.py").write_text(
        "from ..features.shell import AppShell\n",
        encoding="utf-8",
    )
    violations = guard.controller_layer_violations(ui)
    assert not any("clean.py" in item for item in violations)
    assert any("bad_qt.py" in item and "Qt-free" in item for item in violations)
    assert any("bad_window.py" in item for item in violations)
    assert any("bad_shell.py" in item and "features.shell" in item for item in violations)


def test_architecture_guard_keeps_rendering_layer_widget_and_service_free(tmp_path: Path) -> None:
    guard = _load_guard()
    ui = tmp_path / "ui"
    (ui / "rendering").mkdir(parents=True)
    (ui / "rendering" / "clean.py").write_text(
        "from PySide6.QtCore import QRectF\nfrom PySide6.QtGui import QFont\n",
        encoding="utf-8",
    )
    (ui / "rendering" / "bad_widget.py").write_text(
        "from PySide6.QtWidgets import QWidget\n",
        encoding="utf-8",
    )
    (ui / "rendering" / "bad_service.py").write_text(
        "from ..services.library import LibraryService\n",
        encoding="utf-8",
    )
    violations = guard.rendering_layer_violations(ui)
    assert not any("clean.py" in item for item in violations)
    assert any("bad_widget.py" in item and "QtWidgets" in item for item in violations)
    assert any("bad_service.py" in item and "services" in item for item in violations)


def test_architecture_guard_enforces_import_acyclicity_and_core_ui_boundary(
    tmp_path: Path,
) -> None:
    guard = _load_guard()
    package = tmp_path / "src" / "media_library"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "errors.py").write_text("VALUE = 1\n", encoding="utf-8")
    (package / "search_sql.py").write_text("VALUE = 1\n", encoding="utf-8")
    (package / "database.py").write_text("from .search_sql import VALUE\n", encoding="utf-8")
    (package / "gui.py").write_text("from .ui.widget import Widget\n", encoding="utf-8")
    (package / "ui").mkdir()
    (package / "ui" / "__init__.py").write_text("", encoding="utf-8")
    (package / "ui" / "widget.py").write_text("class Widget:\n    pass\n", encoding="utf-8")
    assert guard.dependency_layer_violations(package) == []

    (package / "service.py").write_text(
        "from .ui.widget import Widget\n\n\ndef make():\n    return Widget()\n",
        encoding="utf-8",
    )
    (package / "lazy_service.py").write_text(
        "def load():\n    from .ui.widget import Widget\n    return Widget\n",
        encoding="utf-8",
    )
    (package / "loop_a.py").write_text("from .loop_b import B\n", encoding="utf-8")
    (package / "loop_b.py").write_text("from .loop_a import A\n", encoding="utf-8")
    (package / "lazy_a.py").write_text(
        "def load():\n    from .lazy_b import B\n    return B\n", encoding="utf-8"
    )
    (package / "lazy_b.py").write_text("from .lazy_a import load\n", encoding="utf-8")
    (package / "errors.py").write_text("from .service import make\n", encoding="utf-8")
    (package / "database.py").write_text("from .service import make\n", encoding="utf-8")
    violations = guard.dependency_layer_violations(package)
    joined = "\n".join(violations)
    assert "service.py" in joined and "UI layer" in joined
    assert "lazy_service.py" in joined and "UI layer" in joined
    assert "runtime import cycle detected" in joined and "loop_a" in joined
    assert "lazy_a" not in joined
    assert "errors.py" in joined and "stay a leaf" in joined
    assert "database.py" in joined and "stay a leaf" in joined
    assert not any(item.startswith("gui.py:") for item in violations)

    for name in (
        "service.py",
        "lazy_service.py",
        "loop_a.py",
        "loop_b.py",
        "lazy_a.py",
        "lazy_b.py",
    ):
        (package / name).unlink()
    (package / "errors.py").write_text("VALUE = 1\n", encoding="utf-8")
    (package / "database.py").write_text("from .search_sql import VALUE\n", encoding="utf-8")
    assert guard.dependency_layer_violations(package) == []
