"""Detail panel population, cover, actions, metadata and move entry points."""

from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtGui import (
    QPixmap,
)
from PySide6.QtWidgets import (
    QMessageBox,
)
from shiboken6 import isValid

from ..bookmarks import Bookmark
from ..categories import category_cover_key
from ..errors import to_app_error
from ..games import (
    is_game_launch_candidate,
)
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryItem
from ..media_files import (
    TRACKED_CATEGORIES,
    is_item_action_available,
    media_action,
)
from ..metadata import (
    EffectiveMetadata,
)
from ..reader import READER_EXTENSIONS, ReadableFile, discover_readable_files
from ..tagging import TAG_KINDS, ItemTag
from ..undo import OperationReceipt
from .command_registry import CommandContext
from .detail_panel import DETAIL_KEY_MAX_WIDTH, DETAIL_KEY_MIN_WIDTH
from .dialog_utils import exec_and_release
from .features.common.error_presenter import ErrorPresenter
from .formatting import format_clock, format_local_time, format_size
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    BOOKMARKS,
    MIXED_VIEW,
    nav_label_key,
)
from .metadata_batch_dialog import MetadataBatchDialog
from .metadata_dialog import MetadataDialog
from .metadata_health_dialog import MetadataHealthDialog
from .move_dialog import MoveDialog
from .move_history_dialog import MoveHistoryDialog
from .paint_kit import LABEL_WIDTH, text_width, ui_font

if TYPE_CHECKING:
    from .cover_loader import CoverArtLoader

logger = logging.getLogger(__name__)


