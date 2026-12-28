"""Run the full pytest suite in balanced file shards and merge coverage.

Each shard is an independent ``pytest`` subprocess under ``coverage run
--parallel-mode`` with its own ``TEMP``/``TMP`` and ``MEDIA_LIBRARY_HOME`` so
Qt and user-data state never leak between workers.  Every test file is
assigned to exactly one shard; after all shards finish the coverage data files
are combined into one ``coverage.json``.

``--workers 1`` keeps the original serial command for comparison and triage.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ".local/test-shards"
DEFAULT_WEIGHTS = "scripts/test_shard_weights.json"
DEFAULT_SOURCE = "src/media_library"


class ShardError(RuntimeError):
    """A planning, inventory or integration invariant was violated."""


def discover_test_files(root: Path) -> list[str]:
    """Return every ``tests/test_*.py`` file as a POSIX relative path."""
    tests_dir = root / "tests"
    files = sorted(
        path.relative_to(root).as_posix() for path in tests_dir.glob("test_*.py") if path.is_file()
    )
    if not files:
        raise ShardError(f"No test files found under {tests_dir}")
    return files


def base_environment(root: Path) -> dict[str, str]:
    """Return a child environment that imports the checkout's src and tests."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE", "1")
    prefix = os.pathsep.join([str(root / "src"), str(root / "tests")])
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{prefix}{os.pathsep}{existing}" if existing else prefix
    return env


