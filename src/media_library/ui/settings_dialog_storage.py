"""Behavioural mixin extracted from SettingsDialog (settings_dialog.py)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from ..diagnostics import build_diagnostic_bundle, write_diagnostic_bundle
from ..errors import ErrorInfo, sanitize_error_detail
from ..tasks.boundary import TaskScope, require_background_thread
from ..tasks.jobs import JobManager, JobSpec
from .dialog_utils import exec_and_release
from .features.common.error_presenter import ErrorPresenter, ErrorScope
from .guide_dialog import GuideDialog
from .update_check_dialog import UpdateCheckDialog


class SettingsStorageMixin(QDialog):
    """Methods of SettingsDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _closed: Any
        _context: Any
        _refresh_cache_label: Any
        _retranslate: Any
        _storage_scope: Any
        _storage_pending: Any
        _storage_busy: Any
        _storage_status_label: Any
        _sync_controls: Any
        _t: Any
        metadataImported: Any

    # ------------------------------------------------------------------ task boundary
    def _ensure_storage_scope(self) -> TaskScope:
        scope = getattr(self, "_storage_scope", None)
        if scope is None or scope.closed:
            manager = JobManager(self)
            scope = TaskScope(manager, self)
            scope.succeeded.connect(self._on_storage_task_succeeded)
            scope.failed_info.connect(self._on_storage_task_failed_info)
            scope.cancelled.connect(self._on_storage_task_cancelled)
            self._storage_scope = scope
            self._storage_pending = {}
            self._storage_busy = False
        return scope

    def _storage_action_buttons(self) -> tuple[Any, ...]:
        names = (
            "_backup_button",
            "_full_backup_button",
            "_restore_button",
            "_full_restore_button",
            "_export_button",
            "_export_portable_button",
            "_import_metadata_button",
            "_diagnostics_button",
        )
        return tuple(button for name in names if (button := getattr(self, name, None)) is not None)

    def _restore_lock_active(self) -> bool:
        if getattr(self, "_restore_maintenance_active", False):
            return True
        host = getattr(self, "_host", None)
        active = getattr(host, "restore_maintenance_active", False)
        if callable(active):
            active = active()
        return bool(active)

    def _sync_restore_interaction_lock(self) -> None:
        """Disable every settings control while a restore owns the data folder."""
        locked = self._restore_lock_active()
        for button in getattr(self, "_nav_buttons", {}).values():
            button.setEnabled(not locked)
        for frame in getattr(self, "_section_frames", {}).values():
            frame.setEnabled(not locked)

    def _set_storage_busy(self, busy: bool) -> None:
        self._storage_busy = busy
        for button in self._storage_action_buttons():
            button.setEnabled(not busy)
        close_button = getattr(self, "_close_button", None)
        if close_button is not None:
            close_button.setEnabled(not busy)
        self._sync_restore_interaction_lock()

    def _begin_restore_maintenance(self, operation: str) -> tuple[bool, bool]:
        host = getattr(self, "_host", None)
        host_active = getattr(host, "restore_maintenance_active", False)
        if callable(host_active):
            host_active = host_active()
        if host_active:
            return False, False
        if operation not in ("restore_database", "restore_full_backup"):
            return True, False
        if getattr(self, "_restore_maintenance_active", False):
            return False, False
        enter = getattr(host, "enter_restore_maintenance", None)
        if callable(enter) and not enter():
            return False, False
        self._restore_maintenance_active = True
        self._sync_restore_interaction_lock()
        return True, True

    def _leave_restore_maintenance(self) -> None:
        if not getattr(self, "_restore_maintenance_active", False):
            return
        self._restore_maintenance_active = False
        host = getattr(self, "_host", None)
        leave = getattr(host, "leave_restore_maintenance", None)
        if callable(leave):
            leave()
        self._sync_restore_interaction_lock()

    def _request_app_restart(self) -> None:
        """Close the restored session so stale UI state cannot write again."""
        host = getattr(self, "_host", None)

        def close_app() -> None:
            try:
                self.close()
            except RuntimeError:
                pass
            if host is not None:
                try:
                    close_restore = getattr(host, "close_after_restore", None)
                    if callable(close_restore):
                        close_restore()
                    else:
                        host.close()
                except RuntimeError:
                    pass

        QTimer.singleShot(0, close_app)

    def _on_restore_dialog_finished(self, _result: int = 0) -> None:
        """If a restore rollback failed, closing the dialog must close the app."""
        if not getattr(self, "_restore_rollback_failed", False):
            return
        self._restore_rollback_failed = False
        host = getattr(self, "_host", None)
        if host is None:
            return
        close_restore = getattr(host, "close_after_restore", None)
        try:
            if callable(close_restore):
                close_restore()
            else:
                host.close()
        except RuntimeError:
            pass

    def _submit_storage_task(
        self,
        *,
        key: str,
        operation: str,
        worker: Any,
        on_success: Any,
        error_key: str,
    ) -> bool:
        scope = self._ensure_storage_scope()
        if self._storage_busy or scope.active_keys():
            return False
        maintenance_ok, maintenance_started = self._begin_restore_maintenance(operation)
        if not maintenance_ok:
            self._set_storage_status(
                self._t(
                    error_key,
                    detail="background tasks are still running or a restore already completed; "
                    "wait or restart before retrying",
                )
            )
            return False

        def runner(_context: Any) -> Any:
            require_background_thread(operation)
            return worker()

        self._storage_pending[key] = (on_success, error_key, operation)
        self._set_storage_busy(True)
        if not scope.submit(JobSpec(key, "settings_storage", runner)):
            self._storage_pending.pop(key, None)
            self._set_storage_busy(False)
            if maintenance_started:
                self._leave_restore_maintenance()
            return False
        return True

    def _on_storage_task_succeeded(self, key: str, result: Any) -> None:
        pending = getattr(self, "_storage_pending", {}).pop(key, None)
        self._set_storage_busy(False)
        if pending is None:
            return
        handler, _error_key, _operation = pending
        handler(result)

    def _on_storage_task_failed(self, key: str, error: str) -> None:
        info = ErrorInfo(
            code="unexpected",
            message_key="error.app.unexpected",
            detail=sanitize_error_detail(error),
        )
        self._on_storage_task_failed_info(key, info)

    def _on_storage_task_failed_info(self, key: str, info: object) -> None:
        pending = getattr(self, "_storage_pending", {}).pop(key, None)
        self._set_storage_busy(False)
        if pending is None:
            return
        _handler, error_key, operation = pending
        if not isinstance(info, ErrorInfo):
            info = ErrorInfo(
                code="unexpected",
                message_key="error.app.unexpected",
                detail=sanitize_error_detail(info),
            )
        is_restore = operation in ("restore_database", "restore_full_backup")
        rollback_failed = is_restore and info.code == "restore_rollback_failed"
        if is_restore and not rollback_failed:
            self._leave_restore_maintenance()
        if rollback_failed:
            self._restore_rollback_failed = True
        logger.error(
            "Settings storage task %s failed (%s): %s",
            operation,
            info.code,
            info.detail or "?",
        )
        self._set_storage_status(
            ErrorPresenter(self._t)
            .present(
                info,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key=error_key,
            )
            .message
        )

    def _on_storage_task_cancelled(self, key: str, _reason: str) -> None:
        pending = getattr(self, "_storage_pending", {}).pop(key, None)
        if pending is not None and pending[2] in ("restore_database", "restore_full_backup"):
            self._leave_restore_maintenance()
        self._set_storage_busy(False)

    def _shutdown_storage_tasks(self, _result: int = 0) -> None:
        scope = getattr(self, "_storage_scope", None)
        if scope is not None and not scope.closed:
            scope.close(cancel=True)
        if hasattr(self, "_storage_pending"):
            self._storage_pending.clear()

    # ------------------------------------------------------------------ async button slots
    def _on_backup_clicked_async(self) -> None:
        service = self._context.backup_service
        self._submit_storage_task(
            key="settings.storage.backup",
            operation="backup_database",
            worker=service.backup_database,
            on_success=lambda path: self._set_storage_status(
                self._t("settings.storage.backup_done", path=str(path))
            ),
            error_key="settings.storage.backup_failed",
        )

    def _on_full_backup_clicked_async(self) -> None:
        service = self._context.backup_service
        self._submit_storage_task(
            key="settings.storage.full_backup",
            operation="backup_full",
            worker=service.backup_full,
            on_success=lambda path: self._set_storage_status(
                self._t("settings.storage.full_backup_done", path=str(path))
            ),
            error_key="settings.storage.full_backup_failed",
        )

    def _on_restore_clicked_async(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.restore_dialog_title"),
            str(self._context.backup_service.backups_dir),
            self._t("settings.storage.db_filter"),
        )
        if not selected:
            return
        path = Path(selected)
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.restore_confirm_title"),
            self._t("settings.storage.restore_confirm", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        service = self._context.backup_service

        def done(result: Any) -> None:
            self._set_storage_status(
                self._t("settings.storage.restore_done", path=str(result.restored_from))
            )
            self._refresh_cache_label()
            QMessageBox.information(
                self,
                self._t("settings.storage.restore_title"),
                self._t("settings.storage.restore_restart", safety=str(result.safety_backup)),
            )
            self._request_app_restart()

        self._submit_storage_task(
            key="settings.storage.restore",
            operation="restore_database",
            worker=lambda: service.restore_database(path),
            on_success=done,
            error_key="settings.storage.restore_failed",
        )

    def _on_full_restore_clicked_async(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.full_restore_dialog_title"),
            str(self._context.backup_service.backups_dir),
            self._t("settings.storage.full_backup_filter"),
        )
        if not selected:
            return
        path = Path(selected)
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.full_restore_confirm_title"),
            self._t("settings.storage.full_restore_confirm", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        service = self._context.backup_service

        def done(result: Any) -> None:
            volumes = getattr(self._context, "playback_volumes", None)
            if volumes is not None and hasattr(volumes, "reload"):
                volumes.reload()
            self._set_storage_status(
                self._t("settings.storage.full_restore_done", path=str(result.restored_from))
            )
            self._refresh_cache_label()
            QMessageBox.information(
                self,
                self._t("settings.storage.full_restore_confirm_title"),
                self._t("settings.storage.full_restore_restart", safety=str(result.safety_backup)),
            )
            self._request_app_restart()

        self._submit_storage_task(
            key="settings.storage.full_restore",
            operation="restore_full_backup",
            worker=lambda: service.restore_full_backup(path),
            on_success=done,
            error_key="settings.storage.full_restore_failed",
        )

    def _on_export_clicked_async(self) -> None:
        service = self._context.backup_service
        self._submit_storage_task(
            key="settings.storage.export",
            operation="export_metadata",
            worker=service.export_metadata,
            on_success=lambda path: self._set_storage_status(
                self._t("settings.storage.export_done", path=str(path))
            ),
            error_key="settings.storage.export_failed",
        )

    def _on_export_portable_clicked_async(self) -> None:
        service = self._context.backup_service
        self._submit_storage_task(
            key="settings.storage.export_portable",
            operation="export_portable_metadata",
            worker=lambda: service.export_portable_metadata(archive=True),
            on_success=lambda result: self._set_storage_status(
                self._t(
                    "settings.storage.export_portable_done",
                    path=str(result.package),
                    items=result.sidecars,
                    skipped=result.skipped,
                )
            ),
            error_key="settings.storage.export_portable_failed",
        )

    def _on_import_metadata_clicked_async(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.import_metadata_dialog_title"),
            str(self._context.backup_service.exports_dir),
            self._t("settings.storage.import_metadata_filter"),
        )
        if not selected:
            return
        path = Path(selected)
        service = self._context.backup_service

        def preview_done(preview: Any) -> None:
            if preview.conflicts:
                lines = [
                    self._t(
                        "settings.storage.import_metadata_conflict_line",
                        name=conflict.item_name,
                        field=conflict.field,
                        current=conflict.current_value,
                        incoming=conflict.incoming_value,
                    )
                    for conflict in preview.conflicts[:8]
                ]
                if len(preview.conflicts) > 8:
                    lines.append("…")
                conflicts_text = "\n".join(lines)
            else:
                conflicts_text = self._t("settings.storage.import_metadata_no_conflicts")
            answer = QMessageBox.question(
                self,
                self._t("settings.storage.import_metadata_preview_title"),
                self._t(
                    "settings.storage.import_metadata_preview",
                    matched=preview.matched_items,
                    unmatched=preview.unmatched_items,
                    new=preview.new_fields,
                    updated=preview.updated_fields,
                    unchanged=preview.unchanged_fields,
                    conflicts=len(preview.conflicts),
                    conflicts_text=conflicts_text,
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

            def import_done(result: Any) -> None:
                self._set_storage_status(
                    self._t(
                        "settings.storage.import_metadata_done",
                        applied=result.applied_fields,
                        conflicts=result.skipped_conflicts,
                    )
                )
                self.metadataImported.emit(result)

            self._submit_storage_task(
                key="settings.storage.import_metadata.apply",
                operation="import_metadata",
                worker=lambda: service.import_metadata(path),
                on_success=import_done,
                error_key="settings.storage.import_metadata_failed",
            )

        self._submit_storage_task(
            key="settings.storage.import_metadata.preview",
            operation="import_metadata_preview",
            worker=lambda: service.preview_metadata_import(path),
            on_success=preview_done,
            error_key="settings.storage.import_metadata_failed",
        )

    def _on_export_diagnostics_clicked_async(self) -> None:
        context = self._context

        def write_done(path: Any) -> None:
            self._set_storage_status(self._t("settings.storage.diagnostics_done", path=str(path)))

        def bundle_done(bundle: Any) -> None:
            entries = "\n".join(
                f"• {entry.name} ({len(entry.data)} B) — {self._t(entry.description_key)}"
                for entry in bundle.files
            )
            answer = QMessageBox.question(
                self,
                self._t("settings.storage.diagnostics_preview_title"),
                self._t(
                    "settings.storage.diagnostics_preview",
                    version=bundle.version,
                    files=entries,
                    size=bundle.total_bytes,
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._submit_storage_task(
                key="settings.storage.diagnostics.write",
                operation="export_diagnostics",
                worker=lambda: write_diagnostic_bundle(bundle, context.backup_service.exports_dir),
                on_success=write_done,
                error_key="settings.storage.diagnostics_failed",
            )

        self._submit_storage_task(
            key="settings.storage.diagnostics.build",
            operation="export_diagnostics",
            worker=lambda: build_diagnostic_bundle(context),
            on_success=bundle_done,
            error_key="settings.storage.diagnostics_failed",
        )

    def _set_storage_status(self, text: str) -> None:
        self._storage_status_label.setText(text)
        self._storage_status_label.show()

    def _on_backup_clicked(self) -> None:
        try:
            path = self._context.backup_service.backup_database()
        except Exception as exc:
            logger.exception("Could not create database backup")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.backup_failed",
            )
            return
        self._set_storage_status(self._t("settings.storage.backup_done", path=str(path)))

    def _on_full_backup_clicked(self) -> None:
        try:
            path = self._context.backup_service.backup_full()
        except Exception as exc:
            logger.exception("Could not create full backup package")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.full_backup_failed",
            )
            return
        self._set_storage_status(self._t("settings.storage.full_backup_done", path=str(path)))

    def _on_full_restore_clicked(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.full_restore_dialog_title"),
            str(self._context.backup_service.backups_dir),
            self._t("settings.storage.full_backup_filter"),
        )
        if selected:
            self._restore_full_from_path(Path(selected))

    def _restore_full_from_path(self, path: Path) -> bool:
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.full_restore_confirm_title"),
            self._t("settings.storage.full_restore_confirm", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        maintenance_ok, maintenance_started = self._begin_restore_maintenance("restore_full_backup")
        if not maintenance_ok:
            self._set_storage_status(
                self._t(
                    "settings.storage.full_restore_failed",
                    detail="background tasks are still running or a restore already completed; "
                    "wait or restart before retrying",
                )
            )
            return False
        try:
            result = self._context.backup_service.restore_full_backup(path)
        except Exception as exc:
            rollback_failed = getattr(exc, "code", "") == "restore_rollback_failed"
            if maintenance_started and not rollback_failed:
                self._leave_restore_maintenance()
            if rollback_failed:
                self._restore_rollback_failed = True
            logger.exception("Could not restore full backup package")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.full_restore_failed",
            )
            return False
        volumes = getattr(self._context, "playback_volumes", None)
        if volumes is not None and hasattr(volumes, "reload"):
            volumes.reload()
        self._set_storage_status(
            self._t("settings.storage.full_restore_done", path=str(result.restored_from))
        )
        self._refresh_cache_label()
        QMessageBox.information(
            self,
            self._t("settings.storage.full_restore_confirm_title"),
            self._t("settings.storage.full_restore_restart", safety=str(result.safety_backup)),
        )
        self._request_app_restart()
        return True

    def _on_import_metadata_clicked(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.import_metadata_dialog_title"),
            str(self._context.backup_service.exports_dir),
            self._t("settings.storage.import_metadata_filter"),
        )
        if selected:
            self._import_metadata_from_path(Path(selected))

    def _import_metadata_from_path(self, path: Path) -> bool:
        try:
            preview = self._context.backup_service.preview_metadata_import(path)
        except Exception as exc:
            logger.exception("Could not preview metadata JSON import")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.import_metadata_failed",
            )
            return False
        if preview.conflicts:
            lines = [
                self._t(
                    "settings.storage.import_metadata_conflict_line",
                    name=conflict.item_name,
                    field=conflict.field,
                    current=conflict.current_value,
                    incoming=conflict.incoming_value,
                )
                for conflict in preview.conflicts[:8]
            ]
            if len(preview.conflicts) > 8:
                lines.append("…")
            conflicts_text = "\n".join(lines)
        else:
            conflicts_text = self._t("settings.storage.import_metadata_no_conflicts")
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.import_metadata_preview_title"),
            self._t(
                "settings.storage.import_metadata_preview",
                matched=preview.matched_items,
                unmatched=preview.unmatched_items,
                new=preview.new_fields,
                updated=preview.updated_fields,
                unchanged=preview.unchanged_fields,
                conflicts=len(preview.conflicts),
                conflicts_text=conflicts_text,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            result = self._context.backup_service.import_metadata(path)
        except Exception as exc:
            logger.exception("Could not import metadata JSON")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.import_metadata_failed",
            )
            return False
        self._set_storage_status(
            self._t(
                "settings.storage.import_metadata_done",
                applied=result.applied_fields,
                conflicts=result.skipped_conflicts,
            )
        )
        return True

    def _on_export_clicked(self) -> None:
        try:
            path = self._context.backup_service.export_metadata()
        except Exception as exc:
            logger.exception("Could not export metadata JSON")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.export_failed",
            )
            return
        self._set_storage_status(self._t("settings.storage.export_done", path=str(path)))

    def _on_export_portable_clicked(self) -> None:
        try:
            result = self._context.backup_service.export_portable_metadata(archive=True)
        except Exception as exc:
            logger.exception("Could not export portable metadata package")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.export_portable_failed",
            )
            return
        self._set_storage_status(
            self._t(
                "settings.storage.export_portable_done",
                path=str(result.package),
                items=result.sidecars,
                skipped=result.skipped,
            )
        )

    def _on_export_diagnostics_clicked(self) -> None:
        try:
            bundle = build_diagnostic_bundle(self._context)
        except Exception as exc:
            logger.exception("Could not collect diagnostics")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.diagnostics_failed",
            )
            return
        entries = "\n".join(
            f"• {entry.name} ({len(entry.data)} B) — {self._t(entry.description_key)}"
            for entry in bundle.files
        )
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.diagnostics_preview_title"),
            self._t(
                "settings.storage.diagnostics_preview",
                version=bundle.version,
                files=entries,
                size=bundle.total_bytes,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            path = write_diagnostic_bundle(bundle, self._context.backup_service.exports_dir)
        except Exception as exc:
            logger.exception("Could not write the diagnostic bundle")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.diagnostics_failed",
            )
            return
        self._set_storage_status(self._t("settings.storage.diagnostics_done", path=str(path)))

    def _on_restore_clicked(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._t("settings.storage.restore_dialog_title"),
            str(self._context.backup_service.backups_dir),
            self._t("settings.storage.db_filter"),
        )
        if selected:
            self._restore_from_path(Path(selected))

    def _restore_from_path(self, path: Path) -> bool:
        answer = QMessageBox.question(
            self,
            self._t("settings.storage.restore_confirm_title"),
            self._t("settings.storage.restore_confirm", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        maintenance_ok, maintenance_started = self._begin_restore_maintenance("restore_database")
        if not maintenance_ok:
            self._set_storage_status(
                self._t(
                    "settings.storage.restore_failed",
                    detail="background tasks are still running or a restore already completed; "
                    "wait or restart before retrying",
                )
            )
            return False
        try:
            result = self._context.backup_service.restore_database(path)
        except Exception as exc:
            rollback_failed = getattr(exc, "code", "") == "restore_rollback_failed"
            if maintenance_started and not rollback_failed:
                self._leave_restore_maintenance()
            if rollback_failed:
                self._restore_rollback_failed = True
            logger.exception("Could not restore database backup")
            ErrorPresenter(self._t).present(
                exc,
                scope=ErrorScope.STATUS,
                target=self._set_storage_status,
                message_key="settings.storage.restore_failed",
            )
            return False
        self._set_storage_status(
            self._t("settings.storage.restore_done", path=str(result.restored_from))
        )
        self._refresh_cache_label()
        QMessageBox.information(
            self,
            self._t("settings.storage.restore_title"),
            self._t("settings.storage.restore_restart", safety=str(result.safety_backup)),
        )
        self._request_app_restart()
        return True

    def _open_guide(self) -> None:
        dialog = GuideDialog(self._context, self)
        exec_and_release(dialog)

    def _open_update_check(self) -> None:
        dialog = UpdateCheckDialog(self._context, self)
        exec_and_release(dialog)

    def _on_external_language(self, _language: str | None = None) -> None:
        if self._closed:
            return
        self._retranslate()
        self._sync_controls()


logger = logging.getLogger(__name__)
