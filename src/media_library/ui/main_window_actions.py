"""Opening media/readers and the remaining tool dialogs, plus window show helpers."""

from __future__ import annotations

import logging
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from PySide6.QtGui import (
    QGuiApplication,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)

from ..categories import ACTION_LAUNCH_GAME, DEFAULT_CATEGORY_REGISTRY
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryItem
from ..media_files import (
    TRACKED_CATEGORIES,
    discover_media_files,
    media_action,
)
from ..reader import ReadableFile, ReadingPositions, discover_readable_files
from .book_picker_dialog import BookPickerDialog
from .collections_dialog import CollectionsDialog
from .continue_reading_dialog import ContinueReadingDialog
from .continue_watching_dialog import ContinueWatchingDialog
from .dialog_utils import exec_and_release
from .features.common.error_presenter import ErrorPresenter
from .features.storage import (
    DuplicatePagesDialog,
    DuplicatesDialog,
    SimilarImagesDialog,
)
from .image_viewer import ImageViewerDialog
from .import_preview_dialog import ImportPreviewDialog
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    BOOKMARKS,
    UNAVAILABLE_VIEW,
)
from .maintenance_dialog import MaintenanceDialog
from .player_dialog import PlayerDialog
from .reader_dialog import ReaderDialog
from .reading_queue_dialog import ReadingQueueDialog
from .roots_dialog import RootsDialog

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class ActionsMixin(MainWindowMixinBase):
    """Opening media/readers and the remaining tool dialogs, plus window show helpers."""

    def _open_current_media(self) -> None:
        if self._current_item is not None:
            self._open_item_action(self._current_item)

    def _on_item_double_clicked(self, index) -> None:
        item = self._model.item(index.row())
        if item is not None:
            self._open_item_action(item)

    def _open_item_action(self, item: LibraryItem) -> None:
        spec = DEFAULT_CATEGORY_REGISTRY.find(item.category)
        if item.category == BOOKMARKS:
            self._open_bookmark_item(item)
        elif item.category == INBOX_CATEGORY:
            self._open_move_dialog(item)
        elif spec is not None and spec.action == ACTION_LAUNCH_GAME:
            self._launch_game_item(item)
        else:
            self._open_media_for_item(item)

    def _open_media_for_item(self, item: LibraryItem) -> None:
        t = self._t
        action = media_action(item.category)
        if action is None:
            return
        files = discover_media_files(item)
        if not files:
            # A book item (for example a TXT file in a non-media collection)
            # has no playable media; open it in the reader instead.
            if discover_readable_files(item, limit=1):
                self._open_reader_for_item(item)
                return
            QMessageBox.information(self, t("player.no_media_title"), t("player.no_media_message"))
            return
        try:
            dialog: ImageViewerDialog | PlayerDialog
            if action == "view":
                dialog = ImageViewerDialog(self._context, item, files, self)
            else:
                dialog = PlayerDialog(self._context, item, files, self)
        except Exception as exc:
            logger.exception("Could not open media dialog for %s", item.full_path)
            ErrorPresenter(t).present(
                exc,
                parent=self,
                title=t("player.no_media_title"),
                message_key="player.load_error",
                retry=lambda: self._open_media_for_item(item),
            )
            return
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _toggle_completion(self) -> None:
        """Manually mark the selected playback item finished or unfinished."""
        item = self._current_item
        if item is None:
            return
        self._toggle_completion_for_item(item)

    def _toggle_completion_for_item(self, item: LibraryItem) -> None:
        if item.category not in TRACKED_CATEGORIES or item.id < 0:
            return
        completion = self._context.playback_completion
        try:
            if completion.is_completed(item.id):
                completion.clear_completed(item.id)
            else:
                completion.mark_completed(item.id)
        except Exception:
            logger.exception("Could not change playback completion for item %s", item.id)
            return
        self._reload_items(preserve_selection=True)

    def _continue_counts(self) -> tuple[int, int]:
        """Return the real numbers of resumable playback and reading entries."""
        watching = 0
        reading = 0
        try:
            roots = {root.id: root.online for root in self._context.library.list_roots()}
            watching = len(self._context.playback_positions.resumable(roots=roots))
        except Exception:
            logger.exception("Could not count resumable playback positions")
        try:
            recent = ReadingPositions(self._context.database).list_recent(limit=None)
            reading = sum(1 for entry in recent if entry.percent < 99.5)
        except Exception:
            logger.exception("Could not count reading positions")
        return watching, reading

    def _update_continue_controls(self) -> None:
        if not hasattr(self, "_continue_button"):
            return
        t = self._t
        watching, reading = self._continue_counts()
        total = watching + reading
        self._continue_watching_action.setText(t("continue.watching.menu", count=watching))
        self._continue_reading_action.setText(t("continue.reading.menu", count=reading))
        self._continue_watching_action.setVisible(watching > 0)
        self._continue_reading_action.setVisible(reading > 0)
        self._continue_queue_action.setText(t("continue.queue.menu"))
        label = t("continue.merged.button", count=total)
        self._continue_button.setText(label)
        self._continue_button.setAccessibleName(t("continue.merged.accessible", count=total))
        self._continue_button.setToolTip(t("continue.merged.tooltip"))
        visible = total > 0 and not self._library_is_empty() and not self._is_empty_state_showing()
        self._continue_button.setVisible(visible)

    def _show_continue_menu(self) -> None:
        if not self._continue_button.isEnabled():
            return
        self._update_continue_controls()
        self._continue_menu.popup(
            self._continue_button.mapToGlobal(self._continue_button.rect().bottomLeft())
        )

    def _open_continue_watching_dialog(self) -> None:
        dialog = ContinueWatchingDialog(self._context, self)
        try:
            exec_and_release(dialog)
            selected_item_id = dialog.selected_item_id
        finally:
            self._update_continue_controls()
        if selected_item_id is not None:
            self.open_item_by_id(selected_item_id)

    def _open_continue_reading_dialog(self) -> None:
        dialog = ContinueReadingDialog(self._context, self)
        try:
            exec_and_release(dialog)
            position = dialog.selected_position
        finally:
            self._update_continue_controls()
        if position is None:
            return
        if position.item_id is None:
            reader = ReaderDialog(self._context, Path(position.path_key), self)
            exec_and_release(reader)
            return
        item = self._find_item_by_id(position.item_id)
        if item is None:
            return
        reader = ReaderDialog(
            self._context,
            self._item_book_path(item, position.relative_path),
            self,
            item_id=item.id,
            relative_path=position.relative_path,
        )
        exec_and_release(reader)

    def _open_reading_queue_dialog(self) -> None:
        dialog = ReadingQueueDialog(self._context, self)
        try:
            exec_and_release(dialog)
            selected_item_id = dialog.selected_item_id
        finally:
            self._update_continue_controls()
            workspace = getattr(self, "_collections_workspace_instance", None)
            if workspace is not None:
                workspace.queue_panel.refresh()
        if selected_item_id is None:
            return
        item = self._find_item_by_id(selected_item_id)
        if item is not None:
            self._open_item_action(item)

    def _find_item_by_id(self, item_id: int) -> LibraryItem | None:
        try:
            items = self._library.list_items(None)
        except Exception:
            logger.exception("Could not look up library item %s", item_id)
            return None
        return next((candidate for candidate in items if candidate.id == int(item_id)), None)

    @staticmethod
    def _item_book_path(item: LibraryItem, relative_path: str) -> Path:
        """Absolute path of a book inside a library item, following the root."""
        base = Path(item.full_path)
        if item.kind == "folder" and relative_path:
            return base.joinpath(*PurePosixPath(relative_path).parts)
        return base

    def open_item_by_id(self, item_id: int) -> bool:
        """Reveal an item in the library, clearing filters that would hide it."""
        item = self._find_item_by_id(item_id)
        if item is None:
            return False
        if item.category != self._current_category:
            self._capture_current_layout()
            self._current_category = item.category
            self._apply_category_layout(item.category)
        if item.category in self._nav_buttons:
            self._nav_buttons[item.category].setChecked(True)
        self._selected_tag_ids = []
        self._excluded_tag_ids = []
        self._favorites_only = False
        self._reset_advanced_filters()
        self._search_input.blockSignals(True)
        self._search_input.clear()
        self._search_input.blockSignals(False)
        # Preserve-selection reload keeps this item selected after the reset.
        self._current_item = item
        self._retranslate_ui()
        self._persist_view_state()
        return self._current_item is not None and self._current_item.id == item.id

    def _open_reader_dialog(self) -> None:
        t = self._t
        filters = f"{t('reader.filter.books')};;{t('reader.filter.all')}"
        selected, _selected_filter = QFileDialog.getOpenFileName(
            self,
            t("reader.dialog_title"),
            self._reader_last_dir or str(self._paths.home),
            filters,
        )
        if not selected:
            return
        self._open_reader_path(selected)

    def _open_reader_path(self, path: str | Path) -> None:
        self._reader_last_dir = str(Path(path).parent)
        dialog = ReaderDialog(self._context, Path(path), self)
        exec_and_release(dialog)

    def _open_reader_for_item(self, item: LibraryItem) -> None:
        """Open a library item's book; ask which one when it holds several."""
        try:
            files = discover_readable_files(item)
        except Exception:
            logger.exception("Could not list readable files for %s", item.full_path)
            files = []
        if not files:
            return
        if len(files) == 1:
            self._open_reader_file(item, files[0])
            return
        dialog = BookPickerDialog(self._context, item, files, self)
        exec_and_release(dialog)
        selected = dialog.selected
        if selected is None:
            return
        self._open_reader_file(item, selected)

    def _open_reader_file(self, item: LibraryItem, readable: ReadableFile) -> None:
        dialog = ReaderDialog(
            self._context,
            readable.path,
            self,
            item_id=item.id,
            relative_path=readable.relative_path,
        )
        exec_and_release(dialog)

    def _open_current_reader(self) -> None:
        if self._current_item is not None:
            self._open_reader_for_item(self._current_item)

    def _open_import_preview_dialog(self, *, initial_source: Path | None = None) -> None:
        if self._scanning:
            return
        if initial_source is None:
            dialog = ImportPreviewDialog(self._context, self)
        else:
            dialog = ImportPreviewDialog(self._context, self, initial_source=initial_source)
        exec_and_release(dialog)
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)
        self._sync_library_watcher(force=True)
        if not self._scanning:
            self._maybe_start_auto_fingerprints()

    def _open_maintenance_dialog(self) -> None:
        if self._scanning:
            return
        dialog = MaintenanceDialog(self._context, self)
        exec_and_release(dialog)
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)
        self._sync_library_watcher(force=True)
        if not self._scanning:
            self._maybe_start_auto_fingerprints()

    def _open_collections_dialog(self, initial_collection_id: int | None = None) -> None:
        if self._scanning:
            return
        if initial_collection_id is None:
            dialog = CollectionsDialog(self._context, self)
        else:
            dialog = CollectionsDialog(
                self._context, self, initial_collection_id=initial_collection_id
            )
        exec_and_release(dialog)
        last_receipt = getattr(dialog, "last_receipt", None)
        if last_receipt is not None:
            self._show_receipt(last_receipt)
        self._stats_dirty = True
        self._reload_items(preserve_selection=True)
        self._sync_library_watcher(force=True)

    def _open_duplicates(self) -> None:
        dialog = DuplicatesDialog(self._context, self)
        exec_and_release(dialog)

    def _open_similar_images(self) -> None:
        dialog = SimilarImagesDialog(self._context, self)
        exec_and_release(dialog)

    def _open_duplicate_pages(self) -> None:
        dialog = DuplicatePagesDialog(self._context, self._task_center, self)
        exec_and_release(dialog)

    def _open_roots_dialog(self) -> None:
        if self._scanning:
            return
        initial = self._current_category if self._current_category in FOLDER_CATEGORIES else "games"
        dialog = RootsDialog(self._library, self._translator, self, initial_category=initial)
        exec_and_release(dialog)
        if self._current_category == UNAVAILABLE_VIEW:
            self._refresh_unavailable_after_dialog()
        if dialog.roots_changed or dialog.rules_changed:
            self._start_scan()

    def _center_on_screen(self) -> None:
        # Before the first show the window is not assigned to a real screen;
        # the primary screen's work area is the available area in that case.
        screen = (self.screen() if self.isVisible() else None) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        if not available.isValid() or available.width() <= 0 or available.height() <= 0:
            return
        # Never grow past the screen's available area; the lowered minimum
        # height (680) is what lets the window fit a 768 px logical screen.
        # Leave room for the native frame as well (it is not part of width()).
        frame = self.frameGeometry()
        usable_width = max(1, available.width() - max(0, frame.width() - self.width()))
        usable_height = max(1, available.height() - max(0, frame.height() - self.height()))
        target_width = max(self.minimumWidth(), min(self.width(), usable_width))
        target_height = max(self.minimumHeight(), min(self.height(), usable_height))
        self.resize(target_width, target_height)
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        x = max(available.left(), min(frame.left(), available.right() - frame.width() + 1))
        y = max(available.top(), min(frame.top(), available.bottom() - frame.height() + 1))
        self.move(x, y)

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        # Before the first show the native frame did not exist yet, so the
        # constructor's clamp could not account for its margins. Re-centre
        # once with the real frame and screen; later shows keep the user's
        # window size and position.
        if not getattr(self, "_screen_centered_on_show", False):
            self._screen_centered_on_show = True
            if not self._apply_pending_window_state():
                self._center_on_screen()
