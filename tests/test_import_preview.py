"""Tests for the read-only import preview and confirmed import (M7)."""

from __future__ import annotations

import os
import shutil
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library import import_discovery as import_discovery_module
from media_library.database import Database
from media_library.games import GameService
from media_library.import_preview import (
    ENGINE_ELECTRON,
    ENGINE_GAMEMAKER,
    ENGINE_RENPY,
    ENGINE_RPG_MAKER_MV_MZ,
    ENGINE_RPGMAKER,
    ENGINE_UNITY,
    ENGINE_UNKNOWN,
    ENGINE_UNREAL,
    GameCandidate,
    ImportCandidate,
    ImportCommitResult,
    ImportFailure,
    ImportPreview,
    ImportPreviewCancelled,
    ImportPreviewError,
    RootProposal,
    apply_import,
    preview_import,
)
from media_library.library import LibraryError, LibraryService
from media_library.paths import AppPaths


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _mkdir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _make_library(tmp_path: Path, resolver_class) -> SimpleNamespace:
    volume = tmp_path / "volume"
    volume.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 25
    resolver = resolver_class({"VOL1": volume, "LOCAL1": tmp_path})
    library = LibraryService(database, paths, resolver)
    return SimpleNamespace(
        library=library,
        database=database,
        resolver=resolver,
        volume=volume,
        paths=paths,
    )


def _table_counts(database: Database) -> dict[str, int]:
    tables = ("library_roots", "library_items", "root_scan_rules", "game_targets")
    with closing(database.connect()) as connection:
        return {
            table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }


def _zero_state() -> dict[str, int]:
    return {
        table: 0 for table in ("library_roots", "library_items", "root_scan_rules", "game_targets")
    }


def _by_name(candidates) -> dict[str, ImportCandidate]:
    return {candidate.name: candidate for candidate in candidates}


# --------------------------------------------------------------------------- root proposals
def test_containers_become_root_proposals_with_candidate_game_folders(
    tmp_path: Path, resolver_class
) -> None:
    library_state = _make_library(tmp_path, resolver_class)
    library = library_state.library
    source = tmp_path / "imports"
    _write(source / "typeA" / "Alpha" / "Alpha.exe")
    _write(source / "typeA" / "Alpha" / "readme.txt")
    _write(source / "typeA" / "Beta" / "Beta.exe")
    _write(source / "typeB" / "Gamma" / "Launch.exe")
    _write(source / "tools" / "readme.txt")

    preview = preview_import(source, "games", library)

    assert isinstance(preview, ImportPreview)
    assert preview.source_dir == source.resolve()
    assert preview.category == "games"
    assert preview.container_depth == 1
    assert preview.root_count == 2
    assert preview.new_root_count == 2
    assert preview.existing_root_count == 0
    assert preview.root_paths == ((source / "typeA").resolve(), (source / "typeB").resolve())
    assert preview.candidate_count == preview.total_candidates == 3
    assert preview.new_candidate_count == 3
    assert preview.existing_candidate_count == 0

    type_a, type_b = preview.roots
    assert isinstance(type_a, RootProposal)
    assert type_a.category == "games"
    assert type_a.existing is False
    assert type_a.existing_root_id is None
    assert type_a.container_depth == 1
    assert type_a.candidate_count == 2
    assert type_a.new_candidate_count == 2
    assert type_a.existing_candidate_count == 0
    assert [candidate.name for candidate in type_a.candidates] == ["Alpha", "Beta"]
    assert [candidate.name for candidate in type_b.candidates] == ["Gamma"]

    alpha = type_a.candidates[0]
    assert isinstance(alpha, ImportCandidate)
    assert GameCandidate is ImportCandidate
    assert alpha.path == source / "typeA" / "Alpha"
    assert alpha.relative_path == "Alpha"
    assert alpha.kind == "folder"
    assert alpha.engine == ENGINE_UNKNOWN
    assert alpha.engine_markers == ()
    assert alpha.exe_candidates == (alpha.path / "Alpha.exe",)
    assert alpha.suggested_exe == alpha.path / "Alpha.exe"
    assert alpha.needs_exe_choice is False
    assert alpha.excluded_exes == ()
    assert alpha.existing is False
    assert alpha.existing_item_id is None
    assert alpha.status == "ready"
    assert alpha.has_exe_candidates is True

    # A string source path is accepted and yields the same proposals.
    assert preview_import(str(source), "games", library).root_paths == preview.root_paths

    # Preview is strictly read-only.
    assert _table_counts(library_state.database) == _zero_state()
    assert library.list_roots() == []


def test_source_itself_is_a_root_when_it_directly_contains_game_folders(
    tmp_path: Path, resolver_class
) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "collection"
    _write(source / "Game One" / "game.exe")
    _write(source / "Game Two" / "main.exe")
    _mkdir(source / "Game Two" / "data")

    preview = preview_import(source, "games", library)

    assert preview.roots == (
        RootProposal(
            path=source.resolve(),
            category="games",
            existing_root_id=None,
            candidates=preview.roots[0].candidates,
            container_depth=0,
        ),
    )
    assert preview.root_count == 1
    assert preview.root_paths == (source.resolve(),)
    assert [candidate.name for candidate in preview.roots[0].candidates] == ["Game One", "Game Two"]
    assert preview.candidate_count == 2


def test_candidate_folders_do_not_include_helpers_or_deep_only_executables(
    tmp_path: Path, resolver_class
) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "collection"
    source.mkdir()
    _write(source / "Single" / "Single.exe")
    _write(source / "Multi" / "Start.exe")
    _write(source / "Multi" / "Config.exe")
    _write(source / "Multi" / "readme.txt")
    _mkdir(source / "MarkerOnly")
    _write(source / "MarkerOnly" / "UnityPlayer.dll")
    _write(source / "DeepOnly" / "bin" / "deep.exe")
    _mkdir(source / "NoFiles")
    _write(source / "HelpersOnly" / "unins000.exe")
    _write(source / "HelpersOnly" / "UnityCrashHandler64.exe")

    preview = preview_import(source, "games", library)

    by_name = _by_name(preview.roots[0].candidates)
    assert set(by_name) == {"MarkerOnly", "Multi", "Single"}
    assert [candidate.name for candidate in preview.roots[0].candidates] == [
        "MarkerOnly",
        "Multi",
        "Single",
    ]

    single = by_name["Single"]
    assert single.exe_candidates == (source / "Single" / "Single.exe",)
    assert single.suggested_exe == source / "Single" / "Single.exe"
    assert single.needs_exe_choice is False
    assert single.status == "ready"

    multi = by_name["Multi"]
    assert [path.name for path in multi.exe_candidates] == ["Start.exe", "Config.exe"]
    # The ranked suggestion is always populated; multiple candidates still
    # require an explicit decision in the preview dialog.
    assert multi.suggested_exe == source / "Multi" / "Start.exe"
    assert multi.suggested_exe_reasons == ("generic_launch",)
    assert multi.exe_scores[0] >= multi.exe_scores[1]
    assert multi.needs_exe_choice is True
    assert multi.status == "needs_exe_choice"
    assert multi.has_exe_candidates is True

    marker_only = by_name["MarkerOnly"]
    assert marker_only.engine == ENGINE_UNITY
    assert marker_only.exe_candidates == ()
    assert marker_only.suggested_exe is None
    assert marker_only.needs_exe_choice is False
    assert marker_only.has_exe_candidates is False
    assert marker_only.status == "no_exe"

    assert preview.needs_exe_choice_count == 1
    assert preview.no_exe_count == 1


