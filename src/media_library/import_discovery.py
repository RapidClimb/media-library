"""Read-only filesystem discovery for import preview (snapshots, engines, roots)."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

from .filesystem import entry_stat
from .import_models import (
    _HELPER_EXE_NAMES,
    _HELPER_EXE_PREFIXES,
    _RUNTIME_HOST_EXES,
    ENGINE_ELECTRON,
    ENGINE_GAMEMAKER,
    ENGINE_GODOT,
    ENGINE_RENPY,
    ENGINE_RPG_MAKER_MV_MZ,
    ENGINE_RPGMAKER,
    ENGINE_UNITY,
    ENGINE_UNKNOWN,
    ENGINE_UNREAL,
    ImportCandidate,
    ImportPreviewCancelled,
    _path_key,
)
from .library import (
    is_ignored_name,
)


class _FolderSnapshot:
    """One read-only directory listing with case-insensitive name lookup."""

    __slots__ = ("path", "entries", "_by_name")

    def __init__(self, path: Path, cancel: Callable[[], bool] | None = None) -> None:
        _check_cancel(cancel)
        self.path = path
        self.entries = _scan_entries(path)
        self._by_name: dict[str, os.DirEntry] = {}
        for entry in self.entries:
            self._by_name.setdefault(entry.name.casefold(), entry)

    def get(self, name: str) -> os.DirEntry | None:
        return self._by_name.get(name.casefold())

    def is_file(self, name: str) -> bool:
        entry = self.get(name)
        return entry is not None and _entry_is_file(entry)

    def is_dir(self, name: str) -> bool:
        entry = self.get(name)
        return entry is not None and _entry_is_dir(entry)

    def subdir(self, name: str, cancel: Callable[[], bool] | None = None) -> _FolderSnapshot | None:
        _check_cancel(cancel)
        entry = self.get(name)
        if entry is None or not _entry_is_dir(entry):
            return None
        return _FolderSnapshot(Path(entry.path), cancel)


def _check_cancel(cancel: Callable[[], bool] | None) -> None:
    """Raise when the caller asked a running preview to stop."""
    if cancel is not None and cancel():
        raise ImportPreviewCancelled("Import preview was cancelled.")


def _scan_entries(directory: Path) -> list[os.DirEntry]:
    """List a directory deterministically; unreadable folders look empty."""
    try:
        with os.scandir(directory) as iterator:
            entries = list(iterator)
    except OSError:
        return []
    entries.sort(key=lambda entry: (entry.name.casefold(), entry.name))
    return entries


def _entry_is_dir(entry: os.DirEntry) -> bool:
    info = entry_stat(entry)
    return info is not None and stat.S_ISDIR(info.st_mode)


def _entry_is_file(entry: os.DirEntry) -> bool:
    info = entry_stat(entry)
    return info is not None and stat.S_ISREG(info.st_mode)


# --------------------------------------------------------------------------- engine detection
def _detect_engine(
    folder: Path,
    top: _FolderSnapshot,
    *,
    cancel: Callable[[], bool] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Return the first matching engine, or ``ENGINE_UNKNOWN`` with no markers.

    Only direct children and a few known shallow marker paths are inspected;
    no deep walk is performed.  Engine detection is purely advisory and never
    excludes a folder that already has a plausible top-level executable.
    """
    _check_cancel(cancel)
    cache: dict[str, _FolderSnapshot] = {_path_key(folder): top}

    def snapshot(path: Path) -> _FolderSnapshot:
        key = _path_key(path)
        existing = cache.get(key)
        if existing is None:
            existing = _FolderSnapshot(path, cancel)
            cache[key] = existing
        return existing

    def lookup(base: _FolderSnapshot, *parts: str) -> os.DirEntry | None:
        current = base
        for index, part in enumerate(parts):
            _check_cancel(cancel)
            entry = current.get(part)
            if entry is None:
                return None
            if index == len(parts) - 1:
                return entry
            if not _entry_is_dir(entry):
                return None
            current = snapshot(Path(entry.path))
        return None

    def file_in(base: _FolderSnapshot, *parts: str) -> bool:
        entry = lookup(base, *parts)
        return entry is not None and _entry_is_file(entry)

    def dir_in(base: _FolderSnapshot, *parts: str) -> bool:
        entry = lookup(base, *parts)
        return entry is not None and _entry_is_dir(entry)

    # Unity: a top-level UnityPlayer.dll or the newer GameAssembly.dll.
    unity_markers = tuple(
        name for name in ("UnityPlayer.dll", "GameAssembly.dll") if top.is_file(name)
    )
    if unity_markers:
        return ENGINE_UNITY, unity_markers

    # Ren'Py: a renpy/ folder, or .rpa archives at the top level or in game/.
    renpy_markers: list[str] = []
    if top.is_dir("renpy"):
        renpy_markers.append("renpy/")
    for entry in top.entries:
        if _entry_is_file(entry) and entry.name.casefold().endswith(".rpa"):
            renpy_markers.append(entry.name)
            break
    game_snapshot = top.subdir("game", cancel)
    if game_snapshot is not None:
        for entry in game_snapshot.entries:
            if _entry_is_file(entry) and entry.name.casefold().endswith(".rpa"):
                renpy_markers.append(f"game/{entry.name}")
                break
    if renpy_markers:
        return ENGINE_RENPY, tuple(renpy_markers)

    # RPG Maker MV (www/) and MZ (flattened data/, js/rmmz_*).
    mv_mz_markers = tuple(
        label
        for parts, label in (
            (("www", "data", "System.json"), "www/data/System.json"),
            (("data", "System.json"), "data/System.json"),
            (("www", "js", "rpg_core.js"), "www/js/rpg_core.js"),
            (("js", "rmmz_core.js"), "js/rmmz_core.js"),
        )
        if file_in(top, *parts)
    )
    if mv_mz_markers:
        return ENGINE_RPG_MAKER_MV_MZ, mv_mz_markers

    # Electron / NW.js: resources/app.asar (or an unpacked resources/app).
    electron_markers = tuple(
        label
        for parts, label in (
            (("resources", "app.asar"), "resources/app.asar"),
            (("app.asar",), "app.asar"),
            (("resources", "app", "package.json"), "resources/app/package.json"),
        )
        if file_in(top, *parts)
    )
    if electron_markers:
        return ENGINE_ELECTRON, electron_markers

    # Unreal: Content/Paks next to the game folder or one level down, or a
    # top-level .pak file.  This stays shallow on purpose.
    unreal_markers: list[str] = []
    if dir_in(top, "Content", "Paks"):
        unreal_markers.append("Content/Paks")
    for entry in top.entries:
        if is_ignored_name(entry.name):
            continue
        if _entry_is_file(entry) and entry.name.casefold().endswith(".pak"):
            unreal_markers.append(entry.name)
        elif _entry_is_dir(entry) and dir_in(snapshot(Path(entry.path)), "Content", "Paks"):
            unreal_markers.append(f"{entry.name}/Content/Paks")
    if unreal_markers:
        return ENGINE_UNREAL, tuple(unreal_markers)

    # RPG Maker XP / VX / VX Ace: RGSS*.dll and *.rgss3a archives.
    rpgmaker_markers: list[str] = []
    for entry in top.entries:
        if not _entry_is_file(entry):
            continue
        lowered = entry.name.casefold()
        if (lowered.startswith("rgss") and lowered.endswith(".dll")) or lowered.endswith(
            (".rgss3a", ".rgssad", ".rgss2a", ".rgssaic")
        ):
            rpgmaker_markers.append(entry.name)
    if rpgmaker_markers:
        return ENGINE_RPGMAKER, tuple(rpgmaker_markers)

    # GameMaker Studio: data.win at the top level.
    if top.is_file("data.win"):
        return ENGINE_GAMEMAKER, ("data.win",)

    # Godot: project.godot (editor/exported source) or an exported .pck next to the exe.
    if top.is_file("project.godot"):
        return ENGINE_GODOT, ("project.godot",)
    for entry in top.entries:
        if _entry_is_file(entry) and entry.name.casefold().endswith(".pck"):
            return ENGINE_GODOT, (entry.name,)

    return ENGINE_UNKNOWN, ()


