"""Validate release metadata and print the current version.

Used by ``scripts/release.ps1`` and by the version-consistency tests. The
checks are deliberately dependency-free and read files only.
"""

from __future__ import annotations

import argparse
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    args = parser.parse_args(argv)
    try:
        version = check(args.root.resolve())
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"release metadata check failed: {exc}", file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