# --------------------------------------------------------------------------- engine detection
def _engine_fixture(source: Path) -> Path:
    """A source whose direct children are all candidate game folders."""
    source.mkdir(parents=True, exist_ok=True)

    def game(name: str) -> Path:
        folder = source / name
        folder.mkdir()
        _write(folder / "Game.exe")
        return folder

    folder = game("Unity Player")
    _write(folder / "UnityPlayer.dll")
    folder = game("Unity Assembly")
    _write(folder / "GameAssembly.dll")
    folder = game("Renpy Folder")
    _mkdir(folder / "renpy")
    folder = game("Renpy Game Archive")
    _write(folder / "game" / "data.rpa")
    folder = game("Renpy Top Archive")
    _write(folder / "archive.rpa")
    folder = game("MV Game")
    _write(folder / "www" / "data" / "System.json", b"{}")
    folder = game("MZ Game")
    _write(folder / "data" / "System.json", b"{}")
    folder = game("Electron Game")
    _write(folder / "resources" / "app.asar", b"asar")
    folder = game("Unreal Child Paks")
    _write(folder / "MyGame" / "Content" / "Paks" / "pakchunk0.pak")
    folder = game("Unreal Top Paks")
    _write(folder / "Content" / "Paks" / "pakchunk0.pak")
    folder = game("Unreal Pak File")
    _write(folder / "data.pak")
    folder = game("RPG Maker DLL")
    _write(folder / "RGSS300.dll")
    folder = game("RPG Maker Archive")
    _write(folder / "Data.rgss3a")
    folder = game("GameMaker Game")
    _write(folder / "data.win")
    folder = game("Mystery Game")
    _mkdir(folder / "data")
    return source


def test_engine_markers_are_detected_with_lightweight_evidence(
    tmp_path: Path, resolver_class
) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = _engine_fixture(tmp_path / "collection")

    preview = preview_import(source, "games", library)
    assert preview.root_paths == (source.resolve(),)
    candidates = _by_name(preview.roots[0].candidates)

    expected_engines = {
        "Unity Player": ENGINE_UNITY,
        "Unity Assembly": ENGINE_UNITY,
        "Renpy Folder": ENGINE_RENPY,
        "Renpy Game Archive": ENGINE_RENPY,
        "Renpy Top Archive": ENGINE_RENPY,
        "MV Game": ENGINE_RPG_MAKER_MV_MZ,
        "MZ Game": ENGINE_RPG_MAKER_MV_MZ,
        "Electron Game": ENGINE_ELECTRON,
        "Unreal Child Paks": ENGINE_UNREAL,
        "Unreal Top Paks": ENGINE_UNREAL,
        "Unreal Pak File": ENGINE_UNREAL,
        "RPG Maker DLL": ENGINE_RPGMAKER,
        "RPG Maker Archive": ENGINE_RPGMAKER,
        "GameMaker Game": ENGINE_GAMEMAKER,
        "Mystery Game": ENGINE_UNKNOWN,
    }
    assert {name: candidate.engine for name, candidate in candidates.items()} == expected_engines
    assert preview.candidate_count == len(expected_engines)

    assert candidates["Unity Player"].engine_markers == ("UnityPlayer.dll",)
    assert candidates["Unity Assembly"].engine_markers == ("GameAssembly.dll",)
    assert "renpy/" in candidates["Renpy Folder"].engine_markers
    assert candidates["Renpy Game Archive"].engine_markers == ("game/data.rpa",)
    assert candidates["Renpy Top Archive"].engine_markers == ("archive.rpa",)
    assert candidates["MV Game"].engine_markers == ("www/data/System.json",)
    assert candidates["MZ Game"].engine_markers == ("data/System.json",)
    assert candidates["Electron Game"].engine_markers == ("resources/app.asar",)
    assert candidates["Unreal Top Paks"].engine_markers == ("Content/Paks",)
    assert candidates["Unreal Child Paks"].engine_markers == ("MyGame/Content/Paks",)
    assert candidates["Unreal Pak File"].engine_markers == ("data.pak",)
    assert candidates["RPG Maker DLL"].engine_markers == ("RGSS300.dll",)
    assert candidates["RPG Maker Archive"].engine_markers == ("Data.rgss3a",)
    assert candidates["GameMaker Game"].engine_markers == ("data.win",)
    assert candidates["Mystery Game"].engine_markers == ()

    # Engine markers do not replace executables when a real one exists.
    for candidate in candidates.values():
        assert candidate.exe_candidates == (candidate.path / "Game.exe",)
        assert candidate.suggested_exe == candidate.path / "Game.exe"
        assert candidate.needs_exe_choice is False

    # Marker-only folders (no executable at all) are still candidates.
    marker_only = tmp_path / "marker_only"
    _write(marker_only / "Renpy Only" / "game" / "script.rpa")
    _write(marker_only / "Unity Only" / "UnityPlayer.dll")
    _write(marker_only / "Electron Only" / "resources" / "app.asar")
    _write(marker_only / "RPG Only" / "RGSS202E.dll")
    _write(marker_only / "GMS Only" / "data.win")
    _write(marker_only / "Unreal Only" / "Game" / "Content" / "Paks" / "x.pak")
    _write(marker_only / "MV Only" / "www" / "data" / "System.json", b"{}")
    _write(marker_only / "Empty" / "readme.txt")
    marker_preview = preview_import(marker_only, "games", library)
    marker_candidates = _by_name(marker_preview.roots[0].candidates)
    assert set(marker_candidates) == {
        "Renpy Only",
        "Unity Only",
        "Electron Only",
        "RPG Only",
        "GMS Only",
        "Unreal Only",
        "MV Only",
    }
    assert marker_candidates["Renpy Only"].engine == ENGINE_RENPY
    assert marker_candidates["Electron Only"].engine == ENGINE_ELECTRON
    assert marker_candidates["Unreal Only"].engine == ENGINE_UNREAL
    assert marker_candidates["MV Only"].engine == ENGINE_RPG_MAKER_MV_MZ
    assert marker_preview.no_exe_count == 7
    assert marker_preview.needs_exe_choice_count == 0
    for candidate in marker_candidates.values():
        assert candidate.exe_candidates == ()
        assert candidate.suggested_exe is None
        assert candidate.status == "no_exe"


