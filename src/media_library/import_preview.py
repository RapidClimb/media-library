"""Read-only import preview and confirmed import for folder-based categories.

The preview never writes to the database: it only lists candidate import roots
and the entries that a later scan would index.  Nothing is persisted until
:func:`apply_import` is called with the roots the user explicitly selected.

Design notes
------------
* The library model is unchanged: one root is a category folder; one item is a
  direct child of that root.  Nested game collections are handled by proposing
  each classification folder as its own root instead of scanning arbitrary
  depths.
* For ``games`` the preview proposes roots at the source itself (depth 0) or up
  to ``container_depth`` directory levels below the source (default 1, i.e.
  the sample layout ``source/typeA/game1/game1.exe`` proposes ``source/typeA``).
  A directory becomes a root proposal when at least one of its direct child
  folders is a candidate game folder.  If the source itself already directly
  contains candidate game folders, only the source is proposed (its children
  are the game items, so descending further would duplicate them).
* A folder is a candidate game folder when its *direct* children contain at
  least one plausible launch ``.exe`` (helper executables filtered) or when the
  folder carries a light-weight engine marker.  A game folder without a
  top-level executable but with an engine marker is still a candidate: it is
  reported with ``exe_candidates == ()`` and ``suggested_exe is None``.
  Executables below the first level are not considered.
* Root matching for "existing" is by category + absolute root path (case
  insensitive on Windows).  For an existing root, a candidate is marked
  existing when its relative path is already a ``library_items`` row of that
  root (even when that row is currently missing); every candidate of a new
  root is new.
* For non-``games`` categories the source itself is the single proposed root
  and all direct, non-ignored entries (files and folders) are listed as
  candidates, mirroring exactly what a scan would index.  Archives are flagged
  with ``is_archive`` and are never extracted.
* For ``games`` the preview lists candidate game folders only.  A later scan
  also indexes loose files and non-candidate folders directly under the chosen
  root (that is how :meth:`LibraryService.scan` works), so ``added_items`` in
  an :class:`ImportCommitResult` is the authoritative number of new catalog
  rows and can be larger than the number of previewed candidates.
* ``apply_import`` can write the selected main executable as the default
  ``game_actions`` row for every imported game folder (the first action also
  mirrors into ``game_targets``).  Existing default actions are never replaced.
  ``root_scan_rules`` records the import category/depth for each selected root
  and is honoured by later scans for the built-in ignore-name/extension fields.

Failure policy for :func:`apply_import`
---------------------------------------
Selection errors (unknown selected root path, a bare string instead of an
iterable of paths, an invalid category) raise :class:`ImportPreviewError`
*before* anything is written.  An empty selection returns an empty result and
performs no library call at all.  Once roots are being imported, a per-root
``add_root`` failure is recorded in ``ImportCommitResult.failures`` and the
remaining selected roots are still processed.  Scan problems (offline root,
scan error) are likewise reported in ``failures``; their per-root details stay
available in ``scan_results``.  Unexpected database errors raised by ``scan``
itself are not swallowed.

All filesystem inspection is read-only.  Nothing here moves, renames, extracts
or deletes user files.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .games import DEFAULT_ACTION_NAME, GameError, GameService
from .library import (
    CATEGORY_FOLDER_NAMES,
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryService,
    RootRecord,
    RootScanResult,
    is_ignored_name,
)
from .scan_rules import ScanRulesError

ENGINE_UNITY = "unity"
ENGINE_RENPY = "renpy"
ENGINE_RPG_MAKER_MV_MZ = "rpg-maker-mv-mz"
ENGINE_ELECTRON = "electron"
ENGINE_UNREAL = "unreal"
ENGINE_RPGMAKER = "rpgmaker"
ENGINE_GAMEMAKER = "gamemaker"
ENGINE_GODOT = "godot"
ENGINE_UNKNOWN = "unknown"

ENGINES: tuple[str, ...] = (
    ENGINE_UNITY,
    ENGINE_RENPY,
    ENGINE_RPG_MAKER_MV_MZ,
    ENGINE_ELECTRON,
    ENGINE_UNREAL,
    ENGINE_RPGMAKER,
    ENGINE_GAMEMAKER,
    ENGINE_GODOT,
    ENGINE_UNKNOWN,
)

ARCHIVE_EXTENSIONS = frozenset(
    {
        ".7z",
        ".ace",
        ".bz2",
        ".cab",
        ".gz",
        ".iso",
        ".lz4",
        ".lzh",
        ".rar",
        ".tar",
        ".tbz2",
        ".tgz",
        ".txz",
        ".xz",
        ".zip",
        ".zipx",
        ".zst",
    }
)

# Executables that never start the game itself.  Matching is case-insensitive.
_HELPER_EXE_PREFIXES: tuple[str, ...] = (
    "unins",
    "uninstall",
    "install",
    "unitycrashhandler",
    "crashreporter",
    "crashhandler",
    "crashpad",
    "setup",
    "redist",
    "vcredist",
    "vc_redist",
    "vc-redist",
    "dxsetup",
    "dxwebsetup",
    "dxweb",
    "notification_helper",
    "zsync",
    "7z",
    "oalinst",
    "dotnet",
    "ue4prereqsetup",
    "ueprereqsetup",
    "chromedriver",
    "nwjc",
)
_HELPER_EXE_NAMES = frozenset(
    {
        "python.exe",
        "pythonw.exe",
        "notification_helper.exe",
        "crashpad_handler.exe",
        "oalinst.exe",
    }
)
# Runtime hosts: excluded when the folder has a real game executable, but kept
# when an Electron-style folder has nothing else to launch (many Electron /
# NW.js games ship only ``nw.exe`` or ``electron.exe`` at the top level).
_RUNTIME_HOST_EXES = frozenset({"nw.exe", "electron.exe"})


class ImportPreviewError(LibraryError):
    """Invalid import-preview input (bad source folder, category or selection)."""


class ImportPreviewCancelled(ImportPreviewError):
    """The preview was stopped by the caller's optional ``cancel`` callback."""


