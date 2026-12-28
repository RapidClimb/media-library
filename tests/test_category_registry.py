from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from media_library.categories import (
    ACTION_CATEGORIES,
    ACTION_INDEX,
    ACTION_LAUNCH_GAME,
    ACTION_PLAY,
    ACTION_VIEW,
    AUDIO_EXTENSIONS,
    CATEGORY_FOLDER_NAMES,
    CATEGORY_MEDIA_EXTENSIONS,
    CATEGORY_ORDER,
    DEFAULT_CATEGORY_REGISTRY,
    FOLDER_CATEGORIES,
    IMAGE_EXTENSIONS,
    MEDIA_EXTENSION_CATEGORIES,
    MEMBER_CATEGORY_EXTENSIONS,
    MEMBER_EXTENSION_CATEGORIES,
    PLAYBACK_CATEGORIES,
    TRACKED_CATEGORIES,
    VIDEO_EXTENSIONS,
    VIEWABLE_CATEGORIES,
    CategoryRegistry,
    CategorySpec,
    UnknownCategoryError,
    all_category_specs,
    category_cover_key,
    category_label_key,
    category_spec,
)
from media_library.media_files import (
    is_supported_media_filename,
    media_action,
)

ROOT = Path(__file__).resolve().parents[1]
LOCALE_DIR = ROOT / "src" / "media_library" / "locales"


def test_legacy_category_constants_match_pre_registry_values() -> None:
    assert FOLDER_CATEGORIES == ("games", "anime", "videos", "images", "voice")
    assert CATEGORY_ORDER == {"games": 0, "anime": 1, "videos": 2, "images": 3, "voice": 4}
    assert CATEGORY_FOLDER_NAMES == {
        "games": "游戏",
        "anime": "番剧",
        "videos": "视频",
        "images": "图片",
        "voice": "音声",
    }
    assert CATEGORY_MEDIA_EXTENSIONS == {
        "anime": VIDEO_EXTENSIONS,
        "videos": VIDEO_EXTENSIONS,
        "voice": AUDIO_EXTENSIONS,
        "images": IMAGE_EXTENSIONS,
    }
    expected_extension_categories = {
        **{extension: "videos" for extension in VIDEO_EXTENSIONS},
        **{extension: "voice" for extension in AUDIO_EXTENSIONS},
        **{extension: "images" for extension in IMAGE_EXTENSIONS},
    }
    assert MEDIA_EXTENSION_CATEGORIES == expected_extension_categories
    assert MEMBER_CATEGORY_EXTENSIONS == {
        **CATEGORY_MEDIA_EXTENSIONS,
        "games": frozenset({"exe"}),
    }
    assert MEMBER_EXTENSION_CATEGORIES == {**expected_extension_categories, "exe": "games"}
    assert PLAYBACK_CATEGORIES == frozenset({"anime", "videos", "voice"})
    assert TRACKED_CATEGORIES == PLAYBACK_CATEGORIES
    assert VIEWABLE_CATEGORIES == frozenset({"images"})
    assert ACTION_CATEGORIES == PLAYBACK_CATEGORIES | VIEWABLE_CATEGORIES


def test_old_import_paths_still_export_the_same_values() -> None:
    from media_library.library import (
        CATEGORY_FOLDER_NAMES as library_folder_names,
    )
    from media_library.library import (
        FOLDER_CATEGORIES as library_categories,
    )
    from media_library.library.models import CATEGORY_ORDER as model_category_order
    from media_library.media_files import (
        ACTION_CATEGORIES as media_action_categories,
    )
    from media_library.media_files import (
        CATEGORY_MEDIA_EXTENSIONS as media_category_extensions,
    )
    from media_library.media_files import (
        MEDIA_EXTENSION_CATEGORIES as media_extension_categories,
    )
    from media_library.media_files import PLAYBACK_CATEGORIES as media_playback_categories
    from media_library.media_files import TRACKED_CATEGORIES as media_tracked_categories
    from media_library.media_files import VIEWABLE_CATEGORIES as media_viewable_categories

    assert library_categories == FOLDER_CATEGORIES
    assert library_folder_names == CATEGORY_FOLDER_NAMES
    assert model_category_order == CATEGORY_ORDER
    assert media_category_extensions == CATEGORY_MEDIA_EXTENSIONS
    assert media_extension_categories == MEDIA_EXTENSION_CATEGORIES
    assert media_playback_categories == PLAYBACK_CATEGORIES
    assert media_tracked_categories == TRACKED_CATEGORIES
    assert media_viewable_categories == VIEWABLE_CATEGORIES
    assert media_action_categories == ACTION_CATEGORIES


