"""Behavioural mixin extracted from MaintenanceService (maintenance.py)."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .identity import FingerprintError, fingerprint_path
from .library.models import item_is_missing, missing_item_predicate
from .maintenance_common import (
    _CONFLICT_MESSAGE,
    _HISTORY_KIND_ITEM_RELINK,
    _HISTORY_KIND_ROOT_RELOCATE,
    MaintenanceError,
    RelocationCandidate,
    RootHealth,
    _coerce_item_id,
    _dump_json,
    _item_row_fields,
    _local_cover_snapshot,
    _RelinkState,
    _require_lastrowid,
    _root_snapshot,
    _snapshot_row,
    _utc_now,
    _write_local_cover_snapshot,
)
from .metadata.local_sources import discover_local_cover
from .progress_rekey import ProgressRekeyError, rekey_single_file_progress
from .search_index import rebuild_database_index


def _refresh_relinked_local_cover(
    connection: sqlite3.Connection,
    item_id: int,
    item_path: Path,
    *,
    is_folder: bool,
    category: str,
    detected_at: str,
) -> None:
    """Re-probe the relinked item's automatic local cover at its target path."""
    try:
        relative = discover_local_cover(item_path, is_folder=is_folder, category=category)
    except Exception:
        logger.exception("Could not refresh local cover after relink for item %s", item_id)
        return
    _write_local_cover_snapshot(
        connection,
        item_id,
        {"relative_path": relative, "detected_at": detected_at} if relative is not None else None,
    )


class MaintenanceRelocateMixin:
    """Methods of MaintenanceService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _find_conflict: Any
        _health_from_row: Any
        database: Any
        resolver: Any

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
            if bool(source["is_ignored"]):
                return []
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
                  AND li.is_ignored = 0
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
                    "source_local_cover": _local_cover_snapshot(connection, item_key),
                    "candidate_local_cover": _local_cover_snapshot(connection, candidate_key),
                }
                detected_at = _utc_now()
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
                if str(state.source["kind"]) != "folder":
                    try:
                        rekey_single_file_progress(
                            connection,
                            item_key,
                            new_relative_path=str(candidate["relative_path"]),
                            new_full_path=state.candidate_path,
                            strict=True,
                        )
                    except ProgressRekeyError as exc:
                        raise MaintenanceError(f"Cannot relink: {exc}") from exc
                _refresh_relinked_local_cover(
                    connection,
                    item_key,
                    Path(state.candidate_path),
                    is_folder=str(candidate["kind"]) == "folder",
                    category=str(candidate["category"]),
                    detected_at=detected_at,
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
                        detected_at,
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
            "item_manual_covers": "manual cover",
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
                "item_local_covers",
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


logger = logging.getLogger(__name__)
