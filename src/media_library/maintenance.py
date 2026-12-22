"""Maintenance center services: root health, relocation, fingerprints, relinking, undo.

Only catalog rows are changed here: no file on disk is moved, renamed, or
deleted, and ``library_items`` rows (ids, metadata, relative paths) are never
touched by a root relocation. A missing item can be merged with a non-missing
fingerprint-identical candidate while keeping the missing item's id and user
data; the candidate row is removed. Every successful relocation or relink is
recorded in ``maintenance_history`` so it can be undone later.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .database import Database
from .fingerprint_index import (
    FingerprintIndex,
    FingerprintIndexError,
    FingerprintRefreshReport,
    StoredFingerprint,
)
from .identity import Fingerprint, FingerprintError, fingerprint_path
from .library.models import CATEGORY_ORDER, item_is_missing, missing_item_predicate
from .library.volumes import VolumeResolver, WindowsVolumeResolver, resolve_root_folder
from .search_index import rebuild_database_index

if TYPE_CHECKING:
    from .library.service import LibraryService

logger = logging.getLogger(__name__)

#: The root directory resolves and is a directory.
STATE_ONLINE = "online"
#: The stored volume serial is not mounted anywhere right now.
STATE_VOLUME_OFFLINE = "volume_offline"
#: The volume is mounted, but the stored relative directory is missing or not a directory.
STATE_PATH_MISSING = "path_missing"

# The library_roots columns written by relocate_root and restored by undo.
_ROOT_PATH_FIELDS = ("volume_serial", "volume_label", "relative_path", "last_known_path")

_HISTORY_KIND_ROOT_RELOCATE = "root_relocate"
_HISTORY_KIND_ITEM_RELINK = "item_relink"
_CONFLICT_MESSAGE = "Another library root already uses this folder in this category."
_ITEM_CHANGED_MESSAGE = (
    "Cannot undo: this library item has changed since that relocation. Undo newer changes first."
)

# Columns every item snapshot must contain before an item_relink undo trusts it.
_BASE_ITEM_SNAPSHOT_FIELDS = frozenset(
    {
        "id",
        "root_id",
        "relative_path",
        "name",
        "title",
        "category",
        "kind",
        "size_bytes",
        "modified_ns",
        "is_missing",
        "indexed_at",
        "favorite",
        "rating",
        "missing_at",
    }
)
_FINGERPRINT_SNAPSHOT_FIELDS = (
    "item_id",
    "algo",
    "value",
    "file_count",
    "total_bytes",
    "computed_at",
)
# Catalog columns that a regular scan refreshes without changing the item's
# identity. They are snapshotted and restored like every other column, but a
# difference in them alone must not block an item_relink undo.
_UNDO_IGNORED_ITEM_FIELDS = frozenset({"indexed_at"})


class MaintenanceError(RuntimeError):
    """A user-facing maintenance problem (invalid target, conflict, undo, ...)."""


@dataclass(frozen=True, slots=True)
class RootHealth:
    """Current accessibility of one configured library root."""

    root_id: int
    category: str
    state: str
    resolved_root: Path | None
    last_known_path: str
    volume_serial: str = ""
    volume_label: str = ""
    relative_path: str = ""


@dataclass(frozen=True, slots=True)
class RelocationCandidate:
    """One non-missing item whose stored fingerprint equals a missing item's.

    Only items on an online root are returned, so ``full_path`` and
    ``root_path`` are always derived from the resolved root (never from a
    stale ``last_known_path``).
    """

    item_id: int
    root_id: int
    category: str
    name: str
    title: str
    kind: str
    relative_path: str
    full_path: str
    root_path: str
    size_bytes: int | None
    modified_ns: int | None
    indexed_at: str
    algo: str
    value: str
    file_count: int | None
    total_bytes: int | None
    computed_at: str
    same_root: bool = False


@dataclass(frozen=True, slots=True)
class MaintenanceHistoryRecord:
    """One ``maintenance_history`` row as returned by ``list_history``.

    ``evidence`` is the parsed ``evidence_json`` object (``None`` when the
    row has no evidence or the stored JSON is not an object). ``undone_at``
    is ``None`` while the change is still active and therefore undoable.
    """

    id: int
    kind: str
    target_id: int
    created_at: str
    undone_at: str | None
    evidence: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class _RelinkState:
    """Validated rows and paths for one relink attempt (no file is changed)."""

    source: dict[str, Any]
    candidate: dict[str, Any]
    source_fingerprint: dict[str, Any]
    candidate_fingerprint: dict[str, Any]
    source_path: str
    candidate_path: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _dump_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _root_snapshot(row: sqlite3.Row) -> dict[str, str]:
    """Snapshot of the root identity/path fields stored in maintenance history."""
    snapshot = {"category": str(row["category"])}
    snapshot.update({field: str(row[field]) for field in _ROOT_PATH_FIELDS})
    return snapshot


def _coerce_item_id(value: Any, message: str = "The library item does not exist.") -> int:
    if isinstance(value, bool):
        raise MaintenanceError(message)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise MaintenanceError(message) from exc


def _item_row_fields(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Column names of ``library_items`` in their current schema order."""
    return tuple(str(row["name"]) for row in connection.execute("PRAGMA table_info(library_items)"))


