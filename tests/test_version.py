"""Release/version discipline: one source of truth and matching release artifacts."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from media_library import __version__

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def _pyproject() -> dict:
    return tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_version_is_valid_semver() -> None:
    assert SEMVER.match(__version__)


def test_pyproject_reads_version_from_package_single_source() -> None:
    project = _pyproject()["project"]
    assert "version" not in project
    assert "version" in project["dynamic"]
    dynamic = _pyproject()["tool"]["setuptools"]["dynamic"]
    assert dynamic["version"] == {"attr": "media_library.__version__"}


def test_changelog_has_heading_for_current_version() -> None:
    changelog = (PROJECT_ROOT / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
    pattern = re.compile(rf"^### .*v{re.escape(__version__)}\b", re.MULTILINE)
    assert pattern.search(changelog), f"docs/CHANGELOG.md has no section for v{__version__}"
    assert len(changelog.encode("utf-8")) < 40_000, "CHANGELOG.md is growing back into an archive"
    assert "history/CHANGELOG_ARCHIVE.md" in changelog
    roadmap = (PROJECT_ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    assert len(roadmap.encode("utf-8")) < 30_000, "ROADMAP.md is growing back into an archive"
    assert "history/ROADMAP_ARCHIVE.md" in roadmap
    for archive_name in ("CHANGELOG_ARCHIVE.md", "ROADMAP_ARCHIVE.md"):
        archive = PROJECT_ROOT / "docs" / "history" / archive_name
        assert archive.is_file()
        assert archive.stat().st_size > 50_000
    public_docs = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "README.en.md",
        PROJECT_ROOT / "CONTRIBUTING.md",
        PROJECT_ROOT / "SECURITY.md",
        *sorted((PROJECT_ROOT / "docs").rglob("*.md")),
    ]
    # HANDOFF is intentionally ignored / not part of the public GitHub docs.
    public_docs = [path for path in public_docs if not path.name.startswith("HANDOFF")]
    forbidden_dialogue = (
        r"维护者(?:发送|要求|只发|拍板|确认|下达|本轮授权|已拍板)",
        r"(?:按维护者|按用户)「",
        r"按维护者指令",
        r"等待维护者",
        r"用户要求",
        r"endfield-ui",
        r"refactoring-ui",
        r"Workflow D",
        r"Windows 11 看图",
        r"Steam 素材",
        r"供我|我前台",
        r"Endfield\s*(?:工业|风格|设计|视觉|菜单|主题|UI|约束|卡片)",
    )
    for doc in public_docs:
        text = doc.read_text(encoding="utf-8")
        for pattern in forbidden_dialogue:
            assert not re.search(pattern, text), (
                f"{doc.relative_to(PROJECT_ROOT)} contains private review-dialogue "
                f"wording: {pattern}"
            )


def test_release_notes_file_exists_for_current_version() -> None:
    notes = PROJECT_ROOT / "docs" / "releases" / f"v{__version__}.md"
    assert notes.is_file(), f"missing release notes: {notes}"
    assert notes.read_text(encoding="utf-8").strip(), "release notes must not be empty"
    status = PROJECT_ROOT / "docs" / "STATUS.md"
    assert status.is_file(), f"missing status snapshot: {status}"
    assert f"v{__version__}" in status.read_text(encoding="utf-8"), (
        "docs/STATUS.md must mention the current release version"
    )


def test_check_release_script_accepts_the_current_tree() -> None:
    script = PROJECT_ROOT / "scripts" / "check_release.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == __version__


def test_check_release_script_rejects_static_pyproject_version(tmp_path: Path) -> None:
    (tmp_path / "src" / "media_library").mkdir(parents=True)
    (tmp_path / "src" / "media_library" / "__init__.py").write_text(
        '__version__ = "1.2.3"\n', encoding="utf-8"
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "media-library"\nversion = "1.2.3"\n', encoding="utf-8"
    )
    script = PROJECT_ROOT / "scripts" / "check_release.py"
    result = subprocess.run(
        [sys.executable, str(script), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "must not hard-code project.version" in result.stderr


def _load_check_release_module():
    spec = importlib.util.spec_from_file_location(
        "check_release_rv37", PROJECT_ROOT / "scripts" / "check_release.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _prepare_fact_tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    rel_files = [
        "pyproject.toml",
        "CONTRIBUTING.md",
        "src/media_library/__init__.py",
        "src/media_library/database.py",
        "src/media_library/schema_migrations.py",
        "src/media_library/settings.py",
        "src/media_library/locales/zh_CN.json",
        "src/media_library/locales/en.json",
        "src/media_library/locales/ja.json",
        "docs/CHANGELOG.md",
        "docs/architecture/ARCHITECTURE.md",
        "docs/ROADMAP.md",
        "docs/architecture/DESIGN_SYSTEM.md",
        "docs/STATUS.md",
        f"docs/releases/v{__version__}.md",
    ]
    for rel in rel_files:
        src = PROJECT_ROOT / rel
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    return root


def _replace_on_anchor_line(text: str, marker: str, old: str, new: str) -> str:
    lines = text.splitlines(keepends=True)
    matched = [i for i, line in enumerate(lines) if marker in line]
    assert matched, f"anchor marker not found in fixture: {marker!r}"
    idx = matched[0]
    assert old in lines[idx], f"{old!r} not in anchor line: {lines[idx]!r}"
    lines[idx] = lines[idx].replace(old, new, 1)
    return "".join(lines)


def test_current_facts_validator_passes_and_reads_authoritative_values() -> None:
    module = _load_check_release_module()
    facts = module.read_authoritative_facts(PROJECT_ROOT)
    assert facts["db_schema"] >= 1
    assert facts["settings_schema"] >= 1
    assert facts["locale_keys"] > 0
    assert module.check_current_facts(PROJECT_ROOT) == []
    status = (PROJECT_ROOT / "docs" / "STATUS.md").read_text(encoding="utf-8")
    assert "v25 忽略隐藏" not in status


@pytest.mark.parametrize(
    ("rel_file", "marker", "field", "old_fmt", "new_fmt"),
    [
        (
            "CONTRIBUTING.md",
            "当前数据库 schema",
            "db_schema",
            "当前数据库 schema **v{n}**",
            "当前数据库 schema **v{m}**",
        ),
        (
            "CONTRIBUTING.md",
            "当前数据库 schema",
            "settings_schema",
            "设置 schema **v{n}**",
            "设置 schema **v{m}**",
        ),
        (
            "CONTRIBUTING.md",
            "当前各",
            "locale_keys",
            "当前各 **{n:,} keys**",
            "当前各 **{m:,} keys**",
        ),
        (
            "docs/architecture/DESIGN_SYSTEM.md",
            "当前各",
            "locale_keys",
            "当前各 **{n:,} keys**",
            "当前各 **{m:,} keys**",
        ),
        (
            "docs/ROADMAP.md",
            "- 基线：数据库 schema",
            "db_schema",
            "- 基线：数据库 schema **v{n}**",
            "- 基线：数据库 schema **v{m}**",
        ),
        (
            "docs/ROADMAP.md",
            "- 基线：数据库 schema",
            "settings_schema",
            "设置 schema **v{n}**",
            "设置 schema **v{m}**",
        ),
        (
            "docs/ROADMAP.md",
            "- 基线：数据库 schema",
            "locale_keys",
            "三语各 **{n:,} keys**",
            "三语各 **{m:,} keys**",
        ),
        (
            "docs/architecture/ARCHITECTURE.md",
            "| 数据库 / 设置 schema |",
            "db_schema",
            "| 数据库 / 设置 schema | v{n} /",
            "| 数据库 / 设置 schema | v{m} /",
        ),
        (
            "docs/architecture/ARCHITECTURE.md",
            "| 数据库 / 设置 schema |",
            "settings_schema",
            "/ v{n} |",
            "/ v{m} |",
        ),
        (
            "docs/architecture/ARCHITECTURE.md",
            "| 翻译 |",
            "locale_keys",
            "当前各 {n:,} keys",
            "当前各 {m:,} keys",
        ),
        (
            "docs/STATUS.md",
            "- 当前开发基线：数据库 schema",
            "db_schema",
            "数据库 schema **v{n}**",
            "数据库 schema **v{m}**",
        ),
        (
            "docs/STATUS.md",
            "- 当前开发基线：数据库 schema",
            "settings_schema",
            "设置 schema **v{n}**",
            "设置 schema **v{m}**",
        ),
    ],
    ids=[
        "contrib-db",
        "contrib-settings",
        "contrib-locale",
        "design-locale",
        "roadmap-db",
        "roadmap-settings",
        "roadmap-locale",
        "arch-db",
        "arch-settings",
        "arch-locale",
        "status-db",
        "status-settings",
    ],
)
def test_current_facts_validator_rejects_anchor_drift(
    tmp_path, rel_file, marker, field, old_fmt, new_fmt
) -> None:
    module = _load_check_release_module()
    root = _prepare_fact_tree(tmp_path)
    facts = module.read_authoritative_facts(root)
    n = facts[field]
    path = root / rel_file
    text = path.read_text(encoding="utf-8")
    path.write_text(
        _replace_on_anchor_line(text, marker, old_fmt.format(n=n), new_fmt.format(n=n, m=n + 1)),
        encoding="utf-8",
    )
    errors = module.check_current_facts(root)
    assert errors, f"{rel_file} anchor drift was not detected"
    assert any(rel_file.split("/")[-1] in msg for msg in errors)
    assert module.main(["--root", str(root)]) != 0


def test_current_facts_validator_ignores_history_exempts_files_and_requires_anchors(
    tmp_path, capsys
) -> None:
    module = _load_check_release_module()
    root = _prepare_fact_tree(tmp_path)
    assert module.main(["--root", str(root)]) == 0
    assert module.main(["--root", str(PROJECT_ROOT)]) == 0
    capsys.readouterr()

    historical_block = (
        "\n历史记录（2026-12-01）：当时数据库 schema **v24**、locale 2,009 keys、"
        "N-02 基线 2,027 keys 与 1238 passed、9B 1336 passed，均为历史快照不改写。\n"
    )
    for rel in (
        "CONTRIBUTING.md",
        "docs/ROADMAP.md",
        "docs/architecture/DESIGN_SYSTEM.md",
        "docs/architecture/ARCHITECTURE.md",
        "docs/STATUS.md",
    ):
        p = root / rel
        p.write_text(p.read_text(encoding="utf-8") + historical_block, encoding="utf-8")
    history_dir = root / "docs" / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    (history_dir / "ROADMAP_HISTORY.md").write_text(
        "- 基线：数据库 schema **v99**、设置 schema **v99**、三语各 **9,999 keys**\n"
        "当前各 **9,999 keys**\n",
        encoding="utf-8",
    )
    (root / "docs" / "architecture" / "JAPANESE_UI_TERMINOLOGY.md").write_text(
        "P2-4 口径：当前各 **9,999 keys**\n", encoding="utf-8"
    )
    changelog = root / "docs" / "CHANGELOG.md"
    changelog.write_text(
        changelog.read_text(encoding="utf-8") + "\n- 历史条目：当前各 **9,999 keys**\n",
        encoding="utf-8",
    )
    assert module.check_current_facts(root) == [], module.check_current_facts(root)
    assert module.main(["--root", str(root)]) == 0

    contrib = root / "CONTRIBUTING.md"
    contrib.write_text(
        "\n".join(
            line
            for line in contrib.read_text(encoding="utf-8").splitlines()
            if "当前数据库 schema" not in line
        )
        + "\n",
        encoding="utf-8",
    )
    errors = module.check_current_facts(root)
    assert errors and any("CONTRIBUTING.md" in msg for msg in errors)
    assert module.main(["--root", str(root)]) == 1
    assert "current facts" in capsys.readouterr().err
