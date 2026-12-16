from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.library import LibraryError
from media_library.tagging import (
    TAG_KIND_SOURCE,
    TAG_KINDS,
    TagError,
    TagService,
)


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _context_with_items(tmp_path: Path):
    context = bootstrap(tmp_path / "home", console_log=False)
    _write(context.paths.home / "游戏" / "Alpha" / "a.txt", b"a")
    _write(context.paths.home / "游戏" / "Beta" / "b.txt", b"b")
    _write(context.paths.home / "视频" / "Clip.mp4", b"clip")
    _write(context.paths.home / "音声" / "Sound.mp3", b"sound")
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    return context, items


def test_tag_kinds_match_dlsite_groups_and_validation(tmp_path: Path) -> None:
    assert TAG_KINDS == (
        "highlights",
        "situations",
        "play",
        "items",
        "characters",
        "appearance",
        "mania",
        "dlsite_genres",
    )
    assert list(TAG_KIND_SOURCE.values()) == [
        "こだわり/アピール",
        "シチュエーション/系統",
        "プレイ/えっち傾向",
        "アイテム/道具",
        "キャラクター/衣装",
        "外見/身体的特徴",
        "R-18G/マニア",
        "DLsite ジャンル",
    ]
    context = bootstrap(tmp_path / "home", console_log=False)
    service = TagService(context.database)
    assert service.list_tags() == []

    asmr = service.create_tag("  ASMR  ", "highlights", "#5AD5C6")
    assert asmr.name == "ASMR"
    assert asmr.kind == "highlights"
    assert asmr.color == "#5ad5c6"
    assert asmr.total_count == asmr.manual_count == asmr.metadata_count == 0
    ear = service.create_tag("耳かき", "situations", "#7fc8ff")
    maid = service.create_tag("メイド", "characters", "#e3a7d8")
    # DLsite kind order, then name; 耳かき sorts before ASMR casefold by code point.
    assert [tag.id for tag in service.list_tags()] == [asmr.id, ear.id, maid.id]

    with pytest.raises(TagError):
        service.create_tag("asmr", "highlights")
    with pytest.raises(TagError):
        service.create_tag("   ", "highlights")
    with pytest.raises(TagError):
        service.create_tag("x" * 41, "highlights")
    padded = "   " + "a" * 40 + "   "
    assert service.create_tag(padded, "highlights").name == "a" * 40
    with pytest.raises(TagError):
        service.create_tag("Bad Kind", "not-a-dlsite-kind")
    for color in ("#fff", "red", "5ad5c6", "#gggggg"):
        with pytest.raises(TagError):
            service.create_tag("Bad Color", "highlights", color)

    renamed = service.update_tag(asmr.id, name="ASMR / 音声", kind="items", color="#FF9EAA")
    assert renamed.name == "ASMR / 音声"
    assert renamed.kind == "items"
    assert renamed.color == "#ff9eaa"
    with pytest.raises(TagError):
        service.update_tag(asmr.id, name="耳かき")
    with pytest.raises(TagError):
        service.get_tag(99999)
    with pytest.raises(TagError):
        service.update_tag(99999, name="Missing")
    assert service.get_tag(asmr.id).name == "ASMR / 音声"


