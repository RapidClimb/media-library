"""Similar-image review dialog (N-13): scan, inspect groups, record decisions.

Read-only: groups perceptually similar images through
:class:`SimilarImageFinder`, shows a thumbnail for each group's anchor image
and lets the user record the same decisions as the duplicate dialog (primary
/ duplicate / alternative / unrelated).  Nothing is deleted or moved here.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QListWidgetItem

from ....storage import SimilarImageFinder, SimilarImageReport
from ....storage.decisions import DecisionSession, similar_session
from ...dialog_utils import exec_and_release
from .decision_flow import DecisionDialogBase, wrapped_item_height

logger = logging.getLogger(__name__)

_JOB_KEY = "similar_images:find"
_GROUP_ROW_MIN_HEIGHT = 112
_GROUP_ICON_SPACE = 128


class SimilarImagesDialog(DecisionDialogBase):
    """Groups perceptually similar images and records per-group review decisions."""

    I18N_PREFIX = "similar"
    OBJECT_PREFIX = "similar"
    DIALOG_OBJECT_NAME = "similarImagesDialog"
    JOB_KEY = _JOB_KEY
    JOB_KIND = "similar_images"
    REPORT_CLASS = SimilarImageReport
    GROUP_ROW_MIN_HEIGHT = _GROUP_ROW_MIN_HEIGHT
    GROUP_ICON_SPACE = _GROUP_ICON_SPACE
    HAS_EMPTY_STATE = True
    FOOTER_ORDER = ("scan", "cancel", "compare", "close")

    # ------------------------------------------------------------------ service wiring
    def _create_service(self) -> SimilarImageFinder:
        service = getattr(self._context, "similar_images", None)
        return (
            service if service is not None else SimilarImageFinder(self._context.storage_inventory)
        )

    def _configure_results_list(self, view) -> None:
        view.setIconSize(QSize(88, 88))

    def _after_build_ui(self) -> None:
        # Kept as aliases for callers that inspect the group file list directly.
        self.files_panel = self.decision_panel
        self.files_title = self.decision_panel.files_title
        self.files_list = self.decision_panel.files_list
        self.results_container.hide()

    def _build_session(self, report: SimilarImageReport) -> DecisionSession:
        return similar_session(report)

    def _summary_text(self, report: SimilarImageReport) -> str:
        return self._t(
            "similar.summary",
            scanned=report.scanned_files,
            images=report.image_files,
            hashed=report.hashed_images,
            groups=len(report.groups),
            files=report.similar_file_count,
        )

    def _on_scan_started(self) -> None:
        self.results_container.hide()
        if self.empty_state is not None:
            self.empty_state.hide()

    def _exec_dialog(self, dialog: QDialog) -> None:
        exec_and_release(dialog)

    @staticmethod
    def _thumbnail(path) -> QIcon:
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return QIcon()
        return QIcon(
            pixmap.scaled(
                88,
                88,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    # ------------------------------------------------------------------ report rendering
    def _show_empty_report(self) -> None:
        super()._show_empty_report()
        if self.empty_state is not None:
            self.empty_state.set_text(self._t("similar.empty_title"), self._t("similar.empty"))
            self.empty_state.show()
        self.results_container.hide()

    def _show_results_report(self) -> None:
        if self.empty_state is not None:
            self.empty_state.hide()
        self.results_container.show()

    def _build_group_item(self, index: int, group: Any) -> QListWidgetItem:
        t = self._t
        assert self._session is not None
        key = self._group_keys[index]
        status = (
            t("decision.group_processed")
            if self._session.is_processed(key)
            else t("decision.group_unprocessed")
        )
        flags: list[str] = []
        if group.same_root:
            flags.append(t("similar.flag.same_root"))
        if group.same_size:
            flags.append(t("similar.flag.same_size"))
        flag_text = " / ".join(flags) if flags else t("similar.flag.mixed")
        header = t(
            "similar.group_title",
            index=index + 1,
            count=group.count,
            distance=group.max_distance,
            flags=flag_text,
        )
        paths = "\n".join(f"    {record.path}" for record in group.files)
        item = QListWidgetItem(f"{status} │ {header}\n{paths}")
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setSizeHint(
            QSize(
                0,
                wrapped_item_height(
                    self.results_list,
                    item.text(),
                    min_height=_GROUP_ROW_MIN_HEIGHT,
                    icon_space=_GROUP_ICON_SPACE,
                ),
            )
        )
        icon = self._thumbnail(group.anchor.path)
        if not icon.isNull():
            item.setIcon(icon)
        item.setToolTip("\n".join(str(record.path) for record in group.files))
        return item