def _snapshot_row(row: sqlite3.Row | dict[str, Any], fields: Sequence[str]) -> dict[str, Any]:
    return {field: row[field] for field in fields}


def _require_lastrowid(cursor: sqlite3.Cursor, message: str) -> int:
    """Return the rowid of a just-inserted history row, or fail loudly."""
    value = cursor.lastrowid
    if value is None:  # pragma: no cover - defensive: the INSERT succeeded
        raise MaintenanceError(message)
    return int(value)


def _parse_evidence(raw: Any) -> dict[str, Any] | None:
    """Parse ``evidence_json``; absent or malformed evidence becomes ``None``."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


class MaintenanceService:
    """Root health checks, root relocation, and undo of recorded relocations.

    ``resolver`` mirrors :class:`LibraryService`'s resolver interface
    (``identify`` / ``locate``), so tests can inject the fake volume table.
    """

    def __init__(
        self,
        database: Database,
        resolver: VolumeResolver | None = None,
        library: LibraryService | None = None,
    ) -> None:
        self.database = database
        self._resolver = resolver
        self._library = library
        self._fingerprints = FingerprintIndex(database, library=library, resolver=resolver)

    @property
    def resolver(self) -> VolumeResolver:
        # Constructed lazily so injecting a resolver never touches real drives.
        if self._resolver is None:
            library_resolver = getattr(self._library, "resolver", None)
            self._resolver = (
                library_resolver if library_resolver is not None else WindowsVolumeResolver()
            )
        return self._resolver

    # ------------------------------------------------------------------ root health
    def list_root_health(self) -> list[RootHealth]:
        """Return the accessibility state of every configured library root."""
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM library_roots WHERE removed_at IS NULL ORDER BY id"
            ).fetchall()
        health = [self._health_from_row(row) for row in rows]
        health.sort(key=lambda entry: (CATEGORY_ORDER.get(entry.category, 99), entry.root_id))
        return health

    def _health_from_row(self, row: sqlite3.Row) -> RootHealth:
        last_known_text = str(row["last_known_path"])
        serial = str(row["volume_serial"] or "")
        relative = str(row["relative_path"] or "")
        resolution = resolve_root_folder(
            self.resolver,
            volume_serial=serial,
            relative_path=relative,
            last_known_path=last_known_text,
        )
        resolved = resolution.path
        if not resolution.volume_mounted:
            state = STATE_VOLUME_OFFLINE
        else:
            state = STATE_ONLINE if resolved is not None else STATE_PATH_MISSING
        return RootHealth(
            root_id=int(row["id"]),
            category=str(row["category"]),
            state=state,
            resolved_root=resolved,
            last_known_path=last_known_text,
            volume_serial=serial,
            volume_label=str(row["volume_label"]),
            relative_path=relative,
        )

    # ------------------------------------------------------------------ fingerprints
    def get_fingerprint(self, item_id: int) -> StoredFingerprint | None:
        """Return the stored fingerprint of one item, or ``None`` when it has none."""
        try:
            return self._fingerprints.get_fingerprint(item_id)
        except FingerprintIndexError as exc:
            raise MaintenanceError(str(exc)) from exc

    def store_fingerprint(
        self,
        item_id: int,
        fingerprint: Fingerprint,
        *,
        computed_at: str | None = None,
    ) -> StoredFingerprint:
        """Insert or replace the persisted fingerprint of one item."""
        try:
            return self._fingerprints.store_fingerprint(
                item_id, fingerprint, computed_at=computed_at
            )
        except FingerprintIndexError as exc:
            raise MaintenanceError(str(exc)) from exc

    def clear_fingerprint(self, item_id: int) -> bool:
        """Delete the persisted fingerprint of one item; return whether one existed."""
        try:
            return self._fingerprints.clear_fingerprint(item_id)
        except FingerprintIndexError as exc:
            raise MaintenanceError(str(exc)) from exc

    def compute_fingerprint(self, item_id: int) -> StoredFingerprint:
        """Fingerprint the item's current path via ``identity.fingerprint_path`` and save it.

        Delegates to :meth:`FingerprintIndex.compute_fingerprint`: the path is
        derived from the item's stored root row and the volume resolver, and
        an offline or unresolvable root never falls back to ``last_known_path``.
        An injected ``library`` is only used to reuse its resolver. Raises
        :class:`MaintenanceError` when the item does not exist, is missing, or
        its path cannot be read; nothing is stored in that case.
        """
        try:
            return self._fingerprints.compute_fingerprint(item_id)
        except (FingerprintIndexError, FingerprintError) as exc:
            raise MaintenanceError(str(exc)) from exc

    def refresh_missing_fingerprints(
        self,
        *,
        item_ids: Sequence[int] | None = None,
        progress: Callable[[int, int], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> FingerprintRefreshReport:
        """Batch-compute fingerprints; see ``FingerprintIndex.refresh_missing_fingerprints``.

        Per-item failures are recorded in the returned report; only a failure
        to read the catalog at all raises :class:`MaintenanceError`.
        """
        try:
            return self._fingerprints.refresh_missing_fingerprints(
                item_ids=item_ids, progress=progress, cancel=cancel
            )
        except FingerprintIndexError as exc:
            raise MaintenanceError(str(exc)) from exc

    # ------------------------------------------------------------------ relocation
    def relocate_root(self, root_id: int, new_path: Path | str) -> int:
        """Point an existing root at ``new_path`` without touching media files.

        The root's ``volume_serial`` / ``volume_label`` / ``relative_path`` /
        ``last_known_path`` are updated from the volume identity of ``new_path``,
        and one ``root_relocate`` history row is written in the same transaction.
        ``library_items`` keeps its ids and values. Returns the history id.
        """
        try:
            normalized_id = int(root_id)
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The library root does not exist.") from exc
        if isinstance(new_path, str) and not new_path.strip():
            raise MaintenanceError("The selected folder does not exist.")
        try:
            resolved = Path(new_path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise MaintenanceError("The selected folder does not exist.") from exc
        try:
            is_directory = resolved.is_dir()
        except OSError as exc:
            raise MaintenanceError("The selected path is not a folder.") from exc
        if not is_directory:
            raise MaintenanceError("The selected path is not a folder.")
        try:
            identity = self.resolver.identify(resolved)
        except Exception as exc:  # resolver boundary: surface as a maintenance error
            raise MaintenanceError(f"Could not identify the folder's volume: {exc}") from exc
        serial = str(identity.serial or "")
        label = str(identity.label or "")
        relative = str(identity.relative_path or "")

        with self.database.connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM library_roots WHERE id = ?", (normalized_id,)
                ).fetchone()
                if row is None:
                    raise MaintenanceError("The library root does not exist.")
                category = str(row["category"])
                conflict = self._find_conflict(
                    connection, category, serial, relative, exclude_root_id=normalized_id
                )
                if conflict is not None:
                    raise MaintenanceError(_CONFLICT_MESSAGE)
                before = _root_snapshot(row)
                after = {
                    "category": category,
                    "volume_serial": serial,
                    "volume_label": label,
                    "relative_path": relative,
                    "last_known_path": str(resolved),
                }
                previous = self._health_from_row(row)
                evidence = {
                    "previous_state": previous.state,
                    "previous_resolved_root": (
                        str(previous.resolved_root) if previous.resolved_root is not None else None
                    ),
                    "new_resolved_root": str(resolved),
                }
                connection.execute(
                    """
                    UPDATE library_roots
                    SET volume_serial = ?, volume_label = ?, relative_path = ?,
                        last_known_path = ?
                    WHERE id = ?
                    """,
                    (serial, label, relative, str(resolved), normalized_id),
                )
                cursor = connection.execute(
                    """
                    INSERT INTO maintenance_history (
                        kind, target_id, before_json, after_json, evidence_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _HISTORY_KIND_ROOT_RELOCATE,
                        normalized_id,
                        _dump_json(before),
                        _dump_json(after),
                        _dump_json(evidence),
                        _utc_now(),
                    ),
                )
                history_id = _require_lastrowid(
                    cursor, "Could not record the library root relocation."
                )
                connection.commit()
            except MaintenanceError:
                connection.rollback()
                raise
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise MaintenanceError(_CONFLICT_MESSAGE) from exc
            except sqlite3.Error as exc:
                connection.rollback()
                raise MaintenanceError(f"Could not relocate the library root: {exc}") from exc
        logger.info(
            "Relocated library root id=%s to %s (history id=%s)",
            normalized_id,
            resolved,
            history_id,
        )
        return history_id

    # ------------------------------------------------------------------ candidates
    def find_relocation_candidates(self, missing_item_id: int) -> list[RelocationCandidate]:
        """Return every non-missing same-category item with an identical stored fingerprint.

        Candidates are matched on the stored ``algo`` + ``value`` only; v1 does
        not score directory similarity. A non-missing source, a missing source
        without a stored fingerprint, or no matches yields an empty list; an
        unknown source id raises :class:`MaintenanceError`. Candidates on
        offline or path-missing roots are skipped because relink could not
        read them. Same-root candidates come first, then the remaining roots,
        each by name and id.
        """
        item_id = _coerce_item_id(missing_item_id)
        with self.database.connection() as connection:
            source = connection.execute(
                "SELECT * FROM library_items WHERE id = ?", (item_id,)
            ).fetchone()
            if source is None:
                raise MaintenanceError("The library item does not exist.")
            if not item_is_missing(source["is_missing"], source["missing_at"]):
                return []
            fingerprint = connection.execute(
                "SELECT * FROM library_item_fingerprints WHERE item_id = ?", (item_id,)
            ).fetchone()
            if fingerprint is None:
                return []
            rows = connection.execute(
                f"""
                SELECT li.*, f.algo AS fp_algo, f.value AS fp_value,
                       f.file_count AS fp_file_count, f.total_bytes AS fp_total_bytes,
                       f.computed_at AS fp_computed_at
                FROM library_items AS li
                JOIN library_roots AS active_root
                    ON active_root.id = li.root_id AND active_root.removed_at IS NULL
                JOIN library_item_fingerprints AS f ON f.item_id = li.id
                WHERE li.category = ?
                  AND NOT {missing_item_predicate("li")}
                  AND li.id <> ?
                  AND f.algo = ?
                  AND f.value = ?
                """,
                (
                    str(source["category"]),
                    item_id,
                    str(fingerprint["algo"]),
                    str(fingerprint["value"]),
                ),
            ).fetchall()
            roots = {
                int(row["id"]): row
                for row in connection.execute(
                    "SELECT * FROM library_roots WHERE removed_at IS NULL"
                ).fetchall()
            }
        source_root_id = int(source["root_id"])
        health_cache: dict[int, RootHealth] = {}
        candidates: list[RelocationCandidate] = []
        for row in rows:
            root_id = int(row["root_id"])
            root = roots.get(root_id)
            if root is None:
                continue
            health = health_cache.get(root_id)
            if health is None:
                health = self._health_from_row(root)
                health_cache[root_id] = health
            if health.resolved_root is None:
                # Offline / path-missing roots have no usable current path;
                # relink would reject the candidate, so never offer it.
                continue
            base = health.resolved_root
            candidates.append(
                RelocationCandidate(
                    item_id=int(row["id"]),
                    root_id=root_id,
                    category=str(row["category"]),
                    name=str(row["name"]),
                    title=str(row["title"]),
                    kind=str(row["kind"]),
                    relative_path=str(row["relative_path"]),
                    full_path=str(base / str(row["relative_path"])),
                    root_path=str(base),
                    size_bytes=row["size_bytes"],
                    modified_ns=row["modified_ns"],
                    indexed_at=str(row["indexed_at"]),
                    algo=str(row["fp_algo"]),
                    value=str(row["fp_value"]),
                    file_count=row["fp_file_count"],
                    total_bytes=row["fp_total_bytes"],
                    computed_at=str(row["fp_computed_at"]),
                    same_root=root_id == source_root_id,
                )
            )
        candidates.sort(
            key=lambda candidate: (
                0 if candidate.same_root else 1,
                candidate.root_id,
                candidate.name.casefold(),
                candidate.item_id,
            )
        )
        return candidates

    # ------------------------------------------------------------------ relink
    def relink_item(self, item_id: int, candidate_id: int) -> int:
        """Merge a missing item with a fingerprint-identical candidate item.

        The missing item keeps its id, tags, favorite, rating, metadata, and
        playback/game history. Its path/name/title/category/kind/size/mtime/
        indexed_at become the candidate's, ``is_missing``/``missing_at`` are
        cleared, and the candidate row (plus its cascaded fingerprint row) is
        deleted. A candidate with any user data is refused without writing.
        The candidate's current file is re-fingerprinted before the write so a
        stale stored fingerprint cannot relink to different content.

        One ``item_relink`` history row with full before/after snapshots is
        written in the same transaction. After the commit the FTS index is
        rebuilt. No file on disk is moved, renamed, or deleted. Returns the
        history id.
        """
        item_key = _coerce_item_id(item_id)
        candidate_key = _coerce_item_id(candidate_id, "The candidate item does not exist.")
        if item_key == candidate_key:
            raise MaintenanceError("An item cannot be relinked to itself.")
        # Phase 1 (no write lock): validate and re-fingerprint the candidate file.
        with self.database.connection() as connection:
            state = self._load_relink_state(connection, item_key, candidate_key)
        expected = (
            str(state.candidate_fingerprint["algo"]),
            str(state.candidate_fingerprint["value"]),
        )
        try:
            current = fingerprint_path(state.candidate_path)
        except FingerprintError as exc:
            raise MaintenanceError(
                f"The candidate item can no longer be read or has changed: {exc}"
            ) from exc
        if (current.algo, current.value) != expected:
            raise MaintenanceError(
                "The candidate file no longer matches its stored fingerprint. "
                "Rebuild fingerprints and try again."
            )

        # Phase 2: re-validate under the write lock and change rows atomically.
        with self.database.connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                state = self._load_relink_state(connection, item_key, candidate_key)
                if (
                    str(state.candidate_fingerprint["algo"]),
                    str(state.candidate_fingerprint["value"]),
                ) != expected:
                    raise MaintenanceError(
                        "The candidate item changed while it was being verified. Try again."
                    )
                fields = _item_row_fields(connection)
                before = {
                    "item": _snapshot_row(state.source, fields),
                    "candidate": _snapshot_row(state.candidate, fields),
                    "candidate_fingerprint": dict(state.candidate_fingerprint),
                }
                candidate = state.candidate
                # The candidate still owns (root_id, relative_path), so remove
                # it before moving the old item onto its unique identity. Both
                # statements roll back together if anything below fails.
                connection.execute("DELETE FROM library_items WHERE id = ?", (candidate_key,))
                connection.execute(
                    """
                    UPDATE library_items SET
                        root_id = ?, relative_path = ?, name = ?, title = ?, category = ?,
                        kind = ?, size_bytes = ?, modified_ns = ?, indexed_at = ?,
                        is_missing = 0, missing_at = NULL
                    WHERE id = ?
                    """,
                    (
                        candidate["root_id"],
                        candidate["relative_path"],
                        candidate["name"],
                        candidate["title"],
                        candidate["category"],
                        candidate["kind"],
                        candidate["size_bytes"],
                        candidate["modified_ns"],
                        candidate["indexed_at"],
                        item_key,
                    ),
                )
                updated = connection.execute(
                    "SELECT * FROM library_items WHERE id = ?", (item_key,)
                ).fetchone()
                if updated is None:  # pragma: no cover - defensive
                    raise MaintenanceError("The library item could not be relinked.")
                after = {"item": _snapshot_row(updated, fields)}
                evidence = {
                    "match": "fingerprint",
                    "algo": expected[0],
                    "value": expected[1],
                    "file_count": state.candidate_fingerprint["file_count"],
                    "total_bytes": state.candidate_fingerprint["total_bytes"],
                    "candidate_verified": True,
                    "candidate_id": candidate_key,
                    "source_computed_at": state.source_fingerprint["computed_at"],
                    "candidate_computed_at": state.candidate_fingerprint["computed_at"],
                    "source_path": state.source_path,
                    "candidate_path": state.candidate_path,
                }
                cursor = connection.execute(
                    """
                    INSERT INTO maintenance_history (
                        kind, target_id, before_json, after_json, evidence_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _HISTORY_KIND_ITEM_RELINK,
                        item_key,
                        _dump_json(before),
                        _dump_json(after),
                        _dump_json(evidence),
                        _utc_now(),
                    ),
                )
                history_id = _require_lastrowid(cursor, "Could not record the library item relink.")
                connection.commit()
            except MaintenanceError:
                connection.rollback()
                raise
            except sqlite3.Error as exc:
                connection.rollback()
                raise MaintenanceError(f"Could not relink the library item: {exc}") from exc
        rebuild_database_index(self.database)
        logger.info(
            "Relinked library item id=%s to candidate id=%s (history id=%s)",
            item_key,
            candidate_key,
            history_id,
        )
        return history_id

    def _load_relink_state(
        self, connection: sqlite3.Connection, item_id: int, candidate_id: int
    ) -> _RelinkState:
        """Validate rows, fingerprints, and candidate user data (read only)."""
        if item_id == candidate_id:
            raise MaintenanceError("An item cannot be relinked to itself.")
        source_row = connection.execute(
            "SELECT * FROM library_items WHERE id = ?", (item_id,)
        ).fetchone()
        if source_row is None:
            raise MaintenanceError("The library item does not exist.")
        if not item_is_missing(source_row["is_missing"], source_row["missing_at"]):
            raise MaintenanceError("Only a missing library item can be relinked.")
        candidate_row = connection.execute(
            "SELECT * FROM library_items WHERE id = ?", (candidate_id,)
        ).fetchone()
        if candidate_row is None:
            raise MaintenanceError("The candidate item does not exist.")
        if item_is_missing(candidate_row["is_missing"], candidate_row["missing_at"]):
            raise MaintenanceError("The candidate item is marked as missing.")
        if str(candidate_row["category"]) != str(source_row["category"]):
            raise MaintenanceError("The candidate item is in a different category.")
        source_fp_row = connection.execute(
            "SELECT * FROM library_item_fingerprints WHERE item_id = ?", (item_id,)
        ).fetchone()
        candidate_fp_row = connection.execute(
            "SELECT * FROM library_item_fingerprints WHERE item_id = ?", (candidate_id,)
        ).fetchone()
        if source_fp_row is None or candidate_fp_row is None:
            raise MaintenanceError(
                "Both items need a stored fingerprint before they can be relinked."
            )
        source_fp = dict(source_fp_row)
        candidate_fp = dict(candidate_fp_row)
        if (str(source_fp["algo"]), str(source_fp["value"])) != (
            str(candidate_fp["algo"]),
            str(candidate_fp["value"]),
        ):
            raise MaintenanceError("The stored fingerprints of the two items do not match.")
        conflict_features = self._candidate_user_data(connection, candidate_row)
        if conflict_features:
            raise MaintenanceError(
                "The candidate item already has user data ("
                + ", ".join(conflict_features)
                + "). Merge or remove it manually before relinking."
            )
        source_path = self._item_full_path(connection, source_row)
        candidate_path = self._item_full_path(connection, candidate_row)
        return _RelinkState(
            source=dict(source_row),
            candidate=dict(candidate_row),
            source_fingerprint=source_fp,
            candidate_fingerprint=candidate_fp,
            source_path=str(source_path),
            candidate_path=str(candidate_path),
        )

    @staticmethod
    def _candidate_user_data(
        connection: sqlite3.Connection, candidate_row: sqlite3.Row
    ) -> list[str]:
        """Describe every kind of user data stored for a candidate item."""
        found: list[str] = []
        if int(candidate_row["favorite"] or 0):
            found.append("favorite")
        if int(candidate_row["rating"] or 0):
            found.append("rating")
        labels = {
            "item_tags": "tags",
            "item_metadata_fields": "metadata fields",
            "item_metadata_links": "metadata links",
            "collection_items": "collection memberships",
            "playback_sessions": "playback sessions",
            "playback_positions": "playback positions",
            "playback_completion": "playback completion",
            "game_sessions": "game sessions",
            "game_targets": "game targets",
            "game_actions": "game actions",
            "mixed_nodes": "mixed collection memberships",
        }
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        candidate_id = int(candidate_row["id"])
        for table_row in tables:
            table = str(table_row["name"])
            if table in {
                "library_items",
                "library_item_fingerprints",
                "library_search",
                "library_search_short",
                "library_text_search",
                "library_text_search_short",
                "text_sources",
            }:
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            columns = {
                str(column["name"])
                for column in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if table == "mixed_nodes":
                # Mixed collection members point at the item through
                # ``library_item_id`` (ON DELETE CASCADE), not ``item_id``.
                exists = connection.execute(
                    f"SELECT 1 FROM {quoted} WHERE library_item_id = ? LIMIT 1",
                    (candidate_id,),
                ).fetchone()
            elif "item_id" in columns:
                exists = connection.execute(
                    f"SELECT 1 FROM {quoted} WHERE item_id = ? LIMIT 1", (candidate_id,)
                ).fetchone()
            else:
                continue
            if exists is not None:
                found.append(labels.get(table, table))
        # A collection cover is a foreign key to the item (ON DELETE SET NULL),
        # not an ``item_id`` row. Relinking would silently clear it and undo
        # does not restore collections, so treat it as user data too.
        if any(str(table_row["name"]) == "collections" for table_row in tables):
            cover = connection.execute(
                "SELECT 1 FROM collections WHERE cover_item_id = ? LIMIT 1", (candidate_id,)
            ).fetchone()
            if cover is not None:
                found.append("collection cover")
        return found

    def _item_full_path(self, connection: sqlite3.Connection, item_row: Any) -> Path:
        """Current path of an item, mirroring ``LibraryService.list_items``.

        Only an online root has a usable current path. Falling back to
        ``last_known_path`` for an offline root could fingerprint an unrelated
        location, so that case raises :class:`MaintenanceError` instead.
        """
        root_row = connection.execute(
            "SELECT * FROM library_roots WHERE id = ?", (int(item_row["root_id"]),)
        ).fetchone()
        if root_row is None:
            raise MaintenanceError("The library root for this item no longer exists.")
        health = self._health_from_row(root_row)
        if health.resolved_root is None:
            raise MaintenanceError(
                "The library root for this item is offline or its folder cannot be found."
            )
        return health.resolved_root / str(item_row["relative_path"])

    # ------------------------------------------------------------------ undo
    def list_history(
        self,
        *,
        kind: str | None = None,
        include_undone: bool = True,
        limit: int | None = None,
    ) -> list[MaintenanceHistoryRecord]:
        """Return maintenance history records for the history/undo UI.

        Records are ordered newest first (``id`` descending). ``kind`` limits
        the result to ``root_relocate`` or ``item_relink``; ``include_undone``
        can hide changes that were already undone; ``limit`` caps the number
        of rows. ``evidence`` is parsed from ``evidence_json`` (``None`` if it
        is absent or not a JSON object); malformed evidence does not hide the
        rest of the history.
        """
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
        ):
            raise MaintenanceError("The history limit must be a non-negative integer.")
        clauses: list[str] = []
        parameters: list[object] = []
        if kind is not None:
            clauses.append("kind = ?")
            parameters.append(str(kind))
        if not include_undone:
            clauses.append("undone_at IS NULL")
        sql = (
            "SELECT id, kind, target_id, evidence_json, created_at, undone_at "
            "FROM maintenance_history"
        )
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(limit)
        with self.database.connection() as connection:
            try:
                rows = connection.execute(sql, parameters).fetchall()
            except sqlite3.Error as exc:
                raise MaintenanceError(f"Could not read the maintenance history: {exc}") from exc
        return [
            MaintenanceHistoryRecord(
                id=int(row["id"]),
                kind=str(row["kind"]),
                target_id=int(row["target_id"]),
                created_at=str(row["created_at"]),
                undone_at=(str(row["undone_at"]) if row["undone_at"] is not None else None),
                evidence=_parse_evidence(row["evidence_json"]),
            )
            for row in rows
        ]

    def undo(self, history_id: int) -> None:
        """Undo one ``root_relocate`` or ``item_relink`` history row.

        Only catalog fields are restored; no file on disk is touched. The
        history row is marked with ``undone_at`` in the same transaction.
        Unknown ids, already-undone rows, rows whose target has changed since
        the recorded change (newer changes must be undone first), and undo
        attempts that would conflict with existing catalog data raise
        :class:`MaintenanceError` without changing any row. Undoing an
        ``item_relink`` restores the old item row, re-inserts the removed
        candidate row (with its original id and fields) and its fingerprint,
        then rebuilds the FTS index.
        """
        try:
            normalized_id = int(history_id)
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record does not exist.") from exc
        kind = ""
        target_id = 0
        with self.database.connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                record = connection.execute(
                    "SELECT * FROM maintenance_history WHERE id = ?", (normalized_id,)
                ).fetchone()
                if record is None:
                    raise MaintenanceError("The maintenance history record does not exist.")
                kind = str(record["kind"])
                if kind not in (_HISTORY_KIND_ROOT_RELOCATE, _HISTORY_KIND_ITEM_RELINK):
                    raise MaintenanceError(f"Undo is not supported for history kind: {kind}")
                if record["undone_at"] is not None:
                    raise MaintenanceError("This change has already been undone.")
                if kind == _HISTORY_KIND_ROOT_RELOCATE:
                    target_id = self._undo_root_relocate(connection, record)
                else:
                    target_id = self._undo_item_relink(connection, record)
                connection.execute(
                    "UPDATE maintenance_history SET undone_at = ? WHERE id = ?",
                    (_utc_now(), normalized_id),
                )
                connection.commit()
            except MaintenanceError:
                connection.rollback()
                raise
            except sqlite3.Error as exc:
                connection.rollback()
                raise MaintenanceError(f"Could not undo the maintenance history: {exc}") from exc
        if kind == _HISTORY_KIND_ROOT_RELOCATE:
            logger.info(
                "Undid root relocation history id=%s (root id=%s)", normalized_id, target_id
            )
        else:
            rebuild_database_index(self.database)
            logger.info("Undid item relink history id=%s (item id=%s)", normalized_id, target_id)

    def _undo_root_relocate(self, connection: sqlite3.Connection, record: sqlite3.Row) -> int:
        """Restore the root fields recorded in ``before_json``; return the root id."""
        try:
            before = json.loads(str(record["before_json"]))
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if not isinstance(before, dict) or any(
            not isinstance(before.get(field), str) for field in _ROOT_PATH_FIELDS
        ):
            raise MaintenanceError("The maintenance history record is corrupted.")
        try:
            after = json.loads(str(record["after_json"]))
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if not isinstance(after, dict) or any(
            not isinstance(after.get(field), str) for field in _ROOT_PATH_FIELDS
        ):
            raise MaintenanceError("The maintenance history record is corrupted.")
        try:
            root_id = int(record["target_id"])
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        row = connection.execute("SELECT * FROM library_roots WHERE id = ?", (root_id,)).fetchone()
        if row is None:
            raise MaintenanceError("The library root for this history record no longer exists.")
        if any(str(row[field]) != after[field] for field in _ROOT_PATH_FIELDS):
            raise MaintenanceError(
                "Cannot undo: this library root has changed since that relocation. "
                "Undo newer changes first."
            )
        conflict = self._find_conflict(
            connection,
            str(row["category"]),
            before["volume_serial"],
            before["relative_path"],
            exclude_root_id=root_id,
        )
        if conflict is not None:
            raise MaintenanceError(
                "Cannot undo: another library root already uses the previous folder "
                "in this category."
            )
        try:
            connection.execute(
                """
                UPDATE library_roots
                SET volume_serial = ?, volume_label = ?, relative_path = ?,
                    last_known_path = ?
                WHERE id = ?
                """,
                (
                    before["volume_serial"],
                    before["volume_label"],
                    before["relative_path"],
                    before["last_known_path"],
                    root_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise MaintenanceError(
                "Cannot undo: another library root already uses the previous folder "
                "in this category."
            ) from exc
        return root_id

    def _undo_item_relink(self, connection: sqlite3.Connection, record: sqlite3.Row) -> int:
        """Restore the item row and the removed candidate row; return the item id."""
        try:
            before = json.loads(str(record["before_json"]))
            after = json.loads(str(record["after_json"]))
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise MaintenanceError("The maintenance history record is corrupted.")
        before_item = before.get("item")
        candidate_item = before.get("candidate")
        after_item = after.get("item")
        if (
            not isinstance(before_item, dict)
            or not isinstance(candidate_item, dict)
            or not isinstance(after_item, dict)
            or not _BASE_ITEM_SNAPSHOT_FIELDS.issubset(before_item)
            or not _BASE_ITEM_SNAPSHOT_FIELDS.issubset(candidate_item)
            or not _BASE_ITEM_SNAPSHOT_FIELDS.issubset(after_item)
        ):
            raise MaintenanceError("The maintenance history record is corrupted.")
        try:
            target_id = int(record["target_id"])
            before_id = int(before_item["id"])
            candidate_id = int(candidate_item["id"])
            after_id = int(after_item["id"])
        except (TypeError, ValueError) as exc:
            raise MaintenanceError("The maintenance history record is corrupted.") from exc
        if before_id != target_id or after_id != target_id or candidate_id == target_id:
            raise MaintenanceError("The maintenance history record is corrupted.")
        columns = _item_row_fields(connection)
        row = connection.execute(
            "SELECT * FROM library_items WHERE id = ?", (target_id,)
        ).fetchone()
        if row is None:
            raise MaintenanceError("The library item for this history record no longer exists.")
        if any(
            column in after_item
            and column not in _UNDO_IGNORED_ITEM_FIELDS
            and row[column] != after_item[column]
            for column in columns
        ):
            raise MaintenanceError(_ITEM_CHANGED_MESSAGE)
        existing = connection.execute(
            "SELECT 1 FROM library_items WHERE id = ?", (candidate_id,)
        ).fetchone()
        if existing is not None:
            raise MaintenanceError("Cannot undo: the original candidate item id is already in use.")
        restore_fields = [column for column in columns if column != "id" and column in before_item]
        assignments = ", ".join(f'"{column}" = ?' for column in restore_fields)
        try:
            connection.execute(
                f"UPDATE library_items SET {assignments} WHERE id = ?",
                [before_item[column] for column in restore_fields] + [target_id],
            )
        except sqlite3.IntegrityError as exc:
            raise MaintenanceError(
                "Cannot undo: the previous catalog entry conflicts with existing data."
            ) from exc
        insert_fields = [column for column in columns if column in candidate_item]
        column_sql = ", ".join(f'"{column}"' for column in insert_fields)
        placeholder_sql = ", ".join("?" for _ in insert_fields)
        try:
            connection.execute(
                f"INSERT INTO library_items ({column_sql}) VALUES ({placeholder_sql})",
                [candidate_item[column] for column in insert_fields],
            )
        except sqlite3.IntegrityError as exc:
            raise MaintenanceError(
                "Cannot undo: the original candidate entry conflicts with existing data."
            ) from exc
        fingerprint_snapshot = before.get("candidate_fingerprint")
        if fingerprint_snapshot is not None:
            if not isinstance(fingerprint_snapshot, dict) or not set(
                _FINGERPRINT_SNAPSHOT_FIELDS
            ).issubset(fingerprint_snapshot):
                raise MaintenanceError("The maintenance history record is corrupted.")
            try:
                snapshot_item_id = int(fingerprint_snapshot["item_id"])
            except (TypeError, ValueError) as exc:
                raise MaintenanceError("The maintenance history record is corrupted.") from exc
            if snapshot_item_id != candidate_id:
                raise MaintenanceError("The maintenance history record is corrupted.")
            try:
                connection.execute(
                    """
                    INSERT INTO library_item_fingerprints (
                        item_id, algo, value, file_count, total_bytes, computed_at,
                        source_size_bytes, source_modified_ns
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        *(fingerprint_snapshot[field] for field in _FINGERPRINT_SNAPSHOT_FIELDS),
                        fingerprint_snapshot.get("source_size_bytes"),
                        fingerprint_snapshot.get("source_modified_ns"),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise MaintenanceError(
                    "Cannot undo: the original candidate fingerprint conflicts with existing data."
                ) from exc
        return target_id

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _find_conflict(
        connection: sqlite3.Connection,
        category: str,
        serial: str,
        relative_path: str,
        *,
        exclude_root_id: int,
    ) -> sqlite3.Row | None:
        """Find another root with the same unique identity (category/serial/relative)."""
        return connection.execute(
            """
            SELECT id FROM library_roots
            WHERE category = ?
              AND volume_serial = ?
              AND relative_path = ? COLLATE NOCASE
              AND id <> ?
            """,
            (category, serial, relative_path, exclude_root_id),
        ).fetchone()
