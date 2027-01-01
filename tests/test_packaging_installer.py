from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _attr(obj: object, name: str) -> Any:
    return getattr(obj, name)


def test_installer_defaults_to_first_non_system_fixed_drive() -> None:
    raw = (PROJECT_ROOT / "packaging" / "MediaLibrary.iss").read_bytes()
    # Windows PowerShell 5.1 and ISCC need the BOM to read the Chinese messages.
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")

    assert "DefaultDirName={code:GetDefaultInstallDir}" in text
    assert "UsePreviousAppDir=yes" in text
    assert "function GetDriveTypeW(RootPathName: String): UINT;" in text
    assert "GetDriveTypeW(DriveRoot) = DRIVE_FIXED" in text
    assert 'Name: "{app}\\混合合集"; Flags: uninsneveruninstall' in text
    assert 'Name: "{app}\\待整理"; Flags: uninsneveruninstall' in text
    assert "DriveLetter <> SystemDrive" in text
    # Single-drive machines keep the previous per-user fallback.
    assert "Result := ExpandConstant('{localappdata}\\Programs\\MediaLibrary');" in text
    # The catgirl icon is embedded in the installer and shortcuts are on by default.
    assert (
        "SetupIconFile=..\\src\\media_library\\assets\\branding\\catgirl_icon_rounded_dark.ico"
        in text
    )
    desktop_task = next(line for line in text.splitlines() if 'Name: "desktopicon"' in line)
    assert "unchecked" not in desktop_task
    assert "Tasks: desktopicon" in text
    # Shortcuts point at an explicitly installed copy of the catgirl ICO.
    # Relying on the default ",0" icon location let Explorer keep showing a
    # stale cached icon after upgrades.
    assert (
        'Source: "..\\src\\media_library\\assets\\branding\\catgirl_icon_rounded_dark.ico"; '
        'DestDir: "{app}"; DestName: "MediaLibrary.ico"' in text
    )
    shortcut_lines = [line for line in text.splitlines() if line.startswith("Name: ")]
    icon_lines = [line for line in shortcut_lines if "MediaLibrary.exe" in line]
    assert len(icon_lines) == 2
    assert all(
        'IconFilename: "{app}\\MediaLibrary.ico"; IconIndex: 0' in line for line in icon_lines
    )


def test_build_spec_ships_and_embeds_catgirl_icon() -> None:
    spec = (PROJECT_ROOT / "packaging" / "media_library.spec").read_text(encoding="utf-8")
    assert 'branding_dir = src_dir / "media_library" / "assets" / "branding"' in spec
    assert 'catgirl_icon_rounded_dark.ico"), "media_library/assets/branding"' in spec
    assert 'catgirl_icon_transparent.png"), "media_library/assets/branding"' in spec
    assert "icon=str(branding_icon)" in spec
    assert "media_library.worker_lanes" in spec
    assert "media_library.worker_pdf" in spec
    assert (PROJECT_ROOT / "scripts" / "verify_frozen_worker.py").is_file()
    branding = PROJECT_ROOT / "src" / "media_library" / "assets" / "branding"
    assert (branding / "catgirl_icon_rounded_dark.ico").stat().st_size > 50_000
    assert (branding / "catgirl_icon_transparent.png").stat().st_size > 500_000


