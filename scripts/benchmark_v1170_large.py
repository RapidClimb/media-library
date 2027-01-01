"""Synthetic v1.17.0 large-library benchmark (10k / 30k / 50k items).

Usage (from the project root):
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_v1170_large.py
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_v1170_large.py --sizes 10000,30000,50000

The script builds a temporary library with real files on disk (TXT/SRT text
sources on a subset of items), runs a real library scan, then measures scan,
listing/filtering, full-text indexing and query paths.  It never touches real
media or the installed application's data.  Each size is written to its own
JSON file under ``--output-dir``.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import platform
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from safe_removal import remove_safe_tree  # noqa: E402

CATEGORY_DIRS: tuple[tuple[str, str], ...] = (
    ("games", "游戏"),
    ("anime", "番剧"),
    ("videos", "视频"),
    ("images", "图片"),
    ("voice", "音声"),
)

_STORY = (
    "第{index:05d}卷 夜航者沿着旧灯塔的台阶向上，海面传来雾笛的回声，记录员在纸上写下时间与风向。"
)
_APPENDIX = "附录：雾港档案只在少数卷册的末尾出现，这是用于全文检索的专属词。"
_SUBTITLE = (
    "1\n00:00:01,000 --> 00:00:03,000\n第{index}集 开始\n\n"
    "2\n00:00:04,000 --> 00:00:06,000\n灯塔与潮汐的对话 {index}\n"
)


def _best[T](repeat: int, function: Callable[[], T]) -> tuple[T, float]:
    result: T | None = None
    timings: list[float] = []
    for _ in range(max(1, repeat)):
        started = time.perf_counter()
        result = function()
        timings.append(time.perf_counter() - started)
    assert result is not None
    return result, round(min(timings), 4)


def _memory_mb() -> dict[str, float]:
    """Current and peak working set / RSS in MiB (best effort per platform)."""
    if os.name == "nt":
        try:

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            kernel32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_ProcessMemoryCounters),
                ctypes.c_ulong,
            ]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            handle = kernel32.GetCurrentProcess()
            ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
            if ok:
                return {
                    "rss_mb": round(counters.WorkingSetSize / 1_048_576, 1),
                    "peak_rss_mb": round(counters.PeakWorkingSetSize / 1_048_576, 1),
                }
        except Exception:
            pass
        return {}
    try:
        info: dict[str, float] = {}
        with open("/proc/self/status", encoding="ascii", errors="ignore") as status_file:
            for line in status_file:
                if line.startswith("VmRSS:"):
                    info["rss_mb"] = round(int(line.split()[1]) / 1024, 1)
                elif line.startswith("VmHWM:"):
                    info["peak_rss_mb"] = round(int(line.split()[1]) / 1024, 1)
        return info
    except OSError:
        return {}


def _write_fixtures(home: Path, items: int) -> dict[str, int]:
    """Create ``items`` real top-level folders across the five library roots."""
    roots = {category: home / directory for category, directory in CATEGORY_DIRS}
    for root in roots.values():
        root.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    text_sources = 0
    fixture_started = time.perf_counter()
    for index in range(1, items + 1):
        category, directory = CATEGORY_DIRS[(index - 1) % len(CATEGORY_DIRS)]
        ordinal = counts.get(category, 0) + 1
        counts[category] = ordinal
        folder = roots[category] / f"作品 {ordinal:05d}"
        folder.mkdir()
        if category == "anime":
            story = _STORY.format(index=ordinal)
            if ordinal % 200 == 0:
                story = f"{story}\n{_APPENDIX}"
            (folder / "story.txt").write_text(story, encoding="utf-8")
            (folder / "episode.srt").write_text(_SUBTITLE.format(index=ordinal), encoding="utf-8")
            text_sources += 2
        elif category == "voice":
            (folder / "notes.txt").write_text(_STORY.format(index=ordinal), encoding="utf-8")
            text_sources += 1
    return {
        "items_written": sum(counts.values()),
        "text_sources_expected": text_sources,
        "fixture_seconds_hint": round(time.perf_counter() - fixture_started, 4),
    }


def _database_size_bytes(database_path: Path) -> int:
    total = 0
    for candidate in (
        Path(database_path),
        Path(f"{database_path}-wal"),
        Path(f"{database_path}-shm"),
    ):
        try:
            total += candidate.stat().st_size
        except OSError:
            continue
    return total


def run_case(items: int, repeat: int = 2) -> dict[str, object]:
    from media_library.app import bootstrap

    tmp_parent = ROOT / ".local" / "bench-large"
    tmp_parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"ml-bench-large-{items}-", dir=tmp_parent))
    result: dict[str, object] = {"items": items}
    try:
        home = tmp / "home"
        fixture = _write_fixtures(home, items)
        result.update(fixture)
        context = bootstrap(home, console_log=False)
        memory_before = _memory_mb()

        scan_started = time.perf_counter()
        first_scan = context.library.scan()
        scan_first_seconds = time.perf_counter() - scan_started
        repeat_scan_started = time.perf_counter()
        second_scan = context.library.scan()
        scan_repeat_seconds = time.perf_counter() - repeat_scan_started
        result["scan_first_seconds"] = round(scan_first_seconds, 4)
        result["scan_repeat_seconds"] = round(scan_repeat_seconds, 4)
        result["scan_first_indexed"] = first_scan.indexed_count
        result["scan_repeat_indexed"] = second_scan.indexed_count

        # Mark every 100th item as favorite for the filter path.
        with context.database.connection() as connection:
            connection.execute("UPDATE library_items SET favorite = 1 WHERE id % 100 = 0")
            connection.commit()

        list_best: dict[str, object] = {}
        all_items, all_seconds = _best(
            repeat, lambda: context.library.list_items("all", sort="title")
        )
        list_best["list_all_seconds"] = all_seconds
        list_best["list_all_count"] = len(all_items)
        query_items, query_seconds = _best(
            repeat,
            lambda: context.library.list_items(
                "all", query="雾港档案", sort="title", include_text=True
            ),
        )
        list_best["list_query_fts_seconds"] = query_seconds
        list_best["list_query_fts_count"] = len(query_items)
        plain_query_items, plain_query_seconds = _best(
            repeat,
            lambda: context.library.list_items(
                "all", query="雾港档案", sort="title", include_text=False
            ),
        )
        list_best["list_query_metadata_only_seconds"] = plain_query_seconds
        list_best["list_query_metadata_only_count"] = len(plain_query_items)
        favorite_items, favorite_seconds = _best(
            repeat, lambda: context.library.list_items("all", favorites_only=True, sort="title")
        )
        list_best["list_favorites_seconds"] = favorite_seconds
        list_best["list_favorites_count"] = len(favorite_items)
        available_items, available_seconds = _best(
            repeat,
            lambda: context.library.list_items("all", availability="available", sort="title"),
        )
        list_best["list_available_seconds"] = available_seconds
        list_best["list_available_count"] = len(available_items)
        result.update(list_best)

        covers_dir = context.paths.covers_dir
        covers_dir.mkdir(parents=True, exist_ok=True)
        cover_listing_started = time.perf_counter()
        cover_files = [entry.name for entry in os.scandir(covers_dir) if entry.is_file()]
        result["cover_cache_listing_seconds"] = round(
            time.perf_counter() - cover_listing_started, 4
        )
        result["cover_cache_files"] = len(cover_files)

        cold_started = time.perf_counter()
        cold_report = context.text_index.refresh()
        cold_seconds = time.perf_counter() - cold_started
        warm_report, warm_seconds = _best(repeat, context.text_index.refresh)
        result["index_cold_seconds"] = round(cold_seconds, 4)
        result["index_cold_discovered"] = cold_report.discovered
        result["index_cold_indexed"] = cold_report.indexed
        result["index_cold_chunks"] = cold_report.chunks
        result["index_warm_seconds"] = warm_seconds
        result["index_warm_unchanged"] = warm_report.unchanged

        # Incremental refresh: modify one existing TXT source (new mtime + text).
        anime_root = home / "番剧"
        changed_file = None
        for candidate in sorted(anime_root.glob("作品 */story.txt"))[:1]:
            changed_file = candidate
            break
        if changed_file is not None:
            original = changed_file.read_text(encoding="utf-8")
            changed_file.write_text(original + "\n增量标记。", encoding="utf-8")
            incremental_started = time.perf_counter()
            incremental_report = context.text_index.refresh()
            incremental_seconds = time.perf_counter() - incremental_started
            result["index_incremental_seconds"] = round(incremental_seconds, 4)
            result["index_incremental_indexed"] = incremental_report.indexed
            result["index_incremental_unchanged"] = incremental_report.unchanged

        fts_hits, fts_seconds = _best(
            repeat, lambda: context.text_index.search_hits("雾港档案", limit=60)
        )
        result["fts_query_seconds"] = fts_seconds
        result["fts_hits"] = len(fts_hits)
        short_hits, short_seconds = _best(
            repeat, lambda: context.text_index.search_hits("雾港", limit=60)
        )
        result["short_like_query_seconds"] = short_seconds
        result["short_like_hits"] = len(short_hits)
        stats = context.text_index.stats()
        result["index_stats_total"] = stats.total
        result["index_stats_indexed"] = stats.indexed
        result["index_stats_chunks"] = stats.chunks
        result["database_size_bytes"] = _database_size_bytes(context.paths.database_path)
        result["database_size_mb"] = round(result["database_size_bytes"] / 1_048_576, 2)
        memory_after = _memory_mb()
        result["memory_before"] = memory_before
        result["memory_after"] = memory_after
    finally:
        logger = logging.getLogger("media_library")
        for handler in tuple(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        remove_safe_tree(tmp, tmp_parent)
    return result


def _parse_sizes(text: str) -> list[int]:
    sizes: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        value = int(part)
        if value <= 0:
            raise argparse.ArgumentTypeError("sizes must be positive integers")
        sizes.append(value)
    if not sizes:
        raise argparse.ArgumentTypeError("no sizes given")
    return sizes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default="10000,30000,50000", help="comma separated item counts")
    parser.add_argument("--repeat", type=int, default=2, help="best-of repeats for read paths")
    parser.add_argument(
        "--output-dir",
        default=".local/v1.17.0",
        help="directory for bench_large_<n>.json files",
    )
    args = parser.parse_args(argv)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    environment = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "Synthetic library; numbers are not a claim about real collections.",
    }
    combined: list[dict[str, object]] = []
    for size in _parse_sizes(args.sizes):
        result = run_case(size, max(1, args.repeat))
        result["environment"] = environment
        target = output_dir / f"bench_large_{size}.json"
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        combined.append(result)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    (output_dir / "bench_large_all.json").write_text(
        json.dumps(combined, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
