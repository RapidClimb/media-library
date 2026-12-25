"""Behavioural mixin extracted from CatalogMixin (main_window_catalog.py)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QMessageBox

from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import ALL_VIEW, BOOKMARKS


class MainWindowCatalogEmptyMixin(MainWindowMixinBase):
    """Methods of CatalogMixin moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _advanced_filter_active: Any
        _brand_tagline: Any
        _catalog_ctl: Any
        _current_category: Any
        _empty_action_button: Any
        _empty_action_kind: Any
        _empty_description: Any
        _empty_roots: Any
        _empty_roots_heading: Any
        _empty_secondary_button: Any
        _empty_state: Any
        _empty_title: Any
        _excluded_tag_ids: Any
        _favorites_only: Any
        _hidden_mixed_button: Any
        _inbox: Any
        _is_filter_view: Any
        _is_library_view: Any
        _last_scan_report: Any
        _library: Any
        _on_session_geometry_changed: Any
        _open_new_bookmark_dialog: Any
        _open_roots_dialog: Any
        _position_drop_hint: Any
        _position_scan_receipt_bar: Any
        _receipt_bar: Any
        _scanning: Any
        _search_input: Any
        _selected_tag_ids: Any
        _selection_bar: Any
        _stack: Any
        _start_scan: Any
        _t: Any
        _table_view: Any
        _tag_drop_bar: Any
        height: Any

    def _update_hidden_mixed_button(self) -> None:
        category = self._current_category
        count = self._catalog_ctl.hidden_count(category)
        self._hidden_mixed_button.setVisible(count > 0)
        if count > 0:
            self._hidden_mixed_button.setText(self._t("library.hidden_mixed", count=count))

    def _show_hidden_mixed_items(self) -> None:
        category = self._current_category
        if category not in FOLDER_CATEGORIES:
            return
        lines = [
            f"• {item.effective_title} → {mixed.name}"
            for item, mixed in self._catalog_ctl.hidden_mixed_items(category)
        ]
        QMessageBox.information(
            self,
            self._t("library.hidden_mixed_title"),
            "\n".join(lines) or self._t("library.hidden_mixed_empty"),
        )

    def _update_empty_state(self) -> None:
        t = self._t
        category = self._current_category
        query = self._search_input.text().strip()
        filter_view = self._is_filter_view()
        tag_filter_active = filter_view and bool(self._selected_tag_ids or self._excluded_tag_ids)
        favorites_active = filter_view and self._favorites_only
        show_roots = True
        description_kwargs: dict[str, object] = {}
        if tag_filter_active:
            title_key, description_key = (
                "library.empty.tag_filter_title",
                "library.empty.tag_filter_description",
            )
            show_roots = False
        elif filter_view and self._is_library_view() and self._advanced_filter_active():
            title_key, description_key = (
                "library.empty.advanced_title",
                "library.empty.advanced_description",
            )
            show_roots = False
        elif query:
            title_key, description_key = (
                "library.empty.search_title",
                "library.empty.search_description",
            )
            show_roots = False
        elif favorites_active:
            title_key, description_key = (
                "library.empty.favorite_title",
                "library.empty.favorite_description",
            )
            show_roots = False
        elif self._scanning and self._last_scan_report is None:
            title_key, description_key = (
                "library.empty.scanning_title",
                "library.empty.scanning_description",
            )
            show_roots = False
        elif category == INBOX_CATEGORY:
            title_key, description_key = (
                "library.empty.inbox_title",
                "library.empty.inbox_description",
            )
            description_kwargs = {"path": str(self._inbox.directory)}
            show_roots = False
        elif category == BOOKMARKS:
            title_key, description_key = (
                "library.empty.bookmarks_title",
                "library.empty.bookmarks_description",
            )
            show_roots = False
        elif category == ALL_VIEW:
            title_key, description_key = (
                "library.empty.all_title",
                "library.empty.all_description",
            )
        else:
            title_key, description_key = "library.empty.title", "library.empty.description"
        self._empty_title.setText(t(title_key))
        self._empty_description.setText(t(description_key, **description_kwargs))

        roots_text = ""
        heading_visible = False
        if show_roots:
            roots = [
                root
                for root in self._library.list_roots()
                if category == ALL_VIEW or root.category == category
            ]
            if roots:
                lines: list[str] = []
                for root in roots:
                    path = (
                        str(root.resolved_root)
                        if root.online and root.resolved_root is not None
                        else root.last_known_path
                    )
                    suffix = "" if root.online else f" / {t('library.status.offline')}"
                    if category == ALL_VIEW:
                        lines.append(f"{t(f'nav.{root.category}')}:  {path}{suffix}")
                    else:
                        lines.append(f"{path}{suffix}")
                roots_text = "\n".join(lines)
                self._empty_roots_heading.setText(t("library.roots.configured"))
                heading_visible = True
            else:
                roots_text = t("library.roots.none")
        self._empty_roots_heading.setVisible(heading_visible)
        self._empty_roots.setText(roots_text)
        self._empty_roots.setVisible(bool(roots_text))
        self._empty_roots.setToolTip(roots_text)
        self._empty_roots.setAccessibleDescription(roots_text)
        self._update_empty_state_actions(
            category=category,
            show_roots=show_roots,
            blocked=(tag_filter_active or favorites_active or bool(query) or self._scanning),
        )
        self._fit_empty_state_text()

    def _update_empty_state_actions(
        self, *, category: str, show_roots: bool, blocked: bool
    ) -> None:
        t = self._t
        self._empty_action_kind: str | None = None
        self._empty_action_button.hide()
        self._empty_secondary_button.hide()
        if blocked:
            return
        if category in (ALL_VIEW, *FOLDER_CATEGORIES) and show_roots:
            try:
                roots = [
                    root
                    for root in self._library.list_roots()
                    if category == ALL_VIEW or root.category == category
                ]
            except Exception:
                logger.exception("Could not list roots for the empty state")
                roots = []
            scanned = self._last_scan_report is not None
            if roots and scanned:
                self._empty_action_kind = "scan"
                self._empty_action_button.setText(t("library.empty.action.scan"))
                self._empty_action_button.setAccessibleName(t("library.empty.action.scan"))
                self._empty_action_button.show()
                self._empty_secondary_button.setText(t("library.empty.action.add_folder"))
                self._empty_secondary_button.setAccessibleName(t("library.empty.action.add_folder"))
                self._empty_secondary_button.show()
            else:
                self._empty_action_kind = "add_folder"
                self._empty_action_button.setText(t("library.empty.action.add_folder"))
                self._empty_action_button.setAccessibleName(t("library.empty.action.add_folder"))
                self._empty_action_button.show()
            return
        if category == BOOKMARKS:
            self._empty_action_kind = "new_bookmark"
            self._empty_action_button.setText(t("bookmark.button.new"))
            self._empty_action_button.setAccessibleName(t("bookmark.button.new"))
            self._empty_action_button.show()

    def _run_empty_state_action(self) -> None:
        kind = getattr(self, "_empty_action_kind", None)
        if kind == "scan":
            self._start_scan()
        elif kind == "add_folder":
            self._open_roots_dialog()
        elif kind == "new_bookmark":
            self._open_new_bookmark_dialog()

    def _fit_empty_state_text(self) -> None:
        """Size wrapped empty-state labels explicitly so long CJK copy never clips.

        Centred widgets get their sizeHint width from the layout rather than the
        available width; QLabel word-wrap height then lags behind text changes.
        Giving the copy a concrete width and re-running adjustSize keeps every
        wrapped line inside the card, including after navigation and resizing.
        """
        if not hasattr(self, "_empty_description") or not hasattr(self, "_empty_roots"):
            return
        available = self._empty_state.width() - 88
        if available < 120:
            return
        width = max(180, min(580, available))
        roots_width = max(180, min(600, available))
        for label, target in (
            (self._empty_description, width),
            (self._empty_roots, roots_width),
        ):
            if (
                label.width() != target
                or label.minimumWidth() != target
                or label.maximumWidth() != target
            ):
                label.setFixedWidth(target)
            # QLabel.adjustSize() can keep the previous wrapped height after a
            # text or width change, clipping the second line of centered copy.
            needed = label.heightForWidth(target)
            if needed <= 0:
                needed = label.sizeHint().height()
            label.setFixedHeight(max(1, needed))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_empty_state_text()
        self._update_sidebar_compact()
        self._position_drop_hint()
        self._position_selection_bar()
        self._on_session_geometry_changed()

    def _position_selection_bar(self) -> None:
        """Anchor the selection bar over the bottom edge of the library stack."""
        if not hasattr(self, "_selection_bar") or not hasattr(self, "_stack"):
            return
        bar = self._selection_bar
        if not bar.isHidden():
            stack = self._stack
            margin = 12
            width = max(240, stack.width() - 2 * margin)
            height = max(bar.height_for_width(width), 54)
            bottom = stack.height() - margin
            current = stack.currentWidget()
            if current is getattr(self, "_table_view", None):
                scrollbar = self._table_view.horizontalScrollBar()
                if scrollbar.isVisible():
                    bottom -= scrollbar.height()
            bar.setGeometry(margin, max(0, bottom - height), width, height)
            bar.raise_()
        self._position_tag_drop_bar()
        self._position_receipt_bar()
        self._position_scan_receipt_bar()

    def _position_tag_drop_bar(self) -> None:
        """Anchor the compact tag drop bar above the selection bar."""
        if not hasattr(self, "_tag_drop_bar") or not hasattr(self, "_stack"):
            return
        bar = self._tag_drop_bar
        if bar.isHidden():
            return
        stack = self._stack
        margin = 12
        width = max(240, stack.width() - 2 * margin)
        height = bar.height_for_width(width)
        bottom = stack.height() - margin
        current = stack.currentWidget()
        if current is getattr(self, "_table_view", None):
            scrollbar = self._table_view.horizontalScrollBar()
            if scrollbar.isVisible():
                bottom -= scrollbar.height()
        selection = getattr(self, "_selection_bar", None)
        if selection is not None and not selection.isHidden():
            bottom -= selection.height() + 8
        bar.setGeometry(margin, max(0, bottom - height), width, height)
        bar.raise_()

    def _position_receipt_bar(self) -> None:
        """Anchor the transient receipt above the selection and tag bars."""
        if not hasattr(self, "_receipt_bar") or not hasattr(self, "_stack"):
            return
        bar = self._receipt_bar
        if bar.isHidden():
            return
        stack = self._stack
        margin = 12
        width = max(280, stack.width() - 2 * margin)
        height = max(bar.height_for_width(width), 48)
        bottom = stack.height() - margin
        current = stack.currentWidget()
        if current is getattr(self, "_table_view", None):
            scrollbar = self._table_view.horizontalScrollBar()
            if scrollbar.isVisible():
                bottom -= scrollbar.height()
        selection = getattr(self, "_selection_bar", None)
        if selection is not None and not selection.isHidden():
            bottom -= selection.height() + 8
        tag_bar = getattr(self, "_tag_drop_bar", None)
        if tag_bar is not None and not tag_bar.isHidden():
            bottom -= tag_bar.height() + 8
        bar.setGeometry(margin, max(0, bottom - height), width, height)
        bar.raise_()

    def _update_sidebar_compact(self) -> None:
        """Show the rail note and tagline only when the window is tall enough.

        The note card keeps its full wrapped height now (RV-10), so it can no
        longer be squeezed below ``heightForWidth`` at 720-790 px tall
        windows.  The full rail needs ~713-723 px without the note and
        773-798 px with it depending on the language; the card is hidden
        below its measured requirement (and never shown under 720 px), and
        the two-line brand tagline steps aside when even the short rail does
        not fit.
        """
        note = getattr(self, "_sidebar_note", None)
        if note is None or not hasattr(self, "_brand_tagline"):
            return
        sidebar = note.parentWidget()
        layout = sidebar.layout()
        if layout is None:
            return
        height = self.height()
        width = sidebar.width()
        margins = layout.contentsMargins()
        note_width = width - margins.left() - margins.right()
        # A language switch changes the UI font stack; QBoxLayout keeps the
        # heightForWidth it cached from the previous language's metrics, so
        # the note could be shown one frame too early and then get squeezed
        # 2 px below its wrapped height (en, 1120x796, RV-17 audit).  Drop the
        # cached measurements before deciding visibility.
        layout.invalidate()
        layout.activate()
        sidebar.updateGeometry()
        # Measure with the tagline provisionally visible: hiding it (compact
        # rail) clears the layout's heightForWidth flag, so the measurement
        # must happen before the final visibility is decided.
        self._brand_tagline.setVisible(True)
        note_h = note.heightForWidth(note_width)
        if layout.hasHeightForWidth():
            base = layout.heightForWidth(width)
            if not note.isHidden():
                base -= note_h
        else:  # pragma: no cover - defensive fallback for stale layouts
            base = layout.sizeHint().height()
        self._brand_tagline.setVisible(height >= base)
        note.setVisible(height >= 720 and height >= base + note_h)


logger = logging.getLogger(__name__)
