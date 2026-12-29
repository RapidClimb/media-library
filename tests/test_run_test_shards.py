"""Tests for scripts/run_test_shards.py (T1 test feedback acceleration)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    path = PROJECT_ROOT / "scripts" / "run_test_shards.py"
    spec = importlib.util.spec_from_file_location("script_run_test_shards", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_assign_shards_places_each_file_once_and_balances_load() -> None:
    module = _load_script()
    weights = {"tests/a.py": 10.0, "tests/b.py": 6.0, "tests/c.py": 5.0, "tests/d.py": 1.0}
    shards = module.assign_shards(weights, 2)
    assert len(shards) == 2
    flat = [name for shard in shards for name in shard]
    assert sorted(flat) == sorted(weights)
    assert len(flat) == len(set(flat))
    loads = [sum(weights[name] for name in shard) for shard in shards]
    assert abs(loads[0] - loads[1]) <= 10.0
    # Deterministic ordering: the largest file lands in shard 1.
    assert shards[0][0] == "tests/a.py"


def test_assign_shards_rejects_invalid_worker_counts() -> None:
    module = _load_script()
    for invalid in (0, -1):
        with pytest.raises(module.ShardError):
            module.assign_shards({"tests/a.py": 1.0}, invalid)
    with pytest.raises(module.ShardError):
        module.assign_shards({"tests/a.py": 1.0}, True)  # type: ignore[arg-type]


def test_build_file_nodes_rejects_unknown_missing_and_duplicate_nodes() -> None:
    module = _load_script()
    grouped = module.build_file_nodes(
        ["tests/test_a.py::test_one", "tests/test_b.py::test_two"],
        ["tests/test_a.py", "tests/test_b.py"],
    )
    assert grouped["tests/test_a.py"] == ["tests/test_a.py::test_one"]

    with pytest.raises(module.ShardError, match="unknown file"):
        module.build_file_nodes(["tests/test_x.py::test_one"], ["tests/test_a.py"])
    with pytest.raises(module.ShardError, match="collected no tests"):
        module.build_file_nodes(
            ["tests/test_a.py::test_one"], ["tests/test_a.py", "tests/test_b.py"]
        )
    with pytest.raises(module.ShardError, match="duplicate"):
        module.build_file_nodes(
            ["tests/test_a.py::test_one", "tests/test_a.py::test_one"], ["tests/test_a.py"]
        )


def test_cli_rejects_zero_workers(capsys: pytest.CaptureFixture[str]) -> None:
    module = _load_script()
    assert module.main(["--workers", "0"]) == 2
    assert "--workers must be >= 1" in capsys.readouterr().err


def _write_project(root: Path, extra_test: str | None = None) -> None:
    # Keep pytest from walking up into the real repository's pyproject.toml
    # when tmp_path lives under the checkout's .local directory.
    (root / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    (root / "src" / "dummy").mkdir(parents=True)
    (root / "src" / "dummy" / "__init__.py").write_text(
        "def value() -> int:\n    return 42\n", encoding="utf-8"
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_a.py").write_text(
        "from dummy import value\n\n\ndef test_value() -> None:\n    assert value() == 42\n",
        encoding="utf-8",
    )
    (tests / "test_b.py").write_text(
        "def test_two() -> None:\n    assert 2 + 2 == 4\n", encoding="utf-8"
    )
    if extra_test is not None:
        (tests / "test_fail.py").write_text(extra_test, encoding="utf-8")


def _common_args(root: Path) -> list[str]:
    return [
        "--root",
        str(root),
        "--output-dir",
        str(root / "out"),
        "--coverage-json",
        str(root / "coverage.json"),
        "--source",
        "src/dummy",
    ]


def test_sharded_run_succeeds_and_checks_counts(tmp_path: Path) -> None:
    module = _load_script()
    _write_project(tmp_path)
    exit_code = module.main([*_common_args(tmp_path), "--workers", "2"])
    assert exit_code == 0
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["collected_total"] == 2
    assert manifest["allocated_total"] == 2
    shard_files = [name for shard in manifest["shards"] for name in shard["files"]]
    assert sorted(shard_files) == ["tests/test_a.py", "tests/test_b.py"]
    summary = json.loads((tmp_path / "out" / "run-summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "sharded"
    assert summary["workers"] == 2
    assert summary["executed_total"] == 2
    assert summary["exit_code"] == 0
    assert len(summary["shards"]) == 2
    latest_start = max(float(shard["start_offset_s"]) for shard in summary["shards"])
    earliest_end = min(float(shard["end_offset_s"]) for shard in summary["shards"])
    assert latest_start < earliest_end, "shards must run concurrently"
    # Isolated TEMP/TMP and MEDIA_LIBRARY_HOME directories exist per shard.
    assert (tmp_path / "out" / "shard-1" / "tmp").is_dir()
    assert (tmp_path / "out" / "shard-1" / "home").is_dir()
    assert (tmp_path / "coverage.json").is_file()
    coverage = json.loads((tmp_path / "coverage.json").read_text(encoding="utf-8"))
    assert coverage["files"], "sharded coverage.json must contain measured files"
    assert any(
        name.replace("\\", "/").endswith("src/dummy/__init__.py") for name in coverage["files"]
    )
    assert not (tmp_path / ".coverage").exists()


def test_sharded_run_propagates_failure_and_keeps_logs(tmp_path: Path) -> None:
    module = _load_script()
    _write_project(
        tmp_path,
        extra_test="def test_broken() -> None:\n    assert False\n",
    )
    exit_code = module.main([*_common_args(tmp_path), "--workers", "2"])
    assert exit_code != 0
    summary = json.loads((tmp_path / "out" / "run-summary.json").read_text(encoding="utf-8"))
    assert summary["exit_code"] != 0
    failing = [shard for shard in summary["shards"] if shard["exit_code"] != 0]
    assert failing, "the failing shard must be recorded with a non-zero exit code"
    log_text = Path(failing[0]["log"]).read_text(encoding="utf-8", errors="replace")
    assert "test_broken" in log_text or "failed" in log_text


def test_serial_worker_one_runs_original_single_process_command(tmp_path: Path) -> None:
    module = _load_script()
    _write_project(tmp_path)
    exit_code = module.main([*_common_args(tmp_path), "--workers", "1"])
    assert exit_code == 0
    summary = json.loads((tmp_path / "out" / "run-summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "serial"
    assert summary["executed_total"] == 2
    assert (tmp_path / "out" / "serial.log").is_file()
    assert (tmp_path / "coverage.json").is_file()


def test_collection_errors_are_reported_not_swallowed(tmp_path: Path, capsys) -> None:
    module = _load_script()
    _write_project(tmp_path)
    (tmp_path / "tests" / "test_broken.py").write_text("def test(:\n", encoding="utf-8")
    assert module.main([*_common_args(tmp_path), "--workers", "2"]) == 2
    err = capsys.readouterr().err
    assert "collect-only failed" in err


def test_print_plan_emits_shards_without_running_tests(tmp_path: Path, capsys) -> None:
    module = _load_script()
    _write_project(tmp_path)
    exit_code = module.main([*_common_args(tmp_path), "--workers", "2", "--print-plan"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["collected"] == 2
    assert len(payload["shards"]) == 2
    assert not (tmp_path / "out").exists()


def test_script_exposes_help_and_serial_fallback() -> None:
    module = _load_script()
    with pytest.raises(SystemExit) as excinfo:
        module.main(["--help"])
    assert excinfo.value.code == 0
    assert sys.executable  # sanity: helper uses the active interpreter
