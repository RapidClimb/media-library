"""B7 architecture guard: UI boundaries, mixins, private refs, contracts, dependencies.

Run with ``--check`` in CI and locally.  ``--write-baseline`` serializes the
current readable baseline to ``scripts/architecture_baseline.json``; the
baseline may only shrink over time.  Private test references are stored in this
single baseline file so U11 can reuse the same source of truth.  Dependency
checks keep the import-time graph acyclic, keep UI imports behind ``ui/`` and
``gui.py``, and pin the shared leaf contracts described in
``docs/architecture/DEPENDENCIES.md``.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BASELINE_SCHEMA = 1

_FORBIDDEN_UI_ATTR_CALLS = {
    "execute": "SQL execute",
    "executemany": "SQL executemany",
    "read_text": "direct file read",
    "read_bytes": "direct file read",
    "write_text": "direct file write",
    "write_bytes": "direct file write",
    "sleep": "blocking sleep",
    "urlopen": "direct network",
}
_FORBIDDEN_SHUTIL_CALLS = {"copy", "copy2", "copyfile", "copytree", "move", "rmtree"}
_QT_MODULE_PREFIXES = ("PySide6", "PyQt5", "PyQt6", "shiboken6")
_BASELINE_KEYS = {
    "schema",
    "ui_flat_modules",
    "ui_mixins",
    "main_window_bases",
    "main_window_base_any_annotations",
    "private_test_references",
    "private_reference_total",
}


def _parse_tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _ui_python_files(ui_dir: Path) -> list[Path]:
    return sorted(
        path for path in ui_dir.rglob("*.py") if "__pycache__" not in path.parts and path.is_file()
    )


def ui_call_violations(ui_dir: Path) -> list[str]:
    """Flag direct SQL, blocking file/network I/O calls inside ``ui/``."""
    violations: list[str] = []
    if not ui_dir.is_dir():
        return violations
    for path in _ui_python_files(ui_dir):
        relative = path.relative_to(ui_dir).as_posix()
        try:
            tree = _parse_tree(path)
        except (OSError, SyntaxError) as exc:
            violations.append(f"{relative}: could not parse: {exc}")
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            label: str | None = None
            func = node.func
            if isinstance(func, ast.Attribute):
                attr = func.attr
                if attr in _FORBIDDEN_UI_ATTR_CALLS:
                    label = f"{attr} ({_FORBIDDEN_UI_ATTR_CALLS[attr]})"
                elif (
                    isinstance(func.value, ast.Name)
                    and func.value.id == "shutil"
                    and attr in _FORBIDDEN_SHUTIL_CALLS
                ):
                    label = f"shutil.{attr}"
                elif (
                    isinstance(func.value, ast.Name)
                    and func.value.id == "sqlite3"
                    and attr == "connect"
                ):
                    label = "sqlite3.connect"
            elif isinstance(func, ast.Name) and func.id == "urlopen":
                label = "urlopen (direct network)"
            if label is not None:
                violations.append(f"{relative}:{node.lineno}: forbidden UI call {label}")
    return violations


def ui_layout_violations(
    ui_dir: Path,
    *,
    baseline_flat_modules: Iterable[str],
) -> list[str]:
    """Enforce feature-slice layout: no new flat ui modules, slices have __init__."""
    violations: list[str] = []
    if not ui_dir.is_dir():
        return violations
    baseline = set(baseline_flat_modules)
    current_flat = {path.relative_to(ui_dir).as_posix() for path in ui_dir.glob("*.py")}
    for module in sorted(current_flat - baseline):
        violations.append(f"new flat UI module (move under ui/features/<feature>/): {module}")
    features_dir = ui_dir / "features"
    if features_dir.is_dir():
        if not (features_dir / "__init__.py").is_file():
            violations.append("feature package ui/features is missing __init__.py")
        for child in sorted(features_dir.iterdir()):
            if not child.is_dir() or child.name == "__pycache__" or child.name.startswith("."):
                continue
            relative = child.relative_to(ui_dir).as_posix()
            if not (child / "__init__.py").is_file():
                violations.append(f"feature slice {relative} is missing __init__.py")
    return violations


def _class_names(path: Path, *, mixin_only: bool) -> list[str]:
    try:
        tree = _parse_tree(path)
    except OSError, SyntaxError:
        return []
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            if not mixin_only or node.name.endswith("Mixin"):
                names.append(node.name)
    return names


def _base_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def main_window_bases(ui_dir: Path) -> list[str]:
    main_window = ui_dir / "main_window.py"
    if not main_window.is_file():
        return []
    try:
        tree = _parse_tree(main_window)
    except OSError, SyntaxError:
        return []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "MainWindow":
            return [name for base in node.bases if (name := _base_name(base)) is not None]
    return []


def mixin_violations(
    ui_dir: Path,
    baseline_mixins: Iterable[str],
    baseline_main_window_bases: Iterable[str],
) -> list[str]:
    """Reject new ``*Mixin`` classes or new/extended MainWindow bases."""
    violations: list[str] = []
    if not ui_dir.is_dir():
        return violations
    baseline_mixin_set = set(baseline_mixins)
    baseline_base_set = set(baseline_main_window_bases)
    baseline_base_list = list(baseline_main_window_bases)
    current_mixins: set[str] = set()
    for path in _ui_python_files(ui_dir):
        current_mixins.update(_class_names(path, mixin_only=True))
    for name in sorted(current_mixins - baseline_mixin_set):
        violations.append(f"new mixin class is not allowed: {name}")
    current_bases = main_window_bases(ui_dir)
    for name in sorted(set(current_bases) - baseline_base_set):
        violations.append(f"MainWindow has a new base class: {name}")
    if current_bases and len(current_bases) > len(baseline_base_list):
        violations.append(
            "MainWindow base/mixin count grew: "
            f"{len(current_bases)} > baseline {len(baseline_base_list)}"
        )
    return violations


def _count_any_in_annotation(annotation: ast.expr | None) -> int:
    if annotation is None:
        return 0
    return sum(
        1 for node in ast.walk(annotation) if isinstance(node, ast.Name) and node.id == "Any"
    )


def any_annotation_count(path: Path) -> int:
    """Count ``Any`` occurrences in attribute declarations of a shared surface."""
    if not path.is_file():
        return 0
    try:
        tree = _parse_tree(path)
    except OSError, SyntaxError:
        return 0
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign):
            count += _count_any_in_annotation(node.annotation)
    return count


def any_annotation_violations(path: Path, *, baseline: int) -> list[str]:
    current = any_annotation_count(path)
    if current > baseline:
        return [
            f"{path.name}: shared-surface Any annotations grew: {current} > baseline {baseline}"
        ]
    return []


def _count_private_refs_tree(tree: ast.AST) -> int:
    count = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        if not node.attr.startswith("_") or node.attr.startswith("__"):
            continue
        if isinstance(node.value, ast.Name) and node.value.id in {"self", "cls"}:
            continue
        count += 1
    return count


def private_reference_counts(tests_dir: Path) -> dict[str, int]:
    """Count external ``._private`` attribute accesses in tests recursively."""
    counts: dict[str, int] = {}
    if not tests_dir.is_dir():
        return counts
    for path in sorted(tests_dir.rglob("*.py")):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        try:
            tree = _parse_tree(path)
        except OSError, SyntaxError:
            continue
        count = _count_private_refs_tree(tree)
        if count:
            counts[path.relative_to(tests_dir).as_posix()] = count
    return counts


def private_reference_violations(
    tests_dir: Path,
    baseline_counts: Mapping[str, int],
    baseline_total: int = 0,
) -> list[str]:
    """Report any file whose private test references exceed its baseline."""
    del baseline_total
    current = private_reference_counts(tests_dir)
    violations: list[str] = []
    for relative, count in sorted(current.items()):
        baseline = int(baseline_counts.get(relative, 0))
        if count > baseline:
            violations.append(f"{relative}: private references {count} > baseline {baseline}")
    return violations


def _decorator_flags(decorator: ast.expr) -> tuple[bool, bool, bool]:
    if isinstance(decorator, ast.Name) and decorator.id == "dataclass":
        return True, False, False
    if (
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Name)
        and decorator.func.id == "dataclass"
    ):
        frozen = False
        slots = False
        for keyword in decorator.keywords:
            if keyword.arg == "frozen" and isinstance(keyword.value, ast.Constant):
                frozen = keyword.value.value is True
            elif keyword.arg == "slots" and isinstance(keyword.value, ast.Constant):
                slots = keyword.value.value is True
        return True, frozen, slots
    return False, False, False


def _module_imports_qt(tree: ast.Module) -> list[str]:
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in _QT_MODULE_PREFIXES:
                    imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".", 1)[0] in _QT_MODULE_PREFIXES:
                imports.append(module)
    return imports


def controller_layer_violations(ui_dir: Path) -> list[str]:
    """Controllers / view models stay pure Python: no Qt and no main-window imports."""
    violations: list[str] = []
    for dirname in ("controllers", "viewmodels"):
        base = ui_dir / dirname
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(ui_dir).as_posix()
            try:
                tree = _parse_tree(path)
            except (OSError, SyntaxError) as exc:
                violations.append(f"{rel}: could not parse: {exc}")
                continue
            qt_imports = _module_imports_qt(tree)
            if qt_imports:
                violations.append(
                    f"{rel} must stay Qt-free (controllers / view models): {', '.join(qt_imports)}"
                )
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom):
                    continue
                module = node.module or ""
                if "main_window" in module or module == "features.shell":
                    violations.append(
                        f"{rel} must not import window mixins or Qt shell package: {module}"
                    )
    return violations


def _feature_manifest(features_dir: Path) -> dict[str, tuple[str, ...]] | None:
    """Read the literal FEATURE_SLICES manifest from features/__init__.py."""
    init = features_dir / "__init__.py"
    if not init.is_file():
        return None
    try:
        tree = _parse_tree(init)
    except OSError, SyntaxError:
        return None
    for node in tree.body:
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        if isinstance(target, ast.Name) and target.id == "FEATURE_SLICES" and value is not None:
            try:
                raw = ast.literal_eval(value)
            except ValueError, SyntaxError:
                return None
            if not isinstance(raw, dict):
                return None
            manifest: dict[str, tuple[str, ...]] = {}
            for name, entries in raw.items():
                if not isinstance(name, str) or not isinstance(entries, (list, tuple)):
                    return None
                if not all(isinstance(entry, str) for entry in entries):
                    return None
                manifest[name] = tuple(entries)
            return manifest
    return None


def feature_slice_violations(ui_dir: Path) -> list[str]:
    """Enforce the U9 feature-slice manifest, entry points and import direction."""
    violations: list[str] = []
    features_dir = ui_dir / "features"
    if not features_dir.is_dir():
        return violations
    manifest = _feature_manifest(features_dir)
    if manifest is None:
        violations.append("ui/features is missing a literal FEATURE_SLICES manifest")
        return violations
    actual = {
        child.name
        for child in features_dir.iterdir()
        if child.is_dir() and child.name != "__pycache__" and not child.name.startswith(".")
    }
    for name in sorted(actual - set(manifest)):
        violations.append(f"unregistered UI feature slice: ui/features/{name}")
    for name in sorted(set(manifest) - actual):
        violations.append(f"registered UI feature slice is missing: ui/features/{name}")
    for name, entries in sorted(manifest.items()):
        slice_dir = features_dir / name
        if not slice_dir.is_dir():
            continue
        init = slice_dir / "__init__.py"
        if not init.is_file():
            violations.append(f"feature slice ui/features/{name} is missing __init__.py")
            continue
        try:
            tree = _parse_tree(init)
        except (OSError, SyntaxError) as exc:
            violations.append(f"ui/features/{name}/__init__.py: could not parse: {exc}")
            continue
        if not ast.get_docstring(tree):
            violations.append(f"feature slice ui/features/{name} needs a package docstring")
        for entry in entries:
            if not (slice_dir / f"{entry}.py").is_file():
                violations.append(
                    f"registered feature entry ui/features/{name}/{entry}.py is missing"
                )
        for path in sorted(slice_dir.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(features_dir).as_posix()
            try:
                file_tree = _parse_tree(path)
            except (OSError, SyntaxError) as exc:
                violations.append(f"ui/features/{rel}: could not parse: {exc}")
                continue
            for node in ast.walk(file_tree):
                modules: list[str] = []
                if isinstance(node, ast.ImportFrom):
                    modules.append(node.module or "")
                elif isinstance(node, ast.Import):
                    modules.extend(alias.name for alias in node.names)
                for module in modules:
                    if "main_window" in module:
                        violations.append(
                            f"ui/features/{rel} must not import main-window internals: {module}"
                        )
    return violations


def rendering_layer_violations(ui_dir: Path) -> list[str]:
    """Rendering helpers may use Qt geometry/fonts only: no widgets or services."""
    violations: list[str] = []
    base = ui_dir / "rendering"
    if not base.is_dir():
        return violations
    allowed_qt = {"PySide6.QtCore", "PySide6.QtGui"}
    for path in sorted(base.rglob("*.py")):
        rel = path.relative_to(ui_dir).as_posix()
        try:
            tree = _parse_tree(path)
        except (OSError, SyntaxError) as exc:
            violations.append(f"{rel}: could not parse: {exc}")
            continue
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
            elif isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            for module in modules:
                if module.startswith("PySide6") and module not in allowed_qt:
                    violations.append(
                        f"{rel} may only use QtCore/QtGui geometry and fonts: {module}"
                    )
                if any(
                    token in module
                    for token in ("QtWidgets", "main_window", "services", "database")
                ):
                    violations.append(f"{rel} must not import widgets or services: {module}")
    return violations


def _package_modules(package_dir: Path) -> dict[str, Path]:
    """Map fully qualified module names under *package_dir* to their files."""
    package = package_dir.name
    modules: dict[str, Path] = {}
    for path in sorted(package_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(package_dir).with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        name = ".".join([package, *parts]) if parts else package
        modules[name] = path
    return modules


def _is_type_checking_test(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "TYPE_CHECKING") or (
        isinstance(node, ast.Attribute) and node.attr == "TYPE_CHECKING"
    )


def _runtime_import_nodes(tree: ast.Module) -> list[ast.Import | ast.ImportFrom]:
    """Imports executed while a module is imported, excluding lazy/type-only ones."""
    found: list[ast.Import | ast.ImportFrom] = []

    def visit(statements: Sequence[ast.stmt]) -> None:
        for statement in statements:
            if isinstance(statement, (ast.Import, ast.ImportFrom)):
                found.append(statement)
                continue
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(statement, ast.If):
                if _is_type_checking_test(statement.test):
                    visit(statement.orelse)
                else:
                    visit(statement.body)
                    visit(statement.orelse)
                continue
            if isinstance(statement, ast.ClassDef):
                visit(statement.body)
                continue
            if isinstance(statement, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)):
                visit(statement.body)
                visit(statement.orelse)
                continue
            if isinstance(statement, ast.Try):
                visit(statement.body)
                visit(statement.orelse)
                visit(statement.finalbody)
                for handler in statement.handlers:
                    visit(handler.body)
                continue
            if isinstance(statement, ast.Match):
                for case in statement.cases:
                    visit(case.body)

    visit(tree.body)
    return found


def _import_targets(
    module_name: str,
    *,
    is_package: bool,
    node: ast.Import | ast.ImportFrom,
    package: str,
) -> list[str]:
    """Return absolute module names referenced by *node*, including from-import children."""
    targets: list[str] = []
    if isinstance(node, ast.Import):
        targets.extend(
            alias.name
            for alias in node.names
            if alias.name == package or alias.name.startswith(package + ".")
        )
        return targets
    if node.level:
        base = module_name if is_package else module_name.rsplit(".", 1)[0]
        parts = base.split(".")
        upward = node.level - 1
        if upward > len(parts):
            return targets
        if upward:
            parts = parts[:-upward]
        root = ".".join(parts)
        if not root:
            return targets
        if node.module:
            targets.append(f"{root}.{node.module}")
        else:
            targets.extend(f"{root}.{alias.name}" for alias in node.names if alias.name != "*")
            return targets
    elif node.module and (node.module == package or node.module.startswith(package + ".")):
        targets.append(node.module)
    else:
        return targets
    if node.module:
        targets.extend(
            f"{target}.{alias.name}"
            for target in list(targets)
            for alias in node.names
            if alias.name != "*"
        )
    return targets


def _longest_module_prefix(target: str, known: set[str]) -> str | None:
    parts = target.split(".")
    while parts:
        candidate = ".".join(parts)
        if candidate in known:
            return candidate
        parts.pop()
    return None


def _cyclic_components(graph: Mapping[str, set[str]]) -> list[list[str]]:
    index: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []
    next_index = 0

    def connect(node: str) -> None:
        nonlocal next_index
        index[node] = lowlink[node] = next_index
        next_index += 1
        stack.append(node)
        on_stack.add(node)
        for target in sorted(graph.get(node, set())):
            if target not in index:
                connect(target)
                lowlink[node] = min(lowlink[node], lowlink[target])
            elif target in on_stack:
                lowlink[node] = min(lowlink[node], index[target])
        if lowlink[node] != index[node]:
            return
        component: list[str] = []
        while True:
            member = stack.pop()
            on_stack.remove(member)
            component.append(member)
            if member == node:
                break
        if len(component) > 1 or node in graph.get(node, set()):
            components.append(sorted(component))

    for module in sorted(graph):
        if module not in index:
            connect(module)
    return components


def dependency_layer_violations(package_dir: Path) -> list[str]:
    """Enforce import-time acyclicity and the core/UI boundary.

    * Module-level/runtime imports (excluding ``TYPE_CHECKING`` and local imports)
      must form a DAG.
    * Only ``ui/`` and the ``gui`` launcher may import ``media_library.ui``;
      the headless composition root and every service stay UI-free, even for
      lazy and type-only imports.  Only ``__main__`` may import ``gui``.
    * ``errors``, ``pdf_issue`` and ``search_sql`` are leaf contracts (stdlib
      only); ``worker_results`` may only use ``reader_models``; ``database``
      may depend only on ``schema_migrations`` and ``search_sql``.
    * The parent-side worker client and PDF worker helpers may not import the
      worker process entry or higher-level page services.
    """
    violations: list[str] = []
    if not package_dir.is_dir():
        return [f"missing source package: {package_dir}"]
    package = package_dir.name
    modules = _package_modules(package_dir)
    known = set(modules)
    graph: dict[str, set[str]] = {name: set() for name in modules}
    ui_prefix = f"{package}.ui"
    leaf_rules: dict[str, set[str]] = {
        f"{package}.errors": set(),
        f"{package}.pdf_issue": set(),
        f"{package}.search_sql": set(),
        f"{package}.worker_results": {f"{package}.reader_models"},
        f"{package}.database": {
            f"{package}.schema_migrations",
            f"{package}.search_sql",
        },
    }
    forbidden_internal: dict[str, set[str]] = {
        f"{package}.media_worker_client": {
            f"{package}.media_worker",
            f"{package}.reader_comic",
        },
        f"{package}.worker_pdf": {f"{package}.duplicate_pages"},
    }
    gui_module = f"{package}.gui"
    main_module = f"{package}.__main__"

    for module_name, path in modules.items():
        try:
            tree = _parse_tree(path)
        except (OSError, SyntaxError) as exc:
            violations.append(f"{path.name}: could not parse: {exc}")
            continue
        is_package = path.name == "__init__.py"
        relative = path.relative_to(package_dir).as_posix()
        all_targets: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                all_targets.extend(
                    _import_targets(module_name, is_package=is_package, node=node, package=package)
                )
        is_ui_module = module_name == ui_prefix or module_name.startswith(ui_prefix + ".")
        launcher = f"{package}.gui"
        if not is_ui_module and module_name != launcher:
            for target in sorted(set(all_targets)):
                if target == ui_prefix or target.startswith(ui_prefix + "."):
                    violations.append(
                        f"{relative}: only ui/ and gui.py may import the UI layer: {target}"
                    )
        if module_name != main_module:
            for target in sorted(set(all_targets)):
                if _longest_module_prefix(target, known) == gui_module:
                    violations.append(
                        f"{relative}: only __main__.py may import the desktop launcher gui"
                    )
        allowed_leaf = leaf_rules.get(module_name)
        if allowed_leaf is not None:
            for target in sorted(set(all_targets)):
                resolved = _longest_module_prefix(target, known)
                if resolved and resolved != module_name and resolved not in allowed_leaf:
                    violations.append(
                        f"{relative}: {module_name.rsplit('.', 1)[-1]} must stay a leaf; "
                        f"unexpected internal import: {resolved}"
                    )
        forbidden = forbidden_internal.get(module_name)
        if forbidden:
            for target in sorted(set(all_targets)):
                resolved = _longest_module_prefix(target, known)
                if resolved in forbidden:
                    violations.append(f"{relative}: forbidden internal dependency: {resolved}")
        for node in _runtime_import_nodes(tree):
            for target in _import_targets(
                module_name, is_package=is_package, node=node, package=package
            ):
                resolved = _longest_module_prefix(target, known)
                if resolved and resolved != module_name:
                    graph[module_name].add(resolved)

    for component in _cyclic_components(graph):
        names = ", ".join(component[:8]) + (" …" if len(component) > 8 else "")
        violations.append(f"runtime import cycle detected ({len(component)} modules): {names}")
    return violations


def contract_violations(src_dir: Path) -> list[str]:
    """Public error/DTO modules must stay Qt-free with frozen/slots dataclasses."""
    violations: list[str] = []
    for filename in ("errors.py", "boundary_contracts.py"):
        path = src_dir / filename
        if not path.is_file():
            violations.append(f"missing public contract module: {filename}")
            continue
        try:
            tree = _parse_tree(path)
        except (OSError, SyntaxError) as exc:
            violations.append(f"{filename}: could not parse: {exc}")
            continue
        qt_imports = _module_imports_qt(tree)
        if qt_imports:
            violations.append(
                f"{filename} must not import Qt/PySide modules: {', '.join(qt_imports)}"
            )
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            is_dataclass = False
            frozen = False
            slots = False
            for decorator in node.decorator_list:
                found, dec_frozen, dec_slots = _decorator_flags(decorator)
                if found:
                    is_dataclass = True
                    frozen = frozen or dec_frozen
                    slots = slots or dec_slots
            if is_dataclass and (not frozen or not slots):
                missing = []
                if not frozen:
                    missing.append("frozen")
                if not slots:
                    missing.append("slots")
                violations.append(
                    f"{filename}: DTO {node.name} must be "
                    "@dataclass(frozen=True, slots=True) "
                    f"(missing {'/'.join(missing)})"
                )
    return violations


def _load_categories_module(path: Path) -> Any:
    module_name = f"_media_library_arch_categories_{abs(hash(path.resolve()))}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load category registry: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)
    return module


def category_violations(root: Path) -> list[str]:
    """Registered folder categories must be complete, unique, and localized."""
    violations: list[str] = []
    categories_path = root / "src" / "media_library" / "categories.py"
    if not categories_path.is_file():
        return [f"missing category registry: {categories_path}"]
    try:
        module = _load_categories_module(categories_path)
        registry = module.DEFAULT_CATEGORY_REGISTRY
        nav_groups = set(module.CATEGORY_NAV_GROUPS)
        actions = set(module.CATEGORY_ACTIONS)
    except Exception as exc:
        return [f"could not load category registry: {exc}"]

    locales: dict[str, set[str]] = {}
    for locale in ("zh_CN", "en", "ja"):
        locale_path = root / "src" / "media_library" / "locales" / f"{locale}.json"
        if not locale_path.is_file():
            violations.append(f"missing locale file: {locale}.json")
            continue
        try:
            payload = json.loads(locale_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            violations.append(f"invalid locale file {locale}.json: {exc}")
            continue
        locales[locale] = set(payload) if isinstance(payload, dict) else set()

    specs = registry.all()
    if not specs:
        violations.append("category registry is empty")
    ids = [spec.id for spec in specs]
    if len(ids) != len(set(ids)):
        violations.append("category registry contains duplicate ids")
    nav_only = {"all", "bookmarks", "mixed", "inbox"}
    for name in sorted(nav_only.intersection(ids)):
        violations.append(f"navigation-only surface must not be a folder category: {name}")
    for field, values in (
        ("folder_name", [spec.folder_name for spec in specs]),
        ("order", [spec.order for spec in specs]),
        ("label_key", [spec.label_key for spec in specs]),
        ("cover_key", [spec.cover_key for spec in specs]),
    ):
        if len(values) != len(set(values)):
            violations.append(f"category registry has duplicate {field} values")
    for spec in specs:
        if spec.nav_group not in nav_groups:
            violations.append(f"category {spec.id} has unknown nav_group: {spec.nav_group}")
        if spec.action not in actions:
            violations.append(f"category {spec.id} has unknown action: {spec.action}")
        if not spec.label_key or not spec.cover_key:
            violations.append(f"category {spec.id} needs label_key and cover_key")
            continue
        for locale, keys in locales.items():
            for key_name, key in (
                ("label_key", spec.label_key),
                ("cover_key", spec.cover_key),
            ):
                if key not in keys:
                    violations.append(
                        f"category {spec.id} {key_name} {key!r} missing from {locale}.json"
                    )
    return violations


def build_baseline(root: Path) -> dict[str, object]:
    ui_dir = root / "src" / "media_library" / "ui"
    tests_dir = root / "tests"
    flat_modules = sorted(path.relative_to(ui_dir).as_posix() for path in ui_dir.glob("*.py"))
    mixins: set[str] = set()
    for path in _ui_python_files(ui_dir):
        mixins.update(_class_names(path, mixin_only=True))
    private_counts = private_reference_counts(tests_dir)
    return {
        "schema": BASELINE_SCHEMA,
        "ui_flat_modules": flat_modules,
        "ui_mixins": sorted(mixins),
        "main_window_bases": sorted(main_window_bases(ui_dir)),
        "main_window_base_any_annotations": any_annotation_count(ui_dir / "main_window_base.py"),
        "private_test_references": private_counts,
        "private_reference_total": sum(private_counts.values()),
    }


def _load_baseline(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    if not path.is_file():
        return None, [f"missing architecture baseline: {path}"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [f"invalid architecture baseline: {exc}"]
    if not isinstance(payload, dict):
        return None, ["architecture baseline must be a JSON object"]
    missing = sorted(_BASELINE_KEYS - set(payload))
    if missing:
        return None, [f"architecture baseline is missing keys: {', '.join(missing)}"]
    if payload.get("schema") != BASELINE_SCHEMA:
        return None, [f"unsupported architecture baseline schema: {payload.get('schema')!r}"]
    return payload, []


def check_architecture(
    root: Path,
    baseline_path: Path | None = None,
) -> list[str]:
    """Run all architecture guards against ``root`` and its baseline JSON."""
    root = Path(root)
    baseline_file = (
        Path(baseline_path)
        if baseline_path is not None
        else root / "scripts" / "architecture_baseline.json"
    )
    baseline, violations = _load_baseline(baseline_file)
    if baseline is None:
        return violations
    ui_dir = root / "src" / "media_library" / "ui"
    src_dir = root / "src" / "media_library"
    tests_dir = root / "tests"
    if not ui_dir.is_dir():
        return [f"missing UI directory: {ui_dir}"]
    if not tests_dir.is_dir():
        return [f"missing tests directory: {tests_dir}"]
    if not src_dir.is_dir():
        return [f"missing source directory: {src_dir}"]

    violations.extend(ui_call_violations(ui_dir))
    violations.extend(
        ui_layout_violations(ui_dir, baseline_flat_modules=baseline["ui_flat_modules"])
    )
    violations.extend(
        mixin_violations(
            ui_dir,
            baseline["ui_mixins"],
            baseline["main_window_bases"],
        )
    )
    violations.extend(
        any_annotation_violations(
            ui_dir / "main_window_base.py",
            baseline=int(baseline["main_window_base_any_annotations"]),
        )
    )
    violations.extend(
        private_reference_violations(
            tests_dir,
            baseline["private_test_references"],
            int(baseline["private_reference_total"]),
        )
    )
    violations.extend(controller_layer_violations(ui_dir))
    violations.extend(feature_slice_violations(ui_dir))
    violations.extend(rendering_layer_violations(ui_dir))
    violations.extend(dependency_layer_violations(src_dir))
    violations.extend(contract_violations(src_dir))
    violations.extend(category_violations(root))
    return violations


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--baseline", type=Path, default=None)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="check against baseline")
    action.add_argument(
        "--write-baseline",
        action="store_true",
        help="write the current architecture baseline JSON",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    baseline_path = (
        args.baseline
        if args.baseline is not None
        else root / "scripts" / "architecture_baseline.json"
    )
    if args.write_baseline:
        payload = build_baseline(root)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"Wrote architecture baseline: {baseline_path}")
        return 0
    violations = check_architecture(root, baseline_path)
    if violations:
        for violation in violations:
            print(f"ERROR: {violation}", file=sys.stderr)
        return 1
    print(f"Architecture guard passed ({baseline_path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
