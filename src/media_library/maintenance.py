"""Maintenance center services: root health, relocation, fingerprints, relinking, undo.

Only catalog rows are changed here: no file on disk is moved, renamed, or
deleted, and ``library_items`` rows (ids, metadata, relative paths) are never
touched by a root relocation. A missing item can be merged with a non-missing
fingerprint-identical candidate while keeping the missing item's id and user
data; the candidate row is removed. Every successful relocation or relink is
recorded in ``maintenance_history`` so it can be undone later.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from .database import Database
from .fingerprint_index import (
    FingerprintIndex,
    FingerprintIndexError,
    FingerprintRefreshReport,
    StoredFingerprint,
)
from .identity import Fingerprint, FingerprintError
from .library.models import CATEGORY_ORDER
from .library.volumes import VolumeResolver, WindowsVolumeResolver, resolve_root_folder
from .maintenance_common import MaintenanceError as MaintenanceError
from .maintenance_common import MaintenanceHistoryRecord as MaintenanceHistoryRecord
from .maintenance_common import RelocationCandidate as RelocationCandidate
from .maintenance_common import RootHealth as RootHealth
from .maintenance_relocate import MaintenanceRelocateMixin
from .maintenance_undo import MaintenanceUndoMixin

if TYPE_CHECKING:
    from .library.service import LibraryService

logger = logging.getLogger(__name__)

#: The root directory resolves and is a directory.
STATE_ONLINE = "online"
#: The stored volume serial is not mounted anywhere right now.
STATE_VOLUME_OFFLINE = "volume_offline"
#: The volume is mounted, but the stored relative directory is missing or not a directory.
STATE_PATH_MISSING = "path_missing"


class MaintenanceService(MaintenanceRelocateMixin, MaintenanceUndoMixin):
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
