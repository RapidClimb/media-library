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

from .import_commit import __all__ as __all__
from .import_commit import _apply_existing as _apply_existing
from .import_commit import _coerce_path_text as _coerce_path_text
from .import_commit import _create_default_game_actions as _create_default_game_actions
from .import_commit import _existing_items_by_root as _existing_items_by_root
from .import_commit import _existing_roots_by_path as _existing_roots_by_path
from .import_commit import _normalize_exe_choices as _normalize_exe_choices
from .import_commit import _root_record_path as _root_record_path
from .import_commit import _validate_source as _validate_source
from .import_commit import apply_import as apply_import
from .import_commit import preview_import as preview_import
from .import_discovery import _GENERIC_LAUNCH_STEMS as _GENERIC_LAUNCH_STEMS
from .import_discovery import _candidate_folders as _candidate_folders
from .import_discovery import _check_cancel as _check_cancel
from .import_discovery import _classify_game_folder as _classify_game_folder
from .import_discovery import _common_prefix_length as _common_prefix_length
from .import_discovery import _detect_engine as _detect_engine
from .import_discovery import _discover_game_roots as _discover_game_roots
from .import_discovery import _entry_is_dir as _entry_is_dir
from .import_discovery import _entry_is_file as _entry_is_file
from .import_discovery import _FolderSnapshot as _FolderSnapshot
from .import_discovery import _is_helper_exe as _is_helper_exe
from .import_discovery import _name_key as _name_key
from .import_discovery import _rank_exe_candidates as _rank_exe_candidates
from .import_discovery import _scan_entries as _scan_entries
from .import_models import _HELPER_EXE_NAMES as _HELPER_EXE_NAMES
from .import_models import _HELPER_EXE_PREFIXES as _HELPER_EXE_PREFIXES
from .import_models import _RUNTIME_HOST_EXES as _RUNTIME_HOST_EXES
from .import_models import ARCHIVE_EXTENSIONS as ARCHIVE_EXTENSIONS
from .import_models import ENGINE_ELECTRON as ENGINE_ELECTRON
from .import_models import ENGINE_GAMEMAKER as ENGINE_GAMEMAKER
from .import_models import ENGINE_GODOT as ENGINE_GODOT
from .import_models import ENGINE_RENPY as ENGINE_RENPY
from .import_models import ENGINE_RPG_MAKER_MV_MZ as ENGINE_RPG_MAKER_MV_MZ
from .import_models import ENGINE_RPGMAKER as ENGINE_RPGMAKER
from .import_models import ENGINE_UNITY as ENGINE_UNITY
from .import_models import ENGINE_UNKNOWN as ENGINE_UNKNOWN
from .import_models import ENGINE_UNREAL as ENGINE_UNREAL
from .import_models import ENGINES as ENGINES
from .import_models import GameCandidate as GameCandidate
from .import_models import ImportCandidate as ImportCandidate
from .import_models import ImportCommitResult as ImportCommitResult
from .import_models import ImportFailure as ImportFailure
from .import_models import ImportPreview as ImportPreview
from .import_models import ImportPreviewCancelled as ImportPreviewCancelled
from .import_models import ImportPreviewError as ImportPreviewError
from .import_models import RootProposal as RootProposal
from .import_models import _path_key as _path_key