# --------------------------------------------------------------------------- data structures
@dataclass(frozen=True, slots=True)
class ImportCandidate:
    """One previewed entry: a candidate game folder or a non-game direct entry."""

    path: Path
    name: str
    relative_path: str
    kind: str
    engine: str | None = None
    engine_markers: tuple[str, ...] = ()
    exe_candidates: tuple[Path, ...] = ()
    exe_scores: tuple[int, ...] = ()
    exe_reasons: tuple[tuple[str, ...], ...] = ()
    excluded_exes: tuple[Path, ...] = ()
    suggested_exe: Path | None = None
    needs_exe_choice: bool = False
    existing: bool = False
    existing_item_id: int | None = None
    is_archive: bool = False

    @property
    def has_exe_candidates(self) -> bool:
        return bool(self.exe_candidates)

    @property
    def suggested_exe_reasons(self) -> tuple[str, ...]:
        """Reason codes for the top-ranked executable, if any."""
        return self.exe_reasons[0] if self.exe_reasons else ()

    def reasons_for_exe(self, executable: Path | str) -> tuple[str, ...]:
        """Return the ranking reason codes for one candidate executable."""
        target = _path_key(executable)
        for index, candidate in enumerate(self.exe_candidates):
            if _path_key(candidate) == target and index < len(self.exe_reasons):
                return self.exe_reasons[index]
        return ()

    @property
    def status(self) -> str:
        """Compact status: existing / no_exe / needs_exe_choice / ready.

        ``existing`` takes precedence over the executable state, so inspect
        ``needs_exe_choice`` and ``exe_candidates`` separately when both matter.
        For non-game entries ``no_exe`` and ``needs_exe_choice`` never apply.
        """
        if self.existing:
            return "existing"
        if self.engine is not None and not self.exe_candidates:
            return "no_exe"
        if self.needs_exe_choice:
            return "needs_exe_choice"
        return "ready"


# ``GameCandidate`` is the historical name used in the plan; the preview uses
# one uniform dataclass for game folders and non-game direct entries.
GameCandidate = ImportCandidate


