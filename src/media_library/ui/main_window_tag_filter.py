"""Behavioural mixin extracted from FilterMixin (main_window_filters.py)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from ..tagging import TagError
from ..undo import record_tag_change
from .dialog_utils import exec_and_release
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import BOOKMARKS
from .tag_common import tag_error_text
from .tag_manager_dialog import TagManagerDialog
from .tag_picker_dialog import TagAssignmentDialog, TagFilterDialog


class MainWindowTagFilterMixin(MainWindowMixinBase):
    """Methods of FilterMixin moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _advanced_filter_active: Any
        _advanced_filter_count: Any
        _apply_chrome_visibility: Any
        _artists_query: Any
        _availability_filter: Any
        _completion_filter: Any
        _context: Any
        _creator_query: Any
        _current_category: Any
        _current_item: Any
        _excluded_tag_ids: Any
        _favorites_only: Any
        _favorites_only_button: Any
        _filter_chips_bar: Any
        _game_status_filter: Any
        _is_filter_view: Any
        _is_library_view: Any
        _open_tags_for_item: Any
        _persist_layout_change: Any
        _persist_view_state: Any
        _position_receipt_bar: Any
        _position_tag_drop_bar: Any
        _rating_min: Any
        _reload_items: Any
        _saved_filters: Any
        _saved_filters_button: Any
        _selected_items: Any
        _selected_tag_ids: Any
        _show_receipt: Any
        _sort_combo: Any
        _sort_key: Any
        _stack: Any
        _t: Any
        _tag_filter_button: Any
        _tag_match_mode: Any
        _tags: Any
        _update_current_layout: Any
        _update_metadata_action_buttons: Any
        _update_table_sort_indicator: Any
        _voice_actors_query: Any
        _year_from: Any
        _year_to: Any

    def _advanced_filter_values(self) -> dict[str, object]:
        return {
            "rating_min": self._rating_min,
            "year_from": self._year_from,
            "year_to": self._year_to,
            "creator": self._creator_query,
            "artists": self._artists_query,
            "voice_actors": self._voice_actors_query,
            "availability": self._availability_filter,
            "completion": self._completion_filter,
            "game_status": self._game_status_filter,
        }

    def _advanced_summary(self) -> str:
        t = self._t
        parts: list[str] = []
        if self._rating_min > 0:
            parts.append(t("filter.summary.rating", value=self._rating_min))
        if self._year_from is not None and self._year_to is not None:
            parts.append(t("filter.summary.year_range", start=self._year_from, end=self._year_to))
        elif self._year_from is not None:
            parts.append(t("filter.summary.year_from", year=self._year_from))
        elif self._year_to is not None:
            parts.append(t("filter.summary.year_to", year=self._year_to))
        if self._creator_query:
            parts.append(t("filter.summary.creator", value=self._creator_query))
        if self._artists_query:
            parts.append(t("filter.summary.artists", value=self._artists_query))
        if self._voice_actors_query:
            parts.append(t("filter.summary.voice_actors", value=self._voice_actors_query))
        if self._availability_filter != "all":
            parts.append(
                t(
                    "filter.summary.availability",
                    value=t(f"filter.availability.{self._availability_filter}"),
                )
            )
        if self._completion_filter != "all":
            parts.append(
                t(
                    "filter.summary.completion",
                    value=t(f"filter.completion.{self._completion_filter}"),
                )
            )
        if self._game_status_filter != "all":
            parts.append(
                t(
                    "filter.summary.game_status",
                    value=t(f"filter.game_status.{self._game_status_filter}")
                    if self._game_status_filter == "unset"
                    else t(f"game.progress.status.{self._game_status_filter}"),
                )
            )
        return " / ".join(parts)

    def _advanced_filter_chips(self) -> list[tuple[str, str]]:
        """One chip per active advanced filter; keys match ``_remove_filter_chip``."""
        t = self._t
        chips: list[tuple[str, str]] = []
        if self._rating_min > 0:
            chips.append(("adv:rating", t("filter.summary.rating", value=self._rating_min)))
        if self._year_from is not None and self._year_to is not None:
            label = t("filter.summary.year_range", start=self._year_from, end=self._year_to)
            chips.append(("adv:year", label))
        elif self._year_from is not None:
            chips.append(("adv:year", t("filter.summary.year_from", year=self._year_from)))
        elif self._year_to is not None:
            chips.append(("adv:year", t("filter.summary.year_to", year=self._year_to)))
        if self._creator_query:
            chips.append(("adv:creator", t("filter.summary.creator", value=self._creator_query)))
        if self._artists_query:
            chips.append(("adv:artists", t("filter.summary.artists", value=self._artists_query)))
        if self._voice_actors_query:
            chips.append(
                (
                    "adv:voice_actors",
                    t("filter.summary.voice_actors", value=self._voice_actors_query),
                )
            )
        if self._availability_filter != "all":
            chips.append(
                (
                    "adv:availability",
                    t(
                        "filter.summary.availability",
                        value=t(f"filter.availability.{self._availability_filter}"),
                    ),
                )
            )
        if self._completion_filter != "all":
            chips.append(
                (
                    "adv:completion",
                    t(
                        "filter.summary.completion",
                        value=t(f"filter.completion.{self._completion_filter}"),
                    ),
                )
            )
        if self._game_status_filter != "all":
            chips.append(
                (
                    "adv:game_status",
                    t(
                        "filter.summary.game_status",
                        value=t(f"filter.game_status.{self._game_status_filter}")
                        if self._game_status_filter == "unset"
                        else t(f"game.progress.status.{self._game_status_filter}"),
                    ),
                )
            )
        return chips

    def _update_tag_filter_ui(self) -> None:
        t = self._t
        tags = self._tags.list_tags()
        valid = {tag.id: tag for tag in tags}
        self._selected_tag_ids = [tag_id for tag_id in self._selected_tag_ids if tag_id in valid]
        self._excluded_tag_ids = [
            tag_id
            for tag_id in self._excluded_tag_ids
            if tag_id in valid and tag_id not in self._selected_tag_ids
        ]
        library_view = self._is_library_view()
        bookmark_view = self._current_category == BOOKMARKS
        filter_view = self._is_filter_view()
        self._apply_chrome_visibility()
        self._favorites_only_button.setChecked(self._favorites_only)
        tag_filter_active = filter_view and bool(self._selected_tag_ids or self._excluded_tag_ids)
        advanced_active = library_view and self._advanced_filter_active()
        tag_count = len(self._selected_tag_ids) + len(self._excluded_tag_ids) if filter_view else 0
        condition_count = tag_count + (self._advanced_filter_count() if advanced_active else 0)
        self._tag_filter_button.setText(
            t("filter.button_active", count=condition_count)
            if condition_count
            else t("filter.button")
        )
        self._tag_filter_button.setAccessibleName(t("filter.button_accessible"))
        tooltip = t("filter.button_tooltip")
        if tag_filter_active and self._selected_tag_ids:
            tooltip = f"{tooltip}\n" + t(
                "tag.filter.active_summary",
                mode=t(f"tag.filter.match_{self._tag_match_mode}"),
                tags=", ".join(
                    valid[tag_id].name for tag_id in self._selected_tag_ids if tag_id in valid
                ),
            )
        if tag_filter_active and self._excluded_tag_ids:
            tooltip = f"{tooltip}\n" + t(
                "tag.filter.summary_excluded",
                tags=", ".join(
                    valid[tag_id].name for tag_id in self._excluded_tag_ids if tag_id in valid
                ),
            )
        if advanced_active:
            tooltip = f"{tooltip}\n" + t(
                "filter.active_summary_advanced", summary=self._advanced_summary()
            )
        self._tag_filter_button.setToolTip(tooltip)

        chips: list[tuple[str, str]] = []
        if tag_filter_active:
            for tag_id in self._selected_tag_ids:
                tag = valid.get(tag_id)
                if tag is not None:
                    chips.append((f"tag:{tag_id}", t("filter.chip.tag", name=tag.name)))
            for tag_id in self._excluded_tag_ids:
                tag = valid.get(tag_id)
                if tag is not None:
                    chips.append(
                        (f"tag_exclude:{tag_id}", t("filter.chip.tag_exclude", name=tag.name))
                    )
        if advanced_active:
            chips.extend(self._advanced_filter_chips())
        self._filter_chips_bar.set_translator(t)
        self._filter_chips_bar.set_chips(chips)

        options = (
            (
                "default",
                "title",
                "title_desc",
                "recent",
                "modified",
                "modified_asc",
                "favorite_first",
                "favorite_last",
            )
            if bookmark_view
            else (
                "default",
                "title",
                "title_desc",
                "recent",
                "modified",
                "modified_asc",
                "size",
                "size_asc",
                "favorite_first",
                "favorite_last",
                "rating_desc",
                "rating_asc",
                "category_desc",
                "status_asc",
                "status_desc",
                "game_status",
                "game_recent",
            )
        )
        if self._sort_key not in options:
            self._sort_key = "default"
            self._update_current_layout(sort_key="default")
        self._sort_combo.blockSignals(True)
        self._sort_combo.clear()
        for key in options:
            self._sort_combo.addItem(t(f"sort.{key}"), key)
        index = self._sort_combo.findData(self._sort_key)
        self._sort_combo.setCurrentIndex(index if index >= 0 else 0)
        self._sort_combo.blockSignals(False)
        self._saved_filters_button.setToolTip(
            t("filter.saved.tooltip", count=len(self._saved_filters))
        )
        self._update_metadata_action_buttons()
        self._update_table_sort_indicator()

    def _remove_filter_chip(self, key: str) -> None:
        """Remove exactly one active filter condition from the current view."""
        if key.startswith("tag_exclude:"):
            try:
                excluded_id = int(key[12:])
            except ValueError:
                return
            if excluded_id not in self._excluded_tag_ids:
                return
            self._excluded_tag_ids = [
                excluded for excluded in self._excluded_tag_ids if excluded != excluded_id
            ]
            self._after_tag_change()
            return
        if key.startswith("tag:"):
            try:
                tag_id = int(key[4:])
            except ValueError:
                return
            if tag_id not in self._selected_tag_ids:
                return
            self._selected_tag_ids = [
                selected for selected in self._selected_tag_ids if selected != tag_id
            ]
            self._after_tag_change()
            return
        if key == "adv:rating":
            self._rating_min = 0
        elif key == "adv:year":
            self._year_from = None
            self._year_to = None
        elif key == "adv:creator":
            self._creator_query = ""
        elif key == "adv:artists":
            self._artists_query = ""
        elif key == "adv:voice_actors":
            self._voice_actors_query = ""
        elif key == "adv:availability":
            self._availability_filter = "all"
        elif key == "adv:completion":
            self._completion_filter = "all"
        elif key == "adv:game_status":
            self._game_status_filter = "all"
        else:
            return
        self._after_tag_change()

    def _on_favorites_only_toggled(self, checked: bool) -> None:
        self._favorites_only = bool(checked)
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _on_sort_changed(self, *_args) -> None:
        key = self._sort_combo.currentData()
        if isinstance(key, str) and key != self._sort_key:
            self._sort_key = key
            self._update_table_sort_indicator()
            self._reload_items(preserve_selection=True)
            self._persist_view_state()
            self._update_current_layout(sort_key=key)
            self._persist_layout_change(immediate=True)

    def _bookmark_sort_key(self) -> str:
        return (
            self._sort_key
            if self._sort_key
            in (
                "default",
                "title",
                "title_desc",
                "recent",
                "modified",
                "modified_asc",
                "favorite_first",
                "favorite_last",
            )
            else "default"
        )

    def _clear_tag_filter(self) -> None:
        if (
            not self._selected_tag_ids
            and not self._excluded_tag_ids
            and not self._advanced_filter_active()
        ):
            return
        self._selected_tag_ids = []
        self._excluded_tag_ids = []
        self._reset_advanced_filters()
        self._after_tag_change()

    def _after_tag_change(self) -> None:
        self._update_tag_filter_ui()
        self._reload_items(preserve_selection=True)
        self._persist_view_state()

    def _reset_advanced_filters(self) -> None:
        self._rating_min = 0
        self._year_from = None
        self._year_to = None
        self._creator_query = ""
        self._artists_query = ""
        self._voice_actors_query = ""
        self._availability_filter = "all"
        self._completion_filter = "all"
        self._game_status_filter = "all"

    def _open_tag_manager(self) -> None:
        dialog = TagManagerDialog(self._context, self)
        exec_and_release(dialog)
        self._after_tag_change()
        self._refresh_tag_drop_bar()

    def _open_tag_filter_dialog(self) -> None:
        dialog = TagFilterDialog(
            self._context,
            selected_ids=self._selected_tag_ids,
            match_mode=self._tag_match_mode,
            parent=self,
            excluded_ids=self._excluded_tag_ids,
            advanced=self._advanced_filter_values(),
            advanced_enabled=self._is_library_view(),
        )
        if exec_and_release(dialog):
            self._selected_tag_ids = list(dialog.selected_tag_ids)
            self._excluded_tag_ids = list(dialog.excluded_tag_ids)
            self._tag_match_mode = dialog.match_mode
            if self._is_library_view():
                self._rating_min = dialog.rating_min
                self._year_from = dialog.year_from
                self._year_to = dialog.year_to
                self._creator_query = dialog.creator
                self._artists_query = dialog.artists
                self._voice_actors_query = dialog.voice_actors
                self._availability_filter = dialog.availability
                self._completion_filter = dialog.completion
                self._game_status_filter = dialog.game_status
            self._after_tag_change()

    def _open_bulk_tags_dialog(self) -> None:
        if not self._is_library_view():
            return
        items = self._selected_items()
        if not items:
            return
        dialog = TagAssignmentDialog(self._context, items, self)
        if exec_and_release(dialog):
            self._record_tag_mutation(dialog)
            self._after_tag_change()

    def _open_item_tags_dialog(self) -> None:
        if self._current_item is None or not self._is_library_view():
            return
        self._open_tags_for_item(self._current_item)

    def _record_tag_mutation(self, dialog: TagAssignmentDialog) -> None:
        mutation = dialog.mutation
        if mutation is None or (mutation.success_count == 0 and mutation.skipped_count == 0):
            return
        receipt = record_tag_change(self._context.tags, self._context.undo, mutation)
        self._show_receipt(receipt)

    def _drag_item_ids(self) -> tuple[int, ...]:
        if not self._is_library_view():
            return ()
        return tuple(item.id for item in self._selected_items() if item.id >= 0)

    def _refresh_tag_drop_bar(self) -> None:
        bar = getattr(self, "_tag_drop_bar", None)
        if bar is None:
            return
        try:
            tags = self._context.tags.list_tags()
        except Exception:
            logger.exception("Could not load tags for the drag drop bar")
            tags = []
        bar.set_tags(tags)
        self._sync_tag_drop_bar()

    def _sync_tag_drop_bar(self) -> None:
        bar = getattr(self, "_tag_drop_bar", None)
        if bar is None or not hasattr(self, "_stack"):
            return
        active = self._stack.currentWidget() in (
            getattr(self, "_list_view", None),
            getattr(self, "_table_view", None),
        )
        visible = self._is_library_view() and bool(bar.tags) and active
        bar.setVisible(visible)
        if visible:
            self._position_tag_drop_bar()
            bar.raise_()

    def _on_tag_drop_action(self, tag_id: int, action: str, item_ids: object = None) -> None:
        if action not in ("add", "remove") or not self._is_library_view():
            return
        if item_ids is None:
            raw_ids: list[object] = [item.id for item in self._selected_items()]
        elif isinstance(item_ids, (list, tuple, set)):
            raw_ids = list(item_ids)
        else:
            return
        ids: list[int] = []
        for raw in raw_ids:
            if isinstance(raw, bool) or not isinstance(raw, (int, str)):
                continue
            try:
                item_id = int(raw)
            except ValueError:
                continue
            if item_id >= 0 and item_id not in ids:
                ids.append(item_id)
        if not ids:
            return
        try:
            found = self._context.library.get_items_by_ids(ids)
        except Exception:
            logger.exception("Could not resolve items for drag tag action")
            return
        valid_ids = [item_id for item_id in ids if item_id in found]
        if not valid_ids:
            return
        try:
            mutation = self._context.tags.apply_manual_tag_change(
                valid_ids, [int(tag_id)], action=action
            )
        except TagError as exc:
            bar = getattr(self, "_receipt_bar", None)
            if bar is not None:
                bar.show_error(tag_error_text(self._context.translator, exc))
                bar.show()
                self._position_receipt_bar()
                bar.raise_()
            self._refresh_tag_drop_bar()
            return
        if mutation.success_count == 0 and mutation.skipped_count == 0:
            return
        receipt = record_tag_change(self._context.tags, self._context.undo, mutation)
        self._show_receipt(receipt)
        if mutation.success_count > 0:
            self._after_tag_change()


logger = logging.getLogger(__name__)