def collect_inventory(root: Path, python: str) -> list[str]:
    """Collect every test node with ``pytest --collect-only -q``."""
    command = [python, "-m", "pytest", "-q", "--collect-only", "-p", "no:cacheprovider"]
    completed = subprocess.run(
        command,
        cwd=root,
        env=base_environment(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise ShardError(f"pytest --collect-only failed ({completed.returncode}): {detail[-2000:]}")
    nodes = [
        line.strip()
        for line in completed.stdout.splitlines()
        if "::" in line and line.strip().replace("\\", "/").startswith("tests/")
    ]
    if not nodes:
        raise ShardError("pytest --collect-only produced no test nodes")
    return nodes


def build_file_nodes(nodes: Sequence[str], test_files: Sequence[str]) -> dict[str, list[str]]:
    """Group collected node ids by test file, rejecting duplicates and gaps."""
    known = set(test_files)
    grouped: dict[str, list[str]] = {relative: [] for relative in test_files}
    seen: set[str] = set()
    for node in nodes:
        if node in seen:
            raise ShardError(f"duplicate collected test node: {node}")
        seen.add(node)
        relative = node.split("::", 1)[0].replace("\\", "/")
        if relative not in known:
            raise ShardError(f"collected test node belongs to an unknown file: {node}")
        grouped[relative].append(node)
    empty = [relative for relative in test_files if not grouped[relative]]
    if empty:
        raise ShardError(f"test files collected no tests: {', '.join(empty)}")
    return grouped


def load_weights(path: Path) -> dict[str, float]:
    """Load optional per-file duration weights (seconds) from JSON."""
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ShardError(f"Could not read shard weights {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ShardError(f"Shard weights must be a JSON object: {path}")
    weights: dict[str, float] = {}
    for key, value in payload.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ShardError(f"Invalid shard weight for {key!r}: {value!r}")
        weights[str(key).replace("\\", "/")] = float(value)
    return weights


def assign_shards(weights: Mapping[str, float], workers: int) -> list[list[str]]:
    """Greedily balance files across shards by descending weight (LPT)."""
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ShardError("workers must be an integer >= 1")
    loads = [0.0] * workers
    shards: list[list[str]] = [[] for _ in range(workers)]
    for relative, weight in sorted(weights.items(), key=lambda item: (-item[1], item[0])):
        target = min(range(workers), key=lambda index: (loads[index], index))
        shards[target].append(relative)
        loads[target] += weight
    return [sorted(shard) for shard in shards]


def build_plan(
    *,
    root: Path,
    python: str,
    workers: int,
    weights_path: Path,
) -> dict[str, Any]:
    """Collect, validate and shard the test inventory into a manifest."""
    test_files = discover_test_files(root)
    nodes = collect_inventory(root, python)
    file_nodes = build_file_nodes(nodes, test_files)
    raw_weights = load_weights(weights_path)
    weights = {
        relative: raw_weights.get(relative, max(1.0, float(len(file_nodes[relative]))))
        for relative in test_files
    }
    shards = assign_shards(weights, workers)

    flattened = [relative for shard in shards for relative in shard]
    if len(flattened) != len(set(flattened)) or set(flattened) != set(test_files):
        raise ShardError("Shard allocation must cover every test file exactly once")
    collected_total = len(nodes)
    allocated_total = sum(len(file_nodes[relative]) for relative in flattened)
    if collected_total != allocated_total:
        raise ShardError(
            f"Allocated test count {allocated_total} != collected count {collected_total}"
        )
    return {
        "root": str(root),
        "python": python,
        "workers": workers,
        "test_files": test_files,
        "collected_total": collected_total,
        "allocated_total": allocated_total,
        "weights": weights,
        "shards": [
            {
                "index": index + 1,
                "files": files,
                "node_count": sum(len(file_nodes[relative]) for relative in files),
                "weight": round(sum(weights[relative] for relative in files), 3),
            }
            for index, files in enumerate(shards)
        ],
        "file_nodes": file_nodes,
    }


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _process_table() -> dict[int, int]:
    """Return ``{pid: parent_pid}`` for all Windows processes, else {}."""
    if os.name != "nt":
        return {}
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        invalid = ctypes.c_void_p(-1).value
        if not snapshot or snapshot == invalid:
            return {}
        try:
            kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            kernel32.Process32FirstW.restype = ctypes.c_int
            kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            kernel32.Process32NextW.restype = ctypes.c_int
            entry = _ProcessEntry32W()
            entry.dwSize = ctypes.sizeof(entry)
            table: dict[int, int] = {}
            ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                table[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
            return table
        finally:
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle(snapshot)
    except AttributeError, OSError, ValueError:
        return {}


def _current_working_set_bytes(pid: int) -> int:
    """Return one process's current working set on Windows, else 0."""
    if os.name != "nt":
        return 0
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return 0
        try:
            psapi.GetProcessMemoryInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
            ]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.WorkingSetSize)
            return 0
        finally:
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle(handle)
    except AttributeError, OSError, ValueError:
        return 0


def _working_set_bytes(pid: int) -> int:
    """Return the aggregate working set of ``pid`` and its descendants.

    Windows venv interpreters are launcher stubs that spawn the real base
    interpreter as a child, so sampling only ``pid`` would miss the test
    process memory.  Non-Windows falls back to 0.
    """
    if os.name != "nt":
        return 0
    table = _process_table()
    children: dict[int, list[int]] = {}
    for child, parent in table.items():
        children.setdefault(parent, []).append(child)
    total = 0
    stack = [int(pid)]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        total += _current_working_set_bytes(current)
        stack.extend(children.get(current, []))
    return total


def _parse_junit(path: Path) -> tuple[int, list[str]]:
    """Return ``(test_count, skipped_details)`` from a pytest JUnit XML file."""
    if not path.is_file():
        return 0, []
    try:
        tree = ET.parse(path)
    except (ET.ParseError, OSError) as exc:
        raise ShardError(f"Could not parse JUnit report {path}: {exc}") from exc
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    total = sum(int(suite.attrib.get("tests", "0")) for suite in suites)
    skipped: list[str] = []
    for suite in suites:
        for case in suite.findall("testcase"):
            if case.find("skipped") is not None:
                skipped.append(f"{case.attrib.get('classname', '')}::{case.attrib.get('name', '')}")
    return total, sorted(skipped)


def _start_shard(
    *,
    index: int,
    files: Sequence[str],
    root: Path,
    python: str,
    source: str,
    work_dir: Path,
    shared_env: dict[str, str],
    run_started: float,
) -> dict[str, Any]:
    """Launch one shard subprocess without waiting for it to finish."""
    shard_dir = work_dir / f"shard-{index}"
    shard_dir.mkdir(parents=True, exist_ok=True)
    log_path = shard_dir / "pytest.log"
    junit_path = shard_dir / "junit.xml"
    if junit_path.exists():
        junit_path.unlink()
    if not files:
        log_path.write_text("(empty shard: no test files assigned)\n", encoding="utf-8")
        return {
            "index": index,
            "files": [],
            "log_path": log_path,
            "junit_path": junit_path,
            "process": None,
            "log_handle": None,
            "started": run_started,
            "start_offset_s": 0.0,
            "end_offset_s": 0.0,
            "peak": 0,
            "exit_code": 0,
        }
    temp_dir = shard_dir / "tmp"
    home_dir = shard_dir / "home"
    temp_dir.mkdir(parents=True, exist_ok=True)
    home_dir.mkdir(parents=True, exist_ok=True)
    env = dict(shared_env)
    env["TEMP"] = str(temp_dir)
    env["TMP"] = str(temp_dir)
    env["MEDIA_LIBRARY_HOME"] = str(home_dir)
    command = [
        python,
        "-m",
        "coverage",
        "run",
        "--parallel-mode",
        "--branch",
        f"--source={source}",
        "-m",
        "pytest",
        "-q",
        "-W",
        "error",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit_path}",
        *files,
    ]
    log_handle = log_path.open("wb")
    started = time.perf_counter()
    process = subprocess.Popen(
        command,
        cwd=root,
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    return {
        "index": index,
        "files": list(files),
        "log_path": log_path,
        "junit_path": junit_path,
        "process": process,
        "log_handle": log_handle,
        "started": started,
        "start_offset_s": round(started - run_started, 2),
        "end_offset_s": 0.0,
        "peak": 0,
        "exit_code": 0,
    }


def _collect_shard(state: dict[str, Any]) -> dict[str, Any]:
    """Wait for one started shard, close its log and build its result row."""
    process = state["process"]
    if process is None:
        finished = state["started"]
        exit_code = 0
    else:
        exit_code = int(process.wait())
        finished = time.perf_counter()
        if state["log_handle"] is not None:
            state["log_handle"].close()
    elapsed = max(0.0, finished - state["started"])
    tests, skipped = _parse_junit(state["junit_path"])
    return {
        "shard": state["index"],
        "files": state["files"],
        "node_count": 0,
        "exit_code": exit_code,
        "elapsed_s": round(elapsed, 2),
        "start_offset_s": state["start_offset_s"],
        "end_offset_s": round(finished - (state["started"] - state["start_offset_s"]), 2),
        "peak_working_set_mb": round(state["peak"] / (1024 * 1024), 1),
        "tests": tests,
        "skipped": skipped,
        "log": str(state["log_path"]),
        "junit": str(state["junit_path"]),
    }


def _reset_coverage_data(coverage_dir: Path) -> None:
    coverage_dir.mkdir(parents=True, exist_ok=True)
    for stale in coverage_dir.glob(".coverage*"):
        if stale.is_file():
            stale.unlink()


def _run_coverage_json(*, python: str, root: Path, env: dict[str, str], coverage_json: Path) -> int:
    coverage_json.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [python, "-m", "coverage", "json", "-o", str(coverage_json)],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        print(f"coverage json failed ({completed.returncode}): {detail}", file=sys.stderr)
    return int(completed.returncode)


def _write_summary(work_dir: Path, summary: dict[str, Any]) -> Path:
    target = work_dir / "run-summary.json"
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def run_suite(
    *,
    root: Path,
    python: str,
    workers: int,
    output_dir: Path,
    coverage_json: Path,
    weights_path: Path,
    source: str,
) -> int:
    """Plan, execute and integrate one full test run; return a process exit code."""
    work_dir = output_dir if output_dir.is_absolute() else root / output_dir
    coverage_path = coverage_json if coverage_json.is_absolute() else root / coverage_json
    work_dir.mkdir(parents=True, exist_ok=True)
    coverage_dir = work_dir / "coverage"
    _reset_coverage_data(coverage_dir)
    env = base_environment(root)
    env["COVERAGE_FILE"] = str(coverage_dir / ".coverage")

    if workers == 1:
        return _run_serial(
            root=root,
            python=python,
            work_dir=work_dir,
            coverage_dir=coverage_dir,
            coverage_path=coverage_path,
            env=env,
            source=source,
        )

    plan = build_plan(root=root, python=python, workers=workers, weights_path=weights_path)
    manifest_path = work_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "workers": workers,
                "collected_total": plan["collected_total"],
                "allocated_total": plan["allocated_total"],
                "shards": plan["shards"],
                "collected_nodes": plan["file_nodes"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    started = time.perf_counter()
    running = [
        _start_shard(
            index=int(shard["index"]),
            files=shard["files"],
            root=root,
            python=python,
            source=source,
            work_dir=work_dir,
            shared_env=env,
            run_started=started,
        )
        for shard in plan["shards"]
    ]
    while any(
        state["process"] is not None and state["process"].poll() is None for state in running
    ):
        for state in running:
            process = state["process"]
            if process is not None and process.poll() is None:
                state["peak"] = max(state["peak"], _working_set_bytes(process.pid))
        time.sleep(0.25)
    by_index = {int(shard["index"]): shard for shard in plan["shards"]}
    results: list[dict[str, Any]] = []
    for state in running:
        result = _collect_shard(state)
        shard_plan = by_index[result["shard"]]
        result["node_count"] = int(shard_plan["node_count"])
        result["weight"] = shard_plan["weight"]
        results.append(result)
    total_elapsed = time.perf_counter() - started

    exit_code = 0
    for result in results:
        print(
            f"shard {result['shard']}/{workers}: files={len(result['files'])} "
            f"nodes={result['node_count']} tests={result['tests']} "
            f"exit={result['exit_code']} elapsed={result['elapsed_s']}s "
            f"peak={result['peak_working_set_mb']}MB log={result['log']}"
        )
        if result["exit_code"] != 0 and exit_code == 0:
            exit_code = result["exit_code"]

    executed_total = sum(int(result["tests"]) for result in results)
    skipped_all = sorted(skip for result in results for skip in result["skipped"])
    if exit_code == 0 and executed_total != plan["collected_total"]:
        print(
            f"Executed test count {executed_total} != collected count {plan['collected_total']}",
            file=sys.stderr,
        )
        exit_code = 1

    combine = subprocess.run(
        [python, "-m", "coverage", "combine"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if combine.returncode != 0:
        detail = (combine.stderr or combine.stdout or "").strip()
        print(f"coverage combine failed ({combine.returncode}): {detail}", file=sys.stderr)
        if exit_code == 0:
            exit_code = 1
    json_code = _run_coverage_json(python=python, root=root, env=env, coverage_json=coverage_path)
    if json_code != 0 and exit_code == 0:
        exit_code = json_code

    summary = {
        "mode": "sharded",
        "workers": workers,
        "root": str(root),
        "source": source,
        "collected_total": plan["collected_total"],
        "allocated_total": plan["allocated_total"],
        "executed_total": executed_total,
        "skipped_total": len(skipped_all),
        "skipped": skipped_all,
        "exit_code": exit_code,
        "total_elapsed_s": round(total_elapsed, 2),
        "coverage_json": str(coverage_path),
        "manifest": str(manifest_path),
        "shards": results,
    }
    summary_path = _write_summary(work_dir, summary)
    print(
        f"collected={plan['collected_total']} allocated={plan['allocated_total']} "
        f"executed={executed_total} skipped={len(skipped_all)} elapsed={total_elapsed:.1f}s "
        f"exit={exit_code} summary={summary_path} coverage={coverage_path}"
    )
    return exit_code


def _run_serial(
    *,
    root: Path,
    python: str,
    work_dir: Path,
    coverage_dir: Path,
    coverage_path: Path,
    env: dict[str, str],
    source: str,
) -> int:
    """Run the original single-process coverage command for comparison."""
    log_path = work_dir / "serial.log"
    junit_path = work_dir / "serial-junit.xml"
    command = [
        python,
        "-m",
        "coverage",
        "run",
        "--branch",
        f"--source={source}",
        "-m",
        "pytest",
        "-q",
        "-W",
        "error",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit_path}",
    ]
    started = time.perf_counter()
    peak = 0
    with log_path.open("wb") as log_handle:
        process = subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )
        while process.poll() is None:
            peak = max(peak, _working_set_bytes(process.pid))
            time.sleep(0.5)
        exit_code = int(process.wait())
    elapsed = time.perf_counter() - started
    tests, skipped = _parse_junit(junit_path)
    json_code = _run_coverage_json(python=python, root=root, env=env, coverage_json=coverage_path)
    if json_code != 0 and exit_code == 0:
        exit_code = json_code
    summary = {
        "mode": "serial",
        "workers": 1,
        "root": str(root),
        "source": source,
        "executed_total": tests,
        "skipped_total": len(skipped),
        "skipped": skipped,
        "exit_code": exit_code,
        "total_elapsed_s": round(elapsed, 2),
        "peak_working_set_mb": round(peak / (1024 * 1024), 1),
        "coverage_json": str(coverage_path),
        "shards": [
            {
                "shard": 1,
                "files": ["<all>"],
                "exit_code": exit_code,
                "elapsed_s": round(elapsed, 2),
                "peak_working_set_mb": round(peak / (1024 * 1024), 1),
                "tests": tests,
                "skipped": skipped,
                "log": str(log_path),
                "junit": str(junit_path),
            }
        ],
    }
    summary_path = _write_summary(work_dir, summary)
    print(
        f"serial: executed={tests} skipped={len(skipped)} elapsed={elapsed:.1f}s "
        f"peak={round(peak / (1024 * 1024), 1)}MB exit={exit_code} "
        f"summary={summary_path} coverage={coverage_path}"
    )
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run pytest in balanced file shards; each shard has its own TEMP/TMP and "
            "MEDIA_LIBRARY_HOME, and coverage data files are combined afterwards."
        )
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="number of shard subprocesses (1 keeps the original serial command; default: 4)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(DEFAULT_OUTPUT_DIR),
        help=f"per-shard logs, manifest and coverage data (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--coverage-json",
        type=Path,
        default=Path("coverage.json"),
        help="merged coverage JSON output path (default: coverage.json)",
    )
    parser.add_argument(
        "--weights",
        type=Path,
        default=Path(DEFAULT_WEIGHTS),
        help=f"optional per-file duration weights JSON (default: {DEFAULT_WEIGHTS})",
    )
    parser.add_argument(
        "--source",
        default=DEFAULT_SOURCE,
        help=f"coverage source path (default: {DEFAULT_SOURCE})",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=PROJECT_ROOT,
        help="repository root (default: the checkout containing this script)",
    )
    parser.add_argument(
        "--print-plan",
        action="store_true",
        help="only collect and print the shard allocation, then exit",
    )
    args = parser.parse_args(argv)
    if args.workers < 1:
        print("--workers must be >= 1", file=sys.stderr)
        return 2
    root = args.root.resolve()
    weights_path = args.weights if args.weights.is_absolute() else root / args.weights
    python = sys.executable
    try:
        if args.print_plan:
            plan = build_plan(
                root=root, python=python, workers=args.workers, weights_path=weights_path
            )
            print(json.dumps({"shards": plan["shards"], "collected": plan["collected_total"]}))
            return 0
        return run_suite(
            root=root,
            python=python,
            workers=args.workers,
            output_dir=args.output_dir,
            coverage_json=args.coverage_json,
            weights_path=weights_path,
            source=args.source,
        )
    except ShardError as exc:
        print(f"run_test_shards: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
