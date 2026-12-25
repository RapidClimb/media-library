"""Tests for the reproducible UI benchmark script (PF-6)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "benchmark_ui.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("benchmark_ui", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_evaluate_budgets_flags_regressions_and_ignores_missing() -> None:
    module = _load_module()
    metrics = {"model_reset_ms": 120.0, "filter_submit_all_ms": 10.0, "unknown_ms": 5.0}
    budgets = {
        "model_reset_ms": 100.0,
        "filter_submit_all_ms": 50.0,
        "card_paint_warm_ms": 5.0,
    }
    evaluation = module.evaluate_budgets(metrics, budgets)
    assert evaluation["model_reset_ms"]["ok"] is False
    assert evaluation["filter_submit_all_ms"]["ok"] is True
    assert "card_paint_warm_ms" not in evaluation
    assert "unknown_ms" not in evaluation


def test_missing_budget_metrics_and_new_budget_entries() -> None:
    module = _load_module()
    for key in (
        "comic_page_turn_ms",
        "comic_webtoon_jump_ms",
        "search_preview_open_ms",
        "search_preview_switch_ms",
        "image_compare_open_ms",
        "image_compare_switch_ms",
    ):
        assert key in module.QUICK_BUDGETS
    metrics = {"model_reset_ms": 10.0, "comic_page_turn_ms": 42.0}
    budgets = {
        "model_reset_ms": 100.0,
        "comic_page_turn_ms": 100.0,
        "image_compare_switch_ms": 50.0,
    }
    assert module.missing_budget_metrics(metrics, budgets) == ["image_compare_switch_ms"]
    assert module.missing_budget_metrics(metrics, {"model_reset_ms": 100.0}) == []
    # Missing metrics are not evaluated by evaluate_budgets; they are flagged separately.
    assert "image_compare_switch_ms" not in module.evaluate_budgets(metrics, budgets)


def test_resolve_profile_quick_mid_full_defaults() -> None:
    module = _load_module()
    parser = module._build_parser()

    quick = module.resolve_profile(parser.parse_args(["--quick"]))
    assert quick == ("quick", 300, 3, 2, 12)
    mid = module.resolve_profile(parser.parse_args(["--mid"]))
    assert mid == ("mid", 5000, 2, 2, 24)
    full = module.resolve_profile(parser.parse_args([]))
    assert full == ("full", 50000, 2, 3, 48)
    overridden = module.resolve_profile(
        parser.parse_args(["--mid", "--items", "60", "--repeat", "1"])
    )
    assert overridden == ("mid", 60, 1, 2, 24)


def test_benchmark_ui_quick_smoke_writes_report_and_meets_budgets(tmp_path: Path) -> None:
    output = tmp_path / "benchmark_ui.json"
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    env["MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE"] = "1"
    env["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--quick",
            "--items",
            "60",
            "--repeat",
            "1",
            "--startup-samples",
            "1",
            "--cover-count",
            "4",
            "--output",
            str(output),
            "--check-budgets",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["profile"] == "quick"
    assert report["items"] == 60
    assert report["budgets_ok"] is True
    for key in (
        "startup_cold_to_first_frame_ms",
        "window_construct_ms",
        "model_reset_ms",
        "filter_submit_all_ms",
        "search_input_p95_ms",
        "search_result_p50_ms",
        "search_result_p95_ms",
        "search_result_max_ms",
        "filter_submit_main_thread_max_ms",
        "filter_model_refresh_ms",
        "search_model_refresh_ms",
        "catalog_model_refresh_ms",
        "catalog_main_thread_block_max_ms",
        "catalog_badge_query_cold_ms",
        "catalog_badge_query_cached_ms",
        "catalog_badge_apply_page_ms",
        "card_paint_cold_ms",
        "card_paint_warm_ms",
        "thumbnail_cold_ms",
        "thumbnail_warm_ms",
        "image_viewer_flip_ms",
        "comic_page_turn_ms",
        "comic_webtoon_jump_ms",
        "search_preview_open_ms",
        "search_preview_switch_ms",
        "image_compare_open_ms",
        "image_compare_switch_ms",
        "compact_view_switch_ms",
        "compact_sort_main_thread_max_ms",
        "compact_filter_main_thread_max_ms",
        "memory_after",
        "cover_cache_estimated_mb",
    ):
        assert key in report
    assert report["search_result_rows"] > 0
    assert report["search_result_total"] >= report["search_result_rows"]
    assert report["search_load_more_included"] is False
    assert report["catalog_async_mode"] is False
    assert report["catalog_load_more_added"] == 0
    assert report["startup_segments_cold"]["startup_shown_to_first_frame_ms"] >= 0
    assert report["startup_segments_warm_median"]["startup_shown_to_first_frame_ms"] >= 0
    assert "background_start_delay_ms" in report["startup_inprocess_segments"]
    assert report["environment"]["qt_platform"] == "offscreen"
    assert report["budgets_ok"] is True
    assert report["budgets_missing"] == []
    assert "not_available" not in report
    assert report["comic_reader_ready"] is True
    assert report["comic_page_turn_samples"] >= 2
    assert report["comic_webtoon_jump_samples"] >= 2
    assert report["search_preview_switch_samples"] >= 2
    assert report["image_compare_switch_samples"] >= 3
    for key in (
        "comic_page_turn_ms",
        "comic_webtoon_jump_ms",
        "search_preview_open_ms",
        "search_preview_switch_ms",
        "image_compare_open_ms",
        "image_compare_switch_ms",
    ):
        assert key in report["budgets"]
        assert report["budgets"][key]["ok"] is True
