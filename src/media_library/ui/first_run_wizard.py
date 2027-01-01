"""Three-step first-run wizard: boundaries, confirmed folder, scan receipt (N-17)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QUrl, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..activity import sanitize_error_detail
from ..categories import category_label_key
from ..library import FOLDER_CATEGORIES, LibraryError, LibraryService
from ..onboarding import ScanReceipt
from .dialog_base import ToolDialog
from .dialog_scaffold import DialogHeader, WrappedLabel
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton, ToneFrame
from .main_window_drop import validate_folder_drop
from .paint_kit import SPACE_SCALE as S
from .scan_receipt import receipt_reason_text, receipt_summary_text, receipt_title_key
from .widgets import LanguageComboBox

_STEP_COUNT = 3
_BOUNDARY_KEYS = (
    "onboarding.boundary.local",
    "onboarding.boundary.readonly",
    "onboarding.boundary.control",
)


class _FolderDropZone(ToneFrame):
    """Accepts one local folder and only reports its path; it never adds a root."""

    folder_dropped = Signal(object)
    drop_rejected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("wizardDropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(104)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(S["lg"], S["md"], S["lg"], S["md"])
        self.hint_label = QLabel(self)
        self.hint_label.setObjectName("dialogHint")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label, 1)

    def handle_mime(self, mime: QMimeData) -> bool:
        path, reason = validate_folder_drop(mime)
        if path is not None:
            self.folder_dropped.emit(path)
            return True
        self.drop_rejected.emit(reason or "drop.import.reject.unsupported")
        return False

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # Qt override
        path, _reason = validate_folder_drop(event.mimeData())
        if path is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # Qt override
        path, _reason = validate_folder_drop(event.mimeData())
        if path is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # Qt override
        if self.handle_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()


class FirstRunWizardDialog(ToolDialog):
    """Non-blocking three-step onboarding dialog for an empty library."""

    scan_requested = Signal()
    activity_requested = Signal()
    inbox_requested = Signal()

    def __init__(
        self,
        service: LibraryService,
        t: Callable[..., str],
        parent: QWidget | None = None,
        *,
        initial_category: str = "games",
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._t = t
        self._current_step = 0
        self._receipt: ScanReceipt | None = None
        self._outcome = "skipped"
        self._added_root: object | None = None
        self._folder_error_key: str | None = None
        self._add_error_text: str = ""
        self._initial_category = (
            initial_category if initial_category in FOLDER_CATEGORIES else FOLDER_CATEGORIES[0]
        )
        self.setObjectName("firstRunWizard")
        self.setMinimumSize(680, 540)
        self.resize(760, 620)
        self._build_ui()
        self.retranslate()
        self._goto_step(0)

    # ------------------------------------------------------------------ state
    @property
    def current_step(self) -> int:
        return self._current_step

    @property
    def receipt(self) -> ScanReceipt | None:
        return self._receipt

    @property
    def outcome(self) -> str:
        """``completed`` for done/actions, ``skipped`` for skip or window close."""
        return self._outcome

    def set_folder_path(self, path: Path | str | None) -> None:
        self.path_edit.setText("" if path is None else str(path))
        self._clear_folder_error()
        self._sync_confirm_enabled()

    def handle_drop_mime(self, mime: QMimeData) -> bool:
        return self.drop_zone.handle_mime(mime)

    def set_scan_receipt(self, receipt: ScanReceipt) -> None:
        self._receipt = receipt
        self._render_step2()
        self._sync_step2_actions()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.step_label = QLabel(self)
        self.step_label.setObjectName("eyebrow")
        top.addWidget(self.step_label)
        top.addStretch(1)
        layout.addLayout(top)
        layout.addSpacing(S["sm"])

        self.header = DialogHeader(
            self,
            eyebrow=t("onboarding.eyebrow"),
            title=t("onboarding.step1.title"),
            description=t("onboarding.step1.description"),
        )
        self.header.add_to(layout)
        layout.addSpacing(S["lg"])

        self.stack = QStackedWidget(self)
        self.stack.setObjectName("firstRunWizardStack")
        self.stack.addWidget(self._build_step1())
        self.stack.addWidget(self._build_step2())
        self.stack.addWidget(self._build_step3())
        layout.addWidget(self.stack, 1)
        layout.addSpacing(S["md"])

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(S["sm"])
        self.skip_button = self._footer_button("secondaryButton", footer)
        self.skip_button.clicked.connect(self._on_skip)
        self.back_button = self._footer_button("secondaryButton", footer)
        self.back_button.clicked.connect(lambda: self._goto_step(1))
        footer.addStretch(1)
        self.next_button = self._footer_button("primaryButton", footer)
        self.next_button.clicked.connect(lambda: self._goto_step(1))
        self.confirm_button = self._footer_button("primaryButton", footer)
        self.confirm_button.clicked.connect(self._on_confirm_folder)
        self.view_activity_button = self._footer_button("secondaryButton", footer)
        self.view_activity_button.clicked.connect(self._on_view_activity)
        self.open_inbox_button = self._footer_button("secondaryButton", footer)
        self.open_inbox_button.clicked.connect(self._on_open_inbox)
        self.finish_button = self._footer_button("primaryButton", footer)
        self.finish_button.clicked.connect(self._on_finish)
        layout.addLayout(footer)

    def _build_step1(self) -> QWidget:
        page = QWidget(self.stack)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["md"])
        self.boundary_heading = QLabel(page)
        self.boundary_heading.setObjectName("sectionHeading")
        layout.addWidget(self.boundary_heading)
        self.boundary_labels: list[WrappedLabel] = []
        self._boundary_index_labels: list[QLabel] = []
        for _index in range(len(_BOUNDARY_KEYS)):
            row = QHBoxLayout()
            row.setSpacing(S["md"])
            index_label = QLabel(page)
            index_label.setObjectName("eyebrow")
            index_label.setFixedWidth(28)
            row.addWidget(index_label, 0, Qt.AlignmentFlag.AlignTop)
            label = WrappedLabel("", page, max_width=600)
            label.setObjectName("dialogDescription")
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            row.addWidget(label, 1)
            layout.addLayout(row)
            self._boundary_index_labels.append(index_label)
            self.boundary_labels.append(label)
        layout.addStretch(1)
        return page

    def _build_step2(self) -> QWidget:
        page = QWidget(self.stack)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["sm"])

        category_row = QHBoxLayout()
        category_row.setSpacing(S["md"])
        self.category_label = QLabel(page)
        self.category_label.setObjectName("fieldLabel")
        category_row.addWidget(self.category_label)
        self.category_combo = LanguageComboBox(page)
        self.category_combo.setObjectName("categoryCombo")
        self.category_combo.setMinimumWidth(190)
        for category in FOLDER_CATEGORIES:
            self.category_combo.addItem(self._t(category_label_key(category)), category)
        self.category_combo.setCurrentIndex(FOLDER_CATEGORIES.index(self._initial_category))
        category_row.addWidget(self.category_combo)
        category_row.addStretch(1)
        layout.addLayout(category_row)
        layout.addSpacing(S["xs"])

        self.path_label = QLabel(page)
        self.path_label.setObjectName("fieldLabel")
        layout.addWidget(self.path_label)
        path_row = QHBoxLayout()
        path_row.setSpacing(S["sm"])
        self.path_edit = QLineEdit(page)
        self.path_edit.setObjectName("wizardPathEdit")
        self.path_edit.setClearButtonEnabled(True)
        self.path_edit.textChanged.connect(self._on_path_changed)
        path_row.addWidget(self.path_edit, 1)
        self.choose_button = self._footer_button("secondaryButton", path_row, parent=page)
        self.choose_button.clicked.connect(self._choose_folder)
        layout.addLayout(path_row)
        layout.addSpacing(S["xs"])

        self.drop_zone = _FolderDropZone(page)
        self.drop_zone.folder_dropped.connect(self._on_folder_dropped)
        self.drop_zone.drop_rejected.connect(self._on_drop_rejected)
        layout.addWidget(self.drop_zone)

        self.folder_error_label = QLabel(page)
        self.folder_error_label.setObjectName("dialogHint")
        self.folder_error_label.setWordWrap(True)
        self.folder_error_label.hide()
        layout.addWidget(self.folder_error_label)
        layout.addStretch(1)
        return page

    def _build_step3(self) -> QWidget:
        page = QWidget(self.stack)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["md"])

        self.receipt_card = ToneFrame(page)
        self.receipt_card.setObjectName("wizardReceiptCard")
        card_layout = QVBoxLayout(self.receipt_card)
        card_layout.setContentsMargins(S["lg"], S["md"], S["lg"], S["md"])
        card_layout.setSpacing(S["sm"])
        self.status_label = QLabel(self.receipt_card)
        self.status_label.setObjectName("receiptSummary")
        self.status_label.setWordWrap(True)
        card_layout.addWidget(self.status_label)
        self.summary_label = QLabel(self.receipt_card)
        self.summary_label.setObjectName("receiptDetails")
        self.summary_label.setWordWrap(True)
        self.summary_label.hide()
        card_layout.addWidget(self.summary_label)
        self.error_label = QLabel(self.receipt_card)
        self.error_label.setObjectName("receiptDetails")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)
        layout.addWidget(self.receipt_card)

        self.step3_hint = QLabel(page)
        self.step3_hint.setObjectName("dialogHint")
        self.step3_hint.setWordWrap(True)
        layout.addWidget(self.step3_hint)
        layout.addStretch(1)
        return page

    def _footer_button(
        self, object_name: str, layout: QHBoxLayout, *, parent: QWidget | None = None
    ) -> ChamferButton:
        button = ChamferButton(parent if parent is not None else self)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        layout.addWidget(button)
        return button

    # ------------------------------------------------------------------ rendering
    def _goto_step(self, step: int) -> None:
        self._current_step = max(0, min(int(step), _STEP_COUNT - 1))
        self.stack.setCurrentIndex(self._current_step)
        self._render_header()
        self._render_footer()
        if self._current_step == 2:
            self._render_step2()
        self._sync_confirm_enabled()
        self._sync_step2_actions()

    def _render_header(self) -> None:
        t = self._t
        self.step_label.setText(
            t(
                "onboarding.step_indicator",
                current=f"{self._current_step + 1:02d}",
                total=f"{_STEP_COUNT:02d}",
            )
        )
        self.header.eyebrow_label.setText(t("onboarding.eyebrow"))
        self.header.title_label.setText(t(f"onboarding.step{self._current_step + 1}.title"))
        if self.header.description_label is not None:
            self.header.description_label.setText(
                t(f"onboarding.step{self._current_step + 1}.description")
            )

    def _render_footer(self) -> None:
        t = self._t
        self.skip_button.setText(t("onboarding.action.skip"))
        self.back_button.setText(t("onboarding.action.back"))
        self.next_button.setText(t("onboarding.action.next"))
        self.confirm_button.setText(t("onboarding.action.confirm"))
        self.view_activity_button.setText(t("onboarding.receipt.actions.activity"))
        self.open_inbox_button.setText(t("onboarding.receipt.actions.inbox"))
        self.finish_button.setText(t("onboarding.action.finish"))
        for button in (
            self.skip_button,
            self.next_button,
            self.confirm_button,
            self.view_activity_button,
            self.open_inbox_button,
            self.finish_button,
        ):
            button.setAccessibleName(button.text())
        step = self._current_step
        self.skip_button.setVisible(step in (0, 1))
        self.back_button.setVisible(step == 1)
        self.next_button.setVisible(step == 0)
        self.confirm_button.setVisible(step == 1)
        self.view_activity_button.setVisible(step == 2)
        self.open_inbox_button.setVisible(step == 2)
        self.finish_button.setVisible(step == 2)

    def _render_step1(self) -> None:
        t = self._t
        self.boundary_heading.setText(t("onboarding.step1.heading"))
        for index, (label, key) in enumerate(
            zip(self.boundary_labels, _BOUNDARY_KEYS, strict=True)
        ):
            label.setText(t(key))
            self._boundary_index_labels[index].setText(f"{index + 1:02d}")

    def _render_step2_page(self) -> None:
        t = self._t
        self.category_label.setText(t("onboarding.step2.category_label"))
        self.path_label.setText(t("onboarding.step2.path_label"))
        self.path_edit.setPlaceholderText(t("onboarding.step2.path_placeholder"))
        self.path_edit.setAccessibleName(t("onboarding.step2.path_label"))
        self.choose_button.setText(t("onboarding.step2.choose"))
        self.choose_button.setAccessibleName(self.choose_button.text())
        self.drop_zone.hint_label.setText(t("onboarding.step2.drop_hint"))
        for index in range(self.category_combo.count()):
            data = self.category_combo.itemData(index)
            if isinstance(data, str):
                self.category_combo.setItemText(index, t(category_label_key(data)))

    def _render_step2(self) -> None:
        t = self._t
        receipt = self._receipt
        if receipt is None:
            self.status_label.setText(t("onboarding.step3.scanning"))
            self.summary_label.setText("")
            self.summary_label.hide()
            self.error_label.setText("")
            self.error_label.hide()
            return
        self.status_label.setText(t(receipt_title_key(receipt)))
        self.summary_label.setText(receipt_summary_text(t, receipt))
        self.summary_label.show()
        reason = receipt_reason_text(t, receipt)
        self.error_label.setText(reason)
        self.error_label.setVisible(bool(reason))

    def _render_step3_page(self) -> None:
        self.step3_hint.setText(self._t("onboarding.step3.description"))
        self._render_step2()

    def retranslate(self) -> None:
        self.setWindowTitle(self._t("onboarding.window_title"))
        self._render_step1()
        self._render_step2_page()
        self._render_step3_page()
        self._render_header()
        self._render_footer()
        if self._folder_error_key:
            self.folder_error_label.setText(self._t(self._folder_error_key))
        elif self._add_error_text:
            self.folder_error_label.setText(
                self._t("onboarding.step2.add_failed", detail=self._add_error_text)
            )
        self._sync_confirm_enabled()
        self._sync_step2_actions()
        polish_endfield(self)

    # ------------------------------------------------------------------ actions
    def _validated_selected_path(self) -> Path | None:
        raw = self.path_edit.text().strip()
        if not raw:
            return None
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(raw)])
        path, _reason = validate_folder_drop(mime)
        return path

    def _on_path_changed(self, _text: str) -> None:
        self._clear_folder_error()
        self._sync_confirm_enabled()

    def _sync_confirm_enabled(self) -> None:
        self.confirm_button.setEnabled(self._validated_selected_path() is not None)

    def _sync_step2_actions(self) -> None:
        ready = self._receipt is not None
        for button in (self.view_activity_button, self.open_inbox_button, self.finish_button):
            button.setEnabled(ready)

    def _choose_folder(self) -> None:
        start = self.path_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, self._t("onboarding.step2.choose"), start)
        if chosen:
            self.set_folder_path(chosen)

    def _on_folder_dropped(self, path: object) -> None:
        if isinstance(path, Path):
            self.set_folder_path(path)

    def _on_drop_rejected(self, reason_key: str) -> None:
        self._folder_error_key = reason_key
        self._add_error_text = ""
        self.folder_error_label.setText(self._t(reason_key))
        self.folder_error_label.show()

    def _clear_folder_error(self) -> None:
        self._folder_error_key = None
        self._add_error_text = ""
        self.folder_error_label.setText("")
        self.folder_error_label.hide()

    def _on_confirm_folder(self) -> None:
        path = self._validated_selected_path()
        if path is None:
            self._on_drop_rejected("onboarding.step2.invalid_path")
            return
        category = self.category_combo.currentData()
        if not isinstance(category, str) or category not in FOLDER_CATEGORIES:
            category = FOLDER_CATEGORIES[0]
        self._clear_folder_error()
        try:
            root = self._service.add_root(category, path)
        except (LibraryError, OSError) as exc:
            self._add_error_text = sanitize_error_detail(str(exc)) or self._t(
                "activity.error.failed"
            )
            self.folder_error_label.setText(
                self._t("onboarding.step2.add_failed", detail=self._add_error_text)
            )
            self.folder_error_label.show()
            return
        self._added_root = root
        self._receipt = None
        self._render_step1()
        self._render_step2_page()
        self._render_step3_page()
        self._goto_step(2)
        self.scan_requested.emit()

    def _on_skip(self) -> None:
        self._outcome = "skipped"
        self.reject()

    def _on_finish(self) -> None:
        self._outcome = "completed"
        self.accept()

    def _on_view_activity(self) -> None:
        self._outcome = "completed"
        self.accept()
        self.activity_requested.emit()

    def _on_open_inbox(self) -> None:
        self._outcome = "completed"
        self.accept()
        self.inbox_requested.emit()

    def reject(self) -> None:
        if self._outcome not in ("completed", "skipped"):
            self._outcome = "skipped"
        super().reject()


__all__ = ["FirstRunWizardDialog"]
