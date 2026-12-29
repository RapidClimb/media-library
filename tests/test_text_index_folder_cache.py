from pathlib import Path

import media_library.text_index as text_index_module
from media_library.app import bootstrap


def test_folder_listing_cache_reused_until_nested_membership_changes(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    folder = home / "视频" / "剧集"
    nested = folder / "Season 1"
    nested.mkdir(parents=True)
    episode = nested / "episode.txt"
    episode.write_text("lantern episode body", encoding="utf-8")
    context = bootstrap(home, console_log=False)
    assert context.library.scan().error_count == 0
    index = context.text_index
    assert index.refresh().indexed == 1

    walks: list[str] = []
    original_walk = text_index_module.walk_without_links

    def counting_walk(path, **kwargs):
        walks.append(str(path))
        return original_walk(path, **kwargs)

    monkeypatch.setattr(text_index_module, "walk_without_links", counting_walk)

    unchanged = index.refresh()
    assert (unchanged.indexed, unchanged.unchanged) == (0, 1)
    assert walks == []

    episode.write_text("lantern episode body with a longer revision", encoding="utf-8")
    modified = index.refresh()
    assert (modified.indexed, modified.unchanged) == (1, 0)
    assert walks == []
    assert [hit.relative_path for hit in index.search_hits("revision")] == ["Season 1/episode.txt"]

    added = nested / "added.txt"
    added.write_text("nested comet addition", encoding="utf-8")
    located = index.refresh()
    assert (located.indexed, located.unchanged) == (1, 1)
    assert walks == [str(folder)]
    assert [hit.relative_path for hit in index.search_hits("comet")] == ["Season 1/added.txt"]

    renamed = nested / "renamed.txt"
    added.rename(renamed)
    moved = index.refresh()
    assert (moved.indexed, moved.unchanged, moved.removed) == (1, 1, 1)
    assert walks == [str(folder), str(folder)]
    assert [hit.relative_path for hit in index.search_hits("comet")] == ["Season 1/renamed.txt"]

    renamed.unlink()
    deleted = index.refresh()
    assert (deleted.indexed, deleted.unchanged, deleted.removed) == (0, 1, 1)
    assert walks == [str(folder), str(folder), str(folder)]
    assert index.search_hits("comet") == []