def test_manual_and_metadata_origins_stay_separate(tmp_path: Path) -> None:
    context, items = _context_with_items(tmp_path)
    service = context.tags
    alpha = items["Alpha"].id
    beta = items["Beta"].id
    asmr = service.create_tag("ASMR", "highlights")
    heal = service.create_tag("癒し", "highlights")
    ear = service.create_tag("耳かき", "situations")

    service.set_manual_tags(alpha, [asmr.id, heal.id])
    assert [(tag.name, tag.origins) for tag in service.tags_for_item(alpha)] == [
        ("ASMR", ("manual",)),
        ("癒し", ("manual",)),
    ]
    service.set_metadata_tags(alpha, [asmr.id, ear.id])
    by_name = {tag.name: tag for tag in service.tags_for_item(alpha)}
    assert by_name["ASMR"].origins == ("manual", "metadata")
    assert by_name["癒し"].origins == ("manual",)
    assert by_name["耳かき"].origins == ("metadata",)
    assert by_name["耳かき"].is_manual is False and by_name["耳かき"].is_metadata is True

    # A re-scrape replaces metadata links and never clears manual links.
    service.set_metadata_tags(alpha, [heal.id])
    by_name = {tag.name: tag for tag in service.tags_for_item(alpha)}
    assert set(by_name) == {"ASMR", "癒し"}
    assert by_name["ASMR"].origins == ("manual",)
    assert by_name["癒し"].origins == ("manual", "metadata")

    # Editing manual links never removes metadata links.
    service.set_manual_tags(alpha, [ear.id])
    by_name = {tag.name: tag for tag in service.tags_for_item(alpha)}
    assert set(by_name) == {"耳かき", "癒し"}
    assert by_name["耳かき"].origins == ("manual",)
    assert by_name["癒し"].origins == ("metadata",)

    assert service.add_tags_to_items([alpha, beta], [asmr.id]) == 2
    assert service.add_tags_to_items([alpha, beta], [asmr.id]) == 0
    assert service.tags_for_item(beta)[0].origins == ("manual",)
    assert service.remove_tags_from_items([alpha, beta], [asmr.id]) == 2
    assert service.tags_for_item(beta) == []
    assert service.remove_tags_from_items([alpha], [heal.id], origin="metadata") == 1
    assert [tag.name for tag in service.tags_for_item(alpha)] == ["耳かき"]

    tags = {tag.name: tag for tag in service.list_tags()}
    assert tags["ASMR"].manual_count == tags["ASMR"].metadata_count == 0
    assert tags["耳かき"].manual_count == 1 and tags["耳かき"].total_count == 1
    with pytest.raises(TagError):
        service.set_manual_tags(alpha, [99999])
    before = service.tags_for_item(alpha)
    with pytest.raises(TagError):
        service.set_manual_tags(alpha, [ear.id, 99999])
    assert service.tags_for_item(alpha) == before
    with pytest.raises(TagError):
        service.add_tags_to_items([99999], [ear.id])
    with pytest.raises(TagError):
        service.set_manual_tags(99999, [])
    with pytest.raises(TagError):
        service.add_tags_to_items([alpha], [ear.id], origin="unknown")


def test_merge_preserves_origins_and_deduplicates(tmp_path: Path) -> None:
    context, items = _context_with_items(tmp_path)
    service = context.tags
    source = service.create_tag("旧标签", "play", "#ff9eaa")
    target = service.create_tag("目标标签", "highlights", "#5ad5c6")
    other = service.create_tag("其他", "situations")
    a, b, c = items["Alpha"].id, items["Beta"].id, items["Clip.mp4"].id
    e = items["Sound.mp3"].id

    service.set_manual_tags(a, [source.id, target.id])
    service.set_metadata_tags(b, [source.id])
    service.set_manual_tags(c, [source.id])
    service.set_metadata_tags(c, [source.id])
    service.set_manual_tags(e, [target.id])
    service.set_metadata_tags(e, [source.id])

    result = service.merge_tags(source.id, target.id)
    assert (result.source_id, result.target_id) == (source.id, target.id)
    assert result.moved_manual == 1  # c; a's manual link already exists on target
    assert result.moved_metadata == 3  # b, c, e
    assert source.id not in {tag.id for tag in service.list_tags()}
    target_after = service.get_tag(target.id)
    assert (target_after.name, target_after.kind, target_after.color) == (
        "目标标签",
        "highlights",
        "#5ad5c6",
    )
    assert [(tag.name, tag.origins) for tag in service.tags_for_item(a)] == [
        ("目标标签", ("manual",))
    ]
    assert [(tag.name, tag.origins) for tag in service.tags_for_item(b)] == [
        ("目标标签", ("metadata",))
    ]
    assert [(tag.name, tag.origins) for tag in service.tags_for_item(c)] == [
        ("目标标签", ("manual", "metadata"))
    ]
    assert [(tag.name, tag.origins) for tag in service.tags_for_item(e)] == [
        ("目标标签", ("manual", "metadata"))
    ]
    assert target_after.total_count == 4
    assert target_after.manual_count == 3
    assert target_after.metadata_count == 3
    assert service.get_tag(other.id).name == "其他"

    second = service.create_tag("第二个旧标签", "play")
    service.set_manual_tags(a, [target.id, second.id])
    second_result = service.merge_tags(second.id, target.id)
    assert second_result.moved_manual == 0
    with pytest.raises(TagError):
        service.merge_tags(target.id, target.id)
    with pytest.raises(TagError):
        service.merge_tags(99999, target.id)