# --------------------------------------------------------------------------- candidate detection
def _is_helper_exe(name: str) -> bool:
    """True for installers, crash handlers, redistributables and bundled tools."""
    lowered = name.casefold()
    if lowered in _HELPER_EXE_NAMES:
        return True
    return lowered.startswith(_HELPER_EXE_PREFIXES)


_GENERIC_LAUNCH_STEMS = frozenset(
    {"game", "start", "launch", "play", "main", "startgame", "playgame", "启动游戏", "开始游戏"}
)


def _name_key(text: str) -> str:
    """Fold a folder or executable stem to lowercase alphanumerics only."""
    return "".join(char for char in text.casefold() if char.isalnum())


def _common_prefix_length(left: str, right: str) -> int:
    length = 0
    for first, second in zip(left, right, strict=False):
        if first != second:
            break
        length += 1
    return length


def _rank_exe_candidates(
    folder_name: str, candidates: list[Path]
) -> tuple[list[Path], list[int], list[tuple[str, ...]]]:
    """Order top-level executables by transparent, explainable signals.

    Signals are advisory and deterministic: an executable whose stem matches
    the game folder ranks first, then name similarity, then a unique largest
    file, then generic launcher names.  Every candidate keeps its reasons so
    the preview can explain why one was suggested.
    """
    sizes: dict[Path, int] = {}
    for candidate in candidates:
        try:
            sizes[candidate] = int(candidate.stat().st_size)
        except OSError:
            sizes[candidate] = 0
    positive_sizes = [size for size in sizes.values() if size > 0]
    unique_largest: int | None = None
    if positive_sizes:
        highest = max(positive_sizes)
        if sum(1 for size in positive_sizes if size == highest) == 1:
            unique_largest = highest
    folder_key = _name_key(folder_name)
    scored: list[tuple[Path, int, tuple[str, ...]]] = []
    for candidate in candidates:
        stem_key = _name_key(candidate.stem)
        reasons: list[str] = []
        score = 0
        if stem_key and folder_key and stem_key == folder_key:
            score += 100
            reasons.append("name_match")
        elif stem_key and folder_key and (stem_key in folder_key or folder_key in stem_key):
            score += 50
            reasons.append("name_similar")
        elif stem_key and folder_key and _common_prefix_length(stem_key, folder_key) >= 4:
            score += 20
            reasons.append("name_prefix")
        if unique_largest is not None and sizes.get(candidate) == unique_largest:
            score += 10
            reasons.append("largest")
        if candidate.stem.casefold() in _GENERIC_LAUNCH_STEMS:
            score += 5
            reasons.append("generic_launch")
        scored.append((candidate, score, tuple(reasons)))
    scored.sort(key=lambda item: (-item[1], item[0].name.casefold(), item[0].name))
    return (
        [item[0] for item in scored],
        [item[1] for item in scored],
        [item[2] for item in scored],
    )