def test_category_specs_describe_all_folder_capabilities() -> None:
    specs = all_category_specs()
    assert isinstance(specs, tuple)
    assert tuple(spec.id for spec in specs) == FOLDER_CATEGORIES
    assert {spec.id: spec.order for spec in specs} == CATEGORY_ORDER
    assert {spec.id: spec.folder_name for spec in specs} == CATEGORY_FOLDER_NAMES
    assert DEFAULT_CATEGORY_REGISTRY.all() == specs

    by_id = {spec.id: spec for spec in specs}
    assert by_id["games"].action == ACTION_LAUNCH_GAME
    assert by_id["games"].media_action is None
    assert by_id["games"].extensions == frozenset({"exe"})
    assert by_id["games"].tracked is False
    for category in ("anime", "videos", "voice"):
        assert by_id[category].action == ACTION_PLAY
        assert by_id[category].media_action == "play"
        assert by_id[category].tracked is True
    assert by_id["images"].action == ACTION_VIEW
    assert by_id["images"].media_action == "view"
    assert by_id["images"].tracked is False
    assert by_id["anime"].extensions == VIDEO_EXTENSIONS
    assert by_id["videos"].extensions == VIDEO_EXTENSIONS
    assert by_id["voice"].extensions == AUDIO_EXTENSIONS
    assert by_id["images"].extensions == IMAGE_EXTENSIONS

    for spec in specs:
        assert spec.label_key == f"nav.{spec.id}"
        assert spec.cover_key == f"library.cover.{spec.id}"
        assert spec.nav_group == "browse"
        assert spec.supports_roots is True
        assert spec.movable is True
        with pytest.raises(FrozenInstanceError):
            spec.order = 99  # type: ignore[misc]

    for surface in ("all", "bookmarks", "mixed", "inbox"):
        assert surface not in FOLDER_CATEGORIES
        with pytest.raises(UnknownCategoryError):
            category_spec(surface)


def test_spec_keys_exist_in_all_three_locales() -> None:
    specs = all_category_specs()
    assert len({spec.label_key for spec in specs}) == len(specs)
    assert len({spec.cover_key for spec in specs}) == len(specs)
    for locale_name in ("zh_CN", "en", "ja"):
        locale = json.loads((LOCALE_DIR / f"{locale_name}.json").read_text(encoding="utf-8"))
        for spec in specs:
            for key in (spec.label_key, spec.cover_key):
                assert key in locale, f"{locale_name} missing category key {key!r}"
                assert str(locale[key]).strip()


def test_navigation_and_cover_keys_are_generated_from_specs() -> None:
    from media_library.ui.main_window_chrome import (
        COVER_KEYS,
        NAV_BROWSE,
        NAV_ENTRIES,
        NAV_GROUPS,
        NAV_ORGANIZE,
        build_cover_keys,
        build_nav_groups,
    )

    expected_nav_groups = (
        ("browse", ("all", "games", "anime", "videos", "images", "voice", "bookmarks")),
        ("organize", ("mixed", "inbox")),
    )
    assert build_nav_groups() == expected_nav_groups
    assert NAV_GROUPS == expected_nav_groups
    assert NAV_BROWSE == expected_nav_groups[0][1]
    assert NAV_ORGANIZE == expected_nav_groups[1][1]
    assert len(NAV_ENTRIES) == 9
    assert COVER_KEYS == {spec.id: spec.cover_key for spec in all_category_specs()}
    assert build_cover_keys() == COVER_KEYS


def test_action_and_extension_queries_follow_the_registry() -> None:
    assert media_action("videos") == "play"
    assert media_action("anime") == "play"
    assert media_action("voice") == "play"
    assert media_action("images") == "view"
    assert media_action("games") is None
    assert media_action("bookmarks") is None
    assert media_action("unknown") is None
    assert is_supported_media_filename("voice", "track.MP3") is True
    assert is_supported_media_filename("videos", "track.MP3") is False
    assert is_supported_media_filename("games", "game.exe") is False
    assert is_supported_media_filename("unknown", "image.png") is False

    order_case = DEFAULT_CATEGORY_REGISTRY.order_sql_case("library_items.category")
    assert order_case == (
        "CASE library_items.category WHEN 'games' THEN 0 WHEN 'anime' THEN 1 "
        "WHEN 'videos' THEN 2 WHEN 'images' THEN 3 WHEN 'voice' THEN 4 ELSE 99 END"
    )