class DetailMixin(MainWindowMixinBase):
    """Detail panel population, cover, actions, metadata and move entry points."""

    _detail_cover_loader: CoverArtLoader
    _detail_cover_request: tuple[str, int, int, bool, float] | None
    _detail_cover_placeholder: str

    def _show_no_detail(self) -> None:
        self._selection_ctl.clear_current_item()
        self._play_button.hide()
        self._read_button.hide()
        self._detail_cover_request = None
        self._detail_stack.setCurrentIndex(0)
        if hasattr(self, "_selection_bar"):
            self._update_selection_bar()

    def _on_current_changed(self, current, previous) -> None:
        del previous
        if current is None or not current.isValid():
            self._show_no_detail()
            return
        item = self._model.item(current.row())
        if item is None:
            self._show_no_detail()
            return
        self._selection_ctl.set_current_item(item)
        self._populate_detail(item)

    def _on_selection_changed(self, selected, deselected) -> None:
        del selected, deselected
        if not isValid(self):
            return
        if hasattr(self, "_selection_bar"):
            self._update_selection_bar()
        if self._selection_sync_pending:
            return
        # Accessibility clients can select an item without changing the current
        # index. Defer the sync so we never re-enter a Windows UI Automation call.
        self._selection_sync_pending = True
        QTimer.singleShot(0, self._sync_current_with_selection)

    def _sync_current_with_selection(self) -> None:
        self._selection_sync_pending = False
        if not isValid(self) or not hasattr(self, "_list_view"):
            return
        active = self._active_catalog_view()
        if active is None or not isValid(active):
            return
        selection_model = active.selectionModel()
        if selection_model is None or not isValid(selection_model):
            return
        indexes = selection_model.selectedIndexes()
        rows = {index.row() for index in indexes if index.isValid()}
        if len(rows) != 1:
            return
        row = next(iter(rows))
        target = self._model.index(row, 0)
        if target.isValid() and active.currentIndex().row() != row:
            active.setCurrentIndex(target)

    def _update_detail_toggle_text(self) -> None:
        t = self._t
        key = "library.detail.show_panel" if self._detail_collapsed else "library.detail.hide_panel"
        text = t(key)
        self._detail_toggle_button.setText(text)
        self._detail_toggle_button.setAccessibleName(text)
        self._detail_toggle_button.setToolTip(t("library.detail.toggle_panel_tooltip"))

    def _toggle_detail_panel(self) -> None:
        self._set_detail_collapsed(not self._detail_collapsed)

    def _set_detail_collapsed(self, collapsed: bool, *, persist: bool = True) -> None:
        self._detail_collapsed = bool(collapsed)
        self._detail_panel.setVisible(
            not self._detail_collapsed and getattr(self, "_current_category", "") != MIXED_VIEW
        )
        self._update_detail_toggle_text()
        if persist:
            self._update_current_layout(detail_panel_collapsed=self._detail_collapsed)
            self._save_session_state_now()

    def _on_image_detail_item(self, item: LibraryItem | None) -> None:
        """Show the selected image-page card in the shared right dossier."""
        if item is None:
            self._show_no_detail()
            return
        self._selection_ctl.set_current_item(item)
        self._populate_detail(item)
        if item.id >= 0:
            return
        # Images opened from a filesystem album can live outside the library
        # index. Keep their summary readable, but do not expose mutating
        # controls that require a database row.
        for widget in (
            self._favorite_button,
            self._completion_button,
            self._play_button,
            self._read_button,
            self._metadata_button,
            self._item_tags_button,
            self._more_button,
            self._bookmark_edit_button,
            self._rating_row_widget,
            self._refetch_metadata_button,
        ):
            widget.hide()
        for field in (
            "metadata",
            "tags",
            "activity",
            "executable",
            "game_activity",
            "membership",
        ):
            self._detail_field_widgets[field].hide()
        self._refresh_detail_rows()

    def _populate_detail(self, item: LibraryItem) -> None:
        """Fill the dossier for one item; split into focused helper sections."""
        t = self._t
        is_inbox = item.category == INBOX_CATEGORY
        is_bookmark = item.category == BOOKMARKS
        bookmark = self._bookmark_map.get(item.id) if is_bookmark else None

        self._populate_detail_cover(item, is_inbox, is_bookmark, bookmark)
        self._more_button.show()
        self._detail_title.setText(item.effective_title)
        status_state = "staged" if is_inbox else ("bookmark" if is_bookmark else item.availability)
        status_key = (
            "library.status.staged"
            if is_inbox
            else ("bookmark.status" if is_bookmark else f"library.status.{item.availability}")
        )
        self._detail_status.setText(t(status_key))
        self._detail_status.setProperty("state", status_state)
        self._detail_status.update()

        self._populate_detail_surfaces(item, is_inbox, is_bookmark, bookmark)
        self._populate_detail_actions(item, is_inbox, is_bookmark, bookmark)
        self._populate_detail_activity(item)
        self._populate_detail_game_fields(item)
        self._populate_detail_identity(item, is_bookmark, bookmark)
        self._populate_detail_membership(item, is_bookmark)
        self._populate_detail_rating(item)
        self._update_refetch_button()
        self._update_detail_key_column_width()
        self._sync_detail_action_rows()
        self._detail_stack.setCurrentIndex(1)
        self._refresh_detail_rows()

    def _update_detail_key_column_width(self) -> None:
        """Size the detail key column from the active language's longest key.

        A fixed 68 px column clipped "Library folder", "In collections" and the
        Japanese "ライブラリフォルダー" (RV-9).  Measuring every key label with
        the detailKey font keeps the column stable per language while letting
        the value column use the rest of the 332 px dossier.
        """
        if not self._detail_key_labels:
            return
        font = ui_font(11, 700, width=LABEL_WIDTH)
        widest = max(text_width(label.text(), font) for label in self._detail_key_labels.values())
        width = max(DETAIL_KEY_MIN_WIDTH, min(int(widest) + 2, DETAIL_KEY_MAX_WIDTH))
        for label in self._detail_key_labels.values():
            if label.width() != width or label.minimumWidth() != width:
                label.setFixedWidth(width)
        self._detail_key_column_width = width

    def _sync_detail_action_rows(self) -> None:
        """Show a field's action row only while one of its buttons is visible."""
        for field, widget in self._detail_action_widgets.items():
            buttons = self._detail_action_buttons[field]
            widget.setVisible(any(not button.isHidden() for button in buttons))
            widget.refresh()

    def _refresh_detail_rows(self) -> None:
        """Rewrap button rows after visibility or text changes (RV-18)."""
        for row in (self._detail_badge_row, self._detail_tool_row, self._detail_footer):
            row.refresh()

    def _set_detail_value(self, field: str, text: str, visible: bool | None = None) -> None:
        self._detail_values[field].setText(text)
        if visible is not None:
            self._detail_field_widgets[field].setVisible(visible)

    def _populate_detail_cover(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
        cover_key = (
            "bookmark.cover"
            if is_bookmark
            else ("inbox.cover" if is_inbox else category_cover_key(item.category))
        )
        self._detail_cover.setPixmap(QPixmap())
        self._detail_cover.setText(t(cover_key))
        self._detail_cover_placeholder = t(cover_key)
        self._detail_cover_request = None
        if is_bookmark and bookmark is not None:
            icon_path = self._bookmarks.icon_path(bookmark.icon_filename)
            if icon_path is not None and icon_path.is_file():
                self._request_detail_cover(icon_path, 96, 96, use_thumbnail=False)
        elif not is_inbox and item.cover_path:
            width = max(280, self._detail_cover.width())
            height = max(1, self._detail_cover.height())
            self._request_detail_cover(Path(item.cover_path), width, height, use_thumbnail=True)

    def _request_detail_cover(
        self,
        source: Path,
        width: int,
        height: int,
        *,
        use_thumbnail: bool,
    ) -> None:
        dpr = max(1.0, float(self._detail_cover.devicePixelRatioF()))
        self._detail_cover_request = (
            str(source),
            int(width),
            int(height),
            bool(use_thumbnail),
            dpr,
        )
        pixmap = self._detail_cover_loader.lookup(
            source,
            width,
            height,
            fit="contain",
            use_thumbnail=use_thumbnail,
            device_pixel_ratio=dpr,
        )
        if pixmap is not None and not pixmap.isNull():
            self._detail_cover.setText("")
            self._detail_cover.setPixmap(pixmap)

    def _on_detail_cover_ready(self) -> None:
        request = self._detail_cover_request
        if request is None:
            return
        source, width, height, use_thumbnail, dpr = request
        pixmap = self._detail_cover_loader.lookup(
            source,
            width,
            height,
            fit="contain",
            use_thumbnail=use_thumbnail,
            device_pixel_ratio=dpr,
        )
        if pixmap is not None and not pixmap.isNull():
            self._detail_cover.setText("")
            self._detail_cover.setPixmap(pixmap)
            return
        self._detail_cover.setPixmap(QPixmap())
        self._detail_cover.setText(self._detail_cover_placeholder)

    def _populate_detail_surfaces(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        """Metadata and tag surfaces differ for inbox, bookmarks and library items."""
        t = self._t
        if is_inbox:
            self._set_detail_value("metadata", "", False)
            self._metadata_button.hide()
            self._set_detail_value("tags", "", False)
            self._item_tags_button.hide()
            self._bookmark_edit_button.hide()
            self._delete_bookmark_button.hide()
            return
        if is_bookmark:
            self._set_detail_value("metadata", "", False)
            self._metadata_button.hide()
            self._item_tags_button.hide()
            self._bookmark_edit_button.setText(t("bookmark.button.edit"))
            self._bookmark_edit_button.show()
            self._delete_bookmark_button.show()
            tag_lines = self._item_tag_summary_lines(
                list(bookmark.tags) if bookmark is not None else []
            )
            self._set_detail_value("tags", "\n".join(tag_lines), True)
            return
        metadata = self._metadata.effective(item.id)
        metadata_lines = self._metadata_summary_lines(metadata)
        self._set_detail_value("metadata", "\n".join(metadata_lines), bool(metadata_lines))
        self._metadata_button.setText(t("metadata.button"))
        self._metadata_button.show()
        tag_lines = self._item_tag_summary_lines(self._tags.tags_for_item(item.id))
        self._set_detail_value("tags", "\n".join(tag_lines), True)
        self._item_tags_button.setText(t("tag.assign.button"))
        self._item_tags_button.show()
        self._bookmark_edit_button.hide()
        self._delete_bookmark_button.hide()

    def _populate_detail_actions(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
        show_completion = not is_inbox and not is_bookmark and item.category in TRACKED_CATEGORIES
        self._completion_button.setVisible(show_completion)
        if show_completion:
            completed = self._context.playback_completion.is_completed(item.id)
            self._completion_button.setText(
                t("library.completion.unmark" if completed else "library.completion.mark")
            )
            self._completion_button.setToolTip(
                t(
                    "library.completion.unmark_tooltip"
                    if completed
                    else "library.completion.mark_tooltip"
                )
            )
        if is_inbox:
            self._favorite_button.hide()
        else:
            favorite = (
                bookmark.favorite if is_bookmark and bookmark is not None else item.is_favorite
            )
            self._favorite_button.show()
            self._favorite_button.setChecked(favorite)
            self._favorite_button.setText(
                t("favorite.button.saved" if favorite else "favorite.button.add")
            )
            self._favorite_button.setToolTip(
                t("favorite.tooltip.remove" if favorite else "favorite.tooltip.add")
            )

        self._configure_read_button(item, is_inbox, is_bookmark)
        try:
            self._configure_play_button(item, is_inbox, is_bookmark, bookmark)
        finally:
            self._update_read_button_style()

    def _configure_read_button(self, item: LibraryItem, is_inbox: bool, is_bookmark: bool) -> None:
        """Offer the reader entry for library items that hold readable books."""
        t = self._t
        files: list[ReadableFile] = []
        show = False
        if not is_inbox and not is_bookmark:
            try:
                files = discover_readable_files(item, limit=1)
            except Exception:
                logger.exception("Could not look for readable files in %s", item.full_path)
                files = []
            # A book file keeps its disabled Read button even when the file is
            # missing or its root is offline, so the item still reads as a book.
            show = bool(files) or item.kind in READER_EXTENSIONS
        self._read_button.setVisible(show)
        if not show:
            return
        self._read_button.setText(t("reader.open_button"))
        self._read_button.setToolTip(t("reader.open_tooltip"))
        self._read_button.setAccessibleName(t("reader.open_tooltip"))
        self._read_button.setEnabled(item.availability == "available" and bool(files))

    def _update_read_button_style(self) -> None:
        # One primary action per row: 阅读 is the primary button only when no
        # usable play action shares the row; otherwise it steps back to a
        # secondary button so the accent stays on the main action.
        play_primary = not self._play_button.isHidden() and self._play_button.isEnabled()
        kind = "secondaryButton" if play_primary else "primaryButton"
        if self._read_button.objectName() != kind:
            self._read_button.setObjectName(kind)
            self._read_button.update()

    def _configure_play_button(
        self,
        item: LibraryItem,
        is_inbox: bool,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
        if is_inbox:
            self._play_button.show()
            self._play_button.setText(t("inbox.move.button"))
            self._play_button.setEnabled(True)
        elif is_bookmark:
            self._play_button.show()
            self._play_button.setText(t("bookmark.open"))
            self._play_button.setEnabled(True)
        elif item.category == "games":
            if not is_game_launch_candidate(item):
                self._play_button.hide()
                return
            self._play_button.show()
            active = self._active_games.get(item.id)
            if active is not None:
                self._play_button.setText(t("game.launch.running"))
                self._play_button.setEnabled(False)
            else:
                self._play_button.setText(t("game.launch.button"))
                self._play_button.setEnabled(item.availability == "available")
        else:
            action = media_action(item.category)
            if action is None:
                self._play_button.hide()
                return
            self._play_button.show()
            self._play_button.setText(t("action.view" if action == "view" else "action.play"))
            self._play_button.setEnabled(is_item_action_available(item))

    def _populate_detail_activity(self, item: LibraryItem) -> None:
        t = self._t
        if item.category not in TRACKED_CATEGORIES:
            self._set_detail_value("activity", "", False)
            return
        stats = self._context.history.stats(item.id)
        last_played = (
            format_local_time(stats.last_played_at)
            if stats.last_played_at
            else t("library.detail.never_played")
        )
        lines = [
            t("library.detail.last_played", value=last_played),
            t("library.detail.total_played", value=format_clock(stats.total_seconds)),
        ]
        completion = self._context.playback_completion.get(item.id)
        if completion is not None:
            lines.append(
                t("library.detail.completed", time=format_local_time(completion.completed_at))
            )
        self._set_detail_value(
            "activity",
            "\n".join(lines),
            True,
        )

    def _populate_detail_game_fields(self, item: LibraryItem) -> None:
        t = self._t
        is_game = item.category == "games"
        show_executable = is_game and (
            item.kind == "folder" or Path(item.name).suffix.casefold() == ".exe"
        )
        self._detail_field_widgets["executable"].setVisible(show_executable)
        self._detail_field_widgets["game_activity"].setVisible(is_game)
        self._game_fullscreen_button.setVisible(is_game)
        if is_game:
            self._game_fullscreen_button.setText(t("game.fullscreen.button"))
            self._game_fullscreen_button.setToolTip(t("game.fullscreen.tooltip"))
            self._game_fullscreen_button.setAccessibleName(t("game.fullscreen.tooltip"))
        else:
            self._choose_exe_button.hide()
            self._game_actions_button.hide()
            self._game_history_button.hide()
            self._set_detail_value("executable", "")
            self._set_detail_value("game_activity", "")
            self._populate_game_progress_field(item)
            return
        self._game_actions_button.setText(t("game.actions.button"))
        self._game_actions_button.setToolTip(t("game.actions.tooltip"))
        if show_executable:
            target = self._games.target_for_item(item) if item.availability == "available" else None
            if item.kind == "folder":
                self._set_detail_value(
                    "executable",
                    target.relative_path if target is not None else t("game.executable.none"),
                )
                self._choose_exe_button.setVisible(True)
                self._choose_exe_button.setEnabled(item.availability == "available")
                self._choose_exe_button.setText(
                    t("game.choose.change" if target is not None else "game.choose.button")
                )
                self._game_actions_button.setVisible(True)
                self._game_actions_button.setEnabled(item.availability == "available")
            else:
                self._set_detail_value("executable", item.name)
                self._choose_exe_button.setVisible(False)
                self._game_actions_button.setVisible(False)
        else:
            self._set_detail_value("executable", "")
            self._choose_exe_button.setVisible(False)
            self._game_actions_button.setVisible(False)
        self._set_detail_value("game_activity", self._game_activity_text(item))
        stats = self._games.stats(item.id)
        self._game_history_button.setVisible(True)
        self._game_history_button.setEnabled(stats.session_count > 0)
        self._game_history_button.setText(t("game.history.button"))
        self._populate_game_progress_field(item)

    def _populate_detail_identity(
        self,
        item: LibraryItem,
        is_bookmark: bool,
        bookmark: Bookmark | None,
    ) -> None:
        t = self._t
        self._detail_values["category"].setText(t(nav_label_key(item.category)))
        if is_bookmark:
            self._detail_key_labels["meta"].setText(t("bookmark.meta_label"))
            self._detail_key_labels["location"].setText(t("bookmark.url_label"))
            self._detail_values["meta"].setText(
                t("bookmark.meta", value=format_local_time(bookmark.created_at))
                if bookmark is not None
                else ""
            )
            self._detail_values["location"].setText(bookmark.url if bookmark else "")
            self._detail_values["description"].setText(
                bookmark.description
                if bookmark is not None and bookmark.description
                else t("bookmark.no_description")
            )
            self._detail_field_widgets["description"].setVisible(True)
            self._set_detail_value("root", "", False)
            self._set_detail_value("indexed", "", False)
            self._open_folder_button.hide()
            return
        self._detail_key_labels["meta"].setText(t("library.detail.meta"))
        self._detail_key_labels["location"].setText(t("library.detail.location"))
        self._detail_field_widgets["description"].setVisible(False)
        self._detail_field_widgets["root"].setVisible(True)
        if item.kind == "folder":
            kind_label = t("library.kind.folder")
        else:
            kind_label = t("library.kind.file", ext=item.kind.upper())
        size = format_size(item.size_bytes)
        self._detail_values["meta"].setText(f"{kind_label} / {size}" if size else kind_label)
        self._detail_values["root"].setText(item.root_path)
        self._detail_values["root"].setToolTip(item.full_path)
        self._detail_values["indexed"].setText(format_local_time(item.indexed_at))
        self._detail_field_widgets["indexed"].setVisible(
            item.category != INBOX_CATEGORY and bool(item.indexed_at)
        )
        self._detail_field_widgets["location"].setVisible(False)
        self._open_folder_button.setText(t("library.detail.open_folder"))
        self._open_folder_button.setToolTip(t("library.detail.copy_path_hint"))
        self._open_folder_button.show()
        self._open_folder_button.setEnabled(
            item.availability == "available" and Path(item.full_path).exists()
        )

    def _populate_detail_membership(self, item: LibraryItem, is_bookmark: bool) -> None:
        if is_bookmark:
            self._set_detail_value("membership", "", False)
            return
        links = [
            f'<a href="{kind}:{collection_id}">{html.escape(name)}</a>'
            for kind, collection_id, name in self._catalog_ctl.membership_links(item)
        ]
        if links:
            self._set_detail_value("membership", " / ".join(links), True)
        else:
            self._set_detail_value("membership", "", False)

    def _on_membership_link_activated(self, link: str) -> None:
        try:
            kind, _, raw_id = link.partition(":")
            target_id = int(raw_id)
            if kind == "collection":
                self._open_collections_workspace_tab("virtual", initial_collection_id=target_id)
            elif kind == "mixed":
                self._open_collections_workspace_tab("mixed", collection_id=target_id)
        except Exception:
            logger.exception("Could not follow membership link %s", link)

    def _open_current_item_folder(self) -> None:
        item = self._current_item
        if item is None:
            return
        self._command_open_folder(CommandContext(item=item, source="detail"))

    def _populate_detail_rating(self, item: LibraryItem) -> None:
        show = item.category in FOLDER_CATEGORIES
        self._rating_row_widget.setVisible(show)
        if not show:
            return
        self._rating_widget.blockSignals(True)
        self._rating_widget.set_value(item.rating)
        self._rating_widget.blockSignals(False)

    def _metadata_provider_name(self, provider_id: str) -> str:
        provider = self._context.metadata_matcher.registry.get(provider_id)
        return provider.display_name if provider is not None else provider_id

    def _item_tag_summary_lines(self, item_tags: list[ItemTag]) -> list[str]:
        t = self._t
        if not item_tags:
            return [t("library.detail.no_tags")]
        grouped: dict[str, list[str]] = {}
        for tag in item_tags:
            suffix = ""
            if tag.is_metadata and tag.is_manual:
                suffix = t("library.detail.tags_both_suffix")
            elif tag.is_metadata:
                suffix = t("library.detail.tags_metadata_suffix")
            grouped.setdefault(tag.kind, []).append(tag.name + suffix)
        lines = [
            f"{t(f'tag.kind.{kind}')}: {', '.join(grouped[kind])}"
            for kind in TAG_KINDS
            if kind in grouped
        ]
        return lines or [t("library.detail.no_tags")]

    def _metadata_summary_lines(self, metadata: EffectiveMetadata) -> list[str]:
        t = self._t
        lines: list[str] = []
        original_title = metadata.fields.get("original_title")
        if original_title:
            lines.append(t("metadata.summary.original_title", value=original_title))
        creator = metadata.fields.get("creator")
        if creator:
            lines.append(t("metadata.summary.creator", value=creator))
        artists = metadata.fields.get("artists")
        if artists:
            lines.append(t("metadata.summary.artists", value=artists))
        voice_actors = metadata.fields.get("voice_actors")
        if voice_actors:
            lines.append(t("metadata.summary.voice_actors", value=voice_actors))
        release_date = metadata.fields.get("release_date")
        if release_date:
            lines.append(t("metadata.summary.release_date", value=release_date))
        description = metadata.fields.get("description")
        if description:
            collapsed = " ".join(description.split())
            if len(collapsed) > 110:
                collapsed = collapsed[:109] + "…"
            lines.append(t("metadata.summary.description", value=collapsed))
        if metadata.link is not None:
            lines.append(
                t(
                    "metadata.summary.source",
                    source=self._metadata_provider_name(metadata.link.provider_id),
                    id=metadata.link.provider_item_id,
                    confidence=metadata.link.confidence,
                )
            )
        return lines

    def _open_metadata_dialog(self) -> None:
        if self._current_item is None:
            return
        dialog = MetadataDialog(self._context, self._current_item, self)
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _open_metadata_batch_dialog(self) -> None:
        items = self._selected_items()
        if not items:
            QMessageBox.information(
                self,
                self._t("metadata.batch.title"),
                self._t("metadata.batch.select_hint"),
            )
            return
        self._run_metadata_batch_dialog(items[:30])

    def _run_metadata_batch_dialog(self, items: list[LibraryItem]) -> None:
        """Run candidate matching for up to 30 items and post a non-undoable receipt."""
        dialog = MetadataBatchDialog(self._context, items[:30], self)
        exec_and_release(dialog)
        success = len(dialog.bound_item_ids)
        failed = len(dialog.failed_item_ids)
        if success or failed:
            skipped = max(0, min(len(items), 30) - success - failed)
            retry_ids = tuple(dialog.unbound_item_ids)
            receipt = OperationReceipt(
                action="metadata_batch",
                success=success,
                skipped=skipped,
                failed=failed,
                failures=tuple(dialog.failure_groups.items()),
                undoable=False,
                retryable=bool(retry_ids),
            )
            retry = (lambda ids=retry_ids: self._retry_metadata_batch(ids)) if retry_ids else None
            self._show_receipt(receipt, retry=retry)
        self._reload_items(preserve_selection=True)

    def _retry_metadata_batch(self, item_ids: tuple[int, ...]) -> None:
        lookup = {item.id: item for item in self._context.library.list_items()}
        retry_items = [lookup[item_id] for item_id in item_ids if item_id in lookup][:30]
        if not retry_items:
            self._dismiss_receipt()
            self._reload_items(preserve_selection=True)
            return
        self._run_metadata_batch_dialog(retry_items)

    def _open_metadata_health_dialog(self) -> None:
        dialog = MetadataHealthDialog(self._context, self, sync_host=self)
        dialog.fetch_new_requested.connect(self._fetch_new_metadata)
        dialog.fetch_all_requested.connect(lambda: self._fetch_all_metadata(parent=dialog))
        dialog.retry_failed_requested.connect(self._retry_failed_metadata)
        exec_and_release(dialog)
        self._reload_items(preserve_selection=True)

    def _open_move_dialog(self, item: LibraryItem) -> None:
        if item.category != INBOX_CATEGORY:
            return
        try:
            dialog = MoveDialog(self._context, Path(item.full_path), self)
        except Exception as exc:
            logger.warning(
                "Could not open move dialog for %s: %s",
                item.full_path,
                to_app_error(exc).detail,
            )
            ErrorPresenter(self._t).present(
                exc,
                parent=self,
                title=self._t("inbox.move.badge"),
                message_key="inbox.move.plan_failed",
                retry=lambda: self._open_move_dialog(item),
            )
            return
        exec_and_release(dialog)
        if dialog.moved:
            self._stats_dirty = True
            self._reload_items(preserve_selection=False)
            self._start_scan()

    def _open_move_history(self) -> None:
        dialog = MoveHistoryDialog(self._context, self)
        exec_and_release(dialog)
        if dialog.undo_performed:
            self._stats_dirty = True
            self._reload_items(preserve_selection=False)
            self._start_scan()
