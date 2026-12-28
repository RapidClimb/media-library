"""Collection health dialog: roots, missing items, relinking, fingerprints, history.

Every action here only changes catalog rows (or rebuilds fingerprints) - no
media file is moved, renamed, or deleted. Relocation and relinking ask for
confirmation first and are recorded in ``maintenance_history`` so they can be
undone from the same dialog. Fingerprint building runs on a ``QThreadPool``
worker and reports progress through Qt signals.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QWidget,
)

from ..fingerprint_index import FingerprintRefreshReport
from ..maintenance import (
    MaintenanceHistoryRecord,
    MaintenanceService,
    RelocationCandidate,
    RootHealth,
)
from ..operation_journal import OperationJournal
from ..tasks import FingerprintWorker
from .dialog_base import ToolDialog
from .endfield_polish import polish_endfield
from .maintenance_dialog_actions import MaintenanceDialogActionsMixin
from .maintenance_dialog_build import MaintenanceDialogBuildMixin
from .maintenance_dialog_populate import MaintenanceDialogPopulateMixin

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)

__all__ = ["FingerprintWorker", "MaintenanceDialog"]


class MaintenanceDialog(
    MaintenanceDialogBuildMixin,
    MaintenanceDialogPopulateMixin,
    MaintenanceDialogActionsMixin,
    ToolDialog,
):
    """Bilingual collection checkup: roots, missing items, fingerprints, history."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._library = context.library
        self._maintenance = MaintenanceService(
            context.database,
            resolver=context.library.resolver,
            library=context.library,
        )
        self._fingerprints = context.fingerprints
        self._journal = OperationJournal(context.database)
        self._health: list[RootHealth] = []
        self._missing_items: list[LibraryItem] = []
        self._all_items: dict[int, LibraryItem] = {}
        self._history: list[MaintenanceHistoryRecord] = []
        self._candidates: list[RelocationCandidate] = []
        self._candidate_source_id: int | None = None
        self._fingerprint_running = False
        self._fingerprint_worker: FingerprintWorker | None = None
        self._cancel_event: threading.Event | None = None
        self._last_fingerprint_report: FingerprintRefreshReport | None = None
        self._closing = False

        self.setObjectName("maintenanceDialog")
        self.setWindowTitle(self._t("maintenance.title"))
        self.setModal(True)
        self.setMinimumSize(1000, 640)
        self.resize(1260, 860)
        self._build_ui()
        self.register_cleanup(self._shutdown_maintenance, name="maintenance.fingerprints")
        polish_endfield(self)
        self._refresh_all()
        self._center_on_parent(parent)
        self.fit_to_available_screen()
