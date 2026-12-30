"""Reproducible UI / interaction benchmark (PF-6).

Usage (from the project root):
    # Quick regression used by CI (small synthetic library, budget checked)
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_ui.py --quick --check-budgets

    # Mid-size 5,000-item tier (recorded separately; writes benchmark_ui_5000.json)
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_ui.py --mid ^
        --output .local/ui_bench/benchmark_ui_5000.json

    # Full 50k baseline run (writes .local/ui_bench/benchmark_ui_50000.json)
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_ui.py --items 50000 --repeat 2

The script builds a temporary synthetic library, scans it through the real
service layer, then measures Qt-side paths on an offscreen QApplication:
cold / warm process start to first frame, main-window construction, model
reset and filter submission on a large list, incremental search input
latency, card painting (cold / warm cover cache), thumbnail creation
(cold / warm), image viewer page flips, comic reader page turns (paged and
webtoon jumps), search preview open / result switch, multi-image compare
mode switches and memory / cover-cache footprint.

It never touches real media, the real installation or the user's data folder.
Each result records the environment, item counts and repeat counts; JSON goes
to ``--output`` (default: ``.local/ui_bench/benchmark_ui_<items>.json``).
``--check-budgets`` fails with exit code 1 when a configured quick budget is
exceeded.  No telemetry is collected or uploaded.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

_PROCESS_T0 = time.perf_counter()

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from safe_removal import remove_safe_tree  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE", "1")
os.environ.setdefault("PYTHONUTF8", "1")

CATEGORY_DIRS: tuple[tuple[str, str], ...] = (
    ("games", "游戏"),
    ("anime", "番剧"),
    ("videos", "视频"),
    ("images", "图片"),
    ("voice", "音声"),
)

# Budgets are checked by ``--check-budgets`` (CI runs ``--quick --check-budgets``).
# They are deliberately loose regression thresholds, not targets: a healthy
# machine clears them by a wide margin; only a structural regression fails.
QUICK_BUDGETS: dict[str, float] = {
    "startup_cold_to_first_frame_ms": 15000.0,
    "startup_warm_to_first_frame_ms": 10000.0,
    "bootstrap_ms": 3000.0,
    "window_construct_ms": 6000.0,
    "window_show_to_first_paint_ms": 3000.0,
    "model_reset_ms": 500.0,
    "filter_submit_all_ms": 5000.0,
    "search_input_p95_ms": 1500.0,
    "card_paint_cold_ms": 25.0,
    "card_paint_warm_ms": 25.0,
    "thumbnail_cold_ms": 800.0,
    "thumbnail_warm_ms": 50.0,
    "image_viewer_flip_ms": 500.0,
    "comic_page_turn_ms": 3000.0,
    "comic_webtoon_jump_ms": 3000.0,
    "search_preview_open_ms": 1500.0,
    "search_preview_switch_ms": 1000.0,
    "image_compare_open_ms": 5000.0,
    "image_compare_switch_ms": 2000.0,
    "compact_view_switch_ms": 500.0,
    "compact_sort_main_thread_max_ms": 500.0,
    "compact_filter_main_thread_max_ms": 500.0,
}

# Profile defaults; ``--mid`` is the 5,000-item tier recorded separately from
# the quick regression and the 50,000-item baseline.
PROFILE_DEFAULTS: dict[str, dict[str, int]] = {
    "quick": {"items": 300, "repeat": 3, "startup_samples": 2, "cover_count": 12},
    "mid": {"items": 5000, "repeat": 2, "startup_samples": 2, "cover_count": 24},
    "full": {"items": 50000, "repeat": 2, "startup_samples": 3, "cover_count": 48},
}

# Metrics measured in milliseconds (for budget evaluation / summary only).
MS_METRICS: tuple[str, ...] = tuple(QUICK_BUDGETS) + (
    "catalog_badge_query_cold_ms",
    "catalog_badge_query_cached_ms",
    "catalog_badge_apply_page_ms",
    "filter_submit_main_thread_max_ms",
    "filter_model_refresh_ms",
    "search_result_p50_ms",
    "search_result_p95_ms",
    "search_result_max_ms",
    "search_model_refresh_ms",
    "search_catalog_query_p50_ms",
    "catalog_load_more_ms",
    "catalog_main_thread_block_max_ms",
    "catalog_model_refresh_ms",
    "compact_view_switch_ms",
    "compact_view_switch_back_ms",
    "compact_sort_total_ms",
    "compact_sort_main_thread_max_ms",
    "compact_filter_total_ms",
    "compact_filter_main_thread_max_ms",
)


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


def _ms(seconds: float) -> float:
    return round(seconds * 1000.0, 3)


def _timed(function: Callable[[], object]) -> tuple[object, float]:
    started = time.perf_counter()
    result = function()
    return result, time.perf_counter() - started


def _best_ms(repeat: int, function: Callable[[], object]) -> float:
    timings = []
    for _ in range(max(1, repeat)):
        _result, elapsed = _timed(function)
        timings.append(elapsed)
    return _ms(min(timings))


def _percentile(samples: list[float], fraction: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def evaluate_budgets(
    metrics: dict[str, object], budgets: dict[str, float]
) -> dict[str, dict[str, float | bool]]:
    """Compare measured millisecond metrics with budgets and return details."""
    results: dict[str, dict[str, float | bool]] = {}
    for key, limit in budgets.items():
        value = metrics.get(key)
        if not isinstance(value, (int, float)):
            continue
        results[key] = {
            "value": float(value),
            "budget": float(limit),
            "ok": float(value) <= float(limit),
        }
    return results


def missing_budget_metrics(metrics: dict[str, object], budgets: dict[str, float]) -> list[str]:
    """Return budget keys that have no numeric measurement in ``metrics``."""
    return sorted(key for key in budgets if not isinstance(metrics.get(key), (int, float)))


def resolve_profile(args: argparse.Namespace) -> tuple[str, int, int, int, int]:
    """Map CLI profile flags / overrides to ``(profile, items, repeat, ...)``."""
    profile = "quick" if args.quick else ("mid" if args.mid else "full")
    defaults = PROFILE_DEFAULTS[profile]
    items = max(1, args.items or defaults["items"])
    repeat = max(1, args.repeat or defaults["repeat"])
    startup_samples = max(1, args.startup_samples or defaults["startup_samples"])
    cover_count = max(1, args.cover_count or defaults["cover_count"])
    return profile, items, repeat, startup_samples, cover_count


def _write_fixtures(home: Path, items: int) -> dict[str, int]:
    """Create ``items`` real top-level folders across the five library roots."""
    roots = {category: home / directory for category, directory in CATEGORY_DIRS}
    for root in roots.values():
        root.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    started = time.perf_counter()
    for index in range(1, items + 1):
        category, _directory = CATEGORY_DIRS[(index - 1) % len(CATEGORY_DIRS)]
        ordinal = counts.get(category, 0) + 1
        counts[category] = ordinal
        folder = roots[category] / f"作品 {ordinal:05d}"
        folder.mkdir()
        if category == "games":
            (folder / "Game.exe").write_bytes(b"MZ")
        elif category == "anime":
            (folder / "episode 01.mp4").write_bytes(b"x" * 32)
        elif category == "videos":
            (folder / "clip.mp4").write_bytes(b"x" * 32)
        elif category == "images":
            (folder / "01.png").write_bytes(b"x" * 32)
        else:
            (folder / "track01.mp3").write_bytes(b"x" * 32)
    return {
        "items_written": sum(counts.values()),
        "fixture_write_ms": _ms(time.perf_counter() - started),
    }


def _make_jpeg(path: Path, index: int, size: tuple[int, int] = (560, 420)) -> None:
    from PIL import Image, ImageDraw

    base = (24 + index * 17 % 90, 34 + index * 11 % 70, 42 + index * 7 % 80)
    accent = (255 - index * 13 % 120, 190 - index * 9 % 80, 60 + index * 21 % 150)
    image = Image.new("RGB", size, base)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 140, size[1]), fill=(255, 250, 0))
    draw.rectangle((140, 0, size[0], size[1]), fill=base)
    draw.ellipse((220, 50, size[0] - 30, size[1] - 60), fill=accent)
    draw.text((170, 24), f"BENCH {index:02d}", fill=(237, 237, 237))
    image.save(path, "JPEG", quality=88)


def _make_png(path: Path, index: int, size: tuple[int, int] = (640, 420)) -> None:
    from PIL import Image, ImageDraw

    base = (32 + index * 23 % 100, 48 + index * 13 % 80, 70 + index * 17 % 90)
    image = Image.new("RGB", size, base)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, size[1] - 60, size[0], size[1]), fill=(255, 250, 0))
    draw.ellipse((80 + index * 30, 60, 360 + index * 30, 340), fill=(240, 240, 240))
    image.save(path, "PNG")


def _wait_for_scan(app, window, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if getattr(window, "_scan_started_once", False) and not window._scanning:
            app.processEvents()
            return True
        time.sleep(0.01)
    app.processEvents()
    return False


def _settle(app, budget_ms: int = 40) -> None:
    deadline = time.monotonic() + budget_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def _wait_catalog_idle(app, window, timeout: float = 60.0) -> float:
    """Pump events until the async catalog query/debounce settles.

    Returns the longest single ``processEvents`` slice (seconds), which is the
    main-thread work spent applying a result (model reset, badges, UI labels).
    """
    deadline = time.monotonic() + timeout
    max_block = 0.0
    while time.monotonic() < deadline:
        started = time.perf_counter()
        app.processEvents()
        max_block = max(max_block, time.perf_counter() - started)
        if not window.catalog_query_active():
            break
        time.sleep(0.002)
    app.processEvents()
    return max_block


def _run_startup_probe(home: Path, theme: str, language: str) -> int:
    """Child process: measure process/module/window start to first paint."""
    import PySide6
    from PySide6.QtCore import QEvent, QObject, QTimer
    from PySide6.QtWidgets import QApplication

    from media_library.app import bootstrap
    from media_library.ui.main_window import MainWindow
    from media_library.ui.theme import apply_app_style

    t_imported = time.perf_counter()
    app = QApplication.instance() or QApplication(["benchmark-ui-probe"])
    apply_app_style(app)
    t_app = time.perf_counter()
    context = bootstrap(home, console_log=False)
    t_bootstrap = time.perf_counter()
    apply_app_style(app, theme, language)
    # The probe measures startup/render only; skip the startup scan kickoff so
    # no background scan mutates the seeded home while measuring.
    original_start_scan = MainWindow._start_scan
    original_start_mixed = MainWindow._start_mixed_scan
    MainWindow._start_scan = lambda self: None  # type: ignore[method-assign]
    MainWindow._start_mixed_scan = lambda self: None  # type: ignore[method-assign]
    try:
        window = MainWindow(context)
        t_window = time.perf_counter()

        class _PaintSpy(QObject):
            def __init__(self) -> None:
                super().__init__()
                self.painted_at: float | None = None

            def eventFilter(self, watched, event) -> bool:  # Qt override
                if event.type() == QEvent.Type.Paint and self.painted_at is None:
                    self.painted_at = time.perf_counter()
                return False

        spy = _PaintSpy()
        app.installEventFilter(spy)
        window.show()
        t_shown = time.perf_counter()
        QTimer.singleShot(5000, app.quit)
        deadline = time.monotonic() + 5.0
        while spy.painted_at is None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.001)
        painted_at = spy.painted_at or time.perf_counter()
        app.removeEventFilter(spy)
        window.hide()
        timing = context.startup_timing
        result = {
            "probe_total_ms": _ms(painted_at - _PROCESS_T0),
            "import_ms": _ms(t_imported - _PROCESS_T0),
            "qt_app_ms": _ms(t_app - t_imported),
            "bootstrap_ms": _ms(t_bootstrap - t_app),
            "window_construct_ms": _ms(t_window - t_bootstrap),
            "show_to_first_paint_ms": _ms(painted_at - t_shown),
            "pyside_version": PySide6.__version__,
        }
        if "process_started" in timing and "bootstrap_finished" in timing:
            result["startup_process_to_bootstrap_ms"] = _ms(
                timing["bootstrap_finished"] - timing["process_started"]
            )
        if "bootstrap_finished" in timing and "window_constructed" in timing:
            result["startup_bootstrap_to_window_ms"] = _ms(
                timing["window_constructed"] - timing["bootstrap_finished"]
            )
        if "window_constructed" in timing and "shown" in timing:
            result["startup_window_to_shown_ms"] = _ms(
                timing["shown"] - timing["window_constructed"]
            )
        if "shown" in timing and "first_frame" in timing:
            result["startup_shown_to_first_frame_ms"] = _ms(timing["first_frame"] - timing["shown"])
        if "process_started" in timing and "first_frame" in timing:
            result["startup_process_to_first_frame_ms"] = _ms(
                timing["first_frame"] - timing["process_started"]
            )
    finally:
        MainWindow._start_scan = original_start_scan  # type: ignore[method-assign]
        MainWindow._start_mixed_scan = original_start_mixed  # type: ignore[method-assign]
    print(json.dumps(result, ensure_ascii=False), flush=True)
    os._exit(0)


def _run_startup_samples(home: Path, theme: str, language: str, samples: int) -> dict[str, object]:
    runs: list[dict[str, object]] = []
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    env["MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE"] = "1"
    env["PYTHONUTF8"] = "1"
    for _index in range(max(1, samples)):
        started = time.perf_counter()
        completed = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--startup-probe",
                "--home",
                str(home),
                "--theme",
                theme,
                "--lang",
                language,
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
            check=False,
        )
        wall_ms = _ms(time.perf_counter() - started)
        record: dict[str, object] = {"wall_ms": wall_ms, "returncode": completed.returncode}
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        if completed.returncode == 0 and lines:
            try:
                record.update(json.loads(lines[-1]))
            except json.JSONDecodeError:
                record["raw_stdout"] = completed.stdout[-400:]
        else:
            record["stderr"] = completed.stderr[-400:]
        runs.append(record)
    ok_runs = [run for run in runs if run.get("returncode") == 0]
    walls = [float(run["wall_ms"]) for run in ok_runs if "wall_ms" in run]
    first_wall = float(runs[0]["wall_ms"]) if runs else 0.0
    warm = walls[1:] if len(walls) > 1 else walls
    segment_keys = (
        "startup_process_to_bootstrap_ms",
        "startup_bootstrap_to_window_ms",
        "startup_window_to_shown_ms",
        "startup_shown_to_first_frame_ms",
        "startup_process_to_first_frame_ms",
    )

    def _segments_cold() -> dict[str, float]:
        if not ok_runs:
            return {}
        return {key: float(ok_runs[0][key]) for key in segment_keys if key in ok_runs[0]}

    def _segments_warm_median() -> dict[str, float]:
        warm_runs = ok_runs[1:] if len(ok_runs) > 1 else ok_runs
        summary: dict[str, float] = {}
        for key in segment_keys:
            values = [float(run[key]) for run in warm_runs if key in run]
            if values:
                summary[key] = round(statistics.median(values), 3)
        return summary

    return {
        "startup_cold_to_first_frame_ms": first_wall,
        "startup_warm_to_first_frame_ms": round(min(warm), 3) if warm else 0.0,
        "startup_warm_median_ms": round(statistics.median(warm), 3) if warm else 0.0,
        "startup_segments_cold": _segments_cold(),
        "startup_segments_warm_median": _segments_warm_median(),
        "startup_probe_samples": runs,
    }


def _measure_thumbnails(context, work_dir: Path, count: int, repeat: int) -> dict[str, object]:
    count = max(1, count)
    sources = []
    for index in range(count):
        source = work_dir / f"thumb_source_{index:02d}.jpg"
        _make_jpeg(source, index)
        sources.append(source)
    context.thumbnails.clear()
    cold = []
    for source in sources:
        started = time.perf_counter()
        context.thumbnails.get_or_create(source)
        cold.append(time.perf_counter() - started)
    warm = []
    for _ in range(max(1, repeat)):
        for source in sources:
            started = time.perf_counter()
            context.thumbnails.get_or_create(source)
            warm.append(time.perf_counter() - started)
    files = (
        list(context.thumbnails.directory.glob("*.jpg"))
        if context.thumbnails.directory.is_dir()
        else []
    )
    return {
        "thumbnail_cold_ms": _ms(statistics.median(cold)),
        "thumbnail_cold_total_ms": _ms(sum(cold)),
        "thumbnail_warm_ms": _ms(statistics.median(warm)),
        "thumbnail_cache_files": len(files),
        "thumbnail_cache_mb": round(sum(path.stat().st_size for path in files) / 1_048_576, 3),
    }


def _measure_card_paint(
    app, window, context, items, work_dir: Path, count: int, repeat: int
) -> dict[str, object]:
    from dataclasses import replace

    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

    from media_library.ui.library_view import CELL_HEIGHT, CELL_WIDTH

    count = max(1, min(count, len(items)))
    paint_items = []
    cover_paths: list[str] = []
    for index in range(count):
        source = work_dir / f"cover_source_{index:02d}.jpg"
        _make_jpeg(source, index)
        cover_paths.append(str(source))
        item = replace(
            items[index],
            cover_path=str(source),
            badges=("合集 A",) if index % 5 == 0 else (),
            availability="offline" if index % 7 == 0 else items[index].availability,
        )
        paint_items.append(item)

    model = window._model
    delegate = window._delegate
    view = window._list_view
    model.set_items(paint_items)
    delegate.invalidate_cover_cache()
    _settle(app, 10)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, CELL_WIDTH, CELL_HEIGHT)
    option.state = QStyle.StateFlag.State_Enabled
    option.widget = view
    canvas = QImage(CELL_WIDTH, CELL_HEIGHT, QImage.Format.Format_ARGB32)

    def paint_all() -> None:
        painter = QPainter(canvas)
        try:
            for row in range(len(paint_items)):
                delegate.paint(painter, option, model.index(row, 0))
        finally:
            painter.end()

    # Cold: cache empty; paint must not wait for decoding.
    cold = []
    for _ in range(max(1, repeat)):
        delegate.invalidate_cover_cache()
        started = time.perf_counter()
        paint_all()
        cold.append((time.perf_counter() - started) / max(1, len(paint_items)))

    # Wait for the asynchronous cover jobs to fill the in-memory cache.
    cover_width = CELL_WIDTH - 12
    cover_height = 114
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        app.processEvents()
        if all(
            delegate._cover_loader.lookup(path, cover_width, cover_height) is not None
            for path in cover_paths
        ):
            break
        time.sleep(0.005)
    app.processEvents()
    warm = []
    for _ in range(max(1, repeat)):
        started = time.perf_counter()
        paint_all()
        warm.append((time.perf_counter() - started) / max(1, len(paint_items)))
    app.processEvents()

    cache = getattr(delegate._cover_loader, "_cache", {})
    cache_bytes = 0
    for entry in cache.values():
        pixmap = getattr(entry, "pixmap", None)
        if pixmap is not None and not pixmap.isNull():
            cache_bytes += pixmap.width() * pixmap.height() * 4
    cache_mb = round(cache_bytes / 1_048_576, 3)
    return {
        "card_paint_cold_ms": _ms(statistics.median(cold)),
        "card_paint_warm_ms": _ms(statistics.median(warm)),
        "card_paint_samples": len(paint_items),
        "cover_cache_entries": len(cache),
        "cover_cache_estimated_mb": cache_mb,
    }


def _measure_image_viewer(app, context, work_dir: Path, count: int = 4) -> dict[str, object]:
    from media_library.media_files import MediaFile
    from media_library.ui.image_viewer import ImageViewerDialog

    files = []
    for index in range(count):
        path = work_dir / f"viewer_source_{index:02d}.png"
        _make_png(path, index)
        files.append(MediaFile(path=path, relative_path=path.name))
    started = time.perf_counter()
    dialog = ImageViewerDialog(context, None, files)
    open_ms = _ms(time.perf_counter() - started)
    try:
        dialog.show()
        _settle(app, 20)
        flips = []
        for _ in range(max(2, count * 2)):
            started = time.perf_counter()
            dialog._go(1)
            app.processEvents()
            flips.append(time.perf_counter() - started)
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
    return {
        "image_viewer_open_ms": open_ms,
        "image_viewer_flip_ms": _ms(statistics.median(flips)),
        "image_viewer_flip_samples": len(flips),
    }


def _write_bench_comic(path: Path, pages: int = 12) -> Path:
    import io
    import zipfile

    from PIL import Image

    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for index in range(pages):
            color = (40 + index * 17 % 80, 70 + index * 11 % 70, 110 + index * 13 % 60)
            image = Image.new("RGB", (760, 1100), color)
            buffer = io.BytesIO()
            image.save(buffer, "PNG", compress_level=1)
            archive.writestr(f"{index + 1:03d}.png", buffer.getvalue())
    return path


def _wait_comic_page_ready(app, dialog, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if (
            dialog._comic_page_token is None
            and dialog._comic_scale_token is None
            and dialog._comic_scale_target is None
            and (dialog._page_pixmap is not None or dialog._page_load_error is not None)
        ):
            app.processEvents()
            return True
        time.sleep(0.004)
    app.processEvents()
    return False


def _wait_webtoon_ready(app, dialog, index: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if (
            dialog._comic_webtoon_layout_ready
            and index in dialog._comic_webtoon_view.loaded_indices()
            and index not in dialog._comic_webtoon_pending
        ):
            for _ in range(2):
                app.processEvents()
            return True
        time.sleep(0.004)
    app.processEvents()
    return False


def _measure_comic_reader(app, context, work_dir: Path, repeat: int) -> dict[str, object]:
    """Measure paged comic turns and webtoon jumps on a synthetic CBZ."""
    from media_library.ui.reader_dialog import ReaderDialog

    archive = _write_bench_comic(work_dir / "comic_bench.cbz", pages=12)
    dialog = ReaderDialog(context, archive)
    dialog.resize(1100, 800)
    dialog.show()
    for _ in range(3):
        app.processEvents()
    ready = _wait_comic_page_ready(app, dialog) and bool(getattr(dialog, "is_comic", False))
    turns: list[float] = []
    webtoon_jumps: list[float] = []
    try:
        if ready:
            forward = max(1, repeat)
            for index in range(max(2, repeat * 2)):
                started = time.perf_counter()
                dialog._go_page(1 if index < forward else -1)
                _wait_comic_page_ready(app, dialog)
                turns.append(time.perf_counter() - started)
            dialog._set_comic_webtoon(True, persist=False)
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                app.processEvents()
                if dialog._comic_webtoon_layout_ready and dialog._comic_webtoon_page_sizes:
                    break
                time.sleep(0.004)
            _wait_webtoon_ready(app, dialog, 0)
            page_count = len(dialog._content.pages) if dialog._content is not None else 0
            for index in range(max(2, repeat * 2)):
                target = min(4 + index % 5, max(0, page_count - 1))
                started = time.perf_counter()
                dialog._go_page_to(target)
                _wait_webtoon_ready(app, dialog, target)
                webtoon_jumps.append(time.perf_counter() - started)
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
    return {
        "comic_reader_ready": bool(ready),
        "comic_page_turn_ms": _ms(statistics.median(turns)) if turns else 0.0,
        "comic_page_turn_samples": len(turns),
        "comic_webtoon_jump_ms": _ms(statistics.median(webtoon_jumps)) if webtoon_jumps else 0.0,
        "comic_webtoon_jump_samples": len(webtoon_jumps),
    }


def _preview_sample(index: int):
    from media_library.ui.search_preview import PreviewData

    snippet = (
        f"雾港档案 第 {index + 1} 章：夜班记录里反复出现同一个名字，"
        "值班员在码头仓库发现了第二批未登记的箱子。"
    ) * 6
    return PreviewData(
        kind="fulltext",
        title=f"作品 {index + 1:05d}",
        meta="番剧 │ 2.1 MB",
        path=f"D:\\Library\\anime\\work_{index + 1:05d}\\story.txt",
        snippet=snippet,
        can_reveal=True,
        can_locate=True,
    )


def _measure_search_preview(app, context, repeat: int) -> dict[str, object]:
    """Measure preview pane first open and switching between results."""
    from media_library.ui.search_preview import SearchPreviewPane

    query = "雾港档案"
    samples = [_preview_sample(index) for index in range(6)]
    started = time.perf_counter()
    pane = SearchPreviewPane(context.translator.tr)
    pane.resize(420, 640)
    pane.set_result(samples[0], query)
    pane.show()
    app.processEvents()
    open_ms = _ms(time.perf_counter() - started)
    switches: list[float] = []
    try:
        for index in range(max(2, repeat * 2)):
            data = samples[(index + 1) % len(samples)]
            started = time.perf_counter()
            pane.set_result(data, query)
            app.processEvents()
            switches.append(time.perf_counter() - started)
    finally:
        pane.close()
        pane.deleteLater()
        app.processEvents()
    return {
        "search_preview_open_ms": open_ms,
        "search_preview_switch_ms": _ms(statistics.median(switches)),
        "search_preview_switch_samples": len(switches),
    }


def _measure_image_compare(
    app, context, work_dir: Path, repeat: int, count: int = 4
) -> dict[str, object]:
    """Measure multi-image compare open (incl. decode) and mode switches."""
    from media_library.media_files import MediaFile
    from media_library.ui.image_compare import ImageCompareDialog
    from media_library.ui.image_compare_parts import MODE_DIFF, MODE_OVERLAY, MODE_SIDE

    files = []
    for index in range(count):
        path = work_dir / f"compare_source_{index:02d}.png"
        _make_png(path, index)
        files.append(MediaFile(path=path, relative_path=path.name))
    started = time.perf_counter()
    dialog = ImageCompareDialog(context, files)
    dialog.resize(960, 640)
    dialog.show()
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        app.processEvents()
        if dialog._decode_inflight == 0 and len(dialog._images) >= len(files):
            break
        time.sleep(0.004)
    for _ in range(3):
        app.processEvents()
    open_ms = _ms(time.perf_counter() - started)
    switches: list[float] = []
    try:
        modes = (MODE_OVERLAY, MODE_DIFF, MODE_SIDE)
        for index in range(max(3, repeat * 3)):
            mode = modes[index % len(modes)]
            started = time.perf_counter()
            dialog.set_mode(mode)
            app.processEvents()
            switches.append(time.perf_counter() - started)
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
    return {
        "image_compare_open_ms": open_ms,
        "image_compare_switch_ms": _ms(statistics.median(switches)),
        "image_compare_switch_samples": len(switches),
    }


def _measure_compact_view(app, window, repeat: int) -> dict[str, object]:
    """Measure cards <-> compact switching, header sorting and filtering."""
    previous_mode = getattr(window, "_catalog_view_mode", "cards")
    previous_sort = getattr(window, "_sort_key", "default")
    previous_query = window._search_input.text()

    switch_times: list[float] = []
    back_times: list[float] = []
    for _ in range(max(1, repeat)):
        started = time.perf_counter()
        window._set_catalog_view_mode("compact")
        app.processEvents()
        switch_times.append(time.perf_counter() - started)
        started = time.perf_counter()
        window._set_catalog_view_mode("cards")
        app.processEvents()
        back_times.append(time.perf_counter() - started)
    window._set_catalog_view_mode("compact")
    app.processEvents()

    sort_main: list[float] = []
    sort_total: list[float] = []
    sort_blocks: list[float] = []
    for index in range(max(1, repeat)):
        # Alternate columns so each click maps to a different sort key.
        column = 0 if index % 2 == 0 else 5
        started = time.perf_counter()
        window._on_table_sort_requested(column)
        sort_main.append(time.perf_counter() - started)
        sort_blocks.append(_wait_catalog_idle(app, window, timeout=120.0))
        sort_total.append(time.perf_counter() - started)

    filter_total: list[float] = []
    filter_blocks: list[float] = []
    for index in range(max(1, repeat)):
        query = "作品 00" if index % 2 == 0 else "作品 0"
        started = time.perf_counter()
        window._search_input.setText(query)
        app.processEvents()
        filter_blocks.append(_wait_catalog_idle(app, window, timeout=120.0))
        filter_total.append(time.perf_counter() - started)
    window._search_input.setText("")
    filter_blocks.append(_wait_catalog_idle(app, window, timeout=120.0))

    if previous_sort != window._sort_key:
        window._sort_key = previous_sort
        window._sync_sort_combo_selection()
        window._update_table_sort_indicator()
    window._search_input.setText(previous_query)
    window._reload_items()
    _wait_catalog_idle(app, window, timeout=120.0)
    window._set_catalog_view_mode(previous_mode)
    app.processEvents()
    return {
        "compact_view_switch_ms": _ms(statistics.median(switch_times)),
        "compact_view_switch_back_ms": _ms(statistics.median(back_times)),
        "compact_view_rows": window._model.rowCount(),
        "compact_sort_total_ms": _ms(statistics.median(sort_total)),
        "compact_sort_main_thread_max_ms": _ms(max(sort_main + sort_blocks)),
        "compact_filter_total_ms": _ms(statistics.median(filter_total)),
        "compact_filter_main_thread_max_ms": _ms(max(filter_blocks)),
    }


def run_benchmark(
    items: int,
    repeat: int,
    startup_samples: int,
    cover_count: int,
    theme: str = "default",
    language: str = "zh_CN",
    keep_home: bool = False,
) -> dict[str, object]:
    from PySide6 import __version__ as pyside_version
    from PySide6.QtWidgets import QApplication

    from media_library.app import bootstrap
    from media_library.ui.main_window import ALL_VIEW, MainWindow
    from media_library.ui.theme import apply_app_style

    tmp_parent = ROOT / ".local" / "bench-ui"
    tmp_parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"ml-bench-ui-{items}-", dir=tmp_parent))
    home = tmp / "home"
    work_dir = tmp / "work"
    result: dict[str, object] = {
        "items": items,
        "repeat": max(1, repeat),
        "startup_samples": max(1, startup_samples),
        "cover_count": cover_count,
        "theme": theme,
        "language": language,
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "pyside6": pyside_version,
            "qt_platform": os.environ.get("QT_QPA_PLATFORM", "offscreen"),
            "qt_scale_factor": os.environ.get("QT_SCALE_FACTOR", "1"),
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "note": (
                "Synthetic library and offscreen Qt; numbers are trend evidence, "
                "not a claim about real collections."
            ),
        },
    }
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        result.update(_write_fixtures(home, items))

        app = QApplication.instance() or QApplication(["benchmark-ui"])
        apply_app_style(app)
        context, bootstrap_seconds = _timed(lambda: bootstrap(home, console_log=False))
        result["bootstrap_ms"] = _ms(bootstrap_seconds)
        scan_started = time.perf_counter()
        report = context.library.scan()
        result["scan_ms"] = _ms(time.perf_counter() - scan_started)
        result["scan_indexed"] = report.indexed_count
        with context.database.connection() as connection:
            connection.execute("UPDATE library_items SET favorite = 1 WHERE id % 100 = 0")
            connection.commit()

        # Startup probes run against the seeded home before the in-process UI.
        result.update(_run_startup_samples(home, theme, language, startup_samples))

        context_inproc, bootstrap_seconds = _timed(lambda: bootstrap(home, console_log=False))
        result["inprocess_bootstrap_ms"] = _ms(bootstrap_seconds)
        apply_app_style(app, theme, language)
        window, construct_seconds = _timed(lambda: MainWindow(context_inproc))
        result["window_construct_ms"] = _ms(construct_seconds)
        window.resize(1380, 860)
        show_started = time.perf_counter()
        window.show()
        app.processEvents()
        _settle(app, 40)
        result["window_show_to_first_paint_ms"] = _ms(time.perf_counter() - show_started)
        if not _wait_for_scan(app, window, timeout=60.0):
            result["scan_wait_ok"] = False
        else:
            result["scan_wait_ok"] = True
        # Automatic post-scan background jobs (full-text, fingerprints) are
        # deliberately left running, matching the baseline measurement setup.
        timing = getattr(context_inproc, "startup_timing", {})
        inproc_segments: dict[str, object] = {}
        if "shown" in timing and "first_frame" in timing:
            inproc_segments["show_to_first_frame_ms"] = _ms(timing["first_frame"] - timing["shown"])
        if "first_frame" in timing and "background_started" in timing:
            inproc_segments["background_start_delay_ms"] = _ms(
                timing["background_started"] - timing["first_frame"]
            )
        result["startup_inprocess_segments"] = inproc_segments
        window._on_category_clicked(ALL_VIEW)
        window._search_input.setText("")
        window._favorites_only = False
        _settle(app, 20)
        window._reload_items()
        _wait_catalog_idle(app, window, timeout=60.0)
        catalog_async = bool(window._should_query_async())
        result["catalog_async_mode"] = catalog_async

        items_list = context_inproc.library.list_items("all", sort="title")
        result["list_items_loaded"] = len(items_list)
        model_reset = []
        for _ in range(max(1, repeat)):
            started = time.perf_counter()
            window._model.set_items(items_list)
            app.processEvents()
            model_reset.append(time.perf_counter() - started)
        result["model_reset_ms"] = _ms(min(model_reset))
        result["model_reset_median_ms"] = _ms(statistics.median(model_reset))

        # Badge lookup cost: cold scan vs revision-cached hit, plus page apply.
        from media_library.ui.controllers.catalog_controller import CatalogController

        badge_ctl = CatalogController(context_inproc)
        started = time.perf_counter()
        badge_ctl._badge_sets()  # benchmark internal cache path
        result["catalog_badge_query_cold_ms"] = _ms(time.perf_counter() - started)
        started = time.perf_counter()
        badge_ctl._badge_sets()
        result["catalog_badge_query_cached_ms"] = _ms(time.perf_counter() - started)
        page_items = list(window._model.items())[:300]
        started = time.perf_counter()
        badge_ctl.items_with_badges(page_items)
        result["catalog_badge_apply_page_ms"] = _ms(time.perf_counter() - started)

        # Instrument Qt model resets performed by catalog result application.
        model_refresh_samples: list[float] = []
        original_set_items = window._model.set_items

        def timed_set_items(items) -> None:
            refresh_started = time.perf_counter()
            try:
                original_set_items(items)
            finally:
                model_refresh_samples.append(time.perf_counter() - refresh_started)

        window._model.set_items = timed_set_items  # type: ignore[method-assign]

        filter_runs: list[float] = []
        filter_main: list[float] = []
        filter_models: list[float] = []
        filter_block_max = 0.0
        for _ in range(max(1, repeat)):
            before_models = len(model_refresh_samples)
            started = time.perf_counter()
            window._reload_items()
            main_elapsed = time.perf_counter() - started
            block_max = _wait_catalog_idle(app, window, timeout=60.0)
            elapsed = time.perf_counter() - started
            filter_runs.append(elapsed)
            filter_main.append(main_elapsed)
            filter_block_max = max(filter_block_max, block_max)
            new_models = model_refresh_samples[before_models:]
            if new_models:
                filter_models.append(new_models[-1])
        result["filter_submit_all_ms"] = _ms(min(filter_runs))
        result["filter_submit_rows"] = window._model.rowCount()
        result["filter_submit_total"] = int(
            getattr(window, "_catalog_result_total", window._model.rowCount())
        )
        result["filter_submit_main_thread_max_ms"] = _ms(max(filter_main))
        result["filter_main_thread_block_max_ms"] = _ms(filter_block_max)
        if filter_models:
            result["filter_model_refresh_ms"] = _ms(statistics.median(filter_models))

        # Incremental input-to-result latency.  For large libraries the input
        # handler only debounces/queues work; the wait loop measures the async
        # query round trip and the longest main-thread apply slice separately.
        query = "作品 00"
        input_blocks: list[float] = []
        result_latencies: list[float] = []
        internal_query_ms: list[float] = []
        search_models: list[float] = []
        search_block_max = 0.0
        for round_index in range(max(1, repeat)):
            window._search_input.setText("")
            search_block_max = max(search_block_max, _wait_catalog_idle(app, window, timeout=60.0))
            for length in range(1, len(query) + 1):
                prefix = query[:length]
                before_models = len(model_refresh_samples)
                started = time.perf_counter()
                window._search_input.setText(prefix)
                app.processEvents()
                input_block = time.perf_counter() - started
                block_max = _wait_catalog_idle(app, window, timeout=60.0)
                ready = time.perf_counter() - started
                input_blocks.append(input_block)
                result_latencies.append(ready)
                search_block_max = max(search_block_max, block_max)
                new_models = model_refresh_samples[before_models:]
                if new_models:
                    search_models.append(new_models[-1])
                last_query_ms = getattr(window, "last_catalog_query_ms", None)
                if catalog_async and last_query_ms is not None:
                    internal_query_ms.append(float(last_query_ms) / 1000.0)
            del round_index
        result["search_input_query"] = query
        result["search_input_samples"] = len(input_blocks)
        result["search_input_p50_ms"] = _ms(_percentile(input_blocks, 0.50))
        result["search_input_p95_ms"] = _ms(_percentile(input_blocks, 0.95))
        result["search_input_max_ms"] = _ms(max(input_blocks) if input_blocks else 0.0)
        result["search_result_p50_ms"] = _ms(_percentile(result_latencies, 0.50))
        result["search_result_p95_ms"] = _ms(_percentile(result_latencies, 0.95))
        result["search_result_max_ms"] = _ms(max(result_latencies) if result_latencies else 0.0)
        if search_models:
            result["search_model_refresh_ms"] = _ms(statistics.median(search_models))
        if internal_query_ms:
            result["search_catalog_query_p50_ms"] = _ms(statistics.median(internal_query_ms))
        result["search_result_rows"] = window._model.rowCount()
        result["search_result_total"] = int(
            getattr(window, "_catalog_result_total", window._model.rowCount())
        )
        result["search_load_more_included"] = False

        # Optional one-page append proves pagination; latency samples above did
        # not trigger or include load-more rows.
        load_more_block = 0.0
        load_more_added = 0
        load_more_seconds = 0.0
        if catalog_async and result["search_result_total"] > result["search_result_rows"]:
            before_rows = window._model.rowCount()
            load_more_started = time.perf_counter()
            window._request_catalog_query(preserve_selection=True, debounce=0, append=True)
            load_more_block = _wait_catalog_idle(app, window, timeout=60.0)
            load_more_seconds = time.perf_counter() - load_more_started
            load_more_added = window._model.rowCount() - before_rows
        result["catalog_load_more_ms"] = _ms(load_more_seconds)
        result["catalog_load_more_added"] = load_more_added
        window._search_input.setText("")
        reset_block = _wait_catalog_idle(app, window, timeout=60.0)
        result["catalog_main_thread_block_max_ms"] = _ms(
            max(filter_block_max, search_block_max, load_more_block, reset_block)
        )
        if model_refresh_samples:
            result["catalog_model_refresh_ms"] = _ms(statistics.median(model_refresh_samples))
        window._model.set_items = original_set_items  # type: ignore[method-assign]
        result.update(_measure_compact_view(app, window, repeat))

        result.update(
            _measure_thumbnails(context_inproc, work_dir, max(4, cover_count // 2), repeat)
        )
        paint_started_memory = _memory_mb()
        result["memory_after_window"] = paint_started_memory
        result.update(
            _measure_card_paint(
                app, window, context_inproc, items_list, work_dir, cover_count, repeat
            )
        )
        result.update(_measure_image_viewer(app, context_inproc, work_dir))
        result.update(_measure_comic_reader(app, context_inproc, work_dir, repeat))
        result.update(_measure_search_preview(app, context_inproc, repeat))
        result.update(_measure_image_compare(app, context_inproc, work_dir, repeat))
        result["memory_after"] = _memory_mb()

        window.close()
        window.deleteLater()
        app.processEvents()
    finally:
        logger = logging.getLogger("media_library")
        for handler in tuple(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        if not keep_home:
            remove_safe_tree(tmp, tmp_parent)
        else:
            result["kept_home"] = str(tmp)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", type=int, default=0, help="synthetic library item count")
    parser.add_argument("--repeat", type=int, default=0, help="repeat count for timed paths")
    parser.add_argument(
        "--startup-samples",
        type=int,
        default=0,
        help="subprocess startup samples (first = cold, rest = warm)",
    )
    parser.add_argument(
        "--cover-count", type=int, default=0, help="cards painted in the card-paint benchmark"
    )
    profile_group = parser.add_mutually_exclusive_group()
    profile_group.add_argument("--quick", action="store_true", help="small CI regression profile")
    profile_group.add_argument(
        "--mid", action="store_true", help="mid-size 5,000-item profile (recorded separately)"
    )
    parser.add_argument("--theme", default="default", choices=("default", "dark"))
    parser.add_argument("--lang", default="zh_CN", choices=("zh_CN", "en", "ja"))
    parser.add_argument("--output", default="", help="path for the JSON report")
    parser.add_argument("--check-budgets", action="store_true")
    parser.add_argument("--keep-home", action="store_true")
    parser.add_argument("--startup-probe", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--home", default="", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.startup_probe:
        return _run_startup_probe(Path(args.home), args.theme, args.lang)

    profile, items, repeat, startup_samples, cover_count = resolve_profile(args)

    result = run_benchmark(
        items=items,
        repeat=repeat,
        startup_samples=startup_samples,
        cover_count=cover_count,
        theme=args.theme,
        language=args.lang,
        keep_home=args.keep_home,
    )
    result["profile"] = profile
    if args.check_budgets:
        evaluation = evaluate_budgets(result, QUICK_BUDGETS)
        result["budgets"] = evaluation
        missing = missing_budget_metrics(result, QUICK_BUDGETS)
        result["budgets_missing"] = missing
        failed = {key: detail for key, detail in evaluation.items() if not detail["ok"]}
        result["budgets_ok"] = not failed and not missing
    output = args.output
    if not output:
        output = str(ROOT / ".local" / "ui_bench" / f"benchmark_ui_{items}.json")
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    summary = {key: result.get(key) for key in MS_METRICS if key in result}
    print(
        json.dumps(
            {
                "profile": result["profile"],
                "items": items,
                "repeat": repeat,
                "metrics_ms": summary,
                "budgets_ok": result.get("budgets_ok"),
                "output": str(output_path),
            },
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )
    if args.check_budgets and not result.get("budgets_ok"):
        print(
            "UI benchmark budget exceeded: "
            + json.dumps(
                {
                    "failed": {
                        key: detail for key, detail in result["budgets"].items() if not detail["ok"]
                    },
                    "missing": result.get("budgets_missing", []),
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
