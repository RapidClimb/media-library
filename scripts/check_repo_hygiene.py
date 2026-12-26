#!/usr/bin/env python3
"""Reject tracked repository junk and common text-file hygiene regressions.

The gate deliberately checks the working tree that Git would commit (LF line
endings, UTF-8, final newlines, no tracked caches/build output). It does not
look at ignored local evidence under ``.local/``.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[1]

BINARY_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".ttf",
        ".otf",
        ".woff",
        ".woff2",
        ".zip",
        ".7z",
        ".dll",
        ".exe",
        ".pdf",
        ".avif",
    }
)
FORBIDDEN_DIR_NAMES = frozenset(
    {
        ".git",
        ".venv",
        ".local",
        ".dev-home",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "__pycache__",
        ".idea",
        ".vscode",
        "node_modules",
        "htmlcov",
        ".tox",
        ".nox",
        ".eggs",
        "build",
        "dist",
    }
)
FORBIDDEN_SUFFIXES = frozenset(
    {
        ".pyc",
        ".pyo",
        ".pyd",
        ".log",
        ".tmp",
        ".bak",
        ".orig",
        ".rej",
        ".swp",
        ".swo",
        ".sqlite",
        ".sqlite3",
        ".db",
    }
)
FORBIDDEN_NAMES = frozenset({".DS_Store", "Thumbs.db", "coverage.json"})
ALLOWED_EMPTY_NAMES = frozenset({"__init__.py", ".gitkeep"})
BOM_ALLOWED_SUFFIXES = frozenset({".ps1", ".psm1", ".iss"})
UTF8_BOM = b"\xef\xbb\xbf"
MAX_FILE_BYTES = 4 * 1024 * 1024


def tracked_paths(root: Path) -> list[str]:
    """Return tracked paths in a stable order."""
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    return sorted(path for path in raw.decode("utf-8").split("\0") if path)


def path_issues(relative: str) -> list[str]:
    """Return hygiene problems implied by the path alone."""
    path = PurePosixPath(relative)
    issues: list[str] = []
    for directory in path.parts[:-1]:
        if directory in FORBIDDEN_DIR_NAMES:
            issues.append(f"{relative}: tracked forbidden directory '{directory}'")
        if directory.endswith(".egg-info"):
            issues.append(f"{relative}: tracked egg-info directory")
    name = path.name
    if name in FORBIDDEN_NAMES or name == ".coverage" or name.startswith(".coverage."):
        issues.append(f"{relative}: tracked generated filename")
    if name.endswith("~"):
        issues.append(f"{relative}: tracked editor backup file")
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        issues.append(f"{relative}: tracked generated/binary artifact ({path.suffix.lower()})")
    return issues


def content_issues(root: Path, relative: str) -> list[str]:
    """Return content checks for one tracked text file."""
    path = root / relative
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix in BINARY_SUFFIXES:
        return []
    try:
        data = path.read_bytes()
    except OSError as exc:
        return [f"{relative}: unreadable tracked file: {exc}"]
    issues: list[str] = []
    name = PurePosixPath(relative).name
    if len(data) > MAX_FILE_BYTES:
        issues.append(
            f"{relative}: {len(data)} bytes exceeds tracked text file limit "
            f"({MAX_FILE_BYTES} bytes)"
        )
    if not data and name not in ALLOWED_EMPTY_NAMES:
        issues.append(f"{relative}: empty tracked file")
    if b"\r" in data:
        issues.append(f"{relative}: non-LF line ending (expected LF)")
    if data and not data.endswith(b"\n"):
        issues.append(f"{relative}: missing final newline")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        issues.append(f"{relative}: not valid UTF-8")
        return issues
    has_bom = data.startswith(UTF8_BOM)
    if has_bom and suffix not in BOM_ALLOWED_SUFFIXES:
        issues.append(f"{relative}: unexpected UTF-8 BOM")
    if suffix in BOM_ALLOWED_SUFFIXES and not has_bom and any(byte > 127 for byte in data):
        issues.append(
            f"{relative}: non-ASCII Windows script/installer requires a UTF-8 BOM "
            "for Windows PowerShell 5.1 / Inno Setup"
        )
    return issues


def repository_issues(root: Path) -> list[str]:
    """Run all hygiene checks over tracked files under *root*."""
    paths = tracked_paths(root)
    issues: list[str] = []
    folded: dict[str, str] = {}
    for relative in paths:
        issues.extend(path_issues(relative))
        issues.extend(content_issues(root, relative))
        key = relative.casefold()
        previous = folded.setdefault(key, relative)
        if previous != relative:
            issues.append(f"{relative}: case-insensitive path collision with {previous}")
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--list", action="store_true", help="print tracked paths and exit")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        paths = tracked_paths(root)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Repository hygiene: cannot list tracked files in {root}: {exc}", file=sys.stderr)
        return 2
    if args.list:
        print("\n".join(paths))
        return 0
    issues = repository_issues(root)
    if issues:
        print("Repository hygiene failed:", file=sys.stderr)
        for issue in issues:
            print(f"- {issue}", file=sys.stderr)
        return 1
    print(f"Repository hygiene OK: {len(paths)} tracked files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