def _classify_game_folder(
    folder: Path,
    name: str,
    top: _FolderSnapshot,
    *,
    cancel: Callable[[], bool] | None = None,
) -> ImportCandidate | None:
    """Return a game candidate for ``folder`` or ``None`` when it does not qualify."""
    _check_cancel(cancel)
    engine, markers = _detect_engine(folder, top, cancel=cancel)

    normal_exes: list[Path] = []
    runtime_hosts: list[Path] = []
    excluded: list[Path] = []
    for entry in top.entries:
        _check_cancel(cancel)
        if is_ignored_name(entry.name) or not _entry_is_file(entry):
            continue
        if Path(entry.name).suffix.casefold() != ".exe":
            continue
        lowered = entry.name.casefold()
        if lowered in _RUNTIME_HOST_EXES:
            runtime_hosts.append(Path(entry.path))
        elif _is_helper_exe(lowered):
            excluded.append(Path(entry.path))
        else:
            normal_exes.append(Path(entry.path))

    if normal_exes:
        # Electron/NW.js runtime hosts only matter when nothing real is present.
        excluded.extend(runtime_hosts)
        candidates = normal_exes
    elif engine == ENGINE_ELECTRON and runtime_hosts:
        candidates = runtime_hosts
    else:
        excluded.extend(runtime_hosts)
        candidates = []

    if not candidates and engine == ENGINE_UNKNOWN:
        # No plausible top-level executable and no engine marker: not a game.
        return None

    candidates, scores, reasons = _rank_exe_candidates(name, candidates)
    excluded.sort(key=lambda path: (path.name.casefold(), path.name))
    suggested = candidates[0] if candidates else None
    return ImportCandidate(
        path=folder,
        name=name,
        relative_path=name,
        kind="folder",
        engine=engine,
        engine_markers=markers,
        exe_candidates=tuple(candidates),
        exe_scores=tuple(scores),
        exe_reasons=tuple(reasons),
        excluded_exes=tuple(excluded),
        suggested_exe=suggested,
        needs_exe_choice=len(candidates) > 1,
    )


def _candidate_folders(
    snapshot: _FolderSnapshot,
    *,
    cancel: Callable[[], bool] | None = None,
) -> list[ImportCandidate]:
    """Candidate game folders among the direct children of ``snapshot``."""
    found: list[ImportCandidate] = []
    for entry in snapshot.entries:
        _check_cancel(cancel)
        if is_ignored_name(entry.name) or not _entry_is_dir(entry):
            continue
        folder = Path(entry.path)
        child = _FolderSnapshot(folder, cancel)
        candidate = _classify_game_folder(folder, entry.name, child, cancel=cancel)
        if candidate is not None:
            found.append(candidate)
    return found


def _discover_game_roots(
    source: Path,
    container_depth: int,
    *,
    cancel: Callable[[], bool] | None = None,
) -> list[tuple[Path, int, tuple[ImportCandidate, ...]]]:
    """Return ``(root_path, depth_below_source, candidate_folders)`` tuples."""
    _check_cancel(cancel)
    source_snapshot = _FolderSnapshot(source, cancel)
    direct = _candidate_folders(source_snapshot, cancel=cancel)
    if direct:
        # The source itself is the root; its direct children are the items.
        return [(source, 0, tuple(direct))]
    if container_depth == 0:
        return []

    found: list[tuple[Path, int, tuple[ImportCandidate, ...]]] = []

    def visit(snapshot: _FolderSnapshot, distance: int) -> None:
        if distance >= container_depth:
            return
        for entry in snapshot.entries:
            _check_cancel(cancel)
            if is_ignored_name(entry.name) or not _entry_is_dir(entry):
                continue
            folder = Path(entry.path)
            child = _FolderSnapshot(folder, cancel)
            candidates = _candidate_folders(child, cancel=cancel)
            if candidates:
                found.append((folder, distance + 1, tuple(candidates)))
            else:
                visit(child, distance + 1)

    visit(source_snapshot, 0)
    return found


# --------------------------------------------------------------------------- preview
