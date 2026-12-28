#!/usr/bin/env python3
"""Generate and check current repository file-count metrics in docs/STATUS.md.

Only relative counts that are safe to derive from the tree live in the generated
block: Python source files, UI source files, and test_*.py files. Dated test
run / coverage evidence in CHANGELOG.md and release notes is intentionally not
rewritten here.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
START_MARKER = "<!-- repo-metrics:start -->"
END_MARKER = "<!-- repo-metrics:end -->"
STATUS_RELATIVE_PATH = Path("docs") / "STATUS.md"


def read_metrics(root: Path) -> dict[str, int]:
    """Count the current source and test files under *root*."""
    root = Path(root)
    package = root / "src" / "media_library"
    ui_dir = package / "ui"
    tests_dir = root / "tests"
    if not package.is_dir() or not ui_dir.is_dir() or not tests_dir.is_dir():
        raise ValueError("repository root is missing src/media_library, ui/, or tests/")
    metrics = {
        "source_files": sum(1 for path in package.rglob("*.py") if path.is_file()),
        "ui_files": sum(1 for path in ui_dir.rglob("*.py") if path.is_file()),
        "test_files": sum(1 for path in tests_dir.glob("test_*.py") if path.is_file()),
    }
    if any(value <= 0 for value in metrics.values()):
        raise ValueError("repository metrics would be empty; check the repository root")
    return metrics


def render_metrics(metrics: dict[str, int]) -> str:
    """Render the canonical STATUS.md block content (without markers)."""
    return (
        f"- 源码 Python 文件：**{metrics['source_files']}**"
        f"（其中 `ui/`：**{metrics['ui_files']}**）\n"
        f"- `tests/test_*.py` 测试文件：**{metrics['test_files']}**"
    )


def extract_metrics_block(text: str) -> str:
    """Return the content between the unique generated-block markers."""
    if text.count(START_MARKER) != 1 or text.count(END_MARKER) != 1:
        raise ValueError("STATUS.md must contain exactly one repo-metrics start/end marker pair")
    start = text.index(START_MARKER) + len(START_MARKER)
    end = text.index(END_MARKER, start)
    if end < start:
        raise ValueError("STATUS.md repo-metrics end marker precedes the start marker")
    return text[start:end].strip("\n")


def replace_metrics_block(text: str, content: str) -> str:
    """Replace only the generated block, preserving everything around it."""
    if text.count(START_MARKER) != 1 or text.count(END_MARKER) != 1:
        raise ValueError("STATUS.md must contain exactly one repo-metrics start/end marker pair")
    start = text.index(START_MARKER) + len(START_MARKER)
    end = text.index(END_MARKER, start)
    if end < start:
        raise ValueError("STATUS.md repo-metrics end marker precedes the start marker")
    return f"{text[:start]}\n{content}\n{text[end:]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--write", action="store_true", help="rewrite the STATUS.md metrics block")
    action.add_argument(
        "--check", action="store_true", help="fail when STATUS.md metrics are stale"
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    status_path = root / STATUS_RELATIVE_PATH
    try:
        text = status_path.read_text(encoding="utf-8")
        content = render_metrics(read_metrics(root))
        current = extract_metrics_block(text)
    except (OSError, ValueError) as exc:
        print(f"Repository metrics check failed: {exc}", file=sys.stderr)
        return 1

    if args.write:
        if current == content:
            print("Repository metrics already up to date.")
            return 0
        try:
            status_path.write_text(
                replace_metrics_block(text, content), encoding="utf-8", newline="\n"
            )
        except OSError as exc:
            print(f"Could not write repository metrics: {exc}", file=sys.stderr)
            return 1
        print(f"Updated repository metrics in {status_path}")
        return 0
    if args.check:
        if current != content:
            print(
                "Repository metrics are stale. Run `python scripts/repo_metrics.py --write` "
                "and commit the updated docs/STATUS.md.",
                file=sys.stderr,
            )
            return 1
        metrics = read_metrics(root)
        print(
            "Repository metrics OK: "
            f"{metrics['source_files']} source files, "
            f"{metrics['ui_files']} UI files, "
            f"{metrics['test_files']} test files."
        )
        return 0
    print(content)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