def test_helpers_are_excluded_and_nw_exe_is_context_sensitive(
    tmp_path: Path, resolver_class
) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "collection"
    source.mkdir()
    game = source / "Toolbox Game"
    _write(game / "Game.exe")
    helper_names = [
        "unins000.exe",
        "uninstall.exe",
        "UnityCrashHandler64.exe",
        "crashreporter.exe",
        "crashhandler.exe",
        "crashpad_handler.exe",
        "setup.exe",
        "installer.exe",
        "redist.exe",
        "dxsetup.exe",
        "dxwebsetup.exe",
        "vcredist_x64.exe",
        "vc_redist.x64.exe",
        "notification_helper.exe",
        "zsync.exe",
        "zsyncmake.exe",
        "7z.exe",
        "7zFM.exe",
        "python.exe",
        "pythonw.exe",
        "chromedriver.exe",
        "nwjc.exe",
    ]
    for helper in helper_names:
        _write(game / helper)
    upper = source / "Upper Case"
    _write(upper / "UPPER.EXE")

    # Electron marker + only a runtime host: nw.exe is the launch candidate.
    nw_only = source / "NW Only"
    _write(nw_only / "nw.exe")
    _write(nw_only / "unins000.exe")
    _write(nw_only / "resources" / "app.asar", b"asar")
    # Electron marker + a real executable: nw.exe becomes a helper.
    nw_with_game = source / "NW With Game"
    _write(nw_with_game / "Game.exe")
    _write(nw_with_game / "nw.exe")
    _write(nw_with_game / "resources" / "app.asar", b"asar")
    # Runtime host without an Electron marker and without anything else: no candidate.
    _write(source / "NW No Marker" / "nw.exe")
    _write(source / "Only Helpers" / "unins000.exe")
    _write(source / "Only Helpers" / "UnityCrashHandler64.exe")
    # Electron marker only (e.g. unpacked resources/app).
    _write(source / "Electron Unpacked" / "resources" / "app" / "package.json", b"{}")

    preview = preview_import(source, "games", library)
    candidates = _by_name(preview.roots[0].candidates)
    assert set(candidates) == {
        "Electron Unpacked",
        "NW Only",
        "NW With Game",
        "Toolbox Game",
        "Upper Case",
    }

    toolbox = candidates["Toolbox Game"]
    assert [path.name for path in toolbox.exe_candidates] == ["Game.exe"]
    assert toolbox.suggested_exe == game / "Game.exe"
    assert toolbox.needs_exe_choice is False
    assert sorted(path.name for path in toolbox.excluded_exes) == sorted(helper_names)
    assert [path.name for path in candidates["Upper Case"].exe_candidates] == ["UPPER.EXE"]

    nw = candidates["NW Only"]
    assert nw.engine == ENGINE_ELECTRON
    assert [path.name for path in nw.exe_candidates] == ["nw.exe"]
    assert nw.suggested_exe == nw_only / "nw.exe"
    assert nw.needs_exe_choice is False
    assert [path.name for path in nw.excluded_exes] == ["unins000.exe"]

    nw_game = candidates["NW With Game"]
    assert [path.name for path in nw_game.exe_candidates] == ["Game.exe"]
    assert nw_game.suggested_exe == nw_with_game / "Game.exe"
    assert [path.name for path in nw_game.excluded_exes] == ["nw.exe"]

    unpacked = candidates["Electron Unpacked"]
    assert unpacked.engine == ENGINE_ELECTRON
    assert unpacked.exe_candidates == ()
    assert unpacked.suggested_exe is None
    assert unpacked.status == "no_exe"


# --------------------------------------------------------------------------- apply / selection
def _selection_fixture(source: Path) -> None:
    _write(source / "typeA" / "Alpha" / "Alpha.exe")
    _write(source / "typeA" / "Beta" / "Beta.exe")
    _write(source / "typeB" / "Gamma" / "Gamma.exe")
    _write(source / "typeB" / "Delta" / "data.win")
    _write(source / "typeC" / "Epsilon" / "Epsilon.exe")


