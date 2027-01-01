r"""Synthetic large-library benchmark for library listing and search.

Usage (from the project root):
    .\.venv\Scripts\python.exe scripts\benchmark_large_library.py

Uses a temporary home only; never touches real media or the installed app's data.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from media_library.app import bootstrap

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from safe_removal import temporary_managed_dir  # noqa: E402


def _seed(context, count: int) -> None:
    root = context.library.list_roots("videos")[0]
    now = datetime.now(UTC).isoformat(timespec="seconds")
    connection = context.database.connect()
    try:
        with connection:
            connection.executemany(
                """
                INSERT INTO library_items (
                    root_id, relative_path, name, title, category, kind,
                    size_bytes, modified_ns, is_missing, indexed_at, favorite
                ) VALUES (?, ?, ?, ?, 'videos', 'file', 1024, 1, 0, ?, 0)
                """,
                (
                    (root.id, f"bench/{i:05d} episode {i}.mp4", f"episode {i}", f"episode {i}", now)
                    for i in range(count)
                ),
            )
    finally:
        connection.close()


def run_case(count: int) -> dict[str, object]:
    bench_root = Path(__file__).resolve().parent.parent / ".local" / "bench-large-library"
    with temporary_managed_dir(bench_root, "run-") as directory:
        home = directory / "home"
        context = bootstrap(home, console_log=False)
        seed_started = time.perf_counter()
        _seed(context, count)
        seed_elapsed = time.perf_counter() - seed_started
        list_started = time.perf_counter()
        all_items = context.library.list_items("videos", sort="title")
        list_elapsed = time.perf_counter() - list_started
        search_started = time.perf_counter()
        search_items = context.library.list_items("videos", query="episode 9999", sort="title")
        search_elapsed = time.perf_counter() - search_started
        repeat_started = time.perf_counter()
        repeat_items = context.library.list_items("videos", sort="title")
        repeat_elapsed = time.perf_counter() - repeat_started
        return {
            "items": count,
            "seed_seconds": round(seed_elapsed, 4),
            "list_all_seconds": round(list_elapsed, 4),
            "list_all_count": len(all_items),
            "search_seconds": round(search_elapsed, 4),
            "search_count": len(search_items),
            "list_all_repeat_seconds": round(repeat_elapsed, 4),
            "list_all_repeat_count": len(repeat_items),
        }


def main() -> None:
    # Keep the historical 1k/10k rows and add the 50k threshold tracked by the
    # v1.16.8 large-library acceptance notes.
    results = [run_case(count) for count in (1000, 10000, 50000)]
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
