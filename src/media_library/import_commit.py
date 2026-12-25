"""Selection validation and the confirmed import commit."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from .games import DEFAULT_ACTION_NAME, GameError, GameService
from .import_discovery import (
    _check_cancel,
    _discover_game_roots,
    _entry_is_dir,
    _entry_is_file,
    _FolderSnapshot,
    _path_key,
)
from .import_models import (
    ARCHIVE_EXTENSIONS,
    ENGINE_ELECTRON,
    ENGINE_GAMEMAKER,
    ENGINE_GODOT,
    ENGINE_RENPY,
    ENGINE_RPG_MAKER_MV_MZ,
    ENGINE_RPGMAKER,
    ENGINE_UNITY,
    ENGINE_UNKNOWN,
    ENGINE_UNREAL,
    ENGINES,
    GameCandidate,
    ImportCandidate,
    ImportCommitResult,
    ImportFailure,
    ImportPreview,
    ImportPreviewCancelled,
    ImportPreviewError,
    RootProposal,
)
from .library import (
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryService,
    RootRecord,
    RootScanResult,
    is_ignored_name,
)
from .scan_rules import ScanRulesError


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
