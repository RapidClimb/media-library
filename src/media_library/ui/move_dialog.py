"""Confirm a category/destination for one inbox item and perform a safe move."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ..errors import format_error_for_user, to_app_error
from ..inbox import InboxEntry, suggest_categories
from ..library import FOLDER_CATEGORIES
from ..moving import MovePlan, MoveResult, MoveService
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, WrappedLabel
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_size
from .paint_kit import LABEL_WIDTH, text_width, ui_font
from .status_feedback import announce_status
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class MoveDialog(CenteredDialog):
    """Show local category suggestions, let the user choose, then move whole items."""

    def __init__(
        self,
        context: AppContext,
        source_path: Path | str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._library = context.library
        self._t = context.translator.tr
        self._mover: MoveService = context.mover
        entry = context.inbox.describe(source_path)
        if entry is None:
            from ..moving import MoveError

            raise MoveError("The inbox item is no longer available.")
        self._entry: InboxEntry = entry
        self._suggestions = suggest_categories(entry)
        self._plan: MovePlan | None = None
        self._result: MoveResult | None = None
        self._moved = False
        self.setObjectName("moveDialog")
        self.setWindowTitle(self._t("inbox.move.window_title", title=entry.title))
        self.setModal(True)
        self.setMinimumSize(780, 640)
        self.resize(880, 700)
        self._build_ui()
        polish_endfield(self)
        self._center_on_parent(parent)

    @property
    def moved(self) -> bool:
        return self._moved

    @property
    def move_result(self) -> MoveResult | None:
        return self._result

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._cancel_button = QPushButton(t("inbox.move.close"), root)
        self._cancel_button.setObjectName("secondaryButton")
        self._cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_button.clicked.connect(self.reject)
        header = DialogHeader(
            root,
            eyebrow=t("inbox.move.badge"),
            title=self._entry.title,
            trailing=self._cancel_button,
        )
        self._header = header
        self._title_label = header.title_label
        header.add_to(layout)
        layout.addSpacing(12)
        hint = WrappedLabel(t("inbox.move.hint"), root)
        hint.setObjectName("metadataHint")
        layout.addWidget(hint)
        layout.addSpacing(12)

        source_panel = QFrame(root)
        source_panel.setObjectName("metadataPanel")
        source_layout = QVBoxLayout(source_panel)
        source_layout.setContentsMargins(16, 12, 16, 12)
        source_layout.setSpacing(4)
        self._source_label = QLabel(root)
        self._source_label.setObjectName("detailValue")
        self._source_label.setWordWrap(True)
        self._source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._source_label.setText(t("inbox.move.source_label", path=str(self._entry.path)))
        self._meta_label = QLabel(root)
        self._meta_label.setObjectName("metadataHint")
        if self._entry.is_directory:
            kind_label = t("library.kind.folder")
        else:
            kind_label = t("library.kind.file", ext=self._entry.kind.upper())
        size = format_size(self._entry.size_bytes)
        self._meta_label.setText(f"{kind_label} / {size}" if size else kind_label)
        source_layout.addWidget(self._source_label)
        source_layout.addWidget(self._meta_label)
        layout.addWidget(source_panel)
        layout.addSpacing(12)

        suggestions_heading = QLabel(t("inbox.move.suggestions_heading"), root)
        suggestions_heading.setObjectName("sectionHeading")
        layout.addWidget(suggestions_heading)
        layout.addSpacing(4)
        self._suggestion_label = QLabel(root)
        self._suggestion_label.setObjectName("metadataHint")
        self._suggestion_label.setWordWrap(True)
        self._suggestion_label.setText(self._suggestions_text())
        layout.addWidget(self._suggestion_label)
        layout.addSpacing(12)

        destination_heading = QLabel(t("inbox.move.destination_heading"), root)
        destination_heading.setObjectName("sectionHeading")
        layout.addWidget(destination_heading)
        layout.addSpacing(8)

        category_row = QHBoxLayout()
        category_row.setSpacing(12)
        # RV-17: key column was a fixed 110 px; "Destination folder" in en
        # needs ~122 px and was clipped.  Measure the longest localized key.
        key_font = ui_font(11, 700, width=LABEL_WIDTH)
        key_width = max(
            [110]
            + [
                text_width(t(key), key_font) + 2
                for key in ("inbox.move.category_label", "inbox.move.root_label")
            ]
        )
        category_label = QLabel(t("inbox.move.category_label"), root)
        category_label.setObjectName("detailKey")
        category_label.setFixedWidth(key_width)
        self._category_combo = LanguageComboBox(root)
        self._category_combo.setObjectName("categoryCombo")
        self._category_combo.setMinimumWidth(290)
        self._category_combo.setAccessibleName(t("inbox.move.category_label"))
        for category in FOLDER_CATEGORIES:
            self._category_combo.addItem(t(f"nav.{category}"), category)
        self._category_combo.setPlaceholderText(t("inbox.move.choose_category"))
        self._category_combo.blockSignals(True)
        self._category_combo.setCurrentIndex(-1)
        if self._suggestions:
            index = self._category_combo.findData(self._suggestions[0].category)
            if index >= 0:
                self._category_combo.setCurrentIndex(index)
        self._category_combo.blockSignals(False)
        category_row.addWidget(category_label)
        category_row.addWidget(self._category_combo)
        category_row.addStretch(1)
        layout.addLayout(category_row)
        layout.addSpacing(8)

        root_row = QHBoxLayout()
        root_row.setSpacing(12)
        root_label = QLabel(t("inbox.move.root_label"), root)
        root_label.setObjectName("detailKey")
        root_label.setFixedWidth(key_width)
        self._root_combo = LanguageComboBox(root)
        self._root_combo.setObjectName("categoryCombo")
        self._root_combo.setMinimumWidth(290)
        self._root_combo.setAccessibleName(t("inbox.move.root_label"))
        root_row.addWidget(root_label)
        root_row.addWidget(self._root_combo)
        root_row.addStretch(1)
        layout.addLayout(root_row)
        layout.addSpacing(8)

        self._target_label = QLabel(root)
        self._target_label.setObjectName("detailValue")
        self._target_label.setWordWrap(True)
        self._target_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._target_label)
        layout.addSpacing(4)
        self._conflict_label = QLabel(root)
        self._conflict_label.setObjectName("moveWarning")
        self._conflict_label.setWordWrap(True)
        self._conflict_label.hide()
        layout.addWidget(self._conflict_label)
        layout.addStretch(1)

        self._status_label = QLabel("", root)
        self._status_label.setObjectName("metadataStatus")
        self._status_label.setWordWrap(True)
        self._status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._status_label)
        layout.addSpacing(8)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self._move_button = QPushButton(t("inbox.move.confirm"), root)
        self._move_button.setObjectName("primaryButton")
        self._move_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._move_button.setEnabled(False)
        self._move_button.clicked.connect(self._on_move_clicked)
        button_row.addWidget(self._move_button)
        layout.addLayout(button_row)

        self._category_combo.currentIndexChanged.connect(self._on_category_changed)
        self._root_combo.currentIndexChanged.connect(self._refresh_plan_preview)
        self._on_category_changed()

    def _suggestions_text(self) -> str:
        if not self._suggestions:
            return self._t("inbox.suggestions.none")
        lines: list[str] = []
        for suggestion in self._suggestions:
            reasons = ", ".join(self._t(f"inbox.reason.{reason}") for reason in suggestion.reasons)
            lines.append(
                self._t(
                    "inbox.suggestion.line",
                    category=self._t(f"nav.{suggestion.category}"),
                    confidence=suggestion.confidence,
                    reasons=reasons,
                )
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------ plan preview
    def _populate_roots(self) -> None:
        previous = self._root_combo.currentData() if self._root_combo.count() else None
        category = self._category_combo.currentData()
        roots = []
        if isinstance(category, str):
            roots = [
                root
                for root in self._library.list_roots(category)
                if root.online and root.resolved_root is not None
            ]
        self._root_combo.blockSignals(True)
        self._root_combo.clear()
        default_index = 0
        previous_index = -1
        for root in roots:
            label = str(root.resolved_root)
            if root.is_default:
                label += self._t("inbox.move.root_default_suffix")
                default_index = self._root_combo.count()
            if previous is not None and str(root.resolved_root) == previous:
                previous_index = self._root_combo.count()
            self._root_combo.addItem(label, str(root.resolved_root))
        if roots:
            self._root_combo.setCurrentIndex(
                previous_index if previous_index >= 0 else default_index
            )
        else:
            self._root_combo.setCurrentIndex(-1)
        self._root_combo.blockSignals(False)

    def _on_category_changed(self, *_args) -> None:
        if self._moved:
            return
        self._populate_roots()
        self._refresh_plan_preview()

    def _refresh_plan_preview(self, *_args) -> None:
        if self._moved or self._move_button.text() == self._t("inbox.move.working"):
            return
        self._plan = None
        category = self._category_combo.currentData()
        if not isinstance(category, str):
            self._target_label.setText("")
            self._conflict_label.hide()
            self._move_button.setEnabled(False)
            return
        if self._root_combo.count() == 0 or not isinstance(self._root_combo.currentData(), str):
            self._target_label.setText(self._t("inbox.move.no_roots"))
            self._conflict_label.hide()
            self._move_button.setEnabled(False)
            return
        destination_dir = Path(self._root_combo.currentData())
        try:
            plan = self._mover.plan_move(self._entry.path, destination_dir, category)
        except Exception as exc:
            logger.warning(
                "Could not plan move for %s: %s", self._entry.path, to_app_error(exc).detail
            )
            self._target_label.setText(
                format_error_for_user(exc, self._t, message_key="inbox.move.plan_failed")
            )
            self._conflict_label.hide()
            self._move_button.setEnabled(False)
            return
        self._plan = plan
        self._target_label.setText(self._t("inbox.move.target_label", path=str(plan.destination)))
        if plan.conflict_renamed:
            self._conflict_label.setText(self._t("inbox.move.conflict", path=str(plan.destination)))
            self._conflict_label.show()
        else:
            self._conflict_label.hide()
        self._move_button.setEnabled(True)

    def _set_status(self, text: str, *, tone: str = "ok") -> None:
        set_text_tone(self._status_label, "attention" if tone == "error" else "ink")
        announce_status(self._status_label, text, transient=tone != "error")

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self._category_combo.setEnabled(False)
            self._root_combo.setEnabled(False)
            self._cancel_button.setEnabled(False)
            self._move_button.setEnabled(False)
        elif not self._moved:
            self._category_combo.setEnabled(True)
            self._root_combo.setEnabled(self._root_combo.count() > 0)
            self._cancel_button.setEnabled(True)
            self._move_button.setEnabled(self._plan is not None)

    # ------------------------------------------------------------------ action
    def _on_move_clicked(self) -> None:
        if self._moved:
            self.accept()
            return
        self._confirm_move()

    def _confirm_move(self) -> None:
        if self._moved or self._plan is None:
            return
        self._set_status(self._t("inbox.move.working"))
        self._set_busy(True)
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        QApplication.processEvents()
        result: MoveResult | None = None
        try:
            result = self._mover.execute_move(self._plan)
        except Exception as exc:
            logger.warning(
                "Could not move inbox item %s: %s",
                self._entry.path,
                to_app_error(exc).detail,
            )
            self._set_status(
                format_error_for_user(exc, self._t, message_key="inbox.move.failed"),
                tone="error",
            )
        finally:
            QApplication.restoreOverrideCursor()
            self._set_busy(False)
        if result is None:
            self._refresh_plan_preview()
            return
        self._result = result
        self._moved = True
        self._category_combo.setEnabled(False)
        self._root_combo.setEnabled(False)
        self._cancel_button.setEnabled(False)
        self._target_label.setText(
            self._t("inbox.move.target_label", path=str(result.plan.destination))
        )
        self._conflict_label.hide()
        category_label = self._t(f"nav.{result.plan.category}")
        if result.status == "completed":
            self._set_status(
                self._t(
                    "inbox.move.succeeded",
                    name=result.plan.final_name,
                    category=category_label,
                    path=str(result.plan.destination),
                )
            )
        elif result.status == "partial":
            self._set_status(
                self._t("inbox.move.partial", detail=result.message or ""),
                tone="warning",
            )
        else:
            self._set_status(
                self._t("inbox.move.failed", detail=result.message or ""),
                tone="error",
            )
        self._move_button.setText(self._t("inbox.move.finish"))
        self._move_button.setEnabled(True)
