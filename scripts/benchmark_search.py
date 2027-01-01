"""Reproducible benchmark for two-character CJK bigram search (P2-2).

Seeds a temporary library database with synthetic items (1% matching the
two-character query), builds the search index, and compares
``search_entity_ids`` (bigram index) with the legacy ``LIKE`` scan for the same
query.  Run::

    .\\.venv\\Scripts\\python.exe scripts\\benchmark_search.py --items 10000

``--check-budget`` fails when the indexed query exceeds the budget or returns
no matches; run at two sizes (for example 5000 and 50000) to observe that the
indexed latency stays flat while LIKE grows with the catalog.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from media_library.database import Database
from media_library.paths import AppPaths
from media_library.search_index import rebuild, search_entity_ids

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from safe_removal import temporary_managed_dir  # noqa: E402

DEFAULT_QUERY = "同人"


def _seed(database: Database, items: int) -> None:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    connection = database.connect()
    try:
        root = connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES ('voice', 'BENCH', 'Bench', '', '.', 1, ?)
            """,
            (now,),
        )
        root_id = int(root.lastrowid or 0)
        rows = []
        for index in range(items):
            marker = "同人" if index % 100 == 0 else ("星灯" if index % 100 == 1 else "通常")
            rows.append(
                (
                    root_id,
                    f"bench/item-{index:06d}",
                    f"{marker}作品 第{index:06d}番 夜の物語",
                    "",
                    "voice",
                    "folder",
                    now,
                )
            )
        connection.executemany(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        connection.commit()
        rebuild(connection)
        connection.commit()
    finally:
        connection.close()


def _timed_search(database: Database, query: str, runs: int) -> tuple[float, int]:
    samples: list[float] = []
    matched = 0
    connection = database.connect()
    try:
        for _ in range(runs):
            started = time.perf_counter()
            ids = search_entity_ids(connection, query, "item", include_text=False)
            samples.append((time.perf_counter() - started) * 1000.0)
            matched = len(ids or ())
    finally:
        connection.close()
    return statistics.median(samples), matched


def _timed_like(database: Database, query: str, runs: int) -> float:
    samples: list[float] = []
    connection = database.connect()
    try:
        for _ in range(runs):
            started = time.perf_counter()
            connection.execute(
                "SELECT COUNT(*) FROM library_items WHERE name LIKE ?", (f"%{query}%",)
            ).fetchone()
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        connection.close()
    return statistics.median(samples)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", type=int, default=10000)
    parser.add_argument("--query", default=DEFAULT_QUERY)
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--check-budget", action="store_true")
    parser.add_argument("--budget-ms", type=float, default=150.0)
    args = parser.parse_args(argv)
    bench_root = Path(__file__).resolve().parent.parent / ".local" / "bench-search"
    with temporary_managed_dir(bench_root, "search-") as tmp:
        paths = AppPaths.for_home(tmp / "home")
        paths.ensure_runtime_dirs()
        database = Database(paths.database_path)
        database.initialize()
        _seed(database, args.items)
        indexed_ms, matched = _timed_search(database, args.query, args.runs)
        like_ms = _timed_like(database, args.query, args.runs)
    result = {
        "profile": "search_short_cjk",
        "items": args.items,
        "query": args.query,
        "runs": args.runs,
        "matched": matched,
        "indexed_median_ms": round(indexed_ms, 3),
        "like_median_ms": round(like_ms, 3),
        "speedup": round(like_ms / indexed_ms, 2) if indexed_ms > 0 else None,
    }
    budget_ok = indexed_ms <= args.budget_ms and matched > 0
    if args.check_budget:
        result["budget_ms"] = args.budget_ms
        result["budget_ok"] = budget_ok
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.check_budget and not budget_ok:
        print(
            "Search benchmark failed: indexed query exceeded budget or LIKE comparison",
            file=__import__("sys").stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