def test_registry_accepts_isolated_fake_category_without_polluting_production() -> None:
    from media_library.ui.main_window_chrome import build_cover_keys, build_nav_groups

    production_specs = all_category_specs()
    production_nav = build_nav_groups()
    fake = CategorySpec(
        id="demo",
        order=99,
        folder_name="演示",
        extensions=frozenset({"demo"}),
        action=ACTION_PLAY,
        tracked=True,
    )
    custom = DEFAULT_CATEGORY_REGISTRY.with_spec(fake)

    assert isinstance(custom, CategoryRegistry)
    assert custom is not DEFAULT_CATEGORY_REGISTRY
    assert all_category_specs() == production_specs
    assert "demo" not in FOLDER_CATEGORIES
    assert "demo" not in MEDIA_EXTENSION_CATEGORIES
    assert DEFAULT_CATEGORY_REGISTRY.find("demo") is None
    with pytest.raises(UnknownCategoryError):
        category_spec("demo")

    assert custom.all()[-1] == fake
    assert custom.folder_categories() == (*FOLDER_CATEGORIES, "demo")
    assert custom.category_order()["demo"] == 99
    assert custom.category_folder_names()["demo"] == "演示"
    assert custom.find("demo") == fake
    assert category_spec("demo", registry=custom) == fake
    assert all_category_specs(registry=custom)[-1] == fake
    assert category_label_key("demo", registry=custom) == "nav.demo"
    assert category_cover_key("demo", registry=custom) == "library.cover.demo"

    assert custom.category_media_extensions()["demo"] == frozenset({"demo"})
    assert custom.media_extension_categories()["demo"] == "demo"
    assert custom.member_category_extensions()["demo"] == frozenset({"demo"})
    assert custom.member_extension_categories()["demo"] == "demo"
    assert custom.media_action("demo") == "play"
    assert custom.playback_categories() == PLAYBACK_CATEGORIES | {"demo"}
    assert custom.tracked_categories() == TRACKED_CATEGORIES | {"demo"}
    assert custom.action_categories() == ACTION_CATEGORIES | {"demo"}
    assert media_action("demo", registry=custom) == "play"
    assert is_supported_media_filename("demo", "sample.DEMO", registry=custom) is True

    assert build_nav_groups(custom) == (
        ("browse", ("all", *FOLDER_CATEGORIES, "demo", "bookmarks")),
        ("organize", ("mixed", "inbox")),
    )
    assert build_cover_keys(custom)["demo"] == "library.cover.demo"

    order_copy = custom.category_order()
    order_copy["demo"] = 0
    assert custom.category_order()["demo"] == 99
    assert all_category_specs() == production_specs
    assert build_nav_groups() == production_nav
    with pytest.raises(UnknownCategoryError):
        category_spec("demo")


def test_launch_and_index_capabilities_stay_out_of_media_actions() -> None:
    launcher = CategorySpec(
        id="launcher",
        order=100,
        folder_name="启动器",
        extensions=frozenset({"lnk"}),
        action=ACTION_LAUNCH_GAME,
    )
    indexer = CategorySpec(
        id="notes",
        order=101,
        folder_name="笔记",
        extensions=frozenset({"txt"}),
        action=ACTION_INDEX,
    )
    custom = DEFAULT_CATEGORY_REGISTRY.with_spec(launcher).with_spec(indexer)

    assert custom.media_action("launcher") is None
    assert custom.media_action("notes") is None
    assert "launcher" not in custom.action_categories()
    assert "notes" not in custom.action_categories()
    assert custom.member_extension_categories()["lnk"] == "launcher"
    assert "txt" not in custom.member_extension_categories()
    assert "notes" not in custom.category_media_extensions()
    assert custom.category_cover_key("launcher") == "library.cover.launcher"


def test_registry_rejects_invalid_or_ambiguous_specs() -> None:
    with pytest.raises(ValueError, match="already registered"):
        DEFAULT_CATEGORY_REGISTRY.with_spec(
            CategorySpec(id="games", order=99, folder_name="重复", action=ACTION_PLAY)
        )
    with pytest.raises(ValueError, match="order"):
        DEFAULT_CATEGORY_REGISTRY.with_spec(
            CategorySpec(id="dupe_order", order=0, folder_name="重复顺序", action=ACTION_PLAY)
        )
    with pytest.raises(ValueError, match="claimed"):
        DEFAULT_CATEGORY_REGISTRY.with_spec(
            CategorySpec(
                id="dupe_ext",
                order=99,
                folder_name="重复扩展名",
                extensions=frozenset({"mp4"}),
                action=ACTION_PLAY,
            )
        )
    with pytest.raises(ValueError, match="action"):
        CategorySpec(id="broken", order=99, folder_name="坏动作", action="unknown")
    with pytest.raises(ValueError, match="folder_name"):
        CategorySpec(id="broken", order=99, folder_name="../bad")
    with pytest.raises(UnknownCategoryError) as error:
        category_spec("not-a-category")
    assert error.value.category == "not-a-category"
    assert "not-a-category" in str(error.value)