@dataclass(frozen=True, slots=True)
class RootProposal:
    """A folder proposed as a library root, plus its previewed candidates."""

    path: Path
    category: str
    existing_root_id: int | None
    candidates: tuple[ImportCandidate, ...] = ()
    container_depth: int = 0

    @property
    def existing(self) -> bool:
        return self.existing_root_id is not None

    @property
    def candidate_count(self) -> int:
        return len(self.candidates)

    @property
    def new_candidate_count(self) -> int:
        return sum(1 for candidate in self.candidates if not candidate.existing)

    @property
    def existing_candidate_count(self) -> int:
        return sum(1 for candidate in self.candidates if candidate.existing)

    @property
    def needs_exe_choice_count(self) -> int:
        return sum(1 for candidate in self.candidates if candidate.needs_exe_choice)

    @property
    def no_exe_count(self) -> int:
        return sum(
            1
            for candidate in self.candidates
            if candidate.engine is not None and not candidate.exe_candidates
        )


@dataclass(frozen=True, slots=True)
class ImportPreview:
    """In-memory, read-only preview returned by :func:`preview_import`."""

    source_dir: Path
    category: str
    roots: tuple[RootProposal, ...] = ()
    container_depth: int = 1

    @property
    def root_paths(self) -> tuple[Path, ...]:
        return tuple(root.path for root in self.roots)

    @property
    def root_count(self) -> int:
        return len(self.roots)

    @property
    def new_root_count(self) -> int:
        return sum(1 for root in self.roots if not root.existing)

    @property
    def existing_root_count(self) -> int:
        return sum(1 for root in self.roots if root.existing)

    @property
    def candidates(self) -> tuple[ImportCandidate, ...]:
        return tuple(candidate for root in self.roots for candidate in root.candidates)

    @property
    def candidate_count(self) -> int:
        return sum(root.candidate_count for root in self.roots)

    @property
    def total_candidates(self) -> int:
        """Alias of :attr:`candidate_count` (total before any selection)."""
        return self.candidate_count

    @property
    def new_candidate_count(self) -> int:
        return sum(root.new_candidate_count for root in self.roots)

    @property
    def existing_candidate_count(self) -> int:
        return sum(root.existing_candidate_count for root in self.roots)

    @property
    def needs_exe_choice_count(self) -> int:
        return sum(root.needs_exe_choice_count for root in self.roots)

    @property
    def no_exe_count(self) -> int:
        return sum(root.no_exe_count for root in self.roots)

    @property
    def category_folder_name(self) -> str:
        """Localised default folder name for the category (display helper)."""
        return CATEGORY_FOLDER_NAMES[self.category]


@dataclass(frozen=True, slots=True)
class ImportFailure:
    """A selected root that could not be registered or scanned."""

    root_path: str
    message: str
    root_id: int | None = None


@dataclass(frozen=True, slots=True)
class ImportCommitResult:
    """Outcome of :func:`apply_import`; counts are derived from the fields below."""

    category: str
    selected_root_paths: tuple[str, ...] = ()
    skipped_root_paths: tuple[str, ...] = ()
    root_ids: tuple[int, ...] = ()
    added_root_ids: tuple[int, ...] = ()
    reused_root_ids: tuple[int, ...] = ()
    scan_results: tuple[RootScanResult, ...] = ()
    failures: tuple[ImportFailure, ...] = ()
    game_actions_created: int = 0
    game_action_item_ids: tuple[int, ...] = ()

    @property
    def added_roots(self) -> int:
        return len(self.added_root_ids)

    @property
    def reused_roots(self) -> int:
        return len(self.reused_root_ids)

    @property
    def skipped_roots(self) -> int:
        return len(self.skipped_root_paths)

    @property
    def failed_roots(self) -> int:
        return len(self.failures)

    @property
    def added_item_ids(self) -> tuple[int, ...]:
        """Ids inserted for the first time by the scans of this import."""
        return tuple(item_id for result in self.scan_results for item_id in result.new_item_ids)

    @property
    def added_items(self) -> int:
        return len(self.added_item_ids)

    @property
    def indexed_items(self) -> int:
        """Entries refreshed by the scans (new + already indexed)."""
        return sum(result.indexed for result in self.scan_results)

    @property
    def existing_items(self) -> int:
        """Entries that already had a catalog row and were refreshed by the scan."""
        return self.indexed_items - self.added_items

    @property
    def scanned_roots(self) -> int:
        return sum(1 for result in self.scan_results if result.status == "scanned")

    @property
    def ok(self) -> bool:
        return not self.failures


