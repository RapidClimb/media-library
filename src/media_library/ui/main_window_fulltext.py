"""Full-text index job handlers, settings host API and dialog launch."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from ..errors import sanitize_error_detail
from ..tasks.jobs import JobEvent, JobSpec
from ..text_index import TextHit, TextIndexReport
from .dialog_utils import exec_and_release
from .fulltext_hit_dialog import FullTextHitDialog
from .fulltext_index_dialog import FullTextIndexDialog
from .fulltext_search_dialog import FullTextSearchDialog
from .main_window_base import MainWindowMixinBase
from .reader_dialog import ReaderDialog

logger = logging.getLogger(__name__)

TEXT_INDEX_JOB_KEY = "text:index"


class FullTextMixin(MainWindowMixinBase):
    """Owns the background full-text refresh lifecycle and its window affordances."""

    def _emit_text_index_changed(self) -> None:
        signal = getattr(self, "text_index_changed", None)
        if signal is not None:
            signal.emit()

    # ------------------------------------------------------------------ background job
    def _maybe_start_auto_text_index(self) -> None:
        if not self._settings.fulltext_search_enabled:
            self._text_index_pending_after_scan = False
            self._text_index_pending_force = False
            return
        if self._scanning:
            self._text_index_pending_after_scan = True
            return
        force = bool(self._text_index_pending_force)
        self._text_index_pending_after_scan = False
        self._text_index_pending_force = False
        self._start_text_index_job(force=force)

    def _start_text_index_job(self, *, force: bool = False) -> bool:
        if not self._settings.fulltext_search_enabled:
            return False
        if self._scanning:
            self._text_index_pending_after_scan = True
            self._text_index_pending_force = self._text_index_pending_force or force
            return False
        if self._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY):
            return False
        self._text_index_error = None
        self._text_index_cancelled = False
        self._text_index_report = None
        self._text_index_progress = None
        self._text_index_progress_message = ""
        index_service = self._context.text_index

        def runner(context: Any) -> object:
            return index_service.refresh(
                force=force,
                progress=context.report_progress,
                cancel=context.is_cancelled,
            )

        started = self._task_center.start_job(
            JobSpec(TEXT_INDEX_JOB_KEY, "text_index", runner, group="heavy_disk", priority=50)
        )
        if started:
            self._update_text_index_ui()
            self._emit_text_index_changed()
        return started

    def _on_text_index_job_event(self, event: object) -> None:
        if not isinstance(event, JobEvent) or event.key != TEXT_INDEX_JOB_KEY:
            return
        reload_results = False
        if event.event == "started":
            self._text_index_running = True
            self._text_index_progress = (0, 0)
            self._text_index_progress_message = ""
            self._text_index_error = None
            self._text_index_cancelled = False
            self._text_index_report = None
        elif event.event == "progress":
            self._text_index_running = True
            self._text_index_progress = (int(event.done), int(event.total))
            self._text_index_progress_message = str(event.message or "")
        elif event.event == "finished":
            self._text_index_running = False
            self._text_index_progress = None
            self._text_index_progress_message = ""
            self._text_index_error = None
            self._text_index_cancelled = False
            self._text_index_report = (
                event.result if isinstance(event.result, TextIndexReport) else None
            )
            reload_results = True
        elif event.event == "cancelled":
            self._text_index_running = False
            self._text_index_progress = None
            self._text_index_progress_message = ""
            self._text_index_error = None
            self._text_index_cancelled = True
            reload_results = True
        elif event.event == "failed":
            self._text_index_running = False
            self._text_index_progress = None
            self._text_index_progress_message = ""
            self._text_index_error = (
                sanitize_error_detail(str(event.error)) if event.error else "full-text index failed"
            )
            self._text_index_cancelled = False
            logger.warning("Full-text index job failed: %s", self._text_index_error)
        self._update_text_index_ui()
        if (
            reload_results
            and self._settings.fulltext_search_enabled
            and self._search_input.text().strip()
        ):
            self._reload_items(preserve_selection=True)
        self._emit_text_index_changed()

    def _update_text_index_ui(self) -> None:
        if hasattr(self, "_text_index_strip"):
            t = self._t
            active = self._settings.fulltext_search_enabled and (
                self._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY)
            )
            if active:
                done, total = self._text_index_progress or (0, 0)
                if total > 0:
                    text = t("fulltext.progress", done=done, total=total)
                else:
                    text = t("fulltext.preparing")
                self._text_index_strip_label.setText(text)
                self._text_index_strip_label.setToolTip(self._text_index_progress_message or text)
                self._text_index_cancel_button.setText(t("fulltext.cancel_index"))
                self._text_index_cancel_button.setAccessibleName(t("fulltext.cancel_index"))
                self._text_index_strip.show()
            else:
                self._text_index_strip.hide()
        self._update_scan_status_label()

    def _text_index_status_part(self) -> str:
        if not self._settings.fulltext_search_enabled:
            return ""
        t = self._t
        if self._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY):
            done, total = self._text_index_progress or (0, 0)
            if total > 0:
                return t("library.scan.text_progress", done=done, total=total)
            return t("library.scan.text_preparing")
        if self._text_index_error is not None:
            return t("library.scan.text_failed")
        return ""

    # ------------------------------------------------------------------ window host API
    def _update_search_placeholder(self) -> None:
        if not hasattr(self, "_search_input"):
            return
        key = (
            "library.search.placeholder_fulltext"
            if self._settings.fulltext_search_enabled
            else "library.search.placeholder"
        )
        self._search_input.setPlaceholderText(self._t(key))

    def set_fulltext_search_enabled(self, enabled: bool) -> bool:
        """Persist the switch, cancel/start indexing and refresh visible results."""
        if not self._settings_ctl.set_fulltext_search_enabled(enabled):
            self._show_settings_error()
            return False
        if enabled:
            if self._scanning:
                self._text_index_pending_after_scan = True
            else:
                self._start_text_index_job()
        else:
            self._text_index_pending_after_scan = False
            self._text_index_pending_force = False
            if self._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY):
                self._task_center.cancel_job(TEXT_INDEX_JOB_KEY)
        self._update_search_placeholder()
        self._reload_items(preserve_selection=True)
        self._update_text_index_ui()
        self._emit_text_index_changed()
        return True

    def start_text_index(self, *, force: bool = False) -> bool:
        """Start or queue an incremental/full rebuild; return whether it started."""
        if not self._settings.fulltext_search_enabled:
            return False
        if self._scanning:
            self._text_index_pending_after_scan = True
            self._text_index_pending_force = self._text_index_pending_force or force
            self._emit_text_index_changed()
            return False
        started = self._start_text_index_job(force=force)
        self._update_text_index_ui()
        self._emit_text_index_changed()
        return started

    def cancel_text_index(self) -> bool:
        """Request cooperative cancellation of the running/queued index job."""
        cancelled = self._task_center.cancel_job(TEXT_INDEX_JOB_KEY)
        if cancelled:
            self._update_text_index_ui()
            self._emit_text_index_changed()
        return cancelled

    def clear_text_index(self) -> bool:
        """Drop the rebuildable cache; refuse while a job is active."""
        if self._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY):
            return False
        try:
            self._context.text_index.clear()
        except Exception:
            logger.exception("Could not clear the full-text index cache")
            self._text_index_error = "clear failed"
            self._update_text_index_ui()
            self._emit_text_index_changed()
            return False
        self._text_index_error = None
        self._text_index_cancelled = False
        self._text_index_report = None
        self._text_index_progress = None
        self._text_index_progress_message = ""
        if self._search_input.text().strip():
            self._reload_items(preserve_selection=True)
        self._update_text_index_ui()
        self._emit_text_index_changed()
        return True

    def text_index_active(self) -> bool:
        return bool(self._task_center.jobs.is_active(TEXT_INDEX_JOB_KEY))

    def text_index_progress(self) -> tuple[int, int] | None:
        return self._text_index_progress

    def text_index_progress_message(self) -> str:
        return self._text_index_progress_message

    def text_index_error(self) -> str | None:
        return self._text_index_error

    def text_index_was_cancelled(self) -> bool:
        return bool(self._text_index_cancelled)

    # ------------------------------------------------------------------ dialog launch
    def _open_fulltext_index_dialog(self) -> None:
        dialog = FullTextIndexDialog(self._context, self, self)
        exec_and_release(dialog)

    def _open_fulltext_search_from_search(self) -> None:
        self._open_fulltext_search(initial_query=self._search_input.text())

    def _open_fulltext_search(self, initial_query: str = "") -> None:
        dialog = FullTextSearchDialog(self._context, self, initial_query=initial_query)
        exec_and_release(dialog)
        kind = dialog.activated_kind
        entity_id = dialog.activated_id
        action = getattr(dialog, "activated_action", "open") or "open"
        if kind is None or entity_id is None:
            return
        if kind == "item":
            hit = getattr(dialog, "activated_hit", None)
            query = getattr(dialog, "activated_query", "")
            if action == "reveal":
                if self._reveal_fulltext_item(entity_id):
                    return
                self.open_item_by_id(entity_id)
                return
            if action == "locate":
                if isinstance(hit, TextHit) and hit.item_id == entity_id:
                    if self._open_fulltext_hit(hit, query):
                        return
                self.open_item_by_id(entity_id)
                return
            if action == "open_item":
                self.open_item_by_id(entity_id)
                return
            if isinstance(hit, TextHit) and hit.item_id == entity_id:
                if self._open_fulltext_hit(hit, query):
                    return
            self.open_item_by_id(entity_id)
        elif kind == "collection":
            self._open_collections_workspace_tab("virtual", initial_collection_id=entity_id)
        elif kind == "filter":
            self._load_saved_filter(entity_id)

    def _reveal_fulltext_item(self, item_id: int) -> bool:
        """Open the item's local folder in the file manager; return whether it opened."""
        item = self._find_item_by_id(item_id)
        if item is None or getattr(item, "category", "") == "bookmarks":
            return False
        full_path = getattr(item, "full_path", "")
        if not full_path:
            return False
        path = Path(full_path)
        target = path if path.is_dir() else path.parent
        if not target.exists():
            return False
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))))

    def _open_fulltext_hit(self, hit: TextHit, query: str) -> bool:
        """Navigate a full-text body hit; return False to fall back to plain selection."""
        item = self._find_item_by_id(hit.item_id)
        if hit.source_kind in {"txt", "epub"}:
            if item is None:
                return False
            if getattr(item, "availability", "available") != "available":
                self.open_item_by_id(hit.item_id)
                self._set_scan_status_text(self._t("fulltext.jump.file_missing"))
                return True
            path = self._item_book_path(item, hit.relative_path)
            if not Path(path).is_file():
                self.open_item_by_id(hit.item_id)
                self._set_scan_status_text(self._t("fulltext.jump.file_missing"))
                return True
            reader = ReaderDialog(
                self._context,
                path,
                self,
                item_id=item.id,
                relative_path=hit.relative_path,
                jump_query=query,
                jump_char=hit.match_offset,
            )
            exec_and_release(reader)
            return True
        if hit.source_kind in {"subtitle", "lrc", "nfo"}:
            self.open_item_by_id(hit.item_id)
            title = item.effective_title if item is not None else str(hit.item_id)
            snippet_dialog = FullTextHitDialog(self._context, title, hit, query, self)
            exec_and_release(snippet_dialog)
            if snippet_dialog.open_requested:
                self.open_item_by_id(hit.item_id)
            return True
        return False
