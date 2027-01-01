"""Synthetic v1.17.0 benchmark for the full-text index and search paths.

Usage (from the project root):
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_v1170.py

Uses a temporary home with generated TXT and SRT placeholders only; it never
touches real media or the installed application's data.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from safe_removal import temporary_managed_dir  # noqa: E402


def _best[T](repeat: int, function: Callable[[], T]) -> tuple[T, float]:
    result: T | None = None
    timings: list[float] = []
    for _ in range(max(1, repeat)):
        started = time.perf_counter()
        result = function()
        timings.append(time.perf_counter() - started)
    assert result is not None
    return result, min(timings)


def _write_fixtures(home: Path, items: int) -> tuple[int, int]:
    root = home / "番剧"
    paragraphs = [
        (
            f"第{i:04d}卷 第{j:02d}节 "
            "夜航者沿着旧灯塔的台阶向上，海面传来雾笛的回声，记录员在纸上写下时间与风向。"
        )
        for i in range(1, items + 1)
        for j in range(1, 19)
    ]
    cursor = 0
    for index in range(1, items + 1):
        folder = root / f"作品 {index:04d}"
        folder.mkdir(parents=True, exist_ok=True)
        lines = paragraphs[cursor : cursor + 18]
        cursor += 18
        if index % 25 == 0:
            lines.append("附录：雾港档案只在少数卷册的末尾出现，这是用于全文检索的专属词。")
        (folder / "story.txt").write_text("\n".join(lines), encoding="utf-8")
        (folder / "episode.srt").write_text(
            f"1\n00:00:01,000 --> 00:00:03,000\n第{index}集 开始\n\n"
            f"2\n00:00:04,000 --> 00:00:06,000\n灯塔与潮汐的对话 {index}\n",
            encoding="utf-8",
        )
    return len(paragraphs) * 18, items * 2


def run_case(items: int, repeat: int = 3) -> dict[str, object]:
    bench_root = Path(__file__).resolve().parent.parent / ".local" / "bench-v1170"
    with temporary_managed_dir(bench_root, "run-") as tmp:
        home = tmp / "home"
        from media_library.app import bootstrap

        context = bootstrap(home, console_log=False)
        fixture_started = time.perf_counter()
        char_hint, source_count = _write_fixtures(home, items)
        fixture_seconds = time.perf_counter() - fixture_started
        scan_started = time.perf_counter()
        context.library.scan(["anime"])
        scan_seconds = time.perf_counter() - scan_started

        cold_started = time.perf_counter()
        cold_report = context.text_index.refresh()
        cold_seconds = time.perf_counter() - cold_started
        warm_report, warm_seconds = _best(repeat, context.text_index.refresh)
        fts_hits, fts_seconds = _best(
            repeat, lambda: context.text_index.search_hits("雾港档案", limit=60)
        )
        short_hits, short_seconds = _best(
            repeat, lambda: context.text_index.search_hits("雾港", limit=60)
        )
        list_started = time.perf_counter()
        merged_items = context.library.list_items("anime", query="雾港档案", include_text=True)
        list_text_seconds = time.perf_counter() - list_started
        list_plain_started = time.perf_counter()
        plain_items = context.library.list_items("anime", query="雾港档案", include_text=False)
        list_plain_seconds = time.perf_counter() - list_plain_started
        stats = context.text_index.stats()
        clear_started = time.perf_counter()
        cleared = context.text_index.clear()
        clear_seconds = time.perf_counter() - clear_started
        return {
            "items": items,
            "sources_expected": source_count,
            "characters_hint": char_hint,
            "fixture_seconds": round(fixture_seconds, 4),
            "scan_seconds": round(scan_seconds, 4),
            "cold_index_seconds": round(cold_seconds, 4),
            "cold_index_discovered": cold_report.discovered,
            "cold_indexed": cold_report.indexed,
            "cold_chunks": cold_report.chunks,
            "warm_index_seconds": round(warm_seconds, 4),
            "warm_unchanged": warm_report.unchanged,
            "indexed_sources": stats.indexed,
            "chunks": stats.chunks,
            "fts_query_seconds": round(fts_seconds, 4),
            "fts_hits": len(fts_hits),
            "short_like_query_seconds": round(short_seconds, 4),
            "short_like_hits": len(short_hits),
            "list_with_text_seconds": round(list_text_seconds, 4),
            "list_with_text_count": len(merged_items),
            "list_without_text_seconds": round(list_plain_seconds, 4),
            "list_without_text_count": len(plain_items),
            "clear_seconds": round(clear_seconds, 4),
            "cleared_sources": cleared,
            "clear_runs": 1,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", type=int, default=300)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(run_case(args.items, args.repeat), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