def test_delete_tag_removes_links_but_never_items(tmp_path: Path) -> None:
    context, items = _context_with_items(tmp_path)
    service = context.tags
    tag = service.create_tag("待删除", "items")
    keep = service.create_tag("保留", "items")
    alpha = items["Alpha"].id
    service.set_manual_tags(alpha, [tag.id, keep.id])
    service.delete_tag(tag.id)
    assert context.library.list_items("all")
    assert [item.name for item in service.tags_for_item(alpha)] == ["保留"]
    assert service.get_tag(keep.id).manual_count == 1
    with pytest.raises(TagError):
        service.delete_tag(tag.id)
    with pytest.raises(sqlite3.IntegrityError):
        with closing(context.database.connect()) as connection:
            connection.execute(
                """
                INSERT INTO tags (name, name_key, kind, color, created_at, updated_at)
                VALUES ('bad', 'bad', 'not-a-kind', '#5ad5c6', 'now', 'now')
                """
            )


def test_library_list_items_filters_by_tags_with_any_all_category_and_search(
    tmp_path: Path,
) -> None:
    context, items = _context_with_items(tmp_path)
    service = context.tags
    asmr = service.create_tag("ASMR", "highlights")
    ear = service.create_tag("耳かき", "situations")
    alpha, beta = items["Alpha"].id, items["Beta"].id
    clip, sound = items["Clip.mp4"].id, items["Sound.mp3"].id
    service.set_manual_tags(alpha, [asmr.id, ear.id])
    service.set_manual_tags(beta, [asmr.id])
    service.set_manual_tags(clip, [ear.id])
    service.set_metadata_tags(sound, [asmr.id])

    def names(*args, **kwargs) -> list[str]:
        return [item.name for item in context.library.list_items(*args, **kwargs)]

    assert names("all", tag_ids=[asmr.id]) == ["Alpha", "Beta", "Sound.mp3"]
    assert names("games", tag_ids=[asmr.id]) == ["Alpha", "Beta"]
    assert names("all", tag_ids=[asmr.id, ear.id]) == [
        "Alpha",
        "Beta",
        "Clip.mp4",
        "Sound.mp3",
    ]
    assert names("all", tag_ids=[asmr.id, ear.id], tag_match="all") == ["Alpha"]
    assert names("all", tag_ids=[asmr.id], tag_match="all") == [
        "Alpha",
        "Beta",
        "Sound.mp3",
    ]
    assert names("all", "alpha", tag_ids=[ear.id]) == ["Alpha"]
    assert names("games", "beta", tag_ids=[ear.id]) == []
    assert names("all", "sound", tag_ids=[asmr.id]) == ["Sound.mp3"]
    assert names("all", tag_ids=[99999]) == []
    with pytest.raises(LibraryError):
        context.library.list_items("all", tag_ids=[asmr.id], tag_match="invalid")
    with pytest.raises(LibraryError):
        context.library.list_items("mystery", tag_ids=[asmr.id])

    # Removing a metadata link through a re-scrape must not affect manual links.
    service.set_metadata_tags(sound, [])
    assert names("all", tag_ids=[asmr.id]) == ["Alpha", "Beta"]


def test_save_tag_with_aliases_rolls_back_on_alias_conflict(tmp_path: Path) -> None:
    context, _items = _context_with_items(tmp_path)
    service = context.tags
    other = service.create_tag("Other", "highlights")
    service.add_tag_alias(other.id, "taken")

    with pytest.raises(TagError) as excinfo:
        service.save_tag(None, name="Fresh", kind="highlights", aliases=["ok", "taken"])
    assert excinfo.value.code == "tag.error.alias_duplicate"
    assert [tag.name for tag in service.list_tags()] == ["Other"]

    target = service.create_tag("Target", "highlights")
    with pytest.raises(TagError) as excinfo:
        service.save_tag(target.id, name="Renamed", kind="highlights", aliases=["taken"])
    assert excinfo.value.code == "tag.error.alias_duplicate"
    unchanged = service.get_tag(target.id)
    assert unchanged.name == "Target" and unchanged.aliases == ()

    saved = service.save_tag(
        target.id,
        name="Target",
        kind="highlights",
        color="#7fc8ff",
        aliases=["Alias A", "alias b", "ALIAS A"],
    )
    assert saved.color == "#7fc8ff"
    assert saved.aliases == ("Alias A", "alias b")
