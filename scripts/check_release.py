"""Validate release metadata and current schema / locale facts, then print version.

Used by ``scripts/release.ps1`` and CI. The checks are deliberately
dependency-free, do not import application packages, and read files only.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
VERSION_LINE = re.compile(r'^__version__\s*=\s*"([^"]+)"\s*$', re.MULTILINE)


def read_version(root: Path) -> str:
    init_text = (root / "src" / "media_library" / "__init__.py").read_text(encoding="utf-8")
    match = VERSION_LINE.search(init_text)
    if not match:
        raise ValueError("src/media_library/__init__.py has no __version__ assignment")
    return match.group(1)


def check(root: Path) -> str:
    version = read_version(root)
    if not SEMVER.match(version):
        raise ValueError(f"__version__ {version!r} is not SemVer (major.minor.patch)")

    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject.get("project", {})
    if "version" in project:
        raise ValueError("pyproject.toml must not hard-code project.version")
    if "version" not in project.get("dynamic", []):
        raise ValueError("pyproject.toml must list 'version' in project.dynamic")
    dynamic = pyproject.get("tool", {}).get("setuptools", {}).get("dynamic", {})
    if dynamic.get("version") != {"attr": "media_library.__version__"}:
        raise ValueError(
            "pyproject.toml must read version via tool.setuptools.dynamic.version.attr"
        )

    changelog = (root / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
    if not re.search(rf"^### .*v{re.escape(version)}\b", changelog, re.MULTILINE):
        raise ValueError(f"docs/CHANGELOG.md has no '### ... v{version}' section")

    notes = root / "docs" / "releases" / f"v{version}.md"
    if not notes.is_file() or not notes.read_text(encoding="utf-8").strip():
        raise ValueError(f"docs/releases/v{version}.md is missing or empty")
    return version


def _int_constant(node: ast.AST | None) -> int | None:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    ):
        return int(node.value)
    return None


def _module_assignment(tree: ast.Module, target_name: str) -> ast.AST:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == target_name:
                    return node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == target_name:
                return node.value
    raise ValueError(f"{target_name} assignment not found")


def _db_schema_version(db_path: Path) -> int:
    tree = ast.parse(db_path.read_text(encoding="utf-8"), filename=str(db_path))
    migrations = _module_assignment(tree, "MIGRATIONS")
    if not isinstance(migrations, (ast.Tuple, ast.List)):
        raise ValueError(f"{db_path}: MIGRATIONS must be a tuple/list literal")
    versions: list[int] = []
    for entry in migrations.elts:
        if not isinstance(entry, ast.Call):
            raise ValueError(f"{db_path}: unexpected non-call entry in MIGRATIONS")
        version_value: int | None = None
        for keyword in entry.keywords:
            if keyword.arg == "version":
                version_value = _int_constant(keyword.value)
        if version_value is None and entry.args:
            version_value = _int_constant(entry.args[0])
        if version_value is None:
            raise ValueError(f"{db_path}: Migration entry missing literal version")
        versions.append(version_value)
    if not versions:
        raise ValueError(f"{db_path}: MIGRATIONS is empty")
    return max(versions)


def _settings_schema_version(settings_path: Path) -> int:
    tree = ast.parse(settings_path.read_text(encoding="utf-8"), filename=str(settings_path))
    value = _int_constant(_module_assignment(tree, "SETTINGS_SCHEMA_VERSION"))
    if value is None:
        raise ValueError(f"{settings_path}: SETTINGS_SCHEMA_VERSION is not a literal int")
    return value


def read_authoritative_facts(root: Path) -> dict[str, int]:
    """Read current DB schema, settings schema, and shared locale key count from source.

    Uses AST parsing instead of importing media_library so the release gate stays
    side-effect free and does not require Qt / application dependencies.
    """
    package_dir = root / "src" / "media_library"
    key_sets: dict[str, set[str]] = {}
    for lang in ("zh_CN", "en", "ja"):
        data = json.loads((package_dir / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"locale {lang}.json must be a JSON object")
        key_sets[lang] = set(data)
    if not (key_sets["zh_CN"] == key_sets["en"] == key_sets["ja"]):
        raise ValueError("locale key sets differ across zh_CN, en, ja")
    return {
        "db_schema": _db_schema_version(package_dir / "schema_migrations.py"),
        "settings_schema": _settings_schema_version(package_dir / "settings.py"),
        "locale_keys": len(key_sets["zh_CN"]),
    }


# RV-37 anchors: ONLY designated current-fact lines/phrases are checked.
# Historical sections, ROADMAP_HISTORY.md, CHANGELOG.md and JAPANESE_UI_TERMINOLOGY.md
# are deliberately never scanned so past snapshots are never forced to change.
_NUM = r"\*{0,2}([\d,]+)\s*keys\*{0,2}"
_CURRENT_FACT_RULES: tuple[tuple[str, str, str, tuple[tuple[str, str], ...]], ...] = (
    (
        "CONTRIBUTING.md",
        "当前数据库 schema / 设置 schema 行",
        r"当前数据库 schema",
        (
            (r"当前数据库 schema\s+\*{0,2}v(\d+)\*{0,2}", "db_schema"),
            (r"设置 schema\s+\*{0,2}v(\d+)\*{0,2}", "settings_schema"),
        ),
    ),
    (
        "CONTRIBUTING.md",
        "当前各 N keys 句",
        r"当前各\s+" + _NUM,
        ((r"当前各\s+" + _NUM, "locale_keys"),),
    ),
    (
        "docs/architecture/DESIGN_SYSTEM.md",
        "§5 当前各 N keys 句",
        r"当前各\s+" + _NUM,
        ((r"当前各\s+" + _NUM, "locale_keys"),),
    ),
    (
        "docs/ROADMAP.md",
        "「当前状态」首条 - 基线：数据库 schema 行",
        r"^- 基线：数据库 schema",
        (
            (r"数据库 schema\s+\*{0,2}v(\d+)\*{0,2}", "db_schema"),
            (r"设置 schema\s+\*{0,2}v(\d+)\*{0,2}", "settings_schema"),
            (r"三语各\s+" + _NUM, "locale_keys"),
        ),
    ),
    (
        "docs/STATUS.md",
        "未发布开发线「当前开发基线」schema 行",
        r"^- 当前开发基线：数据库 schema",
        (
            (r"数据库 schema\s+\*{0,2}v(\d+)\*{0,2}", "db_schema"),
            (r"设置 schema\s+\*{0,2}v(\d+)\*{0,2}", "settings_schema"),
        ),
    ),
    (
        "docs/architecture/ARCHITECTURE.md",
        "§7 | 数据库 / 设置 schema | 表格行",
        r"^\|\s*数据库 / 设置 schema\s*\|",
        (
            (r"^\|\s*数据库 / 设置 schema\s*\|\s*\*{0,2}v(\d+)\*{0,2}\s*/", "db_schema"),
            (
                r"^\|\s*数据库 / 设置 schema\s*\|\s*\*{0,2}v\d+\*{0,2}\s*/"
                r"\s*\*{0,2}v(\d+)\*{0,2}\s*\|",
                "settings_schema",
            ),
        ),
    ),
    (
        "docs/architecture/ARCHITECTURE.md",
        "§7 | 翻译 | 行内「当前各 N keys」",
        r"^\|\s*翻译\s*\|",
        ((r"当前各\s+" + _NUM, "locale_keys"),),
    ),
)


def check_current_facts(root: Path) -> list[str]:
    """Return a list of current-facts drift errors (empty when consistent)."""
    try:
        facts = read_authoritative_facts(root)
    except (OSError, SyntaxError, ValueError) as exc:
        return [f"cannot read authoritative facts: {exc}"]

    errors: list[str] = []
    cache: dict[str, list[str]] = {}
    for rel_path, label, anchor_pattern, fields in _CURRENT_FACT_RULES:
        if rel_path not in cache:
            try:
                cache[rel_path] = (root / rel_path).read_text(encoding="utf-8").splitlines()
            except OSError as exc:
                errors.append(f"{rel_path}: cannot read current-facts file: {exc}")
                cache[rel_path] = []
        lines = cache[rel_path]
        matched = [
            (idx, line)
            for idx, line in enumerate(lines, start=1)
            if re.search(anchor_pattern, line)
        ]
        if not matched:
            errors.append(f"{rel_path}: current-facts anchor not found ({label})")
            continue
        for line_no, line in matched:
            for pattern, field in fields:
                hits = list(re.finditer(pattern, line))
                if not hits:
                    errors.append(
                        f"{rel_path}:{line_no}: anchor matched but pattern missing for "
                        f"{field} ({label})"
                    )
                    continue
                for hit in hits:
                    got = int(hit.group(1).replace(",", ""))
                    want = facts[field]
                    if got != want:
                        errors.append(
                            f"{rel_path}:{line_no}: {field} is {got} in doc but authoritative "
                            f"source has {want} ({label}); sync the current-fact line, "
                            f"do not edit historical records"
                        )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        version = check(root)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"release metadata check failed: {exc}", file=sys.stderr)
        return 1
    fact_errors = check_current_facts(root)
    if fact_errors:
        for message in fact_errors:
            print(f"current facts check failed: {message}", file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
