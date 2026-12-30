"""Manual update-check dialog with GitHub release notes and SHA-256 values."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRect, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..errors import ErrorInfo, sanitize_error_detail, to_app_error
from ..tasks.boundary import TaskScope, require_background_thread
from ..tasks.jobs import JobContext, JobManager, JobSpec
from ..update_check import ReleaseAsset, ReleaseInfo, UpdateCheckError
from .dialog_base import CenteredDialog, fit_dialog_to_screen
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import Hairline
from .features.common.error_presenter import ErrorPresenter
from .formatting import format_local_time, format_size

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class _CheckBridge(QObject):
    """Queues worker-thread results back onto the dialog's UI thread."""

    succeeded = Signal(object)
    failed = Signal(str, str)


class UpdateCheckDialog(CenteredDialog):
    """Show the latest stable release and checksums fetched on explicit request."""

    def __init__(
        self,
        context: AppContext | None,
        parent: QWidget | None = None,
        *,
        checker=None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._checker = checker or (
            getattr(context, "update_checker", None) if context is not None else None
        )
        self._t = context.translator.tr if context is not None else (lambda key, **kw: key)
        self._bridge = _CheckBridge(self)
        self._bridge.succeeded.connect(self._on_check_succeeded)
        self._bridge.failed.connect(self._on_check_failed)
        self._scope = TaskScope(JobManager(self), self)
        self._scope.succeeded.connect(self._on_scope_succeeded)
        self._checking = False
        self._started = False
        self._closed = False
        self._language_connected = False
        self._release: ReleaseInfo | None = None
        self._error_code = ""
        self._error_detail = ""
        self._last_copied = ""
        self.setObjectName("updateCheckDialog")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(640, 520)
        self.resize(760, 640)
        self._build_ui()
        polish_endfield(self)
        self._retranslate()
        self._center_on_parent(parent)
        if context is not None:
            context.translator.language_changed.connect(self._on_language_changed)
            self._language_connected = True
        self.register_cleanup(self._detach, name="update_check.detach")

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._close_header_button = QPushButton(root)
        self._close_header_button.setObjectName("secondaryButton")
        self._close_header_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_header_button.clicked.connect(self.reject)
        self._header = DialogHeader(
            root,
            eyebrow="",
            title="",
            description="",
            trailing=self._close_header_button,
        )
        self._header.add_to(layout)
        layout.addSpacing(16)
        layout.addWidget(Hairline(root))
        layout.addSpacing(16)

        self._status_label = QLabel(root)
        self._status_label.setObjectName("detailCover")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)
        layout.addSpacing(4)
        self._detail_label = QLabel(root)
        self._detail_label.setObjectName("settingsHint")
        self._detail_label.setWordWrap(True)
        layout.addWidget(self._detail_label)
        layout.addSpacing(4)
        self._meta_label = QLabel(root)
        self._meta_label.setObjectName("settingsMetric")
        self._meta_label.setWordWrap(True)
        layout.addWidget(self._meta_label)
        layout.addSpacing(12)

        self._result_widget = QWidget(root)
        result_layout = QVBoxLayout(self._result_widget)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(8)
        self._release_label = QLabel(self._result_widget)
        self._release_label.setObjectName("settingsItemTitle")
        self._release_label.setWordWrap(True)
        result_layout.addWidget(self._release_label)
        self._notes_heading = QLabel(self._result_widget)
        self._notes_heading.setObjectName("settingsSectionTitle")
        result_layout.addWidget(self._notes_heading)
        self._notes_edit = QPlainTextEdit(self._result_widget)
        self._notes_edit.setObjectName("updateNotes")
        self._notes_edit.setReadOnly(True)
        self._notes_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._notes_edit.setFrameShape(QFrame.Shape.NoFrame)
        self._notes_edit.setMinimumHeight(112)
        self._notes_edit.setMaximumHeight(168)
        result_layout.addWidget(self._notes_edit)
        self._assets_heading = QLabel(self._result_widget)
        self._assets_heading.setObjectName("settingsSectionTitle")
        result_layout.addWidget(self._assets_heading)
        self._asset_list = QListWidget(self._result_widget)
        self._asset_list.setObjectName("updateAssetList")
        self._asset_list.setFrameShape(QFrame.Shape.NoFrame)
        self._asset_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._asset_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._asset_list.setWordWrap(True)
        self._asset_list.setUniformItemSizes(False)
        self._asset_list.setMouseTracking(True)
        self._asset_list.itemSelectionChanged.connect(self._update_copy_button)
        self._asset_list.itemDoubleClicked.connect(self._on_asset_activated)
        result_layout.addWidget(self._asset_list, 1)
        layout.addWidget(self._result_widget, 1)

        self._state_detail = QLabel(root)
        self._state_detail.setObjectName("settingsHint")
        self._state_detail.setWordWrap(True)
        layout.addWidget(self._state_detail)

        layout.addSpacing(12)
        self._copy_status_label = QLabel(root)
        self._copy_status_label.setObjectName("settingsHint")
        self._copy_status_label.setWordWrap(True)
        layout.addWidget(self._copy_status_label)
        layout.addSpacing(12)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._hint_label = QLabel(root)
        self._hint_label.setObjectName("settingsHint")
        self._hint_label.setWordWrap(True)
        footer.addWidget(self._hint_label, 1)
        self._copy_button = QPushButton(root)
        self._copy_button.setObjectName("secondaryButton")
        self._copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_button.clicked.connect(self._copy_selected_sha)
        footer.addWidget(self._copy_button)
        self._retry_button = QPushButton(root)
        self._retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retry_button.clicked.connect(self.start_check)
        footer.addWidget(self._retry_button)
        self._open_button = QPushButton(root)
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_release)
        footer.addWidget(self._open_button)
        layout.addLayout(footer)

    # ------------------------------------------------------------------ lifecycle / state
    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)
        if not self._started:
            self.start_check()

    def _detach(self) -> None:
        self._closed = True
        self._scope.close(cancel=True)
        if self._context is not None and self._language_connected:
            self._language_connected = False
            try:
                self._context.translator.language_changed.disconnect(self._on_language_changed)
            except RuntimeError, TypeError:
                pass

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self._refresh_row_heights()

    def _on_language_changed(self, _language: str | None = None) -> None:
        if not self._closed:
            self._retranslate()
            self._render_state()

    def start_check(self) -> None:
        """Perform one explicit GitHub Releases request through the task scope."""
        if self._checking or self._scope.closed:
            return
        self._started = True
        self._checking = True
        self._release = None
        self._error_code = ""
        self._error_detail = ""
        self._last_copied = ""
        self._render_state()
        checker = self._checker
        if checker is None:
            self._checking = False
            self._error_code = "unavailable"
            self._render_state()
            return

        def runner(_ctx: JobContext) -> tuple[str, object, str, str]:
            require_background_thread("update_check")
            try:
                release = checker.check()
            except UpdateCheckError as exc:
                info = to_app_error(exc).info
                return "error", None, info.code, info.detail or ""
            except Exception as exc:  # keep worker failures localizable
                info = to_app_error(exc).info
                logger.warning(
                    "Update check worker failed (%s): %s",
                    info.code,
                    info.detail or type(exc).__name__,
                )
                return "error", None, "unexpected", info.detail or type(exc).__name__
            return "ok", release, "", ""

        if not self._scope.submit(
            JobSpec("update.check", "update_check", runner, group="metadata")
        ):
            self._checking = False
            self._render_state()

    def _on_scope_succeeded(self, _key: str, result: object) -> None:
        if self._closed or self._scope.closed or not isinstance(result, tuple) or len(result) != 4:
            return
        status, release, code, detail = result
        if status == "ok":
            self._on_check_succeeded(release)
        else:
            self._on_check_failed(str(code), str(detail))

    def _on_check_succeeded(self, release: object) -> None:
        self._checking = False
        if self._closed or not isinstance(release, ReleaseInfo):
            return
        self._release = release
        self._error_code = ""
        self._error_detail = ""
        self._last_copied = ""
        self._render_state()

    def _on_check_failed(self, code: str, detail: str) -> None:
        self._checking = False
        if self._closed:
            return
        self._release = None
        self._error_code = code or "unexpected"
        self._error_detail = sanitize_error_detail(detail)
        self._last_copied = ""
        self._render_state()

    # ------------------------------------------------------------------ rendering
    def _retranslate(self) -> None:
        t = self._t
        self.setWindowTitle(t("update.title"))
        self._header.eyebrow_label.setText(t("update.badge"))
        self._header.title_label.setText(t("update.title"))
        if self._header.description_label is not None:
            self._header.description_label.setText(t("update.intro"))
        self._close_header_button.setText(t("update.close"))
        self._notes_heading.setText(t("update.section.notes"))
        self._assets_heading.setText(t("update.section.assets"))
        self._asset_list.setAccessibleName(t("update.accessible.assets"))
        self._copy_button.setText(t("update.actions.copy_sha"))
        self._retry_button.setText(t("update.actions.recheck"))
        self._open_button.setText(t("update.actions.open_release"))
        self._hint_label.setText(t("update.hint"))
        self._copy_status_label.setText("")

    def _error_text(self) -> str:
        code = self._error_code
        detail = self._error_detail
        params: dict[str, object] = {}
        if code == "network":
            key = "update.error.network"
        elif code == "timeout":
            key = "update.error.timeout"
        elif code == "http":
            key = "update.error.http"
            params["status"] = detail or "?"
        elif code == "invalid_response":
            key = "update.error.invalid_response"
            params["detail"] = detail or "?"
        elif code == "unsupported_version":
            key = "update.error.unsupported_version"
            params["detail"] = detail or "?"
        elif code == "unavailable":
            key = "update.error.unavailable"
        else:
            key = "update.error.unexpected"
            params["detail"] = detail or "?"
        info = ErrorInfo(
            code=code or "unexpected",
            message_key=key,
            message_params=params,
            detail=detail,
        )
        return ErrorPresenter(self._t).describe(info, message_key=key).message

    def _render_state(self) -> None:
        t = self._t
        current = getattr(self._checker, "current_version", "") or __version__
        release = self._release
        self._copy_status_label.setText(self._last_copied)
        if self._checking:
            self._status_label.setText(t("update.status.checking"))
            self._detail_label.setText(t("update.loading.detail"))
            self._meta_label.setText(t("update.meta.loading", current=current or "—"))
            self._result_widget.hide()
            self._state_detail.hide()
        elif release is not None:
            if release.update_available:
                self._status_label.setText(
                    t(
                        "update.status.available",
                        version=release.version,
                        current=release.current_version,
                    )
                )
            else:
                self._status_label.setText(t("update.status.latest", version=release.version))
            self._detail_label.setText("")
            self._meta_label.setText(
                t(
                    "update.meta.result",
                    current=release.current_version,
                    latest=release.version,
                    time=format_local_time(release.checked_at),
                )
            )
            self._release_label.setText(
                t(
                    "update.release.line",
                    title=release.title,
                    date=format_local_time(release.published_at),
                )
            )
            self._notes_edit.setPlainText(release.notes or t("update.notes.empty"))
            self._populate_assets(release.assets)
            self._result_widget.show()
            self._state_detail.hide()
        else:
            self._status_label.setText(t("update.status.error"))
            self._detail_label.setText(self._error_text())
            self._meta_label.setText(t("update.meta.error", current=current or "—"))
            self._result_widget.hide()
            self._state_detail.show()
            self._state_detail.setText(t("update.no_background_note"))
        self._retry_button.setText(
            t("update.actions.recheck") if release is not None else t("update.actions.retry")
        )
        self._retry_button.setEnabled(not self._checking)
        self._open_button.setEnabled(release is not None and not self._checking)
        self._set_action_role(self._open_button, primary=release is not None)
        self._set_action_role(self._retry_button, primary=release is None)
        self._update_copy_button()

    def _set_action_role(self, button: QPushButton, *, primary: bool) -> None:
        name = "primaryButton" if primary else "secondaryButton"
        if button.objectName() != name:
            button.setObjectName(name)
            button.update()

    def _populate_assets(self, assets: tuple[ReleaseAsset, ...]) -> None:
        t = self._t
        previous_name = ""
        current = self._asset_list.currentItem()
        if current is not None:
            data = current.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, ReleaseAsset):
                previous_name = data.name
        self._asset_list.blockSignals(True)
        self._asset_list.clear()
        if not assets:
            item = QListWidgetItem(t("update.assets.empty"))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self._asset_list.addItem(item)
            self._asset_list.blockSignals(False)
            self._refresh_row_heights()
            self._update_copy_button()
            return
        selected_row = 0
        for index, asset in enumerate(sorted(assets, key=lambda entry: entry.name.casefold())):
            size = format_size(asset.size_bytes) if asset.size_bytes > 0 else "—"
            sha = asset.sha256 or t("update.sha.missing")
            text = f"{asset.name}  │  {size}\n{t('update.sha.label')}  {sha}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, asset)
            item.setToolTip(t("update.asset.tooltip", url=asset.download_url))
            self._asset_list.addItem(item)
            if asset.name == previous_name:
                selected_row = index
        self._asset_list.setCurrentRow(selected_row)
        self._asset_list.blockSignals(False)
        self._refresh_row_heights()
        self._update_copy_button()

    def _refresh_row_heights(self) -> None:
        if not hasattr(self, "_asset_list"):
            return
        metrics = self._asset_list.fontMetrics()
        width = max(180, self._asset_list.viewport().width() - 32)
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        for index in range(self._asset_list.count()):
            item = self._asset_list.item(index)
            if item is None:
                continue
            height = 0
            for paragraph in item.text().split("\n") or [""]:
                bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, paragraph)
                height += max(metrics.lineSpacing(), bounds.height())
            item.setSizeHint(QSize(0, height + 20))

    # ------------------------------------------------------------------ actions
    def _selected_asset(self) -> ReleaseAsset | None:
        item = self._asset_list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, ReleaseAsset) else None

    def _update_copy_button(self) -> None:
        asset = self._selected_asset()
        self._copy_button.setEnabled(
            asset is not None and asset.sha256 is not None and not self._checking
        )

    def _copy_selected_sha(self) -> None:
        t = self._t
        asset = self._selected_asset()
        if asset is None or asset.sha256 is None:
            self._last_copied = t("update.copy.none")
        else:
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(asset.sha256)
            self._last_copied = t("update.copy.done", name=asset.name)
        self._copy_status_label.setText(self._last_copied)

    def _open_release(self) -> None:
        if self._release is None or not self._release.html_url.startswith("https://"):
            return
        QDesktopServices.openUrl(QUrl(self._release.html_url))

    def _on_asset_activated(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, ReleaseAsset) and data.download_url.startswith("https://"):
            QDesktopServices.openUrl(QUrl(data.download_url))
