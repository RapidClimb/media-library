from __future__ import annotations

import re
from pathlib import Path

import pytest

from media_library.i18n import SUPPORTED_LANGUAGES, Translator, load_catalogs

CJK = re.compile(r"[\u3400-\u9fff]")


def test_catalogs_have_matching_nonempty_keys() -> None:
    catalogs = load_catalogs()
    assert set(catalogs) == set(SUPPORTED_LANGUAGES)
    keys = set(catalogs["zh_CN"])
    for language, catalog in catalogs.items():
        assert set(catalog) == keys, f"Key mismatch in {language}"
        assert all(value.strip() for value in catalog.values())
        assert all(key.strip() for key in catalog)

    english = catalogs["en"]
    assert not [key for key, value in english.items() if CJK.search(value)]


def test_translator_switches_live_and_emits_once(qapp) -> None:
    translator = Translator("zh_CN")
    observed: list[str] = []
    translator.language_changed.connect(observed.append)

    assert translator.tr("app.name") == "媒体库"
    translator.set_language("en")
    assert translator.language == "en"
    assert translator.tr("app.name") == "Media Library"
    translator.set_language("en")

    assert observed == ["en"]
    assert translator.native_name("zh_CN") == "简体中文"
    assert translator.native_name("ja") == "日本語"
    translator.set_language("ja")
    assert translator.tr("app.name") == "メディアライブラリ"
    assert translator.tr("update.title") == "更新を確認"


def test_translator_formats_values_and_handles_missing_keys(qapp) -> None:
    translator = Translator("en")
    assert translator.tr("error.startup_body", detail="disk full").endswith("disk full")
    assert translator.tr("missing.key") == "missing.key"

    with pytest.raises(ValueError):
        translator.set_language("fr")


def test_locales_directory_contains_expected_files() -> None:
    locales = Path(__file__).resolve().parents[1] / "src" / "media_library" / "locales"
    assert sorted(path.name for path in locales.glob("*.json")) == [
        "en.json",
        "ja.json",
        "zh_CN.json",
    ]


def test_placeholders_match_across_catalogs() -> None:
    catalogs = load_catalogs()
    placeholder = re.compile(r"\{[^{}]+\}")
    for language, catalog in catalogs.items():
        for key, value in catalogs["en"].items():
            assert set(placeholder.findall(value)) == set(placeholder.findall(catalog[key])), (
                language,
                key,
            )


def test_japanese_catalog_is_complete_and_really_translated() -> None:
    catalogs = load_catalogs()
    japanese = catalogs["ja"]
    assert len(japanese) == len(catalogs["en"])
    locales = Path(__file__).resolve().parents[1] / "src" / "media_library" / "locales"
    assert "·" not in (locales / "ja.json").read_text(encoding="utf-8")
    japanese_script = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
    samples = (
        "app.name",
        "settings.title",
        "library.search.placeholder",
        "update.title",
        "guide.settings.body",
    )
    for key in samples:
        assert japanese_script.search(japanese[key]), key
        assert japanese[key] != catalogs["zh_CN"][key], key
        assert japanese[key] != catalogs["en"][key], key
    badge_keys = [
        key
        for key in japanese
        if (key.endswith(".badge") or key.endswith(".eyebrow"))
        and not key.startswith(("stage.badge", "hero.eyebrow", "settings.eyebrow.", "image.page."))
    ]
    assert badge_keys
    for key in badge_keys:
        assert japanese[key] == catalogs["zh_CN"][key] == catalogs["en"][key], key


def test_single_file_player_context_uses_singular_copy(qapp) -> None:
    translator = Translator("zh_CN")
    assert translator.tr("player.context_one", category="视频", count=1) == "视频 / 1 个文件"


def test_guide_uses_current_settings_section_names() -> None:
    catalogs = load_catalogs()
    for language, catalog in catalogs.items():
        guide = catalog["guide.settings.body"]
        for section in ("interface", "network", "sources", "storage", "about"):
            assert catalog[f"settings.nav.{section}"] in guide, (language, section)


def _deprecated_terms_from_terminology_doc() -> list[str]:
    doc = (
        Path(__file__).resolve().parents[1] / "docs" / "architecture" / "JAPANESE_UI_TERMINOLOGY.md"
    )
    assert doc.is_file()
    text = doc.read_text(encoding="utf-8")
    assert "| 采用 | 废弃 | 保留 | 备注 |" in text
    terms: list[str] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4:
            continue
        adopted, deprecated, kept, note = cells
        if adopted in {"采用", "---"} or set(adopted) <= {"-", ":"}:
            continue
        if not deprecated or deprecated == "—":
            continue
        terms.extend(re.findall(r"`([^`]+)`", deprecated))
    assert terms, "terminology doc must list deprecated writings"
    return terms


def test_p2_4_deprecated_terminology_is_absent() -> None:
    japanese = load_catalogs()["ja"]
    deprecated_terms = _deprecated_terms_from_terminology_doc()
    assert len(deprecated_terms) >= 50
    for term in deprecated_terms:
        hits = [key for key, value in japanese.items() if term in value]
        assert not hits, f"deprecated Japanese UI wording {term!r} still used by {hits[:5]}"


def test_p2_4_katakana_ratio_target() -> None:
    japanese = load_catalogs()["ja"]
    katakana = re.compile(r"[\u30a0-\u30ff\u31f0-\u31ff]")
    total_chars = sum(len(value) for value in japanese.values())
    katakana_chars = sum(len(katakana.findall(value)) for value in japanese.values())
    assert total_chars > 0
    assert katakana_chars / total_chars <= 0.20, (
        f"katakana character ratio {katakana_chars / total_chars:.2%} exceeds 20%"
    )