def test_apply_only_imports_the_selected_roots(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    preview = preview_import(source, "games", library)
    assert [root.path.name for root in preview.roots] == ["typeA", "typeB", "typeC"]
    assert preview.candidate_count == 5

    type_b = preview.roots[1]
    result = apply_import(preview, [type_b.path], library)

    assert isinstance(result, ImportCommitResult)
    assert result.category == "games"
    assert result.selected_root_paths == (str(type_b.path),)
    assert result.skipped_root_paths == (
        str(preview.roots[0].path),
        str(preview.roots[2].path),
    )
    assert result.skipped_roots == 2
    assert result.added_roots == 1
    assert result.reused_roots == 0
    assert len(result.added_root_ids) == 1
    assert result.root_ids == result.added_root_ids
    assert result.reused_root_ids == ()
    assert result.failed_roots == 0
    assert result.failures == ()
    assert result.ok is True
    assert result.scanned_roots == 1

    roots = library.list_roots("games")
    assert [root.id for root in roots] == list(result.added_root_ids)
    assert roots[0].resolved_root == type_b.path.resolve()
    assert roots[0].category == "games"

    items = library.list_items("games")
    assert sorted(item.name for item in items) == ["Delta", "Gamma"]
    assert {item.root_id for item in items} == set(result.added_root_ids)
    assert result.added_items == 2
    assert set(result.added_item_ids) == {item.id for item in items}
    assert result.indexed_items == 2
    assert result.existing_items == 0
    assert result.scan_results[0].status == "scanned"
    assert result.scan_results[0].root_id == result.added_root_ids[0]
    assert "Delta" in [item.name for item in items]
    assert "Alpha" not in [item.name for item in items]
    assert "Epsilon" not in [item.name for item in items]

    counts = _table_counts(state.database)
    assert counts == {
        "library_roots": 1,
        "library_items": 2,
        "root_scan_rules": 1,
        "game_targets": 1,
    }
    # Only Gamma has a top-level executable; Delta relies on a GameMaker marker.
    assert result.game_actions_created == 1
    gamma = next(item for item in items if item.name == "Gamma")
    assert result.game_action_item_ids == (gamma.id,)
    actions = GameService(state.database).list_actions(gamma.id)
    assert len(actions) == 1 and actions[0].is_default is True
    assert actions[0].executable_relative_path == "Gamma.exe"
    rules = library.get_scan_rules(result.added_root_ids[0])
    assert rules.extra["import"]["category"] == "games"
    assert rules.extra["import"]["container_depth"] == 1


def test_empty_selection_writes_nothing(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    preview = preview_import(source, "games", library)

    result = apply_import(preview, [], library)

    assert result.selected_root_paths == ()
    assert result.skipped_root_paths == tuple(str(root.path) for root in preview.roots)
    assert result.skipped_roots == 3
    assert result.root_ids == ()
    assert result.added_root_ids == ()
    assert result.reused_root_ids == ()
    assert result.added_roots == 0
    assert result.added_items == 0
    assert result.existing_items == 0
    assert result.scan_results == ()
    assert result.failures == ()
    assert result.ok is True
    assert _table_counts(state.database) == _zero_state()
    assert library.list_roots() == []

    # An empty preview behaves the same way.
    empty_source = tmp_path / "empty"
    empty_source.mkdir()
    empty_preview = preview_import(empty_source, "games", library)
    assert empty_preview.roots == ()
    assert empty_preview.candidate_count == 0
    empty_result = apply_import(empty_preview, [], library)
    assert empty_result.root_ids == ()
    assert empty_result.skipped_root_paths == ()
    assert _table_counts(state.database) == _zero_state()


def test_repeated_preview_marks_existing_and_reapply_is_idempotent(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    first = preview_import(source, "games", library)
    type_a, type_b, type_c = first.roots

    first_result = apply_import(first, [type_a.path], library)
    assert first_result.added_roots == 1
    assert first_result.added_items == 2
    root_a_id = first_result.added_root_ids[0]
    items_after_first = library.list_items("games")
    item_ids = {item.name: item.id for item in items_after_first}

    second = preview_import(source, "games", library)
    assert second.root_count == 3
    assert second.new_root_count == 2
    assert second.existing_root_count == 1
    second_a, second_b, second_c = second.roots
    assert second_a.existing is True
    assert second_a.existing_root_id == root_a_id
    assert second_a.existing_candidate_count == 2
    assert second_a.new_candidate_count == 0
    assert {candidate.name: candidate.existing_item_id for candidate in second_a.candidates} == {
        "Alpha": item_ids["Alpha"],
        "Beta": item_ids["Beta"],
    }
    assert all(candidate.existing for candidate in second_a.candidates)
    assert all(candidate.status == "existing" for candidate in second_a.candidates)
    for fresh_root in (second_b, second_c):
        assert fresh_root.existing is False
        assert fresh_root.existing_root_id is None
        assert all(candidate.existing is False for candidate in fresh_root.candidates)
        assert all(candidate.existing_item_id is None for candidate in fresh_root.candidates)
    assert second.existing_candidate_count == 2
    assert second.new_candidate_count == 3
    assert _table_counts(state.database) == {
        "library_roots": 1,
        "library_items": 2,
        "root_scan_rules": 1,
        "game_targets": 2,
    }

    # Re-applying the *stale* first preview still resolves the current DB state.
    stale_result = apply_import(first, [type_a.path], library)
    assert stale_result.added_roots == 0
    assert stale_result.reused_roots == 1
    assert stale_result.reused_root_ids == (root_a_id,)
    assert stale_result.root_ids == (root_a_id,)
    assert stale_result.added_items == 0
    assert stale_result.existing_items == 2
    assert stale_result.skipped_root_paths == (str(type_b.path), str(type_c.path))
    assert stale_result.ok is True
    assert library.counts_by_category()["games"] == 2

    # Selecting the remaining roots adds only the new ones and refreshes existing ones.
    both_result = apply_import(second, [second_b.path, second_c.path, second_a.path], library)
    assert both_result.selected_root_paths == (
        str(type_a.path),
        str(type_b.path),
        str(type_c.path),
    )
    assert both_result.skipped_root_paths == ()
    assert both_result.added_roots == 2
    assert both_result.reused_roots == 1
    assert both_result.reused_root_ids == (root_a_id,)
    assert both_result.root_ids[0] == root_a_id
    assert len(both_result.root_ids) == 3
    assert both_result.added_items == 3
    assert both_result.existing_items == 2
    assert both_result.indexed_items == 5
    assert both_result.ok is True
    assert sorted(item.name for item in library.list_items("games")) == [
        "Alpha",
        "Beta",
        "Delta",
        "Epsilon",
        "Gamma",
    ]

    third = preview_import(source, "games", library)
    assert third.new_root_count == 0
    assert third.existing_root_count == 3
    assert third.new_candidate_count == 0
    assert third.existing_candidate_count == 5

    repeat = apply_import(third, third.root_paths, library)
    assert repeat.added_roots == 0
    assert repeat.reused_roots == 3
    assert repeat.added_items == 0
    assert repeat.existing_items == 5
    assert repeat.ok is True
    assert repeat.root_ids == both_result.root_ids
    assert library.counts_by_category()["games"] == 5
    counts = _table_counts(state.database)
    assert counts["library_roots"] == 3
    assert counts["library_items"] == 5
    assert counts["root_scan_rules"] == 3
    assert counts["game_targets"] == 4
    # Re-applying never duplicates default launch actions.
    assert repeat.game_actions_created == 0


def test_duplicate_selected_paths_are_deduplicated(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    preview = preview_import(source, "games", library)
    type_a = preview.roots[0]

    selected = [str(type_a.path), type_a.path]
    if os.name == "nt":
        selected.append(type_a.path.parent / type_a.path.name.swapcase())
    result = apply_import(preview, selected, library)

    assert result.added_roots == 1
    assert result.root_ids == result.added_root_ids
    assert len(library.list_roots("games")) == 1
    assert library.counts_by_category()["games"] == 2
    counts = _table_counts(state.database)
    assert counts["library_roots"] == 1
    assert counts["library_items"] == 2


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive path matching is Windows behaviour")
def test_existing_root_matching_is_case_insensitive_on_windows(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    preview = preview_import(source, "games", library)
    type_a = preview.roots[0]
    result = apply_import(preview, [type_a.path], library)
    root_id = result.added_root_ids[0]

    alias_source = source.parent / source.name.swapcase()
    assert str(alias_source) != str(source)
    alias_preview = preview_import(alias_source, "games", library)
    alias_a = next(root for root in alias_preview.roots if root.path.name.lower() == "typea")
    assert alias_a.existing is True
    assert alias_a.existing_root_id == root_id
    assert all(candidate.existing for candidate in alias_a.candidates)

    alias_root = alias_a.path.parent / alias_a.path.name.swapcase()
    replay = apply_import(alias_preview, [alias_root], library)
    assert replay.reused_root_ids == (root_id,)
    assert replay.added_roots == 0
    assert replay.added_items == 0
    assert library.counts_by_category()["games"] == 2


def test_existing_root_matching_respects_category(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "collection"
    _write(source / "Game One" / "game.exe")
    # Same folder registered as a different category must not make it existing for games.
    anime_root = library.add_root("anime", source)

    preview = preview_import(source, "games", library)

    assert preview.root_paths == (source.resolve(),)
    assert preview.roots[0].existing is False
    assert preview.roots[0].existing_root_id is None
    assert all(candidate.existing is False for candidate in preview.roots[0].candidates)

    result = apply_import(preview, [source], library)
    assert result.added_roots == 1
    assert result.reused_roots == 0
    assert result.added_root_ids != (anime_root.id,)
    categories = sorted((root.id, root.category) for root in library.list_roots())
    assert categories == sorted([(anime_root.id, "anime"), (result.added_root_ids[0], "games")])


def test_games_preview_lists_candidates_but_scan_indexes_all_direct_entries(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "collection"
    _write(source / "Alpha" / "Alpha.exe")
    _write(source / "readme.txt")
    _write(source / "loose.exe")
    _write(source / "setup.exe")
    _write(source / "UnknownFolder" / "notes.txt")

    preview = preview_import(source, "games", library)
    assert preview.root_count == 1
    assert [candidate.name for candidate in preview.roots[0].candidates] == ["Alpha"]

    result = apply_import(preview, preview.root_paths, library)

    # The existing scan model indexes every direct child of the root, including
    # loose files and folders that were not candidate game folders.
    assert result.added_items == 5
    assert sorted(item.name for item in library.list_items("games")) == [
        "Alpha",
        "UnknownFolder",
        "loose.exe",
        "readme.txt",
        "setup.exe",
    ]
    assert result.existing_items == 0


def test_removed_then_restored_root_is_existing_again(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _write(source / "typeA" / "Alpha" / "Alpha.exe")
    preview = preview_import(source, "games", library)
    first = apply_import(preview, preview.root_paths, library)
    assert first.added_items == 1

    # Remove the whole root folder after it was imported: the catalog still has
    # the root and item; preview reflects that path exists again once restored.
    moved = tmp_path / "moved"
    shutil.move(str(source / "typeA"), str(moved))
    assert preview_import(source, "games", library).roots == ()
    shutil.move(str(moved), str(source / "typeA"))

    again = preview_import(source, "games", library)
    assert again.existing_root_count == 1
    assert again.existing_candidate_count == 1
    assert again.roots[0].candidates[0].status == "existing"


# --------------------------------------------------------------------------- failure reporting
def test_partial_add_root_failure_is_reported_and_other_roots_continue(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    preview = preview_import(source, "games", library)
    type_a, type_b, type_c = preview.roots

    # The second selected root disappears between preview and confirmation.
    shutil.rmtree(type_b.path)

    result = apply_import(preview, [type_a.path, type_b.path, type_c.path], library)

    assert result.ok is False
    assert result.added_roots == 2
    assert result.reused_roots == 0
    assert result.failed_roots == 1
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert isinstance(failure, ImportFailure)
    assert failure.root_path == str(type_b.path)
    assert failure.root_id is None
    assert failure.message
    assert result.skipped_root_paths == ()
    assert len(result.scan_results) == 2
    assert all(scan.status == "scanned" for scan in result.scan_results)
    assert result.added_items == 3  # Alpha, Beta and Epsilon; Gamma/Delta never imported
    assert sorted(item.name for item in library.list_items("games")) == [
        "Alpha",
        "Beta",
        "Epsilon",
    ]
    roots = library.list_roots("games")
    assert len(roots) == 2
    assert {root.resolved_root for root in roots} == {type_a.path.resolve(), type_c.path.resolve()}


def test_offline_existing_root_is_reused_and_reported_as_failure(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _write(source / "typeA" / "Alpha" / "Alpha.exe")
    preview = preview_import(source, "games", library)
    first = apply_import(preview, preview.root_paths, library)
    root_id = first.added_root_ids[0]

    state.resolver.remove("LOCAL1")
    offline_preview = preview_import(source, "games", library)
    assert offline_preview.existing_root_count == 1
    assert offline_preview.roots[0].existing_root_id == root_id
    assert offline_preview.roots[0].candidates[0].existing is True

    result = apply_import(offline_preview, offline_preview.root_paths, library)

    assert result.reused_roots == 1
    assert result.added_roots == 0
    assert result.root_ids == (root_id,)
    assert result.added_items == 0
    assert result.existing_items == 0
    assert result.ok is False
    assert len(result.failures) == 1
    assert result.failures[0].root_id == root_id
    assert result.failures[0].root_path == str(offline_preview.roots[0].path)
    assert result.failures[0].message == "offline"
    assert [scan.status for scan in result.scan_results] == ["offline"]
    # Offline history is retained; nothing was added or removed.
    assert len(library.list_roots("games")) == 1
    assert library.counts_by_category()["games"] == 1


# --------------------------------------------------------------------------- cancellation
def test_games_preview_cancel_stops_directory_traversal_early(
    tmp_path: Path, resolver_class, monkeypatch
) -> None:
    state = _make_library(tmp_path, resolver_class)
    source = tmp_path / "imports"
    for index in range(12):
        _write(source / f"type{index:02d}" / f"Game{index:02d}" / "Game.exe")

    classified: list[str] = []
    real_classify = import_discovery_module._classify_game_folder

    def counting(folder, name, top, *, cancel=None):
        classified.append(name)
        return real_classify(folder, name, top, cancel=cancel)

    monkeypatch.setattr(import_discovery_module, "_classify_game_folder", counting)

    def cancel() -> bool:
        return len(classified) >= 3

    with pytest.raises(ImportPreviewCancelled):
        preview_import(source, "games", state.library, cancel=cancel)

    # The traversal stops at the first poll after the third folder, instead of
    # classifying every container in the source.
    assert len(classified) == 3
    assert _table_counts(state.database) == _zero_state()

    # The same source still builds the full preview without a cancel callback.
    preview = preview_import(source, "games", state.library)
    assert preview.root_count == 12
    assert preview.candidate_count == 12


def test_non_game_preview_cancel_is_polled_between_direct_entries(
    tmp_path: Path, resolver_class, monkeypatch
) -> None:
    state = _make_library(tmp_path, resolver_class)
    source = tmp_path / "videos"
    for index in range(20):
        _write(source / f"clip{index:02d}.mp4")

    inspected: list[str] = []
    from media_library import import_commit as import_commit_module

    real_is_dir = import_commit_module._entry_is_dir

    def counting(entry):
        inspected.append(entry.name)
        return real_is_dir(entry)

    monkeypatch.setattr(import_commit_module, "_entry_is_dir", counting)

    def cancel() -> bool:
        return len(inspected) >= 2

    with pytest.raises(ImportPreviewCancelled):
        preview_import(source, "videos", state.library, cancel=cancel)

    assert inspected == ["clip00.mp4", "clip01.mp4"]
    assert _table_counts(state.database) == _zero_state()


# --------------------------------------------------------------------------- validation
def test_unknown_or_malformed_selection_raises_before_writing(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    preview = preview_import(source, "games", library)
    type_a = preview.roots[0]

    assert issubclass(ImportPreviewError, LibraryError)
    with pytest.raises(ImportPreviewError):
        apply_import(preview, [tmp_path / "not-a-preview-root"], library)
    with pytest.raises(ImportPreviewError):
        apply_import(preview, [source], library)  # a container, not a proposed root
    with pytest.raises(ImportPreviewError):
        apply_import(preview, str(type_a.path), library)  # a bare string is not a list
    with pytest.raises(ImportPreviewError):
        apply_import(preview, [123], library)  # type: ignore[list-item]
    with pytest.raises(ImportPreviewError):
        apply_import(preview, None, library)  # type: ignore[arg-type]

    assert _table_counts(state.database) == _zero_state()
    assert library.list_roots() == []


def test_preview_rejects_invalid_inputs(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    missing = tmp_path / "does-not-exist"
    a_file = tmp_path / "file.txt"
    _write(a_file)
    valid_dir = tmp_path / "valid"
    valid_dir.mkdir()

    with pytest.raises(ImportPreviewError):
        preview_import(missing, "games", library)
    with pytest.raises(ImportPreviewError):
        preview_import(a_file, "games", library)
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "unknown", library)
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "all", library)
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "music", library)
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "", library)
    with pytest.raises(ImportPreviewError):
        preview_import("", "games", library)
    with pytest.raises(ImportPreviewError):
        preview_import(None, "games", library)  # type: ignore[arg-type]
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "games", library, container_depth=-1)
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "games", library, container_depth=True)
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "games", library, container_depth="1")  # type: ignore[arg-type]
    with pytest.raises(ImportPreviewError):
        preview_import(valid_dir, "games", library, cancel=123)  # type: ignore[arg-type]

    assert _table_counts(state.database) == _zero_state()
    assert library.list_roots() == []


# --------------------------------------------------------------------------- non-game categories
def test_non_game_category_previews_direct_entries_and_applies(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "videos-import"
    _write(source / "Episode 01.mp4")
    _write(source / "notes")
    _write(source / "Extras.zip")
    _write(source / "setup.exe")
    _write(source / "Season 1" / "nested" / "episode02.mkv")
    _mkdir(source / "Empty Folder")
    _write(source / ".hidden")
    _write(source / "Thumbs.db")
    _write(source / "Episode 01.srt")
    _write(source / "desktop.ini")

    preview = preview_import(source, "videos", library)
    assert preview.category == "videos"
    assert preview.root_count == 1
    assert preview.root_paths == (source.resolve(),)
    root = preview.roots[0]
    assert root.path == source.resolve()
    assert root.container_depth == 0
    assert root.existing is False
    assert root.existing_root_id is None
    assert [candidate.name for candidate in root.candidates] == [
        "Empty Folder",
        "Episode 01.mp4",
        "Extras.zip",
        "notes",
        "Season 1",
        "setup.exe",
    ]
    candidates = _by_name(root.candidates)
    assert candidates["Episode 01.mp4"].kind == "mp4"
    assert candidates["Episode 01.mp4"].engine is None
    assert candidates["Episode 01.mp4"].exe_candidates == ()
    assert candidates["Episode 01.mp4"].needs_exe_choice is False
    assert candidates["Episode 01.mp4"].is_archive is False
    assert candidates["Episode 01.mp4"].relative_path == "Episode 01.mp4"
    assert candidates["notes"].kind == "file"
    assert candidates["Extras.zip"].kind == "zip"
    assert candidates["Extras.zip"].is_archive is True
    assert candidates["setup.exe"].kind == "exe"  # no helper filtering outside games
    assert candidates["setup.exe"].is_archive is False
    assert candidates["Season 1"].kind == "folder"
    assert candidates["Season 1"].path == source / "Season 1"
    assert candidates["Empty Folder"].kind == "folder"
    assert ".hidden" not in candidates
    assert preview.no_exe_count == 0
    assert preview.needs_exe_choice_count == 0
    assert preview.candidate_count == 6
    assert all(candidate.existing is False for candidate in root.candidates)
    assert _table_counts(state.database) == _zero_state()

    # Depth is ignored outside games; the source is always the single root.
    assert preview_import(source, "videos", library, container_depth=0).root_paths == (
        source.resolve(),
    )

    result = apply_import(preview, [source], library)
    assert result.category == "videos"
    assert result.added_roots == 1
    assert result.added_items == 6
    assert result.existing_items == 0
    assert result.ok is True
    roots = library.list_roots("videos")
    assert len(roots) == 1
    assert roots[0].resolved_root == source.resolve()
    assert roots[0].id == result.added_root_ids[0]
    items = library.list_items("videos")
    assert sorted(item.name for item in items) == sorted(candidates)
    assert "nested" not in [item.name for item in items]
    assert "episode02.mkv" not in [item.name for item in items]
    counts = _table_counts(state.database)
    assert counts == {
        "library_roots": 1,
        "library_items": 6,
        "root_scan_rules": 1,
        "game_targets": 0,
    }

    again = preview_import(source, "videos", library)
    assert again.existing_root_count == 1
    assert again.existing_candidate_count == 6
    assert again.new_candidate_count == 0
    assert again.roots[0].existing_root_id == roots[0].id
    assert all(candidate.existing for candidate in again.roots[0].candidates)
    assert {
        candidate.name: candidate.existing_item_id for candidate in again.roots[0].candidates
    } == {item.name: item.id for item in items}
    repeat = apply_import(again, again.root_paths, library)
    assert repeat.reused_roots == 1
    assert repeat.added_items == 0
    assert repeat.existing_items == 6
    assert library.counts_by_category()["videos"] == 6


def test_non_game_empty_source_is_still_a_root_proposal(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "empty-images"
    source.mkdir()

    preview = preview_import(source, "images", library)

    assert preview.root_count == 1
    assert preview.root_paths == (source.resolve(),)
    assert preview.candidates == ()
    assert preview.candidate_count == 0
    result = apply_import(preview, preview.root_paths, library)
    assert result.added_roots == 1
    assert result.added_items == 0
    assert result.ok is True
    assert len(library.list_roots("images")) == 1


# --------------------------------------------------------------------------- structure edge cases
def test_container_depth_is_parameterisable(tmp_path: Path, resolver_class) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "deep-import"
    _write(source / "layer1" / "layer2" / "Puzzle Game" / "Puzzle.exe")

    assert preview_import(source, "games", library, container_depth=0).roots == ()
    assert preview_import(source, "games", library, container_depth=1).roots == ()
    assert preview_import(source, "games", library, container_depth=1).root_count == 0

    deep = preview_import(source, "games", library, container_depth=2)
    assert deep.container_depth == 2
    assert deep.root_paths == ((source / "layer1" / "layer2").resolve(),)
    assert deep.roots[0].container_depth == 2
    assert [candidate.name for candidate in deep.roots[0].candidates] == ["Puzzle Game"]

    # Even with a larger depth, direct game folders keep the source as the root.
    direct = tmp_path / "direct-import"
    _write(direct / "Game One" / "game.exe")
    for depth in (0, 1, 2):
        preview = preview_import(direct, "games", library, container_depth=depth)
        assert preview.root_paths == (direct.resolve(),)
        assert preview.roots[0].container_depth == 0
        assert [candidate.name for candidate in preview.roots[0].candidates] == ["Game One"]


def test_empty_directories_are_not_candidates(tmp_path: Path, resolver_class) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "sparse-import"
    _mkdir(source / "empty-container" / "empty-game")
    _mkdir(source / "lonely-empty")
    _write(source / "loose-file.txt")

    preview = preview_import(source, "games", library)
    assert preview.roots == ()
    assert preview.candidate_count == 0

    only_empty = tmp_path / "only-empty"
    only_empty.mkdir()
    assert preview_import(only_empty, "games", library).roots == ()


def test_source_root_takes_priority_over_nested_containers(tmp_path: Path, resolver_class) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "mixed-import"
    _write(source / "Game A" / "GameA.exe")
    _write(source / "Downloads" / "Game B" / "GameB.exe")

    # The source directly contains a game folder, so it is the proposed root;
    # the nested container is not proposed at the same time (no duplicate items).
    preview = preview_import(source, "games", library)
    assert preview.root_paths == (source.resolve(),)
    assert [candidate.name for candidate in preview.roots[0].candidates] == ["Game A"]

    # Pointing the preview at the nested container explicitly still works.
    nested = preview_import(source / "Downloads", "games", library)
    assert nested.root_paths == ((source / "Downloads").resolve(),)
    assert [candidate.name for candidate in nested.roots[0].candidates] == ["Game B"]


def test_same_named_games_in_different_containers_are_distinct_candidates(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _write(source / "typeA" / "Same" / "Game.exe")
    _write(source / "typeB" / "Same" / "game.exe")
    _write(source / "typeB" / "Unique" / "unique.exe")

    preview = preview_import(source, "games", library)
    assert [root.path.name for root in preview.roots] == ["typeA", "typeB"]
    assert preview.candidate_count == 3
    paths = [candidate.path for candidate in preview.candidates]
    assert len(paths) == len(set(paths)) == 3
    assert [candidate.name for candidate in preview.roots[0].candidates] == ["Same"]
    assert [candidate.name for candidate in preview.roots[1].candidates] == ["Same", "Unique"]
    assert len(set(preview.root_paths)) == 2

    result = apply_import(preview, preview.root_paths, library)
    assert result.added_roots == 2
    assert result.added_items == 3
    assert sorted(item.name for item in library.list_items("games")) == ["Same", "Same", "Unique"]
    assert len({item.root_id for item in library.list_items("games")}) == 2


# --------------------------------------------------------------------------- unicode
def test_chinese_names_are_preserved_through_preview_and_apply(
    tmp_path: Path, resolver_class
) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "下载" / "游戏合集"
    _write(source / "角色扮演" / "仙剑奇侠传" / "启动游戏.exe")
    _write(source / "动作游戏" / "黑神话：悟空" / "黑神话.exe")
    _write(source / "动作游戏" / "黑神话：悟空" / "启动器.exe")

    preview = preview_import(source, "games", library)
    assert [root.path.name for root in preview.roots] == ["动作游戏", "角色扮演"]
    action_root = preview.roots[0]
    candidates = _by_name(action_root.candidates)
    assert set(candidates) == {"黑神话：悟空"}
    candidate = candidates["黑神话：悟空"]
    assert candidate.relative_path == "黑神话：悟空"
    assert [path.name for path in candidate.exe_candidates] == ["黑神话.exe", "启动器.exe"]
    assert candidate.suggested_exe == candidate.path / "黑神话.exe"
    assert candidate.suggested_exe_reasons == ("name_similar",)
    assert candidate.needs_exe_choice is True

    rpg_candidate = preview.roots[1].candidates[0]
    assert rpg_candidate.name == "仙剑奇侠传"
    assert rpg_candidate.suggested_exe == rpg_candidate.path / "启动游戏.exe"

    result = apply_import(preview, [rpg_candidate.path.parent], library)
    assert result.added_roots == 1
    assert result.added_items == 1
    items = library.list_items("games")
    assert [item.name for item in items] == ["仙剑奇侠传"]
    assert items[0].title == "仙剑奇侠传"
    assert Path(items[0].full_path) == rpg_candidate.path.resolve()

    rest = apply_import(
        preview,
        preview.root_paths,
        library,
        exe_choices={str(candidate.path): "启动器.exe"},
    )
    assert rest.added_roots == 1
    assert rest.reused_roots == 1
    assert rest.added_items == 1
    assert sorted(item.name for item in library.list_items("games")) == [
        "仙剑奇侠传",
        "黑神话：悟空",
    ]
    game_item = next(item for item in library.list_items("games") if item.name == "黑神话：悟空")
    actions = GameService(state.database).list_actions(game_item.id)
    assert [action.executable_relative_path for action in actions if action.is_default] == [
        "启动器.exe"
    ]
    # The already-configured RPG Maker game keeps its original default action.
    assert rest.game_actions_created == 1


def test_chinese_non_game_entries_are_preserved(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "相册"
    _write(source / "旅行照片" / "海边.jpg")
    _write(source / "封面 01.png")
    _write(source / "旧照片压缩包.7z")

    preview = preview_import(source, "images", library)
    assert preview.root_paths == (source.resolve(),)
    root = preview.roots[0]
    assert [candidate.name for candidate in root.candidates] == [
        "封面 01.png",
        "旅行照片",
        "旧照片压缩包.7z",
    ]
    assert _by_name(root.candidates)["旧照片压缩包.7z"].is_archive is True
    result = apply_import(preview, preview.root_paths, library)
    assert result.added_items == 3
    assert sorted(item.name for item in library.list_items("images")) == [
        "封面 01.png",
        "旅行照片",
        "旧照片压缩包.7z",
    ]


# --------------------------------------------------------------------------- phase 3 additions
def test_exe_ranking_explains_name_match_even_when_launcher_is_larger(
    tmp_path: Path, resolver_class
) -> None:
    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "collection"
    _write(source / "王者" / "启动器.exe", b"x" * 2048)
    _write(source / "王者" / "王者.exe", b"x")

    preview = preview_import(source, "games", library)
    candidate = preview.roots[0].candidates[0]
    assert [path.name for path in candidate.exe_candidates] == ["王者.exe", "启动器.exe"]
    assert candidate.suggested_exe == candidate.path / "王者.exe"
    assert candidate.suggested_exe_reasons == ("name_match",)
    assert candidate.exe_scores[0] > candidate.exe_scores[1]
    assert "largest" in candidate.reasons_for_exe(candidate.path / "启动器.exe")


def test_godot_projects_and_pck_exports_are_recognized(tmp_path: Path, resolver_class) -> None:
    from media_library.import_preview import ENGINE_GODOT

    library = _make_library(tmp_path, resolver_class).library
    source = tmp_path / "collection"
    _write(source / "EditorProject" / "project.godot")
    _write(source / "EditorProject" / "EditorProject.exe", b"x")
    _write(source / "Exported" / "Exported.exe", b"x")
    _write(source / "Exported" / "Exported.pck", b"pck")

    preview = preview_import(source, "games", library)
    by_name = _by_name(preview.roots[0].candidates)
    editor = by_name["EditorProject"]
    assert editor.engine == ENGINE_GODOT
    assert editor.engine_markers == ("project.godot",)
    exported = by_name["Exported"]
    assert exported.engine == ENGINE_GODOT
    assert exported.engine_markers == ("Exported.pck",)


def test_invalid_exe_choices_raise_before_any_write(tmp_path: Path, resolver_class) -> None:
    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "imports"
    _selection_fixture(source)
    (source / "typeA" / "Alpha" / "nested").mkdir()
    _write(source / "typeA" / "Alpha" / "nested" / "hidden.exe")
    preview = preview_import(source, "games", library)
    alpha = next(c for c in preview.roots[0].candidates if c.name == "Alpha")

    with pytest.raises(ImportPreviewError):
        apply_import(
            preview,
            [alpha.path.parent],
            library,
            exe_choices={str(tmp_path / "not-a-candidate"): "Alpha.exe"},
        )
    with pytest.raises(ImportPreviewError):
        apply_import(
            preview,
            [alpha.path.parent],
            library,
            exe_choices={str(alpha.path): "nested/hidden.exe"},
        )
    with pytest.raises(ImportPreviewError):
        apply_import(
            preview,
            [alpha.path.parent],
            library,
            exe_choices={str(alpha.path): "NotAnExe.exe"},
        )
    assert _table_counts(state.database) == _zero_state()
    assert library.list_roots() == []


def test_scan_rules_filter_entries_and_are_replaced_on_rescan(
    tmp_path: Path, resolver_class
) -> None:
    from media_library.scan_rules import ScanRules, ScanRulesError

    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "collection"
    _write(source / "Keep" / "Keep.exe", b"x")
    _write(source / "Skip Me" / "Skip Me.exe", b"x")
    root = library.add_root("games", source)

    rules = library.set_scan_rules(
        root.id, {"ignore_names": ["skip me"], "ignore_extensions": [".tmp"]}
    )
    assert rules.ignore_names == ("skip me",)
    assert rules.ignore_extensions == ("tmp",)
    library.scan()
    assert [item.name for item in library.list_items("games")] == ["Keep"]

    # Adding an item previously filtered by the rule proves the rule is
    # re-read on every scan, and newly hiding "Keep" removes its old row.
    library.set_scan_rules(root.id, {"ignore_names": ["Keep"]})
    library.scan()
    assert [item.name for item in library.list_items("games")] == ["Skip Me"]

    # Unit-level filtering: suffix matching is case-insensitive and only top-level.
    unit = ScanRules.from_mapping(
        {"ignore_names": ["Thumbs.db"], "ignore_extensions": ["tmp", ".bak"]}
    )
    assert unit.ignores("thumbs.db") is True
    assert unit.ignores("cache.TMP") is True
    assert unit.ignores("notes.bak") is True
    assert unit.ignores("video.mp4") is False
    assert unit.to_mapping()["version"] == 1
    with pytest.raises(ScanRulesError):
        ScanRules.from_mapping({"ignore_names": ["bad/name"]})
    with pytest.raises(ScanRulesError):
        ScanRules.from_mapping({"version": 99})


def test_malformed_persisted_scan_rules_fall_back_to_builtin_filters(
    tmp_path: Path, resolver_class
) -> None:
    from contextlib import closing

    state = _make_library(tmp_path, resolver_class)
    library = state.library
    source = tmp_path / "collection"
    _write(source / "Keep" / "Keep.exe", b"x")
    root = library.add_root("games", source)
    with closing(state.database.connect()) as connection:
        connection.execute(
            "INSERT INTO root_scan_rules (root_id, rules_json, updated_at) VALUES (?, ?, ?)",
            (root.id, "{not json", "2026-01-01T00:00:00+00:00"),
        )
        connection.commit()
    assert library.get_scan_rules(root.id).ignore_names == ()
    library.scan()
    assert [item.name for item in library.list_items("games")] == ["Keep"]
