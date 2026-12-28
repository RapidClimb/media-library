"""Import preview constants, errors and data models."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .library import (
    LibraryError,
    RootScanResult,
)

if TYPE_CHECKING:
    from .errors import AppError


def _path_key(path: Path | str) -> str:
    """Normalised absolute path key (case-insensitive on Windows)."""
    try:
        resolved = Path(path).expanduser().resolve(strict=False)
    except OSError, RuntimeError, ValueError:
        resolved = Path(os.path.abspath(os.fspath(path)))
    return os.path.normcase(str(resolved))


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

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        from .errors import to_app_error

        return to_app_error(self)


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