# --------------------------------------------------------------------------- filesystem helpers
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
    try:
        return entry.is_dir()
    except OSError:
        return False


def _entry_is_file(entry: os.DirEntry) -> bool:
    try:
        return entry.is_file()
    except OSError:
        return False


def _path_key(path: Path | str) -> str:
    """Normalised absolute path key (case-insensitive on Windows)."""
    try:
        resolved = Path(path).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        resolved = Path(os.path.abspath(os.fspath(path)))
    return os.path.normcase(str(resolved))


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
def _coerce_path_text(value: object, *, non_path: str, empty: str) -> str:
    if not isinstance(value, (str, os.PathLike)):
        raise ImportPreviewError(non_path)
    try:
        raw = os.fspath(value)
    except TypeError as exc:  # pragma: no cover - guarded by the isinstance check
        raise ImportPreviewError(non_path) from exc
    if isinstance(raw, bytes) or not raw.strip():
        raise ImportPreviewError(empty)
    return raw


def _validate_source(source_dir: object) -> Path:
    raw = _coerce_path_text(
        source_dir,
        non_path="The source folder must be a path.",
        empty="The source folder path must not be empty.",
    )
    try:
        candidate = Path(raw).expanduser()
        if not candidate.exists():
            raise ImportPreviewError(f"The source folder does not exist: {candidate}")
        if not candidate.is_dir():
            raise ImportPreviewError(f"The source path is not a folder: {candidate}")
        resolved = candidate.resolve(strict=True)
        # Surface permission problems for the source itself instead of quietly
        # reporting "no candidates" for an unreadable folder.
        with os.scandir(resolved):
            pass
    except ImportPreviewError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise ImportPreviewError(f"Cannot read the source folder {source_dir}: {exc}") from exc
    return resolved


def _root_record_path(record: RootRecord) -> Path:
    return (
        record.resolved_root if record.resolved_root is not None else Path(record.last_known_path)
    )


def _existing_roots_by_path(library: LibraryService, category: str) -> dict[str, RootRecord]:
    mapping: dict[str, RootRecord] = {}
    for root in library.list_roots(category):
        mapping.setdefault(_path_key(_root_record_path(root)), root)
    return mapping


def _existing_items_by_root(
    library: LibraryService, root_ids: Iterable[int]
) -> dict[int, dict[str, int]]:
    ids = sorted(set(root_ids))
    if not ids:
        return {}
    result: dict[int, dict[str, int]] = {}
    connection = library.database.connect()
    try:
        # Stay below SQLite's bound-variable limit for large root selections.
        for offset in range(0, len(ids), 500):
            chunk = ids[offset : offset + 500]
            placeholders = ", ".join("?" for _ in chunk)
            rows = connection.execute(
                "SELECT id, root_id, relative_path FROM library_items "
                f"WHERE root_id IN ({placeholders})",
                chunk,
            ).fetchall()
            for row in rows:
                result.setdefault(int(row["root_id"]), {})[str(row["relative_path"]).casefold()] = (
                    int(row["id"])
                )
    finally:
        connection.close()
    return result


def _apply_existing(
    candidates: Iterable[ImportCandidate], items: dict[str, int]
) -> tuple[ImportCandidate, ...]:
    if not items:
        return tuple(candidates)
    updated: list[ImportCandidate] = []
    for candidate in candidates:
        item_id = items.get(candidate.relative_path.casefold())
        if item_id is None:
            updated.append(candidate)
        else:
            updated.append(replace(candidate, existing=True, existing_item_id=item_id))
    return tuple(updated)


