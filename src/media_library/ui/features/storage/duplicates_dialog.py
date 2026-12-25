"""Duplicate review dialog (N-13): scan, pick groups, record decisions.

Read-only: scans the active roots through :class:`DuplicateFinder`, lists
duplicate groups, and lets the user mark the primary file / duplicate /
alternative / unrelated.  Nothing is deleted or moved from this dialog.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QListWidgetItem

from ....media_files import IMAGE_EXTENSIONS
from ....path_identity import extension_key
from ....storage import DuplicateFinder, DuplicateReport
from ....storage.decisions import DecisionFile, DecisionSession, duplicate_session
from ....tasks.jobs import JobEvent
from ...formatting import format_size
from .decision_flow import DecisionDialogBase, wrapped_item_height

logger = logging.getLogger(__name__)

_JOB_KEY = "duplicates:find"
_GROUP_ROW_MIN_HEIGHT = 88


class DuplicatesDialog(DecisionDialogBase):
    """Runs the three-stage duplicate finder and lets the user record decisions."""

    I18N_PREFIX = "duplicates"
    OBJECT_PREFIX = "duplicates"
    DIALOG_OBJECT_NAME = "duplicatesDialog"
    JOB_KEY = _JOB_KEY
    JOB_KIND = "duplicates"
    REPORT_CLASS = DuplicateReport
    GROUP_ROW_MIN_HEIGHT = _GROUP_ROW_MIN_HEIGHT
    FOOTER_ORDER = ("compare", "scan", "cancel", "close")

    # ------------------------------------------------------------------ service wiring
    def _create_service(self) -> DuplicateFinder:
        service = getattr(self._context, "duplicates", None)
        return service if service is not None else DuplicateFinder(self._context.storage_inventory)

    @staticmethod
    def _is_comparable(file: DecisionFile) -> bool:
        return extension_key(Path(file.path).name) in IMAGE_EXTENSIONS

    def _decision_panel_options(self) -> dict[str, Any]:
        return {"comparable": self._is_comparable}

    def _build_session(self, report: DuplicateReport) -> DecisionSession:
        return duplicate_session(report)

    def _summary_text(self, report: DuplicateReport) -> str:
        return self._t(
            "duplicates.summary",
            scanned=report.scanned_files,
            candidates=report.candidate_groups,
            groups=len(report.groups),
            files=report.duplicate_file_count,
            bytes=format_size(report.duplicate_bytes),
        )

    def _progress_text(self, event: JobEvent) -> str:
        label = event.message.rsplit(":", 1)[0] or event.message
        return self._t("duplicates.progress", done=event.done, total=event.total, stage=label)

    # ------------------------------------------------------------------ report rendering
    def _show_empty_report(self) -> None:
        super()._show_empty_report()
        self.results_list.addItem(QListWidgetItem(self._t("duplicates.empty")))

    def _build_group_item(self, index: int, group) -> QListWidgetItem:
        t = self._t
        assert self._session is not None
        key = self._group_keys[index]
        status = (
            t("decision.group_processed")
            if self._session.is_processed(key)
            else t("decision.group_unprocessed")
        )
        header = t(
            "duplicates.group_title",
            index=index + 1,
            count=group.count,
            size=format_size(group.size_bytes),
            digest=group.digest[:16],
        )
        paths = "\n".join(f"    {record.path}" for record in group.files)
        item = QListWidgetItem(f"{status} │ {header}\n{paths}")
        item.setToolTip(t("duplicates.group_tooltip", digest=group.digest))
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setSizeHint(
            QSize(
                0,
                wrapped_item_height(
                    self.results_list, item.text(), min_height=_GROUP_ROW_MIN_HEIGHT
                ),
            )
        )
        return item
