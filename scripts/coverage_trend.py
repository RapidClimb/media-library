"""Compare key-service coverage with the committed baseline and print a summary.

CI runs ``coverage run -m pytest`` on Python 3.14, exports ``coverage.json``
and calls this script so every run records a coverage trend table next to the
test count.  A drop larger than ``--max-regression`` percentage points fails
the job; ``--update-baseline`` refreshes the committed baseline after an
intentional change.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASELINE = PROJECT_ROOT / "docs" / "coverage_baseline.json"

# Services whose behaviour the release gates rely on.  Paths are suffixes of
# coverage.py's file keys, using forward slashes on every platform.
KEY_SERVICES: tuple[tuple[str, str], ...] = (
    ("database", "media_library/database.py"),
    ("library.service", "media_library/library/service.py"),
    ("search_index", "media_library/search_index.py"),
    ("text_index", "media_library/text_index.py"),
    ("backup", "media_library/backup.py"),
    ("maintenance", "media_library/maintenance.py"),
    ("tagging", "media_library/tagging.py"),
    ("collections", "media_library/collections.py"),
    ("bookmarks", "media_library/bookmarks.py"),
    ("metadata.service", "media_library/metadata/service.py"),
    ("playback.positions", "media_library/playback/positions.py"),
    ("playback.volumes", "media_library/playback/volumes.py"),
    ("settings", "media_library/settings.py"),
)


def load_coverage(path: Path) -> dict[str, float]:
    """Return ``{service_name: covered_percent}`` from a coverage.json export."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read coverage JSON {path}: {exc}") from exc
    files = payload.get("files")
    if not isinstance(files, dict):
        raise ValueError("coverage JSON has no 'files' mapping")
    normalized = {
        str(name).replace("\\", "/"): value
        for name, value in files.items()
        if isinstance(value, dict)
    }
    result: dict[str, float] = {}
    for service, suffix in KEY_SERVICES:
        match = next(
            (value for name, value in normalized.items() if name.endswith(suffix)),
            None,
        )
        if match is None:
            continue
        summary = match.get("summary")
        if isinstance(summary, dict) and isinstance(summary.get("percent_covered"), (int, float)):
            result[service] = round(float(summary["percent_covered"]), 2)
    return result


def load_baseline(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read coverage baseline {path}: {exc}") from exc
    services = payload.get("services") if isinstance(payload, dict) else None
    if not isinstance(services, dict):
        raise ValueError("coverage baseline has no 'services' mapping")
    return {
        str(key): round(float(value), 2)
        for key, value in services.items()
        if isinstance(value, (int, float))
    }


def format_table(current: dict[str, float], baseline: dict[str, float] | None = None) -> str:
    """Render a Markdown table with optional baseline and delta columns."""
    has_baseline = bool(baseline)
    lines = [
        "| 关键服务 | 覆盖率 % | 基线 % | 变化 (百分点) |",
        "|---|---:|---:|---:|",
    ]
    for service, _suffix in KEY_SERVICES:
        if service not in current:
            continue
        value = current[service]
        if has_baseline:
            base = baseline.get(service) if baseline else None
            if base is None:
                lines.append(f"| {service} | {value:.2f} | — | 新增 |")
            else:
                lines.append(f"| {service} | {value:.2f} | {base:.2f} | {value - base:+.2f} |")
        else:
            lines.append(f"| {service} | {value:.2f} | — | — |")
    if not lines[2:]:
        lines.append("| （未找到关键服务文件） | — | — | — |")
    return "\n".join(lines)


def regressions(
    current: dict[str, float], baseline: dict[str, float], max_regression: float
) -> list[tuple[str, float, float, float]]:
    """Return ``(service, current, baseline, delta)`` rows dropping too far."""
    failures: list[tuple[str, float, float, float]] = []
    for service, value in current.items():
        base = baseline.get(service)
        if base is None:
            continue
        delta = round(value - base, 2)
        if delta < -abs(max_regression):
            failures.append((service, value, base, delta))
    return failures


def write_baseline(path: Path, current: dict[str, float]) -> None:
    payload = {
        "format": "media-library-coverage-baseline",
        "version": 1,
        "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "services": {
            service: current[service] for service, _ in KEY_SERVICES if service in current
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path, help="path to coverage.py JSON export")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument(
        "--max-regression",
        type=float,
        default=1.0,
        help="allowed drop in percentage points before failing (default: 1.0)",
    )
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument(
        "--require-all-services",
        action="store_true",
        help="fail when any of the 13 key services is missing from coverage JSON",
    )
    parser.add_argument(
        "--summary",
        default="",
        help="optional Markdown file (for example $GITHUB_STEP_SUMMARY) to append to",
    )
    args = parser.parse_args(argv)
    try:
        current = load_coverage(args.coverage_json)
        baseline = {} if args.update_baseline else load_baseline(args.baseline)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.require_all_services:
        missing = [service for service, _ in KEY_SERVICES if service not in current]
        if missing:
            print(
                "coverage JSON is missing required services: " + ", ".join(missing),
                file=sys.stderr,
            )
            return 2
    if args.update_baseline:
        write_baseline(args.baseline, current)
        print(f"coverage baseline updated: {args.baseline}")
        baseline = dict(current)
    table = format_table(current, baseline)
    print(table)
    failures = regressions(current, baseline, args.max_regression) if baseline else []
    if args.summary:
        target = Path(args.summary)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write("\n### 关键服务覆盖率\n\n")
                handle.write(table)
                handle.write("\n")
                if failures:
                    handle.write("\n覆盖率回退超过阈值：\n")
                    for service, value, base, delta in failures:
                        handle.write(f"- {service}: {base:.2f}% → {value:.2f}% ({delta:+.2f})\n")
        except OSError as exc:
            print(f"Could not write coverage summary: {exc}", file=sys.stderr)
            return 2
    for service, value, base, delta in failures:
        print(
            f"coverage regression: {service} {base:.2f}% -> {value:.2f}% ({delta:+.2f} pt)",
            file=sys.stderr,
        )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
