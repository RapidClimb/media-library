from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from PIL import Image

from media_library.app import bootstrap
from media_library.bookmarks import BookmarkError, normalize_bookmark_url
from media_library.library import LibraryError
from media_library.tagging import TagError


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_bookmark_url_and_field_validation(tmp_path: Path) -> None:
    assert normalize_bookmark_url(" example.com/path ") == "https://example.com/path"
    assert normalize_bookmark_url("http://Example.com:8080/a") == "http://Example.com:8080/a"
    assert normalize_bookmark_url("https://example.com/?q=1") == "https://example.com/?q=1"
    assert normalize_bookmark_url("https:example.com/path") == "https://example.com/path"
    assert (
        normalize_bookmark_url("example.com/search?q=https://x")
        == "https://example.com/search?q=https://x"
    )
    assert normalize_bookmark_url("localhost:8000/a") == "https://localhost:8000/a"
    assert normalize_bookmark_url("example.com:8080/a") == "https://example.com:8080/a"
    for raw in (
        "",
        "   ",
        "javascript:alert(1)",
        "file:///C:/secret.txt",
        "data:text/plain,hello",
        "ftp://example.com/file",
        "https://example.com/a b",
        "https://",
        "http://",
    ):
        with pytest.raises(BookmarkError):
            normalize_bookmark_url(raw)
    with pytest.raises(BookmarkError) as error:
        normalize_bookmark_url("https://example.com/" + "a" * 2000)
    assert error.value.code == "bookmark.error.url_too_long"

    context = bootstrap(tmp_path / "home", console_log=False)
    service = context.bookmarks
    bookmark = service.create_bookmark("example.com/page")
    assert bookmark.url == "https://example.com/page"
    assert bookmark.title == "example.com"
    assert bookmark.description == ""
    assert bookmark.icon_filename is None
    assert bookmark.favorite is False
    assert bookmark.tags == ()
    assert bookmark.created_at and bookmark.updated_at

    with pytest.raises(BookmarkError) as error:
        service.create_bookmark("https://example.com", "x" * 201)
    assert error.value.code == "bookmark.error.title_too_long"
    with pytest.raises(BookmarkError) as error:
        service.create_bookmark("https://example.com", "Title", "x" * 4001)
    assert error.value.code == "bookmark.error.description_too_long"
    with pytest.raises(BookmarkError):
        service.create_bookmark("https://example.com", "Title", "", icon_filename="../evil.png")
    with pytest.raises(BookmarkError):
        service.get_bookmark(99999)
    assert len(service.list_bookmarks()) == 1


