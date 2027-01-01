"""E4 extension-guide and source-level extension guardrails."""

from __future__ import annotations

import json
import re
from pathlib import Path

from media_library.backup import FULL_BACKUP_VERSION, SUPPORTED_FULL_BACKUP_VERSIONS
from media_library.categories import (
    ACTION_VIEW,
    CATEGORY_ACTIONS,
    CATEGORY_NAV_GROUPS,
    DEFAULT_CATEGORY_REGISTRY,
    PRODUCTION_CATEGORY_SPECS,
    CategorySpec,
)
from media_library.schema_migrations import MIGRATIONS
from media_library.settings import SETTINGS_SCHEMA_VERSION
from media_library.ui.main_window_chrome import build_nav_groups
from media_library.ui_state import UI_STATE_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "architecture" / "EXTENDING.md"
LOCALE_DIR = ROOT / "src" / "media_library" / "locales"
LOCALE_NAMES = ("zh_CN", "en", "ja")


def _locale_key_count(locale_name: str) -> int:
    payload = json.loads((LOCALE_DIR / f"{locale_name}.json").read_text(encoding="utf-8"))
    return len(payload)


def test_extension_guide_is_indexed_and_relative_links_resolve() -> None:
    assert GUIDE.is_file(), "docs/architecture/EXTENDING.md must exist"
    text = GUIDE.read_text(encoding="utf-8")
    for relative_path, needle in (
        ("docs/README.md", "architecture/EXTENDING.md"),
        ("docs/reference/PROJECT_MAP.md", "../architecture/EXTENDING.md"),
        ("README.md", "docs/architecture/EXTENDING.md"),
        ("README.en.md", "docs/architecture/EXTENDING.md"),
        ("CONTRIBUTING.md", "docs/architecture/EXTENDING.md"),
    ):
        source = (ROOT / relative_path).read_text(encoding="utf-8")
        assert needle in source, f"{relative_path} must index {needle}"

    for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        clean_target = target.split("#", 1)[0]
        if not clean_target:
            continue
        resolved = (GUIDE.parent / clean_target).resolve()
        assert resolved.is_file(), f"broken relative link in EXTENDING.md: {target!r}"


def test_extension_guide_tracks_current_schema_locale_and_backup_facts() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    db_version = max(migration.version for migration in MIGRATIONS)
    counts = {_locale_key_count(name) for name in LOCALE_NAMES}
    assert len(counts) == 1
    locale_count = counts.pop()
    assert f"数据库 schema **v{db_version}**" in text
    assert f"设置 schema **v{SETTINGS_SCHEMA_VERSION}**" in text
    assert f"界面状态 schema **v{UI_STATE_SCHEMA_VERSION}**" in text
    assert f"三语 locale 各 **{locale_count:,} keys**" in text
    assert f"完整备份格式 **v{FULL_BACKUP_VERSION}**" in text
    assert "兼容读取 v1" in text
    assert 1 in SUPPORTED_FULL_BACKUP_VERSIONS


def test_extension_guide_covers_required_scenarios_and_honest_boundaries() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    for marker in (
        "新增文件夹分类",
        "新增页面 / Surface",
        "新增命令 / 菜单项",
        "新增主题 token / ThemeSpec",
        "新增设置字段、数据库迁移与完整备份字段",
        "新增测试、契约守卫、三语文案与无障碍",
        "完成命令",
        "必改文件",
        "可改文件",
        "禁止",
        "反例",
    ):
        assert marker in text, f"EXTENDING.md must cover {marker!r}"

    assert "不提供插件系统" in text
    for future_name in ("SurfaceSpec", "ChromeModel", "ThemeSpec", "ErrorPresenter"):
        assert future_name in text, f"EXTENDING.md must name {future_name}"
    assert "TestWorld" in text and "tests/support/" in text
    assert "FakeExtensionFactory" in text
    assert "尚未实现" in text


def test_registered_categories_keep_required_capabilities_and_isolated_fakes() -> None:
    locales = {
        name: json.loads((LOCALE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        for name in LOCALE_NAMES
    }
    specs = DEFAULT_CATEGORY_REGISTRY.all()
    assert specs
    for spec in specs:
        assert spec.action in CATEGORY_ACTIONS
        assert spec.nav_group in CATEGORY_NAV_GROUPS
        assert isinstance(spec.supports_roots, bool)
        assert isinstance(spec.movable, bool)
        for locale_name, locale in locales.items():
            for key in (spec.label_key, spec.cover_key):
                assert key in locale, f"{locale_name} missing category key {key!r}"

    entries = [entry for _group, members in build_nav_groups() for entry in members]
    for spec in specs:
        assert entries.count(spec.id) == 1, f"{spec.id!r} must appear in exactly one nav group"

    fake = CategorySpec(
        id="samples",
        order=max(spec.order for spec in specs) + 1,
        folder_name="Samples",
        extensions=frozenset({"sample"}),
        action=ACTION_VIEW,
        label_key="nav.samples",
        cover_key="library.cover.samples",
    )
    isolated = DEFAULT_CATEGORY_REGISTRY.with_spec(fake)
    assert isolated.spec("samples") == fake
    assert DEFAULT_CATEGORY_REGISTRY.find("samples") is None
    assert "samples" not in {spec.id for spec in PRODUCTION_CATEGORY_SPECS}
