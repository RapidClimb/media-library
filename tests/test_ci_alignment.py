"""Stage 7 P2-1: CI, packaging smoke and coverage trend guards."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = PROJECT_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"script_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dev_dependencies_pin_the_documented_checks() -> None:
    payload = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev = payload["project"]["optional-dependencies"]["dev"]
    assert payload["project"]["requires-python"] == ">=3.14"
    assert payload["tool"]["ruff"]["target-version"] == "py314"
    assert payload["tool"]["mypy"]["python_version"] == "3.14"
    assert any(entry.startswith("mypy==") for entry in dev)
    assert any(entry.startswith("coverage==") for entry in dev)
    assert "pytest==9.2.0" in dev
    assert "ruff==0.17.8" in dev


def test_ci_fonts_are_pinned_to_commit_and_verified_by_sha256() -> None:
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "raw.githubusercontent.com/google/fonts/main/" not in workflow
    step_name = "- name: Install open-source CJK fonts for layout audits"
    start = workflow.index(step_name)
    end = workflow.index("- name:", start + len(step_name))
    block = workflow[start:end]
    assert "2894aab31764f10f29c421bdfd2340d3b382d384" in block
    assert "NotoSansSC%5Bwght%5D.ttf" in block
    assert "NotoSansJP%5Bwght%5D.ttf" in block
    assert "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da" in block
    assert "c2f3b4d463500a2ddcd3849cded1fceeb9fd6d1c32e6cbecd568453ba50fc68f" in block
    assert "Get-FileHash" in block and "SHA256" in block


def test_ci_python_314_typecheck_coverage_and_frozen_smoke_are_aligned() -> None:
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "name: Test (Windows, Python 3.14)" in workflow
    assert 'python-version: "3.14"' in workflow
    assert "3.12" not in workflow
    assert "3.13" not in workflow
    assert "matrix.python-version" not in workflow
    assert "mypy --ignore-missing-imports src\\media_library" in workflow
    assert "scripts/check_release.py" in workflow
    assert "scripts/check_repo_hygiene.py" in workflow
    assert "- name: Repository hygiene" in workflow
    assert "scripts/repo_metrics.py --check" in workflow
    assert "- name: Repository metrics" in workflow
    assert "scripts/run_test_shards.py" in workflow
    assert "scripts/coverage_trend.py coverage.json" in workflow
    assert "package-windows" in workflow
    assert "scripts/fetch_ci_libmpv.py" in workflow
    assert "packaging\\build.ps1" in workflow
    assert "frozen self-check" in workflow.lower()
    assert "self-check.json" in workflow
    worker_step = workflow.index("- name: Frozen media worker IPC smoke")
    assert worker_step > workflow.index("- name: Frozen --self-check smoke")
    worker_block = workflow[worker_step:]
    assert "scripts/verify_frozen_worker.py" in worker_block
    assert "--exe .local\\ci-dist\\MediaLibrary\\MediaLibrary.exe" in worker_block
    assert "--work-dir .local\\worker-verify\\ci" in worker_block
    assert "if ($LASTEXITCODE -ne 0)" in worker_block
    coverage_start = workflow.index("- name: Run tests with coverage")
    coverage_end = workflow.index("- name: Upload coverage data", coverage_start)
    coverage_block = workflow[coverage_start:coverage_end]
    assert (
        "python scripts/run_test_shards.py --workers 4 --coverage-json coverage.json"
        in coverage_block
    )
    assert "- name: Export coverage and check trend" in coverage_block
    # pytest is now its own step, so its non-zero exit cannot be overwritten by a
    # successful coverage export. Sharded tests already write coverage.json, so
    # the trend step verifies that artifact directly and never re-exports it.
    trend_start = coverage_block.index("- name: Export coverage and check trend")
    run_block = coverage_block[:trend_start]
    assert "Get-ChildItem -LiteralPath .local\\test-shards" in run_block
    assert "Get-Content -LiteralPath $_.FullName -Tail 120" in run_block
    trend_block = coverage_block[trend_start:]
    assert "python -m coverage json" not in trend_block
    assert "Test-Path -LiteralPath coverage.json" in trend_block
    assert (
        "python scripts/coverage_trend.py coverage.json --baseline docs/coverage_baseline.json "
        '--require-all-services --summary "$env:GITHUB_STEP_SUMMARY"' in trend_block
    )
    assert trend_block.count("if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }") == 1
    assert (PROJECT_ROOT / ".github" / "dependabot.yml").is_file()
    audit_workflow = (PROJECT_ROOT / ".github" / "workflows" / "security-audit.yml").read_text(
        encoding="utf-8"
    )
    assert "pip-audit==" in audit_workflow
    assert "GHSA-rr9w-vmjp-9cg9" in audit_workflow
    assert "workflow_dispatch:" in audit_workflow


def test_powershell_automation_is_powershell_7_only() -> None:
    for workflow_file in sorted((PROJECT_ROOT / ".github" / "workflows").glob("*.yml")):
        workflow = workflow_file.read_text(encoding="utf-8").lower()
        assert "shell: powershell" not in workflow, workflow_file.name
        assert "powershell.exe" not in workflow, workflow_file.name
    scripts = sorted(
        [*(PROJECT_ROOT / "scripts").glob("*.ps1"), *(PROJECT_ROOT / "packaging").glob("*.ps1")]
    )
    assert scripts
    for script_path in scripts:
        script = script_path.read_text(encoding="utf-8-sig")
        assert "#requires -Version 7.0" in script, script_path.relative_to(PROJECT_ROOT)
    bridge = (PROJECT_ROOT / "scripts" / "safe_removal.py").read_text(encoding="utf-8")
    assert '"pwsh"' in bridge
    assert "powershell.exe" not in bridge.lower()


def test_repository_hygiene_scanner_contract(tmp_path: Path) -> None:
    module = _load_script("check_repo_hygiene")
    assert any(
        "forbidden directory" in item for item in module.path_issues("src/__pycache__/x.pyc")
    )
    assert any("forbidden directory" in item for item in module.path_issues(".local/evidence.txt"))
    assert any("generated filename" in item for item in module.path_issues(".coverage"))
    assert module.path_issues("src/media_library/app.py") == []

    good = tmp_path / "good.md"
    good.write_bytes(b"# Good\n")
    assert module.content_issues(tmp_path, "good.md") == []
    crlf = tmp_path / "crlf.md"
    crlf.write_bytes(b"# Windows line ending\r\n")
    assert any("non-LF" in item for item in module.content_issues(tmp_path, "crlf.md"))
    no_final_newline = tmp_path / "nofinal.md"
    no_final_newline.write_bytes(b"# No final newline")
    assert any("final newline" in item for item in module.content_issues(tmp_path, "nofinal.md"))
    empty = tmp_path / "empty.txt"
    empty.write_bytes(b"")
    assert any(
        "empty tracked file" in item for item in module.content_issues(tmp_path, "empty.txt")
    )
    bom_markdown = tmp_path / "bom.md"
    bom_markdown.write_bytes(b"\xef\xbb\xbf# BOM\n")
    assert any("BOM" in item for item in module.content_issues(tmp_path, "bom.md"))
    ps1 = tmp_path / "sample.ps1"
    ps1.write_bytes("Write-Host '中文'\n".encode())
    assert module.content_issues(tmp_path, "sample.ps1") == []
    ps1.write_bytes(b"\xef\xbb\xbf" + "Write-Host '中文'\n".encode())
    assert module.content_issues(tmp_path, "sample.ps1") == []
    iss = tmp_path / "sample.iss"
    iss.write_bytes("AppName=中文\n".encode())
    assert any("UTF-8 BOM" in item for item in module.content_issues(tmp_path, "sample.iss"))
    iss.write_bytes(b"\xef\xbb\xbf" + "AppName=中文\n".encode())
    assert module.content_issues(tmp_path, "sample.iss") == []

    attributes = (PROJECT_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in attributes
    assert module.repository_issues(PROJECT_ROOT) == []


def test_build_script_accepts_explicit_python_for_clean_runners() -> None:
    script = (PROJECT_ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8")
    assert "[string]$Python = ''" in script
    assert "MEDIA_LIBRARY_PYTHON" in script


def _coverage_payload(percent: float) -> dict:
    return {
        "files": {
            "src\\media_library\\library\\service.py": {"summary": {"percent_covered": percent}},
            "src\\media_library\\backup.py": {"summary": {"percent_covered": 80.0}},
        }
    }


def test_coverage_trend_reports_current_baseline_and_regressions(tmp_path: Path) -> None:
    module = _load_script("coverage_trend")
    current_path = tmp_path / "coverage.json"
    current_path.write_text(json.dumps(_coverage_payload(85.0)), encoding="utf-8")
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(
        json.dumps({"services": {"library.service": 84.0, "backup": 80.0}}),
        encoding="utf-8",
    )
    current = module.load_coverage(current_path)
    assert current == {"library.service": 85.0, "backup": 80.0}
    baseline = module.load_baseline(baseline_path)
    assert module.regressions(current, baseline, 1.0) == []
    table = module.format_table(current, baseline)
    assert "library.service" in table and "+1.00" in table
    dropped = module.regressions({"library.service": 80.0, "backup": 80.0}, baseline, 1.0)
    assert dropped == [("library.service", 80.0, 84.0, -4.0)]

    summary = tmp_path / "summary.md"
    exit_code = module.main(
        [
            str(current_path),
            "--baseline",
            str(baseline_path),
            "--summary",
            str(summary),
        ]
    )
    assert exit_code == 0
    assert "关键服务覆盖率" in summary.read_text(encoding="utf-8")

    regressed_path = tmp_path / "regressed.json"
    regressed_path.write_text(json.dumps(_coverage_payload(70.0)), encoding="utf-8")
    assert module.main([str(regressed_path), "--baseline", str(baseline_path)]) == 1

    new_baseline = tmp_path / "new_baseline.json"
    assert (
        module.main([str(current_path), "--baseline", str(new_baseline), "--update-baseline"]) == 0
    )
    assert module.load_baseline(new_baseline) == {"library.service": 85.0, "backup": 80.0}


def test_coverage_trend_require_all_services_rejects_empty_or_partial_json(
    tmp_path: Path, capsys
) -> None:
    module = _load_script("coverage_trend")
    services = [service for service, _ in module.KEY_SERVICES]
    full_payload = {
        "files": {
            f"src/media_library/{suffix}": {"summary": {"percent_covered": 90.0}}
            for _, suffix in module.KEY_SERVICES
        }
    }
    full_path = tmp_path / "full.json"
    full_path.write_text(json.dumps(full_payload), encoding="utf-8")
    missing_baseline = tmp_path / "missing-baseline.json"
    assert (
        module.main(
            [
                str(full_path),
                "--baseline",
                str(missing_baseline),
                "--require-all-services",
            ]
        )
        == 0
    )

    partial = json.loads(json.dumps(full_payload))
    removed = next(iter(partial["files"]))
    partial["files"].pop(removed)
    partial_path = tmp_path / "partial.json"
    partial_path.write_text(json.dumps(partial), encoding="utf-8")
    assert (
        module.main(
            [
                str(partial_path),
                "--baseline",
                str(missing_baseline),
                "--require-all-services",
            ]
        )
        == 2
    )
    err = capsys.readouterr().err
    assert "missing required services" in err
    assert any(service in err for service in services)

    empty_path = tmp_path / "empty.json"
    empty_path.write_text(json.dumps({"files": {}}), encoding="utf-8")
    assert (
        module.main(
            [
                str(empty_path),
                "--baseline",
                str(missing_baseline),
                "--require-all-services",
            ]
        )
        == 2
    )
    assert "missing required services" in capsys.readouterr().err


def test_fetch_ci_libmpv_picks_the_x64_lgpl_asset() -> None:
    module = _load_script("fetch_ci_libmpv")
    release = {
        "assets": [
            {"name": "libmpv-v0.42.0-dev-aaaa-x86_64-w64-mingw32-gpl.zip"},
            {"name": "libmpv-v0.42.0-dev-aaaa-aarch64-w64-mingw32-lgpl.zip"},
            {"name": "libmpv-v0.42.0-dev-aaaa-x86_64-w64-mingw32-lgpl.zip"},
        ]
    }
    assert (
        module.pick_asset(release)["name"] == "libmpv-v0.42.0-dev-aaaa-x86_64-w64-mingw32-lgpl.zip"
    )


def test_coverage_script_runs_as_a_command(tmp_path: Path) -> None:
    coverage_path = tmp_path / "coverage.json"
    coverage_path.write_text(json.dumps(_coverage_payload(90.0)), encoding="utf-8")
    # Use an isolated baseline path: the committed docs/coverage_baseline.json
    # must not decide whether this regression test passes.
    baseline_path = tmp_path / "missing-baseline.json"
    result = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "coverage_trend.py"),
            str(coverage_path),
            "--baseline",
            str(baseline_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0
    assert "library.service" in result.stdout


def test_repo_metrics_generates_status_block_and_rejects_drift(tmp_path: Path) -> None:
    module = _load_script("repo_metrics")
    root = tmp_path / "repo"
    (root / "src" / "media_library" / "ui").mkdir(parents=True)
    (root / "src" / "media_library" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "media_library" / "ui" / "a.py").write_text("", encoding="utf-8")
    (root / "src" / "media_library" / "ui" / "b.py").write_text("", encoding="utf-8")
    (root / "src" / "media_library" / "ignored.txt").write_text("", encoding="utf-8")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_a.py").write_text("", encoding="utf-8")
    (tests / "test_b.py").write_text("", encoding="utf-8")
    (tests / "helper.py").write_text("", encoding="utf-8")
    status = root / "docs" / "STATUS.md"
    status.parent.mkdir()
    status.write_text(
        "# Status\n\n<!-- repo-metrics:start -->\n- stale\n<!-- repo-metrics:end -->\n\nTail\n",
        encoding="utf-8",
    )

    assert module.main(["--root", str(root), "--check"]) == 1
    assert module.main(["--root", str(root), "--write"]) == 0
    assert module.main(["--root", str(root), "--check"]) == 0
    assert module.main(["--root", str(root), "--write"]) == 0

    written = status.read_text(encoding="utf-8")
    assert "- 源码 Python 文件：**3**（其中 `ui/`：**2**）" in written
    assert "- `tests/test_*.py` 测试文件：**2**" in written
    assert written.endswith("\n\nTail\n")
    assert "stale" not in written
    assert b"\r\n" not in status.read_bytes()


def test_repo_metrics_block_in_current_status_is_current() -> None:
    module = _load_script("repo_metrics")
    assert module.main(["--root", str(PROJECT_ROOT), "--check"]) == 0
