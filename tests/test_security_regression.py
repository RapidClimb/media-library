"""Cross-module security regression gates and security-document anchors."""

from __future__ import annotations

import ast
import zipfile
from pathlib import Path

import pytest

from media_library import backup as backup_module
from media_library.app import bootstrap
from media_library.backup import FULL_BACKUP_FORMAT, FULL_BACKUP_VERSION, BackupError
from media_library.metadata.url_safety import UrlSafetyError, validate_https_url
from media_library.update_check import UpdateChecker, UpdateCheckError
from media_library.user_data import user_data_spec

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _manifest(extra: dict[str, dict[str, object]] | None = None) -> dict[str, object]:
    files: dict[str, object] = {
        "library.db": {"size": 0, "sha256": "0" * 64},
    }
    if extra:
        files.update(extra)
    return {"format": FULL_BACKUP_FORMAT, "version": FULL_BACKUP_VERSION, "files": files}


@pytest.mark.parametrize(
    "bad_name",
    [
        "covers/CON",
        "covers/con.jpg",
        "covers/PRN.png",
        "covers/AUX",
        "covers/NUL.jpg",
        "covers/COM1.png",
        "covers/LPT9",
        "covers/name.",
        "covers/name ",
        "covers/a<b.jpg",
        "covers/a>b.jpg",
        "covers/a?b.jpg",
        "covers/a*b.jpg",
        "covers/a|b.jpg",
        'covers/a"b.jpg',
        "covers/CONIN$",
    ],
)
def test_full_backup_manifest_rejects_windows_device_and_invalid_segment_names(
    bad_name: str,
) -> None:
    with pytest.raises(BackupError, match="unsafe"):
        backup_module.BackupService._validate_full_manifest(
            _manifest({bad_name: {"size": 1, "sha256": "0" * 64}})
        )


def test_full_backup_skips_link_like_cover_entries_without_copying_targets(
    tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    covers = user_data_spec("covers").path_for(context.paths)
    covers.mkdir(parents=True, exist_ok=True)
    (covers / "real.jpg").write_bytes(b"real-cover")
    (covers / "linked.jpg").write_bytes(b"outside-secret-bytes")

    real_regular_file_stat = backup_module.regular_file_stat

    def fake_regular_file_stat(path):
        if Path(path).name == "linked.jpg":
            return None
        return real_regular_file_stat(path)

    monkeypatch.setattr(backup_module, "regular_file_stat", fake_regular_file_stat)
    package = context.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        names = set(archive.namelist())
        combined = b"\n".join(archive.read(name) for name in names)
    assert "covers/real.jpg" in names
    assert "covers/linked.jpg" not in names
    assert b"outside-secret-bytes" not in combined


def test_all_production_http_helpers_pass_explicit_allowlist_and_byte_budget() -> None:
    paths = [
        *sorted((PROJECT_ROOT / "src" / "media_library").rglob("*.py")),
        PROJECT_ROOT / "scripts" / "fetch_ci_libmpv.py",
    ]
    offenders: list[str] = []
    checked = 0
    for path in paths:
        if path.name == "url_safety.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name not in {"open_public_https_url", "open_cover_url"}:
                continue
            checked += 1
            keywords = {item.arg: item.value for item in node.keywords if item.arg}
            for required in ("allowed_hosts", "max_bytes"):
                value = keywords.get(required)
                if value is None or (isinstance(value, ast.Constant) and value.value is None):
                    offenders.append(
                        f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}:{name}:{required}"
                    )
    assert checked >= 6
    assert offenders == []


@pytest.mark.parametrize(
    ("raw_url", "secret"),
    [
        ("https://alice:hunter2@example.com/a.jpg", "hunter2"),
        ("https://example.com/a.jpg?token=hunter2#fragment", "hunter2"),
        ("https://hunter2.example/a.jpg", "hunter2"),
        ("https://example.com:8443/a.jpg?key=hunter2", "hunter2"),
        ("https://example.com/a\\b?key=hunter2", "hunter2"),
    ],
)
def test_url_safety_errors_never_echo_rejected_url_or_secrets(raw_url: str, secret: str) -> None:
    with pytest.raises(UrlSafetyError) as excinfo:
        validate_https_url(raw_url, allowed_hosts=("example.com",))
    assert secret not in str(excinfo.value)


def test_update_check_transport_error_never_echoes_raw_exception_or_url() -> None:
    secret = "hunter2-secret-token"

    def failing_request(method: str, url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        del method, headers
        raise RuntimeError(f"request failed for {url}?api_key={secret} password={secret}")

    checker = UpdateChecker(current_version="1.17.2", http_request=failing_request)
    with pytest.raises(UpdateCheckError) as excinfo:
        checker.check()
    assert secret not in str(excinfo.value)
    assert "RuntimeError" in str(excinfo.value)


def test_security_docs_cover_required_boundaries_and_links() -> None:
    security = (PROJECT_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    for heading in (
        "## 支持的版本",
        "## 报告漏洞",
        "## 凭据与本地数据",
        "## 依赖与供应链",
        "## 数据与完整备份范围",
        "## 安全测试与发布门禁",
        "## 已知限制",
    ):
        assert heading in security
    for fact in (
        "1.17.2",
        "1.17.3",
        "MediaLibrary/tmdb-api-key",
        "MediaLibrary/proxy-credentials",
        "CVE-2026-137940",
        "GHSA-rr9w-vmjp-9cg9",
        "DNS 重绑定",
        "HTTPS 代理",
        "worker",
        "非沙箱",
        "docs/architecture/SECURITY_MODEL.md",
    ):
        assert fact in security
    assert "绝对安全" not in security
    assert "完全安全" not in security

    model_path = PROJECT_ROOT / "docs" / "architecture" / "SECURITY_MODEL.md"
    assert model_path.is_file()
    model = model_path.read_text(encoding="utf-8")
    for fact in (
        "信任边界",
        "凭据",
        "不可信输入",
        "网络",
        "备份",
        "DNS 重绑定",
        "HTTPS 代理",
        "worker",
        "非沙箱",
        "Pillow",
    ):
        assert fact in model
    assert "绝对安全" not in model
    assert "完全安全" not in model

    for rel in (
        "docs/README.md",
        "docs/reference/PROJECT_MAP.md",
        "README.md",
        "README.en.md",
    ):
        text = (PROJECT_ROOT / rel).read_text(encoding="utf-8")
        assert "SECURITY_MODEL.md" in text, rel


def test_changelog_unreleased_security_status_is_honest_and_scoped() -> None:
    changelog = (PROJECT_ROOT / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog.split("## v1.17.2", 1)[0]
    assert "安全状态" in unreleased
    assert "1.17.3" in unreleased
    assert "尚未发布" in unreleased
    assert "v1.17.2" in unreleased
    assert "CVE-2026-137940" in unreleased or "GHSA-rr9w-vmjp-9cg9" in unreleased
    assert "绝对安全" not in unreleased
    assert "完全安全" not in unreleased
