"""Release/version discipline: one source of truth and matching release artifacts."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

from media_library import __version__

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def _pyproject() -> dict:
    return tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_version_is_valid_semver() -> None:
    assert SEMVER.match(__version__)


def test_pyproject_reads_version_from_package_single_source() -> None:
    project = _pyproject()["project"]
    assert "version" not in project
    assert "version" in project["dynamic"]
    dynamic = _pyproject()["tool"]["setuptools"]["dynamic"]
    assert dynamic["version"] == {"attr": "media_library.__version__"}


def test_changelog_has_heading_for_current_version() -> None:
    changelog = (PROJECT_ROOT / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
    pattern = re.compile(rf"^### .*v{re.escape(__version__)}\b", re.MULTILINE)
    assert pattern.search(changelog), f"docs/CHANGELOG.md has no section for v{__version__}"


def test_release_notes_file_exists_for_current_version() -> None:
    notes = PROJECT_ROOT / "docs" / "releases" / f"v{__version__}.md"
    assert notes.is_file(), f"missing release notes: {notes}"
    assert notes.read_text(encoding="utf-8").strip(), "release notes must not be empty"


def test_check_release_script_accepts_the_current_tree() -> None:
    script = PROJECT_ROOT / "scripts" / "check_release.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == __version__


def test_check_release_script_rejects_static_pyproject_version(tmp_path: Path) -> None:
    (tmp_path / "src" / "media_library").mkdir(parents=True)
    (tmp_path / "src" / "media_library" / "__init__.py").write_text(
        '__version__ = "1.2.3"\n', encoding="utf-8"
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "media-library"\nversion = "1.2.3"\n', encoding="utf-8"
    )
    script = PROJECT_ROOT / "scripts" / "check_release.py"
    result = subprocess.run(
        [sys.executable, str(script), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "must not hard-code project.version" in result.stderr