def preview_import(
    source_dir: Path | str,
    category: str,
    library: LibraryService,
    *,
    container_depth: int = 1,
    cancel: Callable[[], bool] | None = None,
) -> ImportPreview:
    """Build a read-only import preview for ``source_dir`` and ``category``.

    ``container_depth=0`` only proposes the source itself; the default ``1``
    also proposes classification folders one level below the source.  For
    non-game categories the source is always the single proposed root and the
    depth is ignored.

    ``cancel``, when given, is polled during directory traversal and candidate
    processing.  A truthy result raises :class:`ImportPreviewCancelled` (an
    :class:`ImportPreviewError`) instead of returning a partial preview.

    Raises :class:`ImportPreviewError` (a :class:`LibraryError` subclass) for a
    missing/non-folder source, an unknown folder category or an invalid depth.
    """
    if not isinstance(category, str) or category not in FOLDER_CATEGORIES:
        raise ImportPreviewError(
            f"Unknown folder category: {category!r}. Expected one of {FOLDER_CATEGORIES}."
        )
    if isinstance(container_depth, bool) or not isinstance(container_depth, int):
        raise ImportPreviewError("container_depth must be a non-negative integer.")
    if container_depth < 0:
        raise ImportPreviewError("container_depth must be a non-negative integer.")
    if cancel is not None and not callable(cancel):
        raise ImportPreviewError("cancel must be callable.")

    _check_cancel(cancel)
    source = _validate_source(source_dir)
    roots_by_path = _existing_roots_by_path(library, category)
    proposals: list[RootProposal] = []
    if category == "games":
        discovered = _discover_game_roots(source, container_depth, cancel=cancel)
        for root_path, depth, game_candidates in discovered:
            _check_cancel(cancel)
            matched = roots_by_path.get(_path_key(root_path))
            existing_root_id = matched.id if matched is not None else None
            items: dict[str, int] = {}
            if matched is not None:
                items = _existing_items_by_root(library, [matched.id]).get(matched.id, {})
            proposals.append(
                RootProposal(
                    path=root_path,
                    category=category,
                    existing_root_id=existing_root_id,
                    candidates=_apply_existing(game_candidates, items),
                    container_depth=depth,
                )
            )
    else:
        snapshot = _FolderSnapshot(source)
        matched = roots_by_path.get(_path_key(source))
        existing_root_id = matched.id if matched is not None else None
        items = {}
        if matched is not None:
            items = _existing_items_by_root(library, [matched.id]).get(matched.id, {})
        entry_candidates: list[ImportCandidate] = []
        for entry in snapshot.entries:
            _check_cancel(cancel)
            if is_ignored_name(entry.name):
                continue
            if _entry_is_dir(entry):
                kind = "folder"
                is_archive = False
            elif _entry_is_file(entry):
                suffix = Path(entry.name).suffix.casefold()
                kind = suffix.lstrip(".") or "file"
                is_archive = suffix in ARCHIVE_EXTENSIONS
            else:
                continue
            entry_candidates.append(
                ImportCandidate(
                    path=Path(entry.path),
                    name=entry.name,
                    relative_path=entry.name,
                    kind=kind,
                    is_archive=is_archive,
                )
            )
        proposals.append(
            RootProposal(
                path=source,
                category=category,
                existing_root_id=existing_root_id,
                candidates=_apply_existing(entry_candidates, items),
            )
        )

    return ImportPreview(
        source_dir=source,
        category=category,
        roots=tuple(proposals),
        container_depth=container_depth,
    )


# --------------------------------------------------------------------------- apply
def _normalize_exe_choices(
    preview: ImportPreview, exe_choices: Mapping[Any, Any] | None
) -> dict[str, Path]:
    """Validate explicit per-candidate executable choices before any write."""
    if exe_choices is None:
        return {}
    if not isinstance(exe_choices, Mapping):
        raise ImportPreviewError("exe_choices must be a mapping of candidate path to executable.")
    candidates = {_path_key(candidate.path): candidate for candidate in preview.candidates}
    normalized: dict[str, Path] = {}
    for raw_key, raw_value in exe_choices.items():
        key_text = _coerce_path_text(
            raw_key,
            non_path="exe_choices keys must be candidate paths.",
            empty="exe_choices keys must be candidate paths.",
        )
        key = _path_key(key_text)
        candidate = candidates.get(key)
        if candidate is None:
            raise ImportPreviewError(f"Not a previewed candidate folder: {key_text}")
        if not candidate.exe_candidates:
            raise ImportPreviewError(
                f"The candidate has no top-level executable to choose: {candidate.path}"
            )
        value_text = _coerce_path_text(
            raw_value,
            non_path="exe_choices values must be executable paths or file names.",
            empty="exe_choices values must be executable paths or file names.",
        )
        value = Path(value_text)
        if not value.is_absolute():
            value = candidate.path / value
        matched = next(
            (
                executable
                for executable in candidate.exe_candidates
                if _path_key(executable) == _path_key(value)
            ),
            None,
        )
        if matched is None:
            raise ImportPreviewError(
                f"The executable {value} is not a top-level candidate of {candidate.path}."
            )
        normalized[key] = matched
    return normalized


