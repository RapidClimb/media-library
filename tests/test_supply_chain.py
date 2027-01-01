"""Supply-chain guards for CI libmpv fetching, audit workflow and build pins."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import tomllib
import zipfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = PROJECT_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"script_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _archive_bytes(files: dict[str, bytes] | None = None) -> bytes:
    contents = files or {
        "libmpv-2.dll": b"dll-bytes",
        "LICENSE.LGPL": b"lgpl",
        "build-details.md": b"details",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _release_payload(
    *, digest: object = None, url: str = "https://github.com/mpv-player/mpv/releases/download/x.zip"
) -> dict[str, object]:
    asset: dict[str, object] = {
        "name": "libmpv-v0.42.0-dev-test-x86_64-w64-mingw32-lgpl.zip",
        "size": 100,
        "browser_download_url": url,
    }
    if digest is not None:
        asset["digest"] = digest
    return {"assets": [asset]}


def _configure_fake_transport(monkeypatch, module, payload: bytes, release: dict[str, object]):
    assert hasattr(module, "open_public_https_url")
    calls: list[dict[str, object]] = []

    def fake_transport(**kwargs):
        calls.append(kwargs)
        if kwargs["url"] == module.API_URL:
            return 200, json.dumps(release).encode("utf-8")
        return 200, payload

    monkeypatch.setattr(module, "open_public_https_url", fake_transport, raising=False)
    return calls


def test_fetch_ci_libmpv_uses_url_safety_allowlist_and_verifies_digest(
    monkeypatch, tmp_path: Path
) -> None:
    module = _load_script("fetch_ci_libmpv")
    archive = _archive_bytes()
    digest = hashlib.sha256(archive).hexdigest()
    calls = _configure_fake_transport(
        monkeypatch, module, archive, _release_payload(digest=f"sha256:{digest}")
    )

    destination = module.fetch(tmp_path / "libmpv", timeout=1.0)
    assert (destination / "libmpv-2.dll").read_bytes() == b"dll-bytes"
    assert (destination / "LICENSE.LGPL").read_bytes() == b"lgpl"
    assert (destination / "build-details.md").read_bytes() == b"details"
    assert len(calls) == 2
    api_call, asset_call = calls
    assert api_call["url"] == module.API_URL
    assert "api.github.com" in tuple(api_call["allowed_hosts"])
    assert "github.com" not in tuple(api_call["allowed_hosts"])
    assert int(api_call["max_bytes"]) <= 2 * 1024 * 1024
    assert "github.com" in tuple(asset_call["allowed_hosts"])
    assert "release-assets.githubusercontent.com" in tuple(asset_call["allowed_hosts"])
    assert "evil.example" not in tuple(asset_call["allowed_hosts"])
    assert 0 < int(asset_call["max_bytes"]) <= 256 * 1024 * 1024


def test_fetch_ci_libmpv_fails_closed_on_missing_or_mismatched_digest(
    monkeypatch, tmp_path: Path
) -> None:
    module = _load_script("fetch_ci_libmpv")
    archive = _archive_bytes()
    digest = hashlib.sha256(archive).hexdigest()

    _configure_fake_transport(monkeypatch, module, archive, _release_payload())
    missing_dest = tmp_path / "missing"
    with pytest.raises(RuntimeError, match="(?i)sha-?256|digest"):
        module.fetch(missing_dest)
    assert not (missing_dest / "libmpv-2.dll").exists()

    calls = _configure_fake_transport(
        monkeypatch, module, archive, _release_payload(digest="sha256:" + "0" * 64)
    )
    mismatch_dest = tmp_path / "mismatch"
    with pytest.raises(RuntimeError, match="(?i)sha-?256|digest|mismatch"):
        module.fetch(mismatch_dest)
    assert not (mismatch_dest / "libmpv-2.dll").exists()
    assert len(calls) == 2

    _configure_fake_transport(monkeypatch, module, archive, _release_payload())
    ok_dest = module.fetch(tmp_path / "override", expected_sha256=digest)
    assert (ok_dest / "libmpv-2.dll").read_bytes() == b"dll-bytes"


def test_fetch_ci_libmpv_rejects_non_github_asset_url_before_download(monkeypatch, tmp_path: Path):
    module = _load_script("fetch_ci_libmpv")
    archive = _archive_bytes()
    calls = _configure_fake_transport(
        monkeypatch,
        module,
        archive,
        _release_payload(
            digest="sha256:" + hashlib.sha256(archive).hexdigest(),
            url="https://evil.example/libmpv.zip",
        ),
    )
    with pytest.raises(RuntimeError, match="(?i)github|url|host"):
        module.fetch(tmp_path / "dest")
    assert len(calls) == 1


def test_fetch_ci_libmpv_bounds_archive_and_member_extraction(monkeypatch, tmp_path: Path):
    module = _load_script("fetch_ci_libmpv")
    archive = _archive_bytes()
    digest = hashlib.sha256(archive).hexdigest()
    _configure_fake_transport(
        monkeypatch, module, archive, _release_payload(digest=f"sha256:{digest}")
    )
    # 2027-01-01 rolling x86_64-w64-mingw32-lgpl asset: libmpv-2.dll was
    # 134,719,488 bytes (60,152,343 bytes compressed). The old 128 MiB budget
    # rejected the current upstream dev runtime before extraction.
    assert module.MAX_MEMBER_BYTES >= 134_719_488
    assert module.MAX_TOTAL_EXTRACTED_BYTES >= 134_719_488

    monkeypatch.setattr(module, "MAX_MEMBER_BYTES", 4, raising=False)
    with pytest.raises(RuntimeError, match="(?i)large|limit|exceed"):
        module.fetch(tmp_path / "member")
    assert not (tmp_path / "member" / "libmpv-2.dll").exists()

    _configure_fake_transport(
        monkeypatch, module, archive, _release_payload(digest=f"sha256:{digest}")
    )
    monkeypatch.setattr(module, "MAX_MEMBER_BYTES", 1024)
    monkeypatch.setattr(module, "MAX_ARCHIVE_BYTES", 10, raising=False)
    with pytest.raises(RuntimeError, match="(?i)large|limit|exceed"):
        module.fetch(tmp_path / "archive")
    assert not (tmp_path / "archive" / "libmpv-2.dll").exists()


def test_security_audit_workflow_documents_reviewed_pillow_ignore() -> None:
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "security-audit.yml").read_text(
        encoding="utf-8"
    )
    assert "contents: read" in workflow
    assert "workflow_dispatch:" in workflow
    assert workflow.count("--ignore-vuln") == 1
    assert "GHSA-rr9w-vmjp-9cg9" in workflow
    assert "CVE-2026-137940" in workflow
    assert "2026-12-28" in workflow
    assert "ImageMath" in workflow
    assert "pip-audit==2.10.1" in workflow


def test_source_never_uses_pillow_imagemath() -> None:
    source_root = PROJECT_ROOT / "src" / "media_library"
    offenders = [
        str(path.relative_to(PROJECT_ROOT))
        for path in source_root.rglob("*.py")
        if re.search(r"\bImageMath\b", path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_bootstrap_release_env_pins_python_and_sha256() -> None:
    script = (PROJECT_ROOT / "scripts" / "bootstrap_release_env.ps1").read_text(encoding="utf-8")
    assert "[string]$PythonVersion = '3.14.11'" in script
    assert re.search(r"\[string\]\$ExpectedSha256 = '[0-9a-f]{64}'", script)
    assert (
        "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe" in script
    )
    assert "if ($actualHash -ne $ExpectedSha256.ToLowerInvariant())" in script
    assert "Refusing to run it." in script


def test_runtime_dependencies_are_exactly_pinned_and_actions_are_audited() -> None:
    payload = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    runtime = payload["project"]["dependencies"]
    assert runtime
    assert all("==" in entry for entry in runtime)
    assert not any(entry.startswith("pip-audit") for entry in runtime)

    dependabot = (PROJECT_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: pip" in dependabot
    assert "package-ecosystem: github-actions" in dependabot
    assert "interval: weekly" in dependabot


def test_github_workflows_pin_actions_to_commit_sha() -> None:
    workflows = sorted((PROJECT_ROOT / ".github" / "workflows").glob("*.yml"))
    assert workflows
    uses_pattern = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)(?:\s+#\s*(.+))?$")
    pinned_pattern = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
    seen = 0
    for workflow in workflows:
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#"):
                continue
            match = uses_pattern.match(line)
            if match is None:
                continue
            seen += 1
            ref = match.group(1)
            assert pinned_pattern.match(ref), f"Action must be pinned to a 40-char SHA: {ref}"
            comment = (match.group(2) or "").strip()
            assert re.fullmatch(r"v\d+(?:\.\d+)*", comment), (
                f"Pinned action needs a version comment for Dependabot: {line.strip()}"
            )
    assert seen >= 7
