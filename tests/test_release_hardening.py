from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from media_library.app import bootstrap, release_instance_lock
from media_library.paths import ENV_HOME
from media_library.selfcheck import run_self_check

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (PROJECT_ROOT / relative).read_text(encoding="utf-8")


def test_gui_import_does_not_load_ui_or_qt_widgets() -> None:
    script = (
        "import sys\n"
        "import media_library.gui\n"
        "ui = [name for name in sys.modules if name.startswith('media_library.ui')]\n"
        "print(len(ui))\n"
        "print('PySide6.QtWidgets' in sys.modules)\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(PROJECT_ROOT / "src"), env.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["QT_QPA_PLATFORM"] = "offscreen"
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stdout.splitlines() == ["0", "False"]


def test_selfcheck_shares_gui_single_instance_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "self-check-home"
    monkeypatch.setenv(ENV_HOME, str(home))
    bootstrap(home, console_log=False, single_instance=True)
    try:
        assert run_self_check() == 1
    finally:
        release_instance_lock()

    report = json.loads((home / "data" / "self-check.json").read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert "already running" in report["error"].lower()


def test_selfcheck_writes_report_when_app_import_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "self-check-home"
    monkeypatch.setenv(ENV_HOME, str(home))
    monkeypatch.setitem(sys.modules, "media_library.app", None)

    assert run_self_check() == 1

    report = json.loads((home / "data" / "self-check.json").read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert "ModuleNotFoundError" in report["error"]


def test_build_marker_records_source_provenance() -> None:
    script = _read("packaging/build.ps1")
    assert "source_commit=$sourceCommit" in script
    assert "source_dirty=$sourceDirty" in script
    assert "rev-parse HEAD" in script
    assert "status --porcelain" in script
    assert "--untracked-files=all" in script
    assert "build-manifest.json" in script


def test_publish_preflight_checks_build_provenance() -> None:
    script = _read("scripts/publish_frozen_release.ps1")
    assert "build_provenance.ps1" in script
    assert "Assert-BuildProvenance" in script
    assert ".media-library-install" in script
    assert "System.IO.Compression.FileSystem" in script
    assert "Assert-BuildManifestBinding" in script


def test_build_requires_inno_setup_7() -> None:
    script = _read("packaging/build.ps1")
    assert "Inno Setup 7 is required" in script


def test_release_script_accepts_explicit_python_and_forwards_it() -> None:
    script = _read("scripts/release.ps1")
    assert "[string]$Python" in script
    assert "MEDIA_LIBRARY_PYTHON" in script
    assert "build.ps1') -Python $python" in script


def test_build_backend_is_exactly_pinned() -> None:
    pyproject = _read("pyproject.toml")
    assert re.search(r'requires = \["setuptools==\d+\.\d+\.\d+"\]', pyproject)


def test_verify_install_isolates_home_and_quotes_setup_paths() -> None:
    script = _read("packaging/verify_install.ps1")
    assert "MEDIA_LIBRARY_HOME" in script
    assert "Self-check report home mismatch" in script
    assert "/DIR=$Destination" not in script
    assert "/LOG=$Destination\\$LogName" not in script
    assert r'''"/DIR=`"$Destination`""''' in script
    assert r'''"/LOG=`"$Destination\$LogName`""''' in script


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell helper")
def test_build_provenance_helper_accepts_docs_only_followups(tmp_path: Path) -> None:
    helper = PROJECT_ROOT / "scripts" / "build_provenance.ps1"
    assert helper.is_file()
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "packaging").mkdir(parents=True)
    (repo / "docs" / "reference").mkdir(parents=True)
    (repo / "docs" / "releases").mkdir(parents=True)
    files = (
        "src/a.txt",
        "LICENSE",
        "docs/reference/THIRD_PARTY.md",
        "packaging/build.ps1",
        "packaging/entry.py",
        "packaging/media_library.spec",
        "packaging/README-PORTABLE.txt",
        "packaging/MediaLibrary.iss",
        "pyproject.toml",
    )
    for relative in files:
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("baseline\n", encoding="utf-8")

    def git(*args: str) -> str:
        completed = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        return completed.stdout.strip()

    git("init", "-q")
    git("config", "user.email", "review@example.invalid")
    git("config", "user.name", "Review Test")
    git("add", ".")
    git("commit", "-q", "-m", "source baseline")
    source_commit = git("rev-parse", "HEAD")
    (repo / "docs" / "releases" / "v1.17.3.md").write_text("notes\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "docs only follow-up")
    docs_commit = git("rev-parse", "HEAD")
    (repo / "src" / "a.txt").write_text("changed source\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "source change")
    changed_commit = git("rev-parse", "HEAD")

    marker = tmp_path / "marker.txt"

    def set_marker(commit: str, *, dirty: bool = False) -> None:
        marker.write_text(
            f"version=1.17.3\nsource_commit={commit}\nsource_dirty="
            f"{'true' if dirty else 'false'}\n",
            encoding="utf-8",
        )

    def run(head: str) -> subprocess.CompletedProcess[str]:
        command = (
            "$ErrorActionPreference='Stop'; . $env:ML_HELPER; "
            "try { Assert-BuildProvenance -ProjectRoot $env:ML_REPO "
            "-MarkerPath $env:ML_MARKER -Version '1.17.3' -Head $env:ML_HEAD | Out-Null; "
            "Write-Output 'OK' } catch { "
            "Write-Output ('REJECTED: ' + $_.Exception.Message); exit 9 }"
        )
        env = os.environ.copy()
        env.update(
            {
                "ML_HELPER": str(helper),
                "ML_REPO": str(repo),
                "ML_MARKER": str(marker),
                "ML_HEAD": head,
            }
        )
        return subprocess.run(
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
            timeout=60,
            check=False,
        )

    set_marker(source_commit)
    accepted = run(docs_commit)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert "OK" in accepted.stdout

    set_marker(source_commit)
    rejected = run(changed_commit)
    assert rejected.returncode == 9, rejected.stdout + rejected.stderr
    assert "REJECTED" in rejected.stdout

    set_marker(docs_commit, dirty=True)
    dirty = run(docs_commit)
    assert dirty.returncode == 9, dirty.stdout + dirty.stderr
    assert "dirty" in dirty.stdout.lower()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell helper")
def test_build_manifest_binds_installer_and_portable_hashes(tmp_path: Path) -> None:
    helper = PROJECT_ROOT / "scripts" / "build_provenance.ps1"
    assert helper.is_file()
    dist = tmp_path / "dist"
    (dist / "installer").mkdir(parents=True)
    installer = dist / "installer" / "MediaLibrary-Setup-1.17.3.exe"
    portable = dist / "MediaLibrary-1.17.3-portable.zip"
    installer.write_bytes(b"installer-bytes")
    portable.write_bytes(b"portable-bytes")
    commit = "a" * 40
    manifest = {
        "schema": 1,
        "version": "1.17.3",
        "source_commit": commit,
        "source_dirty": False,
        "installer": {
            "size": installer.stat().st_size,
            "sha256": hashlib.sha256(installer.read_bytes()).hexdigest(),
        },
        "portable": {
            "size": portable.stat().st_size,
            "sha256": hashlib.sha256(portable.read_bytes()).hexdigest(),
        },
    }
    (dist / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def run() -> subprocess.CompletedProcess[str]:
        command = (
            "$ErrorActionPreference='Stop'; . $env:ML_HELPER; "
            "$record=@{ version='1.17.3'; source_commit=$env:ML_COMMIT; "
            "source_dirty='false' }; "
            "try { Assert-BuildManifestBinding -DistDir $env:ML_DIST "
            "-Provenance $record -Version '1.17.3' | Out-Null; "
            "Write-Output 'OK' } catch { "
            "Write-Output ('REJECTED: ' + $_.Exception.Message); exit 9 }"
        )
        env = os.environ.copy()
        env.update(
            {
                "ML_HELPER": str(helper),
                "ML_DIST": str(dist),
                "ML_COMMIT": commit,
            }
        )
        return subprocess.run(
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
            timeout=60,
            check=False,
        )

    accepted = run()
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert "OK" in accepted.stdout

    installer.write_bytes(b"installer-bytes-CHANGED")
    rejected = run()
    assert rejected.returncode == 9, rejected.stdout + rejected.stderr
    assert "REJECTED" in rejected.stdout