def _create_default_game_actions(
    library: LibraryService,
    selected: list[RootProposal],
    root_ids_by_key: dict[str, int],
    scan_results: tuple[RootScanResult, ...],
    exe_choices: dict[str, Path],
    failures: list[ImportFailure],
) -> tuple[list[int], list[int]]:
    """Create default launch actions for imported game folders without one."""
    scanned_roots = {result.root_id for result in scan_results if result.status == "scanned"}
    root_ids = sorted(scanned_roots)
    if not root_ids:
        return [], []
    items_by_root = _existing_items_by_root(library, root_ids)
    items_by_id = library.get_items_by_ids(
        [item_id for items in items_by_root.values() for item_id in items.values()]
    )
    created_ids: list[int] = []
    service = GameService(library.database)
    for proposal in selected:
        root_id = root_ids_by_key.get(_path_key(proposal.path))
        if root_id is None or root_id not in scanned_roots:
            continue
        items = items_by_root.get(root_id, {})
        for candidate in proposal.candidates:
            if not candidate.exe_candidates:
                continue
            executable = exe_choices.get(_path_key(candidate.path)) or candidate.suggested_exe
            if executable is None:
                continue
            item_id = items.get(candidate.relative_path.casefold())
            if item_id is None:
                continue
            item = items_by_id.get(item_id)
            if item is None or item.kind != "folder":
                continue
            try:
                actions = service.list_actions(item.id)
                if any(action.is_default for action in actions):
                    # Never replace a launch configuration the user already has.
                    continue
                service.create_action(
                    item,
                    name=DEFAULT_ACTION_NAME,
                    executable_path=executable,
                    is_default=True,
                )
            except (GameError, OSError, sqlite3.Error) as exc:
                failures.append(
                    ImportFailure(
                        str(proposal.path),
                        f"Default launch action for {candidate.name}: {exc}",
                        root_id=root_id,
                    )
                )
                continue
            created_ids.append(item.id)
    return created_ids, sorted(set(created_ids))


