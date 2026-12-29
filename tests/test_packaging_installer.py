from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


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
