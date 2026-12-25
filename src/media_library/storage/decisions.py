"""Session-bound review decisions for duplicate / similar cleanup (N-13).

The store is in memory only: nothing is persisted, deleted, moved, renamed or
written while the user reviews groups.  The single explicit write path is
:meth:`DecisionSession.export_json`, called only after the user picks a target
file, and it writes the read-only cleanup record itself, never the media files.

For every group the user may pick one *primary* file (the one to keep) and mark
each remaining file as:

* ``duplicate`` - a duplicate candidate; only these enter the cleanup list;
* ``alternative`` - a similar alternative worth keeping as a variant;
* ``unrelated`` - a false positive to ignore.

Every mutation is undoable one step at a time.  A group counts as processed as
soon as it has a primary or any mark, which drives the "unprocessed only"
filter.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .duplicates import DuplicateGroup, DuplicateReport
from .similar_images import SimilarImageGroup, SimilarImageReport

KIND_DUPLICATE = "duplicate"
KIND_SIMILAR = "similar"
KINDS = (KIND_DUPLICATE, KIND_SIMILAR)

MARK_DUPLICATE = "duplicate"
MARK_ALTERNATIVE = "alternative"
MARK_UNRELATED = "unrelated"
DECISION_MARKS = (MARK_DUPLICATE, MARK_ALTERNATIVE, MARK_UNRELATED)

ROLE_PRIMARY = "primary"
ROLE_UNMARKED = "unmarked"

EXPORT_FORMAT = "media-library-cleanup-decisions"
EXPORT_VERSION = 1
UNDO_LIMIT = 2000


@dataclass(frozen=True, slots=True)
class DecisionFile:
    """One file inside a review group (path is the absolute display path)."""

    path: str
    relative_path: str
    size_bytes: int = 0


@dataclass(frozen=True, slots=True)
class DecisionGroupSpec:
    """Immutable group definition handed to :class:`DecisionSession`."""

    key: str
    files: tuple[DecisionFile, ...]
    evidence: str = ""


@dataclass(frozen=True, slots=True)
class CleanupEntry:
    """One read-only cleanup candidate (a file marked as duplicate candidate)."""

    group_key: str
    path: str
    relative_path: str
    size_bytes: int
    available: bool


@dataclass(frozen=True, slots=True)
class DecisionCounts:
    groups: int
    processed: int
    unprocessed: int
    primary_chosen: int
    duplicate: int
    alternative: int
    unrelated: int
    unmarked: int


@dataclass(frozen=True, slots=True)
class _Snapshot:
    key: str
    primary: str | None
    marks: tuple[tuple[str, str], ...]


class DecisionSession:
    """In-memory decisions for one duplicate or similar review dialog session."""

    def __init__(self, kind: str, groups: Sequence[DecisionGroupSpec]) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown decision kind: {kind!r}")
        self.kind = kind
        self._groups: dict[str, DecisionGroupSpec] = {}
        self._order: list[str] = []
        for spec in groups:
            if spec.key in self._groups:
                raise ValueError(f"duplicate group key: {spec.key!r}")
            if not spec.files:
                raise ValueError(f"group {spec.key!r} has no files")
            paths = [file.path for file in spec.files]
            if len(set(paths)) != len(paths):
                raise ValueError(f"group {spec.key!r} repeats a file")
            self._groups[spec.key] = spec
            self._order.append(spec.key)
        self._primary: dict[str, str] = {}
        self._marks: dict[str, dict[str, str]] = {}
        self._undo: list[_Snapshot] = []

    # ------------------------------------------------------------------ reads
    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    def group_keys(self) -> tuple[str, ...]:
        return tuple(self._order)

    def group(self, key: str) -> DecisionGroupSpec:
        return self._groups[key]

    def files(self, key: str) -> tuple[DecisionFile, ...]:
        return self._groups[key].files

    def primary(self, key: str) -> str | None:
        self._groups[key]
        return self._primary.get(key)

    def marks(self, key: str) -> dict[str, str]:
        self._groups[key]
        return dict(self._marks.get(key, {}))

    def mark_of(self, key: str, path: str) -> str:
        self._groups[key]
        return self._marks.get(key, {}).get(path, "")

    def role_of(self, key: str, path: str) -> str:
        """Return ``primary``, a mark, or ``unmarked`` for one file in *key*."""
        if self.primary(key) == path:
            return ROLE_PRIMARY
        return self.mark_of(key, path) or ROLE_UNMARKED

    def is_processed(self, key: str) -> bool:
        self._groups[key]
        return key in self._primary or bool(self._marks.get(key))

    def unprocessed_keys(self) -> tuple[str, ...]:
        return tuple(key for key in self._order if not self.is_processed(key))

    def counts(self) -> DecisionCounts:
        processed = 0
        primary_chosen = 0
        duplicate = alternative = unrelated = unmarked = 0
        for key in self._order:
            group = self._groups[key]
            primary = self._primary.get(key)
            marks = self._marks.get(key, {})
            if primary is not None or marks:
                processed += 1
            if primary is not None:
                primary_chosen += 1
            for file in group.files:
                if file.path == primary:
                    continue
                mark = marks.get(file.path, "")
                if mark == MARK_DUPLICATE:
                    duplicate += 1
                elif mark == MARK_ALTERNATIVE:
                    alternative += 1
                elif mark == MARK_UNRELATED:
                    unrelated += 1
                else:
                    unmarked += 1
        total = len(self._order)
        return DecisionCounts(
            groups=total,
            processed=processed,
            unprocessed=total - processed,
            primary_chosen=primary_chosen,
            duplicate=duplicate,
            alternative=alternative,
            unrelated=unrelated,
            unmarked=unmarked,
        )

    def count_marks(self, mark: str) -> int:
        if mark == MARK_DUPLICATE:
            return self.counts().duplicate
        if mark == MARK_ALTERNATIVE:
            return self.counts().alternative
        if mark == MARK_UNRELATED:
            return self.counts().unrelated
        raise ValueError(f"unknown decision mark: {mark!r}")

    def cleanup_candidates(self, *, check_exists: bool = True) -> tuple[CleanupEntry, ...]:
        """Files marked as duplicate candidates, in group order.

        ``available`` is a read-only ``is_file`` probe at call time; it never
        opens or modifies the file.  Missing files stay in the list with
        ``available=False`` so the cleanup record stays honest.
        """
        entries: list[CleanupEntry] = []
        for key in self._order:
            marks = self._marks.get(key, {})
            if not marks:
                continue
            for file in self._groups[key].files:
                if marks.get(file.path) != MARK_DUPLICATE:
                    continue
                entries.append(
                    CleanupEntry(
                        group_key=key,
                        path=file.path,
                        relative_path=file.relative_path,
                        size_bytes=file.size_bytes,
                        available=Path(file.path).is_file() if check_exists else True,
                    )
                )
        return tuple(entries)

    def cleanup_paths(self) -> tuple[str, ...]:
        """Absolute paths of cleanup candidates that are still on disk."""
        return tuple(entry.path for entry in self.cleanup_candidates() if entry.available)

    def copy_text(self) -> str:
        """Newline-joined available cleanup paths for the clipboard."""
        return "\n".join(self.cleanup_paths())

    def build_export(self) -> dict[str, object]:
        """JSON-serialisable snapshot of every decision and the cleanup list."""
        counts = self.counts()
        groups: list[dict[str, object]] = []
        for key in self._order:
            spec = self._groups[key]
            primary = self._primary.get(key)
            files: list[dict[str, object]] = []
            for file in spec.files:
                files.append(
                    {
                        "path": file.path,
                        "relative_path": file.relative_path,
                        "size_bytes": file.size_bytes,
                        "decision": self.role_of(key, file.path),
                        "available": Path(file.path).is_file(),
                    }
                )
            groups.append(
                {
                    "key": key,
                    "evidence": spec.evidence,
                    "primary": primary,
                    "processed": self.is_processed(key),
                    "files": files,
                }
            )
        candidates = [
            {
                "group_key": entry.group_key,
                "path": entry.path,
                "relative_path": entry.relative_path,
                "size_bytes": entry.size_bytes,
                "available": entry.available,
            }
            for entry in self.cleanup_candidates()
        ]
        return {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "kind": self.kind,
            "read_only": True,
            "summary": {
                "groups": counts.groups,
                "processed": counts.processed,
                "unprocessed": counts.unprocessed,
                "primary_chosen": counts.primary_chosen,
                "duplicate": counts.duplicate,
                "alternative": counts.alternative,
                "unrelated": counts.unrelated,
                "unmarked": counts.unmarked,
            },
            "groups": groups,
            "cleanup_candidates": candidates,
            "copy_paths": [entry.path for entry in self.cleanup_candidates() if entry.available],
        }

    def export_json(self, target: str | Path) -> Path:
        """Write :meth:`build_export` to *target* (explicit user-chosen file).

        This is the only method that writes to disk and it only writes the
        chosen JSON file; media files are never opened for writing.
        """
        path = Path(target)
        payload = json.dumps(self.build_export(), ensure_ascii=False, indent=2)
        path.write_text(payload + "\n", encoding="utf-8")
        return path

    # ------------------------------------------------------------------ writes
    def set_primary(self, key: str, path: str) -> bool:
        """Make *path* the group's primary file; clears any mark on it."""
        self._require_member(key, path)
        primary = self._primary.get(key)
        marks = dict(self._marks.get(key, {}))
        marks.pop(path, None)
        if primary == path and marks == self._marks.get(key, {}):
            return False
        self._push(key)
        self._primary[key] = path
        if marks:
            self._marks[key] = marks
        else:
            self._marks.pop(key, None)
        return True

    def set_mark(self, key: str, path: str, mark: str) -> bool:
        """Set or clear (``""``) *path*'s mark; the primary cannot be marked."""
        self._require_member(key, path)
        if mark not in ("", *DECISION_MARKS):
            raise ValueError(f"unknown decision mark: {mark!r}")
        if self._primary.get(key) == path:
            if mark == "":
                return False
            raise ValueError("the primary file cannot be marked")
        marks = dict(self._marks.get(key, {}))
        if mark:
            marks[path] = mark
        else:
            marks.pop(path, None)
        if marks == self._marks.get(key, {}):
            return False
        self._push(key)
        if marks:
            self._marks[key] = marks
        else:
            self._marks.pop(key, None)
        return True

    def mark_group_unrelated(self, key: str) -> bool:
        """Keep the first file (or current primary) and mark the rest unrelated."""
        spec = self._groups[key]
        primary = self._primary.get(key) or spec.files[0].path
        marks = {file.path: MARK_UNRELATED for file in spec.files if file.path != primary}
        if self._primary.get(key) == primary and self._marks.get(key, {}) == marks:
            return False
        self._push(key)
        self._primary[key] = primary
        if marks:
            self._marks[key] = marks
        else:
            self._marks.pop(key, None)
        return True

    def undo(self) -> str | None:
        """Restore the state before the last decision; return its group key."""
        if not self._undo:
            return None
        snapshot = self._undo.pop()
        if snapshot.primary is None:
            self._primary.pop(snapshot.key, None)
        else:
            self._primary[snapshot.key] = snapshot.primary
        marks = dict(snapshot.marks)
        if marks:
            self._marks[snapshot.key] = marks
        else:
            self._marks.pop(snapshot.key, None)
        return snapshot.key

    # ------------------------------------------------------------------ helpers
    def _require_member(self, key: str, path: str) -> DecisionGroupSpec:
        spec = self._groups[key]
        if not any(file.path == path for file in spec.files):
            raise ValueError(f"file {path!r} is not in group {key!r}")
        return spec

    def _push(self, key: str) -> None:
        self._undo.append(
            _Snapshot(
                key=key,
                primary=self._primary.get(key),
                marks=tuple(sorted(self._marks.get(key, {}).items())),
            )
        )
        if len(self._undo) > UNDO_LIMIT:
            del self._undo[: len(self._undo) - UNDO_LIMIT]


