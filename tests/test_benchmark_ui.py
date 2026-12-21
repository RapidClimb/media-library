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
        "card_paint_cold_ms",
        "card_paint_warm_ms",
        "thumbnail_cold_ms",
        "thumbnail_warm_ms",
        "image_viewer_flip_ms",
        "memory_after",
        "cover_cache_estimated_mb",
    ):
        assert key in report
    assert report["search_result_rows"] > 0
    assert report["environment"]["qt_platform"] == "offscreen"