def test_bookmark_and_tags_are_saved_in_one_transaction(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    service = context.bookmarks
    tag = context.tags.create_tag("ASMR", "highlights")
    with pytest.raises(TagError):
        service.create_bookmark(
            "https://example.com/atomic",
            "Must not persist",
            tag_ids=[99999],
        )
    assert service.list_bookmarks() == []

    bookmark = service.create_bookmark(
        "https://example.com/atomic",
        "Original title",
        tag_ids=[tag.id],
    )
    assert [item.name for item in bookmark.tags] == ["ASMR"]
    with pytest.raises(TagError):
        service.update_bookmark(
            bookmark.id,
            url="https://example.com/changed",
            title="Must not partially persist",
            description="changed",
            icon_filename=None,
            tag_ids=[99999],
        )
    unchanged = service.get_bookmark(bookmark.id)
    assert unchanged.title == "Original title"
    assert unchanged.url == "https://example.com/atomic"
    assert [item.name for item in unchanged.tags] == ["ASMR"]
    cleared = service.update_bookmark(
        bookmark.id,
        url="https://example.com/atomic",
        title="Updated title",
        description="",
        icon_filename=None,
        tag_ids=[],
    )
    assert cleared.title == "Updated title"
    assert cleared.tags == ()


def test_bookmark_crud_search_tags_favorites_and_sorts(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    service = context.bookmarks
    tags = context.tags
    asmr = tags.create_tag("ASMR", "highlights")
    heal = tags.create_tag("癒し", "highlights")
    ear = tags.create_tag("耳かき", "situations")

    one = service.create_bookmark("https://example.com/one", "Alpha site", "first description")
    two = service.create_bookmark("example.org/two", "Beta site", "second description")
    three = service.create_bookmark(
        "https://example.net/three", "Gamma site", "third description", favorite=True
    )
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE bookmarks SET created_at = ?, updated_at = ? WHERE id = ?",
            ("2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00", one.id),
        )
        connection.execute(
            "UPDATE bookmarks SET created_at = ?, updated_at = ? WHERE id = ?",
            ("2026-01-03T00:00:00+00:00", "2026-01-02T00:00:00+00:00", two.id),
        )
        connection.execute(
            "UPDATE bookmarks SET created_at = ?, updated_at = ? WHERE id = ?",
            ("2026-01-02T00:00:00+00:00", "2026-01-04T00:00:00+00:00", three.id),
        )
        connection.commit()
    tags.set_bookmark_tags(one.id, [asmr.id, ear.id])
    tags.set_bookmark_tags(two.id, [asmr.id])
    tags.set_bookmark_tags(three.id, [ear.id])

    def ids(**kwargs) -> list[int]:
        return [item.id for item in service.list_bookmarks(**kwargs)]

    assert ids() == [two.id, three.id, one.id]  # newest first by default
    assert ids(sort="recent") == [two.id, three.id, one.id]
    assert ids(sort="title") == [one.id, two.id, three.id]
    assert ids(sort="modified") == [three.id, two.id, one.id]
    assert ids(sort="favorite_first") == [three.id, one.id, two.id]
    assert ids(query="beta") == [two.id]
    assert ids(query="example.net") == [three.id]
    assert ids(query="second description") == [two.id]
    assert ids(query="%") == []
    assert ids(favorites_only=True) == [three.id]
    assert ids(tag_ids=[asmr.id]) == [two.id, one.id]
    assert ids(tag_ids=[asmr.id, ear.id], tag_match="any") == [two.id, three.id, one.id]
    assert ids(tag_ids=[asmr.id, ear.id], tag_match="all") == [one.id]
    assert ids(tag_ids=[asmr.id], tag_match="all", favorites_only=False) == [two.id, one.id]
    assert ids(query="site", tag_ids=[ear.id], sort="title") == [one.id, three.id]
    assert ids(tag_ids=[99999]) == []
    with pytest.raises(BookmarkError):
        service.list_bookmarks(sort="size")
    with pytest.raises(BookmarkError):
        service.list_bookmarks(tag_ids=[asmr.id], tag_match="nope")

    by_id = {item.id: item for item in service.list_bookmarks()}
    assert [tag.name for tag in by_id[one.id].tags] == ["ASMR", "耳かき"]
    assert by_id[one.id].tags[0].origins == ("manual",)
    assert by_id[three.id].favorite is True

    counts = {tag.id: tag for tag in tags.list_tags()}
    assert counts[asmr.id].bookmark_count == 2
    assert counts[ear.id].bookmark_count == 2
    assert counts[heal.id].bookmark_count == 0
    assert counts[asmr.id].usage_count == 2

    updated = service.update_bookmark(
        one.id,
        url="https://example.com/one-new",
        title="Alpha updated",
        description="changed",
        icon_filename=None,
        favorite=True,
    )
    assert updated.url.endswith("/one-new")
    assert updated.title == "Alpha updated"
    assert updated.favorite is True
    assert updated.tags == by_id[one.id].tags
    service.set_favorite(one.id, False)
    assert service.get_bookmark(one.id).favorite is False

    # Merge also moves and de-duplicates bookmark tags while keeping item links intact.
    _write(context.paths.home / "游戏" / "GameOne" / "a.txt", b"a")
    context.library.scan()
    game = context.library.list_items("games")[0]
    tags.set_manual_tags(game.id, [ear.id])
    result = tags.merge_tags(ear.id, asmr.id)
    assert result.moved_bookmark_links == 1  # three; one already has ASMR
    assert result.moved_manual == 1
    remaining = {tag.name: tag for tag in tags.list_tags()}
    assert "耳かき" not in remaining
    assert [tag.name for tag in service.get_bookmark(one.id).tags] == ["ASMR"]
    assert [tag.name for tag in service.get_bookmark(two.id).tags] == ["ASMR"]
    assert [tag.name for tag in service.get_bookmark(three.id).tags] == ["ASMR"]
    assert remaining["ASMR"].bookmark_count == 3
    assert remaining["ASMR"].usage_count == 4  # one game + three bookmarks

    tags.delete_tag(heal.id)
    tags.delete_tag(asmr.id)
    assert service.get_bookmark(one.id).tags == ()
    assert service.get_bookmark(two.id).tags == ()
    assert service.get_bookmark(three.id).tags == ()
    service.delete_bookmark(two.id)
    assert ids() == [three.id, one.id]
    with pytest.raises(BookmarkError):
        service.delete_bookmark(two.id)
    with pytest.raises(LibraryError):
        context.library.set_favorite(99999, True)
    with pytest.raises(BookmarkError):
        service.set_favorite(99999, True)


def test_bookmark_icons_are_normalized_local_pngs_and_cleaned(tmp_path: Path, monkeypatch) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    service = context.bookmarks
    source_one = tmp_path / "big.png"
    Image.new("RGBA", (300, 120), (10, 150, 200, 255)).save(source_one)
    source_two = tmp_path / "other.jpg"
    Image.new("RGB", (64, 64), (200, 80, 40)).save(source_two)

    filename_one = service.import_icon(source_one)
    filename_two = service.import_icon(source_two)
    assert filename_one.endswith(".png") and filename_two.endswith(".png")
    icon_one = service.icon_path(filename_one)
    assert icon_one is not None and icon_one.is_file()
    assert icon_one.parent == context.paths.data_dir / "bookmark_icons"
    with Image.open(icon_one) as image:
        assert max(image.size) <= 96
        assert image.format == "PNG"
    bookmark = service.create_bookmark(
        "https://example.com/icon", "Icon site", icon_filename=filename_one
    )
    assert bookmark.icon_filename == filename_one
    assert service.get_bookmark(bookmark.id).icon_filename == filename_one

    updated = service.update_bookmark(
        bookmark.id,
        url=bookmark.url,
        title=bookmark.title,
        description="with second icon",
        icon_filename=filename_two,
    )
    assert updated.icon_filename == filename_two
    assert not icon_one.exists()
    assert service.icon_path(filename_two).is_file()
    cleared = service.update_bookmark(
        bookmark.id,
        url=bookmark.url,
        title=bookmark.title,
        description="",
        icon_filename=None,
    )
    assert cleared.icon_filename is None
    assert not service.icon_path(filename_two).exists()

    filename_three = service.import_icon(source_one)
    bookmark = service.update_bookmark(
        bookmark.id,
        url=bookmark.url,
        title=bookmark.title,
        description="",
        icon_filename=filename_three,
    )
    assert bookmark.icon_filename == filename_three
    service.delete_bookmark(bookmark.id)
    assert not service.icon_path(filename_three).exists()

    bad = tmp_path / "not-image.png"
    bad.write_text("not an image", encoding="utf-8")
    with pytest.raises(BookmarkError) as error:
        service.import_icon(bad)
    assert error.value.code == "bookmark.error.icon_invalid"
    with pytest.raises(BookmarkError):
        service.import_icon(tmp_path / "missing.png")
    assert service.icon_path("../evil.png") is None

    from media_library import image_decode

    with monkeypatch.context() as patched:
        # The icon decodes in the isolated worker; the shared pixel budget is
        # forwarded to it, so a tiny monkeypatched limit rejects 300x120 input.
        patched.setattr(image_decode, "MAX_IMAGE_PIXELS", 100)
        with pytest.raises(BookmarkError) as error:
            service.import_icon(source_one)
        assert error.value.code == "bookmark.error.icon_invalid"


def test_library_favorites_filter_and_sorting(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    _write(context.paths.home / "游戏" / "Alpha" / "a.txt", b"a")
    _write(context.paths.home / "游戏" / "Beta" / "b.txt", b"b")
    _write(context.paths.home / "视频" / "Clip.mp4", b"12345")
    _write(context.paths.home / "视频" / "Zed.mp4", b"1234567890")
    context.library.scan()
    items = {item.name: item for item in context.library.list_items("all")}
    context.library.set_favorite(items["Alpha"].id, True)
    context.library.set_favorite(items["Clip.mp4"].id, True)
    with closing(context.database.connect()) as connection:
        for name, indexed_at, modified_ns in (
            ("Alpha", "2026-01-01T00:00:00+00:00", 100),
            ("Beta", "2026-01-04T00:00:00+00:00", 400),
            ("Clip.mp4", "2026-01-02T00:00:00+00:00", 200),
            ("Zed.mp4", "2026-01-03T00:00:00+00:00", 300),
        ):
            connection.execute(
                "UPDATE library_items SET indexed_at = ?, modified_ns = ? WHERE id = ?",
                (indexed_at, modified_ns, items[name].id),
            )
        connection.commit()

    def names(**kwargs) -> list[str]:
        return [item.name for item in context.library.list_items("all", **kwargs)]

    assert names() == ["Alpha", "Beta", "Clip.mp4", "Zed.mp4"]
    assert names(sort="title") == ["Alpha", "Beta", "Clip.mp4", "Zed.mp4"]
    assert names(sort="title", favorites_only=True) == ["Alpha", "Clip.mp4"]
    assert names(sort="recent") == ["Beta", "Zed.mp4", "Clip.mp4", "Alpha"]
    assert names(sort="modified") == ["Beta", "Zed.mp4", "Clip.mp4", "Alpha"]
    assert names(sort="size") == ["Zed.mp4", "Clip.mp4", "Alpha", "Beta"]
    assert names(sort="favorite_first") == ["Alpha", "Clip.mp4", "Beta", "Zed.mp4"]
    assert [
        item.name for item in context.library.list_items("games", sort="title", favorites_only=True)
    ] == ["Alpha"]
    with pytest.raises(LibraryError):
        context.library.list_items("all", sort="unknown")

    favorites = {item.name: item.is_favorite for item in context.library.list_items("all")}
    assert favorites == {"Alpha": True, "Beta": False, "Clip.mp4": True, "Zed.mp4": False}
    context.library.scan()
    favorites_after_scan = {
        item.name: item.is_favorite for item in context.library.list_items("all")
    }
    assert favorites_after_scan == favorites
    assert context.library.set_favorite(items["Beta"].id, True) is True
    assert context.library.list_items("all", favorites_only=True)[0].name in {
        "Alpha",
        "Beta",
        "Clip.mp4",
    }