def _decision_file(record) -> DecisionFile:
    return DecisionFile(
        path=str(record.path),
        relative_path=record.relative_path or Path(record.path).name,
        size_bytes=record.size_bytes,
    )


def duplicate_group_specs(report: DuplicateReport) -> tuple[DecisionGroupSpec, ...]:
    """Build stable review-group definitions from a duplicate scan report."""
    specs = []
    for group in report.groups:
        specs.append(_duplicate_spec(group))
    return tuple(specs)


def _duplicate_spec(group: DuplicateGroup) -> DecisionGroupSpec:
    return DecisionGroupSpec(
        key=f"dup:{group.digest}:{group.size_bytes}",
        files=tuple(_decision_file(record) for record in group.files),
        evidence=group.digest,
    )


def similar_group_specs(report: SimilarImageReport) -> tuple[DecisionGroupSpec, ...]:
    """Build review-group definitions from a perceptual similarity report."""
    return tuple(_similar_spec(index, group) for index, group in enumerate(report.groups, start=1))


def _similar_spec(index: int, group: SimilarImageGroup) -> DecisionGroupSpec:
    return DecisionGroupSpec(
        key=f"sim:{index}",
        files=tuple(_decision_file(record) for record in group.files),
        evidence=f"max_distance={group.max_distance}",
    )


def duplicate_session(report: DuplicateReport) -> DecisionSession:
    """Create a fresh in-memory decision session for a duplicate report."""
    return DecisionSession(KIND_DUPLICATE, duplicate_group_specs(report))


def similar_session(report: SimilarImageReport) -> DecisionSession:
    """Create a fresh in-memory decision session for a similarity report."""
    return DecisionSession(KIND_SIMILAR, similar_group_specs(report))
