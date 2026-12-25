"""Read-only scanning and local metadata for independent mixed collections."""

from __future__ import annotations

import logging
from contextlib import contextmanager

from ..database import Database
from ..library import LibraryService
from ..paths import AppPaths
from .service_read import MixedReadMixin
from .service_scan import MixedScanMixin
from .service_write import MixedWriteMixin

logger = logging.getLogger(__name__)


class MixedCollectionService(MixedScanMixin, MixedReadMixin, MixedWriteMixin):
    """Owns mixed collections; never moves or deletes media files."""

    def __init__(self, database: Database, paths: AppPaths, library: LibraryService) -> None:
        self.database = database
        self.paths = paths
        self.library = library
        self.root = paths.mixed_collections_dir
        self._revision = 0

    @property
    def revision(self) -> int:
        """Monotonic write revision used to cache membership lookups in the UI."""
        return self._revision

    @contextmanager
    def _transaction(self):
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
                self._revision += 1
            except Exception:
                connection.rollback()
                raise
        finally:
            connection.close()


__all__ = ["MixedCollectionService"]