def apply_import(
    preview: ImportPreview,
    selected_root_paths: Iterable[Path | str],
    library: LibraryService,
    *,
    exe_choices: Mapping[str, Path | str] | None = None,
) -> ImportCommitResult:
    """Register and scan the selected preview roots; nothing else is imported.

    Only roots present in ``preview`` may be selected.  Unknown paths raise
    :class:`ImportPreviewError` before any write.  Existing roots are reused
    (matched fresh against ``library`` by category + path, so a preview may
    safely be applied again); new roots go through ``library.add_root`` and are
    then scanned.  All successfully prepared roots are scanned together with
    ``library.scan(root_ids=...)``.

    ``exe_choices`` maps a previewed candidate folder path to one of its
    top-level executables.  The chosen executable (or the ranked suggestion
    when omitted) becomes the default ``game_actions`` row for that game folder
    after a successful scan.  Existing default actions are left untouched.
    Each selected root also records import metadata in ``root_scan_rules``.

    Per-root failures are returned in ``failures`` while other roots continue.
    """
    category = preview.category
    if not isinstance(category, str) or category not in FOLDER_CATEGORIES:
        raise ImportPreviewError(
            f"Unknown folder category: {category!r}. Expected one of {FOLDER_CATEGORIES}."
        )
    if isinstance(selected_root_paths, (str, bytes, os.PathLike)):
        raise ImportPreviewError("selected_root_paths must be an iterable of root paths.")
    normalized_exe_choices = _normalize_exe_choices(preview, exe_choices)

    root_by_key: dict[str, RootProposal] = {}
    for root in preview.roots:
        key = _path_key(root.path)
        if key in root_by_key:
            raise ImportPreviewError(f"The preview contains the root more than once: {root.path}")
        root_by_key[key] = root

    try:
        requested_keys = [_path_key(path) for path in selected_root_paths]
    except TypeError as exc:
        raise ImportPreviewError("selected_root_paths must be an iterable of root paths.") from exc
    unknown = [key for key in requested_keys if key not in root_by_key]
    if unknown:
        raise ImportPreviewError(
            "These roots are not part of this preview: " + ", ".join(sorted(set(unknown)))
        )
    selected_keys = set(requested_keys)
    selected = [root for root in preview.roots if _path_key(root.path) in selected_keys]
    skipped = tuple(
        str(root.path) for root in preview.roots if _path_key(root.path) not in selected_keys
    )
    selected_text = tuple(str(root.path) for root in selected)
    if not selected:
        return ImportCommitResult(
            category=category,
            selected_root_paths=(),
            skipped_root_paths=skipped,
        )

    current_roots = _existing_roots_by_path(library, category)
    root_ids: list[int] = []
    added_root_ids: list[int] = []
    reused_root_ids: list[int] = []
    failures: list[ImportFailure] = []
    root_paths_by_id: dict[int, str] = {}
    root_ids_by_key: dict[str, int] = {}
    import_metadata = {
        "category": category,
        "source": str(preview.source_dir),
        "container_depth": preview.container_depth,
    }

    def record_scan_rules(root_id: int, proposal: RootProposal) -> None:
        try:
            library.merge_scan_rules(
                root_id,
                {"import": {**import_metadata, "container_depth": proposal.container_depth}},
            )
        except (LibraryError, ScanRulesError, sqlite3.Error) as exc:
            failures.append(
                ImportFailure(str(proposal.path), f"Scan rules: {exc}", root_id=root_id)
            )

    for proposal in selected:
        key = _path_key(proposal.path)
        existing = current_roots.get(key)
        if existing is not None:
            reused_root_ids.append(existing.id)
            root_ids.append(existing.id)
            root_paths_by_id[existing.id] = str(proposal.path)
            root_ids_by_key[key] = existing.id
            record_scan_rules(existing.id, proposal)
            continue
        try:
            record = library.add_root(category, proposal.path)
        except (LibraryError, OSError, sqlite3.Error) as exc:
            failures.append(ImportFailure(str(proposal.path), str(exc) or type(exc).__name__))
            continue
        added_root_ids.append(record.id)
        root_ids.append(record.id)
        root_paths_by_id[record.id] = str(proposal.path)
        root_ids_by_key[key] = record.id
        record_scan_rules(record.id, proposal)

    scan_results: tuple[RootScanResult, ...] = ()
    if root_ids:
        report = library.scan(root_ids=tuple(root_ids))
        scan_results = tuple(report.roots)
        for result in scan_results:
            if result.status == "scanned":
                continue
            message = result.error or (
                "offline" if result.status == "offline" else f"scan status: {result.status}"
            )
            failures.append(
                ImportFailure(
                    root_paths_by_id.get(result.root_id, result.path or ""),
                    message,
                    root_id=result.root_id,
                )
            )

    action_item_ids: list[int] = []
    unique_action_ids: list[int] = []
    if category == "games" and normalized_exe_choices is not None:
        action_item_ids, unique_action_ids = _create_default_game_actions(
            library,
            selected,
            root_ids_by_key,
            scan_results,
            normalized_exe_choices,
            failures,
        )

    return ImportCommitResult(
        category=category,
        selected_root_paths=selected_text,
        skipped_root_paths=skipped,
        root_ids=tuple(root_ids),
        added_root_ids=tuple(added_root_ids),
        reused_root_ids=tuple(reused_root_ids),
        scan_results=scan_results,
        failures=tuple(failures),
        game_actions_created=len(action_item_ids),
        game_action_item_ids=tuple(unique_action_ids),
    )


__all__ = [
    "ARCHIVE_EXTENSIONS",
    "ENGINE_ELECTRON",
    "ENGINE_GAMEMAKER",
    "ENGINE_GODOT",
    "ENGINE_RENPY",
    "ENGINE_RPGMAKER",
    "ENGINE_RPG_MAKER_MV_MZ",
    "ENGINE_UNITY",
    "ENGINE_UNKNOWN",
    "ENGINE_UNREAL",
    "ENGINES",
    "GameCandidate",
    "ImportCandidate",
    "ImportCommitResult",
    "ImportFailure",
    "ImportPreview",
    "ImportPreviewCancelled",
    "ImportPreviewError",
    "RootProposal",
    "apply_import",
    "preview_import",
]