def test_release_script_defaults_to_local_build_and_requires_publish_flag() -> None:
    script = (PROJECT_ROOT / "scripts" / "release.ps1").read_text(encoding="utf-8")
    assert "if (-not $Publish)" in script
    assert "-Publish requires a full clean run" in script
    assert "if ($Publish -and ($AllowDirty -or $SkipTests -or $SkipBuild))" in script
    assert "SHA256SUMS.txt" in script
    assert "publish_frozen_release.ps1" in script
    assert "contain pinned artifact hashes" in script
    assert "run_test_shards.py --workers 4" in script
    # Keep the script runnable with the stock Windows PowerShell 5.1.
    assert "-SkipHttpErrorCheck" not in script
    frozen = (PROJECT_ROOT / "scripts" / "publish_frozen_release.ps1").read_text(encoding="utf-8")
    assert "[switch]$Publish" in frozen
    assert "Get-FileHash" in frozen
    assert "SHA256SUMS.txt" in frozen
    assert "releases/tags/$tag" in frozen
    assert "release is missing asset" in frozen
    assert "ci_run=" in frozen
    assert "Invoke-WebRequest -UseBasicParsing -Method Post" in frozen
    assert "git push" not in frozen
    bootstrap = (PROJECT_ROOT / "scripts" / "bootstrap_release_env.ps1").read_text(encoding="utf-8")
    assert (
        "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe"
        in bootstrap
    )
    assert "if ($actualHash -ne $ExpectedSha256.ToLowerInvariant())" in bootstrap
    assert "Get-FileHash" in bootstrap
    assert "Include_launcher=0" in bootstrap
    assert "-e '.[dev,build]'" in bootstrap


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell parser check")
def test_release_script_parses_under_windows_powershell() -> None:
    for relative in (
        "scripts/release.ps1",
        "scripts/publish_frozen_release.ps1",
        "scripts/bootstrap_release_env.ps1",
        "scripts/SafeRemoval.ps1",
        "packaging/build.ps1",
        "packaging/verify_install.ps1",
    ):
        path = PROJECT_ROOT / relative
        command = (
            "$t=$null;$e=$null;"
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{path}',[ref]$t,[ref]$e);"
            "if($e -and $e.Count){ $e | ForEach-Object { $_.Message }; exit 1 }"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert result.returncode == 0, relative + ": " + result.stdout + result.stderr


def test_maintenance_scripts_use_one_guarded_recursive_removal_path() -> None:
    for relative in (
        "packaging/build.ps1",
        "packaging/verify_install.ps1",
        "scripts/bootstrap_release_env.ps1",
    ):
        script = (PROJECT_ROOT / relative).read_text(encoding="utf-8")
        assert "scripts\\SafeRemoval.ps1" in script
        assert "Remove-SafeTree" in script
        assert re.search(r"Remove-Item[^\r\n]*-Recurse", script) is None

    guard = (PROJECT_ROOT / "scripts" / "SafeRemoval.ps1").read_text(encoding="utf-8")
    assert guard.count("Remove-Item -LiteralPath $safeTarget -Recurse -Force") == 1
    bridge = (PROJECT_ROOT / "scripts" / "safe_removal.py").read_text(encoding="utf-8")
    assert "SafeRemoval.ps1" in bridge
    assert "Remove-SafeTree" in bridge
    offenders: list[str] = []
    for path in (PROJECT_ROOT / "scripts").glob("*.py"):
        if path.name == "safe_removal.py":
            continue
        source = path.read_text(encoding="utf-8")
        if "shutil.rmtree" in source or "TemporaryDirectory" in source:
            offenders.append(path.name)
        if "mkdtemp" in source and ("remove_safe_tree" not in source or "dir=" not in source):
            offenders.append(path.name)
    assert offenders == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell guard check")
def test_safe_removal_guard_refuses_outside_and_protected_targets(tmp_path: Path) -> None:
    managed = tmp_path / "managed"
    victim = managed / "victim" / "nested"
    victim.mkdir(parents=True)
    (victim / "data.txt").write_text("disposable\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("must survive\n", encoding="utf-8")
    command = r"""
$ErrorActionPreference = 'Stop'
. $env:ML_SAFE_HELPER
Remove-SafeTree -Path $env:ML_SAFE_TARGET -AllowedRoot $env:ML_SAFE_ROOT -WhatIf
if (-not (Test-Path -LiteralPath (Join-Path $env:ML_SAFE_TARGET 'nested\data.txt'))) {
    throw 'WhatIf removed the target'
}
Remove-SafeTree -Path $env:ML_SAFE_TARGET -AllowedRoot $env:ML_SAFE_ROOT
if (Test-Path -LiteralPath $env:ML_SAFE_TARGET) { throw 'safe target survived' }
try {
    Remove-SafeTree -Path $env:ML_SAFE_OUTSIDE -AllowedRoot $env:ML_SAFE_ROOT
    throw 'outside target was accepted'
} catch {
    if ($_.Exception.Message -notlike 'Refusing to delete outside*') { throw }
}
if (-not (Test-Path -LiteralPath $env:ML_SAFE_SENTINEL)) { throw 'outside sentinel was removed' }
$protected = [Environment]::GetFolderPath('UserProfile')
try {
    Remove-SafeTree -Path (Join-Path $protected 'not-created-by-this-test') -AllowedRoot $protected
    throw 'protected root was accepted'
} catch {
    if ($_.Exception.Message -notlike 'Refusing to use a protected user/system location*') { throw }
}
Write-Output 'SAFE_REMOVAL_GUARD_OK'
"""
    env = os.environ.copy()
    env.update(
        {
            "ML_SAFE_HELPER": str(PROJECT_ROOT / "scripts" / "SafeRemoval.ps1"),
            "ML_SAFE_TARGET": str(victim.parent),
            "ML_SAFE_ROOT": str(managed),
            "ML_SAFE_OUTSIDE": str(outside),
            "ML_SAFE_SENTINEL": str(sentinel),
        }
    )
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SAFE_REMOVAL_GUARD_OK" in result.stdout
    assert not (managed / "victim").exists()
    assert sentinel.read_text(encoding="utf-8") == "must survive\n"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell bridge check")
def test_python_safe_removal_bridge_uses_the_same_guard(tmp_path: Path, monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location(
        "safe_removal_bridge", PROJECT_ROOT / "scripts" / "safe_removal.py"
    )
    assert spec is not None and spec.loader is not None
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)

    managed = tmp_path / "managed"
    victim = managed / "victim"
    victim.mkdir(parents=True)
    (victim / "data.txt").write_text("disposable\n", encoding="utf-8")
    bridge.remove_safe_tree(victim, managed)
    assert not victim.exists()

    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel.txt"
    sentinel.write_text("must survive\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Safe removal rejected or failed"):
        bridge.remove_safe_tree(outside, managed)
    assert sentinel.read_text(encoding="utf-8") == "must survive\n"
    with pytest.raises(ValueError, match="--work-dir"):
        bridge.require_managed_descendant(PROJECT_ROOT, PROJECT_ROOT / ".local", "--work-dir")

    monkeypatch.setattr(bridge, "LOCAL_ROOT", tmp_path)
    parent = tmp_path / "temp-holder"
    created: Path | None = None
    with bridge.temporary_managed_dir(parent, "run-") as run_dir:
        created = run_dir
        assert run_dir.is_dir()
        assert run_dir.parent == parent.resolve()
        (run_dir / "data.txt").write_text("disposable\n", encoding="utf-8")
    assert created is not None and not created.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path guard check")
def test_verify_frozen_worker_work_dir_must_be_fresh_and_dedicated(
    tmp_path: Path, monkeypatch
) -> None:
    spec = importlib.util.spec_from_file_location(
        "verify_frozen_worker_for_test",
        PROJECT_ROOT / "scripts" / "verify_frozen_worker.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    work_root = tmp_path / "worker-verify"
    monkeypatch.setattr(module, "WORK_ROOT", work_root)
    prepare_work_dir = _attr(module, "_prepare_work_dir")

    with pytest.raises(ValueError):
        prepare_work_dir(str(PROJECT_ROOT / ".local" / "v1.17.3"))

    existing = work_root / "existing"
    existing.mkdir(parents=True)
    sentinel = existing / "keep.txt"
    sentinel.write_text("keep\n", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        prepare_work_dir(str(existing))
    assert sentinel.read_text(encoding="utf-8") == "keep\n"

    fresh = work_root / "fresh"
    prepared, owned = prepare_work_dir(str(fresh))
    assert prepared == fresh.resolve()
    assert owned is True
    assert prepared.is_dir()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell guard check")
def test_verify_install_rejects_non_dedicated_test_root() -> None:
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(PROJECT_ROOT / "packaging" / "verify_install.ps1"),
            "-InstallerPath",
            str(PROJECT_ROOT / "README.md"),
            "-TestRoot",
            str(PROJECT_ROOT / ".local" / "evidence-not-a-test-root"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode != 0
    assert "install-verify" in (result.stdout + result.stderr)
    assert not (PROJECT_ROOT / ".local" / "evidence-not-a-test-root").exists()


def test_frozen_publish_script_requires_the_actual_ci_job_names() -> None:
    script = (PROJECT_ROOT / "scripts" / "publish_frozen_release.ps1").read_text(encoding="utf-8")
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    match = re.search(r"\$requiredJobs\s*=\s*@\((.*?)\n\)", script, re.DOTALL)
    assert match is not None
    required = set(re.findall(r"'([^']+)'", match.group(1)))
    ci_job_names = set(re.findall(r"(?m)^ {4}name: (.+?)\s*$", workflow))
    assert required == ci_job_names
    assert "Count -ge 4" not in script
    assert "$jobNames -notcontains $_" in script
